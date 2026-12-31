"""The interface that plain dot opens: a tab for tools and one for configs.

It makes the same plans as the commands and carries them out with the same code. Slow work runs in a thread beside it.
"""

import asyncio
import os
import shutil
import sys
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
from textual.widgets import DataTable, Footer, Header, RichLog, Static, TabbedContent, TabPane

from dot import planning
from dot.catalog import Tool
from dot.configs import ConfigStatus, config_note, config_status, missing_tools, short_destinations
from dot.errors import DotError
from dot.history import FROM_BEFORE, history
from dot.latest import Latest, is_fresh, latest_versions
from dot.methods import METHODS
from dot.methods.base import Installed
from dot.methods.packages import install_command, package_of
from dot.output import RED, lines_to, paint, plural, say, since
from dot.paths import Paths
from dot.remove import carry_out_removal, show_removal
from dot.run import (
    MORE_TO_DO,
    Plans,
    Progress,
    carry_out_and_report,
    install_packages,
    show_plans,
    still_missing,
)
from dot.session import Session, left_behind, open_session
from dot.state import locked, set_holds
from dot.system import ignoring_ctrl_c
from dot.theme import NAMED, THEME
from dot.tools import detect_all, tool_note, tool_status

STYLES = {"✓": "green", "↑": "yellow", "≠": "yellow", "?": "yellow", "✗": "red", "!": "red"}
STYLES |= {"held": "magenta", "pinned": "magenta", "checking": "cyan"}
SOURCES = {
    "dot": "installed by dot",
    "broken": "installed by dot, but broken",
    "uv": "installed with uv, not by dot: i manages it here",
    "system": "from the system",
    "other": "installed some other way, so dot leaves it alone",
    "missing": "not installed",
}


MUST_FINISH = "dot-change"  # the thread that's changing something


async def in_thread[T](do: Callable[[], T], must_finish: bool = False) -> T:
    """Do slow work without freezing the interface. dot can quit while it runs, unless it must finish."""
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

    threading.Thread(target=run, name=MUST_FINISH if must_finish else None, daemon=not must_finish).start()
    return await done


# --- what it shows ----------------------------------------------------------------


@dataclass
class Overview:
    """Everything on the two tabs, looked up beforehand so that drawing them is quick."""

    session: Session
    installed: dict[str, Installed]
    latest: dict[str, Latest]
    configs: dict[str, ConfigStatus]
    needs: dict[str, list[str]]  # each config's missing tools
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
    catalog, tools = session.catalog, list(session.catalog.tools.values())
    return Overview(
        session,
        detect_all(tools, session.state, paths),
        latest_versions(tools, paths, offline=True),
        {name: config_status(config, catalog, session.state, paths) for name, config in catalog.configs.items()},
        {name: missing_tools(config, catalog, paths) for name, config in catalog.configs.items()},
    )


@dataclass
class Change:
    """Something to review, and then carry out."""

    title: str
    rows: list[tuple[str, str, str]]  # tool or config, its name, and what will happen to it
    carry_out: Callable[[Progress], object]
    plans: Plans = field(default_factory=Plans)
    lines: list[str] = field(default_factory=list)  # what the commands would print before asking

    @property
    def packages(self) -> list[str]:
        """The command that installs the system packages it needs."""
        return install_command(self.plans.system)

    @property
    def package_names(self) -> str:
        return ", ".join(tool.name for tool in self.plans.system if package_of(tool))


def as_change(title: str, plans: Plans, session: Session, not_done: str = "Not installed") -> Change:
    packages = install_command(plans.system)
    if plans.tools or plans.configs or packages:
        show_plans(plans, session.paths, packages)
        say()
    if not plans.has_changes and not packages:  # nothing to ask, but there may be more to say
        carry_out_and_report(plans, session, not_done)
    rows = [("tool", plan.tool.name, plan.action) for plan in plans.tools if plan.changes]
    rows += [("config", plan.config.name, "link") for plan in plans.configs if not plan.error and not plan.is_done]
    return Change(title, rows, lambda progress: carry_out_and_report(plans, session, not_done, progress), plans)


