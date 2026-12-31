"""Tools: what's installed, what's newer, and making the change."""

import ctypes.util
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from dot import releases, system
from dot.catalog import Catalog, Tool
from dot.errors import DotError
from dot.links import apply_links
from dot.paths import Paths
from dot.state import State, ToolRecord, save_state
from dot.versions import Latest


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


# --- installing -------------------------------------------------------------------


@dataclass
class ToolPlan:
    tool: Tool
    action: str = "keep"  # or install
    version: str | None = None
    asset: releases.Asset | None = None
    note: str = ""


def plan_installs(
    names: list[str],
    catalog: Catalog,
    latest: dict[str, Latest],
    state: State,
    paths: Paths,
) -> list[ToolPlan]:
    def make(name: str) -> ToolPlan:
        plan = ToolPlan(catalog.tools[name])
        _plan(plan, latest.get(name, Latest()), state)
        return plan

    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(make, names))


def _plan(plan: ToolPlan, latest: Latest, state: State) -> None:
    tool = plan.tool
    if tool.method != "github-release":
        raise DotError(f"dot can't install {tool.method} tools yet")
    record = state.tools.get(tool.name)
    if record:
        plan.version, plan.note = record.version, f"{record.version} is already installed"
        return
    plan.asset = releases.find_asset(tool, latest.version, latest.tag)
    plan.action, plan.version = "install", latest.version


def carry_out(plan: ToolPlan, state: State, backups: Path, paths: Paths) -> None:
    tool = plan.tool
    releases.install(tool, plan.version, plan.asset, paths)
    record = state.tools[tool.name] = ToolRecord(tool.method, plan.version)
    apply_links(releases.bin_links(tool, paths), record.links, backups, paths)
    save_state(state, paths)
