"""The minimal style: no borders or badges, one accent color, red only for failures.

Same data, panels and keys as the classic screen. Chosen in the menu (key m) or with --style minimal.
"""

from __future__ import annotations

from datetime import datetime

from rich.console import Group, RenderableType
from rich.layout import Layout
from rich.style import Style
from rich.styled import Styled
from rich.table import Table
from rich.text import Text

from fabtop.config import Config
from fabtop.model import FAILED, RECENT_HOURS, State, fmt_dur, fmt_local, row_id
from fabtop.mouse import footer_keys, position, tag, window
from fabtop.series import concurrency, hourly_outcomes, per_bucket, split_evenly
from fabtop.theme import Theme

BLOCKS = " ▁▂▃▄▅▆▇█"
RUNNING = {"InProgress", "Running", "running", "Busy", "runnable"}
WAITING = {"NotStarted", "Starting", "Queued", "suspended"}
GAP = 6  # columns between graphs and between side-by-side tables
WIDE = 140  # with layout "auto", below this many columns the tables stack in one column
PULSE_H = 6  # label, two rows of bars, axis and two blank lines
SECTION_MIN = 4  # title, column names, one row and a blank line


def dot(status: str, theme: Theme) -> Text:
    if status in FAILED:
        return Text("●", style=theme.fail)
    if status in RUNNING:
        return Text("●", style=theme.accent)
    if status in WAITING:
        return Text("○", style=theme.accent)
    return Text("·", style=theme.muted)


