import type * as generated from './protocol.generated.js';
export type InputFormat = `${generated.InputFormat}`;
export type OutputFormat = `${generated.OutputFormat}`;
export type Kernel = `${generated.Kernel}`;
/**
 * What to do with animated input (see `Pipeline.animated()`). PNG (APNG), WebP, and AVIF count as
 * animated if their header declares an animation, and GIF if it has more than one frame.
 * - `'first-frame'`: decode only the first frame.
 * - `'reject'`: reject animated input with `ERR_ANIMATED`, before decoding it.
 */
export type Animated = `${generated.Animated}`;
/** The encoded image, in memory (never a file path). `Buffer` and `Uint8Array` are `ArrayBufferView`s. */
export type Input = ArrayBufferView | ArrayBuffer | SharedArrayBuffer;
export type BackendName = 'native' | 'wasm';
export interface PoolOptions {
    /** The maximum number of workers at once. Default: `os.availableParallelism()`. */
    concurrency?: number;
    /**
     * Milliseconds before an idle worker exits. 0 means no limit: idle workers never exit. Idle
     * workers don't keep the process alive either way. Default: 10000.
     *
     * Workers are only idle if they're reused, so this has no effect with `maxImagesPerWorker: 1`
     * (the default, except on Windows).
     */
    idleTimeoutMs?: number;
    /**
     * The maximum number of images a worker processes before it's killed and
     * replaced.
     *
     * If there is a vulnerability in an image codec, a malicious input image
     * could corrupt memory in a worker, leaking information across requests. A
     * limit of `1` ensures that memory is not shared across requests.
     *
     * 0 means no limit: workers are reused until they're idle for `idleTimeoutMs`.
     *
     * The latency overhead of `maxImagesPerWorker: 1` is roughly:
     * - Linux native, with the fork server (default): ~0.5ms
     * - Linux native, without the fork server: ~1-3ms
     * - WASM: ~16ms
     *
     * Default: 1, except 64 for native workers on Windows, where the per-process
     * overhead is higher.
     */
    maxImagesPerWorker?: number;
    /**
     * The maximum memory of each worker process in bytes, enforced by the
     * operating system or platform. This option is unsupported and ignored on
     * native macOS and Windows builds.
     *
     * - On Linux, this is enforced using [`RLIMIT_DATA`].
     * - On WASM, this enforced by configuring the maximum number of pages when
     *   constructing [`WebAssembly.Memory`].
     *
     * [`RLIMIT_DATA`]: https://sourceware.org/glibc/manual/2.44/html_node/Limits-on-Resources.html#index-struct-rlimit64
     * [`WebAssembly.Memory`]: https://developer.mozilla.org/en-US/docs/WebAssembly/Reference/JavaScript_interface/Memory
     *
     * This is a backstop for `limitAllocatorMemoryBytes()`. It covers non-Rust
     * image codecs (libwebp and mozjpeg). This should be larger than
     * `limitAllocatorMemoryBytes()`.
     *
     * Exceeding it fails with `ERR_OUT_OF_MEMORY`, not `ERR_LIMIT_EXCEEDED`: to the worker, it's
     * the same as the system running out of memory.
     *
     * 0 means no limit (not recommended). Default: 768 MiB.
     */
    limitProcessMemoryBytes?: number;
    /**
     * Fork native workers from a fork server (one per pool), instead of spawning each one, which
     * makes starting a worker faster. Forked workers share the fork server's address space layout
     * (ASLR), and the fork server passes their sockets to Node over its IPC channel, which Node
     * doesn't officially support with a process that isn't Node (though Node, Bun, and Deno have used
     * the same protocol for years). Ignored on Windows and for `'wasm'`. Default: `true`.
     */
    forkServer?: boolean;
}
/**
 * Always like sharp's default `fit: 'cover'`, with the default `position: 'centre'`: the aspect
 * ratio is kept, and with both a width and a height, the excess is cropped, centered.
 */
