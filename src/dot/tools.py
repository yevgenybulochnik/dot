"""Tools: what's installed, what's newer, and making the change. METHODS knows how for each kind."""

import ctypes.util
import shutil
from collections.abc import Callable, Collection
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from dot import system
from dot.catalog import FILE_NAME, Catalog, Tool
from dot.errors import DotError
from dot.latest import Latest
from dot.links import Link, apply_links, is_dots, occupied, points_to, remove_link
from dot.methods import METHODS
from dot.methods.base import Installed, Step, folder_of
from dot.methods.packages import how_to_install
from dot.output import warn
from dot.paths import Paths
from dot.state import State, ToolRecord, save_state
from dot.versions import compare


def is_needed(tool: Tool) -> bool:
    return not tool.only or tool.only == system.OS


def is_installed(tool: Tool, paths: Paths) -> bool:
    """A quick check that a tool is here, whoever installed it."""
    if not is_needed(tool):
        return True
    if tool.lib:
        return ctypes.util.find_library(tool.lib) is not None
    if tool.method == "git":
        folders = [tool.path or folder_of(tool.name, paths) / ".git", *tool.elsewhere]
        return any(folder.exists() for folder in folders)
    # A system package counts once all its commands are here; for the rest the main one will do.
    commands = list(tool.bins) if tool.method == "system" else [tool.command]
    return all(shutil.which(command) for command in commands)


def detect(tool: Tool, state: State, paths: Paths) -> Installed:
    if not is_needed(tool):
        return Installed("system", note=f"not needed on {system.OS}")
    method, record = METHODS[tool.method], state.tools.get(tool.name)
    if not record:
        return method.find(tool, paths)
    if problem := _changed_source(tool, record, paths):
        return Installed("broken", record.version, problem)
    version = method.installed(tool, record, paths)
    if not version:
        return Installed("broken", record.version, f"files are missing: dot install {tool.name} repairs it")
    links = method.command_links(tool, paths)
    if not all(points_to(link.path, link.target) for link in links):
        return Installed("broken", version, f"its links are missing: dot install {tool.name} repairs it")
    notes, exe = [], shutil.which(tool.command) if tool.bins else None
    if tool.bins and not exe:
        notes.append(f"{paths.tilde(paths.bin)} is not on PATH")
    elif links and Path(exe) != links[0].path:
        notes.append(f"{paths.tilde(exe)} comes before it on PATH")
    skills_changed, packages_changed = _skills_changed(tool, record, paths), method.packages_changed(tool)
    if skills_changed:
        notes.append(f"its skills aren't linked as in {FILE_NAME}: dot install {tool.name} changes that")
    if packages_changed:
        notes.append(f"its extra packages aren't as in {FILE_NAME}: dot install {tool.name} changes that")
    return Installed("dot", version, "; ".join(notes), skills_changed, packages_changed)


def _skills_changed(tool: Tool, record: ToolRecord, paths: Paths) -> bool:
    method = METHODS[tool.method]
    links, linked = (
        method.found_skill_links(tool, paths),
        {r.path for r in record.links if r.path.parent in paths.skills},
    )
    as_wanted = {link.path for link in links} == linked and all(points_to(link.path, link.target) for link in links)
    return not as_wanted or bool(method.unwritten_skills(tool, paths))


def _changed_source(tool: Tool, record: ToolRecord, paths: Paths) -> str:
    """Why dot.toml no longer describes what dot installed, if that's so."""
    now, usual = METHODS[tool.method].record(tool, record.version), folder_of(tool.name, paths)
    if (now.method, now.package) != (record.method, record.package):
        why = f"dot installed it as {f'{record.method} {record.package}'.strip()}, and {FILE_NAME} has changed"
    elif now.url != record.url:
        why = f"dot installed it from {record.url or 'PyPI'}, and {FILE_NAME} now says {now.url or 'PyPI'}"
    elif (was := record.folder or usual) != (folder := now.folder or usual):
        why = f"dot installed it in {paths.tilde(was)}, and {FILE_NAME} now says {paths.tilde(folder)}"
    else:
        return ""
    return f"{why}: dot uninstall {tool.name}, then install it again"


def detect_all(tools: list[Tool], state: State, paths: Paths) -> dict[str, Installed]:
    for method in METHODS.values():
        method.refresh()
    with ThreadPoolExecutor(8) as pool:
        found = pool.map(lambda tool: detect(tool, state, paths), tools)
        return {tool.name: installed for tool, installed in zip(tools, found, strict=True)}


def tool_status(tool: Tool, installed: Installed, latest: Latest | None, held: bool) -> str:
    if installed.source in ("system", "uv", "other"):
        return installed.source
    if installed.source == "missing":
        return "✗ missing"
    if installed.source == "broken":
        return "! broken"
    if tool.pin and tool.pin != installed.version:
        return "! changed"
    if tool.pin:
        return "pinned"
    if held:
        return "held"
    if not latest or not latest.version or not installed.version:
        return "? unknown"
    return {"same": "✓ latest", "upgrade": "↑ upgrade", "differs": "≠ differs"}[
        compare(tool, installed.version, latest.version)
    ]


