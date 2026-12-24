"""Statistical baselines over recorded traffic. Advisory only: nothing here blocks anyone,
the fixed rules in policy.py do that.

A value is unusual when it is far above what came before it, measured with the median and the
median absolute deviation, which a few earlier spikes do not drag around.
ponytail: no daily or weekly seasonality and no trained model; add them when weeks of real
traffic exist to evaluate against."""

from __future__ import annotations

from statistics import median
from typing import Any

THRESHOLD = 3.5  # robust z-score
MIN_HISTORY = 30  # minutes before anything is called unusual
WINDOW = 180
# metric -> (what to call it, smallest increase worth mentioning)
METRICS = {"requests": ("requests", 30), "suspicious": ("suspicious requests", 5), "clients": ("distinct clients", 10), "errors": ("server errors", 5)}


def robust(value: float, history: list[float]) -> tuple[float, float, float]:
    """(score, usual, spread). The spread has a floor so a perfectly flat history is not infinitely strict."""
    usual = median(history)
    spread = max(median(abs(x - usual) for x in history) * 1.4826, usual**0.5, 1.0)
    return (value - usual) / spread, usual, spread


def series(buckets: dict[int, dict[str, int]], now_minute: int) -> list[dict[str, Any]]:
    """`buckets` maps minute-since-epoch to counts. Quiet minutes count as zero. The current,
    unfinished minute can only be compared upwards, which is all this does."""
    if not buckets:
        return []
    first = min(buckets)
    found = []
    for minute in sorted(buckets):
        if minute - first < MIN_HISTORY or minute > now_minute:
            continue
        past = range(max(first, minute - WINDOW), minute)
        for metric, (label, floor) in METRICS.items():
            value = buckets[minute].get(metric, 0)
            score, usual, spread = robust(value, [buckets.get(m, {}).get(metric, 0) for m in past])
            if score >= THRESHOLD and value - usual >= floor:
                found.append({"minute": minute, "metric": metric, "value": value, "usual": round(usual, 1), "score": round(score, 1),
                              "why": f"{value} {label} in one minute; usually about {usual:.0f} (±{spread:.0f})"})
    return found


def outliers(requests_by_client: dict[str, int]) -> list[dict[str, Any]]:
    """Clients far busier than the others in the same period. Needs enough others to compare with."""
    if len(requests_by_client) < 8:
        return []
    found = []
    for client, count in requests_by_client.items():
        score, usual, _ = robust(count, [n for c, n in requests_by_client.items() if c != client])
        if score >= THRESHOLD and count - usual >= 30:
            found.append({"client": client, "value": count, "usual": round(usual, 1), "score": round(score, 1),
                          "why": f"{count} requests in the last hour; the typical client made {usual:.0f}"})
    return sorted(found, key=lambda x: -x["score"])
