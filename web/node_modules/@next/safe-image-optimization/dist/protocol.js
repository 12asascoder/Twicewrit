"use strict";
// The worker protocol (see `crates/core/src/protocol.rs`). Requests are built by `encodeRequest()`,
// from `input` and `encodeOptions()`. Responses come from a worker, so they're untrusted, and parsed
// defensively by the pool (`decodeResponse()`, in `worker-pool.ts`), which kills a worker that
// sends a malformed one.
//
// The request options and protocol constants are generated from the Rust code
// (`protocol.generated.ts`, by `pnpm generate`).
var __createBinding = (this && this.__createBinding) || (Object.create ? (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    var desc = Object.getOwnPropertyDescriptor(m, k);
    if (!desc || ("get" in desc ? !m.__esModule : desc.writable || desc.configurable)) {
      desc = { enumerable: true, get: function() { return m[k]; } };
    }
    Object.defineProperty(o, k2, desc);
}) : (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    o[k2] = m[k];
}));
var __setModuleDefault = (this && this.__setModuleDefault) || (Object.create ? (function(o, v) {
    Object.defineProperty(o, "default", { enumerable: true, value: v });
}) : function(o, v) {
    o["default"] = v;
});
var __importStar = (this && this.__importStar) || (function () {
    var ownKeys = function(o) {
        ownKeys = Object.getOwnPropertyNames || function (o) {
            var ar = [];
            for (var k in o) if (Object.prototype.hasOwnProperty.call(o, k)) ar[ar.length] = k;
            return ar;
        };
        return ownKeys(o);
    };
    return function (mod) {
        if (mod && mod.__esModule) return mod;
        var result = {};
        if (mod != null) for (var k = ownKeys(mod), i = 0; i < k.length; i++) if (k[i] !== "default") __createBinding(result, mod, k[i]);
        __setModuleDefault(result, mod);
        return result;
    };
})();
Object.defineProperty(exports, "__esModule", { value: true });
exports.InvalidResponseError = exports.POOL_CLOSED = exports.VERSION = exports.EXIT_VERSION_MISMATCH = exports.EXIT_SANDBOX_FAILED = exports.EXIT_OUT_OF_MEMORY = exports.EXIT_MEMORY_LIMIT = void 0;
exports.failure = failure;
exports.invalidOptions = invalidOptions;
exports.maxResponseBytes = maxResponseBytes;
exports.encodeOptions = encodeOptions;
exports.encodeRequest = encodeRequest;
exports.decodeResponse = decodeResponse;
exports.invalidResponse = invalidResponse;
const generated = __importStar(require("./protocol.generated.js"));
var protocol_generated_js_1 = require("./protocol.generated.js");
Object.defineProperty(exports, "EXIT_MEMORY_LIMIT", { enumerable: true, get: function () { return protocol_generated_js_1.EXIT_MEMORY_LIMIT; } });
Object.defineProperty(exports, "EXIT_OUT_OF_MEMORY", { enumerable: true, get: function () { return protocol_generated_js_1.EXIT_OUT_OF_MEMORY; } });
Object.defineProperty(exports, "EXIT_SANDBOX_FAILED", { enumerable: true, get: function () { return protocol_generated_js_1.EXIT_SANDBOX_FAILED; } });
Object.defineProperty(exports, "EXIT_VERSION_MISMATCH", { enumerable: true, get: function () { return protocol_generated_js_1.EXIT_VERSION_MISMATCH; } });
/**
 * The package's version. The native worker (its first argument) exits with
 * `EXIT_VERSION_MISMATCH` unless it matches its own, and `findWasm` skips wasm packages from other
 * versions.
 */
exports.VERSION = require('../package.json').version;
function failure(code, message) {
    return { code, message };
}
exports.POOL_CLOSED = failure('ERR_POOL_CLOSED', 'the pool is closed');
/** The `TypeError` for invalid options, with a `code` like Node's own validation errors. */
function invalidOptions(message) {
    return Object.assign(new TypeError(message), { code: 'ERR_INVALID_OPTIONS' });
}
const FORMATS = Object.values(generated.InputFormat);
const OUTPUT_FORMATS = Object.values(generated.OutputFormat);
const ERROR_CODES = Object.values(generated.ErrorCode);
/**
 * The JSON's length, the JSON, and the encoded image. The worker rejects larger images itself, so
 * anything larger means it's misbehaving. `limitOutputBytes` of 0 is no limit.
 */
function maxResponseBytes(limitOutputBytes) {
    return limitOutputBytes === 0
        ? Number.MAX_SAFE_INTEGER
        : 4 + generated.MAX_JSON_BYTES + limitOutputBytes;
}
/**
 * Throws a `TypeError` for values that JSON can't represent, instead of letting `JSON.stringify`
 * turn them into `null` (which means unset) or drop them. `undefined` also means unset.
 */
