"""Running fabtop: one session per Fabric being watched, rotation between them, keys and the menu."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

from rich.console import Console
from rich.layout import Layout
from rich.text import Text

from fabtop import keys
from fabtop import theme as themes
from fabtop.config import VIEWS, Config, Profile
from fabtop.menu import Menu, cycle
from fabtop.model import State, short_err
from fabtop.ui import footer, frame, split_evenly

SIDE_BY_SIDE_MIN_WIDTH = 200  # two fabrics side by side from this width; otherwise one above the other


def loop(name: str, every, fn, state: State, stop: threading.Event) -> None:
    """Call fn every `every` seconds until stopped; errors go to the header instead of crashing."""
    from fabtop.fabric import RateLimited

    while not stop.is_set():
        wait = every() if callable(every) else every
        try:
            fn()
        except RateLimited as e:
            state.put(name, None, f"rate limited, retry in {e.retry_after:.0f}s")
            wait = max(wait, e.retry_after)
        except Exception as e:  # noqa: BLE001 - keep the screen alive, show the error
            state.put(name, None, short_err(e))
        stop.wait(wait)


class Session:
    """One Fabric: an account and filters, its State and its collectors."""

    def __init__(self, name: str, cfg: Config, profile: Profile | None = None, workspaces: list[str] | None = None,
                 auth=None, demo_seed: int | None = None) -> None:
        self.name = name
        self.cfg = cfg
        self.profile = profile
        self.workspaces = list(workspaces or (profile.workspaces if profile else []))
        self.auth = auth
        self.demo_seed = demo_seed
        self.state = State()
        if demo_seed is None:
            self.state.phase = "connecting…"  # loading screen from the first frame, not an empty dashboard
        self.tasks: dict = {}

    def connect(self) -> bool:
        """Sign in and find the workspaces. Errors are shown in this session's header."""
        state = self.state
        if self.demo_seed is not None:
            from fabtop.demo import Demo

            self.tasks = Demo(state, seed=self.demo_seed, tenant=self.name).tasks()
            return True

        from fabtop import collectors
        from fabtop.fabric import Fabric, NotSignedIn, sign_in

        account = self.profile.account if self.profile else None
        try:
            if self.auth is None:
                state.phase = "signing in…"
                self.auth = sign_in(account, self.profile.tenant if self.profile else None)
            state.user = self.auth.user()
            state.phase = "reading workspaces…"
            fab = Fabric(self.auth)
            collectors.discover(fab, state, self.workspaces, self.profile.capacities if self.profile else None)
        except NotSignedIn:
            hint = f"fabtop login --account {account}" if account else "fabtop login"
            state.put("auth", None, f"not signed in: run {hint}")
            state.phase = "not signed in"
            return False
        except Exception as e:  # noqa: BLE001
            state.put("setup", None, short_err(e))
            state.phase = "could not connect"
            return False
        if not state.workspaces:
            state.put("setup", None, "no workspace found on a Fabric (F SKU) capacity")
        state.phase = ""
        self.tasks = collectors.tasks(self.auth, fab, state, self.cfg)
        return True

    def start(self, stop: threading.Event) -> None:
        def run() -> None:
            try:
                connected = self.connect()
            except Exception as e:  # noqa: BLE001 - e.g. a missing dependency; show it instead of loading forever
                self.state.put("setup", None, short_err(e))
                self.state.phase = "could not start"
                return
            if not connected:
                return
            for name, (every, fn) in self.tasks.items():
                first_wait = every if name == "items" else 0
                threading.Thread(target=lambda n=name, e=every, f=fn, w=first_wait: (stop.wait(w),
                                 loop(n, e, f, self.state, stop)), daemon=True).start()

        threading.Thread(target=run, daemon=True).start()


