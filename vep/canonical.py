"""Canonical JSON, hashing, and argument normalisation.

Canonical JSON = sorted keys, no whitespace, UTF-8. Two semantically equal argument sets
must produce byte-identical canonical JSON, so hashes (idempotency keys, ledger chain,
consensus votes) are stable.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

# version: backend-side content hash used for optimistic concurrency; derived, never compared
VOLATILE_FIELDS = frozenset({"created_at", "updated_at", "version"})


class CanonicalisationError(ValueError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(data: str | bytes) -> str:
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


def idempotency_key(method: str, canonical_args: dict[str, Any], task_id: str, step: int | str) -> str:
    """Deterministic per call site: hash(method + canonical args + task id + step index).
    The step index keeps two intentional identical calls in one task distinct, while a
    retry of the same step (or a resumed task replaying its steps in order) reuses its key."""
    return "vep-" + sha256_hex(canonical_json([method, canonical_args, task_id, step]))[:40]


def iso_utc(value: str, field: str) -> str:
    """ISO-8601 with an explicit offset -> 'YYYY-MM-DDTHH:MM:SSZ'. Naive times are rejected."""
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError as e:
        raise CanonicalisationError(field, f"not ISO-8601: {value!r}") from e
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise CanonicalisationError(field, "timezone offset required (e.g. 'Z' or '+02:00')")
    return dt.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalise_enum(value: str, allowed: tuple[str, ...], field: str) -> str:
    v = value.strip().lower().replace("-", "_").replace(" ", "_")
    if v not in allowed:
        raise CanonicalisationError(field, f"must be one of {list(allowed)}, got {value!r}")
    return v


def normalise_args(args: dict[str, Any], *, enums: dict[str, tuple[str, ...]], datetimes: frozenset[str]) -> dict[str, Any]:
    """Trim strings, normalise enum spellings, convert timestamps to canonical UTC."""
    out: dict[str, Any] = {}
    for k, v in args.items():
        if isinstance(v, str):
            v = v.strip()
            if k in enums and v != "":
                v = normalise_enum(v, enums[k], k)
            elif k in datetimes:
                v = iso_utc(v, k)
        out[k] = v
    return out


def strip_volatile(obj: Any) -> Any:
    """Remove wall-clock fields recursively (they legitimately differ between replicas)."""
    if isinstance(obj, dict):
        return {k: strip_volatile(v) for k, v in obj.items() if k not in VOLATILE_FIELDS}
    if isinstance(obj, list):
        return [strip_volatile(v) for v in obj]
    return obj
