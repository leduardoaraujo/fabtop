"""fabtop: live terminal view of what is running on a Microsoft Fabric capacity.

Uses the az CLI login (no extra auth). Shows:
  - running jobs (pipelines, Copy Jobs, dataflows) and Spark sessions (notebooks, SJDs)
  - active SQL requests on each workspace's SQL endpoint / warehouse
  - recent finished runs, failures highlighted
  - slowest SQL queries of the last hour (queryinsights)

Capacity CU usage is not shown: it lives in the Fabric Capacity Metrics app.

Usage:
  python fabtop.py                      # all workspaces on Fabric (F SKU) capacities
  python fabtop.py -w PRD -w Finance    # only workspaces whose name contains these
  python fabtop.py --once               # one snapshot, no live screen
Keys: q quits (or Ctrl+C).
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pyodbc
import requests
from rich import box
from rich.console import Console, Group
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

FABRIC_API = "https://api.fabric.microsoft.com/v1"
RES_FABRIC = "https://api.fabric.microsoft.com"
RES_SQL = "https://database.windows.net"

JOB_ITEM_TYPES = {"DataPipeline", "CopyJob", "Dataflow", "ApacheAirflowJob"}
SQL_ITEM_TYPES = {"Warehouse", "Lakehouse", "MirroredDatabase", "SQLEndpoint"}
SYSTEM_DBS = {"master", "tempdb", "model", "msdb"}

JOB_ACTIVE = {"NotStarted", "InProgress"}
LIVY_KIND = {"notebook": "Notebook", "sparkjobdefinition": "SparkJobDef", "lakehouse": "Lakehouse"}
APP_NAME = "fabtop"  # tags our own SQL sessions so they are hidden from the lists
LIVY_DONE = {"Succeeded", "Failed", "Cancelled", "Dead", "Killed", "Error", "Success", "Completed"}

ITEMS_EVERY = 600
JOBS_EVERY = 60
LIVY_EVERY = 20
SQL_ACTIVE_EVERY = 3
SQL_SLOW_EVERY = 60
RECENT_HOURS = 24

STATUS_STYLE = {
    "Failed": "bold red", "Error": "bold red", "Dead": "bold red", "Killed": "red",
    "Cancelled": "dim", "Deduped": "dim",
    "Completed": "green", "Succeeded": "green", "Success": "green",
    "InProgress": "yellow", "Busy": "yellow", "running": "yellow", "Running": "yellow",
    "NotStarted": "cyan", "Starting": "cyan", "Queued": "cyan", "Idle": "blue",
    "suspended": "magenta", "runnable": "yellow",
}


# --------------------------------------------------------------------------- auth

class Auth:
    """Caches az CLI access tokens per resource and refreshes them before expiry."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[str, float]] = {}

    def token(self, resource: str) -> str:
        with self._lock:
            tok, exp = self._cache.get(resource, ("", 0.0))
            if time.time() < exp - 300:
                return tok
            out = subprocess.run(
                f"az account get-access-token --resource {resource} -o json",
                shell=True, capture_output=True, text=True,
            )
            if out.returncode != 0:
                raise RuntimeError("az get-access-token failed: " + out.stderr.strip()[:200])
            data = json.loads(out.stdout)
            exp = float(data.get("expires_on") or time.time() + 1800)
            self._cache[resource] = (data["accessToken"], exp)
            return data["accessToken"]

    def user(self) -> str:
        out = subprocess.run("az account show --query user.name -o tsv",
                             shell=True, capture_output=True, text=True)
        return out.stdout.strip() or "?"


class RateLimited(Exception):
    def __init__(self, retry_after: float) -> None:
        super().__init__(f"429, retry in {retry_after:.0f}s")
        self.retry_after = retry_after


