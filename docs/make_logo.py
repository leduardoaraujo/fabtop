"""Regenerate docs/logo.svg: python docs/make_logo.py"""

from pathlib import Path

from rich.console import Console

from fabtop import svg
from fabtop.logo import HEIGHT, WIDTH, logo
from fabtop.theme import get

console = Console(width=WIDTH, height=HEIGHT)
image = svg.export(console, logo(get("default")), WIDTH, HEIGHT, title="fabtop")
Path(__file__).with_name("logo.svg").write_text(image, encoding="utf-8")
