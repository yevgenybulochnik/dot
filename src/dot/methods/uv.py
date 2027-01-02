"""Python tools: uv keeps them and puts their commands on PATH, and dot tells it what to do.

They come from PyPI. One with a `url` comes from a git repository, and its version is a commit.
"""

import json
import re
import shlex
import shutil
import threading
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from dot import net
from dot.catalog import Tool
from dot.errors import DotError
from dot.methods.base import Installed, Method, Step
from dot.methods.git import SHORT, newest_commit, web_page
from dot.paths import Paths
from dot.state import ToolRecord
from dot.system import run, try_run

type Packages = dict[str, str]  # extra packages: name -> the versions it can have, if that's limited


@dataclass(frozen=True)
class Copy:
    """What uv has of a tool."""

    version: str
    packages: Packages | None  # None when this uv can't tell


class UvTool(Method):
    def __init__(self):
        self._list: dict[str, Copy] | None = None  # kept, as every uv tool asks for it
        self._folder: Path | None = None  # where it keeps them
        self._lock = threading.Lock()

    def refresh(self) -> None:
        self._list = self._folder = None

    def source(self, tool: Tool) -> str:
        return f"git:{tool.url}" if tool.url else f"pypi:{_name(tool.package)}"

    def fetch_latest(self, tool: Tool) -> str:
        return newest_commit(tool.url) if tool.url else net.pypi_latest(_name(tool.package))

    def version_of(self, tool: Tool, tag: str) -> str:
        return tag[:SHORT] if tool.url else tag

    def fetch_versions(self, tool: Tool) -> list[tuple[str, str]]:
        if tool.url:
            raise DotError(f"{tool.name} follows {tool.url}, which has no versions to choose from")
        found = []
        for version, files in net.pypi_releases(_name(tool.package)).items():
            days = [file["upload_time"][:10] for file in files if not file["yanked"]]
            with suppress(InvalidVersion):  # from before PyPI checked them
                if days and not Version(version).is_prerelease:
                    found.append((min(days), Version(version), version))
        return [(version, day) for day, _, version in sorted(found, reverse=True)]

    def notes_url(self, tool: Tool, tag: str | None) -> str | None:
        return web_page(tool.url) if tool.url else f"https://pypi.org/project/{_name(tool.package)}/#history"

    def find(self, tool: Tool, paths: Paths) -> Installed:
        copy = self._copy(tool)
        if not copy:
            return super().find(tool, paths)
        if tool.url and not self._commit(tool):
            note = f"uv has it, but not from {tool.url}: dot install {tool.name} changes that"
            return Installed("other", copy.version, note)
        # Any others it has were put there by hand, so they can stay until dot has a reason to install it again.
        wanted = _packages(tool.with_packages)
        lacks_some = copy.packages is not None and not wanted.items() <= copy.packages.items()
        note = f"installed with uv: dot install {tool.name} to manage it here"
        return Installed("uv", self._commit(tool) or copy.version, note, packages_changed=lacks_some)

    def installed(self, tool: Tool, record: ToolRecord | None, paths: Paths) -> str | None:
        copy = self._copy(tool)
        return (self._commit(tool) or copy.version) if copy else None

    def packages_changed(self, tool: Tool) -> bool:
        copy = self._copy(tool)
        return bool(copy) and copy.packages not in (None, _packages(tool.with_packages))

    def prepare(self, tool: Tool, version: str, latest: str | None, record: ToolRecord | None, paths: Paths) -> Step:
        if not shutil.which("uv"):
            raise DotError("uv isn't on PATH, and dot needs it to install Python tools")
        if tool.url and not shutil.which("git"):
            raise DotError("git isn't installed, and uv needs it for a tool with a url")
        if tool.url and not latest and version != self._commit(tool):
            raise DotError(f"it follows {tool.url}, which has no versions to choose from")
        copy = self._copy(tool)
        if not copy:
            folder = Path(run(["uv", "tool", "dir", "--bin"], timeout=30).strip())
            for command in tool.bins:
                if (folder / command).exists():
                    where = paths.tilde(folder / command)
                    raise DotError(f"{where} is there already and uv won't replace it: move it away first")
        detail = shlex.join(_command(tool, version, exact=not latest))
        if copy and (gone := (copy.packages or {}).keys() - _packages(tool.with_packages).keys()):
            detail += f" (removes {', '.join(sorted(gone))})"
        return Step(version, detail, exact=not latest)

    def install(self, tool: Tool, step: Step, backups: Path, paths: Paths) -> str:
        try:
            run(_command(tool, step.version, step.exact, "--quiet"), timeout=900)
        finally:
            self.refresh()
        if version := self.installed(tool, None, paths):
            return version  # not always the newest on PyPI, which can need another Python
        raise DotError(f"uv tool list doesn't have {tool.package} after installing it")

    def record(self, tool: Tool, version: str) -> ToolRecord:
        return ToolRecord(tool.method, version, package=_name(tool.package), url=tool.url)

    def files_of(self, tool: Tool, paths: Paths) -> Path:
        return self._packages_of(tool)

    def removal(self, name: str, record: ToolRecord, paths: Paths) -> str:
        return f"uv tool uninstall {record.package}"

    def remove(self, name: str, record: ToolRecord, paths: Paths) -> None:
        self.refresh()
        if record.package in self._copies():
            try:
                run(["uv", "tool", "uninstall", record.package], timeout=60)
            finally:
                self.refresh()

    def _commit(self, tool: Tool) -> str | None:
        """The one uv installed, or None if its copy didn't come from the url in dot.toml."""
        if not tool.url or not self._copy(tool):
            return None
        for file in self._packages_of(tool).glob("*.dist-info/direct_url.json"):  # where every installer writes it down
            if canonicalize_name(file.parent.name.partition("-")[0]) == _name(tool.package):
                with suppress(OSError, ValueError, KeyError, TypeError):
                    source = json.loads(file.read_text())
                    if _repository(source["url"]) == _repository(tool.url):
                        return source["vcs_info"]["commit_id"][:SHORT]
        return None

    def _packages_of(self, tool: Tool) -> Path:
        """The folder with the packages that uv installed for it."""
        with self._lock:
            if self._folder is None:
                self._folder = Path(try_run(["uv", "tool", "dir"], timeout=30)[1].strip())
        folder = self._folder / _name(tool.package)
        return next(folder.glob("lib/python*/site-packages"), folder)

    def _copy(self, tool: Tool) -> Copy | None:
        return self._copies().get(_name(tool.package))

    def _copies(self) -> dict[str, Copy]:
        with self._lock:
            if self._list is None:
                can_tell, out, _ = try_run(["uv", "tool", "list", "--show-with"], timeout=60)
                if not can_tell:  # an older uv doesn't have that option
                    _, out, _ = try_run(["uv", "tool", "list"], timeout=60)
                self._list = {}
                for m in re.finditer(r"^([\w.-]+) v(\S+)(?: \[with: (.*)\])?", out, re.MULTILINE):
                    # Between packages there's a comma, and between two limits on a version too: a>=1, <2, b
                    extra = re.split(r", (?=\w)", m[3]) if m[3] else []
                    self._list[m[1]] = Copy(m[2], _packages(extra) if can_tell else None)
            return self._list