class Fabric:
    def __init__(self, auth: Auth) -> None:
        self.auth = auth
        self.http = requests.Session()

    def get(self, path: str, all_pages: bool = True) -> list[dict]:
        url = path if path.startswith("http") else FABRIC_API + path
        out: list[dict] = []
        while url:
            r = self.http.get(url, timeout=30,
                              headers={"Authorization": "Bearer " + self.auth.token(RES_FABRIC)})
            if r.status_code == 429:
                raise RateLimited(float(r.headers.get("Retry-After", 60)))
            r.raise_for_status()
            body = r.json()
            out += body.get("value", [])
            url = body.get("continuationUri") if all_pages else None
        return out

    def get_one(self, path: str) -> dict:
        r = self.http.get(FABRIC_API + path, timeout=30,
                          headers={"Authorization": "Bearer " + self.auth.token(RES_FABRIC)})
        r.raise_for_status()
        return r.json()


# --------------------------------------------------------------------------- state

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
    updated: dict[str, datetime] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    hist_mode: str = "recent"  # "recent" or "slow", toggled with the l key

    def put(self, key: str, value, error: str | None = None) -> None:
        with self.lock:
            if value is not None:
                setattr(self, key, value)
                self.updated[key] = datetime.now(timezone.utc)
            if error:
                self.errors[key] = error
            else:
                self.errors.pop(key, None)


# --------------------------------------------------------------------------- helpers

_TS = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d{1,6})?")


def parse_ts(s: str | None) -> datetime | None:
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


def fmt_local(dt: datetime | None) -> str:
    if not dt:
        return "-"
    local = dt.astimezone()
    if local.date() == datetime.now().date():
        return local.strftime("%H:%M:%S")
    return local.strftime("%d/%m %H:%M")


def styled(status: str) -> Text:
    return Text(status or "-", style=STATUS_STYLE.get(status, ""))


def short_err(e: Exception) -> str:
    return (type(e).__name__ + ": " + str(e)).replace("\n", " ")[:160]


def sql_connect(auth: Auth, server: str, db: str) -> pyodbc.Connection:
    raw = auth.token(RES_SQL).encode("utf-16-le")
    packed = struct.pack(f"<I{len(raw)}s", len(raw), raw)
    return pyodbc.connect(
        f"Driver={{ODBC Driver 18 for SQL Server}};Server={server},1433;Database={db};"
        f"Encrypt=yes;TrustServerCertificate=no;APP={APP_NAME}",
        attrs_before={1256: packed}, timeout=30,
    )


# --------------------------------------------------------------------------- collectors

def discover(fab: Fabric, state: State, filters: list[str]) -> None:
    caps = fab.get("/capacities")
    fabric_caps = {c["id"] for c in caps if c.get("sku", "").startswith("F")}
    wss = []
    for w in fab.get("/workspaces"):
        if w.get("capacityId") not in fabric_caps:
            continue
        if filters and not any(f.lower() in w["displayName"].lower() for f in filters):
            continue
        wss.append(Workspace(w["id"], w["displayName"]))
    state.put("capacities", [c for c in caps if c["id"] in fabric_caps])
    state.put("workspaces", {w.id: w for w in wss})
    refresh_items(fab, state)


def refresh_items(fab: Fabric, state: State) -> None:
    def one(ws: Workspace) -> None:
        ws.items = {i["id"]: i for i in fab.get(f"/workspaces/{ws.id}/items")}
        if ws.sql_server:
            return
        for wh in fab.get(f"/workspaces/{ws.id}/warehouses"):
            cs = (wh.get("properties") or {}).get("connectionString")
            if cs:
                ws.sql_server, ws.sql_db = cs, wh["displayName"]
                return
        for lh in fab.get(f"/workspaces/{ws.id}/lakehouses"):
            sep = (lh.get("properties") or {}).get("sqlEndpointProperties") or {}
            if sep.get("connectionString"):
                ws.sql_server, ws.sql_db = sep["connectionString"], lh["displayName"]
                return

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one, state.workspaces.values()))


