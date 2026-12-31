"""Finding out whether a tool is here, whoever installed it."""

import ctypes.util
import shutil

from dot import system
from dot.catalog import Tool
from dot.paths import Paths


def is_installed(tool: Tool, paths: Paths) -> bool:
    if tool.only and tool.only != system.OS:
        return True  # not needed here
    if tool.lib:
        return ctypes.util.find_library(tool.lib) is not None
    if tool.method == "git":
        return (paths.tools / tool.name / ".git").exists() or any(folder.is_dir() for folder in tool.elsewhere)
    # A system package counts once all its commands are here; for the rest the main one will do.
    commands = list(tool.bins) if tool.method == "system" else list(tool.bins)[:1]
    return all(shutil.which(command) for command in commands)
