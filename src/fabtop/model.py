"""Shared state and small formatting helpers.

A run (job instance or Spark session) is a dict with the keys
src, kind, ws, item, status, invoke, start, end, error.
A SQL row is a dict with ws, db, status/start, secs, login, text, and dsid
(the distributed statement id, shared by sys.dm_exec_requests and queryinsights).
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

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
    # queries seen finishing in the live samples, before queryinsights has them
    sql_live: list[dict] = field(default_factory=list)
    # workspace -> newest start_time in queryinsights; live rows after it are not logged there yet
    insights_mark: dict[str, datetime] = field(default_factory=dict)
    phase: str = ""  # "connecting…" etc. while a profile starts; empty once running
    updated: dict[str, datetime] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    hist_mode: str = "recent"  # "recent" or "slow", toggled with the l key
    show_graphs: bool = True  # toggled with the g key
    # what the person is looking at; changed by the mouse and the arrow keys
    scroll: dict[str, int] = field(default_factory=dict)  # table -> first row shown
    # table -> (its rows in screen order, how many fit), recorded while drawing
    tables: dict[str, tuple[list[dict], int]] = field(default_factory=dict)
    selected: tuple[str, tuple] | None = None  # (table, row_id(row)) of the highlighted row
    detail: tuple[str, dict] | None = None  # (table, row) shown in the detail box

    def __post_init__(self) -> None:
        self._live = LiveQueries()

    def put_active_sql(self, rows: list[dict], error: str | None = None, now: datetime | None = None) -> None:
        """Store a sample of running requests and turn the ones that ended into live history."""
        if rows is None:
            self.put("sql_active", None, error)
            return
        finished = self._live.update(rows, now or datetime.now(timezone.utc))
        with self.lock:
            self.sql_live = finished
        self.put("sql_active", rows, error)

    def put(self, key: str, value, error: str | None = None) -> None:
        with self.lock:
            if value is not None:
                setattr(self, key, value)
                self.updated[key] = datetime.now(timezone.utc)
            if error:
                self.errors[key] = error
            else:
                self.errors.pop(key, None)


class LiveQueries:
    """Follows running SQL requests across samples; a request that disappears has finished.

    This shows a finished query seconds after it ends, while queryinsights logs it minutes later.
    Its duration is the last elapsed time seen, so it can be short by up to one sample interval,
    and a query that starts and ends between two samples is never seen.
    """

    KEEP = timedelta(hours=1)

    def __init__(self) -> None:
        self.running: dict[object, dict] = {}
        self.done: list[dict] = []

    @staticmethod
    def key(row: dict) -> object:
        return row.get("dsid") or (row["ws"], row.get("sid"), row.get("start"), row.get("text"))

    def update(self, rows: list[dict], now: datetime) -> list[dict]:
        current = {self.key(r): r for r in rows}
        for key, r in self.running.items():
            if key not in current:
                start = r.get("start") or now - timedelta(seconds=r["secs"])
                self.done.append({"ws": r["ws"], "db": r.get("db"), "start": start, "secs": r["secs"],
                                  "login": r.get("login"), "status": "Finished", "text": r.get("text", ""),
                                  "dsid": r.get("dsid"), "live": True})
        self.running = current
        self.done = [r for r in self.done if r["start"] >= now - self.KEEP]
        return list(self.done)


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
    return local.strftime("%m-%d %H:%M")


def short_err(e: Exception) -> str:
    return (type(e).__name__ + ": " + str(e)).replace("\n", " ")[:160]


def row_id(row: dict) -> tuple:
    """Identifies a run or a query across refreshes, which rebuild every row."""
    return (row.get("src"), row.get("ws"), row.get("item") or row.get("dsid") or row.get("sid"),
            str(row.get("start")), "" if row.get("dsid") else (row.get("text") or "")[:80])