export interface ResizeOptions {
    width?: number | null;
    height?: number | null;
    /** Default: `'lanczos3'`. */
    kernel?: Kernel;
    withoutEnlargement?: boolean;
    withoutReduction?: boolean;
}
/** Output is always 4:2:0, with optimized Huffman tables, like sharp's defaults. */
export interface JpegOptions {
    /** 1-100. Default: 80. */
    quality?: number;
    /**
     * Encode with mozjpeg instead of `jpeg-encoder`, with sharp's mozjpeg preset: progressive, trellis
     * quantization, overshoot deringing, scan optimization, and quantization table 3. Smaller files,
     * but slower. Output is progressive with mozjpeg, and baseline without it. Default: `false`.
     */
    mozjpeg?: boolean;
}
export interface PngOptions {
    /** zlib compression level, 0-9. Default: 6. */
    compressionLevel?: number;
    /** Default: `true` (sharp defaults to `false`). */
    adaptiveFiltering?: boolean;
}
export interface WebpOptions {
    /** 1-100. Default: 80. */
    quality?: number;
    /** 0-100. Default: 100. */
    alphaQuality?: number;
    lossless?: boolean;
    nearLossless?: boolean;
    smartSubsample?: boolean;
    /** 0 (fastest) to 6 (slowest). Default: 4. */
    effort?: number;
}
export interface GifOptions {
    /** 1 (fastest) to 10 (slowest). Default: 7. */
    effort?: number;
}
export interface OutputInfo {
    format: OutputFormat;
    width: number;
    height: number;
    channels: number;
}
export interface Metadata {
    format: InputFormat;
    /** Stored width, before applying the EXIF orientation. */
    width: number;
    /** Stored height, before applying the EXIF orientation. */
    height: number;
    hasAlpha: boolean;
    /** EXIF orientation, 1-8. 1 if absent. */
    orientation: number;
    /** Whether the image has an embedded ICC profile. */
    hasProfile: boolean;
    /** Dimensions after applying the EXIF orientation. */
    autoOrient: {
        width: number;
        height: number;
    };
}
export interface MetadataOptions {
    /**
     * Aborts processing: the image is removed from the queue, or the worker processing it is killed.
     * The promise rejects with `signal.reason`.
     */
    signal?: AbortSignal;
}
export interface ToBufferOptions extends MetadataOptions {
    resolveWithObject?: boolean;
}
/**
 * `SafeImageOptimizationError`'s codes:
 * - `ERR_UNSUPPORTED_FORMAT`: the input's format isn't supported, or isn't allowed by
 *   `allowInputFormats()`, or the output format isn't supported.
 * - `ERR_ANIMATED`: the input is animated, with `animated('reject')`.
 * - `ERR_LIMIT_EXCEEDED`: the image exceeded `limitInputPixels()`, `limitAllocatorMemoryBytes()`, or
 *   `limitOutputBytes()`.
 * - `ERR_DECODE_FAILED`, `ERR_ENCODE_FAILED`: the input is invalid, or encoding failed.
 * - `ERR_INTERNAL`: a bug.
 * - `ERR_TIMEOUT`: processing took longer than `timeoutMs()`, or decoding took longer than
 *   `decodeTimeoutMs()`.
 * - `ERR_OUT_OF_MEMORY`: the worker ran out of memory, either because it exceeded the pool's
 *   `limitProcessMemoryBytes`, or because the system did.
 * - `ERR_WORKER_CRASHED`: the worker crashed, or sent an invalid response.
 * - `ERR_WORKER_SPAWN`: the worker couldn't be started.
 * - `ERR_BACKEND_UNAVAILABLE`: thrown by `new Pool()` (and `defaultPool()`) if there's no native
 *   worker binary for this platform and `@next/safe-image-optimization-wasm32` isn't installed (or
 *   is from another version), or `NEXT_SAFE_IMAGE_OPTIMIZATION_BACKEND` chose a backend that isn't
 *   available.
 * - `ERR_POOL_CLOSED`: the pool was closed before the image was submitted, or destroyed before it
 *   finished.
 *
 * Invalid options throw (or reject with) a `TypeError` instead, with the code `ERR_INVALID_OPTIONS`.
 */
