"""Synthetic data for `fabtop --demo`: a busy fake tenant, no Fabric access needed.

Used for screenshots and for trying the UI. Everything here is invented
(Contoso is Microsoft's fictional sample company).
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

from fabtop.model import State, Workspace
from fabtop.series import MINUTE, floor_time

WORKSPACES = ["Sales_PRD", "Finance_DW", "DataEng_PRD", "Marketing_Lab", "HR_Analytics", "Ops_Sandbox"]

# kind -> (src, item names, starts per hour at peak, mean minutes, failure rate)
CATALOG = {
    "DataPipeline": ("job", ["pl_daily_sales", "pl_finance_close", "pl_crm_sync", "pl_hr_load"], 2.0, 14, 0.06),
    "CopyJob": ("job", ["cj_erp_orders", "cj_crm_accounts", "cj_web_events", "cj_inventory"], 3.0, 6, 0.05),
    "Notebook": ("livy", ["nb_silver_orders", "nb_gold_revenue", "nb_customer_360",
                          "nb_churn_features", "nb_forecast_weekly"], 4.0, 9, 0.08),
}
INVOKE = {"DataPipeline": ["Scheduled", "Manual"], "CopyJob": ["Scheduled"],
          "Notebook": ["Notebook Pipeline Run", "Jupyter Notebook Session"]}
ERRORS = {
    "DataPipeline": ["Activity 'Load_Gold' failed: deadlock victim", "Lookup failed: source returned 0 rows"],
    "CopyJob": ["Source connection timed out after 600s", "Operation on target failed: schema drift"],
    "Notebook": ["Spark job aborted: OutOfMemoryError in stage 12", "Py4JJavaError: table not found"],
}
LOGINS = ["ana.souza", "bruno.lima", "carla.mendes", "diego.rocha", "svc_powerbi", "svc_etl"]
DATABASES = ["wh_gold", "lh_silver", "lh_bronze", "wh_finance"]
QUERIES = [
    "SELECT region, SUM(net_amount) FROM gold.fact_sales WHERE order_date >= '2026-11-01' GROUP BY region",
    "SELECT TOP (1000) * FROM silver.customers ORDER BY updated_at DESC",
    "INSERT INTO gold.daily_revenue SELECT order_date, SUM(amount) FROM silver.orders GROUP BY order_date",
    "SELECT c.segment, COUNT(*) FROM gold.dim_customer c JOIN gold.fact_sales s ON s.customer_id = c.id "
    "GROUP BY c.segment",
    "MERGE gold.dim_product AS t USING silver.products AS s ON t.sku = s.sku WHEN MATCHED THEN UPDATE SET ...",
    "SELECT account_id, balance FROM finance.ledger WHERE period = '2026-11'",
    "DELETE FROM bronze.web_events WHERE event_date < DATEADD(day, -90, GETDATE())",
    "SELECT * FROM gold.vw_churn_scores WHERE score > 0.8",
]
LAG = timedelta(minutes=4)  # queryinsights delay, reproduced so the demo looks like the real thing


def load(local_hour: float) -> float:
    """Relative activity: a nightly batch around 03h plus business hours."""
    night = math.exp(-(((local_hour - 3) / 1.3) ** 2))
    business = 1.0 if 8 <= local_hour < 19 else 0.15
    return 0.1 + 1.2 * night + 0.8 * business


class Demo:
    def __init__(self, state: State, seed: int = 7, now: datetime | None = None, tenant: str = "Contoso") -> None:
        self.state = state
        self.rng = random.Random(seed)
        now = now or datetime.now(timezone.utc)
        slug = tenant.lower().replace(" ", "")
        state.user = f"demo@{slug}.com"
        state.capacities = [{"id": "demo", "displayName": f"{slug}-f64", "sku": "F64", "state": "Active"}]
        self.ended: list[dict] = []  # live queries that finished, logged in history once LAG has passed
        state.workspaces = {f"ws{i}": Workspace(f"ws{i}", name) for i, name in enumerate(WORKSPACES)}
        self.runs: list[dict] = []
        self.active_sql: list[dict] = []
        self.history: list[dict] = []
        self.minutes: dict[datetime, tuple[int, float]] = {}
        self._seed_runs(now)
        self._seed_sql(now)
        self.tick_runs(now)
        self.tick_sql(now)
        self.tick_history(now)

    # ------------------------------------------------------------------ runs

    def _new_run(self, kind: str, start: datetime) -> dict:
        src, names, _, mean_min, fail_rate = CATALOG[kind]
        failed = self.rng.random() < fail_rate
        minutes = max(0.5, self.rng.lognormvariate(math.log(mean_min), 0.6))
        if failed:
            minutes *= self.rng.uniform(0.2, 0.7)
        return {
            "src": src, "kind": kind, "ws": self.rng.choice(WORKSPACES[:4]), "item": self.rng.choice(names),
            "status": "", "invoke": self.rng.choice(INVOKE[kind]), "start": start, "end": None,
            "error": self.rng.choice(ERRORS[kind]) if failed else "",
            "_end": start + timedelta(minutes=minutes), "_failed": failed,
        }

    def _seed_runs(self, now: datetime) -> None:
        t = floor_time(now - timedelta(hours=24), MINUTE)
        while t < now:
            hour = t.astimezone().hour + t.astimezone().minute / 60
            for kind, (_, _, per_hour, _, _) in CATALOG.items():
                if self.rng.random() < per_hour * load(hour) / 60:
                    self.runs.append(self._new_run(kind, t + timedelta(seconds=self.rng.randint(0, 59))))
            t += MINUTE
        for kind in ("Notebook", "DataPipeline", "CopyJob", "Notebook"):  # something running right now
            run = self._new_run(kind, now - timedelta(minutes=self.rng.uniform(1, 12)))
            run["_end"], run["_failed"], run["error"] = now + timedelta(minutes=self.rng.uniform(3, 20)), False, ""
            self.runs.append(run)

    def tick_runs(self, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        hour = now.astimezone().hour
        if self.rng.random() < 0.15 * load(hour):
            self.runs.append(self._new_run(self.rng.choice(list(CATALOG)), now))
        cutoff = now - timedelta(hours=24)
        self.runs = [r for r in self.runs if r["_end"] >= cutoff]
        for r in self.runs:
            done = r["_end"] <= now
            r["end"] = r["_end"] if done else None
            if not done:
                r["status"] = "InProgress"
            elif r["src"] == "livy":
                r["status"] = "Failed" if r["_failed"] else "Succeeded"
            else:
                r["status"] = "Failed" if r["_failed"] else "Completed"
        self.state.put("jobs", [dict(r) for r in self.runs if r["src"] == "job"])
        self.state.put("livy", [dict(r) for r in self.runs if r["src"] == "livy"])

    # ------------------------------------------------------------------ SQL

    def _query(self, start: datetime, secs: float) -> dict:
        return {"ws": self.rng.choice(WORKSPACES[:4]), "db": self.rng.choice(DATABASES), "start": start,
                "secs": secs, "login": self.rng.choice(LOGINS), "status": "Succeeded",
                "text": self.rng.choice(QUERIES), "dsid": f"{self.rng.getrandbits(128):032x}"}

    def _seed_sql(self, now: datetime) -> None:
        t = floor_time(now - timedelta(hours=4), MINUTE)
        while t <= now - LAG:
            lam = 18 * load(t.astimezone().hour)
            n = max(0, round(self.rng.gauss(lam, math.sqrt(lam))))
            self.minutes[t] = (n, n * self.rng.uniform(600, 2500))
            t += MINUTE
        for _ in range(40):
            start = now - timedelta(minutes=self.rng.uniform(LAG.total_seconds() / 60, 60))
            secs = self.rng.expovariate(1 / 4) if self.rng.random() < 0.85 else self.rng.uniform(60, 900)
            self.history.append(self._query(start, secs))

    def tick_sql(self, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        still = []
        for q in self.active_sql:
            if q["_start"] + timedelta(seconds=q["_dur"]) > now:
                still.append(q)
            else:
                self.ended.append(dict(q, secs=q["_dur"], status="Succeeded"))
        self.active_sql = still
        if self.rng.random() < 0.5 * load(now.astimezone().hour):
            dur = self.rng.expovariate(1 / 15) if self.rng.random() < 0.8 else self.rng.uniform(90, 700)
            q = self._query(now, 0)
            q.update(_start=now, _dur=dur, status=self.rng.choice(["running", "running", "suspended"]))
            self.active_sql.append(q)
        rows = []
        for q in self.active_sql:
            rows.append(dict(q, secs=(now - q["_start"]).total_seconds()))
        self.state.put_active_sql(sorted(rows, key=lambda r: -r["secs"]), now=now)

    def tick_history(self, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        visible = floor_time(now - LAG, MINUTE)
        if visible not in self.minutes:
            lam = 18 * load(visible.astimezone().hour)
            n = max(0, round(self.rng.gauss(lam, math.sqrt(lam))))
            self.minutes[visible] = (n, n * self.rng.uniform(600, 2500))
            self.history.append(self._query(visible, self.rng.expovariate(1 / 4)))
        logged = [q for q in self.ended if q["_start"] + timedelta(seconds=q["_dur"]) <= now - LAG]
        self.ended = [q for q in self.ended if q not in logged]
        self.history += [{k: v for k, v in q.items() if not k.startswith("_")} for q in logged]
        hour_ago = now - timedelta(hours=1)
        self.history = [q for q in self.history if q["start"] >= hour_ago]
        marks: dict[str, datetime] = {}
        for q in self.history:
            if q["start"] <= now - LAG:
                marks[q["ws"]] = max(marks.get(q["ws"], q["start"]), q["start"])
        with self.state.lock:
            self.state.sql_minutes = dict(self.minutes)
            self.state.insights_mark = marks
        self.state.put("sql_slow", list(self.history))

    def tasks(self) -> dict:
        return {
            "jobs": (2, self.tick_runs),
            "sql_active": (1, self.tick_sql),
            "sql_slow": (10, self.tick_history),
        }
