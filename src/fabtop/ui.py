"""Screen layout: header, btop-style graph row, tables and a footer, colored by the active theme."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from rich import box
from rich.align import Align
from rich.console import Console, Group, RenderableType
from rich.layout import Layout
from rich.panel import Panel
from rich.style import Style
from rich.table import Table
from rich.text import Text

from fabtop import minimal
from fabtop import theme as themes
from fabtop.config import Config
from fabtop.graph import AreaGraph, PairBarChart
from fabtop.logo import logo
from fabtop.model import FAILED, RECENT_HOURS, State, fmt_dur, fmt_local, is_active, row_id
from fabtop.mouse import footer_keys, position, tag, window
from fabtop.series import (
    HOUR,
    MINUTE,
    bucket_starts,
    concurrency,
    floor_time,
    hourly_outcomes,
    per_bucket,
    split_evenly,
)
from fabtop.theme import Theme

STATUS_ROLE = {
    "Failed": "fail", "Error": "fail", "Dead": "fail", "Killed": "fail",
    "Cancelled": "muted", "Deduped": "muted",
    "Completed": "ok", "Succeeded": "ok", "Success": "ok", "Finished": "ok",
    "InProgress": "warn", "Busy": "warn", "running": "warn", "Running": "warn", "runnable": "warn",
    "NotStarted": "info", "Starting": "info", "Queued": "info", "Idle": "idle", "suspended": "idle",
}
GLYPH = {"fail": "✗", "ok": "✓", "warn": "●", "info": "○", "idle": "◌", "muted": "■"}

SQL_WORDS = re.compile(
    r"\b(select|from|where|join|left|right|inner|outer|cross|apply|group|order|by|insert|into|update|delete|"
    r"merge|using|matched|with|as|on|union|all|top|values|set|create|drop|alter|exec|and|or|not|in|is|null|"
    r"case|when|then|else|end|distinct|having|over|partition|declare|begin|commit|truncate|table|view)\b",
    re.IGNORECASE,
)

WIDE = 170  # with layout "auto", below this many columns the tables stack in one column
HOURLY_W = RECENT_HOURS * 3 + 8  # width of the runs-per-hour chart
LIVE_MARK = "◉"  # marks queries seen live that queryinsights has not logged yet


def role_color(theme: Theme, role: str) -> str:
    return theme.muted if role == "muted" else getattr(theme, role)


def status_text(status: str, theme: Theme) -> Text:
    role = STATUS_ROLE.get(status)
    if not role:
        return Text(status or "-", style=theme.text)
    return Text(f"{GLYPH[role]} {status}", style=role_color(theme, role))


def sql_text(text: str, theme: Theme) -> Text:
    t = Text(text, style=theme.text)
    t.highlight_regex(SQL_WORDS, style=theme.sql_keyword)
    return t


def elapsed_text(secs: float | None, theme: Theme) -> Text:
    style = theme.fail if (secs or 0) > 600 else theme.warn if (secs or 0) > 60 else theme.text
    return Text(fmt_dur(secs), style=style)


def meter(value: float, vmax: float, width: int, theme: Theme) -> Text:
    """A small horizontal bar, btop style."""
    filled = round(min(value / vmax, 1.0) * width) if vmax > 0 else 0
    return Text.assemble(("▰" * filled, theme.warn), ("▱" * (width - filled), theme.border))


def panel(body: RenderableType, title: str, count: int, theme: Theme, border: str, extra: str = "",
          meta: dict | None = None, button: str = "") -> Panel:
    """A table's box. `meta` marks the whole box for the mouse; `button` makes the title a key."""
    heading = Text.assemble((f" {title} ", f"bold {border}"), (str(count), f"bold {theme.accent}"))
    if button:
        heading.stylize(tag(key=button), 0, len(title) + 2)
    if extra:
        heading.append(f" {extra}", style=theme.muted)
    heading.append(" ")
    return Panel(body, title=heading, title_align="left", border_style=border, box=box.ROUNDED,
                 style=tag(**meta) if meta else "")


