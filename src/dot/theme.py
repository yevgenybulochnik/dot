"""The interface's colors: Tokyo Night, on a darker background."""

from rich.terminal_theme import TerminalTheme
from textual.theme import Theme

BACKGROUND, SURFACE, PANEL, SELECTED = "#0C0E14", "#0F1119", "#16161E", "#283457"
TEXT, BLUE, PURPLE, CYAN = "#C0CAF5", "#7AA2F7", "#BB9AF7", "#7DCFFF"
GREEN, YELLOW, ORANGE, RED = "#9ECE6A", "#E0AF68", "#FF9E64", "#F7768E"

THEME = Theme(
    name="dot",
    primary=BLUE,
    secondary=PURPLE,
    accent=ORANGE,
    success=GREEN,
    warning=YELLOW,
    error=RED,
    foreground=TEXT,
    background=BACKGROUND,
    surface=SURFACE,
    panel=PANEL,
    variables={
        "block-cursor-background": SELECTED,
        "block-cursor-foreground": TEXT,
        "footer-background": PANEL,
        "scrollbar": SELECTED,
        "scrollbar-hover": BLUE,
        "scrollbar-background": BACKGROUND,
        "scrollbar-background-hover": BACKGROUND,
        "scrollbar-background-active": BACKGROUND,
        "scrollbar-corner-color": BACKGROUND,
    },
)


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


# What "green" and the other color names look like in the interface, and the colors the commands print in.
NAMED = TerminalTheme(
    _rgb(BACKGROUND),
    _rgb(TEXT),
    [_rgb(color) for color in ("#15161E", RED, GREEN, YELLOW, BLUE, PURPLE, CYAN, "#A9B1D6")],
    [_rgb(color) for color in ("#414868", RED, GREEN, YELLOW, BLUE, PURPLE, CYAN, TEXT)],
)
