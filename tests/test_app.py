import io
from datetime import datetime, timedelta, timezone

from rich.console import Console

from fabtop import keys
from fabtop.app import App, Session
from fabtop.config import PANELS, Config, Profile
from fabtop.model import LiveQueries, State
from fabtop.ui import frame, merged_history

NOW = datetime(2026, 12, 10, 13, 0, tzinfo=timezone.utc)


def demo_app(n=2, **cfg) -> App:
    config = Config(**cfg)
    sessions = [Session(name, config, demo_seed=i) for i, name in enumerate(["Contoso", "Fabrikam", "Northwind"][:n])]
    for s in sessions:
        s.connect()
    return App(sessions, config, save=lambda: None)


def text_of(renderable, width=200, height=50) -> str:
    out = io.StringIO()
    Console(file=out, width=width, height=height, color_system=None).print(renderable, height=height)
    return out.getvalue()


def test_config_round_trip(tmp_path):
    path = tmp_path / "config.json"
    cfg = Config(theme="ocean", layout="stack", view="split",
                 profiles=[Profile("GAV", account="a@b.com", capacities=["f64"])])
    cfg.panels["runs"] = False
    cfg.save(path)
    back = Config.load(path)
    assert back.theme == "ocean" and back.layout == "stack" and back.view == "split" and back.style == "classic"
    assert back.panels["runs"] is False and back.panels["running"] is True
    assert back.profiles == cfg.profiles


def test_config_keeps_the_style_and_drops_an_unknown_one(tmp_path):
    path = tmp_path / "config.json"
    Config(style="minimal").save(path)
    assert Config.load(path).style == "minimal"
    path.write_text('{"style": "fancy"}', encoding="utf-8")
    assert Config.load(path).style == "classic"


def test_config_ignores_a_broken_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    assert Config.load(path) == Config()


def test_live_queries_record_a_request_when_it_disappears():
    live = LiveQueries()
    row = {"ws": "w", "db": "d", "sid": 1, "status": "running", "secs": 5.0, "login": "x",
           "start": NOW, "dsid": "abc", "text": "select 1"}
    assert live.update([row], NOW) == []
    assert live.update([dict(row, secs=9.0)], NOW + timedelta(seconds=2)) == []
    done = live.update([], NOW + timedelta(seconds=4))
    assert len(done) == 1 and done[0]["secs"] == 9.0 and done[0]["live"]


def test_merged_history_drops_live_rows_queryinsights_already_has():
    logged = [{"ws": "w", "dsid": "a", "start": NOW}]
    live = [{"ws": "w", "dsid": "a", "start": NOW, "live": True},  # same statement
            {"ws": "w", "dsid": "b", "start": NOW - timedelta(minutes=1), "live": True},  # older than the mark
            {"ws": "w", "dsid": "c", "start": NOW + timedelta(minutes=1), "live": True}]  # not logged yet
    merged = merged_history(logged, live, {"w": NOW})
    assert [r["dsid"] for r in merged] == ["a", "c"]


def test_panels_can_be_hidden():
    app = demo_app(1)
    for panel in PANELS:
        app.cfg.panels[panel] = False
    app.cfg.panels["running"] = True
    text = text_of(app.render(Console(width=200, height=50)))
    assert "Running now" in text
    assert "Active SQL" not in text and "Concurrent runs" not in text


def test_every_theme_renders():
    from fabtop.theme import THEMES

    state = State()
    from fabtop.demo import Demo

    Demo(state, seed=1)
    for name in THEMES:
        assert "Running now" in text_of(frame(state, 160, 45, cfg=Config(theme=name)), 160, 45)


def test_every_theme_renders_in_the_minimal_style():
    from fabtop.demo import Demo
    from fabtop.theme import THEMES

    state = State()
    Demo(state, seed=1)
    for name in THEMES:
        text = text_of(frame(state, 160, 45, cfg=Config(style="minimal", theme=name)), 160, 45)
        assert "RUNNING NOW" in text and "RUNS · 24H" in text
        assert not set("╭╮╰╯│─┌┐└┘") & set(text)  # no borders


