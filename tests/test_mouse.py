import io

import pytest
from rich.console import Console

from fabtop import keys
from fabtop.app import App, Session
from fabtop.config import Config
from fabtop.keys import Mouse, parse

W, H = 200, 50


def test_parse_reads_keys_arrows_and_sgr_mouse_reports():
    events = parse("q\x1b[A\x1b[<0;10;5M\x1b[<0;10;5m\x1b[<64;3;3M\x1b[<65;3;3M\x1b[<32;1;1Mm\x1b")
    assert events == ["q", keys.UP, Mouse(9, 4, "left", True), Mouse(9, 4, "left", False),
                      Mouse(2, 2, "wheel_up", True), Mouse(2, 2, "wheel_down", True), "m", keys.ESC]


def test_parse_keeps_windows_arrows_without_vt_input():
    assert parse("\xe0H\xe0P") == [keys.UP, keys.DOWN]


def demo(style="classic", n=1, **cfg):
    config = Config(style=style, **cfg)
    sessions = [Session(name, config, demo_seed=i) for i, name in enumerate(["Contoso", "Fabrikam"][:n])]
    for s in sessions:
        s.connect()
    return App(sessions, config, save=lambda: None), Console(width=W, height=H, file=io.StringIO())


def lines(app, console):
    out = io.StringIO()
    Console(file=out, width=W, height=H, color_system=None).print(app.render(console), height=H)
    return out.getvalue().splitlines()


def where(app, console, text, nth=0):
    hits = [(line.find(text), y) for y, line in enumerate(lines(app, console)) if text in line]
    return hits[nth]


def spot(app, console, **meta):
    """The first cell whose click meta has these values."""
    screen = app.render(console)
    for y, line in enumerate(console.render_lines(screen, console.options.update_dimensions(W, H))):
        x = 0
        for segment in line:
            found = segment.style.meta if segment.style and segment.style.meta else {}
            if all(found.get(k) == v for k, v in meta.items()):
                return x, y
            x += segment.cell_length
    raise AssertionError(f"nothing on screen with {meta}")


def click(app, console, x, y, button="left"):
    app.render(console)
    return app.click(Mouse(x, y, button, True), console)


@pytest.mark.parametrize("style", ["classic", "minimal"])
def test_click_selects_a_row_and_a_second_click_opens_it(style):
    app, console = demo(style)
    state = app.current.state
    x, y = spot(app, console, row="runs", index=0)
    row = state.tables["runs"][0][0]
    click(app, console, x, y)
    assert state.selected and state.selected[0] == "runs"
    click(app, console, x, y)
    assert state.detail == ("runs", row)
    assert any("esc or click to close" in line for line in lines(app, console))
    app.handle(keys.DOWN)
    assert state.detail[1] is state.tables["runs"][0][1]
    click(app, console, 0, H // 2)  # any click closes the detail box
    assert state.detail is None and state.selected
    app.handle(keys.ESC)
    assert state.selected is None


@pytest.mark.parametrize("style", ["classic", "minimal"])
def test_the_wheel_scrolls_the_table_under_it(style):
    app, console = demo(style)
    state = app.current.state
    x, y = spot(app, console, row="runs", index=0)
    rows, limit = state.tables["runs"]
    assert len(rows) > limit
    click(app, console, x, y, "wheel_down")
    assert state.scroll["runs"] == 3
    assert f"4-{3 + limit} of {len(rows)}" in "".join(lines(app, console))
    for _ in range(100):
        click(app, console, x, y, "wheel_down")
    assert state.scroll["runs"] == len(rows) - limit
    click(app, console, x, y, "wheel_up")
    assert state.scroll["runs"] == len(rows) - limit - 3


@pytest.mark.parametrize("style", ["classic", "minimal"])
def test_footer_keys_and_menu_items_are_buttons(style):
    app, console = demo(style)
    x, y = where(app, console, " m " if style == "classic" else "m menu")
    click(app, console, x + (1 if style == "classic" else 0), y)
    assert app.menu.open
    x, y = where(app, console, "Mouse")
    click(app, console, x, y)
    assert app.cfg.mouse is False
    click(app, console, 0, 0)  # outside the menu
    assert not app.menu.open
    x, y = where(app, console, " q " if style == "classic" else "q quit")
    assert click(app, console, x + (1 if style == "classic" else 0), y) is False


def test_clicks_reach_the_right_fabric_in_split_view_and_tabs_switch():
    app, console = demo("classic", 2, view="split")
    other = app.sessions[1].state
    click(app, console, *spot(app, console, row="runs", index=0, sid=1))
    assert other.selected and app.sessions[0].state.selected is None
    app.cfg.view = "rotate"
    x, y = where(app, console, " 2 Fabrikam ")
    click(app, console, x + 2, y)
    assert app.current.name == "Fabrikam"
