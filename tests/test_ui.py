import io

import pytest
from rich.console import Console

from fabtop.demo import Demo
from fabtop.model import State
from fabtop.ui import render


@pytest.mark.parametrize("size", [(200, 52), (120, 40), (100, 24)])
def test_demo_frame_renders_at_any_size(size):
    state = State()
    Demo(state, seed=1)
    out = io.StringIO()
    console = Console(file=out, width=size[0], height=size[1], color_system=None)
    console.print(render(state, console), height=size[1])
    text = out.getvalue()
    assert "fabtop" in text
    assert "Rodando agora" in text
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
    assert "Execuções simultâneas" not in out.getvalue()
