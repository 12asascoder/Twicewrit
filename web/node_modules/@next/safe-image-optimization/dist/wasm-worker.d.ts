export interface WasmWorkerData {
    module: WebAssembly.Module;
    initialPages: number;
    maximumPages: number;
}
/** A message from the pool. */
export interface WasmRequest {
    request: Uint8Array;
    /** A larger response is treated as a crash. */
    maxResponseBytes: number;
}
/** A message to the pool. */
export type WasmWorkerMessage = 
/** The module decoded a transform's input (`nsio.decoded`), before responding. */
{
    type: 'decoded';
}
/** Without the length prefix. */
 | {
    type: 'response';
    response: Uint8Array;
}
/** The module called `proc_exit`. */
 | {
    type: 'exit';
    code: number;
}
/** The module trapped (e.g. panicked), or returned an invalid response. */
 | {
    type: 'crash';
    reason: string;
};
