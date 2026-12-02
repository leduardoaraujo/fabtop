"""Collectors that read a real Fabric tenant into the shared State."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

from fabtop.fabric import Fabric
from fabtop.model import JOB_ACTIVE, LIVY_DONE, RECENT_HOURS, State, Workspace, parse_ts

JOB_ITEM_TYPES = {"DataPipeline", "CopyJob", "Dataflow", "ApacheAirflowJob"}
LIVY_KIND = {"notebook": "Notebook", "sparkjobdefinition": "SparkJobDef", "lakehouse": "Lakehouse"}


def discover(fab: Fabric, state: State, filters: list[str]) -> None:
    """Find the Fabric (F SKU) capacities and the workspaces on them."""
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

