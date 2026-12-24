"""The hash-chained ledger, one chain per company, stored in Postgres."""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from typing import Any

from server.db import one, q, session
from vep.canonical import canonical_json, sha256_hex
from vep.ledger import GENESIS, Ledger, verify_chain


class PgLedger(Ledger):
    def __init__(self, company_id: str, user_id: str) -> None:  # no file, so no super().__init__
        self.company_id, self.user_id = company_id, user_id

    def _lines(self) -> list[str]:
        with session(self.user_id) as c:
            return [r["entry"] for r in q(c, "select entry from audit_ledger where company_id = :c order by seq", c=self.company_id)]

    def append(self, task_id: str, kind: str, **fields: Any) -> dict[str, Any]:
        with session(self.user_id) as c:
            # serialises appends across workers; the primary key would reject a fork anyway
            q(c, "select pg_advisory_xact_lock(hashtext('ledger:' || :c))", c=self.company_id)
            last = one(c, "select seq, hash from audit_ledger where company_id = :c order by seq desc limit 1", c=self.company_id)
            entry = {"seq": last["seq"] + 1 if last else 0, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                     "prev_hash": last["hash"] if last else GENESIS, "task_id": task_id, "kind": kind,
                     "company_id": self.company_id, "actor_id": self.user_id, **fields}
            normal: dict[str, Any] = json.loads(canonical_json(entry))
            normal["hash"] = sha256_hex(canonical_json(normal))
            q(c, "insert into audit_ledger (company_id, seq, task_id, kind, entry, hash) values (:c, :s, :t, :k, :e, :h)",
              c=self.company_id, s=normal["seq"], t=task_id, k=kind, e=canonical_json(normal), h=normal["hash"])
        return normal

    def verify(self) -> tuple[bool, list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chain.jsonl"
            path.write_text("".join(line + "\n" for line in self._lines()))
            return verify_chain(path)