def table(theme: Theme) -> Table:
    return Table(box=box.SIMPLE_HEAD, expand=True, pad_edge=False, show_edge=False,
                 header_style=f"bold {theme.muted}", border_style=theme.border,
                 row_styles=["", f"on {theme.zebra}"] if theme.zebra else None)


def row_style(state: State, key: str, sid: int, index: int, row: dict, theme: Theme) -> Style:
    """Marks a row for the mouse, and highlights it when it is the selected one."""
    style = tag(row=key, index=index, sid=sid)
    if state.selected == (key, row_id(row)):
        style += Style.parse(theme.selected)
    return style


def runs_table(title: str, key: str, rows: list[dict], limit: int, now: datetime, active: bool, theme: Theme,
               state: State, sid: int = 0) -> Panel:
    t = table(theme)
    t.add_column("Type", no_wrap=True, max_width=12, style=theme.muted)
    t.add_column("Workspace", no_wrap=True, overflow="ellipsis", max_width=18)
    t.add_column("Item", no_wrap=True, overflow="ellipsis", ratio=3, min_width=16, style=f"bold {theme.text}")
    t.add_column("Status", no_wrap=True)
    t.add_column("Started", no_wrap=True, style=theme.muted)
    t.add_column("Duration", no_wrap=True, justify="right")
    t.add_column("Trigger" if active else "Error / trigger", no_wrap=True, overflow="ellipsis", ratio=2)
    durations = [((r["end"] or now) - r["start"]).total_seconds() if r["start"] else None for r in rows]
    longest = max([d for d in durations if d] or [1.0])
    start, shown = window(state, key, rows, limit)
    for i, r in enumerate(shown, start):
        dur = durations[i]
        extra = r["invoke"] if active or not r["error"] else r["error"]
        duration = Text(fmt_dur(dur), style=theme.warn if active else theme.text)
        if active and dur:
            duration = Text.assemble(meter(dur, longest, 5, theme), " ", duration)
        t.add_row(r["kind"], r["ws"], r["item"], status_text(r["status"], theme), fmt_local(r["start"]),
                  duration, Text(extra or "", style=theme.fail if r["error"] and not active else theme.muted),
                  style=row_style(state, key, sid, i, r, theme))
    if not rows:
        t.add_row("", "", Text("nothing running" if active else "no runs", style=theme.muted), "", "", "", "")
    return panel(t, title, len(rows), theme, theme.border_live if active else theme.border,
                 position(len(rows), start, limit), {"area": key, "sid": sid})


def sql_table(title: str, key: str, rows: list[dict], limit: int, history: bool, theme: Theme, state: State,
              sid: int = 0, extra: str = "") -> Panel:
    t = table(theme)
    if history:
        t.add_column("", no_wrap=True, width=1)
    t.add_column("Workspace", no_wrap=True, overflow="ellipsis", max_width=20)
    t.add_column("DB", no_wrap=True, overflow="ellipsis", max_width=18, style=theme.muted)
    t.add_column("Started" if history else "Status", no_wrap=True)
    t.add_column("Elapsed", no_wrap=True, justify="right")
    t.add_column("Login", no_wrap=True, overflow="ellipsis", max_width=22, style=theme.muted)
    t.add_column("SQL", no_wrap=True, overflow="ellipsis", ratio=3)
    start, shown = window(state, key, rows, limit)
    for i, r in enumerate(shown, start):
        cells = []
        if history:
            cells.append(Text(LIVE_MARK, style=theme.accent) if r.get("live") else "")
        col3 = Text(fmt_local(r["start"]), style=theme.muted) if history else status_text(r["status"], theme)
        cells += [r["ws"], r["db"] or "-", col3, elapsed_text(r["secs"], theme),
                  (r["login"] or "").split("@")[0], sql_text(r["text"], theme)]
        t.add_row(*cells, style=row_style(state, key, sid, i, r, theme))
    if not rows:
        t.add_row(*([""] * (len(t.columns) - 1)), Text("nothing", style=theme.muted))
    border = theme.border if history else theme.border_sql
    note = "  ".join(b for b in (extra, position(len(rows), start, limit)) if b)
    return panel(t, title, len(rows), theme, border, note, {"area": key, "sid": sid}, button="l" if history else "")


