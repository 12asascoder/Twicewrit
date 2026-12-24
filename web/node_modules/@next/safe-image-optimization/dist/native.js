"use strict";
// The native backend: a pool of worker processes (`crates/worker`), managed by `WorkerPool` (like the
// wasm backend). On unix, workers are forked by a fork server (`crates/worker/src/fork_server.rs`),
// one per pool, which also kills and reaps them.
Object.defineProperty(exports, "__esModule", { value: true });
exports.NativeBackend = exports.WORKER_PATH_VARIABLE = void 0;
exports.findWorker = findWorker;
const node_child_process_1 = require("node:child_process");
const node_os_1 = require("node:os");
const node_path_1 = require("node:path");
const musl_js_1 = require("./musl.js");
const protocol_js_1 = require("./protocol.js");
const worker_pool_js_1 = require("./worker-pool.js");
/**
 * Passed through to workers on Linux, which otherwise get an empty environment. With `1`, they run
 * without seccomp filters if installing them fails (like under QEMU's user mode emulation), instead
 * of failing with `ERR_WORKER_SPAWN`.
 */
const IGNORE_SECCOMP_FAILURES = 'NEXT_SAFE_IMAGE_OPTIMIZATION_DANGEROUSLY_IGNORE_SECCOMP_FAILURES';
/** How long the fork server may take to reply, and to reap a worker after killing it. */
const SERVER_TIMEOUT_MS = 10_000;
const U64_MAX = 2n ** 64n - 1n;
/** The platform in the worker's file name, like `linux-x64-gnu`, in order of preference. */
function platforms() {
    const platform = `${process.platform}-${process.arch}`;
    switch (process.platform) {
        case 'linux':
            // musl builds are static, so they also run with glibc.
            return (0, musl_js_1.isMusl)() ? [`${platform}-musl`] : [`${platform}-gnu`, `${platform}-musl`];
        case 'win32':
            return [`${platform}-msvc`];
        default:
            return [platform];
    }
}
/**
 * A path to the worker binary to use instead of the platform's package's, like a local build
 * (`target/debug/safe-image-optimization-worker`), relative to the current directory. It's used
 * even if it doesn't exist, so that a mistake fails instead of using the package.
 */
exports.WORKER_PATH_VARIABLE = 'NEXT_SAFE_IMAGE_OPTIMIZATION_WORKER_PATH';
/**
 * The worker is in the platform's package, unless `WORKER_PATH_VARIABLE` is set. Returns
 * `undefined` if there isn't one for this platform.
 */
function findWorker() {
    const override = process.env[exports.WORKER_PATH_VARIABLE];
    if (override) {
        return { path: (0, node_path_1.resolve)(override), local: true };
    }
    for (const platform of platforms()) {
        try {
            // Keep these requires literal so @vercel/nft and Turbopack can trace the optional packages.
            // Each package's entry point exposes its worker through a traceable filesystem reference;
            // resolving a dynamically constructed package name would omit it from standalone output.
            let path;
            switch (platform) {
                case 'darwin-arm64':
                    path = require('@next/safe-image-optimization-darwin-arm64');
                    break;
                case 'darwin-x64':
                    path = require('@next/safe-image-optimization-darwin-x64');
                    break;
                case 'win32-x64-msvc':
                    path = require('@next/safe-image-optimization-win32-x64-msvc');
                    break;
                case 'win32-arm64-msvc':
                    path = require('@next/safe-image-optimization-win32-arm64-msvc');
                    break;
                case 'linux-x64-gnu':
                    path = require('@next/safe-image-optimization-linux-x64-gnu');
                    break;
                case 'linux-arm64-gnu':
                    path = require('@next/safe-image-optimization-linux-arm64-gnu');
                    break;
                case 'linux-x64-musl':
                    path = require('@next/safe-image-optimization-linux-x64-musl');
                    break;
                case 'linux-arm64-musl':
                    path = require('@next/safe-image-optimization-linux-arm64-musl');
                    break;
                case 'linux-riscv64-gnu':
                    path = require('@next/safe-image-optimization-linux-riscv64-gnu');
                    break;
                default:
                    continue;
            }
            return { path, local: false };
        }
        catch {
            // Optional packages may be absent, or their worker missing. Try the next platform.
            continue;
        }
    }
    return undefined;
}
function signalName(signal) {
    const names = Object.keys(node_os_1.constants.signals);
    return names.find((name) => node_os_1.constants.signals[name] === signal) ?? String(signal);
}
/** For a worker (or fork server) that exited unexpectedly. */
function exitFailure(code, signal) {
    switch (code) {
        case protocol_js_1.EXIT_OUT_OF_MEMORY:
            return (0, protocol_js_1.failure)('ERR_OUT_OF_MEMORY', 'out of memory');
        case protocol_js_1.EXIT_MEMORY_LIMIT:
            return (0, protocol_js_1.failure)('ERR_LIMIT_EXCEEDED', 'Limit exceeded: processing allocated more than limitAllocatorMemoryBytes');
        case protocol_js_1.EXIT_VERSION_MISMATCH:
            return (0, protocol_js_1.failure)('ERR_WORKER_SPAWN', "the worker binary doesn't match the package's version");
        case protocol_js_1.EXIT_SANDBOX_FAILED:
            return (0, protocol_js_1.failure)('ERR_WORKER_SPAWN', 'the worker failed to set up its sandbox');
        default:
            return (0, protocol_js_1.failure)('ERR_WORKER_CRASHED', `the worker crashed (${code === null ? `signal ${signal}` : `exit code ${code}`})`);
    }
}
function ignore() { }
/**
 * Spawns the worker binary, and resolves once it starts. A worker gets pipes for stdin and stdout,
 * and the fork server gets an IPC channel instead (fd 3, see `node_ipc.rs`).
 */
