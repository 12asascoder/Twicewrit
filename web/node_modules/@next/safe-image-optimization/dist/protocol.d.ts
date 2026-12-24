import type { OutputInfo } from './index.js';
import * as generated from './protocol.generated.js';
import type { LimitOptions, TransformOptions } from './protocol.generated.js';
export type { LimitOptions, ResizeOptions, TransformOptions } from './protocol.generated.js';
export { EXIT_MEMORY_LIMIT, EXIT_OUT_OF_MEMORY, EXIT_SANDBOX_FAILED, EXIT_VERSION_MISMATCH, } from './protocol.generated.js';
/**
 * Options as the caller passed them. The worker validates them (`crates/core/src/request.rs`), and
 * rejects unknown fields with `ERR_INVALID_OPTIONS`.
 */
export type Unchecked<T> = {
    [K in keyof T]?: unknown;
};
/** `Request` in `crates/core/src/request.rs`, which typeshare can't export. Exactly one is set. */
export interface RequestOptions {
    transform?: Unchecked<TransformOptions>;
    metadata?: Unchecked<LimitOptions>;
}
export type RequestKind = keyof RequestOptions;
export interface RunOptions {
    /** The request's kind, which a successful response must match. */
    kind: RequestKind;
    /** Wall time, starting when a worker picks up the request. Omit to wait indefinitely. */
    timeoutMs?: number;
    /**
     * Like `timeoutMs`, but stops once the worker has decoded the input. Metadata requests never
     * finish decoding, so it applies to the whole request.
     */
    decodeTimeoutMs?: number;
    /** A larger response is treated as a crash. */
    maxResponseBytes: number;
    /** Removes the request from the queue, or kills the worker processing it. */
    signal?: AbortSignal;
}
export interface WorkerError {
    code: string;
    message: string;
}
/**
 * Exactly one of `response`, `error`, or `aborted` is set. The backend validates the response with
 * `decodeResponse`, and kills the worker if it's malformed.
 */
export interface RunResult {
    response?: Response;
    error?: WorkerError;
    /** `signal` aborted the request. */
    aborted?: true;
}
export interface Backend {
    readonly name: 'native' | 'wasm';
    /** After `close()` or `destroy()`, resolves with `ERR_POOL_CLOSED`. */
    run(input: Uint8Array, options: string, runOptions: RunOptions): Promise<RunResult>;
    /** Finishes queued and running requests, then stops every worker. Resolves once they've exited. */
    close(): Promise<void>;
    /** Fails queued and running requests with `ERR_POOL_CLOSED`, then like `close()`. */
    destroy(): Promise<void>;
}
/**
 * The package's version. The native worker (its first argument) exits with
 * `EXIT_VERSION_MISMATCH` unless it matches its own, and `findWasm` skips wasm packages from other
 * versions.
 */
export declare const VERSION: string;
export declare function failure(code: string, message: string): WorkerError;
export declare const POOL_CLOSED: WorkerError;
/** The `TypeError` for invalid options, with a `code` like Node's own validation errors. */
export declare function invalidOptions(message: string): TypeError & {
    code: 'ERR_INVALID_OPTIONS';
};
/**
 * The JSON's length, the JSON, and the encoded image. The worker rejects larger images itself, so
 * anything larger means it's misbehaving. `limitOutputBytes` of 0 is no limit.
 */
export declare function maxResponseBytes(limitOutputBytes: number): number;
/**
 * Throws a `TypeError` for values that JSON can't represent, instead of letting `JSON.stringify`
 * turn them into `null` (which means unset) or drop them. `undefined` also means unset.
 */
export declare function encodeOptions(options: RequestOptions): string;
/**
 * `[u64 LE length][input][options JSON][u32 LE length of the JSON]`. The wasm worker skips the
 * length prefix. It's a copy, so that the caller may reuse `input` immediately, and can't change
 * it while it's being sent. Never from Node's shared pool, so its `buffer` can be transferred.
 */
export declare function encodeRequest(input: Uint8Array, options: string): Buffer;
export declare class InvalidResponseError extends Error {
}
export type Response = {
    kind: 'transform';
    data: Buffer;
    info: OutputInfo;
} | ({
    kind: 'metadata';
} & generated.MetadataResponse) | ({
    kind: 'error';
} & generated.ErrorResponse);
/**
 * Splits the response (without the native worker's length prefix) into its JSON (a
 * `generated.Response`) and data. Throws an `InvalidResponseError` if it's malformed, or if it's
 * neither an error nor a response to a `kind` request.
 */
export declare function decodeResponse(response: Uint8Array, kind: RequestKind): Response;
/** For a malformed response. The backend kills the worker that sent it. */
export declare function invalidResponse(reason: string): WorkerError;
