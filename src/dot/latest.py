"""The latest version of each tool, checked at the same time and kept for a while."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from dot.catalog import Tool
from dot.errors import DotError
from dot.methods import METHODS
from dot.paths import Paths, replace_file

MAX_AGE = 6 * 3600  # seconds a check is reused


@dataclass
class Latest:
    version: str | None = None
    tag: str | None = None  # what the project calls it: a release tag, version or commit
    checked: float | None = None  # when, as seconds since the epoch
    error: str = ""  # why the last check failed; version is then from an earlier one, if any


def is_fresh(checked: float | None) -> bool:
    return checked is not None and 0 <= time.time() - checked < MAX_AGE


def latest_versions(tools: list[Tool], paths: Paths, refresh: bool = False, offline: bool = False) -> dict[str, Latest]:
    """Tools dot can't check, like system packages, aren't in the result."""
    sources = {tool.name: source for tool in tools if (source := METHODS[tool.method].source(tool))}
    cache, now = _load(paths), time.time()

    def fresh(source: str) -> bool:
        return source in cache and is_fresh(cache[source]["checked"])

    todo = {sources[t.name]: t for t in tools if t.name in sources and (refresh or not fresh(sources[t.name]))}
    errors: dict[str, str] = {}

    def check(source: str) -> None:
        try:
            cache[source] = {"tag": METHODS[todo[source].method].fetch_latest(todo[source]), "checked": now}
        except DotError as e:
            errors[source] = str(e)

    if todo and not offline:
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(check, todo))
        replace_file(paths.latest_cache, json.dumps(cache, indent=2, sort_keys=True) + "\n")
    result = {}
    for tool in tools:
        if source := sources.get(tool.name):
            latest = result[tool.name] = Latest(error=errors.get(source, ""))
            if hit := cache.get(source):
                latest.version = METHODS[tool.method].version_of(tool, hit["tag"])
                latest.tag, latest.checked = hit["tag"], hit["checked"]
    return result


def _load(paths: Paths) -> dict[str, dict]:
    """Only a cache: anything unreadable in it is checked again."""
    try:
        data = json.loads(paths.latest_cache.read_text())
        return {
            source: hit
            for source, hit in data.items()
            if isinstance(hit["tag"], str) and isinstance(hit["checked"], int | float)
        }
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        return {}
