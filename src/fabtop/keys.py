"""Non-blocking keyboard input with arrow keys, on Windows and on Unix terminals."""

from __future__ import annotations

import contextlib
import sys

# names returned for special keys
UP, DOWN, LEFT, RIGHT, ENTER, ESC, TAB, BACKTAB = "up", "down", "left", "right", "enter", "esc", "tab", "backtab"

_WIN_SPECIAL = {"H": UP, "P": DOWN, "K": LEFT, "M": RIGHT}
_ANSI = {"A": UP, "B": DOWN, "D": LEFT, "C": RIGHT, "Z": BACKTAB}


@contextlib.contextmanager
def raw_input():
    """On Unix, read keys one at a time without echo while the screen runs; Windows needs nothing."""
    if sys.platform == "win32" or not sys.stdin.isatty():
        yield
        return
    import termios
    import tty

    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def read_key() -> str | None:
    """The key pressed since the last call, or None. Special keys come back as the names above."""
    if sys.platform == "win32":
        import msvcrt

        if not msvcrt.kbhit():
            return None
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return _WIN_SPECIAL.get(msvcrt.getwch())
        return _plain(ch)

    import select

    def ready() -> bool:
        return bool(select.select([sys.stdin], [], [], 0)[0])

    if not ready():
        return None
    ch = sys.stdin.read(1)
    if ch == "\x1b":
        if not ready():
            return ESC
        if sys.stdin.read(1) in ("[", "O") and ready():
            return _ANSI.get(sys.stdin.read(1))
        return ESC
    return _plain(ch)


def _plain(ch: str) -> str:
    if ch in ("\r", "\n"):
        return ENTER
    if ch == "\x1b":
        return ESC
    if ch == "\t":
        return TAB
    if ch == "\x03":
        raise KeyboardInterrupt
    return ch
