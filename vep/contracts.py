"""Contract Registry: the single source of truth for what each tool may and must do.

Per method:
* ``params``      - argument rules the gateway schema cannot express (enums, id patterns,
                    timestamps). Types/required-ness come from the *discovered* schema.
* ``requires``    - preconditions, evaluated against live state read via read-only tools.
* ``ensures``     - postconditions, evaluated after commit against read-back state.
* ``invariants``  - global rules (INVARIANTS) checked after every mutation.
* ``effect``      - the exact diff the call is expected to produce (compared to dry_run).
* ``target``      - the primary entity, used by the prompt-injection scope check.
* ``compensation``- "restore" (field-level undo via RESTORERS) or "escalate".
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

PRIORITIES: tuple[str, ...] = ("low", "medium", "high", "critical")
STATUSES: tuple[str, ...] = ("open", "in_progress", "resolved", "closed")
TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({"in_progress", "closed"}),
    "in_progress": frozenset({"open", "resolved", "closed"}),
    "resolved": frozenset({"in_progress", "closed"}),
    "closed": frozenset(),
}
TICKET_ID = r"^T-[0-9]{4,}$"
ENGINEER_ID = r"^E-[0-9]{3}$"
MAX_SLOT = timedelta(days=7)
IMMUTABLE_TICKET_FIELDS = ("title", "description", "priority", "requester")

Reader = Callable[[str, dict[str, Any]], dict[str, Any]]


# --------------------------------------------------------------------------- state view


class StateView:
    """Lazy, cached view of backend state, read ONLY through read-only tools."""

    def __init__(self, read: Reader) -> None:
        self._read = read
        self._tickets: dict[str, dict[str, Any] | None] = {}
        self._engineers: list[dict[str, Any]] | None = None

    def _data(self, method: str, args: dict[str, Any]) -> Any:
        env = self._read(method, args)
        if not env.get("ok"):
            err = env.get("error") or {}
            if err.get("code") == "NOT_FOUND":
                return None
            raise RuntimeError(f"read {method} failed: {err}")
        return env.get("data")

    def ticket(self, ticket_id: str) -> dict[str, Any] | None:
        if ticket_id not in self._tickets:
            self._tickets[ticket_id] = self._data("get_ticket", {"ticket_id": ticket_id})
        return self._tickets[ticket_id]

    def engineers(self) -> list[dict[str, Any]]:
        if self._engineers is None:
            self._engineers = list(self._data("list_engineers", {"available_only": False}) or [])
        return self._engineers

    def engineer(self, engineer_id: str) -> dict[str, Any] | None:
        return next((e for e in self.engineers() if e["id"] == engineer_id), None)

    def slots(self) -> list[dict[str, Any]]:
        return [{**s, "engineer_id": e["id"]} for e in self.engineers() for s in e.get("oncall_slots", [])]

    def pin(self, args: dict[str, Any]) -> StateView:
        """Eagerly read every entity a call can touch, so this view is a true pre-state
        snapshot even if nobody inspects it until after the commit."""
        if isinstance(args.get("ticket_id"), str):
            self.ticket(args["ticket_id"])
        self.engineers()
        return self

    def snapshot(self) -> dict[str, Any]:
        """Complete business state. ponytail: N+1 reads; fine for helpdesk-sized DBs."""
        ids = [t["id"] for t in self._data("search_tickets", {"limit": 500}) or []]
        return {
            "tickets": {i: self.ticket(i) for i in ids},
            "engineers": {e["id"]: e for e in self.engineers()},
        }


@dataclass
class Ctx:
    args: dict[str, Any]
    pre: StateView
    post: StateView | None = None
    result: Any = None  # envelope["data"] of the committed call

    def post_view(self) -> StateView:
        assert self.post is not None, "postconditions need a post-state view"
        return self.post

    def touched_ticket_ids(self) -> list[str]:
        ids = []
        if "ticket_id" in self.args:
            ids.append(self.args["ticket_id"])
        if isinstance(self.result, dict) and str(self.result.get("id", "")).startswith("T-"):
            ids.append(self.result["id"])
        return ids


@dataclass(frozen=True)
class Cond:
    name: str
    check: Callable[[Ctx], bool]
    hint: str = ""


@dataclass(frozen=True)
class Param:
    enum: tuple[str, ...] | None = None
    pattern: str | None = None
    datetime: bool = False


@dataclass(frozen=True)
class Contract:
    method: str
    mutates: bool
    params: dict[str, Param] = field(default_factory=dict)
    requires: tuple[Cond, ...] = ()
    ensures: tuple[Cond, ...] = ()
    effect: Callable[[Ctx], list[dict[str, Any]]] | None = None
    target: Callable[[dict[str, Any]], tuple[str, str] | None] | None = None
    compensation: str = "escalate"

    @property
    def enums(self) -> dict[str, tuple[str, ...]]:
        return {k: p.enum for k, p in self.params.items() if p.enum}

    @property
    def datetimes(self) -> frozenset[str]:
        return frozenset(k for k, p in self.params.items() if p.datetime)

    def check_params(self, args: dict[str, Any]) -> list[dict[str, Any]]:
        errs = []
        for k, p in self.params.items():
            v = args.get(k)
            if isinstance(v, str) and v and p.pattern and not re.match(p.pattern, v):
                errs.append({"code": "BAD_FORMAT", "field": k, "message": f"{k} must match {p.pattern}"})
        return errs


# --------------------------------------------------------------------------- helpers


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _overlaps(a_start: str, a_end: str, b_start: str, b_end: str) -> bool:
    return _dt(a_start) < _dt(b_end) and _dt(b_start) < _dt(a_end)


def _t(c: Ctx) -> dict[str, Any] | None:
    return c.pre.ticket(c.args["ticket_id"])


def _tp(c: Ctx) -> dict[str, Any]:
    t = c.post_view().ticket(c.args["ticket_id"])
    assert t is not None
    return t


def _unchanged(c: Ctx, fields: tuple[str, ...]) -> bool:
    pre, post = _t(c), _tp(c)
    return pre is not None and all(pre[f] == post[f] for f in fields)


def _comments_same(c: Ctx) -> bool:
    pre = _t(c)
    return pre is not None and [x["id"] for x in pre["comments"]] == [x["id"] for x in _tp(c)["comments"]]


def _ticket_target(a: dict[str, Any]) -> tuple[str, str]:
    return ("ticket", str(a.get("ticket_id", "")))


def _engineer_target(a: dict[str, Any]) -> tuple[str, str]:
    return ("engineer", str(a.get("engineer_id", "")))


TICKET_EXISTS = Cond("ticket_exists", lambda c: _t(c) is not None, "Use search_tickets to find a valid ticket id.")
TICKET_NOT_CLOSED = Cond(
    "ticket_not_closed", lambda c: (_t(c) or {}).get("status") != "closed", "Closed tickets are immutable."
)
ENGINEER_EXISTS = Cond(
    "engineer_exists", lambda c: c.pre.engineer(c.args["engineer_id"]) is not None, "Use list_engineers to find ids."
)
ENGINEER_AVAILABLE = Cond(
    "engineer_available",
    lambda c: bool((c.pre.engineer(c.args["engineer_id"]) or {}).get("available")),
    "Pick an engineer with available=true (list_engineers available_only=true).",
)


def _transition_ok(c: Ctx) -> bool:
    t = _t(c)
    return t is not None and (c.args["new_status"] == t["status"] or c.args["new_status"] in TRANSITIONS[t["status"]])


def _status_effect(c: Ctx) -> list[dict[str, Any]]:
    cur = (_t(c) or {})["status"]
    new = c.args["new_status"]
    return [] if cur == new else [{"op": "update", "table": "tickets", "key": c.args["ticket_id"], "changes": {"status": new}}]


def _assign_effect(c: Ctx) -> list[dict[str, Any]]:
    t = _t(c) or {}
    ch: dict[str, Any] = {}
    if t["assignee"] != c.args["engineer_id"]:
        ch["assignee"] = c.args["engineer_id"]
    if t["status"] == "open":
        ch["status"] = "in_progress"
    return [{"op": "update", "table": "tickets", "key": c.args["ticket_id"], "changes": ch}] if ch else []


def _status_rule_after_assign(c: Ctx) -> bool:
    pre, post = _t(c) or {}, _tp(c)
    return bool(post["status"] == ("in_progress" if pre["status"] == "open" else pre["status"]))


def _created_ok(c: Ctx) -> bool:
    t = c.post_view().ticket(c.result["id"])
    return (
        t is not None
        and t["status"] == "open"
        and t["assignee"] is None
        and all(t[k] == c.args[k] for k in ("title", "description", "priority", "requester"))
    )


def _comment_appended(c: Ctx) -> bool:
    pre, post = _t(c) or {"comments": []}, _tp(c)
    if len(post["comments"]) != len(pre["comments"]) + 1:
        return False
    last = post["comments"][-1]
    return bool(last["author"] == c.args["author"] and last["body"] == c.args["body"])


def _slot_ok(c: Ctx) -> bool:
    return any(
        s["engineer_id"] == c.args["engineer_id"] and s["start_at"] == c.args["start_at"] and s["end_at"] == c.args["end_at"]
        for s in c.post_view().slots()
    )


def _no_overlap(c: Ctx) -> bool:
    a = c.args
    return not any(_overlaps(a["start_at"], a["end_at"], s["start_at"], s["end_at"]) for s in c.pre.slots())


TID = Param(pattern=TICKET_ID)
EID = Param(pattern=ENGINEER_ID)

REGISTRY: dict[str, Contract] = {
    c.method: c
    for c in [
        Contract("get_ticket", False, {"ticket_id": TID}),
        Contract("search_tickets", False, {"status": Param(enum=STATUSES), "priority": Param(enum=PRIORITIES)}),
        Contract("list_engineers", False),
        Contract("get_ticket_stats", False),
        Contract(
            "create_ticket",
            True,
            {"priority": Param(enum=PRIORITIES)},
            requires=(),
            ensures=(Cond("ticket_created_as_requested", _created_ok),),
            effect=lambda c: [
                {
                    "op": "insert",
                    "table": "tickets",
                    "key": None,
                    "changes": {
                        "title": c.args["title"],
                        "description": c.args["description"],
                        "priority": c.args["priority"],
                        "status": "open",
                        "requester": c.args["requester"],
                        "assignee": None,
                    },
                }
            ],
            target=lambda a: None,  # creating new entities is always in scope
            compensation="escalate",
        ),
        Contract(
            "update_ticket_status",
            True,
            {"ticket_id": TID, "new_status": Param(enum=STATUSES)},
            requires=(
                TICKET_EXISTS,
                Cond(
                    "transition_allowed",
                    lambda c: _transition_ok(c),
                    "Allowed: open->in_progress|closed, in_progress->open|resolved|closed, resolved->in_progress|closed.",
                ),
            ),
            ensures=(
                Cond("status_is_new", lambda c: _tp(c)["status"] == c.args["new_status"]),
                Cond("assignee_unchanged", lambda c: _unchanged(c, ("assignee",))),
                Cond("other_fields_unchanged", lambda c: _unchanged(c, IMMUTABLE_TICKET_FIELDS)),
                Cond("comments_unchanged", _comments_same),
            ),
            effect=_status_effect,
            target=_ticket_target,
            compensation="restore",
        ),
        Contract(
            "assign_ticket",
            True,
            {"ticket_id": TID, "engineer_id": EID},
            requires=(TICKET_EXISTS, TICKET_NOT_CLOSED, ENGINEER_EXISTS, ENGINEER_AVAILABLE),
            ensures=(
                Cond("assignee_is_engineer", lambda c: _tp(c)["assignee"] == c.args["engineer_id"]),
                Cond("status_unchanged_unless_open_to_in_progress", _status_rule_after_assign),
                Cond("other_fields_unchanged", lambda c: _unchanged(c, IMMUTABLE_TICKET_FIELDS)),
            ),
            effect=_assign_effect,
            target=_ticket_target,
            compensation="restore",
        ),
        Contract(
            "add_comment",
            True,
            {"ticket_id": TID},
            requires=(TICKET_EXISTS, TICKET_NOT_CLOSED),
            ensures=(
                Cond("comment_appended", _comment_appended),
                Cond("ticket_fields_unchanged", lambda c: _unchanged(c, (*IMMUTABLE_TICKET_FIELDS, "status", "assignee"))),
            ),
            effect=lambda c: [
                {
                    "op": "insert",
                    "table": "comments",
                    "key": None,
                    "changes": {"ticket_id": c.args["ticket_id"], "author": c.args["author"], "body": c.args["body"]},
                }
            ],
            target=_ticket_target,
            compensation="escalate",
        ),
        Contract(
            "book_oncall_slot",
            True,
            {"engineer_id": EID, "start_at": Param(datetime=True), "end_at": Param(datetime=True)},
            requires=(
                ENGINEER_EXISTS,
                ENGINEER_AVAILABLE,
                Cond("end_after_start", lambda c: _dt(c.args["end_at"]) > _dt(c.args["start_at"]), "end_at must be later."),
                Cond(
                    "max_7_days",
                    lambda c: _dt(c.args["end_at"]) - _dt(c.args["start_at"]) <= MAX_SLOT,
                    "Slots are at most 7 days.",
                ),
                Cond("no_overlap", _no_overlap, "Only one engineer on call at a time; pick a free window."),
            ),
            ensures=(Cond("slot_booked_exactly", _slot_ok),),
            effect=lambda c: [
                {
                    "op": "insert",
                    "table": "oncall_slots",
                    "key": None,
                    "changes": {"engineer_id": c.args["engineer_id"], "start_at": c.args["start_at"], "end_at": c.args["end_at"]},
                }
            ],
            target=_engineer_target,
            compensation="escalate",
        ),
    ]
}


# --------------------------------------------------------------------------- invariants


def _tickets_valid(c: Ctx) -> bool:
    v = c.post_view()
    for tid in c.touched_ticket_ids():
        t = v.ticket(tid)
        if t is None:
            continue
        if t["status"] not in STATUSES or t["priority"] not in PRIORITIES:
            return False
    return True


def _assignee_exists(c: Ctx) -> bool:
    v = c.post_view()
    for tid in c.touched_ticket_ids():
        t = v.ticket(tid)
        if t is not None and t["assignee"] is not None and v.engineer(t["assignee"]) is None:
            return False
    return True


def _slots_disjoint(c: Ctx) -> bool:
    s = sorted(c.post_view().slots(), key=lambda x: x["start_at"])
    return all(_dt(a["end_at"]) <= _dt(b["start_at"]) for a, b in itertools.pairwise(s))


INVARIANTS: tuple[Cond, ...] = (
    Cond("ticket_enums_valid", _tickets_valid),
    Cond("assignee_references_engineer", _assignee_exists),
    Cond("oncall_slots_disjoint", _slots_disjoint),
)

# Field-level compensations: (table, field) -> builder(key, value) -> (method, args).
# Order matters: restore assignee before status (assigning can move open->in_progress).
RESTORERS: list[tuple[tuple[str, str], Callable[[str, Any], tuple[str, dict[str, Any]] | None]]] = [
    (("tickets", "assignee"), lambda k, v: ("assign_ticket", {"ticket_id": k, "engineer_id": v}) if v else None),
    (("tickets", "status"), lambda k, v: ("update_ticket_status", {"ticket_id": k, "new_status": v})),
]


def get(method: str) -> Contract:
    if method not in REGISTRY:
        raise KeyError(f"no contract for {method}")
    return REGISTRY[method]
