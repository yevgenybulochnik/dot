"""The catalog: dot.toml, in the dotfiles folder, lists the tools and the configs."""

import difflib
import re
import shlex
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from dot.errors import DotError
from dot.paths import Paths

FILE_NAME = "dot.toml"
METHODS = ("github-release", "download", "uv-tool", "git", "system")

CONFIG_FIELDS = {"description": str, "links": dict, "requires": list}
TOOL_FIELDS = {
    "description": str,
    "method": str,
    "requires": list,
    "bin": (list, dict),
    "man": list,
    "completions": dict,
    "skills": (list, dict),
    "version_cmd": str,
    "version_regex": str,
    "pin": str,
    "repo": str,
    "asset": str,
    "os": dict,
    "arch": dict,
    "tag_prefix": str,
    "source": str,
    "package": str,
    "url": str,
    "setup": str,
    "elsewhere": list,
    "apt": str,
    "brew": str,
    "macos": str,
    "lib": str,
    "only": str,
}
TYPE_NAMES = {str: "text in quotes", list: "a list", dict: "a table", (list, dict): "a list or a table"}


@dataclass(frozen=True)
class Tool:
    name: str
    method: str
    description: str
    bins: dict[str, str]  # each command it provides, and its path in the release
    requires: tuple[str, ...]
    version_command: str
    version_regex: str
    lib: str | None  # a system library: looked up instead of a command
    only: str | None  # the one OS that needs it
    elsewhere: tuple[Path, ...]  # git: other folders where a checkout counts as installed
    repo: str  # "owner/name" on GitHub
    asset: str  # the release file to download: a pattern, with {os} and {arch}
    os: dict[str, str]  # what the project calls linux and macos in its file names
    arch: dict[str, str]  # and x86_64 and arm64
    tag_prefix: str
    pin: str | None  # stay on this version
    man: tuple[str, ...]  # patterns for the man pages in the release
    completions: dict[str, str | dict]  # shell -> a path in the release, or {"cmd": a command that prints them}
    skills: dict[str, str | dict]  # agent skills: name -> its folder in the files, or {"cmd": a command that prints it}
    source: str  # download: the site dot gets it from
    package: str  # uv-tool: its name on PyPI
    url: str  # git: the repository to clone, following its main branch; or repo, for its release tags
    setup: str  # git: a bash command run in the checkout after cloning it
    apt: str  # system: the package's name
    brew: str
    macos: str  # system: another command that installs it on macOS

    @property
    def command(self) -> str:
        """The main command."""
        return next(iter(self.bins))


@dataclass(frozen=True)
class LinkSpec:
    """One line of a config's links."""

    source: str  # a path in the dotfiles folder
    each: bool  # written with a trailing /*: link every item in source, not source itself
    destinations: tuple[Path, ...]


@dataclass(frozen=True)
class Config:
    name: str
    description: str
    links: tuple[LinkSpec, ...]
    requires: tuple[str, ...]


@dataclass(frozen=True)
class Catalog:
    folder: Path  # the dotfiles folder
    tools: dict[str, Tool]
    configs: dict[str, Config]

    def needed_tools(self, config: Config) -> list[str]:
        """Every tool a config needs and what those need in turn, dependencies first."""
        return self.with_requires(config.requires)

    def with_requires(self, names: Iterable[str]) -> list[str]:
        """These tools and every tool they require, dependencies first."""
        found: list[str] = []

        def visit(name: str) -> None:
            if name not in found:
                for dep in self.tools[name].requires:
                    visit(dep)
                found.append(name)

        for name in names:
            visit(name)
        return found


def load_catalog(folder: Path, paths: Paths) -> Catalog:
    file = folder / FILE_NAME
    try:
        data = tomllib.loads(file.read_text())
    except FileNotFoundError:
        raise DotError(f"{paths.tilde(folder)} has no {FILE_NAME}") from None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise DotError(f"can't read {paths.tilde(file)}: {e}") from None
    try:
        return _parse(data, folder, paths)
    except DotError as e:
        raise DotError(f"{paths.tilde(file)}: {e}") from None