def merged_history(state_hist: list[dict], live: list[dict], marks: dict[str, datetime]) -> list[dict]:
    """queryinsights rows plus the live ones it has not logged yet (newer than its last row)."""
    logged = {r["dsid"] for r in state_hist if r.get("dsid")}
    fresh = [r for r in live if r.get("dsid") not in logged and (r["ws"] not in marks or r["start"] > marks[r["ws"]])]
    return state_hist + fresh


def live_minutes(minutes: dict, fresh: list[dict]) -> dict:
    out = dict(minutes)
    for r in fresh:
        if r.get("live"):
            key = floor_time(r["start"], MINUTE)
            n, ms = out.get(key, (0, 0.0))
            out[key] = (n + 1, ms + r["secs"] * 1000)
    return out


def graph_row(runs: list[dict], minutes: dict, now: datetime, width: int, cfg: Config, theme: Theme,
              lag: str) -> Layout | None:
    def activity(n: int) -> list[float]:
        return [float(v) for v in concurrency(runs, now, n)]

    def queries(n: int) -> list[float]:
        return per_bucket(minutes, now, n)

    def outcomes(n: int) -> list[tuple[float, float]]:
        return [(float(a), float(b)) for a, b in hourly_outcomes(runs, now, n)]

    def hour_labels(n: int) -> list[str]:
        hours = [b.astimezone().hour for b in bucket_starts(now, n, HOUR)]
        return [f"{h:02d}h" if h % 6 == 0 else "" for h in hours]

    def titled(body, *parts: tuple[str, str]) -> Panel:
        return Panel(body, title=Text.assemble(" ", *parts, " "), title_align="left",
                     border_style=theme.border, box=box.ROUNDED, padding=(0, 1))

    cells = []
    if cfg.shown("graph_runs"):
        running_now = sum(1 for r in runs if is_active(r))
        peak = max(concurrency(runs, now, 180), default=0)
        cells.append((titled(AreaGraph(activity, theme.graph_runs, label_color=theme.muted),
                             ("Concurrent runs", f"bold {theme.graph_runs[0]}"), ("  now ", theme.muted),
                             (str(running_now), f"bold {theme.warn}"), (f"  3h peak {peak}", theme.muted)), 5))
    if cfg.shown("graph_sql"):
        last_hour = sum(int(v) for v in per_bucket(minutes, now, 60))
        cells.append((titled(AreaGraph(queries, theme.graph_sql, label_color=theme.muted),
                             ("SQL queries / min", f"bold {theme.graph_sql[1]}"), ("  last hour ", theme.muted),
                             (str(last_hour), f"bold {theme.accent}")), 5))
    hourly = cfg.shown("graph_hourly") and (not cells or width >= 150)
    if hourly:
        span = [(a, b) for a, b in hourly_outcomes(runs, now, RECENT_HOURS)]
        ok, fail = sum(a for a, _ in span), sum(b for _, b in span)
        bars = PairBarChart(outcomes, hour_labels, colors=(theme.ok, theme.fail), max_buckets=RECENT_HOURS,
                            label_color=theme.muted)
        cells.append((titled(bars, ("Runs per hour", f"bold {theme.warn}"), ("  ■ ok ", theme.ok),
                             (str(ok), f"bold {theme.ok}"), ("  ■ failed ", theme.fail),
                             (str(fail), f"bold {theme.fail}")), None))
    if not cells:
        return None
    row = Layout(name="graphs")
    row.split_row(*[Layout(p, ratio=r) if r else Layout(p, size=HOURLY_W if len(cells) > 1 else None)
                    for p, r in cells])
    return row