export type ErrorCode = Exclude<`${generated.ErrorCode}`, 'ERR_INVALID_OPTIONS'> | 'ERR_TIMEOUT' | 'ERR_OUT_OF_MEMORY' | 'ERR_WORKER_CRASHED' | 'ERR_WORKER_SPAWN' | 'ERR_BACKEND_UNAVAILABLE' | 'ERR_POOL_CLOSED';
/**
 * Errors from processing an image (see `ErrorCode`). Invalid options are `TypeError`s instead. Most
 * are only validated by the worker, so `toBuffer()` or `metadata()` rejects with them. The input,
 * the pool and its options, `timeoutMs()`, `decodeTimeoutMs()`, `limitOutputBytes()`, and
 * `rotate()` without an angle throw immediately.
 */
export declare class SafeImageOptimizationError extends Error {
    readonly code: ErrorCode;
    constructor(code: ErrorCode, message: string);
}
/**
 * A pool of workers (processes, or threads running wasm) that process images, one image per worker
 * at a time. Workers are started on demand, and exit when idle or after `maxImagesPerWorker`
 * images. A worker that crashes or times out is replaced.
 *
 * Idle workers don't keep the process alive, so a pool doesn't need to be closed. To stop its
 * workers, call `close()` (or use `await using`), or `destroy()`.
 */
export declare class Pool {
    #private;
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
    readonly backend: BackendName;
    constructor(options?: PoolOptions);
    /** Creates a pipeline that processes `input` with this pool's workers. */
    prepare(input: Input): Pipeline;
    /**
     * Shuts the pool down gracefully: images submitted from now on reject with `ERR_POOL_CLOSED`,
     * but the ones already submitted (including queued ones) are still processed. Resolves once
     * they've finished and every worker has exited. Calling it again returns the same promise.
     *
     * `await using pool = new Pool()` calls this at the end of the scope.
     */
    close(): Promise<void>;
    /**
     * Shuts the pool down immediately: kills every worker, and rejects images that are queued or
     * being processed (and ones submitted later) with `ERR_POOL_CLOSED`. Resolves once every worker
     * has exited. Can also be called after `close()`, to stop waiting for its images.
     */
    destroy(): Promise<void>;
    /** `close()`. */
    [Symbol.asyncDispose](): Promise<void>;
}
/**
 * A shared pool, created with default options on first use. Closing it closes it for every caller,
 * and later calls return the same (closed) pool.
 */
export declare function defaultPool(): Pool;
/**
 * A chainable image processing pipeline, similar to a sharp instance, created by `Pool.prepare()`.
 * Operations always run in this order, regardless of call order: auto-orient, rotate, resize.
 *
 * A pipeline can process its input more than once (e.g. `metadata()`, then `toBuffer()`).
 */
