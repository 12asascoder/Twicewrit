"use strict";
Object.defineProperty(exports, "__esModule", {
    value: true
});
0 && (module.exports = {
    agentFeedbackInstructionsCli: null,
    loadAgentFeedbackInstructions: null
});
function _export(target, all) {
    for(var name in all)Object.defineProperty(target, name, {
        enumerable: true,
        get: all[name]
    });
}
_export(exports, {
    agentFeedbackInstructionsCli: function() {
        return agentFeedbackInstructionsCli;
    },
    loadAgentFeedbackInstructions: function() {
        return loadAgentFeedbackInstructions;
    }
});
const _promises = require("fs/promises");
const _fs = require("fs");
const _path = /*#__PURE__*/ _interop_require_default(require("path"));
const _env = require("@next/env");
const _agentfeedbackstatus = require("./agent-feedback-status");
const _ciinfo = require("../../server/ci-info");
const _storage = require("../../telemetry/storage");
function _interop_require_default(obj) {
    return obj && obj.__esModule ? obj : {
        default: obj
    };
}
const AGENT_FEEDBACK_PROTOCOL_PATH = _path.default.join(__dirname, '../../agent-feedback/protocol.md');
const MAX_DOTENV_FILE_SIZE = 1024 * 1024;
const DRY_RUN_INSTRUCTIONS = `# Dry run

Use the protocol below to prepare each qualifying report draft and encode its review URL, but do not open a browser tab. Print each review URL for inspection instead. Do not clear the feedback candidate queue or mark the reporting pass complete.

`;
async function loadAgentFeedbackInstructions(options = {}, isEnabled = _agentfeedbackstatus.isAgentFeedbackEnabled, readProtocol = ()=>(0, _promises.readFile)(AGENT_FEEDBACK_PROTOCOL_PATH, 'utf8'), isLocallyEnabled = isAgentFeedbackLocallyEnabled) {
    if (!options.dryRun && (!isLocallyEnabled() || !await isEnabled())) {
        return null;
    }
    try {
        const protocol = await readProtocol();
        return options.dryRun ? `${DRY_RUN_INSTRUCTIONS}${protocol}` : protocol;
    } catch  {
        return null;
    }
}
function isAgentFeedbackLocallyEnabled() {
    if (_ciinfo.isCI) return false;
    const dir = process.cwd();
    // Resolve saved preferences before project dotenv settings can change their
    // storage location (for example, through XDG_CONFIG_HOME).
    if (!new _storage.Telemetry({
        distDir: _path.default.join(dir, '.next'),
        skipNotify: true
    }).isEnabled) {
        return false;
    }
    const originalEnv = {
        ...process.env
    };
    try {
        const envFiles = readAgentFeedbackEnvFiles(dir);
        if (envFiles === null) return false;
        // Use Node's native environment so dotenv retains case-insensitive keys on
        // Windows. Restore it synchronously before any remote gate request.
        let parseFailed = false;
        const [env] = (0, _env.processEnv)(envFiles, dir, {
            info () {},
            error () {
                parseFailed = true;
            }
        }, true);
        return !parseFailed && !env.NEXT_TELEMETRY_DISABLED;
    } finally{
        for (const key of Object.keys(process.env)){
            if (!Object.prototype.hasOwnProperty.call(originalEnv, key)) {
                delete process.env[key];
            }
        }
        Object.assign(process.env, originalEnv);
    }
}
function readAgentFeedbackEnvFiles(dir) {
    const mode = process.env.NODE_ENV === 'test' ? 'test' : 'development';
    const names = [
        `.env.${mode}.local`,
        ...mode === 'test' ? [] : [
            '.env.local'
        ],
        `.env.${mode}`,
        '.env'
    ];
    const files = [];
    try {
        for (const name of names){
            const file = _path.default.join(dir, name);
            // The general dotenv loader follows symlinks and accepts named pipes.
            // This read-only CLI must not follow a link to a network share or block
            // on a special file before deciding whether feedback is allowed.
            const stats = (0, _fs.lstatSync)(file, {
                throwIfNoEntry: false
            });
            if (!stats) continue;
            if (!stats.isFile() || stats.size > MAX_DOTENV_FILE_SIZE) return null;
            const fd = (0, _fs.openSync)(file, _fs.constants.O_RDONLY | _fs.constants.O_NOFOLLOW | _fs.constants.O_NONBLOCK);
            try {
                const openedStats = (0, _fs.fstatSync)(fd);
                if (!openedStats.isFile() || openedStats.dev !== stats.dev || openedStats.ino !== stats.ino || openedStats.size > MAX_DOTENV_FILE_SIZE) {
                    return null;
                }
                // Read at most one byte beyond the limit, even if the file grows.
                const buffer = Buffer.alloc(MAX_DOTENV_FILE_SIZE + 1);
                let bytes = 0;
                while(bytes < buffer.length){
                    const count = (0, _fs.readSync)(fd, buffer, bytes, buffer.length - bytes, null);
                    if (count === 0) break;
                    bytes += count;
                }
                if (bytes > MAX_DOTENV_FILE_SIZE) return null;
                files.push({
                    path: name,
                    contents: buffer.toString('utf8', 0, bytes),
                    env: {}
                });
            } finally{
                (0, _fs.closeSync)(fd);
            }
        }
        return files;
    } catch  {
        // An unreadable or unsafe dotenv file cannot establish permission to send
        // a request. Leave feedback disabled instead of following another path.
        return null;
    }
}
async function agentFeedbackInstructionsCli(options = {}, loadInstructions = loadAgentFeedbackInstructions) {
    try {
        const instructions = await loadInstructions(options);
        if (instructions) {
            process.stdout.write(instructions);
        }
    } catch  {
        process.stderr.write('Unable to check whether Next.js agent feedback is enabled. Rerun this command with network access.\n');
        process.exitCode = 1;
    }
}

//# sourceMappingURL=agent-feedback-instructions.js.map