def _parse(data: dict, folder: Path, paths: Paths) -> Catalog:
    for section, entries in data.items():
        if section not in ("tool", "config"):
            raise DotError(f"use [tool.NAME] or [config.NAME], not [{section}]")
        if not isinstance(entries, dict) or not all(isinstance(e, dict) for e in entries.values()):
            raise DotError(f"[{section}] needs a name: [{section}.NAME]")
        for name in entries:
            if not re.fullmatch(r"\w[\w.+-]*", name):  # tools get a folder with their name
                raise DotError(f'{section} name "{name}" can only have letters, numbers, and . _ + - after the first')
    tools = {name: _tool(name, entry, paths) for name, entry in data.get("tool", {}).items()}
    configs = {name: _config(name, entry, paths) for name, entry in data.get("config", {}).items()}
    for kind, entries in (("tool", tools), ("config", configs)):
        for entry in entries.values():
            for dep in entry.requires:
                if dep not in tools:
                    raise DotError(f"{kind} {entry.name} requires {dep}, which isn't a tool here")
    _check_loops(tools)
    return Catalog(folder, tools, configs)


def _check_fields(where: str, entry: dict, fields: dict) -> None:
    for key, value in entry.items():
        if key not in fields:
            close = difflib.get_close_matches(key, fields, 1)
            raise DotError(f"{where} has an unknown field, {key}" + (f" (did you mean {close[0]}?)" if close else ""))
        if not isinstance(value, fields[key]):
            raise DotError(f"{where}: {key} must be {TYPE_NAMES[fields[key]]}")
        if isinstance(value, list) and not all(isinstance(item, str) for item in value):
            raise DotError(f"{where}: {key} must be a list of text in quotes")


def _tool(name: str, entry: dict, paths: Paths) -> Tool:
    where = f"tool {name}"
    _check_fields(where, entry, TOOL_FIELDS)
    method = entry.get("method", "github-release")
    if method not in METHODS:
        raise DotError(f"{where} has an unknown method, {method} (use one of {', '.join(METHODS)})")
    if method == "git" and bool(entry.get("url")) == bool(entry.get("repo")):
        raise DotError(f"{where} needs a url or a repo (one of them)")
    if method == "git" and entry.get("url") and entry.get("pin"):
        raise DotError(f"{where} follows a url, so it can't have a pin (use repo to follow release tags)")
    if method == "download" and entry.get("source") != "go":
        raise DotError(f'{where} needs a source dot knows: source = "go"')
    if entry.get("only", "linux") not in ("linux", "macos"):
        raise DotError(f"{where}: only must be linux or macos")
    bins = _bins(where, entry.get("bin", [] if method == "git" or "lib" in entry else [name]))
    if method == "github-release" and (missing := [key for key in ("repo", "asset") if key not in entry]):
        raise DotError(f"{where} needs {' and '.join(missing)} to install it from GitHub releases")
    if method in ("github-release", "download", "uv-tool") and not bins:
        raise DotError(f"{where} needs at least one bin")
    if "repo" in entry and not re.fullmatch(r"[\w.-]+/[\w.-]+", entry["repo"]):
        raise DotError(f'{where}: repo must be "owner/name", as on GitHub')
    if unknown := [p for p in re.findall(r"\{[^{}]*\}", entry.get("asset", "")) if p not in ("{os}", "{arch}")]:
        only = "only {os} and {arch} (* matches anything else, like the version)"
        raise DotError(f"{where}: asset can't use {', '.join(unknown)}, {only}")
    for key in ("os", "arch"):
        if not all(isinstance(value, str) for value in entry.get(key, {}).values()):
            raise DotError(f"{where}: {key} must map names to text in quotes")
    for shell, source in entry.get("completions", {}).items():
        if shell not in ("zsh", "bash"):
            raise DotError(f"{where}: completions can be for zsh or bash, not {shell}")
        if not isinstance(source, str) and not _is_command(source):
            raise DotError(f'{where}: {shell} completions must be a path in the release or {{ cmd = "..." }}')
    skills = _skills(where, method, entry.get("skills", []))
    printed = [*entry.get("completions", {}).values(), *skills.values()]
    commands = [source["cmd"] for source in printed if isinstance(source, dict)]
    for command in [*commands, entry.get("version_cmd", name)]:
        try:
            words = shlex.split(command)
        except ValueError as e:
            raise DotError(f"{where}: can't read the command {command}: {e}") from None
        if not words:
            raise DotError(f"{where}: version_cmd is empty")
    try:
        regex = re.compile(entry.get("version_regex", r"(\d+\.\d+(?:\.\d+)?)"))
    except re.error as e:
        raise DotError(f"{where}: version_regex isn't a valid pattern: {e}") from None
    if regex.groups < 1:
        raise DotError(f"{where}: version_regex needs (...) around the version")
    return Tool(
        name=name,
        method=method,
        description=entry.get("description", ""),
        bins=bins,
        requires=tuple(entry.get("requires", [])),
        version_command=entry.get("version_cmd", f"{next(iter(bins), name)} --version"),
        version_regex=regex.pattern,
        lib=entry.get("lib"),
        only=entry.get("only"),
        elsewhere=tuple(_expand(where, folder, paths) for folder in entry.get("elsewhere", [])),
        repo=entry.get("repo", ""),
        asset=entry.get("asset", ""),
        os=entry.get("os", {}),
        arch=entry.get("arch", {}),
        tag_prefix=entry.get("tag_prefix", ""),
        pin=entry.get("pin"),
        man=tuple(_inside(where, "man", pattern) for pattern in entry.get("man", [])),
        completions=entry.get("completions", {}),
        skills=skills,
        source=entry.get("source", ""),
        package=entry.get("package", name),
        url=entry.get("url", ""),
        setup=entry.get("setup", ""),
        apt=entry.get("apt", ""),
        brew=entry.get("brew", ""),
        macos=entry.get("macos", ""),
    )


