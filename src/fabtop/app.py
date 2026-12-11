"""Running fabtop: one session per Fabric being watched, rotation between them, keys, mouse and the menu."""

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
from fabtop.model import State, row_id, short_err
from fabtop.mouse import WHEEL_ROWS, meta_at, scroll, tag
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
        self.screen: tuple[Layout, int, int] | None = None  # the last screen drawn and its size, for clicks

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
        if k in (keys.ESC, keys.ENTER, keys.UP, keys.DOWN) and self.pick(k):
            return True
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

    def pick(self, key: str) -> bool:
        """Esc, enter and up/down act on the selected row or the detail box. False if there is none."""
        states = [s.state for s in self.sessions]
        if key == keys.ESC:
            if any(st.detail for st in states):
                for st in states:
                    st.detail = None
                return True
            if any(st.selected for st in states):
                for st in states:
                    st.selected = None
                return True
            return False
        state = next((st for st in states if st.selected), None)
        if state is None:
            return False
        table, rid = state.selected
        rows, limit = state.tables.get(table, ([], 1))
        index = next((i for i, r in enumerate(rows) if row_id(r) == rid), None)
        if index is None:  # the row is gone after a refresh
            state.selected = state.detail = None
            return True
        if key == keys.ENTER:
            state.detail = None if state.detail else (table, rows[index])
            return True
        index = max(0, min(len(rows) - 1, index + (-1 if key == keys.UP else 1)))
        state.selected = (table, row_id(rows[index]))
        top = state.scroll.get(table, 0)
        if index < top:
            state.scroll[table] = index
        elif index >= top + limit:
            state.scroll[table] = index - limit + 1
        if state.detail:
            state.detail = (table, rows[index])
        return True

    def click(self, event: keys.Mouse, console: Console) -> bool:
        """Apply one mouse event to what is under it. Returns False when fabtop should quit."""
        if self.screen is None or not event.press:
            return True
        layout, width, height = self.screen
        meta = meta_at(console, layout, width, height, event.x, event.y)
        wheel = {"wheel_up": -1, "wheel_down": 1}.get(event.button)
        if self.menu.open:
            if wheel:
                self.menu.handle(keys.UP if wheel < 0 else keys.DOWN)
            elif event.button == "left":
                if "item" in meta:
                    self.menu.click(meta["item"])
                elif "key" in meta:
                    return self.handle(meta["key"])
                elif "menu" not in meta:
                    self.menu.open = False
            return True
        sid = meta.get("sid", self.active)
        state = self.sessions[sid].state if 0 <= sid < len(self.sessions) else self.current.state
        if wheel:
            if "area" in meta:
                scroll(state, meta["area"], wheel * WHEEL_ROWS)
            return True
        if event.button != "left":
            return True
        if "key" in meta:
            return self.handle(meta["key"])
        if any(s.state.detail for s in self.sessions):
            for s in self.sessions:
                s.state.detail = None
            return True
        if "row" in meta:
            rows = state.tables.get(meta["row"], ([], 1))[0]
            if meta["index"] < len(rows):
                row = rows[meta["index"]]
                picked = (meta["row"], row_id(row))
                if state.selected == picked:
                    state.detail = (meta["row"], row)
                else:
                    for s in self.sessions:
                        s.state.selected = None
                    state.selected = picked
                return True
        for s in self.sessions:
            s.state.selected = None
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
            out.stylize(tag(key=str(i + 1)), len(out) - len(s.name) - 4, len(out))
            out.append(" ")
        if self.cfg.view == "rotate":
            if self.paused:
                out.append(" ⏸ paused", style=theme.warn)
            else:
                left = max(0, self.cfg.rotate_seconds - (time.monotonic() - self.last_switch))
                out.append(f" ⟳ {left:.0f}s", style=theme.muted)
        return out

    def render(self, console: Console, now: datetime | None = None) -> Layout:
        width, height = console.size
        layout = self.draw(width, height, now or datetime.now(timezone.utc))
        self.screen = (layout, width, height)
        return layout

    def draw(self, width: int, height: int, now: datetime) -> Layout:
        theme = themes.get(self.cfg.theme)
        if self.menu.open:
            return frame(self.current.state, width, height, now, self.cfg, tabs=self.tabs(theme), multi=self.multi,
                         menu=self.menu.render(theme, height - 6), sid=self.active)
        if not self.multi or self.cfg.view == "rotate":
            return frame(self.current.state, width, height, now, self.cfg, tabs=self.tabs(theme), multi=self.multi,
                         sid=self.active)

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
                                          tabs=badge(i, s), compact=True, with_footer=False, sid=i)))
            row = Layout(size=body_h)
            row.split_row(*cells)
            parts = [row]
        else:
            sizes = split_evenly(body_h, {str(i): 1 for i in range(n)})
            parts = [Layout(frame(s.state, width, sizes[str(i)], now, self.cfg, tabs=badge(i, s), compact=True,
                                  with_footer=False, sid=i), size=sizes[str(i)])
                     for i, s in enumerate(self.sessions)]
        mode = "detail" if any(s.state.detail for s in self.sessions) else ""
        layout = Layout()
        layout.split_column(*parts, Layout(footer(theme, True, mode, self.cfg.style), size=1))
        return layout
