# AEGIS implementation status (2026-12-24)

This is a working local slice of the AEGIS specification, not the whole of it. **It is not production ready.**

## Built and tested

- Registration of an application, per-application gateway key, monitor and enforce modes
- Deterministic risk score with reason codes, decay, custom rules and expiring exclusions
- Versioned policy with preview on past traffic and rollback
- Sandboxed decoy pool with isolation checks, rotation (10 s to 1 h), replacement and fail-closed routing
- Sanitised telemetry, incidents with deduplication, assignment, resolution and temporary blocks, audit log
- Dashboard: counts, 3D topology from gateway-reported state, traffic, policy editor, incidents, audit
- Separate local sign-in; sample data belongs to the demo account
- NOVA demo application and labelled test scenarios

## Partly built

| Area | Have | Missing |
|---|---|---|
| Gateway | HTTP/1.1 proxy, size limits, ambiguous-framing rejection | TLS, HTTP/2, WebSockets, streaming, gRPC, health checks, failover, circuit breakers |
| WAF | URL patterns, scanners, traps | OWASP CRS, Coraza, body and schema inspection by default |
| Policy editor | mode, limits, bands, rotation in the UI | rules and exclusions only through the API; no approval step, no drag and drop |
| Sign-in | email and password, lockout, local reset | OAuth, passkeys, MFA, session revocation (tokens last 8 hours), email verification |
| Roles | Twicewrit's owner, admin, IT manager, auditor | the separate security roles in the specification |
| Digital twin | decoy instances and topology | dependency graph, what-if simulation |
| Recovery | dead or unverifiable decoys are replaced | recovery of real workloads, backups |
| Real time | 3 second polling | SSE or WebSockets |
| Verification | decoy isolation check, tenant tests | load, resilience and independent security testing |

## Not built

Behavioural ML and model evaluation, security copilot, automated containment playbooks, domain verification, alerts and notifications, reports for AEGIS, API keys and service accounts, mTLS and workload identity, Kubernetes, Helm, Terraform, network policies, runtime security (needs Linux), OpenTelemetry, Prometheus, Grafana, ClickHouse, NATS, most of the documents the specification lists.

## Measured

`python -m scripts.aegis_bench`, Apple Silicon Mac, Python 3.13, 3000 small requests on loopback, decoys off, one run:

| Path | Concurrency | p50 ms | p95 ms | p99 ms | requests/s |
|---|---|---|---|---|---|
| Direct | 1 | 0.21 | 0.28 | 0.38 | 4273 |
| Gateway | 1 | 0.50 | 0.63 | 0.93 | 1865 |
| Direct | 16 | 2.10 | 2.42 | 5.87 | 7041 |
| Gateway | 16 | 6.91 | 9.69 | 18.77 | 2177 |

The 10 ms p95 overhead target is met for this workload only. Availability, false-positive rate and recovery time have not been measured.

## Linux and CI

Isolation is enforced only on macOS. On Linux (including CI) decoys cannot be verified, so requests that would be decoyed are denied and the sandbox test is skipped.
