# Twicewrit platform

## Run locally (no Docker)

```bash
make setup
make db seed-platform
make api        # terminal 1, :8000
make web        # terminal 2, :3000, "Continue as demo user"
```

Browser tests: `cd web && npx playwright install chromium && npm run e2e` (API running, database seeded).

## Architecture

```mermaid
flowchart LR
  W[Next.js web] -->|Bearer token| A[FastAPI server/app.py]
  S[Supabase Auth] -. token .-> W
  A --> P{permissions.py}
  P --> X[VerifiedExecutor]
  M[local model] --> X
  X --> T[TenantTransport<br/>company rows -> scratch SQLite -> diff]
  T --> DB[(Postgres + row level security)]
  X --> L[per-company hash chain]
  X -->|sensitive change| H[approval by a second person]
```

Identity comes from the verified token; company membership and role are read from the database on
every request. Nothing the browser or the model sends can choose the tenant or the role. Platform
tool calls run in-process, not over MCP; the MCP server and the Graftcode backup serve the CLI agent.

## System scan and report

The API scans every company each `TW_SCAN_MINUTES` (default 60); admins can also press **Scan now**
under Approvals. Fixed rules, no model, no automatic fixes:

- ledger hash chain broken, or a change with no recorded outcome
- open tickets assigned to unavailable engineers, or past their SLA
- tickets changed without a history record
- registered assets: expiry within 30 days, no owner, not reviewed in 90 days, and for web addresses
  reachability, server errors, TLS certificate validity and expiry, HTTPS and HSTS

Each finding waits for an owner, admin or IT manager, who creates a ticket or rejects it. It is not
raised again while it is pending, rejected, or has an unfinished ticket. **Report** shows everything
on one page; **Save as PDF** uses the browser's print dialog.

Not covered: device discovery, port or vulnerability scanning, and cloud console integrations.

## Ticket status mapping

VEP contracts know four statuses. The product shows nine.

| Product status | VEP status |
|---|---|
| open, triaged, reopened | open |
| assigned, in_progress, waiting_for_user, pending_approval | in_progress |
| resolved | resolved |
| closed | closed |

## API

Interactive reference: http://localhost:8000/docs (OpenAPI at `/openapi.json`). All routes except
`/health` and `/auth/demo` need a bearer token; company routes check membership and permission.

## Deploy

1. Supabase: create the project, then `DATABASE_URL=<connection string> .venv/bin/alembic upgrade head`.
   Enable email confirmation, TOTP and any OAuth providers. Do not run the seed there.
2. Railway (API): start `uvicorn server.app:app --host 0.0.0.0 --port $PORT`; set `DATABASE_URL`,
   `SUPABASE_URL`, `TW_ENV=production`, `TW_WEB_ORIGIN`, and a reachable `VEP_MODEL_URL`.
3. Vercel (web): root directory `web`; set the variables in `web/.env.example`.

None of this deployment has been run yet.

## Not built

- Attachments (Supabase Storage and its policies), Realtime updates, Redis
- Bulk operations and AI ticket classification
- GLB and the other 3D models (the engine is drawn in code; PNG fallback)
- Google, Microsoft and Apple sign-in, email flows and MFA are written but untested: they need Supabase
