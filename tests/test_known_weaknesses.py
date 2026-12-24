"""Known weaknesses still open after the P0 fixes (see docs/AUDIT.md). Each test PASSES
while the weakness exists; when a fix lands it fails: invert it into a regression test.
Fixed items (P3, P3b, P4, P5) now live in tests/test_concurrency_recovery.py."""

import json

from vep.canonical import canonical_json, sha256_hex
from vep.ledger import verify_chain


def _run(make_executor):
    x = make_executor("Reopen ticket T-0004")
    x.execute("update_ticket_status", {"ticket_id": "T-0004", "new_status": "in_progress"}, intent={"status": "in_progress"})
    x.finish()
    return x


def test_P1_tail_truncation_undetected(make_executor, tmp_path):
    """Cutting the log back to before a whole commit (intent included) leaves a valid chain."""
    _run(make_executor)
    p = tmp_path / "ledger.jsonl"
    lines = p.read_text().splitlines()
    cut = next(i for i, line in enumerate(lines) if json.loads(line)["kind"] == "commit_intent")
    p.write_text("\n".join(lines[:cut]) + "\n")
    ok, _ = verify_chain(p)
    assert ok  # needs an external anchor (published head hash) to detect


def test_P2_full_rewrite_undetected(make_executor, tmp_path):
    _run(make_executor)
    p = tmp_path / "ledger.jsonl"
    entries = [json.loads(line) for line in p.read_text().splitlines()]
    prev = "0" * 64
    for e in entries:
        e.pop("hash")
        if e["kind"] == "commit":
            e["args"]["new_status"] = "closed"  # forge history
        e["prev_hash"] = prev
        e["hash"] = sha256_hex(canonical_json(e))
        prev = e["hash"]
    p.write_text("".join(canonical_json(e) + "\n" for e in entries))
    ok, _ = verify_chain(p)
    assert ok  # anyone with write access can re-hash; needs an HMAC key or external anchor


def test_P6_canonical_json_not_jcs():
    # RFC 8785 serialises numbers per ECMAScript: 1.0 -> "1"
    assert canonical_json({"a": 1.0}) == '{"a":1.0}'