function start(options, forkServer) {
    const memoryLimit = BigInt(options.memoryLimit) > U64_MAX ? U64_MAX : BigInt(options.memoryLimit);
    const args = [
        protocol_js_1.VERSION,
        String(process.pid),
        String(memoryLimit),
        ...(forkServer ? ['--fork-server'] : []),
    ];
    const stderr = options.inheritStderr ? 'inherit' : 'ignore';
    let child;
    try {
        child = (0, node_child_process_1.spawn)(options.workerPath, args, {
            env: process.platform === 'linux' && process.env[IGNORE_SECCOMP_FAILURES] === '1'
                ? { [IGNORE_SECCOMP_FAILURES]: '1' }
                : {},
            stdio: forkServer ? ['ignore', 'ignore', stderr, 'ipc'] : ['pipe', 'pipe', stderr],
            windowsHide: true,
        });
    }
    catch (error) {
        return Promise.resolve((0, protocol_js_1.failure)('ERR_WORKER_SPAWN', `failed to spawn ${options.workerPath}: ${String(error)}`));
    }
    child.stdin?.on('error', ignore);
    child.stdout?.on('error', ignore);
    const exited = new Promise((resolve) => {
        child.once('exit', (code, signal) => resolve(exitFailure(code, signal)));
    });
    return new Promise((resolve) => {
        child.once('spawn', () => resolve({ child, exited }));
        // Also emitted if killing it fails (but not if it already exited).
        child.on('error', (error) => {
            resolve((0, protocol_js_1.failure)('ERR_WORKER_SPAWN', `failed to spawn ${options.workerPath}: ${error.message}`));
        });
    });
}
class SpawnedWorker {
    input;
    output;
    exited;
    #child;
    constructor({ child, exited }) {
        this.#child = child;
        // Child processes' stdio pipes are sockets.
        this.input = child.stdin;
        this.output = child.stdout;
        this.exited = exited;
    }
    kill() {
        // Node doesn't signal a process it has reaped, so this can't hit a reused pid.
        this.#child.kill('SIGKILL');
    }
    ref(ref) {
        for (const handle of [this.#child, this.input, this.output]) {
            if (ref) {
                handle.ref();
            }
            else {
                handle.unref();
            }
        }
    }
}
class ForkedWorker {
    exited;
    #server;
    #id;
    #socket;
    constructor(server, id, socket, exited) {
        this.#server = server;
        this.#id = id;
        this.#socket = socket;
        this.exited = exited;
    }
    get input() {
        return this.#socket;
    }
    get output() {
        return this.#socket;
    }
    kill() {
        this.#server.kill(this.#id);
    }
    ref(ref) {
        if (ref) {
            this.#socket.ref();
        }
        else {
            this.#socket.unref();
        }
    }
}
/**
 * A worker started with `--fork-server`, which forks workers. It never keeps the process alive by
 * itself, and it exits when the process does (when the IPC channel closes).
 */
class ForkServer {
    #child;
    #nextId = 0;
    /** Waiting for `spawned` or `spawnFailed`. */
    #spawns = new Map();
    /** Forked, and not yet reaped. */
    #workers = new Map();
    #exited = false;
    /** Why it was killed, if it stopped responding. */
    #abandoned;
    /** Why it's gone, once it exits. */
    #failure = (0, protocol_js_1.failure)('ERR_WORKER_SPAWN', 'the fork server exited');
    #onExited;
    static async start(options) {
        const started = await start(options, true);
        return 'code' in started ? started : new ForkServer(started);
    }
    constructor({ child, exited }) {
        this.#child = child;
        // Bun has no `channel.unref()`, but there, `child.unref()` covers the channel too.
        child.unref();
        child.channel?.unref?.();
        child.on('message', (reply, socket) => this.#onReply(reply, socket));
        child.on('disconnect', () => this.#abandon());
        this.#onExited = exited.then((exit) => this.#onExit(exit));
    }
    get exited() {
        return this.#exited;
    }
    /** Kills the server, once its workers have exited. Resolves once it has exited too. */
    close() {
        this.#child.kill('SIGKILL');
        return this.#onExited;
    }
    async fork() {
        if (this.#exited) {
            return { failure: this.#failure, serverExited: true };
        }
        const id = this.#nextId++;
        const exited = new Promise((resolve) => this.#workers.set(id, { resolve }));
        const spawn = await new Promise((resolve) => {
            const timer = setTimeout(() => this.#abandon(`the fork server didn't reply in ${SERVER_TIMEOUT_MS}ms`), SERVER_TIMEOUT_MS);
            this.#spawns.set(id, (spawn) => {
                clearTimeout(timer);
                this.#spawns.delete(id);
                resolve(spawn);
            });
            this.#send({ type: 'spawn', id });
        });
        if (spawn === undefined || 'error' in spawn) {
            this.#workers.delete(id);
            if (spawn === undefined) {
                return { failure: this.#failure, serverExited: true };
            }
            return {
                failure: (0, protocol_js_1.failure)('ERR_WORKER_SPAWN', `the fork server ${spawn.error}`),
                serverExited: false,
            };
        }
        spawn.socket.unref();
        spawn.socket.on('error', ignore);
        return { worker: new ForkedWorker(this, id, spawn.socket, exited) };
    }
    /** Does nothing if the worker already exited. */
    kill(id) {
        const worker = this.#workers.get(id);
        if (worker === undefined || worker.timer !== undefined) {
            return;
        }
        this.#send({ type: 'kill', id });
        // If the server doesn't reap it, the server is stuck, so kill the server too. On Linux, that
        // also kills its workers (`PR_SET_PDEATHSIG`).
        worker.timer = setTimeout(() => this.#abandon(`the fork server didn't reap a worker in ${SERVER_TIMEOUT_MS}ms`), SERVER_TIMEOUT_MS);
    }
    #send(message) {
        if (this.#exited) {
            return;
        }
        // Errors (if the channel closed) are handled by `'disconnect'`.
        this.#child.send(message, ignore);
    }
    #onReply(reply, socket) {
        if (reply.type === 'exited') {
            const worker = this.#workers.get(reply.id);
            this.#workers.delete(reply.id);
            clearTimeout(worker?.timer);
            worker?.resolve(exitFailure(reply.code, reply.signal === null ? null : signalName(reply.signal)));
            return;
        }
        const resolve = this.#spawns.get(reply.id);
        if (reply.type === 'spawnFailed') {
            resolve?.({ error: reply.error });
        }
        else if (socket === undefined) {
            this.#abandon("the fork server didn't send a worker's socket");
        }
        else if (resolve === undefined) {
            // It already timed out.
            socket.destroy();
        }
        else {
            resolve({ socket });
        }
    }
    /** Kills the server. Once it exits, the pool starts another. */
    #abandon(reason) {
        this.#abandoned ??= reason;
        this.#child.kill('SIGKILL');
    }
    #onExit(exit) {
        this.#exited = true;
        this.#failure =
            this.#abandoned === undefined ? exit : (0, protocol_js_1.failure)('ERR_WORKER_SPAWN', this.#abandoned);
        for (const resolve of this.#spawns.values()) {
            resolve(undefined);
        }
        const gone = (0, protocol_js_1.failure)('ERR_WORKER_CRASHED', this.#abandoned ?? 'the fork server exited');
        for (const worker of this.#workers.values()) {
            clearTimeout(worker.timer);
            worker.resolve(gone);
        }
        this.#workers.clear();
    }
}
/**
 * Reads a worker process's stdout: `[u64 LE length][response]` frames (see
 * `crates/core/src/protocol.rs`), and empty ones for `decoded`.
 */
class NativeWorker {
    #process;
    #events;
    /** The current request's limit, until it has a response. */
    #maxResponseBytes;
    /** The next frame's length prefix. */
    #header = Buffer.alloc(8);
    #response;
    /** Bytes received of `#header`, or once it's complete, of `#response`. */
    #received = 0;
    constructor(process, events) {
        this.#process = process;
        this.#events = events;
        const closed = () => events.failed(process.exited);
        process.output.on('data', (chunk) => this.#onData(chunk));
        process.output.on('end', closed);
        process.output.on('close', closed);
        process.output.on('error', closed);
        process.input.on('error', closed);
    }
    send(job) {
        this.#maxResponseBytes = job.maxResponseBytes;
        this.#process.input.write(job.frame);
    }
    kill() {
        this.#process.kill();
        this.#process.input.destroy();
        this.#process.output.destroy();
        return this.#process.exited;
    }
    ref(ref) {
        this.#process.ref(ref);
    }
    #onData(chunk) {
        let offset = 0;
        while (offset < chunk.length) {
            const max = this.#maxResponseBytes;
            if (max === undefined) {
                this.#invalid('unexpected data');
                return;
            }
            if (this.#response === undefined) {
                const copied = chunk.copy(this.#header, this.#received, offset);
                offset += copied;
                this.#received += copied;
                if (this.#received < this.#header.length) {
                    return;
                }
                this.#received = 0;
                const length = this.#header.readBigUInt64LE();
                if (length === 0n) {
                    this.#events.decoded();
                    continue;
                }
                if (length > BigInt(max)) {
                    this.#invalid(`${length} bytes exceeds the limit of ${max} bytes`);
                    return;
                }
                try {
                    this.#response = Buffer.allocUnsafe(Number(length));
                }
                catch (error) {
                    this.#invalid(String(error));
                    return;
                }
            }
            const copied = chunk.copy(this.#response, this.#received, offset);
            offset += copied;
            this.#received += copied;
            if (this.#received === this.#response.length) {
                const response = this.#response;
                this.#response = undefined;
                this.#received = 0;
                this.#maxResponseBytes = undefined;
                // Before the pool sees the response, and sends the next request.
                if (offset < chunk.length) {
                    this.#invalid('unexpected data after the response');
                    return;
                }
                this.#events.response(response);
            }
        }
    }
    #invalid(reason) {
        this.#events.failed((0, protocol_js_1.invalidResponse)(reason));
    }
}
class NativeBackend extends worker_pool_js_1.WorkerPool {
    name = 'native';
    #options;
    #forkServer;
    constructor(options) {
        super(options);
        this.#options = options;
    }
    async startWorker(events) {
        const process = await this.#spawn();
        return 'code' in process ? process : new NativeWorker(process, events);
    }
    async workersExited() {
        const server = await this.#forkServer;
        if (server instanceof ForkServer) {
            await server.close();
        }
    }
    async #spawn() {
        if ((this.#options.forkServer ?? true) && process.platform !== 'win32') {
            return this.#fork();
        }
        const started = await start(this.#options, false);
        return 'code' in started ? started : new SpawnedWorker(started);
    }
    async #fork() {
        // Retries once, in case the server exited since the last fork.
        for (let attempt = 0;; attempt++) {
            const fresh = this.#forkServer === undefined;
            const pending = (this.#forkServer ??= ForkServer.start(this.#options));
            const server = await pending;
            const result = server instanceof ForkServer ? await server.fork() : { failure: server, serverExited: true };
            if ('worker' in result) {
                return result.worker;
            }
            if (result.serverExited && this.#forkServer === pending) {
                this.#forkServer = undefined;
            }
            if (!result.serverExited || fresh || attempt > 0) {
                return result.failure;
            }
        }
    }
}
exports.NativeBackend = NativeBackend;
