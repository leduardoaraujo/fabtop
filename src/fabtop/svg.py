"""Export a frame as an SVG image drawn in JetBrains Mono.

Rich's own SVG export links its font from a CDN, which browsers do not load when the SVG is shown
in an <img> (GitHub, PyPI). This exporter embeds a subset of JetBrains Mono instead, and draws the
characters the font lacks as shapes: braille graph dots as round dots, block bars as rectangles.
JetBrains Mono is licensed under the SIL Open Font License 1.1 (fonts/OFL.txt).
"""

from __future__ import annotations

import base64
from html import escape
from importlib.resources import files

from rich.cells import cell_len
from rich.console import Console, RenderableType
from rich.segment import Segment
from rich.style import Style

FONT_SIZE = 14
CELL_W = FONT_SIZE * 0.6  # JetBrains Mono advance: 600 of 1000 units
LINE_H = FONT_SIZE * 1.32  # ascent 1020 + descent 300: box-drawing lines meet from row to row
BASELINE = LINE_H / 2 + FONT_SIZE * 0.36  # (ascent - descent) / 2 below the row's middle
PAD = 28

# the ranges subset into fonts/*.woff2; anything else is left to the viewer's fallback font
FONT_RANGES = ((0x20, 0x7E), (0xA0, 0xFF), (0x2010, 0x2027), (0x2190, 0x21FF), (0x2500, 0x259F),
               (0x25A0, 0x25FF), (0x2713, 0x2713), (0x2717, 0x2717), (0x26A1, 0x26A1))
BRAILLE = (0x2800, 0x28FF)
LOWER_BLOCKS = {chr(0x2580 + k): k for k in range(1, 9)}  # ▁ (1/8) … █ (8/8)
METER = {"▰": True, "▱": False}  # duration bar cells, filled and empty; not in JetBrains Mono
# braille bit -> (column, row) of the dot
BRAILLE_DOTS = {0x01: (0, 0), 0x02: (0, 1), 0x04: (0, 2), 0x40: (0, 3),
                0x08: (1, 0), 0x10: (1, 1), 0x20: (1, 2), 0x80: (1, 3)}


def _font(weight: str) -> str:
    data = files("fabtop").joinpath(f"fonts/JetBrainsMono-{weight}.woff2").read_bytes()
    return base64.b64encode(data).decode("ascii")


def _font_face(weight: int, name: str) -> str:
    return (f'@font-face{{font-family:"JetBrains Mono";font-weight:{weight};'
            f'src:url(data:font/woff2;base64,{_font(name)}) format("woff2")}}')


def in_font(ch: str) -> bool:
    code = ord(ch)
    return any(lo <= code <= hi for lo, hi in FONT_RANGES)


