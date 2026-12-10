"""The fabtop logo, drawn in the active theme's colors."""

from __future__ import annotations

from rich.text import Text

from fabtop.graph import gradient
from fabtop.theme import Theme

LOGO = [
    '.8888b          dP         dP',
    '88   "          88         88',
    '88aaa  .d8888b. 88d888b. d8888P .d8888b. 88d888b.',
    "88     88'  `88 88'  `88   88   88'  `88 88'  `88",
    '88     88.  .88 88.  .88   88   88.  .88 88.  .88',
    "dP     `88888P8 88Y8888'   dP   `88888P' 88Y888P'",
    '                                         88',
    '                                         dP',
]
WIDTH = max(len(line) for line in LOGO)
HEIGHT = len(LOGO)


def logo(theme: Theme | None = None) -> Text:
    """The logo as Rich text, one color per line from the theme's SQL graph gradient."""
    if theme is None:
        return Text("\n".join(LOGO))
    colors = gradient(theme.graph_sql, HEIGHT)
    out = Text()
    for i, (line, color) in enumerate(zip(LOGO, colors, strict=True)):
        out.append(line.ljust(WIDTH), style=f"bold {color}")
        if i < HEIGHT - 1:
            out.append("\n")
    return out
