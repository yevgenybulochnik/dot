"""Release tags and versions: which one is latest, and whether it's newer."""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from packaging.version import InvalidVersion, Version

from dot import net
from dot.catalog import Tool
from dot.errors import DotError
from dot.paths import Paths, replace_file

MAX_AGE = 6 * 3600  # seconds a check for the latest version is reused


@dataclass
class Latest:
    version: str | None = None
    tag: str | None = None
    checked: float | None = None  # when, as seconds since the epoch
    error: str = ""  # why the last check failed; version is then from an earlier one, if any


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


def latest_versions(tools: list[Tool], paths: Paths, refresh: bool = False, offline: bool = False) -> dict[str, Latest]:
    """The latest version of each GitHub tool, checked at the same time and kept for MAX_AGE."""
    tools = [tool for tool in tools if tool.method == "github-release"]
    cache, now = _load(paths), time.time()

    def fresh(repo: str) -> bool:
        return repo in cache and 0 <= now - cache[repo]["checked"] < MAX_AGE

    repos = {tool.repo for tool in tools if not offline and (refresh or not fresh(tool.repo))}
    errors: dict[str, str] = {}

    def check(repo: str) -> None:
        try:
            cache[repo] = {"tag": net.latest_tag(repo), "checked": now}
        except DotError as e:
            errors[repo] = str(e)

    if repos:
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(check, repos))
        replace_file(paths.latest_cache, json.dumps(cache, indent=2, sort_keys=True) + "\n")
    result = {}
    for tool in tools:
        latest = result[tool.name] = Latest(error=errors.get(tool.repo, ""))
        if hit := cache.get(tool.repo):
            latest.version, latest.tag, latest.checked = version_of(tool, hit["tag"]), hit["tag"], hit["checked"]
    return result


def _load(paths: Paths) -> dict[str, dict]:
    """Only a cache: anything unreadable in it is checked again."""
    try:
        data = json.loads(paths.latest_cache.read_text())
        return {
            repo: hit
            for repo, hit in data.items()
            if isinstance(hit["tag"], str) and isinstance(hit["checked"], int | float)
        }
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        return {}