def _bins(where: str, value: list | dict) -> dict[str, str]:
    if isinstance(value, list):
        value = {PurePosixPath(path).name: path for path in value}
    for command, path in value.items():
        if not command or "/" in command or not isinstance(path, str):
            raise DotError(f"{where}: bin must be paths in the release, or a table of command = path")
        _inside(where, "bin", path)
    return value


def _is_command(value: object) -> bool:
    """Whether it's { cmd = "..." }, for something the tool itself prints."""
    return isinstance(value, dict) and list(value) == ["cmd"] and isinstance(value["cmd"], str) and bool(value["cmd"])


def _skills(where: str, method: str, value: list | dict) -> dict[str, str | dict]:
    if value and method not in ("github-release", "download", "git"):
        raise DotError(f"{where} can't have skills: only releases and git tools can")
    if isinstance(value, list):
        if "." in value:
            raise DotError(f'{where}: skill "." has no name, so give it a name: skills = {{ NAME = "." }}')
        value = {PurePosixPath(path).name: path for path in value}
    for name, source in value.items():
        if not re.fullmatch(r"\w[\w.-]*", name):
            raise DotError(f'{where}: "{name}" can\'t be the name of a skill')
        if isinstance(source, str):
            if source != ".":  # the whole repository is the skill
                _inside(where, "skills", source)
        elif method == "git":  # it has no program that dot could ask
            raise DotError(f"{where}: skill {name} must be a folder in the checkout")
        elif not _is_command(source):
            raise DotError(f'{where}: skill {name} must be a folder in the release or {{ cmd = "..." }}')
    return value


def _inside(where: str, key: str, path: str) -> str:
    parts = PurePosixPath(path).parts
    if not parts or ".." in parts or PurePosixPath(path).is_absolute():
        raise DotError(f'{where}: {key} "{path}" must be a path inside the release')
    return path


def _config(name: str, entry: dict, paths: Paths) -> Config:
    where = f"config {name}"
    _check_fields(where, entry, CONFIG_FIELDS)
    if not entry.get("links"):
        raise DotError(f"{where} links nothing")
    return Config(
        name=name,
        description=entry.get("description", ""),
        links=tuple(_link(where, source, to, paths) for source, to in entry["links"].items()),
        requires=tuple(entry.get("requires", [])),
    )


def _link(where: str, source: str, to: object, paths: Paths) -> LinkSpec:
    destinations = [to] if isinstance(to, str) else to
    if not isinstance(destinations, list) or not all(isinstance(d, str) for d in destinations) or not destinations:
        hint = f' (put "{source}..." in quotes if its name has a dot)' if isinstance(to, dict) else ""
        raise DotError(f'{where}: "{source}" must link to a path or a list of paths{hint}')
    path = source.removesuffix("/*")
    if "*" in path:
        raise DotError(f'{where}: "{source}" can only use * as a whole last part, like "folder/*"')
    if PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path).parts or not PurePosixPath(path).parts:
        raise DotError(f'{where}: "{source}" must be a path inside the dotfiles folder')
    return LinkSpec(path, path != source, tuple(_expand(where, d, paths) for d in destinations))


def _expand(where: str, text: str, paths: Paths) -> Path:
    try:
        return paths.expand(text)
    except DotError as e:
        raise DotError(f"{where}: {e}") from None


def _check_loops(tools: dict[str, Tool]) -> None:
    done: set[str] = set()

    def visit(name: str, trail: tuple[str, ...]) -> None:
        if name in trail:
            raise DotError("tools require each other in a loop: " + " -> ".join([*trail[trail.index(name) :], name]))
        if name not in done:
            for dep in tools[name].requires:
                visit(dep, (*trail, name))
            done.add(name)

    for name in tools:
        visit(name, ())