def tool_note(tool: Tool, installed: Installed, latest: Latest | None, status: str) -> str:
    notes = [installed.note]
    if status == "! changed":
        notes.append(f"{FILE_NAME} pins {tool.pin}: dot install {tool.name} switches to it")
    if latest and latest.error:
        notes.append(f"check failed: {latest.error}")
    return "; ".join(note for note in notes if note)


# --- installing -------------------------------------------------------------------


@dataclass
class ToolPlan:
    tool: Tool
    asked: bool  # named by the user, not only required by something else
    # install, upgrade, rollback, relink, adopt (uv has it: only remember it), keep,
    # skip (dot can't install it) or error
    action: str = "keep"
    version: str | None = None
    old_version: str | None = None  # the version dot replaces
    step: Step | None = None
    note: str = ""
    moves: list[Path] = field(default_factory=list)
    chosen: bool = False  # this version was asked for by name
    latest: str | None = None  # the latest version, if dot knows it

    @property
    def installs(self) -> bool:
        return self.action in ("install", "upgrade", "rollback")

    @property
    def changes(self) -> bool:
        return self.installs or self.action in ("relink", "adopt")


def plan_installs(
    requested: dict[str, str | None],
    names: list[str],
    catalog: Catalog,
    installed: dict[str, Installed],
    latest: dict[str, Latest],
    state: State,
    paths: Paths,
) -> list[ToolPlan]:
    """A plan for each tool in names. requested has the ones asked for, with the version if one was given."""

    def fill(plan: ToolPlan) -> None:
        name = plan.tool.name
        _plan_install(plan, requested.get(name), installed[name], latest.get(name, Latest()), state, paths)

    return _make_plans([ToolPlan(catalog.tools[name], name in requested) for name in names], fill, state, paths)


def plan_upgrades(
    tools: list[Tool],
    asked: bool,
    installed: dict[str, Installed],
    latest: dict[str, Latest],
    hold: Collection[str],
    state: State,
    paths: Paths,
) -> list[ToolPlan]:
    def fill(plan: ToolPlan) -> None:
        name = plan.tool.name
        _plan_upgrade(plan, installed[name], latest.get(name, Latest()), name in hold, state, paths)

    return _make_plans([ToolPlan(tool, asked) for tool in tools], fill, state, paths)


def plan_rollbacks(tools: list[Tool], state: State, paths: Paths) -> list[ToolPlan]:
    return _make_plans(
        [ToolPlan(tool, True) for tool in tools], lambda p: _plan_rollback(p, state, paths), state, paths
    )


def _make_plans(plans: list[ToolPlan], fill: Callable[[ToolPlan], None], state: State, paths: Paths) -> list[ToolPlan]:
    """Fill in each plan, several at a time as they ask GitHub, then see what's in the way of their links."""

    def make(plan: ToolPlan) -> None:
        try:
            fill(plan)
        except DotError as e:
            plan.action, plan.note = "error", str(e)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(make, plans))
    owners = state.owners()
    for plan in plans:
        if not plan.changes:
            continue
        me, record, method = f"tool {plan.tool.name}", state.tools.get(plan.tool.name), METHODS[plan.tool.method]
        for link in method.command_links(plan.tool, paths) + method.skill_links(plan.tool, paths):
            if (owner := owners.setdefault(link.path, me)) != me:
                plan.action, plan.note = "error", f"{paths.tilde(link.path)} is already linked by {owner}"
                break
            if _in_the_way(link, record):
                plan.moves.append(link.path)
    return plans


def _in_the_way(link: Link, record: ToolRecord | None) -> bool:
    ours = points_to(link.path, link.target) or is_dots(link.path, record.links if record else [])
    return occupied(link.path) and not ours


