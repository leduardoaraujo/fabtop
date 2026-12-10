"""Collectors that read a real Fabric tenant into the shared State."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import mssql_python
import requests

from fabtop.fabric import APP_NAME, Auth, Fabric, sql_connect
from fabtop.model import JOB_ACTIVE, LIVY_DONE, RECENT_HOURS, State, Workspace, parse_ts, short_err

JOB_ITEM_TYPES = {"DataPipeline", "CopyJob", "Dataflow", "ApacheAirflowJob"}
LIVY_KIND = {"notebook": "Notebook", "sparkjobdefinition": "SparkJobDef", "lakehouse": "Lakehouse"}
SYSTEM_DBS = {"master", "tempdb", "model", "msdb"}
HISTORY_HOURS = 4  # window of the queries-per-minute graph


def matches(name: str, filters: list[str]) -> bool:
    return not filters or any(f.lower() in name.lower() for f in filters)


def discover(fab: Fabric, state: State, filters: list[str], capacities: list[str] | None = None) -> None:
    """Find the Fabric (F SKU) capacities, optionally by name, and the workspaces on them."""
    caps = fab.get("/capacities")
    fabric_caps = {c["id"] for c in caps if c.get("sku", "").startswith("F")
                   and matches(c.get("displayName", ""), capacities or [])}
    wss = []
    for w in fab.get("/workspaces"):
        if w.get("capacityId") not in fabric_caps:
            continue
        if not matches(w["displayName"], filters):
            continue
        wss.append(Workspace(w["id"], w["displayName"]))
    state.put("capacities", [c for c in caps if c["id"] in fabric_caps])
    state.put("workspaces", {w.id: w for w in wss})
    refresh_items(fab, state)


def refresh_items(fab: Fabric, state: State) -> None:
    """Reload each workspace's items and find one SQL connection string per workspace."""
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
    """Job instances of pipelines, Copy Jobs and dataflows (Spark comes from Livy)."""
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
    """Spark sessions (notebook runs, Spark job definitions) of each workspace."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=RECENT_HOURS)

    def one(ws: Workspace) -> list[dict]:
        rows = []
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
        return rows

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(one, state.workspaces.values()))
    state.put("livy", [r for rows in results for r in rows])


class SqlCollector:
    """Polls each workspace's SQL endpoint; one connection per workspace, reused across polls."""

    ACTIVE_SQL = """
        select r.session_id, r.status, r.command, r.total_elapsed_time, db_name(r.database_id),
               s.login_name, s.program_name, r.start_time, cast(r.dist_statement_id as varchar(36)),
               left(replace(replace(t.text, char(13), ' '), char(10), ' '), 300)
        from sys.dm_exec_requests r
        join sys.dm_exec_sessions s on s.session_id = r.session_id
        outer apply sys.dm_exec_sql_text(r.sql_handle) t
        where r.session_id <> @@SPID and s.is_user_process = 1
          and isnull(s.program_name, '') not like '%""" + APP_NAME + """'
        order by r.total_elapsed_time desc"""

    # newest 30 plus slowest 10 of the last hour; the screen sorts by either (key l)
    _HIST_COLS = """cast(distributed_statement_id as varchar(36)) as dsid, start_time,
               total_elapsed_time_ms, login_name, status,
               left(replace(replace(command, char(13), ' '), char(10), ' '), 300) as text
        from [{db}].queryinsights.exec_requests_history
        where start_time > dateadd(hour, -1, getutcdate())
          and isnull(program_name, '') not like '%""" + APP_NAME + "'"
    HISTORY_SQL = ("select * from (select top 30 " + _HIST_COLS + " order by start_time desc) a union "
                   "select * from (select top 10 " + _HIST_COLS + " order by total_elapsed_time_ms desc) b")

    PER_MINUTE_SQL = """
        select dateadd(minute, datediff(minute, 0, start_time), 0) as m, count(*),
               sum(cast(total_elapsed_time_ms as bigint))
        from [{db}].queryinsights.exec_requests_history
        where start_time > dateadd(hour, -""" + str(HISTORY_HOURS) + """, getutcdate())
          and isnull(program_name, '') not like '%""" + APP_NAME + """'
        group by dateadd(minute, datediff(minute, 0, start_time), 0)"""

    def __init__(self, auth: Auth) -> None:
        self.auth = auth
        self.conns: dict[str, mssql_python.Connection] = {}
        self.dbs: dict[str, list[str]] = {}

    def _cursor(self, ws: Workspace) -> mssql_python.Cursor:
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
        except mssql_python.Error:
            self.conns.pop(ws.id, None)  # reconnect once with a fresh token
            cur = self._cursor(ws)
            cur.execute(sql)
            return cur.fetchall()

    def _each_workspace(self, state: State, fn) -> tuple[list, list[str]]:
        """Run fn(ws) for every workspace in parallel; one bad workspace must not hide the others."""
        targets = [ws for ws in state.workspaces.values() if ws.sql_server]
        results, errs = [], []

        def guarded(ws: Workspace):
            try:
                return fn(ws), None
            except Exception as e:  # noqa: BLE001
                return None, f"{ws.name}: {short_err(e)}"

        with ThreadPoolExecutor(8) as pool:
            for found, err in pool.map(guarded, targets):
                if err:
                    errs.append(err)
                else:
                    results.append(found)
        return results, errs

    def active(self, state: State) -> None:
        def one(ws: Workspace) -> list[dict]:
            return [{"ws": ws.name, "db": db, "sid": sid, "status": status, "cmd": cmd,
                     "secs": (ms or 0) / 1000, "login": login, "prog": prog or "",
                     "start": start.replace(tzinfo=timezone.utc) if start else None,
                     "dsid": (dsid or "").lower() or None, "text": (text or cmd or "").strip()}
                    for sid, status, cmd, ms, db, login, prog, start, dsid, text
                    in self._run(ws, self.ACTIVE_SQL)]

        results, errs = self._each_workspace(state, one)
        rows = sorted((r for found in results for r in found), key=lambda r: -r["secs"])
        state.put_active_sql(rows, "; ".join(errs) or None)

    def history(self, state: State) -> None:
        def one(ws: Workspace) -> tuple[list[dict], list[tuple], list[str]]:
            if ws.id not in self.dbs:
                self.dbs[ws.id] = [r[0] for r in self._run(ws, "select name from sys.databases")
                                   if r[0] not in SYSTEM_DBS]
            rows, minutes, problems = [], [], []
            for db in self.dbs[ws.id]:
                quoted = db.replace("]", "]]")
                try:
                    found = self._run(ws, self.HISTORY_SQL.format(db=quoted))
                    minutes += self._run(ws, self.PER_MINUTE_SQL.format(db=quoted))
                except mssql_python.Error as e:
                    if not missing_object(e):  # a database without queryinsights is fine; anything else is shown
                        problems.append(f"{ws.name}/{db}: {short_err(e)}")
                    continue
                rows += [{"ws": ws.name, "db": db, "start": start.replace(tzinfo=timezone.utc),
                          "secs": (ms or 0) / 1000, "login": login, "status": status,
                          "dsid": (dsid or "").lower() or None, "text": (text or "").strip()}
                         for dsid, start, ms, login, status, text in found]
            return rows, minutes, problems

        results, errs = self._each_workspace(state, one)
        rows, per_minute = [], {}
        for found, minutes, problems in results:
            rows += found
            errs += problems
            for m, n, ms in minutes:
                key = m.replace(tzinfo=timezone.utc)
                count, total = per_minute.get(key, (0, 0.0))
                per_minute[key] = (count + n, total + float(ms or 0))
        marks: dict[str, datetime] = {}
        for r in rows:
            marks[r["ws"]] = max(marks.get(r["ws"], r["start"]), r["start"])
        with state.lock:
            state.sql_minutes = per_minute
            state.insights_mark = marks
        state.put("sql_slow", rows, "; ".join(errs) or None)


def missing_object(e: Exception) -> bool:
    """True for SQL Server error 208, 'Invalid object name': here, a database without queryinsights."""
    return "invalid object name" in str(e).lower()


def tasks(auth: Auth, fab: Fabric, state: State, cfg=None) -> dict:
    """name -> (interval in seconds or a callable returning it, callable).

    Two SQL collectors so history never blocks the live poll. Intervals read the config each
    time, so a change in the menu applies on the next round.
    """
    sql_live, sql_hist = SqlCollector(auth), SqlCollector(auth)
    sql_every = (lambda: cfg.sql_poll_seconds) if cfg else 5
    jobs_every = (lambda: cfg.jobs_poll_seconds) if cfg else 60
    return {
        "items": (600, lambda: refresh_items(fab, state)),
        "jobs": (jobs_every, lambda: collect_jobs(fab, state)),
        "livy": (20, lambda: collect_livy(fab, state)),
        "sql_active": (sql_every, lambda: sql_live.active(state)),
        "sql_slow": (60, lambda: sql_hist.history(state)),
    }
