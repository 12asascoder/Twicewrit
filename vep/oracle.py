"""Shadow Oracle: a pure in-memory reference implementation of the helpdesk rules.

It is deliberately written independently of backend/ (no shared code, only the
contract registry's constants). After every real call VEP replays the call here and
differentially compares (a) the response and (b) the resulting state of the touched
entities. Any disagreement is a ``DivergenceAlert``: either the backend or the oracle
is wrong, and in both cases we must not silently continue.
"""

from __future__ import annotations

import copy
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vep import DivergenceAlert
from vep.canonical import canonical_json, sha256_hex, strip_volatile
from vep.contracts import ENGINEER_ID, MAX_SLOT, PRIORITIES, STATUSES, TICKET_ID, TRANSITIONS

_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_TS = "1970-01-01T00:00:00Z"  # oracle has no wall clock; volatile fields are never compared


class _E(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message)
        self.code = code


def _s(v: Any, field: str, lo: int = 0, hi: int = 10**9) -> str:
    if not isinstance(v, str):
        raise _E("VALIDATION_ERROR", f"{field} must be a string")
    s: str = v.strip()
    if not lo <= len(s) <= hi:
        raise _E("VALIDATION_ERROR", f"{field} length")
    return s


def _pat(v: Any, field: str, pattern: str) -> str:
    s = _s(v, field)
    if not re.match(pattern, s):
        raise _E("VALIDATION_ERROR", f"{field} format")
    return s


def _enum(v: Any, field: str, allowed: tuple[str, ...], *, allow_empty: bool = False, fold: bool = True) -> str:
    s = _s(v, field).lower()
    if fold:
        s = s.replace(" ", "_").replace("-", "_")
    if allow_empty and s == "":
        return s
    if s not in allowed:
        raise _E("VALIDATION_ERROR", f"{field} enum")
    return s