def test_minimal_split_view_shows_every_fabric():
    app = demo_app(3, view="split", style="minimal")
    text = text_of(app.render(Console(width=200, height=60)), 200, 60)
    assert all(name in text for name in ("Contoso", "Fabrikam", "Northwind"))


def test_rotation_and_keys():
    app = demo_app(3, rotate_seconds=10)
    assert app.current.name == "Contoso"
    app.handle(keys.TAB)
    assert app.current.name == "Fabrikam"
    app.handle("3")
    assert app.current.name == "Northwind"
    app.last_switch -= 11
    app.tick()
    assert app.current.name == "Contoso"
    app.handle("p")
    app.last_switch -= 11
    app.tick()
    assert app.current.name == "Contoso"  # paused
    assert app.handle("q") is False


def test_split_view_shows_every_fabric():
    app = demo_app(3, view="split")
    text = text_of(app.render(Console(width=200, height=60)), 200, 60)
    assert all(name in text for name in ("Contoso", "Fabrikam", "Northwind"))


def test_menu_changes_settings():
    app = demo_app(2)
    app.handle("m")
    assert app.menu.open
    assert "settings" in text_of(app.render(Console(width=200, height=50)))
    app.handle(keys.RIGHT)  # first item: style
    assert app.cfg.style == "minimal"
    app.handle(keys.DOWN)
    app.handle(keys.RIGHT)  # theme
    assert app.cfg.theme != "default"
    for _ in range(4):
        app.handle(keys.DOWN)  # layout, mouse, then the first panel toggles
    app.handle(keys.ENTER)
    assert app.cfg.panels["graph_sql"] is False
    app.handle(keys.ESC)
    assert not app.menu.open


def test_a_failing_connect_shows_an_error_instead_of_loading_forever():
    import threading

    session = Session("Broken", Config())

    def boom():
        raise ImportError("No module named 'mssql_python'")

    session.connect = boom
    stop = threading.Event()
    session.start(stop)
    for _ in range(100):
        if "setup" in session.state.errors:
            break
        threading.Event().wait(0.01)
    stop.set()
    assert "mssql_python" in session.state.errors["setup"]
    assert not session.state.phase.endswith("…")


def test_history_shows_database_errors_but_not_missing_queryinsights():
    import mssql_python

    from fabtop.collectors import SqlCollector
    from fabtop.model import Workspace

    def run(ws, sql):
        if sql.startswith("select name from sys.databases"):
            return [("ok_db",), ("no_insights",), ("paused",)]
        if "[no_insights]" in sql:
            raise mssql_python.ProgrammingError("Invalid object name 'queryinsights.exec_requests_history'.", "")
        if "[paused]" in sql:
            raise mssql_python.OperationalError("The warehouse is paused.", "")
        return []

    state = State()
    state.workspaces = {"w": Workspace("w", "Sales", sql_server="srv", sql_db="ok_db")}
    collector = SqlCollector(auth=None)
    collector._run = run
    collector.history(state)
    error = state.errors["sql_slow"]
    assert "Sales/paused" in error
    assert "no_insights" not in error


def test_svg_export_embeds_the_font_and_draws_graphs_as_shapes():
    from fabtop import svg
    from fabtop.demo import Demo

    state = State()
    now = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    demo = Demo(state, seed=1, now=now)
    demo.tick_runs(now)
    demo.tick_sql(now)
    demo.tick_history(now)
    console = Console(width=160, height=46)
    image = svg.export(console, frame(state, 160, 46, now=now), 160, 46)
    assert image.count("@font-face") == 2 and "font/woff2;base64," in image
    assert 'stroke-linecap="round"' in image  # braille graph dots
    assert not any(0x2800 <= ord(c) <= 0x28FF for c in image)
