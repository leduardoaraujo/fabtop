# Changelog

## 0.2.0

- New btop-style graph row:
  - concurrent runs, as a Braille area graph;
  - SQL queries per minute, from `queryinsights`;
  - succeeded and failed runs per hour over the last 24 h.
- The `--demo` mode shows a synthetic tenant with no Fabric access, for screenshots and trying the UI.
- New options: `--svg` and `--size` export a frame as an image.
- The history panel shows recent queries by default. Key `l` switches it to the slowest ones.
- Key `g` shows or hides the graphs.
- *SQL ativas* refreshes every 3 s instead of 10 s.
- Spark sessions are read in parallel across workspaces.
- The code is now an installable package (`pip install`, `fabtop` command), with tests and CI.

## 0.1.0

- First version, a single script with these panels:
  - running jobs and Spark sessions;
  - active SQL requests;
  - runs of the last 24 h;
  - slow queries.
