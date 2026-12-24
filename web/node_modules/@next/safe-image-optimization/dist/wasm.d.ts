import { Worker } from 'node:worker_threads';
import type { WorkerError } from './protocol.js';
import { WorkerPool } from './worker-pool.js';
import type { Job, PoolWorker, WorkerEvents, WorkerPoolOptions } from './worker-pool.js';
export interface WasmOptions extends WorkerPoolOptions {
    wasmPath: string;
    /** The maximum size of each instance's memory, or 0 for no limit (the most wasm32 can address). */
    memoryLimit: number;
}
/** The package with the wasm module, which isn't in the main package, like sharp's `@img/sharp-wasm32`. */
export declare const WASM_PACKAGE = "@next/safe-image-optimization-wasm32";
/**
 * A path to the wasm module to use instead of `WASM_PACKAGE`'s, like a local build
 * (`target/wasm32-wasip1/debug/nsio_wasm.wasm`), relative to the current directory. It's used even
 * if it doesn't exist, so that a mistake fails instead of using the package.
 */
export declare const WASM_PATH_VARIABLE = "NEXT_SAFE_IMAGE_OPTIMIZATION_WASM_PATH";
/**
 * The wasm module is in `WASM_PACKAGE` (or its copies), unless `WASM_PATH_VARIABLE` is set. A
 * package must have the main package's version: package managers don't enforce the optional peer's
 * pinned version. Returns `mismatched` (like `name@version`) if every installed package is from
 * another version, and `undefined` if none is installed.
 */
export declare function findWasm(): {
    path: string;
} | {
    mismatched: string;
} | undefined;
/** A worker thread, running an instance of the module (`wasm-worker.ts`). */
declare class WasmWorker implements PoolWorker {
    #private;
    constructor(worker: Worker, events: WorkerEvents);
    send({ frame, maxResponseBytes }: Job): void;
    kill(): Promise<number>;
    ref(ref: boolean): void;
}
export declare class WasmBackend extends WorkerPool<WasmWorker> {
    #private;
    readonly name = "wasm";
    constructor(options: WasmOptions);
    protected startWorker(events: WorkerEvents): Promise<WasmWorker | WorkerError>;
}
export {};
