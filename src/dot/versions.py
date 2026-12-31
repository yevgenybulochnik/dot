"""Release tags and versions: which one is latest, and whether it's newer."""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from packaging.version import InvalidVersion, Version

from dot import net
from dot.catalog import Tool


@dataclass
class Latest:
    version: str | None = None
    tag: str | None = None


def version_of(tool: Tool, tag: str) -> str:
    """The version in a release tag: v1.2 is 1.2, unless the tool has its own tag_prefix."""
    if tool.tag_prefix:
        return tag.removeprefix(tool.tag_prefix)
    return tag[1:] if re.match(r"v\d", tag) else tag


def tags_for(tool: Tool, version: str) -> list[str]:
    """The tags a version may have, the most likely first."""
    return [tool.tag_prefix + version] if tool.tag_prefix else [f"v{version}", version]


def compare(installed: str, latest: str) -> str:
    """same, upgrade, or differs when they can't be put in order (like "nightly")."""
    if installed == latest:
        return "same"
    try:
        return "upgrade" if Version(installed) < Version(latest) else "same"
    except InvalidVersion:
        return "differs"


def latest_versions(tools: list[Tool]) -> dict[str, Latest]:
    """The latest version of each GitHub tool, checked at the same time."""
    tools = [tool for tool in tools if tool.method == "github-release"]

    def check(tool: Tool) -> Latest:
        tag = net.latest_tag(tool.repo)
        return Latest(version_of(tool, tag), tag)

    with ThreadPoolExecutor(8) as pool:
        return {tool.name: latest for tool, latest in zip(tools, pool.map(check, tools), strict=True)}
