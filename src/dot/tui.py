"""The interface that plain dot opens: a list of tools.

Slow work runs in a thread beside it.
"""

import asyncio
import os
import shutil
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Static

from dot.errors import DotError
from dot.latest import Latest, is_fresh, latest_versions
from dot.methods import METHODS
from dot.methods.base import Installed
from dot.output import plural, since
from dot.paths import Paths
from dot.session import Session, open_session
from dot.tools import detect_all, tool_note, tool_status

STYLES = {"✓": "green", "↑": "yellow", "≠": "yellow", "?": "yellow", "✗": "red", "!": "red"}
SOURCES = {
    "dot": "installed by dot",
    "broken": "installed by dot, but broken",
    "uv": "installed with uv, not by dot: i manages it here",
    "system": "from the system",
    "other": "installed some other way, so dot leaves it alone",
    "missing": "not installed",
}


async def in_thread[T](do: Callable[[], T]) -> T:
    """Do slow work without freezing the interface."""
    loop = asyncio.get_running_loop()
    done: asyncio.Future[T] = loop.create_future()

    def finish(result: T | None, error: BaseException | None) -> None:
        if done.cancelled():
            return
        if error:
            done.set_exception(error)
        else:
            done.set_result(result)

    def run() -> None:
        result = error = None
        try:
            result = do()
        except BaseException as e:  # noqa: BLE001 - it's raised again where the work was started
            error = e
        with suppress(RuntimeError):  # the interface is gone
            loop.call_soon_threadsafe(finish, result, error)

    threading.Thread(target=run, daemon=True).start()
    return await done


# --- what it shows ----------------------------------------------------------------


@dataclass
class Overview:
    """Everything on the list, looked up beforehand so that drawing it is quick."""

    session: Session
    installed: dict[str, Installed]
    latest: dict[str, Latest]
    checking: set[str] = field(default_factory=set)  # tools whose latest version is being looked up

    def tool_status(self, name: str) -> tuple[str, str]:
        tool, installed, latest = self.session.catalog.tools[name], self.installed[name], self.latest.get(name)
        status = tool_status(tool, installed, latest, name in self.session.profile.hold)
        note = tool_note(tool, installed, latest, status)
        if name in self.checking and status[0] in "✓↑≠?":
            status = "checking"
        return status, note

    @property
    def upgrades(self) -> set[str]:
        return {name for name in self.installed if self.tool_status(name)[0].startswith("↑")}


def look(paths: Paths) -> Overview:
    """What's here now, with the latest versions as far as they're known."""
    session = open_session(paths)
    tools = list(session.catalog.tools.values())
    return Overview(session, detect_all(tools, session.state, paths), latest_versions(tools, paths, offline=True))


class ReviewScreen(Screen[bool]):
    """What will happen, before anything does."""


class RunScreen(Screen[None]):
    """A row for each tool or config, and what the commands would print."""


# --- the list ---------------------------------------------------------------------


