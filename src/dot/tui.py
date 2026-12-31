"""The interface that plain dot opens."""

from textual.app import App
from textual.screen import Screen

from dot.paths import Paths


class ReviewScreen(Screen[bool]):
    """What will happen, before anything does."""


class RunScreen(Screen[None]):
    """A row for each tool or config, and what the commands would print."""


class MainScreen(Screen[None]):
    """What's here now."""

    overview = None  # everything it shows, once it's been looked up


class DotApp(App[None]):
    TITLE = "dot"
    ENABLE_COMMAND_PALETTE = False

    def __init__(self, paths: Paths):
        super().__init__()
        self.paths = paths

    def get_default_screen(self) -> Screen:
        return MainScreen()


def run_tui(paths: Paths) -> int:
    """There's nothing to open yet."""
    return 0
