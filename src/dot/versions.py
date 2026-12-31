"""Release tags and versions: which version a tag is, and which one is newer."""

import re

from packaging.version import InvalidVersion, Version

from dot.catalog import Tool


def version_of(tool: Tool, tag: str) -> str:
    """The version in a release tag: v1.2 is 1.2, unless the tool has its own tag_prefix."""
    if tool.tag_prefix:
        return tag.removeprefix(tool.tag_prefix)
    return tag[1:] if re.match(r"v\d", tag) else tag


def tags_for(tool: Tool, version: str) -> list[str]:
    """The tags a version may have, the most likely first."""
    return [tool.tag_prefix + version] if tool.tag_prefix else [f"v{version}", version]


def compare(tool: Tool, installed: str, latest: str) -> str:
    """same, upgrade, or differs when they can't be put in order (like "nightly")."""
    if installed == latest:
        return "same"
    if tool.method == "git" and tool.url:  # commits have no order, but the branch moved on
        return "upgrade"
    try:
        return "upgrade" if Version(installed) < Version(latest) else "same"
    except InvalidVersion:
        return "differs"