def as_removal(kind: str, names: list[str], session: Session) -> Change:
    state, profile, paths = session.state, session.profile, session.paths
    names = [name for name in names if name in (state.tools if kind == "tool" else state.configs)]
    show_removal(kind, names, state, paths)
    action = "uninstall" if kind == "tool" else "unlink"
    return Change(
        action.capitalize(),
        [(kind, name, action) for name in names],
        lambda progress: carry_out_removal(kind, names, state, profile, paths, progress),
    )


# --- vim keys, on top of the arrow and page keys Textual already has ----------------


def vim_keys(down: str, up: str, top: str, bottom: str) -> list[Binding]:
    return [
        Binding("j", down, "Down", show=False),
        Binding("k", up, "Up", show=False),
        Binding("g", top, "Top", show=False),
        Binding("G,shift+g", bottom, "Bottom", show=False),
        Binding("ctrl+d", "half_page(1)", "Half a page down", show=False),
        Binding("ctrl+u", "half_page(-1)", "Half a page up", show=False),
        Binding("ctrl+f", "page_down", "Page down", show=False),
        Binding("ctrl+b", "page_up", "Page up", show=False),
    ]


class VimTable(DataTable):
    BINDINGS = vim_keys("cursor_down", "cursor_up", "scroll_top", "scroll_bottom")

    def action_half_page(self, direction: int) -> None:
        if self.row_count:
            step = max(1, (self.scrollable_content_region.height - self.header_height) // 2)
            self.move_cursor(row=min(max(self.cursor_row + direction * step, 0), self.row_count - 1))


class VimScroll(VerticalScroll):
    BINDINGS = vim_keys("scroll_down", "scroll_up", "scroll_home", "scroll_end")

    def action_half_page(self, direction: int) -> None:
        self.scroll_relative(y=direction * max(1, self.scrollable_content_region.height // 2), animate=False)


class VimLog(RichLog):
    BINDINGS = VimScroll.BINDINGS
    action_half_page = VimScroll.action_half_page


# --- reviewing and running a change -----------------------------------------------


def back(action: str, label: str) -> list[Binding]:
    """q leaves a screen, and only quits from the list. escape does the same, without a place in the footer."""
    return [Binding("q", action, label, priority=True), Binding("escape", action, label, priority=True, show=False)]


class ReviewScreen(Screen[str]):
    """What will happen, before anything does. The answer is go, packages (install those first) or nothing."""

    BINDINGS = [
        Binding("enter", "go", "Go ahead", priority=True),
        Binding("enter", "go_without", "Go ahead without them", priority=True),
        Binding("S,shift+s", "packages_first", "Go ahead with them", priority=True),
        Binding("S,shift+s", "packages_only", "Install them", priority=True),
        *back("dismiss('')", "Back"),
    ]

    def __init__(self, change: Change, problem: str = ""):
        super().__init__()
        self.change, self.problem = change, problem  # why it's being reviewed again

    def compose(self) -> ComposeResult:
        yield Header()
        with VimScroll(id="review"):
            problem = [paint(self.problem, RED), ""] if self.problem else []
            yield Static(Text.from_ansi("\n".join([*problem, *self.change.lines])))
        yield Footer()

    def on_mount(self) -> None:
        self.sub_title = f"{self.change.title}: go ahead?" if self.change.rows else "Nothing to change"

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool:
        rows, packages = bool(self.change.rows), bool(self.change.packages)
        return {
            "go": rows and not packages,
            "go_without": rows and packages,
            "packages_first": rows and packages,
            "packages_only": packages and not rows,
        }.get(action, True)

    def action_go(self) -> None:
        self.dismiss("go")

    def action_packages_first(self) -> None:
        self.dismiss("packages")

    action_go_without, action_packages_only = action_go, action_packages_first


class ScreenProgress(Progress):
    def __init__(self, screen: RunScreen):
        self.screen = screen

    def update(self, kind: str, name: str, worked: bool | None) -> None:
        self.screen.app.call_from_thread(self.screen.show_progress, f"{kind} {name}", worked)


class RunScreen(Screen[None]):
    """A row for each tool or config, and what the commands would print."""

    BINDINGS = [
        Binding("enter", "close", "Back to the list", priority=True, show=False),
        *back("close", "Back to the list"),
        *back("stop", "Stop after this one"),
    ]
    AUTO_FOCUS = "#log"  # so j and k scroll it

    def __init__(self, change: Change):
        super().__init__()
        self.change, self.progress, self.finished = change, ScreenProgress(self), False

    def compose(self) -> ComposeResult:
        yield Header()
        yield DataTable(id="progress", cursor_type="none")
        yield VimLog(id="log", wrap=True, min_width=20)
        yield Footer()

    def on_mount(self) -> None:
        self.sub_title = f"{self.change.title}: working…"
        table = self.query_one("#progress", DataTable)
        for label in ("Name", "Action", "Progress"):
            table.add_column(label, key=label.lower(), width=12 if label == "Progress" else None)
        for kind, name, action in self.change.rows:
            table.add_row(name, action, Text("waiting", style="dim"), key=f"{kind} {name}")
        self.carry_out()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool:
        return {"close": self.finished, "stop": not self.finished}.get(action, True)

    @work
    async def carry_out(self) -> None:
        def do() -> None:
            with lines_to(lambda line: self.app.call_from_thread(self.log_line, line)):
                self.change.carry_out(self.progress)

        try:
            await in_thread(do, must_finish=True)
        except Exception as e:  # noqa: BLE001 - show what went wrong, and let them go back to the list
            self.log_line(paint(f"failed: {str(e) or type(e).__name__}", RED))
        self.finished = True
        self.sub_title = f"{self.change.title}: finished"
        self.refresh_bindings()

    def log_line(self, line: str) -> None:
        self.query_one(RichLog).write(Text.from_ansi(line))

    def show_progress(self, key: str, worked: bool | None) -> None:
        table = self.query_one("#progress", DataTable)
        label = {None: ("working…", "cyan"), True: ("done", "green"), False: ("failed", "red")}[worked]
        table.update_cell(key, "progress", Text(*label))
        table.scroll_to(y=max(0, table.get_row_index(key) - 1), animate=False)

    def action_close(self) -> None:
        self.dismiss()

    def action_stop(self) -> None:
        self.progress.stopping = True
        self.sub_title = f"{self.change.title}: stopping after this one…"


# --- choosing a version -----------------------------------------------------------


class VersionsScreen(Screen[str]):
    """Every version of a tool. The answer is the one to install, or nothing."""

    BINDINGS = [
        Binding("enter", "choose", "Install", priority=True),
        Binding("r", "refresh", "Refresh"),
        *back("dismiss('')", "Back"),
    ]

    def __init__(self, tool: Tool, session: Session):
        super().__init__()
        self.tool, self.session = tool, session

    def compose(self) -> ComposeResult:
        yield Header()
        yield VimTable(id="versions", cursor_type="row")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("Version", "Released", "Status")
        self.load()

    @work(exclusive=True)
    async def load(self, refresh: bool = False) -> None:
        self.sub_title = f"{self.tool.name}: looking up its versions…"
        try:
            found = await in_thread(lambda: history(self.tool, self.session, refresh))
        except (DotError, OSError) as e:
            self.notify(str(e), severity="warning")
            self.dismiss("")
            return
        if found.error:
            self.notify(f"{FROM_BEFORE}: {found.error}", severity="warning")
        table = self.query_one(DataTable).clear()
        for release in found.releases:
            style = "green" if release.status.startswith("✓") else "cyan" if release.status == "latest" else "dim"
            table.add_row(release.version, release.date or "-", Text(release.status, style=style), key=release.version)
        installed = [i for i, release in enumerate(found.releases) if release.status.startswith("✓")]
        table.move_cursor(row=installed[0] if installed else 0)
        count, checked = plural(len(found.releases), "version"), since(time.time() - found.checked)
        self.sub_title = f"{self.tool.name}: {count} · checked {checked}"

    def action_refresh(self) -> None:
        self.load(refresh=True)

    def action_choose(self) -> None:
        table = self.query_one(DataTable)
        if table.row_count:
            self.dismiss(table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value)


# --- the two tabs -----------------------------------------------------------------


class MainScreen(Screen[None]):
    # A key can do something else on each tab: check_action leaves only the right one.
    BINDINGS = [
        Binding("tab", "switch_tab", "Switch tab", priority=True, show=False),
        Binding("h", "show_tab('tools')", "Tools", show=False),
        Binding("l", "show_tab('configs')", "Configs", show=False),
        Binding("space", "toggle", "Select"),
        # On both tabs, i puts it in place and x takes it away.
        Binding("i", "install", "Install/upgrade"),
        Binding("i", "link", "Link"),
        Binding("x", "remove('tool')", "Uninstall"),
        Binding("x", "remove('config')", "Unlink"),
        Binding("n", "install_needs", "Install what it needs"),
        Binding("b", "rollback", "Roll back"),
        Binding("v", "versions", "Versions"),
        Binding("H,shift+h", "hold", "Hold"),
        Binding("U,shift+u", "select_upgrades", "Select upgrades"),
        Binding("u", "show_only('upgrades')", "Upgrades"),
        Binding("m", "show_only('missing')", "Missing"),
        Binding("s", "sync", "Sync"),
        Binding("r", "refresh", "Refresh"),
    ]
    ON_ONE_TAB = {
        "install": "tools",
        "rollback": "tools",
        "versions": "tools",
        "hold": "tools",
        "select_upgrades": "tools",
        "show_only": "tools",
        "link": "configs",
        "install_needs": "configs",
    }

    def __init__(self, paths: Paths):
        super().__init__()
        self.paths = paths
        self.tab = "tools"
        self.overview: Overview | None = None
        self.selected: dict[str, set[str]] = {"tools": set(), "configs": set()}
        self.only: str | None = None  # the tools tab can show just the upgrades, or what's missing
        self.changing = False
        self.warned: set[str] = set()

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(id="tabs"):
            with TabPane("Tools", id="tools-tab"):
                yield VimTable(id="tools", cursor_type="row", zebra_stripes=True)
            with TabPane("Configs", id="configs-tab"):
                yield VimTable(id="configs", cursor_type="row", zebra_stripes=True)
        with VerticalScroll(id="detail", can_focus=False):
            yield Static(id="detail-text")
        yield Footer()

    def on_mount(self) -> None:
        for tab, labels in (
            ("tools", ("", "Tool", "Installed", "Latest", "Status", "")),
            ("configs", ("", "Config", "Status", "Links", "")),
        ):
            self.table(tab).add_columns(*labels)
        self.table().focus()
        self.sub_title = "looking at what's installed…"
        self.load()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool:
        if action == "remove":
            return parameters == (self.tab.removesuffix("s"),)
        return self.ON_ONE_TAB.get(action, self.tab) == self.tab

    @work(exclusive=True, group="load")
    async def load(self, refresh: bool = False) -> None:
        """First what's here, then the latest versions once they're in."""
        try:
            overview = await in_thread(lambda: look(self.paths))
        except (DotError, OSError) as e:  # a mistake in dot.toml, for example: keep showing what was there
            self.notify(str(e), title="Can't read what's here", severity="error", timeout=15)
            return
        self.overview = overview
        if new := [message for message in left_behind(overview.session) if message not in self.warned]:
            self.warned |= set(new)
            self.notify("\n".join(new), severity="warning", timeout=15)
        for tab, known in (("tools", overview.installed), ("configs", overview.configs)):
            self.selected[tab] &= set(known)
        tools = [overview.session.catalog.tools[name] for name in overview.latest]
        stale = [tool for tool in tools if refresh or not is_fresh(overview.latest[tool.name].checked)]
        overview.checking = {tool.name for tool in stale}
        self.draw()
        if stale:
            overview.latest |= await in_thread(lambda: latest_versions(stale, self.paths, refresh=refresh))
            overview.checking = set()
            self.draw()

    # --- drawing

    def table(self, tab: str | None = None) -> DataTable:
        return self.query_one(f"#{tab or self.tab}", DataTable)

    def current(self, tab: str | None = None) -> str | None:
        table = self.table(tab)
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value if table.row_count else None

    def draw(self) -> None:
        if not self.overview:
            return
        for tab, fill in (("tools", self.fill_tools), ("configs", self.fill_configs)):
            table, keep = self.table(tab), self.current(tab)
            row = table.cursor_row
            with self.app.batch_update():
                table.clear()
                fill(table)
                if keep in table.rows:
                    row = table.get_row_index(keep)
                table.move_cursor(row=min(row, max(table.row_count - 1, 0)))
        self.show_summary()
        self.show_detail()

    def mark(self, tab: str, name: str) -> Text:
        return Text("●" if name in self.selected[tab] else " ", style="bold magenta")

    def fill_tools(self, table: DataTable) -> None:
        for name, installed in self.overview.installed.items():
            status, note = self.overview.tool_status(name)
            if not status.startswith({"upgrades": "↑", "missing": ("✗", "!")}.get(self.only, "")):
                continue
            latest = self.overview.latest.get(name)
            shown = "…" if name in self.overview.checking else (latest.version or "?") if latest else "-"
            label = Text(status, style=STYLES.get(status, STYLES.get(status[0], "dim")))
            cells = (self.mark("tools", name), name, installed.version or "-", shown, label, Text(note, style="dim"))
            table.add_row(*cells, key=name)

    def fill_configs(self, table: DataTable) -> None:
        for name, status in self.overview.configs.items():
            config = self.overview.session.catalog.configs[name]
            table.add_row(
                self.mark("configs", name),
                name,
                Text(status.label, style=STYLES.get(status.label[0], "dim")),
                short_destinations(config, self.paths),
                Text(config_note(status, self.overview.needs[name]), style="dim"),
                key=name,
            )

    def show_summary(self) -> None:
        overview = self.overview
        if not overview:
            return
        if self.tab == "tools":
            parts = [plural(len(overview.installed), "tool"), plural(len(overview.upgrades), "upgrade")]
            if self.only:
                parts.append(f"showing {self.only}")
            if overview.checking:
                parts.append("checking latest versions…")
            elif checked := [latest.checked for latest in overview.latest.values() if latest.checked]:
                parts.append(f"checked {since(time.time() - min(checked))}")
        else:
            linked = sum(status.label.startswith("✓") for status in overview.configs.values())
            parts = [plural(len(overview.configs), "config"), f"{linked} linked"]
        if chosen := self.selected[self.tab]:
            parts.insert(0, f"{len(chosen)} selected")
        self.sub_title = " · ".join(parts)

    def show_detail(self) -> None:
        name, text = self.current(), Text()
        if self.overview and name:
            catalog = self.overview.session.catalog
            tools = self.tab == "tools"
            entry = (catalog.tools if tools else catalog.configs)[name]
            text = Text.assemble((name, "bold blue"), "  ", entry.description)
            for label, value in self.tool_detail(name) if tools else self.config_detail(name):
                text.append(f"\n{label:<9}", style="dim")
                text.append(value)
        elif self.overview:
            none = {"upgrades": "Nothing to upgrade.", "missing": "Nothing is missing."}
            text = Text(
                none.get(self.only, f"dot.toml has no {self.tab} yet.")
                if self.tab == "tools"
                else "dot.toml has no configs yet."
            )
        self.query_one("#detail-text", Static).update(text)
        self.query_one("#detail").scroll_home(animate=False)

    def tool_detail(self, name: str) -> list[tuple[str, str | Text]]:
        overview, session = self.overview, self.overview.session
        tool, installed, latest = session.catalog.tools[name], overview.installed[name], overview.latest.get(name)
        _, note = overview.tool_status(name)
        rows: list[tuple[str, str | Text]] = [("status", SOURCES[installed.source])]
        if note:
            rows.append(("note", Text(note, style="yellow")))
        if name in session.profile.hold:
            rows.append(("held", f"at {session.profile.hold[name]}, so upgrades leave it alone: H lets it go"))
        record = session.state.tools.get(name)
        if record and record.previous and not tool.pin and not tool.url:
            rows.append(("before", f"{record.previous}: b goes back to it"))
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

    def config_detail(self, name: str) -> list[tuple[str, str | Text]]:
        overview, session = self.overview, self.overview.session
        status, needs = overview.configs[name], Text()
        rows: list[tuple[str, str | Text]] = []
        if status.note:
            rows.append(("note", Text(status.note, style="yellow")))
        for i, tool in enumerate(session.catalog.needed_tools(session.catalog.configs[name])):
            missing = tool in overview.needs[name]
            needs.append(", " if i else "").append(f"{tool} {'✗' if missing else '✓'}", "red" if missing else "green")
        if needs:
            rows.append(("needs", needs))
        for link, how in status.links:
            source = link.target.relative_to(session.catalog.folder)
            style = {"linked": "green", "not linked": "dim"}.get(how, "yellow")
            rows.append(("link", Text.assemble(f"{self.paths.tilde(link.path)} -> {source}  ", (how, style))))
        if back := [self.paths.tilde(r.path) for r in session.state.configs.get(name, []) if r.backup]:
            rows.append(("unlink", f"puts back {', '.join(back)}"))
        return rows

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        self.tab = event.pane.id.removesuffix("-tab")
        self.table().focus()
        self.refresh_bindings()
        self.show_summary()
        self.show_detail()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.data_table.id == self.tab:
            self.show_detail()

    # --- keys that only change what's shown

    def action_switch_tab(self) -> None:
        self.action_show_tab("configs" if self.tab == "tools" else "tools")

    def action_show_tab(self, tab: str) -> None:
        self.query_one(TabbedContent).active = f"{tab}-tab"

    def action_toggle(self) -> None:
        if name := self.current():
            self.selected[self.tab] ^= {name}
            self.draw()
            self.table().action_cursor_down()

    def action_select_upgrades(self) -> None:
        upgrades, chosen = self.overview.upgrades if self.overview else set(), self.selected["tools"]
        if not upgrades:
            self.notify("Nothing to upgrade.")
            return
        self.selected["tools"] = chosen - upgrades if upgrades <= chosen else chosen | upgrades
        self.draw()

    def action_show_only(self, only: str) -> None:
        self.only = None if self.only == only else only
        self.draw()

    def action_refresh(self) -> None:
        self.load(refresh=True)

    # --- keys that change something

    def chosen(self) -> list[str]:
        """What's selected on this tab, or else the row the cursor is on."""
        if not self.overview:
            return []
        current = self.current()
        return sorted(self.selected[self.tab]) or ([current] if current else [])

    def action_hold(self) -> None:
        names = self.chosen()
        hold = not all(name in self.overview.session.profile.hold for name in names) if names else False
        if not names:
            return
        try:
            with locked(self.paths):
                self.overview.session.profile = set_holds(names, hold, self.paths)
        except (DotError, OSError) as e:
            self.notify(str(e), severity="warning")
            return
        what = "Held, so upgrades leave it alone" if hold else "Can upgrade again"
        self.notify(f"{what}: {', '.join(names)}")
        self.draw()

    def action_install(self) -> None:
        if names := self.chosen():
            self.change(lambda s: as_change("Install/upgrade", planning.install_or_upgrade(names, s), s))

    def action_install_needs(self) -> None:
        names = self.chosen()
        needs = list(dict.fromkeys(tool for name in names for tool in self.overview.needs[name]))
        if needs:
            self.change(lambda s: as_change("Install", planning.install(dict.fromkeys(needs), s), s))
        elif names:
            self.notify(f"Everything {', '.join(names)} needs is installed.")

    def action_rollback(self) -> None:
        if names := self.chosen():
            self.change(lambda s: as_change("Roll back", planning.rollback(names, s), s, "Not rolled back"))

    def action_versions(self) -> None:
        """For the row the cursor is on, whatever is selected."""

        def install(version: str) -> None:
            if version:
                self.change(lambda s: as_change("Install", planning.install({name: version}, s), s))

        if self.overview and (name := self.current()):
            session = self.overview.session
            self.app.push_screen(VersionsScreen(session.catalog.tools[name], session), install)

    def action_link(self) -> None:
        if names := self.chosen():
            self.change(lambda s: as_change("Link", planning.link(names, s), s))

    def action_sync(self) -> None:
        self.change(lambda s: as_change("Sync", planning.sync(s), s))

    def action_remove(self, kind: str) -> None:
        if not (names := self.chosen()):
            return
        state = self.overview.session.state
        known = state.tools if kind == "tool" else state.configs
        if not any(name in known for name in names):
            what = "install" if kind == "tool" else "link"
            self.notify(f"dot didn't {what} {', '.join(names)}, so it leaves it alone.", severity="warning")
            return
        self.change(lambda s: as_removal(kind, names, s))

    @work(group="change")
    async def change(self, plan: Callable[[Session], Change]) -> None:
        """Plan it, review it, do it. dot's lock is held all the way, so the plan still holds when it's carried out."""
        if self.changing:
            return

        def prepare() -> Change:
            lines: list[str] = []
            with lines_to(lines.append):
                change = plan(open_session(self.paths))
            change.lines = lines
            return change

        self.changing, ran, tried = True, False, False
        self.sub_title = "working out the plan…"
        try:
            with locked(self.paths):
                change = await in_thread(prepare)
                answer = await self.app.push_screen_wait(ReviewScreen(change))
                while answer == "packages":
                    tried = True
                    before, problem = change, self.install_packages(change)
                    change = await in_thread(prepare)
                    problem = problem or still_missing(change.plans)
                    if not problem:
                        self.notify(f"Installed {before.package_names}")
                        if change.plans.effects <= before.plans.effects:
                            break  # all of it was in the review
                        problem = MORE_TO_DO
                    answer = await self.app.push_screen_wait(ReviewScreen(change, problem))
                ran = bool(answer)
                if answer and change.rows:
                    await self.app.push_screen_wait(RunScreen(change))
        except (DotError, OSError) as e:
            self.notify(str(e), severity="error", timeout=15)
        finally:
            self.changing = False
        if ran:
            self.selected = {"tools": set(), "configs": set()}
        if ran or tried:
            self.load()
        self.show_summary()

    def install_packages(self, change: Change) -> str:
        """Leave the terminal to the package manager. Returns what went wrong, if something did."""
        with self.app.suspend(), ignoring_ctrl_c():
            try:
                install_packages(change.packages)
            except DotError as e:
                say(f"\n{e}\n")
                with suppress(EOFError):
                    input("Press enter to go back to dot. ")
                return str(e)
        return ""


class DotApp(App[None]):
    TITLE = "dot"
    ENABLE_COMMAND_PALETTE = False
    VERTICAL_BREAKPOINTS = [(0, "-short"), (28, "-tall")]
    CSS = """
    #tabs, #tabs > ContentSwitcher, #tabs TabPane, #tools, #configs { height: 1fr; }
    #tabs TabPane { padding: 0; }
    /* A fixed height, so the table doesn't jump. */
    #detail { height: 9; padding: 0 1; border-top: solid $primary 40%; }
    .-short #detail { height: 5; }
    #review { padding: 1 2; }
    #versions { height: 1fr; }
    #progress { height: auto; max-height: 50%; }
    #log { height: 1fr; padding: 0 1; border-top: solid $primary 40%; }
    DataTable, DataTable:focus, #log, #log:focus { background: $background; background-tint: transparent; }
    DataTable > .datatable--header { color: $primary; }
    Tabs Underline > .underline--bar { color: $primary; }
    Toast { background: $panel; }
    """
    BINDINGS = [
        Binding("question_mark", "toggle_help", "Keys"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, paths: Paths):
        super().__init__()
        self.paths = paths
        self.register_theme(THEME)
        self.theme, self.ansi_theme_dark = THEME.name, NAMED

    def get_default_screen(self) -> Screen:
        return MainScreen(self.paths)

    @property
    def is_working(self) -> bool:
        return isinstance(self.screen, RunScreen) and not self.screen.finished

    def action_toggle_help(self) -> None:
        if self.screen.query("HelpPanel"):
            self.action_hide_help_panel()
        else:
            self.action_show_help_panel()

    def notify(self, message: str, **options) -> None:
        """Show a message as it's written. Textual would take a section's name, like [config.git], for a style."""
        super().notify(message, **options | {"markup": False})

    async def action_quit(self) -> None:
        if self.is_working:
            self.notify("Still working. q stops after this one, and then you can quit.", severity="warning")
        else:
            self.exit()


def run_tui(paths: Paths) -> int:
    open_session(paths)  # a problem with dot.toml reads better on the command line
    # An ssh git url could ask for a password on this terminal, on top of the interface. Fail instead.
    os.environ.setdefault("SSH_ASKPASS", "false")
    os.environ["SSH_ASKPASS_REQUIRE"] = "force"
    app = DotApp(paths)
    app.run()
    sys.stdout.flush()
    sys.stderr.flush()
    if not any(thread.name == MUST_FINISH for thread in threading.enumerate()):
        os._exit(app.return_code or 0)  # don't wait for version checks that are still running
    return app.return_code or 0
