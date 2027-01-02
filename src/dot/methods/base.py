"""What every method has in common, and the parts each one fills in."""

import re
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path

from dot import system
from dot.catalog import Tool
from dot.errors import DotError
from dot.links import Link
from dot.output import warn
from dot.paths import Paths
from dot.state import ToolRecord

SKILL = "SKILL.md"  # what makes a folder a skill


@dataclass(frozen=True)
class Asset:
    """A file to download."""

    name: str
    url: str
    sha256: str | None
    size: int | None


@dataclass(frozen=True)
class Step:
    """How to install one version, worked out before anything changes."""

    version: str
    detail: str  # for the plan
    exact: bool = True  # this version was asked for, not just the latest
    asset: Asset | None = None  # releases: the file to download, unless the version is on disk already
    clone: bool = False  # git: start a new checkout instead of using the one there


@dataclass
class Installed:
    source: str  # dot, broken (dot's, but damaged), uv (but not by dot), system, other or missing
    version: str | None = None
    note: str = ""
    skills_changed: bool = False  # its skills aren't linked as in dot.toml
    packages_changed: bool = False  # it doesn't have the extra packages in dot.toml


class Method:
    installs = True  # False when dot can only say how to install it

    def refresh(self) -> None:
        """Forget anything kept from an earlier look at what's installed."""

    def source(self, tool: Tool) -> str | None:
        """Where the latest version comes from, as a name for the cache. None when dot can't tell."""
        return None

    def fetch_latest(self, tool: Tool) -> str:
        """The latest release tag, version or commit."""
        raise NotImplementedError

    def version_of(self, tool: Tool, tag: str) -> str:
        return tag

    def fetch_versions(self, tool: Tool) -> list[tuple[str, str]]:
        """The tag of every release, newest first, and the day it came out, if that's known."""
        raise DotError(f"{tool.name} comes from your package manager, so dot can't choose its version")

    def is_on_disk(self, tool: Tool, version: str, paths: Paths) -> bool:
        """Whether dot can switch to this version without downloading it."""
        return False

    def notes_url(self, tool: Tool, tag: str | None) -> str | None:
        """A web page about its versions."""
        return None

    def find(self, tool: Tool, paths: Paths) -> Installed:
        """A copy that dot has no record of."""
        exe = shutil.which(tool.command) if tool.bins else None
        if not exe:
            return Installed("missing")
        return Installed("other", ask_version(tool, exe), f"{paths.tilde(exe)}, not installed by dot")

    def installed(self, tool: Tool, record: ToolRecord, paths: Paths) -> str | None:
        """The version of dot's own copy as it is now, or None if it's damaged or gone."""
        raise NotImplementedError

    def packages_changed(self, tool: Tool) -> bool:
        """Whether its extra packages aren't the ones in dot.toml."""
        return False

    def prepare(self, tool: Tool, version: str, latest: str | None, record: ToolRecord | None, paths: Paths) -> Step:
        """Check that this version can be installed. latest is its tag when it's simply the latest one."""
        raise NotImplementedError

    def prepare_previous(self, tool: Tool, version: str, record: ToolRecord, paths: Paths) -> Step:
        """The same, for a version dot had installed before."""
        return self.prepare(tool, version, None, record, paths)

    def install(self, tool: Tool, step: Step, backups: Path, paths: Paths) -> str:
        """Returns the version that was really installed."""
        raise NotImplementedError

    def record(self, tool: Tool, version: str) -> ToolRecord:
        return ToolRecord(tool.method, version)

    def files_of(self, tool: Tool, paths: Paths) -> Path:
        """The folder with the version in use."""
        return folder_of(tool.name, paths)

    def command_links(self, tool: Tool, paths: Paths) -> list[Link]:
        return []

    def skill_links(self, tool: Tool, paths: Paths) -> list[Link]:
        """A link for each skill in each agent's folder, whether this version has that skill or not."""
        files = self.files_of(tool, paths)
        return [
            Link(folder / name, files / (source if isinstance(source, str) else f".dot/skills/{name}"))
            for name, source in tool.skills.items()
            for folder in paths.skills
        ]

    def unwritten_skills(self, tool: Tool, paths: Paths) -> dict[str, str]:
        """The skills that the version in use prints and dot hasn't saved yet, with the command for each."""
        return {}

    def write_skills(self, tool: Tool, paths: Paths) -> None:
        """Save those."""

    def found_skill_links(self, tool: Tool, paths: Paths) -> list[Link]:
        """The links for the skills that the version in use really has."""
        return [link for link in self.skill_links(tool, paths) if (link.target / SKILL).is_file()]

    def all_links(self, tool: Tool, paths: Paths) -> list[Link]:
        """Every link for the version in use."""
        for name, source in tool.skills.items():
            if isinstance(source, str) and not (self.files_of(tool, paths) / source / SKILL).is_file():
                warn(f"{tool.name} has no skill {name}: there's no {SKILL} in {source}")
        return self.command_links(tool, paths) + self.found_skill_links(tool, paths)

    def problem_running(self, tool: Tool, paths: Paths) -> str | None:
        return None

    def removal(self, name: str, record: ToolRecord, paths: Paths) -> str:
        """What uninstalling does, for the plan."""
        return f"deletes {paths.tilde(record.folder or folder_of(name, paths))} and everything in it"

    def remove(self, name: str, record: ToolRecord, paths: Paths) -> None:
        if (folder := record.folder or folder_of(name, paths)).exists():
            shutil.rmtree(folder)


def folder_of(name: str, paths: Paths) -> Path:
    """Where dot keeps its copy of a tool."""
    return paths.tools / name


def ask_version(tool: Tool, exe: str) -> str | None:
    """The version of a program dot didn't install."""
    program, *args = shlex.split(tool.version_command)
    _, out, error = system.try_run([exe if program == tool.command else program, *args], timeout=10)
    found = re.search(tool.version_regex, f"{out}\n{error}")
    return found[1] if found else None
