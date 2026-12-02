"""Screen layout: header, btop-style graph row, four tables and a footer."""

from __future__ import annotations

from datetime import datetime, timezone

from rich import box
from rich.console import Console, Group
from rich.layout import Layout
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from fabtop.graph import CYAN_MAGENTA, GREEN_RED, AreaGraph, PairBarChart
from fabtop.model import FAILED, RECENT_HOURS, State, fmt_dur, fmt_local, is_active
from fabtop.series import HOUR, bucket_starts, concurrency, hourly_outcomes, per_bucket

STATUS_STYLE = {
    "Failed": "bold red", "Error": "bold red", "Dead": "bold red", "Killed": "red",
    "Cancelled": "dim", "Deduped": "dim",
    "Completed": "green", "Succeeded": "green", "Success": "green",
    "InProgress": "yellow", "Busy": "yellow", "running": "yellow", "Running": "yellow",
    "NotStarted": "cyan", "Starting": "cyan", "Queued": "cyan", "Idle": "blue",
    "suspended": "magenta", "runnable": "yellow",
}

WIDE = 170  # below this many columns the tables stack in one column
GRAPH_MIN_HEIGHT = 30  # below this many rows the graph row is hidden


def styled(status: str) -> Text:
    return Text(status or "-", style=STATUS_STYLE.get(status, ""))


def runs_table(title: str, rows: list[dict], limit: int, now: datetime, active: bool) -> Panel:
    t = Table(box=box.SIMPLE_HEAD, expand=True, pad_edge=False, show_edge=False)
    t.add_column("Tipo", no_wrap=True, max_width=12)
    t.add_column("Workspace", no_wrap=True, overflow="ellipsis", max_width=18)
    t.add_column("Item", no_wrap=True, overflow="ellipsis", ratio=3, min_width=16)
    t.add_column("Status", no_wrap=True)
    t.add_column("Início", no_wrap=True)
    t.add_column("Duração", no_wrap=True, justify="right")
    t.add_column("Origem" if active else "Erro / origem", no_wrap=True, overflow="ellipsis", ratio=2)
    for r in rows[:limit]:
        end = r["end"] or now
        dur = (end - r["start"]).total_seconds() if r["start"] else None
        extra = r["invoke"] if active or not r["error"] else r["error"]
        t.add_row(r["kind"], r["ws"], r["item"], styled(r["status"]), fmt_local(r["start"]),
                  fmt_dur(dur), Text(extra or "", style="red" if r["error"] and not active else "dim"))
    if not rows:
        t.add_row("", "", Text("nada" if active else "sem execuções", style="dim"), "", "", "", "")
    more = f" (+{len(rows) - limit})" if len(rows) > limit else ""
    return Panel(t, title=f"{title} [{len(rows)}]{more}", title_align="left",
                 border_style="cyan" if active else "grey50", box=box.ROUNDED)


def sql_table(title: str, rows: list[dict], limit: int, history: bool) -> Panel:
    t = Table(box=box.SIMPLE_HEAD, expand=True, pad_edge=False, show_edge=False)
    t.add_column("Workspace", no_wrap=True, overflow="ellipsis", max_width=20)
    t.add_column("DB", no_wrap=True, overflow="ellipsis", max_width=18)
    t.add_column("Início" if history else "Status", no_wrap=True)
    t.add_column("Tempo", no_wrap=True, justify="right")
    t.add_column("Login", no_wrap=True, overflow="ellipsis", max_width=22)
    t.add_column("SQL", no_wrap=True, overflow="ellipsis", ratio=3)
    for r in rows[:limit]:
        secs = r["secs"]
        tempo = Text(fmt_dur(secs), style="bold red" if secs > 600 else "yellow" if secs > 60 else "")
        col3 = fmt_local(r["start"]) if history else styled(r["status"])
        t.add_row(r["ws"], r["db"] or "-", col3, tempo, (r["login"] or "").split("@")[0], r["text"])
    if not rows:
        t.add_row("", "", "", "", "", Text("nada", style="dim"))
    more = f" (+{len(rows) - limit})" if len(rows) > limit else ""
    return Panel(t, title=f"{title} [{len(rows)}]{more}", title_align="left",
                 border_style="magenta" if not history else "grey50", box=box.ROUNDED)


def graph_row(runs: list[dict], minutes: dict, now: datetime, wide: bool) -> Layout:
    def activity(n: int) -> list[float]:
        return [float(v) for v in concurrency(runs, now, n)]

    def queries(n: int) -> list[float]:
        return per_bucket(minutes, now, n)

    def outcomes(n: int) -> list[tuple[float, float]]:
        return [(float(a), float(b)) for a, b in hourly_outcomes(runs, now, n)]

    def hour_labels(n: int) -> list[str]:
        hours = [b.astimezone().hour for b in bucket_starts(now, n, HOUR)]
        return [f"{h:02d}h" if h % 6 == 0 else "" for h in hours]

    running_now = sum(1 for r in runs if is_active(r))
    peak = max(concurrency(runs, now, 180), default=0)
    last_hour = sum(int(v) for v in per_bucket(minutes, now, 60))
    hourly = hourly_outcomes(runs, now, RECENT_HOURS)
    ok, fail = sum(a for a, _ in hourly), sum(b for _, b in hourly)

    act = Panel(AreaGraph(activity, GREEN_RED),
                title=f"[bold]Execuções simultâneas[/] · agora [yellow]{running_now}[/] · pico 3h {peak}",
                title_align="left", border_style="green", box=box.ROUNDED, padding=(0, 1))
    sql = Panel(AreaGraph(queries, CYAN_MAGENTA),
                title=f"[bold]Queries SQL / min[/] · última hora {last_hour} · atraso ~15 min",
                title_align="left", border_style="blue", box=box.ROUNDED, padding=(0, 1))
    row = Layout(name="graphs")
    if not wide:
        row.split_row(Layout(act), Layout(sql))
        return row
    bars = Panel(PairBarChart(outcomes, hour_labels, max_buckets=RECENT_HOURS),
                 title=f"[bold]Execuções por hora[/] · [green]■ ok {ok}[/] [red]■ falha {fail}[/]",
                 title_align="left", border_style="yellow", box=box.ROUNDED, padding=(0, 1))
    row.split_row(Layout(act, ratio=5), Layout(sql, ratio=5), Layout(bars, size=RECENT_HOURS * 3 + 8))
    return row


