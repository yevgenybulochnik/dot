"""The ways to install a tool: its `method` in dot.toml."""

from dot.catalog import Tool
from dot.methods.base import Installed, Method
from dot.methods.git import Git
from dot.methods.packages import SystemPackage
from dot.methods.releases import GitHubRelease
from dot.methods.uv import UvTool
from dot.paths import Paths


class NotYet(Method):
    """A method dot can't install with yet."""

    installs = False

    def find(self, tool: Tool, paths: Paths) -> Installed:
        if any(folder.is_dir() for folder in tool.elsewhere):
            return Installed("other")
        return super().find(tool, paths)


METHODS: dict[str, Method] = {
    "github-release": GitHubRelease(),
    "download": NotYet(),
    "uv-tool": UvTool(),
    "git": Git(),
    "system": SystemPackage(),
}