function encodeOptions(options) {
    return JSON.stringify(options, (key, value) => {
        if (typeof value === 'number' && !Number.isFinite(value)) {
            throw invalidOptions(`Expected a finite number for ${key} but received ${value}`);
        }
        if (typeof value === 'bigint' || typeof value === 'function' || typeof value === 'symbol') {
            throw invalidOptions(`Expected a JSON value for ${key} but received a ${typeof value}`);
        }
        return value;
    });
}
/**
 * `[u64 LE length][input][options JSON][u32 LE length of the JSON]`. The wasm worker skips the
 * length prefix. It's a copy, so that the caller may reuse `input` immediately, and can't change
 * it while it's being sent. Never from Node's shared pool, so its `buffer` can be transferred.
 */
function encodeRequest(input, options) {
    const json = Buffer.from(options);
    const length = input.length + json.length + 4;
    const frame = Buffer.allocUnsafeSlow(8 + length);
    frame.writeBigUInt64LE(BigInt(length));
    frame.set(input, 8);
    json.copy(frame, 8 + input.length);
    frame.writeUInt32LE(json.length, 8 + input.length + json.length);
    return frame;
}
class InvalidResponseError extends Error {
}
exports.InvalidResponseError = InvalidResponseError;
// Checks for the untrusted JSON. They never include the worker's values in their messages.
function object(value, name) {
    if (typeof value !== 'object' || value === null || Array.isArray(value)) {
        throw new InvalidResponseError(`${name} is not an object`);
    }
    return value;
}
function integer(value, name, min, max) {
    if (typeof value !== 'number' || !Number.isInteger(value) || value < min || value > max) {
        throw new InvalidResponseError(`invalid ${name}`);
    }
    return value;
}
function boolean(value, name) {
    if (typeof value !== 'boolean') {
        throw new InvalidResponseError(`invalid ${name}`);
    }
    return value;
}
function oneOf(value, name, allowed) {
    if (!allowed.includes(value)) {
        throw new InvalidResponseError(`invalid ${name}`);
    }
    return value;
}
const U32_MAX = 0xffffffff;
/**
 * Splits the response (without the native worker's length prefix) into its JSON (a
 * `generated.Response`) and data. Throws an `InvalidResponseError` if it's malformed, or if it's
 * neither an error nor a response to a `kind` request.
 */
function decodeResponse(response, kind) {
    if (response.length < 4) {
        throw new InvalidResponseError(`truncated response (${response.length} bytes)`);
    }
    const jsonLength = new DataView(response.buffer, response.byteOffset, 4).getUint32(0, true);
    if (jsonLength > generated.MAX_JSON_BYTES) {
        throw new InvalidResponseError(`the JSON is ${jsonLength} bytes`);
    }
    const jsonEnd = 4 + jsonLength;
    if (jsonEnd > response.length) {
        throw new InvalidResponseError(`truncated response (${response.length} bytes)`);
    }
    let json;
    try {
        json = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(response.subarray(4, jsonEnd)));
    }
    catch {
        throw new InvalidResponseError('invalid JSON');
    }
    const { type, meta: untrusted } = object(json, 'the response');
    if (type !== kind && type !== 'error') {
        throw new InvalidResponseError(`invalid response type for a ${kind} request`);
    }
    const meta = object(untrusted, 'meta');
    // Only transforms send data.
    if (type !== 'transform' && jsonEnd !== response.length) {
        throw new InvalidResponseError('unexpected data after the JSON');
    }
    switch (type) {
        case 'transform': {
            const data = Buffer.from(response.buffer, response.byteOffset + jsonEnd, response.length - jsonEnd);
            const info = {
                format: oneOf(meta.format, 'format', OUTPUT_FORMATS),
                width: integer(meta.width, 'width', 0, U32_MAX),
                height: integer(meta.height, 'height', 0, U32_MAX),
                channels: integer(meta.channels, 'channels', 1, 4),
            };
            return { kind: type, data, info };
        }
        case 'metadata':
            return {
                kind: type,
                format: oneOf(meta.format, 'format', FORMATS),
                width: integer(meta.width, 'width', 0, U32_MAX),
                height: integer(meta.height, 'height', 0, U32_MAX),
                hasAlpha: boolean(meta.hasAlpha, 'hasAlpha'),
                orientation: integer(meta.orientation, 'orientation', 1, 8),
                hasProfile: boolean(meta.hasProfile, 'hasProfile'),
            };
        case 'error':
            if (typeof meta.message !== 'string') {
                throw new InvalidResponseError('invalid message');
            }
            return { kind: type, code: oneOf(meta.code, 'code', ERROR_CODES), message: meta.message };
        default:
            throw new InvalidResponseError('invalid response type');
    }
}
/** For a malformed response. The backend kills the worker that sent it. */
function invalidResponse(reason) {
    return { code: 'ERR_WORKER_CRASHED', message: `the worker sent an invalid response: ${reason}` };
}
