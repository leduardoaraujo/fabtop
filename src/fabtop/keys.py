"""Non-blocking keyboard and mouse input, on Windows and on Unix terminals.

Keys come back as one-character strings, or as the names below for special keys. Mouse
clicks and the wheel come back as Mouse events: the terminal reports them as SGR escape
sequences (ESC [ < button ; x ; y M) once mouse reporting is on (Terminal.mouse).
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass

# names returned for special keys
UP, DOWN, LEFT, RIGHT, ENTER, ESC, TAB, BACKTAB = "up", "down", "left", "right", "enter", "esc", "tab", "backtab"

_WIN_SPECIAL = {"H": UP, "P": DOWN, "K": LEFT, "M": RIGHT}
_ANSI = {"A": UP, "B": DOWN, "D": LEFT, "C": RIGHT, "Z": BACKTAB}
_SEQUENCE = re.compile(r"\x1b[\[O](<\d+;\d+;\d+[Mm]|[\d;]*[A-Za-z~])")

MOUSE_ON = "\x1b[?1000h\x1b[?1006h"  # report presses, releases and the wheel, in SGR format
MOUSE_OFF = "\x1b[?1006l\x1b[?1000l"

# Windows console modes
_ENABLE_QUICK_EDIT = 0x40
_ENABLE_EXTENDED_FLAGS = 0x80
_ENABLE_VT_INPUT = 0x200


@dataclass(frozen=True)
class Mouse:
    x: int  # column, from 0
    y: int  # row, from 0
    button: str  # left, middle, right, wheel_up or wheel_down
    press: bool  # False for a release


def parse_sgr(body: str, final: str) -> Mouse | None:
    """A mouse event from the inside of an SGR report: 'b;x;y' and M (press) or m (release)."""
    code, x, y = (int(v) for v in body.split(";"))
    if code & 32:  # movement with a button held
        return None
    if code & 64:
        button = "wheel_down" if code & 1 else "wheel_up"
    else:
        button = {0: "left", 1: "middle", 2: "right"}.get(code & 3)
    if button is None:
        return None
    return Mouse(x - 1, y - 1, button, final == "M")


def parse(text: str) -> list[str | Mouse]:
    """Keys and mouse events in a chunk of terminal input."""
    out: list[str | Mouse] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in ("\x00", "\xe0") and i + 1 < len(text):  # Windows arrow keys without VT input
            name = _WIN_SPECIAL.get(text[i + 1])
            if name:
                out.append(name)
            i += 2
            continue
        if ch == "\x1b":
            m = _SEQUENCE.match(text, i)
            if m is None:
                out.append(ESC)
                i += 1
                continue
            seq = m.group(1)
            if seq.startswith("<"):
                event = parse_sgr(seq[1:-1], seq[-1])
                if event:
                    out.append(event)
            elif seq[-1] in _ANSI and seq[:-1] in ("", "1"):
                out.append(_ANSI[seq[-1]])
            i = m.end()
            continue
        out.append(_plain(ch))
        i += 1
    return out


class Terminal:
    """Raw input while the screen runs: no echo and no line buffering, plus mouse reporting on demand.

    On Windows the console is switched to VT input, so keys and mouse arrive as the same escape
    sequences as on Unix, and Quick Edit is turned off while the mouse is on (a click would
    otherwise select text and freeze the screen).
    """

    def __init__(self, out=None) -> None:
        self.out = out or sys.stdout
        self.mouse_on = False
        self._restore = None
        self._handle = None
        self._mode = 0

    def __enter__(self) -> Terminal:
        if not sys.stdin.isatty():
            return self
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-10)
            mode = wintypes.DWORD()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                self._handle, self._mode = handle, mode.value
                self._set_console(self._mode | _ENABLE_VT_INPUT)
                self._restore = lambda: kernel32.SetConsoleMode(handle, self._mode)
        else:
            import termios
            import tty

            fd = sys.stdin.fileno()
            saved = termios.tcgetattr(fd)
            tty.setcbreak(fd)
            self._restore = lambda: termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        return self

    def __exit__(self, *exc) -> None:
        self.mouse(False)
        if self._restore:
            self._restore()

    def _set_console(self, mode: int) -> None:
        import ctypes

        ctypes.windll.kernel32.SetConsoleMode(self._handle, mode)

    def mouse(self, on: bool) -> None:
        """Turn mouse reporting on or off."""
        if on == self.mouse_on or not sys.stdin.isatty():
            return
        self.mouse_on = on
        if self._handle is not None:
            mode = self._mode | _ENABLE_VT_INPUT
            if on:
                mode = (mode | _ENABLE_EXTENDED_FLAGS) & ~_ENABLE_QUICK_EDIT
            self._set_console(mode)
        self.out.write(MOUSE_ON if on else MOUSE_OFF)
        self.out.flush()

    def read(self) -> list[str | Mouse]:
        """Everything typed or clicked since the last call."""
        return parse(_read_available())


def _read_available() -> str:
    if sys.platform == "win32":
        import msvcrt

        chars = []
        while msvcrt.kbhit():
            chars.append(msvcrt.getwch())
        return "".join(chars)

    import select

    fd = sys.stdin.fileno()
    data = b""
    while select.select([fd], [], [], 0)[0]:
        chunk = os.read(fd, 1024)
        if not chunk:
            break
        data += chunk
    return data.decode("utf-8", errors="replace")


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
