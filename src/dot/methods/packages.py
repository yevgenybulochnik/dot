"""System packages: they need sudo, so dot only looks for them."""

import ctypes.util
import shutil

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
            return Installed("missing")
        exe = shutil.which(tool.command) if tool.bins else None
        return Installed("system", ask_version(tool, exe) if exe else None)
