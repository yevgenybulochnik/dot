"""The catalog: dot.toml, in the dotfiles folder, lists the tools and the configs."""

import difflib
import re
import shlex
import tomllib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from packaging.requirements import InvalidRequirement, Requirement

from dot.errors import DotError
from dot.paths import Paths

FILE_NAME = "dot.toml"
METHODS = ("github-release", "download", "uv-tool", "git", "system")
RELEASES = ("github-release", "download")  # the ones where dot unpacks the files itself
VERSION = r"(\d+\.\d+(?:\.\d+)?)"  # how to find it in what a command prints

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
    "with": list,
    "url": str,
    "setup": str,
    "path": str,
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
    path: Path | None  # git: where its checkout goes, if not in dot's own folder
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
    with_packages: tuple[str, ...]  # uv-tool: others to install next to it
    url: str  # git: the repository to clone, following its main branch; or repo, for its release tags. For uv-tool too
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


def create_catalog(folder: Path) -> None:
    """Write a dot.toml with only examples in it. Fails if there's one already."""
    with open(folder / FILE_NAME, "x") as file:
        file.write(Path(__file__).with_name("starter.toml").read_text())


def load_catalog(folder: Path, paths: Paths) -> Catalog:
    file = folder / FILE_NAME
    try:
        data = tomllib.loads(file.read_text())
    except FileNotFoundError:
        raise DotError(f"{paths.tilde(folder)} has no {FILE_NAME}") from None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise DotError(f"can't read {paths.tilde(file)}: {e}") from None
    catalog, mistakes = _parse(data, folder, paths)
    if len(mistakes) == 1:
        raise DotError(f"{paths.tilde(file)}: {mistakes[0]}")
    if mistakes:
        raise DotError("\n  ".join([f"{paths.tilde(file)} has {len(mistakes)} mistakes:", *mistakes]))
    return catalog


def _parse(data: dict, folder: Path, paths: Paths) -> tuple[Catalog, list[str]]:
    """The catalog and every mistake in it, except those that only follow from another one."""
    mistakes: list[str] = []
    catalog = Catalog(folder, {}, {})
    # A tool counts as listed even if it has a mistake of its own, or its section's name does.
    others = [entries for section, entries in data.items() if section != "config" and isinstance(entries, dict)]
    listed = {name for entries in others for name in entries}
    for section, entries in data.items():
        if section not in ("tool", "config"):
            mistakes.append(f"use [tool.NAME] or [config.NAME], not [{section}]")
            continue
        if not isinstance(entries, dict) or not all(isinstance(entry, dict) for entry in entries.values()):
            mistakes.append(f"[{section}] needs a name: [{section}.NAME]")
            continue
        for name, entry in entries.items():
            check = _tool_mistakes if section == "tool" else _config_mistakes
            found = [*_name_mistakes(section, name), *check(name, entry, paths)]
            mistakes += [*found, *_missing_tools(f"{section} {name}", entry, listed)]
            if found:
                continue
            if section == "tool":
                catalog.tools[name] = _tool(name, entry, paths)
            else:
                catalog.configs[name] = _config(name, entry, paths)
    if loop := _find_loop(catalog.tools):
        mistakes.append("tools require each other in a loop: " + " -> ".join(loop))
    return catalog, mistakes


# --- mistakes ---------------------------------------------------------------------


def _name_mistakes(section: str, name: str) -> Iterator[str]:
    if not re.fullmatch(r"\w[\w.+-]*", name):  # tools get a folder with their name
        yield f'{section} name "{name}" can only have letters, numbers, and . _ + - after the first'


def _missing_tools(where: str, entry: dict, listed: set[str]) -> Iterator[str]:
    requires = entry.get("requires")
    for dep in requires if isinstance(requires, list) else []:
        if isinstance(dep, str) and dep not in listed:
            yield f"{where} requires {dep}, which isn't a tool here"


