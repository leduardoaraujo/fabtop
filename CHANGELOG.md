# Changelog

## Unreleased

- Mouse, like btop. Footer keys, tabs and the query history title are buttons. Click a row to select it, and again (or `enter`) to see every field with the full error or SQL text; `↑` `↓` move through the rows. The wheel scrolls the table under the pointer, and table titles show which rows are visible. The menu works with the mouse too, and has an option to turn it off.
- Keys and mouse are read the same way on Windows and Unix (VT input on Windows).

## 0.5.0

- Minimal style: no borders or badges, one accent color and red only for failures. Small bar graphs in one row; failed runs listed first, with the reason. Same panels, keys and themes as the classic style. Pick it in the menu (key `m`, *Style*) or with `--style minimal` for one run.
- `fabtop.exe` for Windows, with Python and every dependency inside, for machines where you cannot install Python or run pip. Each release on GitHub has it attached.
- README and PyPI: the logo is drawn in the teal gradient of the `ocean` theme.

## 0.4.2

- `--svg` draws in JetBrains Mono, embedded in the file, so the image looks the same on GitHub, PyPI and in any browser. Graph dots, hour bars and duration bars are drawn as shapes, and the image has no window frame.
- README: the screenshot and the logo are redrawn with the new export.

## 0.4.1

- SQL errors on one database (no permission, paused, timeout) now show in the header. Before, that database was skipped without a word and looked empty. Databases without `queryinsights` are still skipped quietly.
- Active SQL is sampled every 5 s by default instead of 2 s, to put less load on the capacity. A value saved in `~/.fabtop/config.json` is kept; change it in the menu (key `m`).
- README: the logo is a colored image, and *Limits* says how many queries fabtop runs on the SQL endpoints.
- Release and CI workflows use actions that run on Node 24.

## 0.4.0

- Settings menu (key `m`): theme, panels to show, layout, refresh rates. Saved in `~/.fabtop/config.json`.
- Seven color themes, including `light` for light terminals and `high-contrast`; `--theme` for one run.
- New look: header badges for running and failed runs, status icons, duration bars for running jobs, SQL keywords highlighted, striped rows.
- Live query history: queries appear seconds after they finish, before `queryinsights` logs them, and fill the last minutes of the per-minute graph. The header shows the current `queryinsights` delay.
- Profiles (`fabtop profile add/list/remove`): watch several accounts, tenants or capacities, rotating on a timer or with the screen split. `fabtop login --account` signs in to more accounts; `-p` picks profiles for one run.
- `--demo N` runs N fake Fabrics.
- ASCII logo on the loading screen, in the menu and in `fabtop --version`.
- Arrow keys work, and keys no longer wait for Enter on Linux and macOS.

## 0.3.0

- Install with `pip install fabtop`; releases are published to PyPI from a tag.
- `fabtop login` signs in to Microsoft in the browser and remembers the account; `--device-code` for machines without a browser, `--tenant` for guest accounts, `fabtop logout` to forget it. Running `fabtop` without a login opens the sign-in page. The Azure CLI is no longer required, but an existing `az login` still works.
- SQL panels use mssql-python, which ships its own driver: the ODBC Driver 18 for SQL Server is no longer needed.

## 0.2.0

- Graph row above the tables, shown or hidden with the `g` key:
  - concurrent runs, as a Braille area graph;
  - SQL queries per minute, from `queryinsights`;
  - succeeded and failed runs per hour over the last 24 h.
- `--demo` mode runs on a synthetic tenant, with no Fabric access needed.
- `--svg` and `--size` export a single frame as an image.
- Fixed a crash when output is not UTF-8, for example on cmd.exe with cp1252 or when output is redirected.
- Tests and CI.

## 0.1.0

- First release: a live terminal screen with four tables:
  - running jobs and Spark sessions;
  - active SQL requests;
  - runs from the last 24 h;
  - recent and slowest queries.
- Uses the existing `az login`; no extra authentication needed.
