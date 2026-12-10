"""btop-style graphs drawn with Unicode Braille and block characters, as Rich renderables.

Braille cells hold a 2x4 dot grid, so a graph `w` characters wide and `h` rows tall
plots 2*w samples with 4*h levels of height.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from rich.console import Console, ConsoleOptions, RenderResult
from rich.segment import Segment
from rich.style import Style

# bit of each dot in a Braille cell, indexed [row][column]; row 0 is the top
BRAILLE_DOTS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))
BRAILLE_BLANK = 0x2800
BLOCKS = " ▁▂▃▄▅▆▇█"  # eighths, for bar charts

GREEN_RED = ("#4ec95a", "#c8d33b", "#f0a830", "#ee4b4b")
CYAN_MAGENTA = ("#3fb6d6", "#5f8af0", "#a46cf0", "#e05fd0")


def braille_area(values: Sequence[float], rows: int, vmax: float) -> list[str]:
    """Filled area graph, one string per row (top row first)."""
    levels = rows * 4
    heights = []
    for v in values:
        h = round(min(max(v, 0.0), vmax) / vmax * levels) if vmax > 0 else 0
        heights.append(max(h, 1) if v > 0 else h)  # any non-zero value shows at least one dot
    lines = []
    for cy in range(rows):
        cells = []
        for cx in range((len(values) + 1) // 2):
            code = 0
            for col in (0, 1):
                i = cx * 2 + col
                if i >= len(heights):
                    continue
                for r in range(4):
                    if cy * 4 + r >= levels - heights[i]:
                        code |= BRAILLE_DOTS[r][col]
            cells.append(chr(BRAILLE_BLANK + code))
        lines.append("".join(cells))
    return lines


def bar(value: float, vmax: float, rows: int) -> list[str]:
    """One vertical bar as `rows` characters, top first, using eighth blocks."""
    eighths = round(min(value, vmax) / vmax * rows * 8) if vmax > 0 else 0
    if value > 0:
        eighths = max(eighths, 1)
    out = []
    for cy in range(rows):
        below = (rows - 1 - cy) * 8  # eighths filled by the cells under this one
        out.append(BLOCKS[max(0, min(8, eighths - below))])
    return out


def nice_max(v: float) -> float:
    """Round an axis maximum up to 1, 2 or 5 times a power of ten."""
    if v <= 0:
        return 1.0
    mag = 1.0
    while mag * 10 <= v:
        mag *= 10
    for m in (1, 2, 5, 10):
        if v <= m * mag:
            return m * mag
    return 10 * mag


def gradient(colors: Sequence[str], n: int) -> list[str]:
    """n colors evenly interpolated along the given hex stops."""
    if n <= 1:
        return [colors[-1]] * max(n, 0)
    rgb = [tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in colors]
    out = []
    for k in range(n):
        pos = k / (n - 1) * (len(rgb) - 1)
        i = min(int(pos), len(rgb) - 2)
        t = pos - i
        mixed = (round(a + (b - a) * t) for a, b in zip(rgb[i], rgb[i + 1], strict=True))
        out.append("#" + "".join(f"{c:02x}" for c in mixed))
    return out


def axis(width: int, marks: Sequence[tuple[float, str]]) -> str:
    """A label line: each mark is (position 0..1 across the width, text)."""
    line = [" "] * width
    for pos, text in marks:
        if pos <= 0:
            start = 0
        elif pos >= 1:
            start = width - len(text)
        else:
            start = round(pos * (width - 1)) - len(text) // 2
        start = max(0, min(width - len(text), start))
        for i, ch in enumerate(text):
            line[start + i] = ch
    return "".join(line)


def fmt_num(v: float) -> str:
    if v >= 10_000:
        return f"{v / 1000:.0f}k"
    if v >= 1000:
        return f"{v / 1000:.1f}k"
    return f"{v:.0f}"


def span_label(minutes: float) -> str:
    if minutes >= 120:
        return f"-{minutes / 60:.0f}h"
    if minutes >= 60:
        return f"-{int(minutes // 60)}h{int(minutes % 60):02d}"
    return f"-{minutes:.0f}m"


class AreaGraph:
    """Braille area graph that fills whatever box Rich gives it.

    `series(n)` returns the n most recent samples, oldest first, one per `step_minutes`.
    """

    def __init__(self, series: Callable[[int], Sequence[float]], colors: Sequence[str] = GREEN_RED,
                 step_minutes: float = 1.0, min_max: float = 1.0, label_color: str | None = None) -> None:
        self.series = series
        self.label_style = Style(color=label_color) if label_color else Style(dim=True)
        self.colors = colors
        self.step_minutes = step_minutes
        self.min_max = min_max

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        height = options.height or 8
        rows = max(1, height - 1)  # last line is the time axis
        values = list(self.series(max(2, (options.max_width - 6) * 2)))
        vmax = nice_max(max([self.min_max, *values]))
        label_w = max(len(fmt_num(vmax)), 1) + 1
        plot_w = max(1, options.max_width - label_w)
        values = values[-plot_w * 2:]
        values = [0.0] * (plot_w * 2 - len(values)) + values  # pad on the left when short
        lines = braille_area(values, rows, vmax)
        colors = gradient(self.colors, rows)
        dim = self.label_style
        for i, line in enumerate(lines):
            label = fmt_num(vmax) if i == 0 else ("0" if i == rows - 1 else "")
            yield Segment(label.rjust(label_w - 1) + " ", dim)
            yield Segment(line, Style(color=colors[rows - 1 - i]))
            yield Segment.line()
        total = plot_w * 2 * self.step_minutes
        marks = [(0, span_label(total)), (0.5, span_label(total / 2)), (1, "now")]
        yield Segment(" " * label_w + axis(plot_w, marks), dim)
        yield Segment.line()


class PairBarChart:
    """Two bars per bucket side by side (e.g. succeeded / failed), with a label axis."""

    def __init__(self, series: Callable[[int], Sequence[tuple[float, float]]],
                 labels: Callable[[int], Sequence[str]],
                 colors: tuple[str, str] = ("#4ec95a", "#ee4b4b"), max_buckets: int = 24,
                 label_color: str | None = None) -> None:
        self.series = series
        self.label_style = Style(color=label_color) if label_color else Style(dim=True)
        self.labels = labels
        self.colors = colors
        self.max_buckets = max_buckets

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        height = options.height or 8
        rows = max(1, height - 1)
        label_w = 4
        n = max(1, min(self.max_buckets, (options.max_width - label_w) // 3))
        pairs = list(self.series(n))[-n:]
        vmax = nice_max(max([1.0, *(v for pair in pairs for v in pair)]))
        columns = [(bar(a, vmax, rows), bar(b, vmax, rows)) for a, b in pairs]
        dim = self.label_style
        styles = (Style(color=self.colors[0]), Style(color=self.colors[1]))
        for cy in range(rows):
            label = fmt_num(vmax) if cy == 0 else ("0" if cy == rows - 1 else "")
            yield Segment(label.rjust(label_w - 1) + " ", dim)
            for left, right in columns:
                yield Segment(left[cy], styles[0])
                yield Segment(right[cy], styles[1])
                yield Segment(" ")
            yield Segment.line()
        names = list(self.labels(n))[-n:]
        yield Segment(" " * label_w + "".join(name[:3].ljust(3) for name in names), dim)
        yield Segment.line()
