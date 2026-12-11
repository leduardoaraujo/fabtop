"""Color themes. Every color on screen comes from the active Theme, chosen in the menu (key m)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    name: str
    accent: str  # brand, selected items, highlighted numbers
    text: str  # main text in tables
    muted: str  # labels, axes, secondary text
    border: str  # panels without activity
    border_live: str  # "Running now"
    border_sql: str  # "Active SQL"
    graph_runs: tuple[str, ...]  # gradient stops, bottom to top
    graph_sql: tuple[str, ...]
    ok: str
    fail: str
    warn: str  # running, slow
    info: str  # queued, starting
    idle: str
    zebra: str | None  # background of every other table row; None for plain rows
    sql_keyword: str
    badge_fg: str  # text on the colored header badges
    select_bg: str  # background of the row picked with the mouse or the arrow keys

    def badge(self, color: str) -> str:
        return f"bold {self.badge_fg} on {color}"

    @property
    def selected(self) -> str:
        return f"bold on {self.select_bg}"


THEMES = {t.name: t for t in (
    Theme("default", accent="#5fd7ff", text="#d0d0d0", muted="#808080", border="#5f5f5f",
          border_live="#5fd7ff", border_sql="#d75fd7",
          graph_runs=("#4ec95a", "#c8d33b", "#f0a830", "#ee4b4b"),
          graph_sql=("#3fb6d6", "#5f8af0", "#a46cf0", "#e05fd0"),
          ok="#4ec95a", fail="#ee4b4b", warn="#f0c030", info="#3fb6d6", idle="#5f8af0",
          zebra="#1c1c1c", sql_keyword="#87afff", badge_fg="#000000",
          select_bg="#24425a"),
    Theme("ocean", accent="#4fc3f7", text="#cfe8f5", muted="#6a8ca3", border="#2f4f63",
          border_live="#4fc3f7", border_sql="#26a69a",
          graph_runs=("#1e88e5", "#29b6f6", "#4dd0e1", "#b2ebf2"),
          graph_sql=("#00897b", "#26a69a", "#4db6ac", "#a7ffeb"),
          ok="#4db6ac", fail="#ff6e6e", warn="#ffd54f", info="#4fc3f7", idle="#7986cb",
          zebra="#0f2230", sql_keyword="#81d4fa", badge_fg="#00151f",
          select_bg="#1d4a63"),
    Theme("forest", accent="#a5d65a", text="#dfe6d0", muted="#7d8a6a", border="#3f4f33",
          border_live="#a5d65a", border_sql="#e0b050",
          graph_runs=("#3e7d32", "#7cb342", "#c0ca33", "#fdd835"),
          graph_sql=("#8d6e3f", "#c08a3e", "#e0b050", "#ffe082"),
          ok="#9ccc65", fail="#ef6c57", warn="#ffca28", info="#80cbc4", idle="#a1887f",
          zebra="#1a2016", sql_keyword="#c5e1a5", badge_fg="#121a0c",
          select_bg="#34472a"),
    Theme("dusk", accent="#ff79c6", text="#e6dcf5", muted="#8a7aa8", border="#4a3d63",
          border_live="#ff79c6", border_sql="#bd93f9",
          graph_runs=("#6a3fd6", "#b04ad8", "#ff5fa2", "#ffb86c"),
          graph_sql=("#3f5fd6", "#7f5fe0", "#bd93f9", "#ff79c6"),
          ok="#50fa7b", fail="#ff5555", warn="#ffb86c", info="#8be9fd", idle="#bd93f9",
          zebra="#211a2e", sql_keyword="#bd93f9", badge_fg="#1a1326",
          select_bg="#43325f"),
    Theme("mono", accent="#ffffff", text="#c6c6c6", muted="#767676", border="#585858",
          border_live="#bcbcbc", border_sql="#9e9e9e",
          graph_runs=("#585858", "#808080", "#a8a8a8", "#e4e4e4"),
          graph_sql=("#585858", "#808080", "#a8a8a8", "#e4e4e4"),
          ok="#d0d0d0", fail="#ff5f5f", warn="#ffffff", info="#bcbcbc", idle="#8a8a8a",
          zebra="#1c1c1c", sql_keyword="#ffffff", badge_fg="#000000",
          select_bg="#4e4e4e"),
    Theme("high-contrast", accent="#ffff00", text="#ffffff", muted="#c0c0c0", border="#ffffff",
          border_live="#00ffff", border_sql="#ff00ff",
          graph_runs=("#00ff00", "#ffff00", "#ff8000", "#ff0000"),
          graph_sql=("#00ffff", "#0080ff", "#8000ff", "#ff00ff"),
          ok="#00ff00", fail="#ff0000", warn="#ffff00", info="#00ffff", idle="#8080ff",
          zebra=None, sql_keyword="#00ffff", badge_fg="#000000",
          select_bg="#0000af"),
    Theme("light", accent="#005f87", text="#262626", muted="#6c6c6c", border="#a8a8a8",
          border_live="#005f87", border_sql="#875f87",
          graph_runs=("#2e7d32", "#9e9d24", "#ef6c00", "#c62828"),
          graph_sql=("#00838f", "#1565c0", "#6a1b9a", "#ad1457"),
          ok="#2e7d32", fail="#c62828", warn="#b26a00", info="#00838f", idle="#3949ab",
          zebra="#ececec", sql_keyword="#1565c0", badge_fg="#ffffff",
          select_bg="#cde4f5"),
)}

DEFAULT = THEMES["default"]


def get(name: str | None) -> Theme:
    return THEMES.get(name or "", DEFAULT)