def header(state: State, theme: Theme, now: datetime, active: list[dict], failed: int, n_active_sql: int,
           lag: str, tabs: Text | None, compact: bool) -> tuple[RenderableType, int]:
    with state.lock:
        caps = list(state.capacities)
        n_ws = len(state.workspaces)
        errors = dict(state.errors)
        updated = dict(state.updated)
        phase = state.phase

    brand = Text(" fabtop ", style=theme.badge(theme.accent))
    clock = Text(f"{now.astimezone():%H:%M:%S}", style=f"bold {theme.text}")

    caps_txt = Text()
    for c in caps:
        dot = theme.ok if c.get("state") == "Active" else theme.fail
        caps_txt.append(f" {c['displayName']} ", style=f"bold {theme.text}")
        caps_txt.append(f"{c['sku']} ", style=theme.muted)
        caps_txt.append("● ", style=dot)
    if not caps:
        caps_txt.append(" " + (phase or "-") + " ", style=theme.muted)

    def badge(text: str, color: str, on: bool) -> Text:
        return Text(f" {text} ", style=theme.badge(color) if on else f"{theme.muted} on {theme.border}")

    kpis = Text.assemble(
        badge(f"▶ {len(active)} running", theme.warn, bool(active)), " ",
        badge(f"✗ {failed} failed {RECENT_HOURS}h", theme.fail, bool(failed)) if failed
        else badge(f"✓ 0 failed {RECENT_HOURS}h", theme.ok, True), " ",
        badge(f"⚡ {n_active_sql} SQL", theme.border_sql, bool(n_active_sql)), " ",
        (f"{n_ws} workspaces", theme.muted),
    )

    bits = []
    for key, label in (("jobs", "jobs"), ("livy", "spark"), ("sql_active", "sql"), ("sql_slow", "history")):
        if key in errors:
            bits.append((f"{label}: {errors[key]}", theme.fail))
        elif key in updated:
            bits.append((f"{label} {fmt_dur((now - updated[key]).total_seconds())}", theme.muted))
        else:
            bits.append((f"{label} …", theme.muted))
    for key in ("auth", "setup"):
        if key in errors:
            bits.insert(0, (errors[key], theme.fail))
    if lag:
        bits.append((lag, theme.muted))
    status = Text("  ·  ").join(Text(t, style=s) for t, s in bits)
    status.no_wrap = True
    status.overflow = "ellipsis"

    top = Table.grid(expand=True, padding=0)
    top.add_column(no_wrap=True, overflow="ellipsis", ratio=1)
    top.add_column(no_wrap=True, justify="right")
    if compact:
        left = Text.assemble(tabs or brand, " ", caps_txt, " ", kpis)
        left.no_wrap = True
        top.add_row(left, clock)
        return Panel(Group(top, status), box=box.HORIZONTALS, padding=(0, 1), border_style=theme.border), 4
    top.add_row(Text.assemble(brand, "  ", tabs or ""), clock)
    second = Table.grid(expand=True, padding=0)
    second.add_column(no_wrap=True, overflow="ellipsis", ratio=1)
    second.add_column(no_wrap=True, overflow="ellipsis", justify="right", max_width=40)
    second.add_row(Text.assemble(caps_txt, "  ", kpis), Text(state.user, style=theme.muted))
    return Panel(Group(top, second, status), box=box.HORIZONTALS, padding=(0, 1), border_style=theme.border), 5


def footer(theme: Theme, multi: bool, mode: str = "", style: str = "classic") -> Text:
    """The keys at the bottom; each one is also a button. mode is "", "menu" or "detail"."""
    if style == "minimal":
        return minimal.footer(theme, multi, mode)
    out = Text(" ")
    for label, text, key in footer_keys(multi, mode):
        out.append(f" {label} ", style=theme.badge(theme.accent))
        if key:
            out.stylize(tag(key=key), len(out) - len(label) - 2, len(out))
        out.append(f" {text}  ", style=theme.muted)
    out.no_wrap = True
    out.overflow = "ellipsis"
    return out