def render(state: State, console: Console, now: datetime | None = None) -> Layout:
    now = now or datetime.now(timezone.utc)
    with state.lock:
        runs = state.jobs + state.livy
        sql_active = list(state.sql_active)
        sql_hist = list(state.sql_slow)
        minutes = dict(state.sql_minutes)
        errors = dict(state.errors)
        updated = dict(state.updated)
        caps = list(state.capacities)
        n_ws = len(state.workspaces)

    active = sorted([r for r in runs if is_active(r)], key=lambda r: r["start"] or now)
    done = sorted([r for r in runs if not is_active(r)],
                  key=lambda r: r["start"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    failed = sum(1 for r in done if r["status"] in FAILED)
    if state.hist_mode == "slow":
        sql_hist.sort(key=lambda r: -r["secs"])
        hist_title = "Queries mais lentas (1h)"
    else:
        sql_hist.sort(key=lambda r: r["start"], reverse=True)
        hist_title = "Queries recentes (1h, o Fabric grava com até ~15 min de atraso)"

    width, height = console.size
    wide = width >= WIDE
    min_h = GRAPH_MIN_HEIGHT if wide else GRAPH_MIN_HEIGHT + 14  # stacked tables need more rows
    graphs_h = (10 if wide else 8) if state.show_graphs and height >= min_h else 0
    body_h = height - 5 - graphs_h  # minus header (4) and footer (1)
    # explicit panel heights, so each table gets exactly the rows that fit:
    # rows = panel height - 2 borders - 2 header lines
    if wide:
        sizes = {"run": body_h // 2, "done": body_h - body_h // 2}
        sizes["sql"], sizes["slow"] = sizes["run"], sizes["done"]
    else:
        sizes = split_evenly(body_h, {"run": 2, "sql": 2, "done": 3, "slow": 2})
    per = {k: max(1, s - 4) for k, s in sizes.items()}

    cap_txt = "  ".join(f"[bold]{c['displayName']}[/] {c['sku']} {c['state']}" for c in caps) or "-"
    head = Text.from_markup(
        f"[bold cyan]fabtop[/] {now.astimezone():%H:%M:%S}  |  {cap_txt}  |  "
        f"rodando [yellow]{len(active)}[/]  falhas {RECENT_HOURS}h [{'red' if failed else 'green'}]{failed}[/]  "
        f"SQL ativas [magenta]{len(sql_active)}[/]  |  {n_ws} workspaces  |  {state.user}",
        overflow="ellipsis",
    )
    head.no_wrap = True
    status_bits = []
    for key, label in (("jobs", "jobs"), ("livy", "spark"), ("sql_active", "sql"), ("sql_slow", "histórico")):
        if key in errors:
            status_bits.append(f"[red]{label}: {errors[key]}[/]")
        elif key in updated:
            status_bits.append(f"[dim]{label} {fmt_dur((now - updated[key]).total_seconds())} atrás[/]")
        else:
            status_bits.append(f"[dim]{label} carregando…[/]")
    status_line = Text.from_markup("  ".join(status_bits), overflow="ellipsis")
    status_line.no_wrap = True
    head_panel = Panel(Group(head, status_line), box=box.HORIZONTALS, padding=(0, 1), border_style="grey50")

    panels = {
        "run": runs_table("Rodando agora", active, per["run"], now, True),
        "sql": sql_table("SQL ativas", sql_active, per["sql"], False),
        "done": runs_table(f"Execuções {RECENT_HOURS}h", done, per["done"], now, False),
        "slow": sql_table(hist_title, sql_hist, per["slow"], True),
    }
    foot = Text.from_markup(
        " [dim]q sai · l recentes/lentas · g gráficos · "
        "CU da capacidade: app Fabric Capacity Metrics[/]", overflow="ellipsis")
    foot.no_wrap = True

    parts = [Layout(head_panel, size=4)]
    if graphs_h:
        graphs = graph_row(runs, minutes, now, wide)
        graphs.size = graphs_h
        parts.append(graphs)
    layout = Layout()
    if wide:
        top, bottom = Layout(size=sizes["run"]), Layout(size=sizes["done"])
        top.split_row(Layout(panels["run"]), Layout(panels["sql"]))
        bottom.split_row(Layout(panels["done"]), Layout(panels["slow"]))
        layout.split_column(*parts, top, bottom, Layout(foot, size=1))
    else:
        layout.split_column(*parts, *[Layout(panels[k], size=s) for k, s in sizes.items()],
                            Layout(foot, size=1))
    return layout


def split_evenly(total: int, weights: dict[str, int]) -> dict[str, int]:
    """Integer heights proportional to weights that add up to exactly `total`."""
    whole = sum(weights.values())
    sizes = {k: total * w // whole for k, w in weights.items()}
    for k in sorted(weights, key=lambda k: -weights[k])[: total - sum(sizes.values())]:
        sizes[k] += 1
    return sizes
