# Architecture

## 1. Layers

```mermaid
flowchart TB
    subgraph Client["Agent process"]
      LLM["LLM (OpenAI Agents SDK)<br/>tools built from tools/list"]
      subgraph VEP["VEP (deterministic)"]
        direction TB
        REG[("Contract Registry<br/>requires / ensures / invariants<br/>effect / target / compensation")]
        GUARD["Guard<br/>policy → canonicalise → JSON schema (discovered)<br/>→ id formats → preconditions → scope"]
        CONS["Consensus gate (high risk)<br/>k independent proposals, unanimous"]
        TPC["Two-phase commit<br/>dry_run → effect & intent check → commit(idempotency key)"]
        ORA["Shadow oracle<br/>replay + differential compare"]
        VER["Post-verify<br/>ensures + invariants → compensate | escalate"]
        LED[("Ledger<br/>SHA-256 chained JSONL")]
      end
    end
    GW["Graftcode Gateway (gg)<br/>POST /mcp (Streamable HTTP)"]
    BE["HelpdeskService<br/>public static methods"]
    DB[("SQLite")]

    LLM --> GUARD --> CONS --> TPC --> ORA --> VER --> LED
    REG -.-> GUARD & TPC & VER
    GUARD & TPC & VER <--> GW --> BE --> DB
```

The MCP session (`agent/mcp_client.py:GatewayClient`) runs on its own event-loop thread,
so the VEP core can stay synchronous and deterministic. The agent's async tool callbacks
reach it through `asyncio.to_thread`.

## 2. Two-phase commit sequence

```mermaid
sequenceDiagram
    autonumber
    participant L as LLM
    participant G as Guard
    participant C as Consensus
    participant T as TwoPhase
    participant B as Backend (via gg /mcp)
    participant O as Oracle
    participant V as Verify
    participant J as Ledger

    L->>G: assign_ticket(args, vep_intent)
    G->>G: canonicalise + schema + formats
    G->>B: read-only: get_ticket, list_engineers
    G->>G: preconditions, scope (user-named?)
    alt high risk
      G->>C: vote(trusted request, facts without free text)
      C-->>G: unanimous? else AbstainRequired
    end
    T->>B: call(dry_run=true)
    B-->>T: diff (nothing written)
    T->>T: diff == contract.effect AND == intent?
    T->>B: call(dry_run=false, idempotency_key=H(method,args,task))
    B-->>T: result + diff
    T->>O: replay same call
    O-->>T: compare response + entity state
    V->>B: read back (read-only)
    V->>V: ensures + invariants
    alt failure
      V->>B: compensating calls (restore) or escalate
    end
    V->>J: append entry (prev_hash, args, diff, result, postconditions, verdict, latency)
```

## 3. Ledger hash chain

```mermaid
flowchart LR
    G0["GENESIS<br/>000…000"] --> E0
    E0["seq 0 task_start<br/>prev_hash = 000…<br/>hash = H(e0)"] --> E1
    E1["seq 1 commit<br/>prev_hash = H(e0)<br/>hash = H(e1)"] --> E2
    E2["seq 2 compensation<br/>prev_hash = H(e1)<br/>hash = H(e2)"] --> E3
    E3["seq 3 task_end<br/>state_fingerprint<br/>prev_hash = H(e2)"]
```

`H(e)` is the SHA-256 of the entry's canonical JSON (sorted keys, no whitespace) without its
`hash` field. Verification recomputes every hash and checks `seq` continuity, so it detects
edits, deletions, insertions and reordering.

Replay rebuilds a fresh seeded DB. It then re-applies every committed mutation and
compensation in ledger order, using the recorded canonical arguments and idempotency keys.
At the task's `task_start` and `task_end` entries it compares the state fingerprints
(SHA-256 of the snapshot without timestamps). If the original run re-seeded the database
before a task, replay re-seeds at that point too.

## 4. Trust boundaries

| Source | Trusted? | Can widen mutation scope? |
|---|---|---|
| User messages | yes | yes (named ids / engineer names) |
| `vep.config.yaml`, contracts | yes (code review) | defines policy |
| Tool results (all fields) | **no** | never |
| Consensus proposer input | user text plus structured facts with free text stripped | n/a |
