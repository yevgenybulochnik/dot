"""The versions each tool has had, to pick one to install. The lists are saved, as they're long and seldom change."""

import json
import re
import time
from dataclasses import dataclass

from dot.catalog import Tool
from dot.errors import DotError
from dot.latest import Latest, latest_versions
from dot.methods import METHODS
from dot.paths import Paths, replace_file
from dot.session import Session
from dot.tools import detect_all

MAX_AGE = 7 * 24 * 3600  # seconds, unless there's a newer version before that

FROM_BEFORE = "this is the list from before"  # when it couldn't be updated, followed by why


@dataclass
class Release:
    version: str
    date: str  # the day it came out, or nothing if that isn't known
    status: str = ""


@dataclass
class History:
    releases: list[Release]  # newest first
    checked: float  # when, as seconds since the epoch
    error: str = ""  # why it couldn't be updated


def history(tool: Tool, session: Session, refresh: bool = False) -> History:
    method, paths = METHODS[tool.method], session.paths
    installed = detect_all([tool], session.state, paths)[tool.name].version
    latest = latest_versions([tool], paths, refresh=refresh).get(tool.name)
    tags, checked, error = _tags(tool, latest, paths, refresh)
    named = _name_in(latest.version) if latest and latest.version else ""
    releases = []
    for tag, date in tags:
        version = method.version_of(tool, tag)
        if _name_in(version) != named or not tag.startswith(tool.tag_prefix):
            continue
        marks = {
            "installed": version == installed,
            "latest": latest and version == latest.version,
            "held": version == session.profile.hold.get(tool.name),
            "on disk": version != installed and method.is_on_disk(tool, version, paths),
        }
        status = ", ".join(mark for mark, applies in marks.items() if applies)
        releases.append(Release(version, date, f"✓ {status}" if marks["installed"] else status))
    return History(releases, checked, error)


def _name_in(version: str) -> str:
    """What comes before the number. Another one than the latest version has is a different program's release, or a tag
    like "stable" that keeps moving."""
    return re.match(r"\D*", version)[0]


def _tags(tool: Tool, latest: Latest | None, paths: Paths, refresh: bool) -> tuple[list[list[str]], float, str]:
    """Each release's tag and day, when they were looked up, and why they couldn't be updated if that's so."""
    method, cache, now = METHODS[tool.method], _load(paths), time.time()
    source = method.source(tool)
    hit = cache.get(source)
    if hit and not refresh and 0 <= now - hit["checked"] < MAX_AGE and not _has_newer(tool, hit, latest):
        return hit["tags"], hit["checked"], ""
    try:
        hit = {"tags": [list(release) for release in method.fetch_versions(tool)], "checked": now}
    except DotError as e:
        if not hit:
            raise
        return hit["tags"], hit["checked"], str(e)
    replace_file(paths.versions_cache, json.dumps(cache | {source: hit}))
    return hit["tags"], now, ""


def _has_newer(tool: Tool, hit: dict, latest: Latest | None) -> bool:
    """Whether the latest version was found after the list was saved, and isn't in it."""
    if not latest or not latest.version or latest.checked <= hit["checked"]:
        return False
    return latest.version not in [METHODS[tool.method].version_of(tool, tag) for tag, _ in hit["tags"]]


def _load(paths: Paths) -> dict[str, dict]:
    """Only a cache: anything unreadable in it is looked up again."""
    try:
        saved = json.loads(paths.versions_cache.read_text())
        return {
            source: hit
            for source, hit in saved.items()
            if isinstance(hit["checked"], int | float) and all(len(release) == 2 for release in hit["tags"])
        }
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        return {}
