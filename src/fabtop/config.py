"""Settings saved between runs: style, theme, visible panels, layout, refresh rates and profiles.

Stored as JSON in ~/.fabtop/config.json (or $FABTOP_HOME/config.json). The menu (key m)
edits it while fabtop runs; `fabtop profile ...` edits the profiles from the command line.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from fabtop.fabric import HOME

CONFIG_FILE = HOME / "config.json"

# panel key -> label shown in the menu; order is the order on screen
PANELS = {
    "graph_runs": "Graph: concurrent runs",
    "graph_sql": "Graph: SQL queries per minute",
    "graph_hourly": "Graph: runs per hour",
    "running": "Running now",
    "active_sql": "Active SQL",
    "runs": "Runs, last 24h",
    "queries": "Recent / slowest queries",
}
STYLES = ("classic", "minimal")
LAYOUTS = ("auto", "columns", "stack")
VIEWS = ("rotate", "split")
ROTATE_CHOICES = (10, 15, 30, 60, 120, 300)
SQL_POLL_CHOICES = (1, 2, 3, 5, 10)
JOBS_POLL_CHOICES = (30, 60, 120, 300)


@dataclass
class Profile:
    """One Fabric to watch: an account (or the default sign-in) plus optional filters."""

    name: str
    account: str | None = None  # e-mail of a `fabtop login`; None uses the default sign-in
    tenant: str | None = None
    capacities: list[str] = field(default_factory=list)  # capacity names containing any of these
    workspaces: list[str] = field(default_factory=list)  # workspace names containing any of these

    @classmethod
    def from_dict(cls, d: dict) -> Profile:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})

    def describe(self) -> str:
        bits = [self.account or "default account"]
        if self.tenant:
            bits.append(f"tenant {self.tenant}")
        if self.capacities:
            bits.append("capacity " + ", ".join(self.capacities))
        if self.workspaces:
            bits.append("workspaces " + ", ".join(self.workspaces))
        return " · ".join(bits)


@dataclass
class Config:
    style: str = "classic"  # classic: btop-style panels; minimal: no borders, one accent color
    theme: str = "default"
    panels: dict[str, bool] = field(default_factory=lambda: dict.fromkeys(PANELS, True))
    layout: str = "auto"  # auto: columns when wide enough; columns; stack
    mouse: bool = True  # clicks and the wheel; off leaves the mouse to the terminal (text selection)
    view: str = "rotate"  # with several profiles: rotate between them, or split the screen
    rotate_seconds: int = 30
    sql_poll_seconds: int = 5
    jobs_poll_seconds: int = 60
    profiles: list[Profile] = field(default_factory=list)

    def shown(self, panel: str) -> bool:
        return self.panels.get(panel, True)

    def save(self, path: Path | None = None) -> None:
        path = path or CONFIG_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        path = path or CONFIG_FILE
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()  # a broken file must not stop fabtop; the menu writes a good one back
        cfg = cls()
        for f in fields(cls):
            if f.name in raw and f.name not in ("panels", "profiles"):
                setattr(cfg, f.name, raw[f.name])
        cfg.panels.update({k: bool(v) for k, v in (raw.get("panels") or {}).items() if k in PANELS})
        cfg.profiles = [Profile.from_dict(p) for p in raw.get("profiles") or [] if p.get("name")]
        if cfg.style not in STYLES:
            cfg.style = "classic"
        if cfg.layout not in LAYOUTS:
            cfg.layout = "auto"
        if cfg.view not in VIEWS:
            cfg.view = "rotate"
        return cfg

    def profile(self, name: str) -> Profile | None:
        return next((p for p in self.profiles if p.name.lower() == name.lower()), None)
