import io

import pytest
from rich.console import Console

from fabtop.config import Config
from fabtop.demo import Demo
from fabtop.minimal import bars, columns, resample
from fabtop.model import State
from fabtop.theme import DEFAULT
from fabtop.ui import frame, render


@pytest.mark.parametrize("size", [(200, 52), (120, 40), (100, 24)])
def test_demo_frame_renders_at_any_size(size):
    state = State()
    Demo(state, seed=1)
    out = io.StringIO()
    console = Console(file=out, width=size[0], height=size[1], color_system=None)
    console.print(render(state, console), height=size[1])
    text = out.getvalue()
    assert "fabtop" in text
    assert "Running now" in text
    assert len(text.splitlines()) == size[1]


def test_split_evenly_adds_up():
    from fabtop.ui import split_evenly

    sizes = split_evenly(27, {"a": 2, "b": 2, "c": 3, "d": 2})
    assert sum(sizes.values()) == 27
    assert sizes["c"] >= sizes["a"]


def test_every_table_shows_rows_on_a_small_terminal():
    state = State()
    Demo(state, seed=1)
    out = io.StringIO()
    console = Console(file=out, width=120, height=40, color_system=None)
    console.print(render(state, console), height=40)
    text = out.getvalue()
    assert "InProgress" in text  # a running job row, not only the header
    assert "Succeeded" in text or "Completed" in text


def test_graph_row_hidden_on_short_terminals_and_by_toggle():
    state = State()
    Demo(state, seed=1)
    out = io.StringIO()
    console = Console(file=out, width=200, height=52, color_system=None)
    state.show_graphs = False
    console.print(render(state, console), height=52)
    assert "Concurrent runs" not in out.getvalue()


@pytest.mark.parametrize("size", [(200, 52), (160, 44), (120, 40), (100, 24), (80, 16)])
@pytest.mark.parametrize("graphs", [True, False])
def test_minimal_frame_fills_the_screen_at_any_size(size, graphs):
    state = State()
    Demo(state, seed=1)
    state.show_graphs = graphs
    out = io.StringIO()
    console = Console(file=out, width=size[0], height=size[1], color_system=None)
    console.print(frame(state, *size, cfg=Config(style="minimal")), height=size[1])
    text = out.getvalue()
    assert "fabtop" in text and "RUNNING NOW" in text
    assert ("runs · 3h" in text) == (graphs and size[1] >= 40)
    assert len(text.splitlines()) == size[1]


def test_resample_keeps_the_peak_of_each_slice():
    assert resample([0, 9, 0, 0, 1, 0], 3) == [9, 0, 1]
    assert resample([], 2) == [0.0, 0.0]


def test_few_values_get_one_spaced_bar_each():
    assert columns([1.0, 2.0], 6) == [1.0, 1.0, None, 2.0, 2.0, None]


def test_bars_mark_flagged_columns_and_show_a_baseline():
    top, bottom = bars([0.0, 4.0], 2, DEFAULT, flags=[False, True])
    assert bottom.plain == "▁█" and top.plain == " █"
    assert DEFAULT.fail in str(bottom.spans[-1].style)
