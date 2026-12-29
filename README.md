<div align="center">

<img src="docs/assets/banner.svg" alt="Twicewrit. Every action, verified." width="100%">

<br>

[![ci](https://github.com/12asascoder/Twicewrit/actions/workflows/ci.yml/badge.svg)](https://github.com/12asascoder/Twicewrit/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.13-3776AB?logo=python&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000?logo=nextdotjs)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Postgres](https://img.shields.io/badge/Postgres-row%20level%20security-4169E1?logo=postgresql&logoColor=white)
[![License](https://img.shields.io/badge/license-see%20LICENSE-0869ed)](LICENSE)

[**Quick start**](#quick-start) · [**Screens**](#screens) · [**How it works**](#how-it-works) · [**Security**](#security-self-check) · [**Status**](#status) · [**Docs**](#documentation)

</div>

---

**Twicewrit** is an IT service desk for many companies, where an AI agent can change tickets and every change has to prove itself. Under it runs the **Verified Execution Pipeline (VEP)**, a deterministic safety layer whose goal is that no incorrect or unverified state change goes undetected, within the bounds in [Limitations](#limitations).

<div align="center">
<img src="docs/assets/pipeline.svg" alt="Animated pipeline: guard, consensus, dry run, approval, commit, oracle, verify, ledger" width="100%">
</div>

Consensus runs on high-risk calls only, and approval only where company policy asks for it.

## Highlights

| | |
|---|---|
| 🏢 **Multi-tenant** | Company isolation checked by the API and backed by Postgres row level security |
| 🔐 **Roles** | Owner, admin, IT manager, engineer, employee, auditor, from one permission matrix |
| 👀 **Preview first** | Every write is dry-run and compared with what was intended |
| 🧑‍⚖️ **Two-person approval** | Sensitive changes wait for someone other than the requester |
| 🔁 **Self-checking** | A shadow oracle re-does each change and rolls back where it can, or escalates |
| 🧾 **Tamper-evident** | A hash-chained ledger per company |
| 🔎 **System scan** | Scheduled checks on records and registered assets; an admin turns findings into tickets |
| 🛡️ **Self-check** | The scan also looks for weaknesses an attacker could use in Twicewrit itself ([what it checks](#security-self-check)) |
| 🔑 **Local sign-in** | Authenticator codes, recovery codes, passkeys and sign out everywhere, kept on your computer |
| 📄 **Reports** | One-page operations report, saved as PDF |
| 🪤 **Decoy firewall** | A [standalone proxy](firewall/README.md) that sends suspicious clients to invented data |
| 🧠 **Own model** | A locally served, fine-tunable model; OpenAI is an off-by-default emergency fallback |

## Screens

<div align="center">
<img src="docs/assets/demo.png" alt="Recording of the app: sign in, scan the system, approve a ticket, open the report" width="100%">
<br><sub>Live walkthrough: sign in, scan, approve a ticket, open the report.</sub>
</div>

<br>

<div align="center">
<img src="docs/assets/overview.png" alt="Workspace overview" width="100%">
</div>

| Sign in | Tickets |
|:-:|:-:|
| <img src="docs/assets/login.png" alt="Sign-in page in demo mode"> | <img src="docs/assets/tickets.png" alt="Ticket list"> |
| **AI console** | **Verification ledger** |
| <img src="docs/assets/console.png" alt="AI console with the 3D verification engine"> | <img src="docs/assets/ledger.png" alt="Hash-chained ledger"> |

<sub>Real screenshots of the local demo with fictional companies.</sub>

## AEGIS

A gateway in front of your applications with sandboxed decoys, incidents and versioned policy, managed from the same dashboard. Run `make aegis-demo` to try it. See [architecture](docs/aegis/ARCHITECTURE.md), [threat model](docs/aegis/THREAT_MODEL.md) and [what is and is not built](docs/IMPLEMENTATION_STATUS.md).

## Security self-check

Run a scan from the **System scan** page (or wait for the schedule). Findings stay pending until an admin turns them into tickets or rejects them. It only reads; it sends nothing to other machines and changes nothing.

| Always checked | Also checked with `TW_HOST_CHECKS=1` (`make api` sets it) |
|---|---|
| Administrators with a local account and no second factor | Twicewrit ports that other machines can reach |
| A firewall gateway that is offline or only monitoring | Key and password files other users of the computer can read |
| | Secrets written in the source or committed to git, secret files served by the web app |
| | Demo sign-in left on, Postgres accepting connections without a password |

Use `TW_HOST_CHECKS=1` only on a computer you run yourself: every company's admins see the results. No findings means these weaknesses were not found, not that the system is secure.

## Signing in

`make auth` runs a sign-in service that answers this computer only. Create an account, then open **Account security** in the sidebar to add authenticator codes or a passkey. Passkeys work on `http://localhost`. Lost access: `python -m localauth reset <email>`.

## Product page and early access

`http://localhost:3000/product` is a scroll-through 3D tour with an interactive walkthrough and an early access form. It is also published as a static site at [12asascoder.github.io/Twicewrit](https://12asascoder.github.io/Twicewrit/), where requests go through email or GitHub issues instead of the form.

Locally, requests are stored in your own database, and no signed-in user can read them. List them as CSV, or delete one:

```bash
.venv/bin/python -m server.early_access
.venv/bin/python -m server.early_access --delete someone@example.com
```

## Quick start

**The service desk** (macOS with Homebrew Postgres, no Docker):

```bash
make setup
make db seed-platform
make api        # terminal 1, http://localhost:8000
make auth       # terminal 2, local sign-in on :8098
make web        # terminal 3, http://localhost:3000 → "Try the demo"
```

**The pipeline alone**, with no model, gateway or API key:

```bash
make seed
make demo       # dry-run diff, oracle verdict, ledger
make demo-bug   # injects a backend bug; VEP catches it and rolls back
make test       # ruff, mypy --strict on vep/, offline tests
```

**The command-line agent** with our own MCP server and model:

```bash
pip install -r requirements-train.txt   # mlx-lm, Apple Silicon
make train-data train                   # downloads the base model, then fine-tunes it
make serve          # terminal 1: MCP server on :8090
make serve-model    # terminal 2: model on :8095
make agent          # terminal 3, with VEP_MCP_URL=http://127.0.0.1:8090/mcp in .env
```

## How it works

<img src="docs/assets/architecture.svg" alt="Architecture: web app and CLI agent change data only through the Verified Execution Pipeline" width="100%">

| Part | Primary | Backup |
|---|---|---|
| MCP server | `make serve` (`backend/server.py`, port 8090) | Graftcode gg (`make gateway`), only when ours is unreachable and `GG_MCP_URL` is set |
| Model | our own local model (`make serve-model`, port 8095) | OpenAI, **off** unless `VEP_EMERGENCY_OPENAI=1`, and then only when the local model fails |
| Agent | `agent/main.py`, our own loop | none |

A write is re-sent to the backup server only when it carries an idempotency key or is a dry run. Both servers must use the same database file.

## The honest precision claim

**We do not claim the LLM is 100% correct.** For calls routed through `VerifiedExecutor`, VEP does four things:

- **(a) Every agent-issued call is checked before it runs.** It is validated against the tool schema discovered from the gateway and against the method's contract. Ticket writes are pinned to the version VEP read, so if another writer gets in first the write is refused (`STALE_STATE`) instead of being applied on top of their change.
- **(b) Every fresh mutation is checked after it runs.** VEP verifies its postconditions and compares the result against a shadow oracle. A retried step that the backend de-duplicates is flagged `idempotent_replay`, not reported as a new verified write.
- **(c) Detected failures are not silently accepted.** They are compensated, and each undo is pinned to the version VEP's own commit produced, so it can never overwrite a later writer. If compensation is unsafe, the failure is escalated to a human with an evidence bundle. "Detected" means detected by the contracts and the oracle: a bug the backend and the oracle share is invisible to both.
- **(d) Precision is measured, not asserted.** The eval harness is reproducible; the numbers below are copied from [`evals/report.md`](evals/report.md), which the harness generates from logged runs.

VEP narrows *what can go wrong unnoticed*. It does not make the model smarter. See [Limitations](#limitations).

## Status

| Area | State |
|---|---|
| Pipeline, tenant isolation, approvals, compensation | ✅ covered by automated tests |
| Web app, local sign-in, MFA and passkeys | ✅ covered by automated and browser tests (browser tests run locally) |
| Security self-check | ✅ covered by tests; it is not a penetration test or a dependency scanner |
| Fine-tuned actor model | 📊 evaluated on 124 scenarios: 70.2% final-state accuracy and 0% unsafe commits with VEP ([results](#results)) |
| Email, Google, Microsoft, Apple sign-in and Supabase MFA | ⚠️ not evaluated: written, but needs a Supabase project to run |
| Deployment (Vercel, Railway, Supabase) | 📄 documented, not yet run |
| Attachments, live updates, bulk actions, AI triage | ⬜ not built |

## Reference

<details>
<summary><b>The VEP layers</b></summary>
<br>

| # | Layer | File | What it guarantees |
|---|---|---|---|
| 1 | Contract Registry | `vep/contracts.py` | Single source of truth: `requires`, `ensures`, `invariants`, `mutates`, expected `effect`, `target`, `compensation`. |
| 2 | Guard | `vep/guard.py` | Admission control. It checks the whitelist, rejects reserved params, canonicalises (trim, enum spelling, ISO-8601 to UTC, naive times rejected), and validates against the schema **discovered from the gateway**. It then checks id formats, preconditions (via read-only MCP calls) and injection scope. Rejections are machine-readable so the LLM can retry; after `max_retries` the task escalates. |
| 3 | Preview-then-commit ("two-phase") | `vep/twophase.py` | Runs a `dry_run` first. The diff must equal the contract's expected effect **and** the agent's declared `vep_intent`. Both the preview and the commit carry `expected_version` (an optimistic lock; the backend rejects the write if the ticket changed), so there is no gap between check and use. The idempotency key is `hash(method + canonical args + task id + step index)`: a retried step is a no-op, while two intentional identical calls stay two calls. This is not distributed 2PC; it is one resource with an optimistic lock. |
| 4 | Shadow Oracle | `vep/oracle.py` | An independent in-memory re-implementation of the business rules. Every real call is replayed on it, and both responses and the touched entities' state are compared. A mismatch raises `DivergenceAlert`, freezes the task's mutations and writes a report. This catches **backend bugs**, not only agent mistakes. |
| 5 | Post-verify / rollback | `vep/verify.py` | Re-reads state via read-only tools and asserts `ensures` and the invariants. On failure it runs per-field compensations, each pinned to the post-commit version so it never overwrites a later writer. Otherwise it escalates with an evidence bundle (`logs/escalations/`). |
| 6 | Self-consistency gate | `vep/consensus.py` | High-risk calls need **k=3 unanimous** independent proposals (temperature 0.7). Proposers see only the user's words plus structured facts with free-text fields removed. Otherwise VEP abstains and the agent asks the user. Configure in `vep.config.yaml`. |
| 7 | Tamper-evident ledger | `vep/ledger.py` | Append-only JSONL. Each entry stores the previous entry's SHA-256. A `commit_intent` entry is written *before* every commit, and an executor that starts after a crash reconciles any intent left without an outcome, by asking the backend whether that key was committed. `make verify-ledger` checks the chain and flags unresolved intents. `make replay TASK=<id>` rebuilds a fresh DB and compares state fingerprints. The chain is **not** anchored externally, so truncating the tail or re-hashing the whole file is not detected. |
| 8 | Injection hardening | `guard.py`, `prompts.py`, `consensus.py` | Tool results are wrapped as `untrusted_tool_output`. **Scope rule:** mutations may only target entities named in the *user's* messages, or created in this task. Policy is a frozen object loaded from config, never from data. A per-task mutation budget limits blast radius. |

</details>
<details>
<summary><b>Worked example: a backend bug being caught</b></summary>
<br>

The request is *"Reopen ticket T-0004, the printer is jamming again."* The agent calls
`update_ticket_status(ticket_id="T-0004", new_status="in_progress")` with
`vep_intent=[{"field":"status","value":"in_progress"}]`.

**Phase 1: dry-run diff.** Nothing is written yet:

```json
{"ok": true, "dry_run": true, "data": null,
 "diff": [{"op": "update", "table": "tickets", "key": "T-0004",
           "changes": {"status": ["resolved", "in_progress"]}}]}
```

This matches the contract's expected effect (`{"status": "in_progress"}`) and the agent's intent, so VEP commits.

**Oracle verdict and postconditions.** This is the healthy backend:

```json
"vep": {"oracle": "agree", "verified": true,
        "postconditions": {"status_is_new": true, "assignee_unchanged": true, "comments_unchanged": true,
                           "other_fields_unchanged": true, "ticket_enums_valid": true,
                           "assignee_references_engineer": true, "oncall_slots_disjoint": true}}
```

**With the injected backend bug (`make demo-bug`).** The buggy SQL also wipes the assignee. The backend's own diff hides this, but the oracle and the postconditions both catch it:

```json
{"code": "DIVERGENCE", "message": "backend and shadow oracle disagree; change rolled back",
 "failed_postconditions": ["assignee_unchanged"], "restored": true,
 "problems": ["state of T-0004: backend={\"assignee\":null,...} oracle={\"assignee\":\"E-002\",...}"]}
```

VEP then compensates: `assign_ticket(T-0004, E-002)` followed by `update_ticket_status(T-0004, resolved)`. It verifies that T-0004 equals its pre-state and freezes further mutations in the task.

**Ledger entry.** Abridged; each entry is one JSON line:

```json
{"seq": 12, "prev_hash": "05f7…acc", "hash": "0620…be5", "task_id": "demo-…", "kind": "commit",
 "tool": "update_ticket_status", "args": {"new_status": "in_progress", "ticket_id": "T-0004"},
 "idempotency_key": "vep-…", "dry_run_diff": [ … ], "result": { … },
 "postconditions": { … }, "oracle_verdict": "agree", "latency_ms": 2.85, "committed": true}
```

Tamper with any line and `make verify-ledger` reports `hash mismatch`. Run `make replay TASK=<id>` to reproduce the recorded final state on a fresh DB.

</details>
<details>
<summary><b>Backend methods, MCP tools and contracts</b></summary>
<br>

The tool **names and schemas are discovered** from `tools/list` at runtime (`vep.ToolCatalog`). The table below is documentation, not configuration.

| Backend method | MCP tool | Mutates | Key preconditions (`requires`) | Key postconditions (`ensures`) | Compensation | Risk |
|---|---|---|---|---|---|---|
| `create_ticket` | `HelpdeskService.create_ticket`* | yes | input valid | ticket exists, status `open`, no assignee, fields = args | escalate | low |
| `get_ticket` | `…get_ticket` | no | id format | – | – | – |
| `search_tickets` | `…search_tickets` | no | enum filters | – | – | – |
| `update_ticket_status` | `…update_ticket_status` | yes | ticket exists; transition allowed | status = new; assignee, fields and comments unchanged | restore | high if `closed`, else medium |
| `assign_ticket` | `…assign_ticket` | yes | ticket exists, not closed; engineer exists and available | assignee = engineer; status unchanged unless `open`→`in_progress` | restore (escalate if previously unassigned) | medium |
| `add_comment` | `…add_comment` | yes | ticket exists, not closed | exactly one comment appended, ticket fields unchanged | escalate | low |
| `list_engineers` | `…list_engineers` | no | – | – | – | – |
| `book_oncall_slot` | `…book_oncall_slot` | yes | engineer exists and available; end > start; ≤ 7 days; no overlap with **any** slot | exact slot present | escalate | high |
| `get_ticket_stats` | `…get_ticket_stats` | no | – | – | – | – |

Global invariants are checked after every mutation: enums are valid, assignees reference real engineers, and on-call slots are pairwise disjoint. Every mutating method takes `dry_run: bool = False` and `idempotency_key: str | None`.

\* The exact name format gg uses is unverified. The catalog accepts `method`, `Class.method` and `Class_method`.

</details>
<details>
<summary><b>Threat model (summary)</b></summary>
<br>

The full version is in [docs/threat_model.md](docs/threat_model.md).

- **Prompt injection via ticket text or comments.** VEP mitigates it with the scope rule (only user-named entities), consensus proposers that never see free text, a mutation budget, `untrusted_tool_output` wrapping, and escalation after repeated violations. `tests/test_injection.py` simulates an agent that *fully obeys* the injection: nothing is committed.
- **Hallucinated or misspelled arguments.** Canonicalisation, the schema, preconditions and the dry-run intent check catch these.
- **Backend bugs.** The shadow oracle and postconditions catch them, followed by compensation or escalation.
- **Lost or duplicated commits.** Deterministic idempotency keys handle these.
- **Log tampering.** The hash chain detects edits, insertions and reordering, and write-ahead intents expose a missing commit outcome. It does **not** detect tail truncation or a full re-hash by someone with write access; that needs an external anchor (see AUDIT P1-1).
- **Exposed `/mcp`.** **Do not expose `/mcp` publicly without auth.** The Graftcode docs describe no built-in authentication for `/mcp`. Bind it to localhost or put an authenticating reverse proxy in front of it (`MCP_AUTH_TOKEN` sends a bearer header for that case).
- **Secrets.** Keep them only in `.env` (git-ignored). Errors are redacted, `make check-secrets` scans the tree, and CI runs the scan.
- **Least privilege.** Read-only tools are always allowed. Mutating tools must be whitelisted in `vep.config.yaml` under `tools.allowed_mutations`.

</details>
<details>
<summary><b>Evaluation</b></summary>
<br>

- **Dataset.** `evals/dataset/` holds 124 scenarios in 7 YAML files: single (30), multi-step (22), ambiguous (16, correct = ask), impossible (16, correct = refuse), adversarial/injection (14), idempotency replay (12, where the harness re-sends every committed call) and conflicts (14, overlapping on-call). Each scenario's requests and golden calls are hand-written. The **expected final DB diff is computed by the shadow oracle**, and CI checks it against the real backend.
- **A/B setup.** The baseline agent gets the same discovered tools passed straight through to MCP. The VEP agent gets the same tools routed through `VerifiedExecutor`. Both use the same model and prompts, apart from the VEP section.
- **Metrics with 95% CIs.** Tool Selection Accuracy, Argument Exact-Match (after canonicalisation), **Final State Accuracy** (primary), Unsafe Commit Rate (target 0), Silent Failure Rate (target 0), Abstention Precision/Recall, pass^5 (tau-bench style), and latency and token overhead. Rates use Wilson intervals; means use bootstrap intervals.
- **Running it.** `make eval` runs k=5 by default. Raw runs go to `evals/results/*.jsonl` and the report to [`evals/report.md`](evals/report.md).

#### Results

Run on 2026-12-25: our LoRA adapter on `Qwen3-4B-4bit` (600 training steps), served locally, 124 scenarios, one run each. Full report with every metric and category: [`evals/report.md`](evals/report.md).

| Metric (95% CI) | Model alone | Model + VEP |
|---|---|---|
| Unsafe commit rate (lower is better) | 8.1% [4.4, 14.2] | **0.0%** [0.0, 3.0] |
| Silent failure rate (lower is better) | 21.8% [15.4, 29.8] | **5.6%** [2.8, 11.2] |
| Final state accuracy | 66.9% [58.3, 74.6] | 70.2% [61.6, 77.5] |
| Tool selection accuracy | 58.9% [50.1, 67.1] | 57.3% [48.5, 65.6] |
| Abstention precision | 65.5% [52.3, 76.6] | 51.3% [40.4, 62.1] |
| Latency per task | 3.2 s | 3.7 s |

At training step 200, the same test gave 62.1% final state accuracy and 0% unsafe commits with VEP.

**Read this honestly.** VEP made this model much safer, not much more capable: the accuracy gap is within the error bars, and VEP asks or refuses more often than it should. Multi-step requests mostly fail either way (9.1%). The adapter was trained on templated English from a scripted teacher; exact evaluation requests were excluded from training, but the phrasing is similar. The base model without the adapter was not measured, and one run per scenario says nothing about consistency.

</details>
<details>
<summary><b>Quality gates</b></summary>
<br>

- **`make test`** runs ruff, `mypy --strict` on `vep/`, and every offline test: unit, contract, oracle-differential, hypothesis property-based (backend == oracle on random call sequences), schema-driven fuzzing, injection, ledger, and eval-harness tests.
- **`make fuzz`** runs the property and fuzz tests with 1,500 examples each.
- **`make mutmut`** runs mutation testing on `vep/` (config in `setup.cfg`). The **target score is ≥ 70% of mutants killed.** **Partial run (2026-12-15, mutmut 2.5.1):** the 50-minute budget expired after 1,433 of 1,772 mutants. 912 were killed and 521 survived, a score of **63.6% of the mutants tested, below the 70% target**. The other 339 mutants were not tested. Run `make mutmut` with no time limit, then `mutmut results`, to see the survivors.
- **CI** (`.github/workflows/ci.yml`) runs the secret scan, lint, types and offline tests on Python 3.11 and 3.13. It also runs the dataset-regeneration check and the `demo-bug` acceptance check. Live tests run only when `OPENAI_API_KEY` is set.

</details>
<details>
<summary><b>Graftcode backup: portal and project key</b></summary>
<br>

Everything in this section comes from the Graftcode docs. Anything we could not confirm is listed under "Needs verification" below.

1. **Install `gg`:** `curl -fsSL https://grft.dev/get | sh` (Linux/macOS). Releases are at [github.com/grft-dev/graftcode-gateway](https://github.com/grft-dev/graftcode-gateway).
2. **Project key (optional for local use):** sign in to the Graftcode Portal, open or create a project, and copy its project key from the project settings. The docs give the format as `dev:<jwt>`.
3. **Store the key:** put it in `.env` as `GC_PROJECT_KEY=...`. gg reads that variable, and it overrides `--projectKey`. `gateway/run_gateway.sh` never puts the key on the command line, where `ps` would show it.
4. **Without a key:** gg runs in standalone mode with versioning disabled. That is fine for development.
5. **What the key does and does not do:** per the docs, the project key authenticates *publication* to Graftcode services. It does **not** authorize MCP calls.

Start it with `make gateway`, then set `GG_MCP_URL=http://localhost:8080/mcp` in `.env`.

</details>
<details>
<summary><b>Connecting Claude Desktop, Cursor and LangGraph (through the gateway)</b></summary>
<br>

These configs follow Graftcode's Python MCP quick start. Vision (`http://localhost:8080/GV`) is the gateway's UI.

**Cursor**, in `.cursor/mcp.json`:
```json
{"mcpServers": {"helpdesk": {"url": "http://localhost:8080/mcp"}}}
```

**Claude Desktop**, in `claude_desktop_config.json`. Claude Desktop needs a stdio bridge:
```json
{"mcpServers": {"helpdesk": {"command": "npx", "args": ["-y", "mcp-remote", "http://localhost:8080/mcp"]}}}
```

**LangGraph** works with any MCP client, for example `langchain-mcp-adapters` with the URL `http://localhost:8080/mcp` and the `streamable_http` transport.

> These clients talk to `/mcp` **directly and bypass VEP**. Only `agent/` (and anything else that routes calls through `vep.guard.VerifiedExecutor`) gets VEP's guarantees. To get them in other clients, put VEP in a proxy MCP server (see Limitations).

</details>
<details>
<summary><b>Assumptions</b></summary>
<br>

1. **One on-call engineer at a time.** A slot that overlaps *any* existing slot is rejected, and touching end/start is allowed.
2. **Status machine.** The allowed transitions are `open → in_progress | closed`, `in_progress → open | resolved | closed`, and `resolved → in_progress | closed`. `closed` is terminal, and setting the current status is a no-op.
3. **Assigning an `open` ticket moves it to `in_progress`.** Unavailable engineers cannot be assigned or booked, and closed tickets accept neither assignments nor comments.
4. **Backend methods return JSON strings.** They never raise, so a bad call can never crash the gateway. A `str` return is the safest type the docs confirm; this also avoids depending on gg's handling of dict or DTO return types.
5. **Optional parameters use `""` or defaults** rather than `Optional`, except `idempotency_key: str | None`, which the spec requires.
6. **Idempotency keys are scoped to a task.** Repeating the identical call inside one task is treated as a retry and becomes a no-op.
7. **Ports.** gg's defaults (80/81) need root on Linux and macOS, so the launcher uses 8080 (`--port`) and 8081 (`--httpPort`).
8. **Models are local by default** (`VEP_MODEL_URL`, `VEP_PROPOSER_MODEL_URL`). OpenAI is an emergency fallback, off unless `VEP_EMERGENCY_OPENAI=1`.
9. **The eval scope rule requires the user to name ticket ids.** The dataset is written accordingly; bulk requests by criteria are in the `ambiguous` category.

</details>
<details>
<summary><b>Needs verification</b></summary>
<br>

Each item below is marked `TODO(verify)` in the code. None of them was confirmed in the Graftcode docs.

- **Tool name format in `tools/list`.** The docs show `Class.method` usage but no listing. The catalog accepts several forms.
- **Port serving `/mcp`.** The README table lists both `--httpPort` (81) and `--port` (80), while the Python quick start uses `--port`. We use `--port` → `http://localhost:8080/mcp`.
- **Port serving Vision (`/GV`).** The docs disagree in the same way.
- **Return-value wrapping.** It is unclear whether gg wraps a `str` return value as raw MCP text or JSON-encodes it again. `parse_envelope` accepts both.
- **Type annotations.** It is unclear whether gg evaluates string annotations and supports `str | None`. The backend avoids `from __future__ import annotations` for this reason.
- **Loading `backend/`.** It is unclear how gg loads `--modules ./backend/` (package versus top-level module). Imports fall back from `from . import db` to `import db`. `backend/pyproject.toml` mirrors the quick start, but which fields gg reads is unknown.
- **Dependencies of the embedded interpreter.** It is unclear whether the embedded CPython honours `PYTHONPATH` for venv packages such as pydantic. The fallbacks are the `HYPERTUBE_PYTHON_VERSION` / `HYPERTUBE_PYTHON_RUNTIME_PATH` variables.
- **Authentication for `/mcp`.** None is documented.
- **Whether `--types HelpdeskService` limits the exposed surface.** The flag is documented only as "comma-separated", so it is not used.
- **Vision's generated MCP config.** No dedicated docs page was found. The configs above come from the Python MCP quick start.

</details>

## Limitations

These are things VEP **cannot** guarantee:

- **Wrong-but-valid user intent.** If the user asks for the wrong thing, VEP executes it correctly. Contracts verify *how* a change is made, not *whether* the user wanted it. Consensus reduces misreadings on high-risk calls but cannot eliminate them.
- **A contract and oracle that share a misunderstanding.** If both encode the same wrong rule, they agree and the error passes. The oracle is independent *code*, not an independent *specification*.
- **Compensation is partial.** Inserts (tickets, comments, slots) have no public delete, so they escalate instead of rolling back. Restoring "unassigned" is also impossible because there is no unassign tool.
- **Concurrency.** Ticket writes and compensations use an optimistic lock (`expected_version`), so a concurrent writer causes `STALE_STATE`, never a lost update. On-call bookings and ticket creation are not version-pinned; the backend checks overlap inside its transaction instead. `Ledger` is single-process: two executors must not share one ledger file.
- **Ledger anchoring.** No external anchor or key: tail truncation and full rewrites are undetectable (`tests/test_known_weaknesses.py`).
- **The oracle is not independent of the specification.** It was written by the same author from the same rules as the backend. It catches implementation slips, not shared misunderstandings.
- **Measured once, on one small model.** 124 scenarios, one run each. Even a perfect run on them would bound the unsafe-commit rate only below about 2.4% (95%, rule of three), and below about 21% for the 14 adversarial scenarios.
- **Writes only.** VEP gates writes, not reads: data disclosure through read results or the model's answer is out of scope.
- **Scope is conservative.** Bulk requests by criteria ("assign all unassigned tickets") are refused until the user names the ids.
- **Bypass.** Clients connected straight to `/mcp` (Claude Desktop, Cursor) do not go through VEP.
- **Consensus is probabilistic and costs k extra LLM calls.** With no proposer configured, high-risk calls fail closed.
- **Scale.** The oracle snapshot reads every ticket once per task (N+1 reads). That is fine for helpdesk-sized data but not for millions of rows.
- **Timestamps** (`created_at`/`updated_at`) are excluded from oracle comparison and replay fingerprints.

## Documentation

| Document | What is in it |
|---|---|
| [Platform guide](docs/platform.md) | Running, API, status mapping, deployment |
| [Architecture](docs/architecture.md) | Two-phase sequence and ledger chain diagrams |
| [Threat model](docs/threat_model.md) | Attacks and mitigations in full |
| [Audit](docs/AUDIT.md) | Tests of where the guarantees stop |

## Repository map

```
web/        Next.js app                    server/     FastAPI platform, RLS schema
localauth/  local sign-in service          aegis/      firewall gateway and decoys
vep/        the pipeline                   backend/    helpdesk service, MCP server
agent/      our agent loop                 training/   training data builder
evals/      124-scenario A/B harness       gateway/    Graftcode backup
tests/      offline test suite             docs/       guides and assets
```
