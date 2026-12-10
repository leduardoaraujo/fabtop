# Changelog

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
