"""The ways to install a tool: its `method` in dot.toml."""

from dot.methods.base import Method
from dot.methods.git import Git
from dot.methods.packages import SystemPackage
from dot.methods.releases import Download, GitHubRelease
from dot.methods.uv import UvTool

METHODS: dict[str, Method] = {
    "github-release": GitHubRelease(),
    "download": Download(),
    "uv-tool": UvTool(),
    "git": Git(),
    "system": SystemPackage(),
}
