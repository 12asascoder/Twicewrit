import type { Socket } from 'node:net';
import type { WorkerError } from './protocol.js';
import { WorkerPool } from './worker-pool.js';
import type { Job, PoolWorker, WorkerEvents, WorkerPoolOptions } from './worker-pool.js';
export interface NativeOptions extends WorkerPoolOptions {
    workerPath: string;
    /** Each worker's `RLIMIT_DATA` in bytes (Linux only), or 0 for no limit. */
    memoryLimit: number;
    /** Fork workers from a fork server, instead of spawning each one (unix only). Default: `true`. */
    forkServer?: boolean;
    /** Show the workers' stderr, instead of discarding it. Default: `false`. */
    inheritStderr?: boolean;
}
/**
 * A path to the worker binary to use instead of the platform's package's, like a local build
 * (`target/debug/safe-image-optimization-worker`), relative to the current directory. It's used
 * even if it doesn't exist, so that a mistake fails instead of using the package.
 */
export declare const WORKER_PATH_VARIABLE = "NEXT_SAFE_IMAGE_OPTIMIZATION_WORKER_PATH";
export interface WorkerBinary {
    path: string;
    /** From `WORKER_PATH_VARIABLE`, instead of the platform's package. */
    local: boolean;
}
/**
 * The worker is in the platform's package, unless `WORKER_PATH_VARIABLE` is set. Returns
 * `undefined` if there isn't one for this platform.
 */
export declare function findWorker(): WorkerBinary | undefined;
/** A worker process, spawned or forked. */
interface WorkerProcess {
    readonly input: Socket;
    readonly output: Socket;
    /** Resolves when it exits, with how to report that. */
    readonly exited: Promise<WorkerError>;
    /** Safe to call at any time, even after it exits. */
    kill(): void;
    /** Whether the worker keeps the process alive. */
    ref(ref: boolean): void;
}
/**
 * Reads a worker process's stdout: `[u64 LE length][response]` frames (see
 * `crates/core/src/protocol.rs`), and empty ones for `decoded`.
 */
declare class NativeWorker implements PoolWorker {
    #private;
    constructor(process: WorkerProcess, events: WorkerEvents);
    send(job: Job): void;
    kill(): Promise<WorkerError>;
    ref(ref: boolean): void;
}
export declare class NativeBackend extends WorkerPool<NativeWorker> {
    #private;
    readonly name = "native";
    constructor(options: NativeOptions);
    protected startWorker(events: WorkerEvents): Promise<NativeWorker | WorkerError>;
    protected workersExited(): Promise<void>;
}
export {};
