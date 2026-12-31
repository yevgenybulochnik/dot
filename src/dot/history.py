"""The versions each tool has had, to pick one to install."""

import time
from dataclasses import dataclass

from dot.catalog import Tool
from dot.latest import latest_versions
from dot.methods import METHODS
from dot.session import Session
from dot.tools import detect_all


@dataclass
class Release:
    version: str
    date: str  # the day it came out, or nothing if that isn't known
    status: str = ""


@dataclass
class History:
    releases: list[Release]  # newest first
    checked: float  # when, as seconds since the epoch


def history(tool: Tool, session: Session) -> History:
    method, paths = METHODS[tool.method], session.paths
    installed = detect_all([tool], session.state, paths)[tool.name].version
    latest = latest_versions([tool], paths).get(tool.name)
    releases = []
    for tag, date in method.fetch_versions(tool):
        if not (version := method.listed_version(tool, tag)):
            continue
        marks = {
            "installed": version == installed,
            "latest": latest and version == latest.version,
            "held": version == session.profile.hold.get(tool.name),
            "on disk": version != installed and method.is_on_disk(tool, version, paths),
        }
        status = ", ".join(mark for mark, applies in marks.items() if applies)
        releases.append(Release(version, date, f"✓ {status}" if marks["installed"] else status))
    return History(releases, time.time())
