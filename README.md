# fabtop

**A `btop`-style live terminal view of a Microsoft Fabric capacity.**

`btop` shows a server's CPU, memory and processes. Fabric is SaaS, so there is no server to look at. fabtop shows the Fabric equivalent instead: which pipelines, Copy Jobs and notebooks are running, which SQL queries are executing, what failed today, and how the load moved over the last hours.

![fabtop running in demo mode](docs/screenshot.svg)

*Demo mode with synthetic data. The UI labels are in Brazilian Portuguese.*

## Features

- **Graphs.** Braille area graphs of concurrent runs and SQL queries per minute, plus hourly succeeded/failed bars for the last 24 h. The renderer is built from scratch on top of Rich.
- **Rodando agora**: running pipelines, Copy Jobs, dataflows and Spark sessions (notebooks, Spark job definitions), with live durations.
- **SQL ativas**: requests executing right now on every workspace's warehouse or SQL endpoint, with login, elapsed time and statement.
- **Execuções 24h**: finished runs, with failures in red and the failure reason.
- **Queries recentes / mais lentas**: the last hour of `queryinsights`, sortable by time or by duration.
- **No extra auth.** It reuses your `az login` and sees exactly what your account can see.
- **Demo mode.** Run it without any Fabric access.

## Install

```bash
pip install git+https://github.com/leduardoaraujo/fabtop
```

You also need:
- the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), logged in with `az login`;
- [ODBC Driver 18 for SQL Server](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server) for the SQL panels.

## Usage

```bash
fabtop                         # every workspace on Fabric (F SKU) capacities
fabtop -w PRD -w Finance       # only workspaces whose name contains these words
fabtop --demo                  # synthetic data, no Fabric access needed
fabtop --once                  # print one frame and exit
fabtop --demo --once --size 200x50 --svg shot.svg   # export a screenshot
```

If the `fabtop` script is not on your PATH, `python -m fabtop` works the same way.

| Key | Action |
|---|---|
| `q` | quit |
| `l` | switch the history panel between recent and slowest queries |
| `g` | show or hide the graphs |

Below 170 columns the tables stack in one column. Below 30 rows the graphs are hidden.

## How it works

| Panel | Source | Refresh |
|---|---|---|
| Running jobs | Fabric REST `jobs/instances` for pipelines, Copy Jobs, dataflows | 60 s |
| Spark sessions | Fabric REST `spark/livySessions` per workspace | 20 s |
| Active SQL | `sys.dm_exec_requests` + `sys.dm_exec_sql_text` on each workspace's SQL endpoint | 3 s |
| Query history and per-minute graph | `queryinsights.exec_requests_history` of every database | 60 s |

Every collector runs in its own thread, and one failing workspace never blocks the others. Errors appear in the header instead of crashing the screen. fabtop tags its own SQL sessions (`APP=fabtop`) and hides them from the lists.

```
src/fabtop/
  cli.py         argument parsing, collector threads, live screen and keys
  fabric.py      az CLI tokens, REST client, SQL connections
  collectors.py  read a real tenant into the shared State
  demo.py        synthetic tenant for --demo
  series.py      runs and aggregates into evenly spaced time series
  graph.py       Braille area graphs and bar charts as Rich renderables
  ui.py          layout and tables
```

## Limits

- **Capacity CU usage is not shown.** CU is the Fabric equivalent of CPU, and its only source is the Fabric Capacity Metrics app. Reading that app's data needs the Power BI `executeQueries` API, which tenants can switch off. Use the app for CU.
- **Fabric writes `queryinsights` with a delay of about 10 to 15 minutes.** A query you just ran appears in the history panel only after that.
- **Short queries are rarely caught by *SQL ativas*.** That panel samples every 3 s.
- **Spark history is shallow.** Spark sessions come from the first page of the Livy API, the 100 most recent per workspace.

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check src tests
```

The tests use demo data and need neither Fabric nor an ODBC driver.

## License

MIT