def _ts(v: Any, field: str) -> datetime:
    v = _s(v, field)
    try:
        dt = datetime.fromisoformat(v)
    except ValueError as e:
        raise _E("VALIDATION_ERROR", f"{field} iso") from e
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise _E("VALIDATION_ERROR", f"{field} tz")
    return dt.astimezone(UTC).replace(microsecond=0)


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class Oracle:
    def __init__(self) -> None:
        self.tickets: dict[str, dict[str, Any]] = {}
        self.engineers: dict[str, dict[str, Any]] = {}
        self.idem: dict[str, tuple[str, str, dict[str, Any]]] = {}

    # ------------------------------------------------------------------ loading
    @classmethod
    def from_snapshot(cls, snap: dict[str, Any]) -> Oracle:
        o = cls()
        o.tickets = copy.deepcopy(snap["tickets"])
        o.engineers = copy.deepcopy(snap["engineers"])
        return o

    @classmethod
    def from_seed(cls) -> Oracle:
        from scripts import seed_data as sd  # local import: only used by tests/evals

        o = cls()
        for e in sd.ENGINEERS:
            o.engineers[e["id"]] = {**e, "oncall_slots": []}
        for s in sd.SLOTS:
            o.engineers[s["engineer_id"]]["oncall_slots"].append({"id": s["id"], "start_at": s["start_at"], "end_at": s["end_at"]})
        for t in sd.TICKETS:
            o.tickets[t["id"]] = {**t, "created_at": sd.TS, "updated_at": sd.TS, "comments": []}
        for c in sd.COMMENTS:
            o.tickets[c["ticket_id"]]["comments"].append({"id": c["id"], "author": c["author"], "body": c["body"], "created_at": sd.TS})
        return o

    def state(self) -> dict[str, Any]:
        """Snapshot in the same shape as StateView.snapshot(), volatile fields removed."""
        return dict(strip_volatile({"tickets": dict(sorted(self.tickets.items())), "engineers": dict(sorted(self.engineers.items()))}))

    # ------------------------------------------------------------------ dispatch
    MUTATING = ("create_ticket", "update_ticket_status", "assign_ticket", "add_comment", "book_oncall_slot")

    def call(self, method: str, args: dict[str, Any]) -> dict[str, Any]:
        fn = getattr(self, "_" + method, None)
        if fn is None:
            return {"ok": False, "error": {"code": "UNKNOWN_METHOD"}}
        a = dict(args)
        dry = a.pop("dry_run", False)
        key = a.pop("idempotency_key", None)
        try:
            if method not in self.MUTATING:
                return {"ok": True, "data": fn(**a)}
            if not isinstance(dry, bool):
                raise _E("VALIDATION_ERROR", "dry_run")
            if key is not None and (not isinstance(key, str) or not 1 <= len(key) <= 200):
                raise _E("VALIDATION_ERROR", "idempotency_key")
            h = sha256_hex(json.dumps(a, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str))
            if key is not None and key in self.idem:
                m, ah, resp = self.idem[key]
                if m != method or ah != h:
                    raise _E("IDEMPOTENCY_CONFLICT")
                return {**copy.deepcopy(resp), "idempotent_replay": True}
            snapshot = (copy.deepcopy(self.tickets), copy.deepcopy(self.engineers))
            diff, data = fn(**a)
            if dry:
                self.tickets, self.engineers = snapshot
                return {"ok": True, "data": None, "dry_run": True, "diff": diff}
            resp = {"ok": True, "dry_run": False, "diff": diff, "data": data}
            if key is not None:
                self.idem[key] = (method, h, copy.deepcopy(resp))
            return resp
        except _E as e:
            return {"ok": False, "error": {"code": e.code}}
        except TypeError:  # wrong/missing argument names
            return {"ok": False, "error": {"code": "VALIDATION_ERROR"}}

    # ------------------------------------------------------------------ helpers
    def _need_ticket(self, tid: str) -> dict[str, Any]:
        if tid not in self.tickets:
            raise _E("NOT_FOUND")
        return self.tickets[tid]

    def _need_engineer(self, eid: str) -> dict[str, Any]:
        if eid not in self.engineers:
            raise _E("NOT_FOUND")
        return self.engineers[eid]

    @staticmethod
    def _check_version(t: dict[str, Any], expected: Any) -> None:
        """Same optimistic-concurrency rule as the backend: content hash, no timestamps."""
        if expected is None:
            return
        if not isinstance(expected, str):
            raise _E("VALIDATION_ERROR", "expected_version")
        core = {k: t[k] for k in ("id", "title", "description", "priority", "status", "requester", "assignee")}
        core["comments"] = [[c["id"], c["author"], c["body"]] for c in t["comments"]]
        if expected != sha256_hex(json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False))[:16]:
            raise _E("VERSION_CONFLICT")

    def _view(self, t: dict[str, Any]) -> dict[str, Any]:
        return copy.deepcopy(t)

    # ------------------------------------------------------------------ reads
    def _get_ticket(self, ticket_id: Any) -> dict[str, Any]:
        return self._view(self._need_ticket(_pat(ticket_id, "ticket_id", TICKET_ID)))

    def _search_tickets(self, query: Any = "", status: Any = "", priority: Any = "", assignee: Any = "", limit: Any = 20) -> list[dict[str, Any]]:
        q = _s(query, "query", 0, 200)
        st = _enum(status, "status", STATUSES, allow_empty=True)
        pr = _enum(priority, "priority", PRIORITIES, allow_empty=True, fold=False)
        asg = _s(assignee, "assignee")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise _E("VALIDATION_ERROR", "limit")
        ql = q.translate(_ASCII_LOWER)
        out = []
        for tid in sorted(self.tickets):
            t = self.tickets[tid]
            if q and ql not in t["title"].translate(_ASCII_LOWER) and ql not in t["description"].translate(_ASCII_LOWER):
                continue
            if st and t["status"] != st:
                continue
            if pr and t["priority"] != pr:
                continue
            if asg.lower() == "none":
                if t["assignee"] is not None:
                    continue
            elif asg and t["assignee"] != asg:
                continue
            row = {k: v for k, v in t.items() if k != "comments"}
            row["comment_count"] = len(t["comments"])
            out.append(copy.deepcopy(row))
        return out[:limit]

    def _list_engineers(self, available_only: Any = False) -> list[dict[str, Any]]:
        if not isinstance(available_only, bool):
            raise _E("VALIDATION_ERROR", "available_only")
        return [copy.deepcopy(e) for _, e in sorted(self.engineers.items()) if e["available"] or not available_only]

    def _get_ticket_stats(self) -> dict[str, Any]:
        def group(f: str) -> dict[str, int]:
            out: dict[str, int] = {}
            for t in self.tickets.values():
                k = t[f] if t[f] is not None else "unassigned"
                out[k] = out.get(k, 0) + 1
            return out

        return {
            "total": len(self.tickets),
            "by_status": group("status"),
            "by_priority": group("priority"),
            "by_assignee": group("assignee"),
            "unassigned_open": sum(1 for t in self.tickets.values() if t["assignee"] is None and t["status"] == "open"),
        }

    # ------------------------------------------------------------------ mutations
    def _create_ticket(self, title: Any, description: Any, priority: Any, requester: Any) -> tuple[list[Any], Any]:
        f = {
            "title": _s(title, "title", 1, 200),
            "description": _s(description, "description", 0, 4000),
            "priority": _enum(priority, "priority", PRIORITIES, fold=False),
            "status": "open",
            "requester": _s(requester, "requester", 1, 200),
            "assignee": None,
        }
        n = max((int(t[2:]) for t in self.tickets), default=0) + 1
        tid = f"T-{n:04d}"
        self.tickets[tid] = {"id": tid, **f, "created_at": _TS, "updated_at": _TS, "comments": []}
        return [{"op": "insert", "table": "tickets", "key": tid, "changes": {k: [None, v] for k, v in f.items()}}], self._view(self.tickets[tid])

    def _update_ticket_status(self, ticket_id: Any, new_status: Any, expected_version: Any = None) -> tuple[list[Any], Any]:
        tid = _pat(ticket_id, "ticket_id", TICKET_ID)
        new = _enum(new_status, "new_status", STATUSES)
        t = self._need_ticket(tid)
        self._check_version(t, expected_version)
        cur = t["status"]
        if new == cur:
            return [], self._view(t)
        if new not in TRANSITIONS[cur]:
            raise _E("INVALID_TRANSITION")
        t["status"] = new
        return [{"op": "update", "table": "tickets", "key": tid, "changes": {"status": [cur, new]}}], self._view(t)

    def _assign_ticket(self, ticket_id: Any, engineer_id: Any, expected_version: Any = None) -> tuple[list[Any], Any]:
        tid = _pat(ticket_id, "ticket_id", TICKET_ID)
        eid = _pat(engineer_id, "engineer_id", ENGINEER_ID)
        t = self._need_ticket(tid)
        self._check_version(t, expected_version)
        if t["status"] == "closed":
            raise _E("TICKET_CLOSED")
        if not self._need_engineer(eid)["available"]:
            raise _E("ENGINEER_UNAVAILABLE")
        ch: dict[str, list[Any]] = {}
        if t["assignee"] != eid:
            ch["assignee"] = [t["assignee"], eid]
        if t["status"] == "open":
            ch["status"] = ["open", "in_progress"]
        for k, (_, new) in ch.items():
            t[k] = new
        return ([{"op": "update", "table": "tickets", "key": tid, "changes": ch}] if ch else []), self._view(t)

    def _add_comment(self, ticket_id: Any, author: Any, body: Any, expected_version: Any = None) -> tuple[list[Any], Any]:
        f = {
            "ticket_id": _pat(ticket_id, "ticket_id", TICKET_ID),
            "author": _s(author, "author", 1, 200),
            "body": _s(body, "body", 1, 4000),
        }
        t = self._need_ticket(f["ticket_id"])
        self._check_version(t, expected_version)
        if t["status"] == "closed":
            raise _E("TICKET_CLOSED")
        cid = max((c["id"] for x in self.tickets.values() for c in x["comments"]), default=0) + 1
        t["comments"].append({"id": cid, "author": f["author"], "body": f["body"], "created_at": _TS})
        return [{"op": "insert", "table": "comments", "key": cid, "changes": {k: [None, v] for k, v in f.items()}}], {"id": cid, **f}

    def _book_oncall_slot(self, engineer_id: Any, start_at: Any, end_at: Any) -> tuple[list[Any], Any]:
        eid = _pat(engineer_id, "engineer_id", ENGINEER_ID)
        start, end = _ts(start_at, "start_at"), _ts(end_at, "end_at")
        e = self._need_engineer(eid)
        if not e["available"]:
            raise _E("ENGINEER_UNAVAILABLE")
        if end <= start or end - start > MAX_SLOT:
            raise _E("VALIDATION_ERROR")
        for x in self.engineers.values():
            for s in x["oncall_slots"]:
                if _ts(s["start_at"], "s") < end and start < _ts(s["end_at"], "e"):
                    raise _E("OVERLAP")
        sid = max((s["id"] for x in self.engineers.values() for s in x["oncall_slots"]), default=0) + 1
        f = {"engineer_id": eid, "start_at": _fmt(start), "end_at": _fmt(end)}
        e["oncall_slots"].append({"id": sid, "start_at": f["start_at"], "end_at": f["end_at"]})
        return [{"op": "insert", "table": "oncall_slots", "key": sid, "changes": {k: [None, v] for k, v in f.items()}}], {"id": sid, **f}


# --------------------------------------------------------------------------- comparison


def comparable(env: dict[str, Any]) -> dict[str, Any]:
    """Project an envelope onto the fields both implementations must agree on."""
    if not env.get("ok"):
        return {"ok": False, "code": (env.get("error") or {}).get("code")}
    return dict(strip_volatile({"ok": True, "diff": env.get("diff"), "data": env.get("data")}))


def compare(method: str, args: dict[str, Any], real: dict[str, Any], shadow: dict[str, Any]) -> list[str]:
    a, b = comparable(real), comparable(shadow)
    if a == b:
        return []
    return [f"{method}({canonical_json(args)}): backend={canonical_json(a)} oracle={canonical_json(b)}"]


def write_report(reports_dir: Path, task_id: str, payload: dict[str, Any]) -> Path:
    d = reports_dir / "divergence"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{task_id}-{sha256_hex(canonical_json(payload))[:8]}.json"
    p.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str))
    return p


__all__ = ["DivergenceAlert", "Oracle", "comparable", "compare", "write_report"]
