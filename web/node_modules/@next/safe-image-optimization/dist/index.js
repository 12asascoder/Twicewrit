"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.Pipeline = exports.Pool = exports.SafeImageOptimizationError = void 0;
exports.defaultPool = defaultPool;
const node_os_1 = require("node:os");
const native_js_1 = require("./native.js");
const protocol_js_1 = require("./protocol.js");
const wasm_js_1 = require("./wasm.js");
/**
 * Errors from processing an image (see `ErrorCode`). Invalid options are `TypeError`s instead. Most
 * are only validated by the worker, so `toBuffer()` or `metadata()` rejects with them. The input,
 * the pool and its options, `timeoutMs()`, `decodeTimeoutMs()`, `limitOutputBytes()`, and
 * `rotate()` without an angle throw immediately.
 */
class SafeImageOptimizationError extends Error {
    code;
    constructor(code, message) {
        super(message);
        this.name = 'SafeImageOptimizationError';
        this.code = code;
    }
}
exports.SafeImageOptimizationError = SafeImageOptimizationError;
function invalid(name, expected, value) {
    return (0, protocol_js_1.invalidOptions)(`Expected ${expected} for ${name} but received ${String(value)} of type ${typeof value}`);
}
function checkInteger(name, value, min) {
    if (typeof value !== 'number' || !Number.isInteger(value) || value < min) {
        throw invalid(name, `integer of at least ${min}`, value);
    }
    return value;
}
/** Any number, not just integers: these are only used by JS timers. */
function checkMs(name, value) {
    if (typeof value !== 'number' || !(value >= 0)) {
        throw invalid(name, 'number of at least 0', value);
    }
    return value;
}
/**
 * A shallow copy, so that later changes to `options` don't apply. The worker validates what's in
 * it, and rejects unknown fields.
 */
function copyOptions(options) {
    if (options == null) {
        return {};
    }
    if (typeof options !== 'object' || Array.isArray(options)) {
        throw invalid('options', 'object', options);
    }
    return { ...options };
}
function optional(value, check) {
    return value === undefined ? undefined : check(value);
}
function checkOneOf(name, value, allowed) {
    if (!allowed.includes(value)) {
        throw invalid(name, `one of ${allowed.join(', ')}`, value);
    }
    return value;
}
function checkSignal(signal) {
    if (signal !== undefined && !(signal instanceof AbortSignal)) {
        throw invalid('signal', 'AbortSignal', signal);
    }
    return signal;
}
function toUint8Array(input) {
    if (input instanceof Uint8Array) {
        return input;
    }
    if (input instanceof ArrayBuffer || input instanceof SharedArrayBuffer) {
        return new Uint8Array(input);
    }
    if (ArrayBuffer.isView(input)) {
        return new Uint8Array(input.buffer, input.byteOffset, input.byteLength);
    }
    throw invalid('input', 'Buffer, Uint8Array, ArrayBuffer, or ArrayBufferView', input);
}
/** Same as `DEFAULT_OUTPUT_BYTES` in `crates/core/src/limits.rs`. */
const DEFAULT_LIMIT_OUTPUT_BYTES = 128 * 1024 * 1024;
const DEFAULT_LIMIT_PROCESS_MEMORY = 768 * 1024 * 1024;
const BACKENDS = ['native', 'wasm'];
const BACKEND_VARIABLE = 'NEXT_SAFE_IMAGE_OPTIMIZATION_BACKEND';
function createBackend(options) {
    const concurrency = optional(options.concurrency, (v) => checkInteger('concurrency', v, 1));
    const idleTimeoutMs = optional(options.idleTimeoutMs, (v) => checkMs('idleTimeoutMs', v)) ?? 10_000;
    const memoryLimit = optional(options.limitProcessMemoryBytes, (v) => checkInteger('limitProcessMemoryBytes', v, 0)) ?? DEFAULT_LIMIT_PROCESS_MEMORY;
    const forkServer = options.forkServer ?? true;
    if (typeof forkServer !== 'boolean') {
        throw invalid('forkServer', 'boolean', forkServer);
    }
    const maxImagesPerWorker = optional(options.maxImagesPerWorker, (v) => checkInteger('maxImagesPerWorker', v, 0));
    const backend = process.env[BACKEND_VARIABLE] || undefined;
    if (backend !== undefined) {
        checkOneOf(BACKEND_VARIABLE, backend, BACKENDS);
    }
    const maxWorkers = concurrency ?? (0, node_os_1.availableParallelism)();
    const unavailable = (message) => new SafeImageOptimizationError('ERR_BACKEND_UNAVAILABLE', message);
    const wasm = (context) => {
        const found = (0, wasm_js_1.findWasm)();
        if (found === undefined) {
            throw unavailable(`${context}Install ${wasm_js_1.WASM_PACKAGE} to use the wasm backend.`);
        }
        if ('mismatched' in found) {
            throw unavailable(`${context}${found.mismatched} doesn't match this package's version. Install ` +
                `${wasm_js_1.WASM_PACKAGE}@${protocol_js_1.VERSION} to use the wasm backend.`);
        }
        return new wasm_js_1.WasmBackend({
            wasmPath: found.path,
            maxWorkers,
            idleTimeoutMs,
            maxImagesPerWorker: maxImagesPerWorker ?? 1,
            memoryLimit,
        });
    };
    if (backend === 'wasm') {
        return wasm('');
    }
    const worker = (0, native_js_1.findWorker)();
    if (worker === undefined) {
        const noNative = `There's no native worker binary for ${process.platform}-${process.arch}.`;
        if (backend === 'native') {
            throw unavailable(noNative);
        }
        return wasm(`${noNative} `);
    }
    return new native_js_1.NativeBackend({
        workerPath: worker.path,
        maxWorkers,
        idleTimeoutMs,
        maxImagesPerWorker: maxImagesPerWorker ?? (process.platform === 'win32' ? 64 : 1),
        memoryLimit,
        forkServer,
        // Local builds show the worker's stderr. Installed ones discard it (rav1d logs errors there).
        inheritStderr: worker.local,
    });
}
/**
 * A pool of workers (processes, or threads running wasm) that process images, one image per worker
 * at a time. Workers are started on demand, and exit when idle or after `maxImagesPerWorker`
 * images. A worker that crashes or times out is replaced.
 *
 * Idle workers don't keep the process alive, so a pool doesn't need to be closed. To stop its
 * workers, call `close()` (or use `await using`), or `destroy()`.
 */