def _field_mistakes(where: str, entry: dict, fields: dict) -> Iterator[str]:
    for key, value in entry.items():
        if key not in fields:
            close = difflib.get_close_matches(key, fields, 1)
            yield f"{where} has an unknown field, {key}" + (f" (did you mean {close[0]}?)" if close else "")
        elif not isinstance(value, fields[key]):
            yield f"{where}: {key} must be {TYPE_NAMES[fields[key]]}"
        elif isinstance(value, list) and not all(isinstance(item, str) for item in value):
            yield f"{where}: {key} must be a list of text in quotes"


def _tool_mistakes(name: str, entry: dict, paths: Paths) -> Iterator[str]:
    where = f"tool {name}"
    if fields := [*_field_mistakes(where, entry, TOOL_FIELDS)]:
        yield from fields  # anything else could be because of these
        return
    method = _method(entry)
    if method not in METHODS:
        yield f"{where} has an unknown method, {method} (use one of {', '.join(METHODS)})"
        return
    if method == "git" and bool(entry.get("url")) == bool(entry.get("repo")):
        yield f"{where} needs a url or a repo (one of them)"
    if method == "git" and entry.get("url") and entry.get("pin"):
        yield f"{where} follows a url, so it can't have a pin (use repo to follow release tags)"
    if method == "uv-tool":
        yield from _uv_source_mistakes(where, entry)
    if "url" in entry and method not in ("git", "uv-tool"):
        yield f"{where} can't have a url: only git and uv-tool can"
    if method == "download" and entry.get("source") != "go":
        yield f'{where} needs a source dot knows: source = "go"'
    if entry.get("only", "linux") not in ("linux", "macos"):
        yield f"{where}: only must be linux or macos"
    yield from _bin_mistakes(where, method, _bins(name, entry))
    if method == "github-release" and (missing := [key for key in ("repo", "asset") if key not in entry]):
        yield f"{where} needs {' and '.join(missing)} to install it from GitHub releases"
    if "repo" in entry and not re.fullmatch(r"[\w.-]+/[\w.-]+", entry["repo"]):
        yield f'{where}: repo must be "owner/name", as on GitHub'
    if unknown := [p for p in re.findall(r"\{[^{}]*\}", entry.get("asset", "")) if p not in ("{os}", "{arch}")]:
        only = "only {os} and {arch} (* matches anything else, like the version)"
        yield f"{where}: asset can't use {', '.join(unknown)}, {only}"
    for key in ("os", "arch"):
        if not all(isinstance(value, str) for value in entry.get(key, {}).values()):
            yield f"{where}: {key} must map names to text in quotes"
    for key in ("man", "completions"):
        if entry.get(key) and method not in RELEASES:
            yield f"{where} can't have {key}: only releases can"
    if entry.get("with") and method != "uv-tool":
        yield f"{where} can't have with: only uv-tool can"
    for package in entry.get("with", []):
        if not _is_package(package):
            yield f'{where}: with needs packages on PyPI, like "NAME" or "NAME>=1.0", not "{package}"'
    for pattern in entry.get("man", []):
        if not _is_inside(pattern):
            yield _not_inside(where, "man", pattern)
    for shell, source in entry.get("completions", {}).items():
        if shell not in ("zsh", "bash"):
            yield f"{where}: completions can be for zsh or bash, not {shell}"
        elif not isinstance(source, str) and not _is_command(source):
            yield f'{where}: {shell} completions must be a path in the release or {{ cmd = "..." }}'
    yield from _skill_mistakes(where, method, _skills(entry))
    yield from _version_mistakes(where, name, entry)
    yield from _path_mistakes(where, entry.get("elsewhere", []), paths)
    if "path" in entry:
        yield from _checkout_mistakes(where, method, entry["path"], paths)


def _bin_mistakes(where: str, method: str, bins: dict) -> Iterator[str]:
    if method in (*RELEASES, "uv-tool") and not bins:
        yield f"{where} needs at least one bin"
    for command, path in bins.items():
        if not command or "/" in command or not isinstance(path, str):
            yield f"{where}: bin must be paths in the release, or a table of command = path"
        elif not _is_inside(path):
            yield _not_inside(where, "bin", path)


