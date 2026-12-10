"""Turn runs and query aggregates into evenly spaced time series for the graphs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fabtop.model import FAILED, is_active

MINUTE = timedelta(minutes=1)
HOUR = timedelta(hours=1)


def floor_time(dt: datetime, step: timedelta) -> datetime:
    epoch = dt.timestamp()
    seconds = step.total_seconds()
    return datetime.fromtimestamp(epoch - epoch % seconds, tz=timezone.utc)


def bucket_starts(now: datetime, n: int, step: timedelta) -> list[datetime]:
    """n bucket start times, oldest first; the last bucket contains now."""
    last = floor_time(now, step)
    return [last - (n - 1 - i) * step for i in range(n)]


def concurrency(runs: list[dict], now: datetime, n: int, step: timedelta = MINUTE) -> list[int]:
    """How many runs were going on during each bucket (a run counts in every bucket it overlaps)."""
    starts = bucket_starts(now, n, step)
    window_start = starts[0] if starts else now
    intervals = [(r["start"], r["end"] or now) for r in runs
                 if r["start"] and (r["end"] or now) >= window_start]
    return [sum(1 for s, e in intervals if s < b + step and e >= b) for b in starts]


def per_bucket(minutes: dict[datetime, tuple[int, float]], now: datetime, n: int,
               field: int = 0, step: timedelta = MINUTE) -> list[float]:
    """Read one field (0 = count, 1 = total ms) of a per-minute aggregate into n buckets."""
    return [float(minutes.get(b, (0, 0.0))[field]) for b in bucket_starts(now, n, step)]


def hourly_outcomes(runs: list[dict], now: datetime, hours: int = 24) -> list[tuple[int, int]]:
    """(finished ok, failed) runs per hour, by start time, oldest hour first."""
    starts = bucket_starts(now, hours, HOUR)
    index = {b: i for i, b in enumerate(starts)}
    out = [[0, 0] for _ in starts]
    for r in runs:
        if not r["start"] or is_active(r):
            continue
        i = index.get(floor_time(r["start"], HOUR))
        if i is not None:
            out[i][1 if r["status"] in FAILED else 0] += 1
    return [(ok, fail) for ok, fail in out]


def split_evenly(total: int, weights: dict[str, int]) -> dict[str, int]:
    """Integer heights proportional to weights that add up to exactly `total`."""
    whole = sum(weights.values())
    sizes = {k: total * w // whole for k, w in weights.items()}
    for k in sorted(weights, key=lambda k: -weights[k])[: total - sum(sizes.values())]:
        sizes[k] += 1
    return sizes
