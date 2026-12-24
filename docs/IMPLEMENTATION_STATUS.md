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
- Local-only second factors: authenticator codes with single-use recovery codes, passkeys, sign out everywhere
- Security self-check in the system scan: open ports, readable key files, secrets in code, served secret files, demo mode, password-less Postgres, administrators without a second factor, offline or monitor-only gateways (machine checks need `TW_HOST_CHECKS=1`)
- NOVA demo application and labelled test scenarios
- Gateway TLS (1.2 or newer), streamed responses and server-sent events, WebSocket pass-through
- Request body inspection (JSON escapes and form encoding undone), body size and content-type limits, rule and exclusion editor
- Statistical anomaly detection per application and client, advisory only

## Partly built

| Area | Have | Missing |
|---|---|---|
| Gateway | HTTP/1.1 with TLS, streaming, WebSockets, size limits, ambiguous-framing rejection | HTTP/2, gRPC, certificate renewal, health checks, failover, circuit breakers, WebSocket frame inspection |
| WAF | URL and body patterns, scanners, traps, size and type limits | OWASP CRS, Coraza, schema validation, compressed or multipart file inspection |
| Policy editor | mode, limits, bands, rotation, detection, rules, exclusions | approval step, drag and drop, conditions beyond path and method |
| Anomaly detection | median and deviation baselines, tested on synthetic series | seasonality, trained models, drift monitoring, accuracy on real traffic |
| Sign-in | password, lockout, authenticator codes, passkeys, revocation, local reset; refuses other machines and production | OAuth, email verification, device list, encrypted authenticator secrets |
| Self-check | the list above | dependency vulnerabilities, penetration testing, other machines on the network |
| Roles | Twicewrit's owner, admin, IT manager, auditor | the separate security roles in the specification |
| Digital twin | decoy instances and topology | dependency graph, what-if simulation |
| Recovery | dead or unverifiable decoys are replaced | recovery of real workloads, backups |
| Real time | 3 second polling | SSE or WebSockets |
| Verification | decoy isolation check, tenant tests | load, resilience and independent security testing |

## Not built

Trained behavioural models and their evaluation, security copilot, automated containment playbooks, domain verification, alerts and notifications, reports for AEGIS, API keys and service accounts, mTLS and workload identity, Kubernetes, Helm, Terraform, network policies, runtime security (needs Linux), OpenTelemetry, Prometheus, Grafana, ClickHouse, NATS, most of the documents the specification lists.

## Measured

`python -m scripts.aegis_bench`, Apple Silicon Mac, Python 3.13, 3000 small requests on loopback, decoys off, one run:

| Path | Concurrency | p50 ms | p95 ms | p99 ms | requests/s |
|---|---|---|---|---|---|
| Direct | 1 | 0.21 | 0.27 | 0.37 | 4342 |
| Gateway | 1 | 0.49 | 0.63 | 0.79 | 1943 |
| Direct | 16 | 2.33 | 3.87 | 12.16 | 5873 |
| Gateway | 16 | 7.05 | 8.98 | 12.73 | 2214 |

The 10 ms p95 overhead target is met for this workload only. Availability, false-positive rate and recovery time have not been measured.

## Linux and CI

Isolation is enforced only on macOS. On Linux (including CI) decoys cannot be verified, so requests that would be decoyed are denied and the sandbox test is skipped.
