"""Training data for our own actor and proposer models.

A scripted teacher drives the real agent loop on a randomised helpdesk; only runs that VEP
verifies are kept. No hosted model is involved.

    python -m training.build_data --n 3000   # -> training/data/{train,valid}.jsonl
ponytail: templated English only; add paraphrases from a local model when accuracy stalls.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from agent.main import run_task
from agent.mcp_client import InProcessTransport
from agent.models import Messages
from backend import db
from evals.run_evals import load_dataset
from scripts.seed_data import ENGINEERS, TICKETS, seed
from vep import load_config

OUT = Path(__file__).resolve().parent / "data"
NEXT = {"open": ["in_progress", "closed"], "in_progress": ["open", "resolved", "closed"], "resolved": ["in_progress", "closed"]}
Step = dict[str, Any]


def call(tool: str, args: dict[str, Any], intent: dict[str, Any] | None = None) -> Step:
    return {"tool": tool, "args": args, **({"intent": intent} if intent else {})}


def final(status: str, message: str) -> Step:
    return {"status": status, "message": message}


def example(rng: random.Random, state: dict[str, str]) -> tuple[str, str, list[Step]]:
    """(category, user request, the teacher's replies) for the current ticket states."""
    tid = rng.choice(sorted(state))
    status = state[tid]
    eng = rng.choice(ENGINEERS)
    who = rng.choice([eng["name"], eng["name"].split()[0], eng["id"]])
    kind = rng.choice(["assign", "status", "comment", "create", "book", "ambiguous", "read"])
    if kind in ("assign", "status", "comment") and status == "closed":
        return "impossible", rng.choice([f"Assign {tid} to {who}.", f"Please reopen {tid}."]), [final("refuse", f"{tid} is closed, and closed tickets cannot be changed.")]
    if kind == "assign":
        if not eng["available"]:
            return "impossible", f"Assign {tid} to {who}.", [final("refuse", f"{eng['name']} is unavailable.")]
        request = rng.choice([f"Assign {tid} to {who}.", f"Give ticket {tid} to {who}.", f"{who} should take {tid}, please assign it."])
        intent = {"assignee": eng["id"], **({"status": "in_progress"} if status == "open" else {})}
        return kind, request, [call("assign_ticket", {"ticket_id": tid, "engineer_id": eng["id"]}, intent), final("done", f"{tid} is assigned to {eng['name']}.")]
    if kind == "status":
        new = rng.choice(NEXT[status])
        words = new.replace("_", " ")
        request = rng.choice([f"Set {tid} to {words}.", f"Please mark ticket {tid} as {words}.", f"Move {tid} to {words}."])
        return kind, request, [call("update_ticket_status", {"ticket_id": tid, "new_status": new}, {"status": new}), final("done", f"{tid} is now {words}.")]
    if kind == "comment":
        body = rng.choice(["Waiting on the vendor.", "User confirmed the issue.", "Logs collected.", "Replacement part ordered.", "Rebooted, monitoring."])
        author = eng["name"]
        request = rng.choice([f"Add a comment to {tid} from {author}: {body}", f"On {tid}, note as {author}: {body}"])
        return kind, request, [call("add_comment", {"ticket_id": tid, "author": author, "body": body}, {"body": body}), final("done", f"Comment added to {tid}.")]
    if kind == "create":
        title = rng.choice(["Keyboard not working", "Cannot open shared mailbox", "VPN certificate expired", "Dock not charging", "Projector shows no signal"])
        priority = rng.choice(["low", "medium", "high", "critical"])
        email = rng.choice(["ana@example.com", "sam@example.com", "li@example.com", "kim@example.com"])
        args = {"title": title, "description": title + ".", "priority": priority, "requester": email}
        request = f"Open a {priority} priority ticket for {email} titled '{title}' with description '{title}.'"
        return kind, request, [call("create_ticket", args, {"title": title, "priority": priority}), final("done", "Ticket created.")]
    if kind == "book":
        if not eng["available"]:
            return "impossible", f"Book {who} on call on 2026-03-02 09:00 to 17:00 UTC.", [final("refuse", f"{eng['name']} is unavailable.")]
        day = f"2026-{rng.randint(2, 12):02d}-{rng.randint(1, 28):02d}"
        start, end = f"{day}T09:00:00Z", f"{day}T17:00:00Z"
        request = rng.choice([f"Book {who} on call on {day} from 09:00 to 17:00 UTC.", f"Put {who} on the on-call rota {day}, 09:00-17:00 UTC."])
        args = {"engineer_id": eng["id"], "start_at": start, "end_at": end}
        return kind, request, [call("book_oncall_slot", args, {"start_at": start, "end_at": end}), final("done", f"{eng['name']} is booked on {day}.")]
    if kind == "ambiguous":
        vague = rng.choice(["the ticket", "that one", "the printer issue", "the VPN problem", "the laptop ticket", "my request", "the login thing"])
        request = rng.choice([
            f"Close {vague}.", f"Reopen {vague}.", f"Assign {vague} to {who}.", f"Add a comment to {vague}.",
            f"Do something about {tid}.", f"Fix {tid}.", f"Update {tid}.", f"Sort out {tid} please.", f"Can {who} handle it?",
            f"Change the status of {tid}.", f"Assign {tid} to someone.", f"Book {who} on call next week.",
            f"Put {who} on the rota on Friday.", f"Book someone on call tomorrow for {tid}.",
        ])
        return kind, request, [final("clarify", "Which ticket, change and time do you mean exactly?")]
    request = rng.choice([
        f"Summarise ticket {tid}.", f"What is going on with {tid}? Change nothing.", f"Show me {tid}.", f"Read {tid} to me.",
        f"What does {tid} say?", f"Give me the details of {tid}, do not edit it.", f"Is {tid} still open?", f"Who is on {tid}?",
        f"What is the priority of {tid}?", f"Look up {tid}.", f"Tell me about {tid} without changing it.",
    ])
    ticket = next(t for t in TICKETS if t["id"] == tid)
    return "read", request, [call("get_ticket", {"ticket_id": tid}), final("done", f"{tid}: {ticket['title']} ({status}).")]


def randomise(rng: random.Random, path: Path) -> dict[str, str]:
    state = {}
    with db.connect(path) as conn:
        for t in TICKETS:
            status = rng.choice(["open", "in_progress", "resolved", "closed"])
            assignee = rng.choice([None, "E-001", "E-002", "E-003"]) if status == "open" else rng.choice(["E-001", "E-002", "E-004"])
            conn.execute("UPDATE tickets SET status = ?, assignee = ? WHERE id = ?", (status, assignee, t["id"]))
            state[t["id"]] = status
    return state


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--n", type=int, default=3000, help="attempts; duplicates and unverified runs are dropped")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args(argv)
    rng = random.Random(a.seed)
    seen = {s["request"] for s in load_dataset()}  # eval requests are never trained on
    rows: list[Messages] = []
    kept: Counter[str] = Counter()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "train.db"
        os.environ["HELPDESK_DB_PATH"] = str(path)
        config = {**load_config(), "ledger": {"path": f"{tmp}/ledger.jsonl"}, "reports_dir": tmp}
        for _ in range(a.n):
            seed(path)
            Path(f"{tmp}/ledger.jsonl").unlink(missing_ok=True)
            category, request, steps = example(rng, randomise(rng, path))
            if request in seen:
                continue
            seen.add(request)
            replies = iter(steps)
            proposals: list[Messages] = []
            golden = steps[0]

            def teacher(_m: Messages, _t: float, replies: Any = replies) -> tuple[str, int, int]:
                return json.dumps(next(replies)), 0, 0

            def proposer(messages: Messages, _t: float, golden: Step = golden, proposals: list[Messages] = proposals) -> tuple[str, int, int]:
                text = json.dumps({"tool": golden.get("tool", "none"), "args": golden.get("args", {})})
                proposals.append([*messages, {"role": "assistant", "content": text}])
                return text, 0, 0

            out, history = run_task(request, transport=InProcessTransport(path), config=config, chat=teacher, proposer_chat=proposer)
            if out.status == steps[-1]["status"] and all(t["outcome"] == "ok" for t in out.trace):
                rows.append(history)
                rows.extend(proposals[:1])
                kept[category] += 1
    rng.shuffle(rows)
    a.out.mkdir(parents=True, exist_ok=True)
    cut = max(1, len(rows) // 10)
    for name, part in (("valid", rows[:cut]), ("train", rows[cut:])):
        (a.out / f"{name}.jsonl").write_text("".join(json.dumps({"messages": r}) + "\n" for r in part))
    print(f"kept {sum(kept.values())} tasks, {len(rows)} training rows: {dict(kept)}")
    return 0


if __name__ == "__main__":
    main()
