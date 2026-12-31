"""System packages: they need sudo, so dot says what to run, and only runs it when it's told to."""

import ctypes.util
import os
import shlex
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


def package_of(tool: Tool) -> str:
    """Its name in this machine's package manager, or nothing if it has to be installed some other way."""
    if system.OS == "macos":
        return tool.brew if not tool.macos and shutil.which("brew") else ""
    return tool.apt if shutil.which("apt") else ""


def install_command(tools: list[Tool], yes: bool = False) -> list[str]:
    """One command for everything the package manager has, or nothing if it has none of them."""
    packages = [word for tool in tools for word in package_of(tool).split()]
    if not packages:
        return []
    if system.OS == "macos":
        return ["brew", "install", *packages]
    sudo = [] if os.geteuid() == 0 else ["sudo"]  # root may not have sudo, as in many containers
    return [*sudo, "apt", "install", *(["-y"] if yes else []), *packages]


def how_to_install(tools: list[Tool]) -> list[str]:
    """What to run or do by hand."""
    command = install_command(tools)
    others = [
        (system.OS == "macos" and tool.macos) or f"install {tool.name} with your package manager"
        for tool in tools
        if not package_of(tool)
    ]
    return ([shlex.join(command)] if command else []) + others
