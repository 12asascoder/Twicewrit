"use strict";
Object.defineProperty(exports, "__esModule", {
    value: true
});
0 && (module.exports = {
    agentFeedbackReviewUrl: null,
    nextFeedback: null,
    openAgentFeedbackReviewForm: null,
    resolveAgentFeedbackReport: null
});
function _export(target, all) {
    for(var name in all)Object.defineProperty(target, name, {
        enumerable: true,
        get: all[name]
    });
}
_export(exports, {
    agentFeedbackReviewUrl: function() {
        return agentFeedbackReviewUrl;
    },
    nextFeedback: function() {
        return nextFeedback;
    },
    openAgentFeedbackReviewForm: function() {
        return openAgentFeedbackReviewForm;
    },
    resolveAgentFeedbackReport: function() {
        return resolveAgentFeedbackReport;
    }
});
const _stream = require("stream");
const _crossspawn = /*#__PURE__*/ _interop_require_default(require("next/dist/compiled/cross-spawn"));
const _zod = require("next/dist/compiled/zod");
function _interop_require_default(obj) {
    return obj && obj.__esModule ? obj : {
        default: obj
    };
}
const AGENT_FEEDBACK_REVIEW_URL = 'https://nextjs.org/agent-feedback#report=';
const MAX_AGENT_FEEDBACK_INPUT_BYTES = 16 * 1024;
const AGENT_FEEDBACK_INPUT_TIMEOUT_MS = 5000;
const agentFeedbackReportFields = {
    triggerReason: _zod.z.enum([
        'unexpected-behavior',
        'documentation-mismatch',
        'misleading-error',
        'repeated-failed-approach',
        'non-obvious-workaround'
    ]),
    title: _zod.z.string().min(1).max(100),
    setup: _zod.z.object({
        mode: _zod.z.enum([
            'development',
            'production-build',
            'production-server',
            'test'
        ]),
        bundler: _zod.z.enum([
            'turbopack',
            'webpack',
            'unknown'
        ]),
        relevantFeatures: _zod.z.array(_zod.z.string().min(1).max(32)).max(3).optional()
    }).strict(),
    steps: _zod.z.array(_zod.z.string().min(1).max(240)).min(1).max(4),
    observed: _zod.z.array(_zod.z.string().min(1).max(160)).min(1).max(3),
    expected: _zod.z.string().min(1).max(200),
    comparison: _zod.z.string().min(1).max(180).optional(),
    frequency: _zod.z.enum([
        'once',
        'reproduced'
    ]),
    outcome: _zod.z.enum([
        'blocked',
        'worked-around',
        'resolved'
    ]),
    nextVersion: _zod.z.string().min(1).max(64),
    agent: _zod.z.string().min(1).max(64)
};
const agentFeedbackReportSchema = _zod.z.discriminatedUnion('schemaVersion', [
    _zod.z.object({
        ...agentFeedbackReportFields,
        schemaVersion: _zod.z.literal(5)
    }).strict(),
    _zod.z.object({
        ...agentFeedbackReportFields,
        schemaVersion: _zod.z.literal(6),
        agentVersion: _zod.z.string().min(1).max(64),
        model: _zod.z.string().min(1).max(100),
        reasoningEffort: _zod.z.enum([
            'none',
            'minimal',
            'low',
            'medium',
            'high',
            'xhigh',
            'max',
            'unknown'
        ])
    }).strict()
]);
async function readFeedbackInput(input) {
    const abortController = new AbortController();
    const timeout = setTimeout(()=>abortController.abort(), AGENT_FEEDBACK_INPUT_TIMEOUT_MS);
    let report = '';
    let inputBytes = 0;
    input.setEncoding('utf8');
    (0, _stream.addAbortSignal)(abortController.signal, input);
    try {
        for await (const chunk of input){
            const value = typeof chunk === 'string' ? chunk : chunk.toString('utf8');
            inputBytes += Buffer.byteLength(value);
            if (inputBytes > MAX_AGENT_FEEDBACK_INPUT_BYTES) {
                throw new Error(`The agent feedback report must not exceed ${MAX_AGENT_FEEDBACK_INPUT_BYTES} bytes.`);
            }
            report += value;
        }
    } catch (error) {
        if (abortController.signal.aborted) {
            throw new Error('Timed out waiting for the agent feedback report on standard input.', {
                cause: error
            });
        }
        throw error;
    } finally{
        clearTimeout(timeout);
    }
    return report.trim();
}
async function resolveAgentFeedbackReport(encodedReport, input = process.stdin) {
    if (encodedReport !== undefined) return encodedReport;
    if (input.isTTY) {
        throw new Error('Provide an agent feedback report as an argument or pipe it through standard input.');
    }
    const report = await readFeedbackInput(input);
    if (!report) {
        throw new Error('No agent feedback report was provided through standard input.');
    }
    return report;
}
function agentFeedbackReviewUrl(encodedReport) {
    if (!/^[A-Za-z0-9_-]+$/.test(encodedReport)) {
        throw new Error('The report must be unpadded base64url.');
    }
    let report;
    try {
        const decoded = Buffer.from(encodedReport, 'base64url');
        if (decoded.toString('base64url') !== encodedReport) {
            throw new Error('non-canonical base64url');
        }
        report = JSON.parse(decoded.toString('utf8'));
    } catch  {
        throw new Error('The report must contain base64url-encoded JSON.');
    }
    if (typeof report !== 'object' || report === null || !('schemaVersion' in report) || report.schemaVersion !== 5 && report.schemaVersion !== 6) {
        throw new Error('The report must use agent feedback schema version 5 or 6.');
    }
    if (!agentFeedbackReportSchema.safeParse(report).success) {
        throw new Error(`The report must match agent feedback schema version ${report.schemaVersion}.`);
    }
    return `${AGENT_FEEDBACK_REVIEW_URL}${encodedReport}`;
}
function reviewFormCommand(url, platform) {
    if (platform === 'darwin') return {
        command: 'open',
        args: [
            url
        ]
    };
    if (platform === 'win32') {
        return {
            command: process.env.ComSpec || 'cmd.exe',
            args: [
                '/d',
                '/s',
                '/c',
                'start',
                '""',
                `"${url}"`
            ],
            windowsVerbatimArguments: true
        };
    }
    return {
        command: 'xdg-open',
        args: [
            url
        ]
    };
}
function openAgentFeedbackReviewForm(url, platform = process.platform, spawnReviewForm = _crossspawn.default) {
    const { command, args, windowsVerbatimArguments } = reviewFormCommand(url, platform);
    const child = spawnReviewForm(command, args, {
        detached: true,
        stdio: 'ignore',
        ...windowsVerbatimArguments && {
            windowsVerbatimArguments
        }
    });
    return new Promise((resolve, reject)=>{
        child.once('error', reject);
        child.once('spawn', ()=>{
            child.unref();
            resolve();
        });
    });
}
async function nextFeedback(encodedReport, options = {}, openReviewForm = openAgentFeedbackReviewForm, input = process.stdin) {
    let url;
    try {
        const report = await resolveAgentFeedbackReport(encodedReport, input);
        url = agentFeedbackReviewUrl(report);
    } catch (error) {
        process.stderr.write(`${error instanceof Error ? error.message : 'Invalid agent feedback report.'}\n`);
        process.exitCode = 1;
        return;
    }
    process.stdout.write(`${url}\n`);
    if (options.dryRun) return;
    try {
        await openReviewForm(url);
    } catch  {
        process.stderr.write('Unable to open the agent feedback review form. Use the URL printed above.\n');
    }
}

//# sourceMappingURL=agent-feedback.js.map