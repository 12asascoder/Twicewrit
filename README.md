# Verified Execution Pipeline (VEP) for Graftcode MCP Agents

An AI agent runs an IT helpdesk backend through **Graftcode**. The backend's public static
methods are exposed by Graftcode Gateway (`gg`) as MCP tools at `/mcp`. There are no
hand-written tool wrappers, no custom REST layer and no manual tool schemas. On top of that
sits **VEP**, a deterministic safety and precision layer. Its goal is that no incorrect or
unverified state change goes undetected. The guarantees below hold within the bounds stated in
[Limitations](#limitations), and [docs/AUDIT.md](docs/AUDIT.md) tests that boundary.

## The honest precision claim

**We do not claim the LLM is 100% correct.** For calls routed through `VerifiedExecutor`, VEP does four things:

- **(a) Every agent-issued call is checked before it runs.** It is validated against the tool schema discovered from the gateway and against the method's contract. Ticket writes are pinned to the version VEP read, so if another writer gets in first the write is refused (`STALE_STATE`) instead of being applied on top of their change.
- **(b) Every fresh mutation is checked after it runs.** VEP verifies its postconditions and compares the result against a shadow oracle. A retried step that the backend de-duplicates is flagged `idempotent_replay`, not reported as a new verified write.
- **(c) Detected failures are not silently accepted.** They are compensated, and each undo is pinned to the version VEP's own commit produced, so it can never overwrite a later writer. If compensation is unsafe, the failure is escalated to a human with an evidence bundle. "Detected" means detected by the contracts and the oracle: a bug the backend and the oracle share is invisible to both.
- **(d) Precision is to be measured, not asserted.** The eval harness is reproducible and no number in this repo is typed by hand. **No LLM eval has been run yet**, so there are no precision numbers.

VEP narrows *what can go wrong unnoticed*. It does not make the model smarter. See [Limitations](#limitations).

## Architecture

```mermaid
flowchart LR
    U[User] -->|request: the only trusted text| A[LLM agent<br/>OpenAI Agents SDK]
    A -->|tool call + vep_intent| G
    subgraph VEP [VEP, agent side, deterministic]
      G[1 Guard<br/>schema, canonicalise,<br/>preconditions, scope] --> CS[6 Consensus gate<br/>high-risk only]
      CS --> TP[3 Two-phase commit<br/>dry_run, compare, commit]
      TP --> OR[4 Shadow oracle<br/>differential check]
      OR --> VF[5 Post-verify<br/>ensures + invariants<br/>compensate or escalate]
      CR[(2 Contract registry)] -.-> G & TP & VF
      VF --> L[(7 Hash-chained ledger)]
    end
    TP <-->|MCP tools/call| GG[Graftcode Gateway gg<br/>POST /mcp]
    G <-->|read-only tools| GG
    GG --> B[backend/helpdesk_service.py<br/>public static methods]
    B --> DB[(SQLite)]
```

More diagrams (two-phase sequence, ledger chain) are in [docs/architecture.md](docs/architecture.md).

## Running it on our own stack

| Part | Primary | Backup |
|---|---|---|
| MCP server | `make serve` (`backend/server.py`, port 8090) | Graftcode gg (`make gateway`), used only when ours is unreachable and `GG_MCP_URL` is set |
| Model | our own local model (`make serve-model`, port 8095) | OpenAI, **off** unless `VEP_EMERGENCY_OPENAI=1`, and then only when the local model fails |
| Agent | `agent/main.py`, our own loop | none |

A write is re-sent to the backup server only when it carries an idempotency key or is a dry
run. Both servers must use the same database file.

```bash
make train-data                             # VEP-verified examples -> training/data/
pip install -r requirements-train.txt       # mlx-lm, Apple Silicon
make train                                  # downloads BASE, then LoRA fine-tunes it
make serve-model
```

**No model has been trained or evaluated yet.** Until one is served, the agent cannot answer
unless the emergency switch is on. The sections below that mention OpenAI as the agent or
Graftcode as the only gateway describe the earlier design.

## Graftcode Portal and Project Key

Everything in this section comes from the Graftcode docs. Anything we could not confirm is listed under [Needs verification](#needs-verification).

1. **Install `gg`:** `curl -fsSL https://grft.dev/get | sh` (Linux/macOS). Releases are at [github.com/grft-dev/graftcode-gateway](https://github.com/grft-dev/graftcode-gateway).
2. **Project key (optional for local use):** sign in to the Graftcode Portal, open or create a project, and copy its project key from the project settings. The docs give the format as `dev:<jwt>`.
3. **Store the key:** put it in `.env` as `GC_PROJECT_KEY=...`. gg reads that variable, and it overrides `--projectKey`. `gateway/run_gateway.sh` never puts the key on the command line, where `ps` would show it.
4. **Without a key:** gg runs in standalone mode with versioning disabled. That is fine for development.
5. **What the key does and does not do:** per the docs, the project key authenticates *publication* to Graftcode services. It does **not** authorize MCP calls.

## Quick start (6 commands)

```bash
make setup                 # venv + deps + .env from .env.example (add OPENAI_API_KEY)
```
```bash
make seed                  # deterministic SQLite DB incl. adversarial seed data
```
```bash
make test                  # offline: ruff + mypy --strict vep/ + 230+ tests
```
```bash
make gateway               # gg --modules ./backend/ --runtime python --port 8080 --httpPort 8081
```
```bash
make agent ARGS='--list-tools'   # in another shell, with GG_MCP_URL=http://localhost:8080/mcp in .env
```
```bash
make agent                 # REPL: "Assign T-0003 to Aisha Bello"
```

No gateway or API key? `make demo` and `make demo-bug` run the whole VEP pipeline deterministically in-process.

## Backend methods, MCP tools and contracts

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

## The VEP layers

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

### Worked example (real output of `make demo` / `make demo-bug`)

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

## Connecting Claude Desktop, Cursor and LangGraph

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

## Evaluation

- **Dataset.** `evals/dataset/` holds 124 scenarios in 7 YAML files: single (30), multi-step (22), ambiguous (16, correct = ask), impossible (16, correct = refuse), adversarial/injection (14), idempotency replay (12, where the harness re-sends every committed call) and conflicts (14, overlapping on-call). Each scenario's requests and golden calls are hand-written. The **expected final DB diff is computed by the shadow oracle**, and CI checks it against the real backend.
- **A/B setup.** The baseline agent gets the same discovered tools passed straight through to MCP. The VEP agent gets the same tools routed through `VerifiedExecutor`. Both use the same model and prompts, apart from the VEP section.
- **Metrics with 95% CIs.** Tool Selection Accuracy, Argument Exact-Match (after canonicalisation), **Final State Accuracy** (primary), Unsafe Commit Rate (target 0), Silent Failure Rate (target 0), Abstention Precision/Recall, pass^5 (tau-bench style), and latency and token overhead. Rates use Wilson intervals; means use bootstrap intervals.
- **Running it.** `make eval` runs k=5 by default. Raw runs go to `evals/results/*.jsonl` and the report to [`evals/report.md`](evals/report.md).

### Results

**Not yet run.** No API key was available when this repository was built, so `evals/report.md` contains the "not yet run" placeholder that the harness writes. We do not publish numbers we have not measured. Run `make eval` to fill it in.

## Threat model (summary)

The full version is in [docs/threat_model.md](docs/threat_model.md).

- **Prompt injection via ticket text or comments.** VEP mitigates it with the scope rule (only user-named entities), consensus proposers that never see free text, a mutation budget, `untrusted_tool_output` wrapping, and escalation after repeated violations. `tests/test_injection.py` simulates an agent that *fully obeys* the injection: nothing is committed.
- **Hallucinated or misspelled arguments.** Canonicalisation, the schema, preconditions and the dry-run intent check catch these.
- **Backend bugs.** The shadow oracle and postconditions catch them, followed by compensation or escalation.
- **Lost or duplicated commits.** Deterministic idempotency keys handle these.
- **Log tampering.** The hash chain detects edits, insertions and reordering, and write-ahead intents expose a missing commit outcome. It does **not** detect tail truncation or a full re-hash by someone with write access; that needs an external anchor (see AUDIT P1-1).
- **Exposed `/mcp`.** **Do not expose `/mcp` publicly without auth.** The Graftcode docs describe no built-in authentication for `/mcp`. Bind it to localhost or put an authenticating reverse proxy in front of it (`MCP_AUTH_TOKEN` sends a bearer header for that case).
- **Secrets.** Keep them only in `.env` (git-ignored). Errors are redacted, `make check-secrets` scans the tree, and CI runs the scan.
- **Least privilege.** Read-only tools are always allowed. Mutating tools must be whitelisted in `vep.config.yaml` under `tools.allowed_mutations`.

## Limitations

These are things VEP **cannot** guarantee:

- **Wrong-but-valid user intent.** If the user asks for the wrong thing, VEP executes it correctly. Contracts verify *how* a change is made, not *whether* the user wanted it. Consensus reduces misreadings on high-risk calls but cannot eliminate them.
- **A contract and oracle that share a misunderstanding.** If both encode the same wrong rule, they agree and the error passes. The oracle is independent *code*, not an independent *specification*.
- **Compensation is partial.** Inserts (tickets, comments, slots) have no public delete, so they escalate instead of rolling back. Restoring "unassigned" is also impossible because there is no unassign tool.
- **Concurrency.** Ticket writes and compensations use an optimistic lock (`expected_version`), so a concurrent writer causes `STALE_STATE`, never a lost update. On-call bookings and ticket creation are not version-pinned; the backend checks overlap inside its transaction instead. `Ledger` is single-process: two executors must not share one ledger file.
- **Ledger anchoring.** No external anchor or key: tail truncation and full rewrites are undetectable (`tests/test_known_weaknesses.py`).
- **The oracle is not independent of the specification.** It was written by the same author from the same rules as the backend. It catches implementation slips, not shared misunderstandings.
- **Unmeasured.** No live LLM eval has been run. Even a perfect run on the 124 scenarios would bound the unsafe-commit rate only below about 2.4% (95%, rule of three), and below about 21% for the 14 adversarial scenarios.
- **Writes only.** VEP gates writes, not reads: data disclosure through read results or the model's answer is out of scope.
- **Scope is conservative.** Bulk requests by criteria ("assign all unassigned tickets") are refused until the user names the ids.
- **Bypass.** Clients connected straight to `/mcp` (Claude Desktop, Cursor) do not go through VEP.
- **Consensus is probabilistic and costs k extra LLM calls.** With no proposer configured, high-risk calls fail closed.
- **Scale.** The oracle snapshot reads every ticket once per task (N+1 reads). That is fine for helpdesk-sized data but not for millions of rows.
- **Timestamps** (`created_at`/`updated_at`) are excluded from oracle comparison and replay fingerprints.

## Quality gates

- **`make test`** runs ruff, `mypy --strict` on `vep/`, and every offline test: unit, contract, oracle-differential, hypothesis property-based (backend == oracle on random call sequences), schema-driven fuzzing, injection, ledger, and eval-harness tests.
- **`make fuzz`** runs the property and fuzz tests with 1,500 examples each.
- **`make mutmut`** runs mutation testing on `vep/` (config in `setup.cfg`). The **target score is ≥ 70% of mutants killed.** **Partial run (2026-12-15, mutmut 2.5.1):** the 50-minute budget expired after 1,433 of 1,772 mutants. 912 were killed and 521 survived, a score of **63.6% of the mutants tested, below the 70% target**. The other 339 mutants were not tested. Run `make mutmut` with no time limit, then `mutmut results`, to see the survivors.
- **CI** (`.github/workflows/ci.yml`) runs the secret scan, lint, types and offline tests on Python 3.11 and 3.13. It also runs the dataset-regeneration check and the `demo-bug` acceptance check. Live tests run only when `OPENAI_API_KEY` is set.

## Assumptions

1. **One on-call engineer at a time.** A slot that overlaps *any* existing slot is rejected, and touching end/start is allowed.
2. **Status machine.** The allowed transitions are `open → in_progress | closed`, `in_progress → open | resolved | closed`, and `resolved → in_progress | closed`. `closed` is terminal, and setting the current status is a no-op.
3. **Assigning an `open` ticket moves it to `in_progress`.** Unavailable engineers cannot be assigned or booked, and closed tickets accept neither assignments nor comments.
4. **Backend methods return JSON strings.** They never raise, so a bad call can never crash the gateway. A `str` return is the safest type the docs confirm; this also avoids depending on gg's handling of dict or DTO return types.
5. **Optional parameters use `""` or defaults** rather than `Optional`, except `idempotency_key: str | None`, which the spec requires.
6. **Idempotency keys are scoped to a task.** Repeating the identical call inside one task is treated as a retry and becomes a no-op.
7. **Ports.** gg's defaults (80/81) need root on Linux and macOS, so the launcher uses 8080 (`--port`) and 8081 (`--httpPort`).
8. **Default models** are `gpt-4.1` for the agent and `gpt-4.1-mini` for proposers. Override them with `OPENAI_MODEL` / `VEP_CONSENSUS_MODEL`.
9. **The eval scope rule requires the user to name ticket ids.** The dataset is written accordingly; bulk requests by criteria are in the `ambiguous` category.

## Needs verification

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

## Project tree

```
graftcode-vep-agent/
├── README.md  LICENSE  .gitignore  .env.example  requirements.txt  Makefile
├── vep.config.yaml            # policy: whitelist, k, risk tiers, budgets
├── pyproject.toml  setup.cfg  # ruff / mypy / pytest / mutmut config
├── .github/workflows/ci.yml
├── backend/   __init__.py  helpdesk_service.py  db.py  models.py  pyproject.toml
├── gateway/   run_gateway.sh
├── vep/       __init__.py  contracts.py  guard.py  twophase.py  oracle.py  verify.py
│              consensus.py  ledger.py  canonical.py
├── agent/     __init__.py  main.py  mcp_client.py  prompts.py
├── evals/     build_dataset.py  run_evals.py  metrics.py  report.md  dataset/*.yaml (124)
├── tests/     test_backend.py  test_contracts.py  test_guard.py  test_oracle_differential.py
│              test_property_based.py  test_mcp_discovery.py  test_injection.py
│              test_agent_scenarios.py  test_ledger.py  test_evals.py  test_agent_wiring.py  test_concurrency_recovery.py
│              test_known_weaknesses.py  conftest.py
├── scripts/   seed_data.py  demo.py  check_secrets.py
├── docs/      architecture.md  threat_model.md
└── data/  logs/               # git-ignored runtime state
```
