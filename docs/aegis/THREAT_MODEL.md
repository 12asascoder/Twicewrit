# AEGIS threat model

**Protects:** the application behind the gateway, its users' credentials, and each company's records.

| Threat | Control | What is left |
|---|---|---|
| Probing, scanners, obvious injection in the URL or body | signals, deny or decoy | pattern matching; a careful attacker looks normal |
| Password guessing, floods from one address | refused sign-in counting, rate limit, temporary block | spread-out attempts, large DDoS |
| Attacks inside WebSocket messages | none: only the handshake is judged | the application must validate its messages |
| Request smuggling by upgrade | only the WebSocket upgrade is passed on | |
| Escaping a decoy | OS sandbox, no environment variables, verified before use | `sandbox-exec` is deprecated by Apple and is not a VM; non-file system calls are allowed |
| Credentials reaching a decoy | only method and path are passed; anything signed in, non-GET or sign-in related never qualifies | a secret placed in a URL path would be passed |
| Stolen gateway key | only its hash is stored; removing the application revokes it | holder can read that app's policy and post false events until then |
| One company reading another | membership check and row level security, tested | gateway endpoints use a system connection, scoped by the key |
| Forged client address | forwarding headers ignored unless `--trust-proxy` | wrong proxy setup |
| False positive | monitor mode by default, preview on past traffic, rollback, expiring exclusions | a wrongly decoyed user sees invented data |

**Local sign-in:** the service answers only loopback connections for a localhost host name, and not at all in production. Authenticator secrets are stored readable (they must be, to check codes) in a file only you can open. Someone with access to your user account can read it.

**Self-check:** read-only and local. A clean result means these specific weaknesses were not found, not that the system is secure.

**Privacy:** events hold a keyed hash of the client address, the method, a path with identifiers replaced, and the decision. No query strings, headers or bodies. Events are kept 30 days.

**Out of scope:** network-level attacks, certificate management, a compromised host.