def _uv_source_mistakes(where: str, entry: dict) -> Iterator[str]:
    if "repo" in entry:  # without this it would be the package on PyPI that happens to have the same name
        yield f"{where} can't have a repo: uv-tool takes the url of a git repository"
    if "url" in entry and not re.match(r"(https?|ssh|file)://.", entry["url"]):
        yield f"{where}: url must start with https:// or ssh://"
    if "url" in entry and entry.get("pin"):
        yield f"{where} follows a url, so it can't have a pin"


def _checkout_mistakes(where: str, method: str, path: str, paths: Paths) -> Iterator[str]:
    if method != "git":
        yield f"{where} can't have path: only git tools can"
    elif mistakes := [*_path_mistakes(where, [path], paths)]:
        yield from mistakes
    else:  # uninstalling deletes it, so it can't be a folder that other things are in too
        folder, shared = paths.expand(path), (paths.home, paths.config, paths.tools, paths.state, paths.bin)
        if any(other.is_relative_to(folder) for other in shared):
            yield f"{where}: path must be a folder of its own, not {paths.tilde(folder)}"


def _is_package(text: str) -> bool:
    try:
        package = Requirement(text)
    except InvalidRequirement:
        return False
    return not package.url and not package.marker


def _skill_mistakes(where: str, method: str, skills: dict) -> Iterator[str]:
    if skills and method == "system":
        yield f"{where} can't have skills: its package manager has the files"
        return
    for name, source in skills.items():
        if not name and source == ".":
            yield f'{where}: skill "." has no name, so give it a name: skills = {{ NAME = "." }}'
        elif not re.fullmatch(r"\w[\w.-]*", name):
            yield f'{where}: "{name}" can\'t be the name of a skill'
        elif method == "uv-tool" and (source == "." or not isinstance(source, str)):
            yield f"{where}: skill {name} must be a folder in the installed package"
        elif isinstance(source, str):
            if source != "." and not _is_inside(source):  # "." when the whole repository is the skill
                yield _not_inside(where, "skills", source)
        elif method == "git":  # it has no program that dot could ask
            yield f"{where}: skill {name} must be a folder in the checkout"
        elif not _is_command(source):
            yield f'{where}: skill {name} must be a folder in the release or {{ cmd = "..." }}'


def _version_mistakes(where: str, name: str, entry: dict) -> Iterator[str]:
    """In the commands dot runs, and in how it finds the version in what they print."""
    printed = [*entry.get("completions", {}).values(), *_skills(entry).values()]
    for command in [*(source["cmd"] for source in printed if _is_command(source)), entry.get("version_cmd", name)]:
        try:
            if not shlex.split(command):
                yield f"{where}: version_cmd is empty"
        except ValueError as e:
            yield f"{where}: can't read the command {command}: {e}"
    try:
        if re.compile(entry.get("version_regex", VERSION)).groups < 1:
            yield f"{where}: version_regex needs (...) around the version"
    except re.error as e:
        yield f"{where}: version_regex isn't a valid pattern: {e}"


def _config_mistakes(name: str, entry: dict, paths: Paths) -> Iterator[str]:
    where = f"config {name}"
    if fields := [*_field_mistakes(where, entry, CONFIG_FIELDS)]:
        yield from fields
        return
    if not entry.get("links"):
        yield f"{where} links nothing"
    for source, to in entry.get("links", {}).items():
        yield from _link_mistakes(where, source, to, paths)


