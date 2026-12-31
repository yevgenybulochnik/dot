"""Tools: what's installed, what's newer, and making the change."""

import ctypes.util
import re
import shlex
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from dot import releases, system
from dot.catalog import Catalog, Tool
from dot.errors import DotError
from dot.links import Link, apply_links, is_dots, occupied, points_to, remove_link
from dot.output import say, warn
from dot.paths import Paths
from dot.state import State, ToolRecord, save_state
from dot.versions import Latest, compare, version_of

INSTALLABLE = ("github-release",)  # the methods dot can install with so far


def is_installed(tool: Tool, paths: Paths) -> bool:
    """Whether a tool is here, whoever installed it."""
    if tool.only and tool.only != system.OS:
        return True  # not needed here
    if tool.lib:
        return ctypes.util.find_library(tool.lib) is not None
    if tool.method == "git":
        return (paths.tools / tool.name / ".git").exists() or any(folder.is_dir() for folder in tool.elsewhere)
    # A system package counts once all its commands are here; for the rest the main one will do.
    commands = list(tool.bins) if tool.method == "system" else list(tool.bins)[:1]
    return all(shutil.which(command) for command in commands)


@dataclass
class Installed:
    source: str  # dot, broken (dot's, but damaged), system, other or missing
    version: str | None = None
    note: str = ""


def detect(tool: Tool, state: State, paths: Paths) -> Installed:
    exe = shutil.which(tool.command) if tool.bins else None
    if record := state.tools.get(tool.name):
        ours = paths.bin / tool.command
        if not releases.is_complete(tool, record.version, paths):
            return Installed("broken", record.version, f"files are missing: dot install {tool.name} repairs it")
        if not all(points_to(link.path, link.target) for link in releases.bin_links(tool, paths)):
            return Installed("broken", record.version, f"its links are missing: dot install {tool.name} repairs it")
        note = ""
        if not exe:
            note = f"{paths.tilde(paths.bin)} is not on PATH"
        elif Path(exe) != ours:
            note = f"{paths.tilde(exe)} comes before it on PATH"
        return Installed("dot", record.version, note)
    if not is_installed(tool, paths):
        return Installed("missing")
    if tool.only and tool.only != system.OS:
        return Installed("system", note=f"not needed on {system.OS}")
    source = "system" if tool.method == "system" else "other"
    note = f"{paths.tilde(exe)}, not installed by dot" if source == "other" and exe else ""
    return Installed(source, _ask_version(tool, exe) if exe else None, note)


def _ask_version(tool: Tool, exe: str) -> str | None:
    """The version of a copy dot didn't install."""
    program, *args = shlex.split(tool.version_command)
    _, out, error = system.try_run([exe if program == tool.command else program, *args], timeout=10)
    found = re.search(tool.version_regex, f"{out}\n{error}")
    return found[1] if found else None


def detect_all(tools: list[Tool], state: State, paths: Paths) -> dict[str, Installed]:
    with ThreadPoolExecutor(8) as pool:
        found = pool.map(lambda tool: detect(tool, state, paths), tools)
        return {tool.name: installed for tool, installed in zip(tools, found, strict=True)}


def tool_status(tool: Tool, installed: Installed, latest: Latest | None) -> str:
    if installed.source in ("system", "other"):
        return installed.source
    if installed.source == "missing":
        return "✗ missing"
    if installed.source == "broken":
        return "! broken"
    if tool.pin and tool.pin != installed.version:
        return "! changed"
    if tool.pin:
        return "pinned"
    if not latest or not latest.version or not installed.version:
        return "? unknown"
    return {"same": "✓ latest", "upgrade": "↑ upgrade", "differs": "≠ differs"}[
        compare(installed.version, latest.version)
    ]


# --- installing -------------------------------------------------------------------


