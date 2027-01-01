"""Python tools: uv keeps them and puts their commands on PATH, and dot tells it what to do."""

import re
import shlex
import shutil
import threading
from contextlib import suppress
from pathlib import Path

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from dot import net
from dot.catalog import Tool
from dot.errors import DotError
from dot.methods.base import Installed, Method, Step
from dot.paths import Paths
from dot.state import ToolRecord
from dot.system import run, try_run


class UvTool(Method):
    def __init__(self):
        self._list: dict[str, str] | None = None  # kept, as every uv tool asks for it
        self._lock = threading.Lock()

    def refresh(self) -> None:
        self._list = None

    def source(self, tool: Tool) -> str:
        return f"pypi:{_name(tool.package)}"

    def fetch_latest(self, tool: Tool) -> str:
        return net.pypi_latest(_name(tool.package))

    def fetch_versions(self, tool: Tool) -> list[tuple[str, str]]:
        found = []
        for version, files in net.pypi_releases(_name(tool.package)).items():
            days = [file["upload_time"][:10] for file in files if not file["yanked"]]
            with suppress(InvalidVersion):  # from before PyPI checked them
                if days and not Version(version).is_prerelease:
                    found.append((min(days), Version(version), version))
        return [(version, day) for day, _, version in sorted(found, reverse=True)]

    def notes_url(self, tool: Tool, tag: str | None) -> str:
        return f"https://pypi.org/project/{_name(tool.package)}/#history"

    def find(self, tool: Tool, paths: Paths) -> Installed:
        if version := self._versions().get(_name(tool.package)):
            return Installed("uv", version, f"installed with uv: dot install {tool.name} to manage it here")
        return super().find(tool, paths)

    def installed(self, tool: Tool, record: ToolRecord, paths: Paths) -> str | None:
        return self._versions().get(_name(tool.package))

    def prepare(self, tool: Tool, version: str, latest: str | None, record: ToolRecord | None, paths: Paths) -> Step:
        if not shutil.which("uv"):
            raise DotError("uv isn't on PATH, and dot needs it to install Python tools")
        if _name(tool.package) not in self._versions():
            folder = Path(run(["uv", "tool", "dir", "--bin"], timeout=30).strip())
            for command in tool.bins:
                if (folder / command).exists():
                    where = paths.tilde(folder / command)
                    raise DotError(f"{where} is there already and uv won't replace it: move it away first")
        return Step(version, shlex.join(_command(tool, version, exact=not latest)), exact=not latest)

    def install(self, tool: Tool, step: Step, backups: Path, paths: Paths) -> str:
        try:
            run(_command(tool, step.version, step.exact, "--quiet"), timeout=900)
        finally:
            self.refresh()
        if version := self._versions().get(_name(tool.package)):
            return version  # not always the newest on PyPI, which can need another Python
        raise DotError(f"uv tool list doesn't have {tool.package} after installing it")

    def record(self, tool: Tool, version: str) -> ToolRecord:
        return ToolRecord(tool.method, version, package=_name(tool.package))

    def removal(self, name: str, record: ToolRecord, paths: Paths) -> str:
        return f"uv tool uninstall {record.package}"

    def remove(self, name: str, record: ToolRecord, paths: Paths) -> None:
        self.refresh()
        if record.package in self._versions():
            try:
                run(["uv", "tool", "uninstall", record.package], timeout=60)
            finally:
                self.refresh()

    def _versions(self) -> dict[str, str]:
        with self._lock:
            if self._list is None:
                _, out, _ = try_run(["uv", "tool", "list"], timeout=60)
                self._list = {m[1]: m[2] for m in re.finditer(r"^([\w.-]+) v(\S+)", out, re.MULTILINE)}
            return self._list


def _name(package: str) -> str:
    """The package's name as uv and PyPI write it, without extras."""
    return canonicalize_name(package.partition("[")[0])


def _command(tool: Tool, version: str, exact: bool, *options: str) -> list[str]:
    """What to run. uv drops the extra packages it isn't told about again, so they're in it every time."""
    extra = [word for package in tool.with_packages for word in ("--with", package)]
    # @latest also lifts the exact version uv remembers from an earlier TOOL@VERSION.
    spec = f"{tool.package}=={version}" if exact else f"{tool.package}@latest"
    return ["uv", "tool", "install", *options, *extra, spec]