class MainScreen(Screen[None]):
    BINDINGS = [
        Binding("r", "refresh", "Refresh"),
    ]

    def __init__(self, paths: Paths):
        super().__init__()
        self.paths = paths
        self.overview: Overview | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        yield DataTable(id="tools", cursor_type="row", zebra_stripes=True)
        with VerticalScroll(id="detail", can_focus=False):
            yield Static(id="detail-text")
        yield Footer()

    def on_mount(self) -> None:
        self.table().add_columns("Tool", "Installed", "Latest", "Status", "")
        self.table().focus()
        self.sub_title = "looking at what's installed…"
        self.load()

    @work(exclusive=True, group="load")
    async def load(self, refresh: bool = False) -> None:
        """First what's here, then the latest versions once they're in."""
        try:
            overview = await in_thread(lambda: look(self.paths))
        except (DotError, OSError) as e:  # a mistake in dot.toml, for example: keep showing what was there
            self.notify(str(e), title="Can't read what's here", severity="error", timeout=15)
            return
        self.overview = overview
        tools = [overview.session.catalog.tools[name] for name in overview.latest]
        stale = [tool for tool in tools if refresh or not is_fresh(overview.latest[tool.name].checked)]
        overview.checking = {tool.name for tool in stale}
        self.draw()
        if stale:
            overview.latest |= await in_thread(lambda: latest_versions(stale, self.paths, refresh=refresh))
            overview.checking = set()
            self.draw()

    # --- drawing

    def table(self) -> DataTable:
        return self.query_one("#tools", DataTable)

    def current(self) -> str | None:
        table = self.table()
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value if table.row_count else None

    def draw(self) -> None:
        if not self.overview:
            return
        table, keep = self.table(), self.current()
        row = table.cursor_row
        with self.app.batch_update():
            table.clear()
            self.fill_tools(table)
            if keep in table.rows:
                row = table.get_row_index(keep)
            table.move_cursor(row=min(row, max(table.row_count - 1, 0)))
        self.show_summary()
        self.show_detail()

    def fill_tools(self, table: DataTable) -> None:
        for name, installed in self.overview.installed.items():
            status, note = self.overview.tool_status(name)
            latest = self.overview.latest.get(name)
            shown = "…" if name in self.overview.checking else (latest.version or "?") if latest else "-"
            style = Text(status, style=STYLES.get(status[0], "dim"))
            cells = (name, installed.version or "-", shown, style, Text(note, style="dim"))
            table.add_row(*cells, key=name)

    def show_summary(self) -> None:
        overview = self.overview
        if not overview:
            return
        parts = [plural(len(overview.installed), "tool"), plural(len(overview.upgrades), "upgrade")]
        if overview.checking:
            parts.append("checking latest versions…")
        elif checked := [latest.checked for latest in overview.latest.values() if latest.checked]:
            parts.append(f"checked {since(time.time() - min(checked))}")
        self.sub_title = " · ".join(parts)

    def show_detail(self) -> None:
        name, text = self.current(), Text()
        if self.overview and name:
            text = Text.assemble((name, "bold"), "  ", self.overview.session.catalog.tools[name].description)
            for label, value in self.tool_detail(name):
                text.append(f"\n{label:<9}", style="dim")
                text.append(value)
        self.query_one("#detail-text", Static).update(text)
        self.query_one("#detail").scroll_home(animate=False)

    def tool_detail(self, name: str) -> list[tuple[str, str | Text]]:
        overview, session = self.overview, self.overview.session
        tool, installed, latest = session.catalog.tools[name], overview.installed[name], overview.latest.get(name)
        _, note = overview.tool_status(name)
        rows: list[tuple[str, str | Text]] = [("status", SOURCES[installed.source])]
        if note:
            rows.append(("note", Text(note, style="yellow")))
        if tool.bins and (exe := shutil.which(tool.command)):
            rows.append(("runs", self.paths.tilde(exe)))
        if tool.requires:
            rows.append(("requires", ", ".join(tool.requires)))
        users = [c.name for c in session.catalog.configs.values() if name in session.catalog.needed_tools(c)]
        if users:
            rows.append(("used by", ", ".join(users)))
        if url := METHODS[tool.method].notes_url(tool, latest.tag if latest else None):
            rows.append(("versions", url))
        return rows

    def on_data_table_row_highlighted(self) -> None:
        self.show_detail()

    # --- keys that only change what's shown

    def action_refresh(self) -> None:
        self.load(refresh=True)


class DotApp(App[None]):
    TITLE = "dot"
    ENABLE_COMMAND_PALETTE = False
    VERTICAL_BREAKPOINTS = [(0, "-short"), (28, "-tall")]
    CSS = """
    #tools { height: 1fr; }
    /* A fixed height, so the table doesn't jump. */
    #detail { height: 9; padding: 0 1; border-top: solid $primary; }
    .-short #detail { height: 5; }
    """
    BINDINGS = [
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, paths: Paths):
        super().__init__()
        self.paths = paths

    def get_default_screen(self) -> Screen:
        return MainScreen(self.paths)


def run_tui(paths: Paths) -> int:
    open_session(paths)  # a problem with dot.toml reads better on the command line
    # An ssh git url could ask for a password on this terminal, on top of the interface. Fail instead.
    os.environ.setdefault("SSH_ASKPASS", "false")
    os.environ["SSH_ASKPASS_REQUIRE"] = "force"
    app = DotApp(paths)
    app.run()
    return app.return_code or 0