def collect_jobs(fab: Fabric, state: State) -> None:
    targets = [(ws, item) for ws in state.workspaces.values()
               for item in ws.items.values() if item["type"] in JOB_ITEM_TYPES]
    cutoff = datetime.now(timezone.utc) - timedelta(hours=RECENT_HOURS)

    def one(pair):
        ws, item = pair
        rows = []
        try:
            instances = fab.get(f"/workspaces/{ws.id}/items/{item['id']}/jobs/instances", all_pages=False)
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code in (400, 404):
                return rows  # item kind without job history (e.g. some dataflows)
            raise
        for j in instances:
            start = parse_ts(j.get("startTimeUtc"))
            if j.get("status") not in JOB_ACTIVE and (not start or start < cutoff):
                continue
            fr = j.get("failureReason") or {}
            rows.append({
                "src": "job", "kind": item["type"], "ws": ws.name, "item": item["displayName"],
                "status": j.get("status", ""), "invoke": j.get("invokeType", ""),
                "start": start, "end": parse_ts(j.get("endTimeUtc")),
                "error": (fr.get("message") or fr.get("errorCode") or "") if isinstance(fr, dict) else str(fr),
            })
        return rows

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(one, targets))
    state.put("jobs", [r for rows in results for r in rows])


def collect_livy(fab: Fabric, state: State) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=RECENT_HOURS)
    rows = []
    for ws in state.workspaces.values():
        for s in fab.get(f"/workspaces/{ws.id}/spark/livySessions", all_pages=False):
            start = parse_ts(s.get("startDateTime") or s.get("submittedDateTime"))
            if s.get("state") in LIVY_DONE and (not start or start < cutoff):
                continue
            item_type = (s.get("itemType") or "?").lower()
            rows.append({
                "src": "livy", "kind": LIVY_KIND.get(item_type, "Spark " + item_type), "ws": ws.name,
                "item": s.get("itemName") or s.get("livyName") or "?",
                "status": s.get("state", ""), "invoke": s.get("operationName") or s.get("origin", ""),
                "start": start, "end": parse_ts(s.get("endDateTime")),
                "error": s.get("cancellationReason") if s.get("state") in ("Failed", "Dead", "Error") else "",
            })
    state.put("livy", rows)


class SqlCollector:
    """One connection per workspace SQL server, reused across polls."""

    ACTIVE_SQL = """
        select r.session_id, r.status, r.command, r.total_elapsed_time, db_name(r.database_id),
               s.login_name, s.program_name, left(replace(replace(t.text, char(13), ' '), char(10), ' '), 300)
        from sys.dm_exec_requests r
        join sys.dm_exec_sessions s on s.session_id = r.session_id
        outer apply sys.dm_exec_sql_text(r.sql_handle) t
        where r.session_id <> @@SPID and s.is_user_process = 1
          and isnull(s.program_name, '') <> '""" + APP_NAME + """'
        order by r.total_elapsed_time desc"""

    # newest 30 plus slowest 10 of the last hour; the screen sorts by either (key l)
    _HIST_COLS = """distributed_statement_id, start_time, total_elapsed_time_ms, login_name, status,
               left(replace(replace(command, char(13), ' '), char(10), ' '), 300) as text
        from [{db}].queryinsights.exec_requests_history
        where start_time > dateadd(hour, -1, getutcdate())
          and isnull(program_name, '') <> '""" + APP_NAME + "'"
    SLOW_SQL = ("select * from (select top 30 " + _HIST_COLS + " order by start_time desc) a union "
                "select * from (select top 10 " + _HIST_COLS + " order by total_elapsed_time_ms desc) b")

    def __init__(self, auth: Auth) -> None:
        self.auth = auth
        self.conns: dict[str, pyodbc.Connection] = {}
        self.dbs: dict[str, list[str]] = {}

    def _cursor(self, ws: Workspace) -> pyodbc.Cursor:
        cn = self.conns.get(ws.id)
        if cn is None:
            cn = sql_connect(self.auth, ws.sql_server, ws.sql_db)
            self.conns[ws.id] = cn
        return cn.cursor()

    def _run(self, ws: Workspace, sql: str) -> list:
        try:
            cur = self._cursor(ws)
            cur.execute(sql)
            return cur.fetchall()
        except pyodbc.Error:
            self.conns.pop(ws.id, None)  # reconnect once with a fresh token
            cur = self._cursor(ws)
            cur.execute(sql)
            return cur.fetchall()

    def _each_workspace(self, state: State, key: str, fn) -> None:
        """Run fn(ws) for every workspace in parallel; one bad workspace must not hide the others."""
        targets = [ws for ws in state.workspaces.values() if ws.sql_server]
        rows, errs = [], []

        def guarded(ws: Workspace):
            try:
                return fn(ws), None
            except Exception as e:  # noqa: BLE001
                return [], f"{ws.name}: {short_err(e)}"

        with ThreadPoolExecutor(8) as pool:
            for found, err in pool.map(guarded, targets):
                rows += found
                if err:
                    errs.append(err)
        rows.sort(key=lambda r: -r["secs"])
        state.put(key, rows, "; ".join(errs) or None)

    def active(self, state: State) -> None:
        def one(ws: Workspace) -> list[dict]:
            return [{"ws": ws.name, "db": db, "sid": sid, "status": status, "cmd": cmd,
                     "secs": (ms or 0) / 1000, "login": login, "prog": prog or "",
                     "text": (text or cmd or "").strip()}
                    for sid, status, cmd, ms, db, login, prog, text in self._run(ws, self.ACTIVE_SQL)]

        self._each_workspace(state, "sql_active", one)

    def slow(self, state: State) -> None:
        def one(ws: Workspace) -> list[dict]:
            if ws.id not in self.dbs:
                self.dbs[ws.id] = [r[0] for r in self._run(ws, "select name from sys.databases")
                                   if r[0] not in SYSTEM_DBS]
            out = []
            for db in self.dbs[ws.id]:
                try:
                    found = self._run(ws, self.SLOW_SQL.format(db=db.replace("]", "]]")))
                except pyodbc.Error:
                    continue  # database without queryinsights
                out += [{"ws": ws.name, "db": db, "start": start.replace(tzinfo=timezone.utc),
                         "secs": (ms or 0) / 1000, "login": login, "status": status,
                         "text": (text or "").strip()}
                        for _id, start, ms, login, status, text in found]
            return out

        self._each_workspace(state, "sql_slow", one)


