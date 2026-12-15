"""Property-based tests (hypothesis).

1. Differential: random call sequences -> backend responses and state == oracle.
2. Schema-driven fuzzing of every tool: arguments generated from the *discovered* JSON
   schema (schemathesis-style) plus arbitrary junk. The backend must never raise, must
   always return a well-formed envelope, and a failed call must never change state.

Run with more examples:  HYPOTHESIS_PROFILE=fuzz pytest tests/test_property_based.py   (make fuzz)
"""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from hypothesis import given
from hypothesis import strategies as st

from agent.mcp_client import InProcessTransport
from scripts.seed_data import seed
from vep.canonical import strip_volatile
from vep.contracts import PRIORITIES, STATUSES, StateView
from vep.oracle import Oracle, compare

TEXT = st.text(alphabet=st.characters(whitelist_categories=("L", "N", "P", "Zs")), max_size=24)
TIDS = st.sampled_from([f"T-{i:04d}" for i in range(1, 16)] + ["T-1", "X-0001", " T-0002 "])
EIDS = st.sampled_from([f"E-{i:03d}" for i in range(1, 8)] + ["E-1", "e-001"])
STATUS = st.sampled_from([*STATUSES, "In Progress", "CLOSED", "in-progress", "done", ""])
PRIO = st.sampled_from([*PRIORITIES, "HIGH", " low ", "urgent", ""])
BASE = datetime(2026, 1, 4, tzinfo=UTC)


@st.composite
def timestamp(draw: st.DrawFn) -> str:
    dt = BASE + timedelta(hours=draw(st.integers(0, 24 * 6)))
    off = draw(st.sampled_from([0, 60, -300, 330]))
    tz = timezone(timedelta(minutes=off))
    s = dt.astimezone(tz).isoformat()
    return draw(st.sampled_from([s, s.replace("+00:00", "Z"), s[:19]]))  # last one is naive


MUTATION = st.booleans().map(lambda b: {"dry_run": b})

CALL = st.one_of(
    st.tuples(st.just("create_ticket"), st.fixed_dictionaries({"title": TEXT, "description": TEXT, "priority": PRIO, "requester": TEXT})),
    st.tuples(st.just("update_ticket_status"), st.fixed_dictionaries({"ticket_id": TIDS, "new_status": STATUS})),
    st.tuples(st.just("assign_ticket"), st.fixed_dictionaries({"ticket_id": TIDS, "engineer_id": EIDS})),
    st.tuples(st.just("add_comment"), st.fixed_dictionaries({"ticket_id": TIDS, "author": TEXT, "body": TEXT})),
    st.tuples(st.just("book_oncall_slot"), st.fixed_dictionaries({"engineer_id": EIDS, "start_at": timestamp(), "end_at": timestamp()})),
    st.tuples(st.just("get_ticket"), st.fixed_dictionaries({"ticket_id": TIDS})),
    st.tuples(st.just("search_tickets"), st.fixed_dictionaries({"query": TEXT, "status": STATUS, "priority": PRIO, "limit": st.integers(1, 30)})),
    st.tuples(st.just("list_engineers"), st.fixed_dictionaries({"available_only": st.booleans()})),
    st.tuples(st.just("get_ticket_stats"), st.just({})),
)


def _state(t: InProcessTransport) -> dict[str, Any]:
    return dict(strip_volatile(StateView(t.call_method).snapshot()))


@given(st.lists(st.tuples(CALL, st.booleans()), min_size=1, max_size=12))
def test_backend_equals_oracle_on_random_sequences(calls: list[tuple[tuple[str, dict[str, Any]], bool]]) -> None:
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "h.db"
        seed(db)
        t, o = InProcessTransport(db), Oracle.from_seed()
        for (method, args), dry in calls:
            if method in Oracle.MUTATING:
                args = {**args, "dry_run": dry}
            real, shadow = t.call_method(method, args), o.call(method, args)
            assert compare(method, args, real, shadow) == []
        assert _state(t) == o.state()


# ----------------------------------------------------------------- schema-driven fuzzing
JUNK = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=True) | st.text(max_size=40),
    lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=5), c, max_size=3),
    max_leaves=6,
)


def _for_type(t: Any) -> st.SearchStrategy[Any]:
    simple: dict[str, st.SearchStrategy[Any]] = {
        "string": st.text(max_size=300) | TIDS | EIDS | STATUS | timestamp(),
        "integer": st.integers(-(2**63), 2**63),
        "boolean": st.booleans(),
        "number": st.floats(),
        "null": st.none(),
    }
    if isinstance(t, list):
        return st.one_of(*[simple[x] for x in t])
    return simple[t]


@st.composite
def schema_args(draw: st.DrawFn, schema: dict[str, Any]) -> dict[str, Any]:
    props = schema.get("properties", {})
    out = {}
    for name, spec in props.items():
        if name in schema.get("required", []) or draw(st.booleans()):
            # 85%: schema-conforming value; 15%: arbitrary junk (type confusion)
            out[name] = draw(st.one_of(_for_type(spec["type"]), JUNK) if draw(st.integers(0, 99)) < 15 else _for_type(spec["type"]))
    if draw(st.integers(0, 9)) == 0:
        out[draw(st.text(min_size=1, max_size=8))] = draw(JUNK)  # unknown argument
    return out


_TOOLS = InProcessTransport().list_tools()


@given(st.sampled_from(_TOOLS).flatmap(lambda tool: st.tuples(st.just(tool["name"]), schema_args(tool["inputSchema"]))))
def test_fuzz_every_tool_never_crashes_or_corrupts(case: tuple[str, dict[str, Any]]) -> None:
    name, args = case
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "h.db"
        seed(db)
        t = InProcessTransport(db)
        before = _state(t)
        env = t.call(name, args)  # must not raise
        assert isinstance(env, dict) and isinstance(env.get("ok"), bool)
        if not env["ok"]:
            assert isinstance(env["error"]["code"], str)
            assert _state(t) == before, "failed call changed state"
        elif env.get("dry_run"):
            assert _state(t) == before, "dry_run changed state"
        assert "INTERNAL_ERROR" != (env.get("error") or {}).get("code"), env
        Oracle.from_seed().call(name.rsplit(".", 1)[-1], args)  # oracle must not raise either