def resample(values: list[float], width: int) -> list[float]:
    """`values` squeezed or stretched to `width` columns. A squeezed column keeps the peak of its slice."""
    n = len(values)
    if not n:
        return [0.0] * width
    out = []
    for i in range(width):
        a = i * n // width
        out.append(max(values[a:max((i + 1) * n // width, a + 1)]))
    return out


def columns(values: list[float], width: int) -> list[float | None]:
    """What each of `width` columns shows. Few values get one bar each, several columns wide, with a gap (None)."""
    n = len(values)
    if not n or width < 2 * n:
        return list(resample(values, width))
    k = width // n
    out: list[float | None] = []
    for v in values:
        out += [v] * (k - 1) + [None]
    return out + [None] * (width - len(out))


def bars(values: list[float], width: int, theme: Theme, flags: list[bool] | None = None, rows: int = 2) -> list[Text]:
    """Block bars `rows` cells tall on a faint baseline. Columns whose flag is set are drawn in the fail color."""
    cols = columns(values, width)
    marks = columns([1.0 if f else 0.0 for f in flags], width) if flags else [0.0] * width
    top = max(max((v for v in cols if v is not None), default=0.0), 1.0)
    lines = []
    for r in range(rows - 1, -1, -1):
        t = Text(no_wrap=True)
        for v, mark in zip(cols, marks, strict=True):
            if v is None:
                t.append(" ")
                continue
            level = max(1, round(v / top * rows * 8)) if v > 0 else 0
            if level == 0 and r == 0:
                t.append("▁", style=theme.border)
            else:
                t.append(BLOCKS[max(0, min(8, level - r * 8))], style=theme.fail if mark else theme.accent)
        lines.append(t)
    return lines


def axis(left: str, width: int, theme: Theme) -> Text:
    return Text(left + " " * max(1, width - len(left) - 3) + "now", style=theme.border, no_wrap=True)


def title(text: str, count: int | None, note: str, theme: Theme) -> Text:
    t = Text(text.upper(), style=f"bold {theme.muted}", no_wrap=True, overflow="ellipsis")
    if count is not None:
        t.append(f"  {count}", style=f"bold {theme.accent}")
    if note:
        t.append(f"   {note}", style=theme.muted)
    return t


def grid(theme: Theme) -> Table:
    return Table(box=None, expand=True, pad_edge=False, show_edge=False, padding=(0, 3, 0, 0),
                 header_style=theme.muted)


def header(state: State, theme: Theme, now: datetime, active: list[dict], failed: int, n_sql: int, lag: str,
           tabs: Text | None, compact: bool) -> tuple[RenderableType, int]:
    with state.lock:
        caps = list(state.capacities)
        n_ws = len(state.workspaces)
        errors = dict(state.errors)
        updated = dict(state.updated)
        phase = state.phase

    left = Text(no_wrap=True, overflow="ellipsis")
    left.append("fabtop", style=f"bold {theme.text}")
    if tabs:
        left.append("   ")
        left.append_text(tabs)
    left.append("   ")
    for i, c in enumerate(caps):
        left.append(" · " if i else "", style=theme.muted)
        left.append(c["displayName"], style=theme.text)
        left.append(f" {c['sku']}", style=theme.muted)
        if c.get("state") != "Active":
            left.append(f" {(c.get('state') or 'inactive').lower()}", style=theme.fail)
    if caps:
        left.append(f" · {n_ws} workspaces", style=theme.muted)
    else:
        left.append(phase or "-", style=theme.muted)
    right = Text.assemble((state.user, theme.muted), ("   ", ""), (f"{now.astimezone():%H:%M:%S}", theme.text))

    stats = Text(no_wrap=True)
    for value, label, color in ((len(active), "running", theme.accent),
                                (failed, f"failed · {RECENT_HOURS}h", theme.fail if failed else theme.text),
                                (n_sql, "queries now", theme.text)):
        stats.append(str(value), style=f"bold {color}")
        stats.append(f" {label}        ", style=theme.muted)
    if lag:
        stats.append(lag.split()[-1], style=f"bold {theme.text}")
        stats.append(" queryinsights delay", style=theme.muted)

    problems = [errors[k] for k in ("auth", "setup") if k in errors]
    fresh = []
    for key, label in (("jobs", "jobs"), ("livy", "spark"), ("sql_active", "sql"), ("sql_slow", "history")):
        if key in errors:
            problems.append(f"{label}: {errors[key]}")
        elif key in updated:
            fresh.append(f"{label} {fmt_dur((now - updated[key]).total_seconds())}")
    status = Text("  ·  ".join(problems), style=theme.fail) if problems \
        else Text(" · ".join(fresh), style=theme.border)

    top = Table.grid(expand=True)
    top.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    top.add_column(justify="right", no_wrap=True)
    top.add_row(left, right)
    second = Table.grid(expand=True, padding=(0, 0, 0, 4))
    second.add_column(no_wrap=True)
    second.add_column(ratio=1, justify="right", no_wrap=True, overflow="ellipsis")
    second.add_row(stats, status)
    if compact:  # one of several fabrics on a split screen: a blank line keeps it apart from the one above
        return Group(Text(""), top, second), 3
    return Group(top, Text(""), second, Text("")), 4


def pulse(runs: list[dict], minutes: dict, now: datetime, width: int, cfg: Config, theme: Theme,
          n_active: int) -> RenderableType | None:
    """Three small bar graphs in one row: runs, queries per minute and runs per hour."""
    cells = []
    if cfg.shown("graph_runs"):
        conc = [float(v) for v in concurrency(runs, now, 180)]
        cells.append((Text.assemble(("runs · 3h", theme.muted), ("   now ", theme.muted), (str(n_active), theme.text),
                                    ("   peak ", theme.muted), (str(int(max(conc, default=0))), theme.text)),
                      conc, None, "-3h"))
    if cfg.shown("graph_sql"):
        qpm = per_bucket(minutes, now, 180)
        cells.append((Text.assemble(("queries / min · 3h", theme.muted), ("   last hour ", theme.muted),
                                    (str(int(sum(qpm[-60:]))), theme.text)), qpm, None, "-3h"))
    if cfg.shown("graph_hourly"):
        hourly = hourly_outcomes(runs, now, RECENT_HOURS)
        bad = sum(b for _, b in hourly)
        cells.append((Text.assemble((f"runs / hour · {RECENT_HOURS}h", theme.muted), ("   failed ", theme.muted),
                                    (str(bad), theme.fail if bad else theme.text)),
                      [float(a + b) for a, b in hourly], [b > 0 for _, b in hourly], f"-{RECENT_HOURS}h"))
    if not cells:
        return None
    w = max(8, (width - GAP * (len(cells) - 1)) // len(cells))
    t = Table.grid(padding=(0, GAP, 0, 0))
    for _ in cells:
        t.add_column(width=w, no_wrap=True, overflow="ellipsis")
    drawn = [bars(values, w, theme, flags) for _, values, flags, _ in cells]
    t.add_row(*[label for label, *_ in cells])
    t.add_row(*[d[0] for d in drawn])
    t.add_row(*[d[1] for d in drawn])
    t.add_row(*[axis(span, w, theme) for *_, span in cells])
    return t


def row_style(state: State, key: str, sid: int, index: int, row: dict, theme: Theme) -> Style:
    style = tag(row=key, index=index, sid=sid)
    if state.selected == (key, row_id(row)):
        style += Style.parse(theme.selected)
    return style


def running_table(rows: list[dict], start: int, now: datetime, theme: Theme, mark) -> Table:
    t = grid(theme)
    t.add_column("", width=1)
    t.add_column("item", no_wrap=True, overflow="ellipsis", ratio=3, style=f"bold {theme.text}")
    t.add_column("type", no_wrap=True, overflow="ellipsis", max_width=14, style=theme.muted)
    t.add_column("workspace", no_wrap=True, overflow="ellipsis", ratio=2, style=theme.muted)
    t.add_column("started", no_wrap=True, style=theme.muted)
    t.add_column("elapsed", no_wrap=True, justify="right", style=theme.text)
    for i, r in enumerate(rows, start):
        secs = (now - r["start"]).total_seconds() if r["start"] else None
        t.add_row(dot(r["status"], theme), r["item"], r["kind"], r["ws"], fmt_local(r["start"]), fmt_dur(secs),
                  style=mark(i, r))
    return t


def failures_first(rows: list[dict]) -> list[dict]:
    """Up to three failed runs, then every other run in its order."""
    failed = [r for r in rows if r["status"] in FAILED][:3]
    return failed + [r for r in rows if r not in failed]


def runs_table(rows: list[dict], start: int, now: datetime, theme: Theme, mark) -> Table:
    t = grid(theme)
    t.add_column("", width=1)
    t.add_column("item", no_wrap=True, overflow="ellipsis", ratio=3, style=theme.text)
    t.add_column("workspace", no_wrap=True, overflow="ellipsis", ratio=2, style=theme.muted)
    t.add_column("started", no_wrap=True, style=theme.muted)
    t.add_column("took", no_wrap=True, justify="right", style=theme.muted)
    t.add_column("", no_wrap=True, overflow="ellipsis", ratio=3, style=theme.fail)
    for i, r in enumerate(rows, start):
        took = ((r["end"] or now) - r["start"]).total_seconds() if r["start"] else None
        t.add_row(dot(r["status"], theme), r["item"], r["ws"], fmt_local(r["start"]), fmt_dur(took),
                  r["error"] if r["status"] in FAILED else "", style=mark(i, r))
    return t


def sql_table(rows: list[dict], start: int, history: bool, theme: Theme, mark) -> Table:
    t = grid(theme)
    t.add_column("", width=1)
    t.add_column("workspace", no_wrap=True, overflow="ellipsis", max_width=18, style=theme.muted)
    if history:
        t.add_column("started", no_wrap=True, style=theme.muted)
    t.add_column("elapsed", no_wrap=True, justify="right", style=theme.text)
    t.add_column("login", no_wrap=True, overflow="ellipsis", max_width=18, style=theme.muted)
    t.add_column("sql", no_wrap=True, overflow="ellipsis", ratio=1, style=theme.muted)
    for i, r in enumerate(rows, start):
        live = Text("◉", style=theme.accent) if r.get("live") else "" if history else dot(r["status"], theme)
        cells = [live, r["ws"]] + ([fmt_local(r["start"])] if history else [])
        cells += [fmt_dur(r["secs"]), (r["login"] or "").split("@")[0], " ".join((r["text"] or "").split())]
        t.add_row(*cells, style=mark(i, r))
    return t


def section(name: str, key: str, rows: list[dict], h: int, build, theme: Theme, state: State, sid: int,
            note: str = "", empty: str = "nothing", button: str = "") -> RenderableType:
    """A title, a blank line when there is room, and the rows that fit in `h` lines, from the scroll position."""
    spacer = h >= 6
    start, shown = window(state, key, rows, h - 3 - spacer)
    head = title(name, len(rows), "   ".join(b for b in (note, position(len(rows), start, h - 3 - spacer)) if b),
                 theme)
    if button:
        head.stylize(tag(key=button), 0, len(name))

    def mark(i: int, r: dict) -> Style:
        return row_style(state, key, sid, i, r, theme)

    body = build(shown, start, mark) if rows else Text(empty, style=theme.muted)
    group = Group(head, Text(""), body) if spacer else Group(head, body)
    return Styled(group, tag(area=key, sid=sid))


def body(state, runs, active, done, sql_active, history, minutes, now, width, body_h, cfg, theme,
         lag, hist_title, hist_extra, sid=0) -> list[Layout]:
    shown = [k for k in ("running", "active_sql", "runs", "queries") if cfg.shown(k)]
    columns = cfg.layout == "columns" or (cfg.layout == "auto" and width >= WIDE)
    rows = [[k for k in pair if k in shown] for pair in (("running", "active_sql"), ("runs", "queries"))]
    rows = [r for r in rows if r] if columns else [[k] for k in shown]
    tables_min = SECTION_MIN * len(rows)

    out = []
    if state.show_graphs and (body_h - PULSE_H >= tables_min or not shown):
        graphs = pulse(runs, minutes, now, width, cfg, theme, len(active))
        if graphs is not None:
            out.append(Layout(Group(graphs, Text("")), size=PULSE_H - 1 if shown else None))
            body_h -= PULSE_H - 1
    if not shown or body_h <= 0:
        return out

    def make(key: str, h: int) -> RenderableType:
        if key == "running":
            return section("running now", key, active, h, lambda rs, i, m: running_table(rs, i, now, theme, m),
                           theme, state, sid, empty="nothing running")
        if key == "runs":
            failed = sum(1 for r in done if r["status"] in FAILED)
            return section(f"runs · {RECENT_HOURS}h", key, failures_first(done), h,
                           lambda rs, i, m: runs_table(rs, i, now, theme, m), theme, state, sid,
                           f"{failed} failed" if failed else "", empty="no runs")
        if key == "active_sql":
            return section("active sql", key, sql_active, h, lambda rs, i, m: sql_table(rs, i, False, theme, m),
                           theme, state, sid, f"sampled every {cfg.sql_poll_seconds}s")
        return section(hist_title.lower(), key, history, h, lambda rs, i, m: sql_table(rs, i, True, theme, m),
                       theme, state, sid, hist_extra, button="l")

    weights = {"running": 2, "active_sql": 2, "runs": 3, "queries": 3}
    heights = split_evenly(body_h, {str(i): max(weights[k] for k in r) for i, r in enumerate(rows)})
    for i, keys in enumerate(rows):
        h = heights[str(i)]
        if len(keys) == 1:
            out.append(Layout(make(keys[0], h), size=h))
            continue
        row = Layout(size=h)
        row.split_row(Layout(make(keys[0], h), ratio=1), Layout(Text(" "), size=GAP), Layout(make(keys[1], h), ratio=1))
        out.append(row)
    return out


def footer(theme: Theme, multi: bool, mode: str = "") -> Text:
    out = Text(no_wrap=True, overflow="ellipsis")
    for label, text, key in footer_keys(multi, mode):
        out.append(label, style=f"bold {theme.text}")
        if key:
            out.stylize(tag(key=key), len(out) - len(label), len(out))
        out.append(f" {text}      ", style=theme.muted)
    return out