def loop(name: str, every: int, fn, state: State, stop: threading.Event) -> None:
    while not stop.is_set():
        wait = every
        try:
            fn()
        except RateLimited as e:
            state.put(name, None, f"rate limited, retry in {e.retry_after:.0f}s")
            wait = max(every, e.retry_after)
        except Exception as e:  # noqa: BLE001 - keep the screen alive, show the error
            state.put(name, None, short_err(e))
        stop.wait(wait)


# --------------------------------------------------------------------------- render

def runs_table(title: str, rows: list[dict], limit: int, now: datetime, active: bool) -> Panel:
    t = Table(box=box.SIMPLE_HEAD, expand=True, pad_edge=False, show_edge=False)
    t.add_column("Tipo", no_wrap=True, max_width=12)
    t.add_column("Workspace", no_wrap=True, overflow="ellipsis", max_width=18)
    t.add_column("Item", no_wrap=True, overflow="ellipsis", ratio=3, min_width=16)
    t.add_column("Status", no_wrap=True)
    t.add_column("Início", no_wrap=True)
    t.add_column("Duração", no_wrap=True, justify="right")
    t.add_column("Origem" if active else "Erro / origem", no_wrap=True, overflow="ellipsis", ratio=2)
    for r in rows[:limit]:
        end = r["end"] or now
        dur = (end - r["start"]).total_seconds() if r["start"] else None
        extra = r["invoke"] if active or not r["error"] else r["error"]
        t.add_row(r["kind"], r["ws"], r["item"], styled(r["status"]), fmt_local(r["start"]),
                  fmt_dur(dur), Text(extra or "", style="red" if r["error"] and not active else "dim"))
    if not rows:
        t.add_row("", "", Text("nada" if active else "sem execuções", style="dim"), "", "", "", "")
    more = f" (+{len(rows) - limit})" if len(rows) > limit else ""
    return Panel(t, title=f"{title} [{len(rows)}]{more}", border_style="cyan" if active else "white")


