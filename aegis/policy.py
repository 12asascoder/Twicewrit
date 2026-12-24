"""Deterministic decisions: signals -> risk score -> action. No I/O and no model, so the
gateway and the control plane's simulator give the same answer for the same input."""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

WEIGHTS = {"honeytoken": 95, "attack": 80, "trap": 80, "scanner": 75, "guessing": 65, "rate": 50, "oversize": 50, "content_type": 50, "burst": 30}
EXPLAIN = {
    "honeytoken": "presented a key that only the decoy ever handed out",
    "attack": "address matches an injection or path traversal pattern",
    "trap": "asked for a path no real user needs",
    "scanner": "identifies itself as an attack tool",
    "guessing": "repeated refused sign-ins",
    "rate": "more requests than the limit allows",
    "burst": "request rate close to the limit",
    "oversize": "request body larger than the limit",
    "content_type": "body of a type this application does not accept",
    "history": "earlier suspicious activity that has not yet expired",
    "blocked": "an administrator blocked this client",
    "rule": "matched a custom rule",
}
RULE_ACTIONS = ("MONITOR", "RATE_LIMIT", "CHALLENGE", "DENY")  # rules can only tighten, never wave through
DEFAULT: dict[str, Any] = {
    "mode": "monitor",
    "rate_per_minute": 120,
    "failures_per_minute": 8,
    "bands": {"monitor": 25, "verify": 50, "isolate": 75, "deny": 90},
    "decay_seconds": 900,
    "rotation": {"interval_seconds": 60, "paused": False},
    "inspect_body": True,  # match attack patterns in request bodies too
    "max_body_kb": 1000,  # the gateway itself never accepts more than this
    "content_types": [],  # empty: any
    "rules": [],  # {name, path_prefix, method, action, priority, enabled, expires}
    "exclusions": [],  # {signal, path_prefix, expires}: narrow, and they always expire
}
SENSITIVE = ("login", "signin", "auth", "token", "password", "session", "reset", "mfa")


def validate(config: dict[str, Any]) -> dict[str, Any]:
    """Return a complete config or raise ValueError. Invalid updates never replace a good one."""
    c = {**DEFAULT, **config}
    if set(config) - set(DEFAULT):
        raise ValueError(f"unknown settings: {sorted(set(config) - set(DEFAULT))}")
    if c["mode"] not in ("monitor", "enforce"):
        raise ValueError("mode must be monitor or enforce")
    bands = c["bands"]
    if not (isinstance(bands, dict) and set(bands) == set(DEFAULT["bands"]) and all(isinstance(v, int) for v in bands.values())
            and 0 < bands["monitor"] < bands["verify"] < bands["isolate"] < bands["deny"] <= 100):
        raise ValueError("bands must rise: 0 < monitor < verify < isolate < deny <= 100")
    for key, low, high in (("rate_per_minute", 5, 100_000), ("failures_per_minute", 2, 1000), ("decay_seconds", 0, 86_400), ("max_body_kb", 1, 1000)):
        if not isinstance(c[key], int) or not low <= c[key] <= high:
            raise ValueError(f"{key} must be between {low} and {high}")
    if not isinstance(c["inspect_body"], bool):
        raise ValueError("inspect_body must be true or false")
    types = c["content_types"]
    if not isinstance(types, list) or not all(isinstance(t, str) and re.fullmatch(r"[\w.+-]+/[\w.+-]+", t) for t in types):
        raise ValueError("content_types is a list such as application/json")
    c["content_types"] = [t.lower() for t in types]
    if not isinstance(c["rules"], list) or not isinstance(c["exclusions"], list) or len(c["rules"]) + len(c["exclusions"]) > 100:
        raise ValueError("at most 100 rules and exclusions")
    rotation = c["rotation"]
    if not isinstance(rotation, dict) or not isinstance(rotation.get("interval_seconds"), int) or not 10 <= rotation["interval_seconds"] <= 3600:
        raise ValueError("rotation interval must be 10 to 3600 seconds")
    for r in c["rules"]:
        if not isinstance(r, dict) or not isinstance(r.get("priority", 100), int) or not r.get("name") or not str(r.get("path_prefix", "")).startswith("/") or r.get("action") not in RULE_ACTIONS:
            raise ValueError(f"each rule needs a name, a path prefix and one of {', '.join(RULE_ACTIONS)}")
    for x in c["exclusions"]:
        if not isinstance(x, dict) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(x.get("expires", ""))) or x.get("signal") not in WEIGHTS or x.get("signal") == "honeytoken" or not str(x.get("path_prefix", "")).startswith("/") :
            raise ValueError("an exclusion needs a signal (not honeytoken), a path prefix and an expiry date")
    return c


def _live(item: dict[str, Any], path: str, today: str) -> bool:
    return item.get("enabled", True) and path.startswith(item["path_prefix"]) and (not item.get("expires") or item["expires"] >= today)


def score(signals: list[str]) -> int:
    if not signals:
        return 0
    return min(100, max(WEIGHTS.get(s, 0) for s in signals) + 5 * (len(signals) - 1))


def decide(config: dict[str, Any], signals: list[str], *, method: str, path: str, credentials: bool,
           history: int = 0, blocked: bool = False, version: int = 0, now: float | None = None) -> dict[str, Any]:
    """`history` is the client's decayed earlier score. `credentials` means the request
    carries a cookie or authorization header."""
    now = time.time() if now is None else now
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    excluded = {x["signal"] for x in config["exclusions"] if _live(x, path, today)}
    reasons = [s for s in signals if s not in excluded]
    risk = score(reasons)
    if history > risk:
        risk, reasons = history, [*reasons, "history"]
    rule = next((r for r in sorted(config["rules"], key=lambda r: r.get("priority", 100))
                 if _live(r, path, today) and r.get("method", "*") in ("*", method)), None)
    bands = config["bands"]
    # a decoy only ever gets anonymous, read-only requests that have nothing to do with signing in
    decoy_ok = method in ("GET", "HEAD") and not credentials and not any(w in path.lower() for w in SENSITIVE)
    if blocked:
        action, risk, reasons = "DENY", 100, [*reasons, "blocked"]
    elif risk >= bands["deny"]:
        action = "DENY"
    elif risk >= bands["isolate"]:
        action = "DECOY" if decoy_ok else "REAUTHENTICATE" if credentials else "DENY"
    elif risk >= bands["verify"]:
        action = "RATE_LIMIT" if "rate" in reasons else "REAUTHENTICATE" if credentials else "CHALLENGE"
    elif risk >= bands["monitor"]:
        action = "MONITOR"
    else:
        action = "ALLOW"
    if rule and not blocked:
        order = ("ALLOW", "MONITOR", "RATE_LIMIT", "CHALLENGE", "REAUTHENTICATE", "DECOY", "DENY")
        if order.index(rule["action"]) > order.index(action):
            action, reasons = rule["action"], [*reasons, "rule"]
    enforced = config["mode"] == "enforce" or blocked
    return {"id": uuid.uuid4().hex, "ts": now, "policy_version": version, "score": risk, "reasons": reasons, "action": action,
            "enforced": enforced, "destination": "decoy" if enforced and action == "DECOY" else
            "origin" if not enforced or action in ("ALLOW", "MONITOR") else "none", "rule": rule["name"] if rule else None}
