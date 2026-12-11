<p align="center"><img src="https://raw.githubusercontent.com/leduardoaraujo/fabtop/main/docs/logo.svg" alt="fabtop" width="585"></p>

<p align="center">
  <a href="https://pypi.org/project/fabtop/"><img src="https://img.shields.io/pypi/v/fabtop?color=00897b&label=pypi" alt="PyPI version"></a>
  <a href="https://pypi.org/project/fabtop/"><img src="https://img.shields.io/badge/python-3.10%2B-26a69a" alt="Python 3.10 or later"></a>
  <a href="https://github.com/leduardoaraujo/fabtop/releases/latest"><img src="https://img.shields.io/github/v/release/leduardoaraujo/fabtop?color=4db6ac&label=windows%20exe" alt="Windows exe"></a>
  <a href="https://github.com/leduardoaraujo/fabtop/actions/workflows/ci.yml"><img src="https://github.com/leduardoaraujo/fabtop/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-80cbc4" alt="MIT license"></a>
</p>

**A `btop`-style live terminal view of a Microsoft Fabric capacity.**

`btop` shows a server's CPU, memory and processes. Fabric is SaaS, so there is no server to look at. fabtop shows the Fabric equivalent instead: which pipelines, Copy Jobs and notebooks are running, which SQL queries are executing, what failed today, and how the load moved over the last hours.