class Pool {
    /**
     * `'native'` processes images in worker processes. `'wasm'` processes them in worker threads,
     * with a wasm build. The `NEXT_SAFE_IMAGE_OPTIMIZATION_BACKEND` environment variable chooses one
     * (read when the pool is created). Otherwise, it's `'native'`, falling back to `'wasm'` if
     * there's no native worker binary for this platform. The wasm build is in a separate package,
     * `@next/safe-image-optimization-wasm32`, which is only installed by default on FreeBSD and
     * WebContainers.
     *
     * `NEXT_SAFE_IMAGE_OPTIMIZATION_WORKER_PATH` and `NEXT_SAFE_IMAGE_OPTIMIZATION_WASM_PATH` replace
     * the installed worker binary and wasm module with other files, like local builds.
     */
    backend;
    #backend;
    #closed = false;
    constructor(options = {}) {
        this.#backend = createBackend(options);
        this.backend = this.#backend.name;
    }
    /** Creates a pipeline that processes `input` with this pool's workers. */
    prepare(input) {
        return new Pipeline(this, input);
    }
    /**
     * Shuts the pool down gracefully: images submitted from now on reject with `ERR_POOL_CLOSED`,
     * but the ones already submitted (including queued ones) are still processed. Resolves once
     * they've finished and every worker has exited. Calling it again returns the same promise.
     *
     * `await using pool = new Pool()` calls this at the end of the scope.
     */
    close() {
        this.#closed = true;
        return this.#backend.close();
    }
    /**
     * Shuts the pool down immediately: kills every worker, and rejects images that are queued or
     * being processed (and ones submitted later) with `ERR_POOL_CLOSED`. Resolves once every worker
     * has exited. Can also be called after `close()`, to stop waiting for its images.
     */
    destroy() {
        this.#closed = true;
        return this.#backend.destroy();
    }
    /** @internal */
    async run(input, kind, options, { limitOutputBytes, timeoutMs, decodeTimeoutMs, signal } = {}) {
        signal?.throwIfAborted();
        if (this.#closed) {
            throw new SafeImageOptimizationError('ERR_POOL_CLOSED', 'the pool is closed');
        }
        const result = await this.#backend.run(input, (0, protocol_js_1.encodeOptions)({ [kind]: options }), {
            kind,
            timeoutMs,
            decodeTimeoutMs,
            maxResponseBytes: (0, protocol_js_1.maxResponseBytes)(limitOutputBytes ?? DEFAULT_LIMIT_OUTPUT_BYTES),
            signal,
        });
        if (result.aborted) {
            throw signal.reason;
        }
        if (result.error) {
            throw new SafeImageOptimizationError(result.error.code, result.error.message);
        }
        const response = result.response;
        if (response.kind === 'error') {
            if (response.code === 'ERR_INVALID_OPTIONS') {
                throw (0, protocol_js_1.invalidOptions)(response.message);
            }
            throw new SafeImageOptimizationError(response.code, response.message);
        }
        // The backend checked that it matches `kind`.
        return response;
    }
    /** `close()`. */
    [Symbol.asyncDispose]() {
        return this.close();
    }
}
exports.Pool = Pool;
let globalPool;
/**
 * A shared pool, created with default options on first use. Closing it closes it for every caller,
 * and later calls return the same (closed) pool.
 */
