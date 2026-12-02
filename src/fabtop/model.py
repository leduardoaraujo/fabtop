"""Shared state and small formatting helpers.

A run (job instance or Spark session) is a dict with the keys
src, kind, ws, item, status, invoke, start, end, error.
A SQL row is a dict with ws, db, status/start, secs, login, text.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone

JOB_ACTIVE = {"NotStarted", "InProgress"}
LIVY_DONE = {"Succeeded", "Failed", "Cancelled", "Dead", "Killed", "Error", "Success", "Completed"}
FAILED = {"Failed", "Dead", "Error"}

RECENT_HOURS = 24


@dataclass
class Workspace:
    id: str
    name: str
    items: dict[str, dict] = field(default_factory=dict)  # id -> item
    sql_server: str | None = None
    sql_db: str | None = None


@dataclass
class State:
    lock: threading.Lock = field(default_factory=threading.Lock)
    user: str = ""
    capacities: list[dict] = field(default_factory=list)
    workspaces: dict[str, Workspace] = field(default_factory=dict)
    jobs: list[dict] = field(default_factory=list)
    livy: list[dict] = field(default_factory=list)
    sql_active: list[dict] = field(default_factory=list)
    sql_slow: list[dict] = field(default_factory=list)
    # minute (UTC, floored) -> (query count, total elapsed ms), from queryinsights
    sql_minutes: dict[datetime, tuple[int, float]] = field(default_factory=dict)
    updated: dict[str, datetime] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    hist_mode: str = "recent"  # "recent" or "slow", toggled with the l key
    show_graphs: bool = True  # toggled with the g key

    def put(self, key: str, value, error: str | None = None) -> None:
        with self.lock:
            if value is not None:
                setattr(self, key, value)
                self.updated[key] = datetime.now(timezone.utc)
            if error:
                self.errors[key] = error
            else:
                self.errors.pop(key, None)


def is_active(run: dict) -> bool:
    if run["src"] == "livy":
        return run["status"] not in LIVY_DONE
    return run["status"] in JOB_ACTIVE


_TS = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d{1,6})?")


def parse_ts(s: str | None) -> datetime | None:
    """Parse Fabric API timestamps (UTC, sometimes 7 fractional digits, sometimes no Z)."""
    if not s:
        return None
    m = _TS.match(s)
    if not m or m.group(1) < "2000":  # APIs use 0001-01-01 as "not ended yet"
        return None
    return datetime.fromisoformat(m.group(1) + (m.group(2) or "")).replace(tzinfo=timezone.utc)


def fmt_dur(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s // 3600}h{(s % 3600) // 60:02d}m"


def fmt_local(dt: datetime | None, today: datetime | None = None) -> str:
    if not dt:
        return "-"
    local = dt.astimezone()
    if local.date() == (today or datetime.now()).date():
        return local.strftime("%H:%M:%S")
    return local.strftime("%d/%m %H:%M")


def short_err(e: Exception) -> str:
    return (type(e).__name__ + ": " + str(e)).replace("\n", " ")[:160]