class App:
    def __init__(self, sessions: list[Session], cfg: Config, save=None) -> None:
        self.sessions = sessions
        self.cfg = cfg
        self.save = save or cfg.save
        self.active = 0
        self.paused = False
        self.last_switch = time.monotonic()
        self.menu = Menu(cfg, self.save, lambda: [s.name for s in self.sessions], self.show)

    @property
    def current(self) -> Session:
        return self.sessions[self.active]

    @property
    def multi(self) -> bool:
        return len(self.sessions) > 1

    def show(self, index: int) -> None:
        self.active = index % len(self.sessions)
        self.last_switch = time.monotonic()

    def tick(self) -> None:
        if self.multi and self.cfg.view == "rotate" and not self.paused and not self.menu.open \
                and time.monotonic() - self.last_switch >= self.cfg.rotate_seconds:
            self.show(self.active + 1)

    def handle(self, key: str) -> bool:
        """Apply one key. Returns False when fabtop should quit."""
        if self.menu.open:
            self.menu.handle(key)
            return True
        k = key.lower() if len(key) == 1 else key
        if k == "q":
            return False
        if k == "m":
            self.menu.show()
        elif k == "l":
            for s in self.sessions:
                s.state.hist_mode = "slow" if s.state.hist_mode == "recent" else "recent"
        elif k == "g":
            for s in self.sessions:
                s.state.show_graphs = not s.state.show_graphs
        elif self.multi and k in (keys.TAB, "]", keys.RIGHT):
            self.show(self.active + 1)
        elif self.multi and k in (keys.BACKTAB, "[", keys.LEFT):
            self.show(self.active - 1)
        elif self.multi and k.isdigit() and 1 <= int(k) <= len(self.sessions):
            self.show(int(k) - 1)
        elif self.multi and k == "p":
            self.paused = not self.paused
            self.last_switch = time.monotonic()
        elif self.multi and k == "v":
            self.cfg.view = cycle(VIEWS, self.cfg.view, 1)
            self.save()
        return True

    def tabs(self, theme: themes.Theme) -> Text | None:
        if not self.multi:
            if not self.current.profile:
                return None
            return Text(f" {self.current.name} ", style=theme.badge(theme.border_live))
        out = Text()
        for i, s in enumerate(self.sessions):
            style = theme.badge(theme.border_live) if i == self.active else f"{theme.muted}"
            out.append(f" {i + 1} {s.name} ", style=style)
            out.append(" ")
        if self.cfg.view == "rotate":
            if self.paused:
                out.append(" ⏸ paused", style=theme.warn)
            else:
                left = max(0, self.cfg.rotate_seconds - (time.monotonic() - self.last_switch))
                out.append(f" ⟳ {left:.0f}s", style=theme.muted)
        return out

    def render(self, console: Console, now: datetime | None = None) -> Layout:
        now = now or datetime.now(timezone.utc)
        width, height = console.size
        theme = themes.get(self.cfg.theme)
        if self.menu.open:
            return frame(self.current.state, width, height, now, self.cfg, tabs=self.tabs(theme), multi=self.multi,
                         menu=self.menu.render(theme, height - 6))
        if not self.multi or self.cfg.view == "rotate":
            return frame(self.current.state, width, height, now, self.cfg, tabs=self.tabs(theme), multi=self.multi)

        n = len(self.sessions)
        side = n == 2 and width >= SIDE_BY_SIDE_MIN_WIDTH
        body_h = height - 1

        def badge(i: int, s: Session) -> Text:
            return Text(f" {i + 1} {s.name} ", style=theme.badge(theme.border_live))

        cells = []
        if side:
            w = width // 2
            for i, s in enumerate(self.sessions):
                cells.append(Layout(frame(s.state, w if i == 0 else width - w, body_h, now, self.cfg,
                                          tabs=badge(i, s), compact=True, with_footer=False)))
            row = Layout(size=body_h)
            row.split_row(*cells)
            parts = [row]
        else:
            sizes = split_evenly(body_h, {str(i): 1 for i in range(n)})
            parts = [Layout(frame(s.state, width, sizes[str(i)], now, self.cfg, tabs=badge(i, s), compact=True,
                                  with_footer=False), size=sizes[str(i)])
                     for i, s in enumerate(self.sessions)]
        layout = Layout()
        layout.split_column(*parts, Layout(footer(theme, True, False, self.cfg.style), size=1))
        return layout