def sql_table(title: str, rows: list[dict], limit: int, slow: bool) -> Panel:
    t = Table(box=box.SIMPLE_HEAD, expand=True, pad_edge=False, show_edge=False)
    t.add_column("Workspace", no_wrap=True, overflow="ellipsis", max_width=20)
    t.add_column("DB", no_wrap=True, overflow="ellipsis", max_width=18)
    t.add_column("Início" if slow else "Status", no_wrap=True)
    t.add_column("Tempo", no_wrap=True, justify="right")
    t.add_column("Login", no_wrap=True, overflow="ellipsis", max_width=22)
    t.add_column("SQL", no_wrap=True, overflow="ellipsis", ratio=3)
    for r in rows[:limit]:
        secs = r["secs"]
        tempo = Text(fmt_dur(secs), style="bold red" if secs > 600 else "yellow" if secs > 60 else "")
        col3 = fmt_local(r["start"]) if slow else styled(r["status"])
        t.add_row(r["ws"], r["db"] or "-", col3, tempo, (r["login"] or "").split("@")[0], r["text"])
    if not rows:
        t.add_row("", "", "", "", "", Text("nada", style="dim"))
    more = f" (+{len(rows) - limit})" if len(rows) > limit else ""
    return Panel(t, title=f"{title} [{len(rows)}]{more}", border_style="magenta" if not slow else "white")