![fabtop running in demo mode](https://raw.githubusercontent.com/leduardoaraujo/fabtop/main/docs/screenshot.svg)

*Demo mode with synthetic data.*

## Features

- **Graphs.** Braille area graphs of concurrent runs and SQL queries per minute, plus hourly succeeded/failed bars for the last 24 h. The renderer is built from scratch on top of Rich.
- **Running now**: running pipelines, Copy Jobs, dataflows and Spark sessions (notebooks, Spark job definitions), with live durations.
- **Active SQL**: requests executing right now on every workspace's warehouse or SQL endpoint, with login, elapsed time and statement.
- **Runs, last 24h**: finished runs, with failures in red and the failure reason.
- **Recent / slowest queries**: the last hour, sortable by time or by duration. Queries appear seconds after they finish (marked ◉), before `queryinsights` logs them.
- **Two styles.** `classic`, with btop-style panels and Braille graphs, or `minimal`: no borders or badges, one accent color, red only for failures.
- **Settings menu** (key `m`): style, color theme, which panels to show, layout and refresh rates, saved between runs.
- **Several Fabrics at once.** Watch other accounts, tenants or capacities, rotating between them on a timer or with the screen split.
- **Sign in once.** `fabtop login` opens the Microsoft sign-in page; an existing `az login` works too. fabtop sees exactly what your account can see.
- **Demo mode.** Run it without any Fabric access.

## Install

```bash
pip install fabtop
```

You need Python 3.10 or later. The SQL driver comes with the package
([mssql-python](https://github.com/microsoft/mssql-python)), so there is no ODBC driver to install, and the Azure CLI is not needed.

If the `fabtop` command is not found after installing, use `python -m fabtop`, or install with [pipx](https://pipx.pypa.io): `pipx install fabtop`.

### Without Python (Windows)

On a machine where you cannot install Python or run pip, download `fabtop.exe` from the [latest release](https://github.com/leduardoaraujo/fabtop/releases/latest). It has Python and every dependency inside. Open a terminal in the folder where you saved it and run `fabtop.exe login`, then `fabtop.exe`; every command and option below works the same. It needs Windows 10 or 11, 64-bit.

The exe is not signed, so Windows may warn that it comes from an unknown publisher: choose *More info*, then *Run anyway*.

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
fabtop -p GAV                  # only this profile (see below)
fabtop --theme ocean           # a theme for this run only
fabtop --style minimal         # the minimal style for this run only
fabtop --demo                  # synthetic data, no Fabric access needed
fabtop --demo 3                # three fake Fabrics, to try rotation and split view
fabtop --once                  # print one frame and exit
fabtop --demo --once --size 200x50 --svg shot.svg   # export a screenshot
```

| Key | Action |
|---|---|
| `q` | quit |
| `m` | settings menu |
| `l` | switch the history panel between recent and slowest queries |
| `g` | show or hide the graphs |
| `tab` / `[` `]` / `1`-`9` | with several Fabrics: next, previous, or jump to one |
| `p` | pause or resume the rotation |
| `v` | switch between rotating and split screen |

In the menu, `↑` `↓` move, `←` `→` change a value, `enter` toggles and `esc` closes.

### Mouse

Like btop, every key in the footer and every tab is a button, and so is the title of the query history (recent / slowest).

- **Click a row** to select it, and click it again (or press `enter`) to open it: every field of the run or query, with the full error message or SQL text. `↑` `↓` move to the previous or next row, `esc` or any click closes it.
- **The wheel** scrolls the table under the pointer. Its title shows which rows you see, e.g. `21-40 of 127`.
- **In the menu**, a click changes an item and the wheel moves the selection; a click outside closes it.

While the mouse is on, the terminal leaves text selection to `shift`+drag. Turn it off in the menu (*Mouse*) to select text normally. It works in Windows Terminal, the Windows 10/11 console and Unix terminals that report SGR mouse events (most do).

### Settings

The menu changes these, and saves them in `~/.fabtop/config.json`:

- **Style**: `classic` or `minimal`. Minimal has the same panels and keys, with small bar graphs in one row and failed runs listed first.
- **Theme**: `default`, `ocean`, `forest`, `dusk`, `mono`, `high-contrast`, and `light` for terminals with a light background.
- **Mouse**: on or off.
- **Layout**: `auto` puts the tables in two columns from 170 terminal columns (140 in the minimal style); `columns` and `stack` force one or the other.
- **Panels**: each graph and table can be hidden. The rest takes the space.
- **Refresh**: how often Active SQL is sampled (1 to 10 s) and jobs are read (30 s to 5 min).

### Several Fabrics

A profile is one Fabric to watch: an account, and optionally a tenant, capacities and workspaces.

```bash
fabtop login --account ana@contoso.com          # sign in to another account (once)
fabtop profile add GAV                          # the default account
fabtop profile add Contoso --account ana@contoso.com
fabtop profile add Test -c f2-test -w Sandbox   # same account, other capacity and workspaces
fabtop profile list
fabtop profile remove Test
```

With more than one profile, fabtop shows them in turn, switching every 30 s, or splits the screen between them (key `v`, or *Several fabrics* in the menu). Two Fabrics sit side by side from 200 columns; otherwise they stack.

## How it works

| Panel | Source | Refresh |
|---|---|---|
| Running jobs | Fabric REST `jobs/instances` for pipelines, Copy Jobs, dataflows | 60 s |
| Spark sessions | Fabric REST `spark/livySessions` per workspace | 20 s |
| Active SQL | `sys.dm_exec_requests` + `sys.dm_exec_sql_text` on each workspace's SQL endpoint | 5 s |
| Live query history | requests that disappear between two Active SQL samples | 5 s |
| Query history and per-minute graph | `queryinsights.exec_requests_history` of every database, plus the live history for the minutes it has not logged yet | 60 s |

`queryinsights` logs a query a few minutes after it ends (the header shows the current delay). To fill that gap, fabtop follows each running request between samples: when one disappears, it has finished, and it goes into the history at once. When `queryinsights` catches up, its row replaces the live one: fabtop drops a live row once `queryinsights` has logged a query that started at the same time or later in that workspace, or one with the same distributed statement id.

Every collector runs in its own thread, and one failing workspace never blocks the others. Errors appear in the header instead of crashing the screen. fabtop tags its own SQL sessions (`APP=fabtop`) and hides them from the lists.

```
src/fabtop/
  cli.py         commands (login, logout, profile), arguments, the live screen loop
  app.py         one session per Fabric, rotation, split view, keys
  menu.py        the settings menu
  config.py      settings and profiles saved in ~/.fabtop/config.json
  theme.py       color themes
  keys.py        arrow keys and raw keyboard input on Windows and Unix
  fabric.py      Microsoft sign-in, REST client, SQL connections
  collectors.py  read a real tenant into the shared State
  model.py       shared State, live query tracking, formatting
  demo.py        synthetic tenants for --demo
  series.py      runs and aggregates into evenly spaced time series
  graph.py       Braille area graphs and bar charts as Rich renderables
  ui.py          layout and tables
  minimal.py     the minimal style
```

## Limits

- **Capacity CU usage is not shown.** CU is the Fabric equivalent of CPU, and its only source is the Fabric Capacity Metrics app. Reading that app's data needs the Power BI `executeQueries` API, which tenants can switch off. Use the app for CU.
- **fabtop queries your SQL endpoints.** Each *Active SQL* sample runs one query per workspace that has a warehouse or SQL endpoint: 720 an hour per workspace at the default 5 s. The history adds two queries per database every minute. They are small reads of system views, but they run on your capacity; with many workspaces, or several people running fabtop, raise the sample interval in the menu. fabtop hides its own queries from the tables.
- **The live history misses short queries.** A query that starts and ends between two samples (5 s by default) shows up only when `queryinsights` logs it, a few minutes later. A live row's duration is the last elapsed time seen, so it can be short by up to one sample.
- **Short queries are rarely caught by *Active SQL*** for the same reason.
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

The `Release` workflow builds the package and publishes it to PyPI with trusted publishing. It also builds `fabtop.exe` and creates the GitHub release with the exe, the wheel and the changelog entry. To build the exe locally: `pip install . pyinstaller && python packaging/build_exe.py` (writes `dist/fabtop.exe`). One-time setup on PyPI: add a pending publisher for the project `fabtop`, repository `leduardoaraujo/fabtop`, workflow `release.yml`, environment `pypi`.

## License

MIT. Exported SVG images use [JetBrains Mono](https://www.jetbrains.com/lp/mono/), embedded under the SIL Open Font License 1.1 (`src/fabtop/fonts/OFL.txt`).