export declare class Pipeline {
    #private;
    /**
     * Rejects input images where `width * height` exceeds this, with `ERR_LIMIT_EXCEEDED`. 0 means no
     * limit (not recommended). Default: `268402689` (`0x3FFF * 0x3FFF`), like sharp.
     *
     * For SVGs, this applies to the natural size and the rendered size, but **not** to raster images
     * embedded in the SVG (`<image href="data:...">`). Those are only bounded by
     * `limitAllocatorMemoryBytes()`, the pool's `limitProcessMemoryBytes`, and `timeoutMs()`.
     */
    limitInputPixels(pixels: number): this;
    /**
     * The maximum memory in bytes that processing may allocate, including the input. The worker's
     * allocator enforces this, by exiting the worker, which doesn't cover the C encoders (libwebp and
     * mozjpeg); see the pool's `limitProcessMemoryBytes` for that. Each stage (decode, resize,
     * encode) also estimates its memory before it runs, for a clearer error. Either way, exceeding it
     * fails with `ERR_LIMIT_EXCEEDED`. 0 means no limit (not recommended). Default: 512 MiB.
     */
    limitAllocatorMemoryBytes(bytes: number): this;
    /**
     * The maximum size in bytes of the encoded image. Larger output is rejected with
     * `ERR_LIMIT_EXCEEDED`. The pool also enforces it when it reads the worker's response, so a
     * misbehaving worker can't make it buffer more. 0 means no limit (not recommended).
     * Default: 128 MiB.
     */
    limitOutputBytes(bytes: number): this;
    /**
     * Rejects input in any other format with `ERR_UNSUPPORTED_FORMAT`, before decoding it. The format
     * is always detected from the input's contents. Must not be empty. Default: every `InputFormat`
     * except `'svg'`, which must be allowed explicitly: the pixel limit doesn't apply to raster images
     * embedded in an SVG (see `limitInputPixels()`).
     */
    allowInputFormats(formats: readonly InputFormat[]): this;
    /** What to do with animated input (see `Animated`). Default: `'first-frame'`. */
    animated(mode: Animated): this;
    /**
     * Limits the wall time of processing, in milliseconds (like sharp's `timeout()`, which takes whole
     * seconds). The time starts when a worker picks up the image, not while it waits for a free
     * worker. The worker is killed when the time runs out, so this works even if a decoder hangs.
     *
     * 0 means no limit, and is the default (like sharp), but you should set a timeout for untrusted
     * input. Otherwise, an image that's slow to process can occupy a worker indefinitely.
     */
    timeoutMs(ms: number): this;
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
    decodeTimeoutMs(ms: number): this;
    /**
     * Rotates and flips the image using its EXIF orientation, which is then stripped (like all
     * metadata). Runs before `rotate()` and `resize()`, regardless of call order.
     */
    autoOrient(): this;
    /**
     * Rotates clockwise by `angle` degrees, which must be a multiple of 90 (negative angles rotate
     * counterclockwise). Calling it again replaces the angle. This ignores the EXIF orientation, unless
     * `autoOrient()` is also called, which runs first.
     *
     * Unlike sharp's, this doesn't auto-orient without an angle: `rotate()` throws a `TypeError`. Use
     * `autoOrient()` instead.
     */
    rotate(angle: number): this;
    resize(width?: number | null, height?: number | null, options?: ResizeOptions): this;
    resize(options: ResizeOptions): this;
    jpeg(options?: JpegOptions): this;
    png(options?: PngOptions): this;
    webp(options?: WebpOptions): this;
    gif(options?: GifOptions): this;
    /** Processes the image. Without an explicit output format, uses the input format. */
    toBuffer(options?: ToBufferOptions & {
        resolveWithObject?: false;
    }): Promise<Buffer>;
    toBuffer(options: ToBufferOptions & {
        resolveWithObject: true;
    }): Promise<{
        data: Buffer;
        info: OutputInfo;
    }>;
    /**
     * Reads the image header without decoding pixels. Only the limits apply (`limitInputPixels()`,
     * `limitAllocatorMemoryBytes()`, `allowInputFormats()`, `animated()`, `timeoutMs()`, and
     * `decodeTimeoutMs()`), and other operations are ignored.
     */
    metadata(options?: MetadataOptions): Promise<Metadata>;
    /**
     * Aborts any of the pipeline's images that are still queued or being processed (killing their
     * workers), and resolves once they've stopped. Their promises, and ones for images submitted
     * later, reject with an `AbortError`. Called by `await using pipeline = pool.prepare(input)`. To
     * abort individual images, pass a `signal` to `toBuffer()` or `metadata()`.
     */
    [Symbol.asyncDispose](): Promise<void>;
}