def render(state: State, console: Console) -> Layout:
    now = datetime.now(timezone.utc)
    with state.lock:
        runs = state.jobs + state.livy
        sql_active = list(state.sql_active)
        sql_slow = list(state.sql_slow)
        errors = dict(state.errors)
        updated = dict(state.updated)
        caps = list(state.capacities)
        n_ws = len(state.workspaces)

    active = sorted([r for r in runs if r["status"] in JOB_ACTIVE or
                     (r["src"] == "livy" and r["status"] not in LIVY_DONE)],
                    key=lambda r: r["start"] or now)
    done = sorted([r for r in runs if r not in active],
                  key=lambda r: r["start"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    failed = sum(1 for r in done if r["status"] in ("Failed", "Dead", "Error"))
    if state.hist_mode == "slow":
        sql_slow.sort(key=lambda r: -r["secs"])
        hist_title = "Queries mais lentas (1h)"
    else:
        sql_slow.sort(key=lambda r: r["start"], reverse=True)
        hist_title = "Queries recentes (1h, o Fabric grava com até ~15 min de atraso)"

    # side-by-side panels need ~170 columns; narrower terminals stack them in one column
    narrow = console.size.width < 170
    body_h = console.size.height - 5
    # rows per table = panel height - 2 borders - 2 header lines - 1 for rounding
    if narrow:
        weights = {"run": 2, "sql": 2, "done": 3, "slow": 2}
        total = sum(weights.values())
        per = {k: max(1, body_h * w // total - 5) for k, w in weights.items()}
    else:
        per = dict.fromkeys(("run", "sql", "done", "slow"), max(3, body_h // 2 - 5))

    cap_txt = "  ".join(f"[bold]{c['displayName']}[/] {c['sku']} {c['state']}" for c in caps) or "-"
    head = Text.from_markup(
        f"[bold cyan]fabtop[/] {datetime.now():%H:%M:%S}  |  {cap_txt}  |  "
        f"rodando [yellow]{len(active)}[/]  falhas {RECENT_HOURS}h [{'red' if failed else 'green'}]{failed}[/]  "
        f"SQL ativas [magenta]{len(sql_active)}[/]  |  {n_ws} workspaces  |  {state.user}",
        overflow="ellipsis",
    )
    head.no_wrap = True
    status_bits = []
    for key, label in (("jobs", "jobs"), ("livy", "spark"), ("sql_active", "sql"), ("sql_slow", "histórico")):
        if key in errors:
            status_bits.append(f"[red]{label}: {errors[key]}[/]")
        elif key in updated:
            age = (now - updated[key]).total_seconds()
            status_bits.append(f"[dim]{label} {fmt_dur(age)} atrás[/]")
        else:
            status_bits.append(f"[dim]{label} carregando…[/]")
    status_line = Text.from_markup("  ".join(status_bits), overflow="ellipsis")
    status_line.no_wrap = True
    head_panel = Panel(Group(head, status_line), box=box.HORIZONTALS, padding=(0, 1))

    panels = {
        "run": runs_table("Rodando agora", active, per["run"], now, True),
        "sql": sql_table("SQL ativas", sql_active, per["sql"], False),
        "done": runs_table(f"Execuções {RECENT_HOURS}h", done, per["done"], now, False),
        "slow": sql_table(hist_title, sql_slow, per["slow"], True),
    }
    foot = Text.from_markup(
        " [dim]q sai · l alterna recentes/lentas · CU da capacidade: app Fabric Capacity Metrics (API DAX desligada no tenant) · "
        f"jobs {JOBS_EVERY}s · spark {LIVY_EVERY}s · sql {SQL_ACTIVE_EVERY}s · histórico {SQL_SLOW_EVERY}s[/]",
        overflow="ellipsis")
    foot.no_wrap = True

    layout = Layout()
    if narrow:
        layout.split_column(
            Layout(head_panel, size=4),
            *[Layout(panels[k], ratio=w) for k, w in weights.items()],
            Layout(foot, size=1),
        )
        return layout
    layout.split_column(
        Layout(head_panel, size=4), Layout(name="top"), Layout(name="bottom"), Layout(foot, size=1))
    layout["top"].split_row(Layout(panels["run"]), Layout(panels["sql"]))
    layout["bottom"].split_row(Layout(panels["done"]), Layout(panels["slow"]))
    return layout


# --------------------------------------------------------------------------- main

def key_pressed() -> str | None:
    if sys.platform == "win32":
        import msvcrt
        if msvcrt.kbhit():
            return msvcrt.getwch()
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description="Live view of a Microsoft Fabric capacity.")
    ap.add_argument("-w", "--workspace", action="append", default=[],
                    help="only workspaces whose name contains this text (repeatable)")
    ap.add_argument("--once", action="store_true", help="collect once, print and exit")
    args = ap.parse_args()

    console = Console()
    auth = Auth()
    fab = Fabric(auth)
    state = State()
    with console.status("Lendo capacidades e workspaces…"):
        state.user = auth.user()
        discover(fab, state, args.workspace)
    if not state.workspaces:
        console.print("[red]Nenhum workspace em capacidade Fabric (F SKU) encontrado.[/]")
        return

    # separate connection sets so the slow-query scan never blocks the active-request poll
    sql_active, sql_slow = SqlCollector(auth), SqlCollector(auth)
    tasks = {
        "items": (ITEMS_EVERY, lambda: refresh_items(fab, state)),
        "jobs": (JOBS_EVERY, lambda: collect_jobs(fab, state)),
        "livy": (LIVY_EVERY, lambda: collect_livy(fab, state)),
        "sql_active": (SQL_ACTIVE_EVERY, lambda: sql_active.active(state)),
        "sql_slow": (SQL_SLOW_EVERY, lambda: sql_slow.slow(state)),
    }

    if args.once:
        def timed(name, fn):
            t0 = time.time()
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                state.put(name, None, short_err(e))
            return name, time.time() - t0

        with console.status("Coletando…"), ThreadPoolExecutor(4) as pool:
            took = list(pool.map(lambda kv: timed(kv[0], kv[1][1]),
                                 [kv for kv in tasks.items() if kv[0] != "items"]))
        console.print(render(state, console), height=console.size.height)
        console.print("[dim]tempo: " + "  ".join(f"{n} {s:.1f}s" for n, s in took) + "[/]")
        return

    stop = threading.Event()
    for name, (every, fn) in tasks.items():
        first_wait = every if name == "items" else 0
        threading.Thread(target=lambda n=name, e=every, f=fn, w=first_wait: (stop.wait(w), loop(n, e, f, state, stop)),
                         daemon=True).start()

    try:
        with Live(render(state, console), console=console, screen=True, refresh_per_second=2) as live:
            while True:
                k = key_pressed()
                if k and k.lower() == "q":
                    break
                if k and k.lower() == "l":
                    state.hist_mode = "slow" if state.hist_mode == "recent" else "recent"
                live.update(render(state, console))
                time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()


if __name__ == "__main__":
    main()
