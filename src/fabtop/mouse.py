"""What a click points at, and the scroll and selection state of the tables.

Clickable parts of the screen carry Rich style meta, the way btop maps a click to a key:
  {"key": "m"}                        a button: the click replays that key
  {"area": "runs", "sid": 0}          a table: the wheel scrolls it
  {"row": "runs", "index": 7, ...}    one row of a table: a click selects it, a second click opens it
  {"item": 3}                         a menu item
  {"menu": 1} / {"detail": 1}         inside the menu or the detail box
A click renders the last screen again and reads the meta of the cell under the pointer.
"""

from __future__ import annotations

from rich.console import Console, RenderableType
from rich.style import Style

from fabtop import keys
from fabtop.model import State

WHEEL_ROWS = 3  # rows moved by one notch of the wheel


def tag(**meta) -> Style:
    """A style that only marks its text as clickable."""
    return Style(meta=meta)


def meta_at(console: Console, screen: RenderableType, width: int, height: int, x: int, y: int) -> dict:
    """The meta of the cell at column x, row y once `screen` is drawn at width x height."""
    if not (0 <= y < height and 0 <= x < width):
        return {}
    lines = console.render_lines(screen, console.options.update_dimensions(width, height))
    if y >= len(lines):
        return {}
    col = 0
    for segment in lines[y]:
        size = segment.cell_length
        if col <= x < col + size:
            return dict(segment.style.meta) if segment.style and segment.style.meta else {}
        col += size
    return {}


def window(state: State, table: str, rows: list[dict], limit: int) -> tuple[int, list[dict]]:
    """The rows of one table that fit in `limit` lines, from its scroll position, and the first one's index."""
    limit = max(1, limit)
    start = max(0, min(state.scroll.get(table, 0), len(rows) - limit))
    state.tables[table] = (rows, limit)
    return start, rows[start:start + limit]


def position(total: int, start: int, limit: int) -> str:
    """'+12 more' at the top of a long table, '21-40 of 52' once it is scrolled."""
    if total <= limit:
        return ""
    if start == 0:
        return f"+{total - limit} more"
    return f"{start + 1}-{min(total, start + limit)} of {total}"


def scroll(state: State, table: str, delta: int) -> None:
    rows, limit = state.tables.get(table, ([], 1))
    state.scroll[table] = max(0, min(state.scroll.get(table, 0) + delta, len(rows) - limit))


def footer_keys(multi: bool, mode: str = "") -> list[tuple[str, str, str | None]]:
    """(label, description, key it sends) for the footer; mode is "", "menu" or "detail"."""
    if mode == "menu":
        return [("↑↓", "move", None), ("←→", "change", None), ("enter", "toggle", keys.ENTER),
                ("esc", "close", keys.ESC)]
    if mode == "detail":
        return [("esc", "close", keys.ESC), ("↑↓", "previous / next row", None)]
    out = [("q", "quit", "q"), ("m", "menu", "m"), ("l", "recent/slowest", "l"), ("g", "graphs", "g")]
    if multi:
        out += [("tab", "next fabric", keys.TAB), ("p", "pause", "p"), ("v", "rotate/split", "v")]
    return out
