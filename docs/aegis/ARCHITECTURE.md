# AEGIS

A defensive layer for applications, built into Twicewrit. It reuses Twicewrit's companies, roles, row level security and dashboard.

```bash
make db seed-platform
make api          # terminal 1
make auth         # terminal 2
make web          # terminal 3
make aegis-demo   # terminal 4: NOVA app, its gateway, labelled test traffic
```

Then open http://localhost:3000, choose **Try the demo**, and open **AEGIS** in Acme Technologies.

## HTTPS

Both gateways take `--cert` and `--key`. For a local test certificate:

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=localhost -addext subjectAltName=DNS:localhost -keyout data/aegis/key.pem -out data/aegis/cert.pem
```

Use a certificate from a real authority for anything public. Renewal is not automated: restart the gateway with the new files.

## Pieces

| Plane | Code | Does |
|---|---|---|
| Data | `aegis/gateway.py` on `firewall/gate.py` | reverse proxy, signals, decision, forward or answer, telemetry |
| Policy | `aegis/policy.py` | pure function: signals and config to score (0-100), reasons, action |
| Deception | `aegis/decoys.py`, `aegis/twin.py`, `firewall/decoy.py` | pool of sandboxed decoy processes, rotation, replacement |
| Control | `server/aegis_api.py`, migration `0003` | applications, versioned policy, simulate, rollback, incidents, blocks, audit |
| Sign-in | `localauth/` | separate process and SQLite file |
| Anomalies | `aegis/anomaly.py` | advisory baselines computed from stored events |
| View | `web/components/Aegis.tsx` | command center, traffic, protection, incidents, audit |

```mermaid
flowchart LR
  C[Client] --> G[Gateway]
  G -- allowed --> A[Your application]
  G -- anonymous read-only probe --> D[Sandboxed decoy]
  G -- "sensitive or signed in" --> X[Refuse or challenge]
  G -. every 2s: policy down, events up .-> P[Control plane]
  P --> DB[(Postgres with RLS)]
  W[Dashboard] --> P
```

The gateway never waits for the control plane, database or a model while handling a request.

## Decisions

- **Inside Twicewrit, in Python.** AEGIS is a feature, so it shares the stack. Go, Envoy, Coraza, OPA, NATS, ClickHouse and Kubernetes were not installed and are not used.
- **Decoys are processes, not containers.** Each runs under macOS `sandbox-exec` with no outbound network, no writes and no access to your files beyond the decoy code. It gets a path and an opaque client hash only.
- **No verified isolation, no decoy.** Each instance proves it cannot reach the application, control plane, internet, metadata address and repository files. Otherwise the request is denied. It is never sent to the real application instead.
- **Rotation moves only the decoy assignment.** Real traffic always goes to the same application.
- **Containment is manual and temporary.** An administrator blocks a client for a set time. Nothing blocks or deletes on a model's say-so.

## Degraded behaviour

| Down | Effect |
|---|---|
| Control plane | last good policy (also cached on disk); up to 5000 events buffered, then oldest dropped |
| Decoys | isolation requests are denied |
| Invalid policy | rejected, previous version stays |
| Application | 502 |
| Gateway | the application behind it is unreachable through it; run more than one for availability |