def _link_mistakes(where: str, source: str, to: object, paths: Paths) -> Iterator[str]:
    destinations = _destinations(to)
    if not isinstance(destinations, list) or not all(isinstance(d, str) for d in destinations) or not destinations:
        hint = f' (put "{source}..." in quotes if its name has a dot)' if isinstance(to, dict) else ""
        yield f'{where}: "{source}" must link to a path or a list of paths{hint}'
        return
    path = source.removesuffix("/*")
    if "*" in path:
        yield f'{where}: "{source}" can only use * as a whole last part, like "folder/*"'
    elif not _is_inside(path):
        yield f'{where}: "{source}" must be a path inside the dotfiles folder'
    yield from _path_mistakes(where, destinations, paths)


def _path_mistakes(where: str, texts: list[str], paths: Paths) -> Iterator[str]:
    for text in texts:
        try:
            paths.expand(text)
        except DotError as e:
            yield f"{where}: {e}"


def _not_inside(where: str, key: str, path: str) -> str:
    return f'{where}: {key} "{path}" must be a path inside the release'


def _is_inside(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return bool(parts) and ".." not in parts and not PurePosixPath(path).is_absolute()


def _is_command(value: object) -> bool:
    """Whether it's { cmd = "..." }, for something the tool itself prints."""
    return isinstance(value, dict) and list(value) == ["cmd"] and isinstance(value["cmd"], str) and bool(value["cmd"])


def _find_loop(tools: dict[str, Tool]) -> list[str]:
    done: set[str] = set()

    def visit(name: str, trail: tuple[str, ...]) -> list[str]:
        if name in trail:
            return [*trail[trail.index(name) :], name]
        if name in tools and name not in done:
            for dep in tools[name].requires:
                if loop := visit(dep, (*trail, name)):
                    return loop
            done.add(name)
        return []

    return next((loop for name in tools if (loop := visit(name, ()))), [])


# --- entries without mistakes -----------------------------------------------------


def _method(entry: dict) -> str:
    return entry.get("method", "github-release")


def _bins(name: str, entry: dict) -> dict[str, str]:
    return _named(entry.get("bin", [] if _method(entry) == "git" or "lib" in entry else [name]))


def _skills(entry: dict) -> dict[str, str | dict]:
    return _named(entry.get("skills", []))


def _named(value: list | dict) -> dict:
    """A list of paths as a table, where each one's name is the last part of its path."""
    return {PurePosixPath(path).name: path for path in value} if isinstance(value, list) else value


def _destinations(to: object) -> object:
    return [to] if isinstance(to, str) else to


def _tool(name: str, entry: dict, paths: Paths) -> Tool:
    bins = _bins(name, entry)
    return Tool(
        name=name,
        method=_method(entry),
        description=entry.get("description", ""),
        bins=bins,
        requires=tuple(entry.get("requires", [])),
        version_command=entry.get("version_cmd", f"{next(iter(bins), name)} --version"),
        version_regex=entry.get("version_regex", VERSION),
        lib=entry.get("lib"),
        only=entry.get("only"),
        path=paths.expand(entry["path"]) if "path" in entry else None,
        elsewhere=tuple(paths.expand(folder) for folder in entry.get("elsewhere", [])),
        repo=entry.get("repo", ""),
        asset=entry.get("asset", ""),
        os=entry.get("os", {}),
        arch=entry.get("arch", {}),
        tag_prefix=entry.get("tag_prefix", ""),
        pin=entry.get("pin"),
        man=tuple(entry.get("man", [])),
        completions=entry.get("completions", {}),
        skills=_skills(entry),
        source=entry.get("source", ""),
        package=entry.get("package", name),
        with_packages=tuple(entry.get("with", [])),
        url=entry.get("url", ""),
        setup=entry.get("setup", ""),
        apt=entry.get("apt", ""),
        brew=entry.get("brew", ""),
        macos=entry.get("macos", ""),
    )


def _config(name: str, entry: dict, paths: Paths) -> Config:
    links = []
    for source, to in entry["links"].items():
        path = source.removesuffix("/*")
        links.append(LinkSpec(path, path != source, tuple(paths.expand(d) for d in _destinations(to))))
    return Config(name, entry.get("description", ""), tuple(links), tuple(entry.get("requires", [])))
