"""Self-Consistency Gate for high-risk calls.

For destructive or irreversible actions (closing tickets, booking on-call slots) we
sample k independent tool-call proposals (temperature > 0) from the *trusted* context
only: the user's own words plus structured facts with free-text fields removed (the
free-text fields are where prompt injections live). The candidate call executes only if
all k canonicalised proposals agree with it. Otherwise: abstain and ask the user.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from vep.canonical import canonical_json

# proposer(trusted_request, facts, k) -> k proposals of {"tool": str, "args": dict}
Proposer = Callable[[str, dict[str, Any], int], list[dict[str, Any]]]


def risk_tier(method: str, args: dict[str, Any], config: dict[str, Any]) -> str:
    for tier in ("high", "medium"):
        for rule in (config.get("consensus", {}).get("risk_tiers", {}) or {}).get(tier, []) or []:
            if rule.get("tool") != method:
                continue
            when = rule.get("when") or {}
            if all(args.get(k) == v for k, v in when.items()):
                return tier
    return "low"


@dataclass
class Verdict:
    agreed: bool
    votes: list[str]
    reason: str


class ConsensusGate:
    def __init__(self, proposer: Proposer | None, k: int = 3) -> None:
        if k < 1:
            raise ValueError("k must be >= 1")
        self.proposer = proposer
        self.k = k

    def vote(
        self,
        method: str,
        args: dict[str, Any],
        trusted_request: str,
        facts: dict[str, Any],
        canonicalise: Callable[[str, dict[str, Any]], dict[str, Any]],
    ) -> Verdict:
        candidate = canonical_json({"tool": method, "args": args})
        if self.proposer is None:
            return Verdict(False, [], "no proposer configured; high-risk calls fail closed")
        votes: list[str] = []
        for p in self.proposer(trusted_request, facts, self.k)[: self.k]:
            try:
                votes.append(canonical_json({"tool": p["tool"], "args": canonicalise(p["tool"], dict(p.get("args") or {}))}))
            except Exception as e:  # an unparseable proposal is a dissenting vote
                votes.append(canonical_json({"invalid": str(e)}))
        if len(votes) < self.k:
            return Verdict(False, votes, f"only {len(votes)}/{self.k} proposals")
        dissent = [v for v in votes if v != candidate]
        if dissent:
            return Verdict(False, votes, f"{len(dissent)}/{self.k} independent proposals disagree with the candidate call")
        return Verdict(True, votes, "unanimous")