@dataclass
class ToolPlan:
    tool: Tool
    asked: bool  # named by the user, not only required by something else
    action: str = "keep"  # install, relink, keep, skip (dot can't install it yet) or error
    version: str | None = None
    old_version: str | None = None  # the version dot replaces
    asset: releases.Asset | None = None
    note: str = ""
    moves: list[Path] = field(default_factory=list)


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

    def make(name: str) -> ToolPlan:
        plan = ToolPlan(catalog.tools[name], name in requested)
        try:
            _plan(plan, requested.get(name), installed[name], latest.get(name, Latest()), state, paths)
        except DotError as e:
            plan.action, plan.note = "error", str(e)
        return plan

    with ThreadPoolExecutor(8) as pool:
        plans = list(pool.map(make, names))
    owners = state.owners()
    for plan in plans:
        if plan.action not in ("install", "relink"):
            continue
        me, record = f"tool {plan.tool.name}", state.tools.get(plan.tool.name)
        for link in releases.bin_links(plan.tool, paths):
            if (owner := owners.setdefault(link.path, me)) != me:
                plan.action, plan.note = "error", f"{paths.tilde(link.path)} is already linked by {owner}"
                break
            if _in_the_way(link, record):
                plan.moves.append(link.path)
    return plans


def _in_the_way(link: Link, record: ToolRecord | None) -> bool:
    ours = points_to(link.path, link.target) or is_dots(link.path, record.links if record else [])
    return occupied(link.path) and not ours


def _plan(
    plan: ToolPlan, version: str | None, installed: Installed, latest: Latest, state: State, paths: Paths
) -> None:
    tool = plan.tool
    if tool.method not in INSTALLABLE:
        if installed.source == "missing":
            plan.action, plan.note = "skip", f"not installed, and dot can't install {tool.method} tools yet"
        return
    record = state.tools.get(tool.name)
    target = version_of(tool, version) if version else tool.pin
    keep = record and not version and target in (None, record.version)
    if keep and releases.is_complete(tool, record.version, paths):
        plan.version = record.version
        if installed.source == "broken":
            plan.action, plan.note = "relink", "puts its links back"
        else:
            plan.note = f"{record.version} is already installed"
        return
    tag = None
    if not target:
        if not latest.version:
            raise DotError(f"can't find the latest version: {latest.error or 'it has not been checked'}")
        target, tag = latest.version, latest.tag
    releases.check_version(target)
    plan.asset = releases.find_asset(tool, target, tag)
    plan.action, plan.version, plan.old_version = "install", target, record.version if record else None


def carry_out(plan: ToolPlan, state: State, backups: Path, paths: Paths) -> None:
    tool = plan.tool
    if plan.action == "install":
        releases.install(tool, plan.version, plan.asset, paths)
        record = state.tools.setdefault(tool.name, ToolRecord(tool.method, plan.version))
        record.version = plan.version
    record, owners = state.tools[tool.name], state.owners()
    links = []
    for link in releases.all_links(tool, paths):
        if owners.get(link.path, f"tool {tool.name}") == f"tool {tool.name}":
            links.append(link)
        else:  # only man pages and completions get here: plan_installs checked the commands
            warn(f"left {paths.tilde(link.path)} alone: it belongs to {owners[link.path]}")
    try:
        apply_links(links, record.links, backups, paths)
    finally:  # what did get installed and linked is remembered, even if the rest failed
        save_state(state, paths)
    if plan.action == "install" and (problem := releases.problem_running(tool, paths)):
        warn(f"{tool.name} is installed but doesn't run: {problem}")


def uninstall(name: str, state: State, paths: Paths) -> None:
    """Works from dot's record alone, so a tool that's gone from dot.toml can still be uninstalled."""
    record = state.tools[name]
    try:
        for link in list(record.links):
            remove_link(link, paths)
            record.links.remove(link)
        folder = releases.folder_of(name, paths)
        if folder.exists():
            shutil.rmtree(folder)
        del state.tools[name]
    finally:
        save_state(state, paths)
    say(f"uninstalled {name}")
