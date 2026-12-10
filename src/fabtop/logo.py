"""The fabtop logo, drawn in the active theme's colors."""

from __future__ import annotations

from rich.text import Text

from fabtop.graph import gradient
from fabtop.theme import Theme

LOGO = [
    '.o88o.            .o8           .',
    ' 888 `"           "888         .o8',
    'o888oo   .oooo.    888oooo.  .o888oo  .ooooo.  oo.ooooo.',
    " 888    `P  )88b   d88' `88b   888   d88' `88b  888' `88b",
    ' 888     .oP"888   888   888   888   888   888  888   888',
    ' 888    d8(  888   888   888   888 . 888   888  888   888',
    'o888o   `Y888""8o  `Y8bod8P\'   "888" `Y8bod8P\'  888bod8P\'',
    '                                                888',
    '                                               o888o',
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
