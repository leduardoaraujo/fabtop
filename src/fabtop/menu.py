"""The settings menu (key m): style, theme, layout, panels, profiles view and refresh rates.

Every change applies at once and is saved to the config file.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rich import box
from rich.align import Align
from rich.console import Group
from rich.panel import Panel
from rich.style import Style
from rich.table import Table
from rich.text import Text

from fabtop import keys
from fabtop.config import JOBS_POLL_CHOICES, LAYOUTS, PANELS, ROTATE_CHOICES, SQL_POLL_CHOICES, STYLES, VIEWS, Config
from fabtop.logo import HEIGHT as LOGO_HEIGHT
from fabtop.logo import logo
from fabtop.mouse import tag
from fabtop.theme import THEMES, Theme


@dataclass
class Item:
    label: str
    value: Callable[[], str]
    step: Callable[[int], None] | None = None  # -1 or +1, from the arrow keys and enter
    section: bool = False


def cycle(options, current, delta: int):
    options = list(options)
    i = options.index(current) if current in options else 0
    return options[(i + delta) % len(options)]


class Menu:
    def __init__(self, cfg: Config, on_change: Callable[[], None], profiles: Callable[[], list[str]],
                 jump: Callable[[int], None]) -> None:
        self.cfg = cfg
        self.on_change = on_change
        self.profiles = profiles
        self.jump = jump
        self.open = False
        self.cursor = 0

    def items(self) -> list[Item]:
        cfg = self.cfg

        def setter(attr: str, options) -> Callable[[int], None]:
            return lambda d: setattr(cfg, attr, cycle(options, getattr(cfg, attr), d))

        def toggle(panel: str) -> Callable[[int], None]:
            return lambda _d: cfg.panels.__setitem__(panel, not cfg.shown(panel))

        out = [
            Item("Appearance", str, section=True),
            Item("Style", lambda: cfg.style, setter("style", STYLES)),
            Item("Theme", lambda: cfg.theme, setter("theme", THEMES)),
            Item("Layout", lambda: cfg.layout, setter("layout", LAYOUTS)),
            Item("Mouse", lambda: "on" if cfg.mouse else "off", lambda _d: setattr(cfg, "mouse", not cfg.mouse)),
            Item("Panels", str, section=True),
        ]
        out += [Item(label, lambda p=key: "on" if cfg.shown(p) else "off", toggle(key))
                for key, label in PANELS.items()]
        out += [
            Item("Refresh", str, section=True),
            Item("Active SQL sample", lambda: f"{cfg.sql_poll_seconds}s", setter("sql_poll_seconds", SQL_POLL_CHOICES)),
            Item("Jobs refresh", lambda: f"{cfg.jobs_poll_seconds}s", setter("jobs_poll_seconds", JOBS_POLL_CHOICES)),
        ]
        names = self.profiles()
        if len(names) > 1:
            out += [
                Item("Fabrics", str, section=True),
                Item("Several fabrics", lambda: cfg.view, setter("view", VIEWS)),
                Item("Rotate every", lambda: f"{cfg.rotate_seconds}s", setter("rotate_seconds", ROTATE_CHOICES)),
            ]
            out += [Item(f"Show {name}", lambda: "enter", lambda _d, i=i: self.jump(i)) for i, name in enumerate(names)]
        return out

    def selectable(self) -> list[int]:
        return [i for i, it in enumerate(self.items()) if not it.section]

    def show(self) -> None:
        self.open = True
        sel = self.selectable()
        if self.cursor not in sel:
            self.cursor = sel[0]

    def handle(self, key: str) -> None:
        sel = self.selectable()
        pos = sel.index(self.cursor) if self.cursor in sel else 0
        if key in (keys.ESC, "m", "q"):
            self.open = False
        elif key in (keys.UP, "k", keys.BACKTAB):
            self.cursor = sel[(pos - 1) % len(sel)]
        elif key in (keys.DOWN, "j", keys.TAB):
            self.cursor = sel[(pos + 1) % len(sel)]
        elif key in (keys.LEFT, "h", keys.RIGHT, "l", keys.ENTER, " "):
            item = self.items()[self.cursor]
            if item.step:
                item.step(-1 if key in (keys.LEFT, "h") else 1)
                self.on_change()

    def click(self, index: int) -> None:
        """A click on an item: select it and change it, like enter."""
        if 0 <= index < len(self.items()) and not self.items()[index].section:
            self.cursor = index
            self.handle(keys.ENTER)

    def render(self, theme: Theme, max_height: int) -> Panel:
        items = self.items()
        t = Table.grid(padding=(0, 2))
        t.add_column(min_width=30)
        t.add_column(min_width=16, justify="right")
        rows = []
        for i, it in enumerate(items):
            if it.section:
                rows.append((Text(it.label.upper(), style=f"bold {theme.accent}"), Text(""), None))
                continue
            clickable = tag(item=i)
            value = it.value()
            arrows = value not in ("on", "off", "enter")
            shown = f"◂ {value} ▸" if arrows else value
            style = theme.ok if value == "on" else theme.muted if value == "off" else theme.text
            if i == self.cursor:
                rows.append((Text("▸ " + it.label), Text(shown), Style.parse(theme.badge(theme.accent)) + clickable))
            else:
                rows.append((Text("  " + it.label, style=theme.text), Text(shown, style=style), clickable))
        # the logo always shows unless the terminal is very short; the list scrolls instead
        with_logo = max_height - 6 >= LOGO_HEIGHT + 1 + 5
        room = max(3, max_height - 6 - (LOGO_HEIGHT + 1 if with_logo else 0))
        start = max(0, min(self.cursor - room // 2, len(rows) - room))
        for label, cell, row_style in rows[start:start + room]:
            t.add_row(label, cell, style=row_style)
        hint = Text(" saved in ~/.fabtop · more fabrics: fabtop profile add ", style=theme.muted)
        body = Group(Align.center(logo(theme)), Text(""), Align.center(t)) if with_logo else Align.center(t)
        return Panel(body, title=Text(" settings ", style=f"bold {theme.accent}"), subtitle=hint,
                     border_style=theme.accent, box=box.ROUNDED, padding=(1, 3), width=72, style=tag(menu=1))