def detail_box(table: str, row: dict, theme: Theme, width: int, now: datetime) -> Panel:
    """Every field of one run or query, with the full error or SQL text."""
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style=theme.muted, no_wrap=True)
    grid.add_column(overflow="fold")
    if table in ("running", "runs"):
        secs = ((row["end"] or now) - row["start"]).total_seconds() if row["start"] else None
        title = row["item"]
        fields = [("Type", row["kind"]), ("Workspace", row["ws"]), ("Status", status_text(row["status"], theme)),
                  ("Started", fmt_local(row["start"])), ("Ended", fmt_local(row["end"])),
                  ("Duration", fmt_dur(secs)), ("Trigger", row.get("invoke") or "-")]
        if row.get("error"):
            fields.append(("Error", Text(row["error"], style=theme.fail)))
    else:
        title = "query" if table == "queries" else "active request"
        when = (("Started", fmt_local(row["start"])) if row.get("start")
                else ("Status", status_text(row["status"], theme)))
        fields = [("Workspace", row["ws"]), ("Database", row.get("db") or "-"), ("Login", row.get("login") or "-"),
                  when, ("Elapsed", fmt_dur(row["secs"])), ("Statement id", row.get("dsid") or "-")]
        if row.get("live"):
            fields.append(("Source", "seen live; queryinsights has not logged it yet"))
        fields.append(("SQL", sql_text(row["text"] or "", theme)))
    for name, value in fields:
        grid.add_row(name, value if isinstance(value, Text) else Text(str(value), style=theme.text))
    return Panel(grid, title=Text(f" {title} ", style=f"bold {theme.accent}"), title_align="left",
                 subtitle=Text(" esc or click to close ", style=theme.muted), border_style=theme.accent,
                 box=box.ROUNDED, padding=(1, 2), width=max(20, min(110, width - 4)), style=tag(detail=1))


