# fabtop

A live terminal view of what is running on the Fabric capacity, in the spirit of `top`/`btop`. It is a script of ours, not a Microsoft tool.

```powershell
python fabtop\fabtop.py                      # all workspaces on Fabric capacities (F SKU)
python fabtop\fabtop.py -w PRD -w Finance    # only workspaces whose name contains these words
python fabtop\fabtop.py --once               # one snapshot, no live screen
```

Press `q` to quit.

## Panels

| Panel | Source | Refresh |
|---|---|---|
| Rodando agora | Running job instances (pipelines, Copy Jobs, dataflows) plus active Spark sessions (notebooks, SJDs) | 60 s jobs, 20 s Spark |
| SQL ativas | `sys.dm_exec_requests` on each workspace's SQL endpoint/warehouse | 3 s |
| Execuções 24h | Finished runs from the last 24 h, failures in red with the reason | same as above |
| Queries recentes / mais lentas (1h) | `queryinsights.exec_requests_history`: newest 30 and slowest 10 per database. Key `l` switches the sort. | 60 s |

fabtop tags its own SQL sessions as `APP=fabtop` and hides them from both SQL panels.

**Why a query you just ran may not show:**
- *SQL ativas* is a snapshot taken every 3 s, so a query that finishes in under a second is usually missed.
- *queryinsights* is filled by Fabric with a delay of about 10 to 15 minutes, so the query only appears in the bottom panel after that.

## Requirements

- Python with `rich`, `requests`, `pyodbc`
- ODBC Driver 18 for SQL Server
- `az login` with the account that will look at the data. fabtop only sees what that account can access.

## Limits

- **Capacity CU usage (the Fabric equivalent of CPU) is not shown.** The only source is the Fabric Capacity Metrics app. Reading it needs its DAX API (`executeQueries`), which tenants can turn off under "Dataset Execute Queries REST API" in the admin portal. Use the app.
- **OneLake storage is not shown.** Many tenants block external reads from OneLake.
- **No history and no alerts.** It is a live view only.
- **Livy shows only the 100 most recent sessions per workspace.** Older entries are left out.