def _name(package: str) -> str:
    """The package's name as uv and PyPI write it, without extras."""
    return canonicalize_name(package.partition("[")[0])


def _repository(url: str) -> str:
    """Written the same way, as a user name or password isn't written down."""
    return re.sub(r"//[^/]*@", "//", url).rstrip("/").removesuffix(".git")


def _packages(texts: Iterable[str]) -> Packages:
    """Written the same way, to compare dot.toml with uv's list. That list leaves out a package's own extras."""
    packages = {}
    for text in texts:
        try:
            package = Requirement(text)
            packages[canonicalize_name(package.name)] = str(package.specifier)
        except InvalidRequirement:  # added by hand from somewhere else than PyPI: "NAME URL"
            name, _, where = text.partition(" ")
            packages[canonicalize_name(name)] = where
    return packages


def _command(tool: Tool, version: str, exact: bool, *options: str) -> list[str]:
    """What to run. uv drops the extra packages it isn't told about again, so they're in it every time."""
    extra = [word for package in tool.with_packages for word in ("--with", package)]
    if tool.url:  # always with the commit: uv keeps the one it has if it's only asked for the same url again
        spec = f"{tool.package} @ git+{tool.url}@{version}"
    else:  # @latest also lifts the exact version uv remembers from an earlier TOOL@VERSION
        spec = f"{tool.package}=={version}" if exact else f"{tool.package}@latest"
    return ["uv", "tool", "install", *options, *extra, spec]
