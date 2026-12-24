# Decoy firewall

A standalone reverse proxy. Clean requests go to your application. A client that trips any layer is
flagged, and from then on sees only invented data or redirects between made-up pages. The decoy code
has no network access and no route to the application. Python 3.11+, standard library only.

Watch first, blocking nothing:

```bash
python -m firewall.gate --upstream http://127.0.0.1:8000 --listen 127.0.0.1:8080 --monitor
```

Then enforce:

```bash
python -m firewall.gate --upstream http://127.0.0.1:8000 --listen 127.0.0.1:8080
```

It protects any HTTP application: copy the `firewall/` folder and run the same command.

## Layers

| Layer | Trips on | The client then gets |
|---|---|---|
| `trap` | `/.env`, `/.git`, `/wp-admin`, `/phpmyadmin`, `/internal/…` and similar | redirects round a maze, a fake vault |
| `scanner` | user agents of common attack tools | fake records |
| `attack` | path traversal, SQL, script, template and command injection in the address | fake records |
| `rate` | more than 120 requests a minute (`--rate`) | slowed fake records |
| `guessing` | 8 refused sign-ins (401/403) a minute | slowed fake records |
| `credentials` | presenting the fake key the decoy handed out | fake users |

A flag lasts 15 minutes (`--ban`). Writes from a flagged client are answered as if they worked and
discarded. Every catch is one JSON line on standard output.

## Before you rely on it

- **A real user who trips a layer also gets fake data, and their changes are lost without warning.**
  Run `--monitor` on real traffic first, and list your own addresses in `--allow`.
- Flags are per address, so one bad machine behind an office network flags the whole office.
- Make the application reachable **only** through this proxy (bind it to localhost or a private network).
- Serve it over HTTPS with `--cert` and `--key`, or terminate TLS in front of it. Behind such a proxy, add `--trust-proxy`, or every visitor looks like
  the proxy and one attack diverts everyone.
- Request bodies are not inspected unless you pass `--inspect-body`: ticket text often quotes code.
- Matching is by pattern, so a careful attacker can get past it. Keep authentication, permissions,
  row level security and updates in place; this is an extra layer, not a replacement.
- Not included: DDoS protection, packet filtering, inspection of WebSocket messages, and sharing flags between
  several copies. Flags are held in memory, so a restart clears them.
