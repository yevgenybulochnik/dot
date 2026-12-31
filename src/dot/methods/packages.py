"""System packages: they need sudo, so dot says what to run and never runs it."""

import ctypes.util
import shutil

from dot import system
from dot.catalog import Tool
from dot.methods.base import Installed, Method, ask_version
from dot.paths import Paths


class SystemPackage(Method):
    installs = False

    def find(self, tool: Tool, paths: Paths) -> Installed:
        if tool.lib:
            found = ctypes.util.find_library(tool.lib) is not None
        else:
            found = all(shutil.which(command) for command in tool.bins)
        if not found:
            return Installed("missing", note=" or ".join(how_to_install([tool])))
        exe = shutil.which(tool.command) if tool.bins else None
        return Installed("system", ask_version(tool, exe) if exe else None)


def how_to_install(tools: list[Tool]) -> list[str]:
    """Commands to run by hand, with everything one package manager can do in one command."""
    field, command = ("brew", "brew install") if system.OS == "macos" else ("apt", "sudo apt install")
    packages, lines = [], []
    for tool in tools:
        package = getattr(tool, field)
        if system.OS == "macos" and tool.macos:
            lines.append(tool.macos)
        elif package and shutil.which(field):
            packages.append(package)
        else:
            lines.append(f"install {tool.name} with your package manager")
    return ([f"{command} {' '.join(packages)}"] if packages else []) + lines