def frame(state: State, width: int, height: int, now: datetime | None = None, cfg: Config | None = None,
          tabs: Text | None = None, compact: bool = False, with_footer: bool = True, multi: bool = False,
          menu: RenderableType | None = None, sid: int = 0) -> Layout:
    """One Fabric's screen at the given size. `sid` tells the mouse which Fabric a click is on."""
    now = now or datetime.now(timezone.utc)
    cfg = cfg or Config()
    theme = themes.get(cfg.theme)
    with state.lock:
        runs = state.jobs + state.livy
        sql_active = list(state.sql_active)
        hist = list(state.sql_slow)
        live = list(state.sql_live)
        marks = dict(state.insights_mark)
        minutes = dict(state.sql_minutes)
        loading = not state.capacities and state.phase.endswith("…")
        phase = state.phase

    active = sorted([r for r in runs if is_active(r)], key=lambda r: r["start"] or now)
    done = sorted([r for r in runs if not is_active(r)],
                  key=lambda r: r["start"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    failed = sum(1 for r in done if r["status"] in FAILED)
    lag = f"queryinsights lag {fmt_dur((now - max(marks.values())).total_seconds())}" if marks else ""
    history = merged_history(hist, live, marks)
    minutes = live_minutes(minutes, history)
    if state.hist_mode == "slow":
        history.sort(key=lambda r: -r["secs"])
        hist_title = "Slowest queries · 1h"
    else:
        history.sort(key=lambda r: r["start"], reverse=True)
        hist_title = "Recent queries · 1h"
    n_live = sum(1 for r in history if r.get("live"))
    hist_extra = f"{LIVE_MARK} {n_live} live, not in queryinsights yet" if n_live else ""

    draw_header, draw_body = (minimal.header, minimal.body) if cfg.style == "minimal" else (header, body)
    head, head_h = draw_header(state, theme, now, active, failed, len(sql_active), lag, tabs, compact)
    foot_h = 1 if with_footer else 0
    body_h = max(0, height - head_h - foot_h)
    parts = [Layout(head, size=head_h)]

    detail = state.detail if menu is None else None
    if detail is not None:
        menu = detail_box(*detail, theme, width, now)
    if menu is not None:
        parts.append(Layout(Align.center(menu, vertical="middle"), size=body_h))
    elif loading:
        splash = Group(Align.center(logo(theme)), Text(""), Align.center(Text(phase, style=theme.muted)))
        parts.append(Layout(Align.center(splash, vertical="middle"), size=body_h))
    else:
        parts += draw_body(state, runs, active, done, sql_active, history, minutes, now, width, body_h, cfg, theme,
                           lag, hist_title, hist_extra, sid=sid)
    if with_footer:
        mode = "detail" if detail is not None else "menu" if menu is not None else ""
        parts.append(Layout(footer(theme, multi, mode, cfg.style), size=1))
    layout = Layout()
    layout.split_column(*parts)
    return layout


def body(state, runs, active, done, sql_active, history, minutes, now, width, body_h, cfg, theme,
         lag, hist_title, hist_extra, sid=0) -> list[Layout]:
    shown = [k for k in ("running", "active_sql", "runs", "queries") if cfg.shown(k)]
    columns = cfg.layout == "columns" or (cfg.layout == "auto" and width >= WIDE)
    left = [k for k in ("running", "runs") if k in shown]
    right = [k for k in ("active_sql", "queries") if k in shown]
    if not left or not right:
        columns = False
    per_table = 7  # 3 rows of data, header and borders
    tables_min = per_table * (max(len(left), len(right)) if columns else len(shown))

    out = []
    graphs_h = 0
    if state.show_graphs and any(cfg.shown(g) for g in ("graph_runs", "graph_sql", "graph_hourly")):
        graphs_h = 10 if body_h - 10 >= tables_min else 8 if body_h - 8 >= tables_min else 0
        if not shown:
            graphs_h = body_h
    if graphs_h:
        row = graph_row(runs, minutes, now, width, cfg, theme, lag)
        if row is not None:
            row.size = graphs_h if shown else None
            out.append(row)
        else:
            graphs_h = 0
    tables_h = body_h - graphs_h
    if not shown or tables_h <= 0:
        return out

    def make(key: str, h: int) -> Panel:
        limit = max(1, h - 4)  # borders and the table header
        if key == "running":
            return runs_table("Running now", key, active, limit, now, True, theme, state, sid)
        if key == "runs":
            return runs_table(f"Runs · last {RECENT_HOURS}h", key, done, limit, now, False, theme, state, sid)
        if key == "active_sql":
            return sql_table("Active SQL", key, sql_active, limit, False, theme, state, sid,
                             f"sampled every {cfg.sql_poll_seconds}s")
        return sql_table(hist_title, key, history, limit, True, theme, state, sid, hist_extra)

    def stack(keys: list[str], h: int) -> list[Layout]:
        weights = {"running": 2, "active_sql": 2, "runs": 3, "queries": 3}
        sizes = split_evenly(h, {k: weights[k] for k in keys})
        return [Layout(make(k, s), size=s) for k, s in sizes.items()]

    if columns:
        row = Layout(size=tables_h)
        lcol, rcol = Layout(), Layout()
        lcol.split_column(*stack(left, tables_h))
        rcol.split_column(*stack(right, tables_h))
        row.split_row(lcol, rcol)
        out.append(row)
    else:
        out += stack(shown, tables_h)
    return out


def render(state: State, console: Console, now: datetime | None = None, cfg: Config | None = None) -> Layout:
    """A full screen for one Fabric at the console's size."""
    width, height = console.size
    return frame(state, width, height, now, cfg)