function defaultPool() {
    globalPool ??= new Pool();
    return globalPool;
}
/**
 * A chainable image processing pipeline, similar to a sharp instance, created by `Pool.prepare()`.
 * Operations always run in this order, regardless of call order: auto-orient, rotate, resize.
 *
 * A pipeline can process its input more than once (e.g. `metadata()`, then `toBuffer()`).
 */
class Pipeline {
    #input;
    #pool;
    #limits = {};
    /** Validated here, because the response's maximum size depends on it. */
    #limitOutputBytes;
    #timeoutMs;
    #decodeTimeoutMs;
    #autoOrient = false;
    #rotate;
    #resize;
    #output = {};
    /** Aborted when the pipeline is disposed. */
    #disposed = new AbortController();
    #pending = new Set();
    /** @internal Use `Pool.prepare()`. */
    constructor(pool, input) {
        this.#pool = pool;
        this.#input = toUint8Array(input);
    }
    /**
     * Rejects input images where `width * height` exceeds this, with `ERR_LIMIT_EXCEEDED`. 0 means no
     * limit (not recommended). Default: `268402689` (`0x3FFF * 0x3FFF`), like sharp.
     *
     * For SVGs, this applies to the natural size and the rendered size, but **not** to raster images
     * embedded in the SVG (`<image href="data:...">`). Those are only bounded by
     * `limitAllocatorMemoryBytes()`, the pool's `limitProcessMemoryBytes`, and `timeoutMs()`.
     */
    limitInputPixels(pixels) {
        this.#limits.limitInputPixels = pixels;
        return this;
    }
    /**
     * The maximum memory in bytes that processing may allocate, including the input. The worker's
     * allocator enforces this, by exiting the worker, which doesn't cover the C encoders (libwebp and
     * mozjpeg); see the pool's `limitProcessMemoryBytes` for that. Each stage (decode, resize,
     * encode) also estimates its memory before it runs, for a clearer error. Either way, exceeding it
     * fails with `ERR_LIMIT_EXCEEDED`. 0 means no limit (not recommended). Default: 512 MiB.
     */
    limitAllocatorMemoryBytes(bytes) {
        this.#limits.limitAllocatorMemoryBytes = bytes;
        return this;
    }
    /**
     * The maximum size in bytes of the encoded image. Larger output is rejected with
     * `ERR_LIMIT_EXCEEDED`. The pool also enforces it when it reads the worker's response, so a
     * misbehaving worker can't make it buffer more. 0 means no limit (not recommended).
     * Default: 128 MiB.
     */
    limitOutputBytes(bytes) {
        this.#limitOutputBytes = checkInteger('limitOutputBytes', bytes, 0);
        this.#limits.limitOutputBytes = bytes;
        return this;
    }
    /**
     * Rejects input in any other format with `ERR_UNSUPPORTED_FORMAT`, before decoding it. The format
     * is always detected from the input's contents. Must not be empty. Default: every `InputFormat`
     * except `'svg'`, which must be allowed explicitly: the pixel limit doesn't apply to raster images
     * embedded in an SVG (see `limitInputPixels()`).
     */
    allowInputFormats(formats) {
        this.#limits.allowedInputFormats = Array.isArray(formats) ? [...formats] : formats;
        return this;
    }
    /** What to do with animated input (see `Animated`). Default: `'first-frame'`. */
    animated(mode) {
        this.#limits.animated = mode;
        return this;
    }
    /**
     * Limits the wall time of processing, in milliseconds (like sharp's `timeout()`, which takes whole
     * seconds). The time starts when a worker picks up the image, not while it waits for a free
     * worker. The worker is killed when the time runs out, so this works even if a decoder hangs.
     *
     * 0 means no limit, and is the default (like sharp), but you should set a timeout for untrusted
     * input. Otherwise, an image that's slow to process can occupy a worker indefinitely.
     */
    timeoutMs(ms) {
        checkMs('timeoutMs', ms);
        this.#timeoutMs = ms === 0 ? undefined : ms;
        return this;
    }
    /**
     * Limits the wall time of decoding the input, in milliseconds. It starts with `timeoutMs()`, and
     * stops once the worker reports that it has decoded the image, so only `timeoutMs()` applies to
     * the rest (resizing and encoding). Decoding is usually much faster than encoding, so this can be
     * much stricter than `timeoutMs()`, which makes images that are slow to decode fail sooner. Like
     * `timeoutMs()`, the worker is killed when the time runs out, and it fails with `ERR_TIMEOUT`.
     *
     * `metadata()` only decodes the header, so this applies to all of it.
     *
     * A compromised worker could report that it has decoded the image early, so this doesn't replace
     * `timeoutMs()`. 0 means no limit, and is the default.
     */
    decodeTimeoutMs(ms) {
        checkMs('decodeTimeoutMs', ms);
        this.#decodeTimeoutMs = ms === 0 ? undefined : ms;
        return this;
    }
    /**
     * Rotates and flips the image using its EXIF orientation, which is then stripped (like all
     * metadata). Runs before `rotate()` and `resize()`, regardless of call order.
     */
    autoOrient() {
        this.#autoOrient = true;
        return this;
    }
    /**
     * Rotates clockwise by `angle` degrees, which must be a multiple of 90 (negative angles rotate
     * counterclockwise). Calling it again replaces the angle. This ignores the EXIF orientation, unless
     * `autoOrient()` is also called, which runs first.
     *
     * Unlike sharp's, this doesn't auto-orient without an angle: `rotate()` throws a `TypeError`. Use
     * `autoOrient()` instead.
     */
    rotate(angle) {
        if (angle === undefined) {
            throw (0, protocol_js_1.invalidOptions)('rotate() requires an angle. To rotate using the EXIF orientation, use autoOrient().');
        }
        this.#rotate = angle;
        return this;
    }
    resize(widthOrOptions, height, options) {
        if (widthOrOptions !== null && typeof widthOrOptions === 'object') {
            this.#resize = copyOptions(widthOrOptions);
        }
        else {
            const resize = copyOptions(options);
            resize.width = widthOrOptions ?? resize.width;
            resize.height = height ?? resize.height;
            this.#resize = resize;
        }
        return this;
    }
    jpeg(options) {
        this.#output = { format: 'jpeg', jpeg: copyOptions(options) };
        return this;
    }
    png(options) {
        this.#output = { format: 'png', png: copyOptions(options) };
        return this;
    }
    webp(options) {
        this.#output = { format: 'webp', webp: copyOptions(options) };
        return this;
    }
    gif(options) {
        this.#output = { format: 'gif', gif: copyOptions(options) };
        return this;
    }
    async toBuffer(options = {}) {
        const { resolveWithObject, signal } = copyOptions(options);
        const transform = {
            limits: this.#limits,
            autoOrient: this.#autoOrient,
            rotate: this.#rotate,
            resize: this.#resize,
            ...this.#output,
        };
        const { data, info } = await this.#run('transform', transform, signal);
        return resolveWithObject ? { data, info } : data;
    }
    /**
     * Reads the image header without decoding pixels. Only the limits apply (`limitInputPixels()`,
     * `limitAllocatorMemoryBytes()`, `allowInputFormats()`, `animated()`, `timeoutMs()`, and
     * `decodeTimeoutMs()`), and other operations are ignored.
     */
    async metadata(options = {}) {
        const { signal } = copyOptions(options);
        const metadata = await this.#run('metadata', this.#limits, signal);
        const swap = metadata.orientation >= 5;
        return {
            format: metadata.format,
            width: metadata.width,
            height: metadata.height,
            hasAlpha: metadata.hasAlpha,
            orientation: metadata.orientation,
            hasProfile: metadata.hasProfile,
            autoOrient: {
                width: swap ? metadata.height : metadata.width,
                height: swap ? metadata.width : metadata.height,
            },
        };
    }
    async #run(kind, options, signal) {
        const disposed = this.#disposed.signal;
        const checked = checkSignal(signal);
        const combined = checked === undefined ? disposed : AbortSignal.any([checked, disposed]);
        const promise = this.#pool.run(this.#input, kind, options, {
            limitOutputBytes: this.#limitOutputBytes,
            timeoutMs: this.#timeoutMs,
            decodeTimeoutMs: this.#decodeTimeoutMs,
            signal: combined,
        });
        this.#pending.add(promise);
        try {
            return await promise;
        }
        finally {
            this.#pending.delete(promise);
        }
    }
    /**
     * Aborts any of the pipeline's images that are still queued or being processed (killing their
     * workers), and resolves once they've stopped. Their promises, and ones for images submitted
     * later, reject with an `AbortError`. Called by `await using pipeline = pool.prepare(input)`. To
     * abort individual images, pass a `signal` to `toBuffer()` or `metadata()`.
     */
    async [Symbol.asyncDispose]() {
        this.#disposed.abort();
        await Promise.allSettled(this.#pending);
    }
}
exports.Pipeline = Pipeline;
