import type { Backend, RequestKind, RunOptions, RunResult, WorkerError } from './protocol.js';
export interface WorkerPoolOptions {
    maxWorkers: number;
    /** With 0, or over `MAX_TIMEOUT_MS`, idle workers never exit. */
    idleTimeoutMs: number;
    /** Responses before a worker is killed, or 0 for no limit. */
    maxImagesPerWorker: number;
}
/** A request, as the backend's workers see it. */
export interface Job {
    /** From `encodeRequest()`. */
    readonly frame: Buffer;
    readonly kind: RequestKind;
    /** A larger response is treated as a crash. */
    readonly maxResponseBytes: number;
}
/** A worker, from `WorkerPool.startWorker()`. */
export interface PoolWorker {
    /** Sends a request. A worker only gets another once it has responded. */
    send(job: Job): void;
    /** Safe to call at any time, even after it exits. Resolves once it has exited. */
    kill(): Promise<unknown>;
    /** Whether the worker keeps the process alive. */
    ref(ref: boolean): void;
}
/** How a worker reports to the pool. Calls after the pool killed it are ignored. */
export interface WorkerEvents {
    /** The worker decoded a transform's input, before responding. */
    decoded(): void;
    /** Without the native worker's length prefix. The pool validates it. */
    response(response: Uint8Array): void;
    /** The worker exited, crashed, or misbehaved. The pool kills it, and fails its request. */
    failed(error: WorkerError | Promise<WorkerError>): void;
}
export declare abstract class WorkerPool<W extends PoolWorker> implements Backend {
    #private;
    abstract readonly name: 'native' | 'wasm';
    constructor(options: WorkerPoolOptions);
    /** Starts a worker, which reports to `events`. */
    protected abstract startWorker(events: WorkerEvents): Promise<W | WorkerError>;
    /** While closing, once every worker has exited. */
    protected workersExited(): Promise<void>;
    run(input: Uint8Array, options: string, { kind, timeoutMs, decodeTimeoutMs, maxResponseBytes, signal }: RunOptions): Promise<RunResult>;
    close(): Promise<void>;
    destroy(): Promise<void>;
}