def _plan_install(
    plan: ToolPlan, version: str | None, installed: Installed, latest: Latest, state: State, paths: Paths
) -> None:
    tool, method, record = plan.tool, METHODS[plan.tool.method], state.tools.get(plan.tool.name)
    if record and (problem := _changed_source(tool, record, paths)):
        raise DotError(problem)
    if installed.source == "system" or not method.installs:
        if version:
            raise DotError("it comes from your package manager, so dot can't choose its version")
        if installed.source == "missing":
            plan.action, plan.note = "skip", f"not installed: {' or '.join(how_to_install([tool]))}"
        else:
            plan.note = installed.note
        return
    if tool.method == "git" and installed.source == "other":  # a second checkout would compete with it
        if version:
            raise DotError(f"it's {installed.note}")
        plan.note = installed.note
        return
    now = method.installed(tool, record, paths) if record else None
    if installed.source == "uv":
        now = installed.version
    target = method.version_of(tool, version) if version else tool.pin
    if version and tool.pin and target != tool.pin:
        raise DotError(f"dot.toml pins it to {tool.pin}: change the pin to install another version")
    if now and not version and target in (None, now) and installed.packages_changed:
        target = now  # the same version again, with the packages in dot.toml
    elif now and not version and target in (None, now):
        plan.version = now
        if not record:
            plan.action, plan.note = "adopt", f"uv already has {now}, and dot will manage it from now on"
        elif installed.source == "broken":
            plan.action, plan.note = "relink", "puts its links back"
        elif installed.skills_changed:
            plan.action, plan.note = "relink", f"links its skills as in {FILE_NAME}"
        else:
            plan.note = f"{now} is already installed"
        return
    tag, plan.chosen, plan.latest = None, bool(version), latest.version
    if not target and record and not tool.url:
        target = record.version  # a repair brings back the same version
    if not target:
        if not latest.version:
            raise DotError(f"can't find the latest version: {latest.error or 'it has not been checked'}")
        target, tag = latest.version, latest.tag
    plan.step = method.prepare(tool, target, tag, record, paths)
    plan.action, plan.version, plan.note = "install", target, plan.step.detail
    plan.old_version = now or (record.version if record else None)


def _plan_upgrade(plan: ToolPlan, installed: Installed, latest: Latest, held: bool, state: State, paths: Paths) -> None:
    tool, record = plan.tool, state.tools.get(plan.tool.name)
    if not record:
        if installed.source == "missing":
            plan.note = f"not installed: dot install {tool.name}"
        else:
            plan.note = installed.note or "not installed by dot"
        return
    if installed.source == "broken":
        raise DotError(installed.note)
    if tool.pin:
        plan.note = f"pinned to {tool.pin} in dot.toml"
        if tool.pin != installed.version:
            plan.note += f": dot install {tool.name} switches to it"
        return
    if held:
        plan.note = f"held at {installed.version}: dot unhold {tool.name} lets it upgrade"
        return
    if latest.error or not latest.version:
        raise DotError(f"can't find the latest version: {latest.error or 'it has not been checked'}")
    order = compare(tool, installed.version, latest.version)
    if order == "same":
        plan.note = f"{installed.version} is the latest version"
    elif order == "differs":
        plan.note = (
            f"can't tell whether {latest.version} is newer than {installed.version}: "
            f"dot install {tool.name}@{latest.version} switches to it"
        )
    else:
        plan.step = METHODS[tool.method].prepare(tool, latest.version, latest.tag, record, paths)
        plan.action, plan.version, plan.note = "upgrade", latest.version, plan.step.detail
        plan.old_version = installed.version


def _plan_rollback(plan: ToolPlan, state: State, paths: Paths) -> None:
    tool, method, record = plan.tool, METHODS[plan.tool.method], state.tools.get(plan.tool.name)
    if not record:
        raise DotError("dot didn't install it")
    if problem := _changed_source(tool, record, paths):
        raise DotError(problem)
    if tool.pin:
        raise DotError(f"dot.toml pins it to {tool.pin}: change the pin instead")
    if tool.url:
        raise DotError(f"it follows {tool.url}, which has no versions to go back to")
    if not record.previous:
        raise DotError(f"dot has only had {record.version}: dot install {tool.name}@VERSION installs any version")
    plan.step = method.prepare_previous(tool, record.previous, record, paths)
    plan.action, plan.version, plan.note = "rollback", record.previous, plan.step.detail
    plan.old_version = method.installed(tool, record, paths) or record.version


def carry_out(plan: ToolPlan, state: State, backups: Path, paths: Paths) -> None:
    tool, method = plan.tool, METHODS[plan.tool.method]
    if plan.installs:
        plan.version = method.install(tool, plan.step, backups, paths)
    record = state.tools.setdefault(tool.name, method.record(tool, plan.version))
    record.version = plan.version
    if plan.old_version and plan.old_version != plan.version:
        record.previous = plan.old_version
    method.write_skills(tool, paths)  # not only for a new version: dot.toml may have more of them now
    links, owners, me = [], state.owners(), f"tool {tool.name}"
    for link in method.all_links(tool, paths):
        if owners.get(link.path, me) == me:
            links.append(link)
        else:  # only man pages and completions get here: plan_installs checked the rest
            warn(f"left {paths.tilde(link.path)} alone: it belongs to {owners[link.path]}")
    try:
        apply_links(links, record.links, backups, paths)
    finally:  # what did get installed and linked is remembered, even if the rest failed
        save_state(state, paths)
    if plan.installs and (problem := method.problem_running(tool, paths)):
        warn(f"{tool.name} is installed but doesn't run: {problem}")


def uninstall(name: str, state: State, paths: Paths) -> None:
    """Works from dot's record alone, so a tool that's gone from dot.toml can still be uninstalled."""
    record = state.tools[name]
    try:
        for link in list(record.links):
            remove_link(link, paths)
            record.links.remove(link)
        METHODS[record.method].remove(name, record, paths)
        del state.tools[name]
    finally:
        save_state(state, paths)
