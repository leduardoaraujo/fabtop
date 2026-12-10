# fabtop

**A `btop`-style live terminal view of a Microsoft Fabric capacity.**

`btop` shows a server's CPU, memory and processes. Fabric is SaaS, so there is no server to look at. fabtop shows the Fabric equivalent instead: which pipelines, Copy Jobs and notebooks are running, which SQL queries are executing, what failed today, and how the load moved over the last hours.

![fabtop running in demo mode](https://raw.githubusercontent.com/leduardoaraujo/fabtop/main/docs/screenshot.svg)

*Demo mode with synthetic data.*

## Features

- **Graphs.** Braille area graphs of concurrent runs and SQL queries per minute, plus hourly succeeded/failed bars for the last 24 h. The renderer is built from scratch on top of Rich.
- **Running now**: running pipelines, Copy Jobs, dataflows and Spark sessions (notebooks, Spark job definitions), with live durations.
- **Active SQL**: requests executing right now on every workspace's warehouse or SQL endpoint, with login, elapsed time and statement.
- **Runs, last 24h**: finished runs, with failures in red and the failure reason.
- **Recent / slowest queries**: the last hour of `queryinsights`, sortable by time or by duration.
- **Sign in once.** `fabtop login` opens the Microsoft sign-in page; an existing `az login` works too. fabtop sees exactly what your account can see.
- **Demo mode.** Run it without any Fabric access.

## Install

```bash
pip install fabtop
```

You need Python 3.10 or later. The SQL driver comes with the package
([mssql-python](https://github.com/microsoft/mssql-python)), so there is no ODBC driver to install, and the Azure CLI is not needed.

If the `fabtop` command is not found after installing, use `python -m fabtop`, or install with [pipx](https://pipx.pypa.io): `pipx install fabtop`.

## Sign in

```bash
fabtop login
```

This opens the Microsoft sign-in page in your browser. Sign in with your work account; fabtop remembers it, so you do this only once. Running `fabtop` without a login opens the same page.

- No browser on the machine (SSH, a server): `fabtop login --device-code`, then enter the code it shows on any other device.
- Guest in another organization's tenant: `fabtop login --tenant contoso.onmicrosoft.com`.
- Already logged in with the Azure CLI (`az login`)? fabtop uses that and you can skip this step.
- `fabtop logout` forgets the saved account.

The tokens are kept in your operating system's protected storage (Windows DPAPI, macOS Keychain, Linux keyring), under the name `fabtop`. On Linux without a keyring they fall back to an unencrypted file in your home folder. The account name is saved in `~/.fabtop/login.json` (set `FABTOP_HOME` to change the folder).

## Usage

```bash
fabtop                         # every workspace on Fabric (F SKU) capacities
fabtop -w PRD -w Finance       # only workspaces whose name contains these words
fabtop --demo                  # synthetic data, no Fabric access needed
fabtop --once                  # print one frame and exit
fabtop --demo --once --size 200x50 --svg shot.svg   # export a screenshot
```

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
  fabric.py      Microsoft sign-in, REST client, SQL connections
  collectors.py  read a real tenant into the shared State
  demo.py        synthetic tenant for --demo
  series.py      runs and aggregates into evenly spaced time series
  graph.py       Braille area graphs and bar charts as Rich renderables
  ui.py          layout and tables
```

## Limits

- **Capacity CU usage is not shown.** CU is the Fabric equivalent of CPU, and its only source is the Fabric Capacity Metrics app. Reading that app's data needs the Power BI `executeQueries` API, which tenants can switch off. Use the app for CU.
- **Fabric writes `queryinsights` with a delay of about 10 to 15 minutes.** A query you just ran appears in the history panel only after that.
- **Short queries are rarely caught by *Active SQL*.** That panel samples every 3 s.
- **Spark history is shallow.** Spark sessions come from the first page of the Livy API, the 100 most recent per workspace.

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check src tests
```

The tests use demo data and do not need Fabric.

### Releasing

1. Bump `__version__` in `src/fabtop/__init__.py` and add the release to `CHANGELOG.md`.
2. Push a matching tag, e.g. `git tag v0.3.0 && git push origin v0.3.0`.

The `Release` workflow builds the package and publishes it to PyPI with trusted publishing. One-time setup on PyPI: add a pending publisher for the project `fabtop`, repository `leduardoaraujo/fabtop`, workflow `release.yml`, environment `pypi`.

## License

MIT