def _n(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


class _Paint:
    """Resolve a Rich style to fill, background and font attributes."""

    def __init__(self, fg: str, bg: str) -> None:
        self.fg, self.bg = fg, bg
        self.classes: dict[tuple, str] = {}

    def colors(self, style: Style | None) -> tuple[str, str | None]:
        style = style or Style()
        fg = self.fg if style.color is None or style.color.is_default else style.color.get_truecolor().hex
        bg = None if style.bgcolor is None or style.bgcolor.is_default else style.bgcolor.get_truecolor().hex
        if style.reverse:
            fg, bg = bg or self.bg, fg
        return fg, bg

    def text_class(self, style: Style | None, fill: str) -> str:
        style = style or Style()
        key = (fill, bool(style.bold), bool(style.dim), bool(style.italic), bool(style.underline))
        if key not in self.classes:
            self.classes[key] = f"c{len(self.classes)}"
        return self.classes[key]

    def css(self) -> str:
        rules = []
        for (fill, bold, dim, italic, underline), name in self.classes.items():
            parts = [f"fill:{fill}"]
            if bold:
                parts.append("font-weight:700")
            if dim:
                parts.append("opacity:.55")
            if italic:
                parts.append("font-style:italic")
            if underline:
                parts.append("text-decoration:underline")
            rules.append(f".{name}{{{';'.join(parts)}}}")
        return "\n".join(rules)


def lines_to_svg(lines: list[list[Segment]], width: int, *, bg: str = "#0f1117", fg: str = "#c9d1d9",
                 title: str = "fabtop") -> str:
    """Draw rendered lines (as from Console.render_lines) on a rounded card."""
    paint = _Paint(fg, bg)
    texts: list[str] = []
    rects: list[str] = []
    dots: dict[str, list[str]] = {}
    dot = min(CELL_W * 0.34, LINE_H / 4 * 0.72)
    run: list[str] = []  # text of the current run of same-styled, in-font characters
    run_start = 0
    run_key: tuple | None = None

    def flush(top: float) -> None:
        nonlocal run, run_key
        if run and run_key is not None:
            style, fill = run_key
            texts.append(f'<text x="{_n(PAD + run_start * CELL_W)}" y="{_n(top + BASELINE)}" '
                         f'class="{paint.text_class(style, fill)}">{escape("".join(run))}</text>')
        run, run_key = [], None

    for row, line in enumerate(lines):
        top = PAD + row * LINE_H
        col = 0
        for seg in line:
            if seg.control:
                continue
            fill, back = paint.colors(seg.style)
            for ch in seg.text:
                w = cell_len(ch) or 1
                x = PAD + col * CELL_W
                if back and back != bg:
                    rects.append(f'<rect x="{_n(x)}" y="{_n(top)}" width="{_n(w * CELL_W + 0.4)}" '
                                 f'height="{_n(LINE_H + 0.4)}" fill="{back}"/>')
                code = ord(ch)
                shape = ch in LOWER_BLOCKS or ch in METER or BRAILLE[0] <= code <= BRAILLE[1]
                if ch == " " or shape or not in_font(ch) or w != 1:
                    flush(top)
                if ch in LOWER_BLOCKS:
                    h = LINE_H * LOWER_BLOCKS[ch] / 8
                    rects.append(f'<rect x="{_n(x + 0.5)}" y="{_n(top + LINE_H - h)}" width="{_n(CELL_W - 1)}" '
                                 f'height="{_n(h)}" rx="1" fill="{fill}"/>')
                elif ch in METER:
                    h = LINE_H * 0.4
                    look = f'fill="{fill}"' if METER[ch] else f'fill="none" stroke="{fill}" stroke-opacity=".5"'
                    rects.append(f'<rect x="{_n(x + 1)}" y="{_n(top + (LINE_H - h) / 2)}" width="{_n(CELL_W - 2)}" '
                                 f'height="{_n(h)}" rx="1.5" {look}/>')
                elif BRAILLE[0] < code <= BRAILLE[1]:
                    bits = code - BRAILLE[0]
                    for bit, (dx, dy) in BRAILLE_DOTS.items():
                        if bits & bit:
                            cx = x + CELL_W * (0.3 + 0.4 * dx)
                            cy = top + LINE_H * (dy + 0.5) / 4
                            dots.setdefault(fill, []).append(f"M{_n(cx)} {_n(cy)}h0")
                elif ch != " " and not shape:
                    if in_font(ch) and w == 1:
                        if run_key != (seg.style, fill):
                            flush(top)
                            run_start = col
                            run_key = (seg.style, fill)
                        run.append(ch)
                    else:  # fallback glyph or a wide character: place it alone so the grid holds
                        texts.append(f'<text x="{_n(x)}" y="{_n(top + BASELINE)}" '
                                     f'class="{paint.text_class(seg.style, fill)}">{escape(ch)}</text>')
                col += w
        flush(top)

    w = PAD * 2 + width * CELL_W
    h = PAD * 2 + len(lines) * LINE_H
    dot_paths = "\n".join(f'<path d="{"".join(d)}" stroke="{color}" stroke-width="{_n(dot)}" '
                          f'stroke-linecap="round" fill="none"/>' for color, d in dots.items())
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{_n(w)}" height="{_n(h)}" \
viewBox="0 0 {_n(w)} {_n(h)}" role="img" aria-label="{escape(title)}">
<style>
{_font_face(400, "Regular")}
{_font_face(700, "Bold")}
text{{font-family:"JetBrains Mono",ui-monospace,Menlo,Consolas,monospace;font-size:{FONT_SIZE}px;white-space:pre}}
{paint.css()}
</style>
<rect width="{_n(w)}" height="{_n(h)}" rx="12" fill="{bg}"/>
{"".join(rects)}
{dot_paths}
{chr(10).join(texts)}
</svg>
"""


def export(console: Console, renderable: RenderableType, width: int, height: int, **kwargs) -> str:
    """Render at width x height cells and draw it as SVG."""
    lines = console.render_lines(renderable, console.options.update_dimensions(width, height), pad=True)
    return lines_to_svg(lines, width, **kwargs)
