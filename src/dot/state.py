"""What dot remembers: state.json (what it installed and linked) and profile.toml (what this machine uses).

A file that can't be read is an error, never an empty one: saving over it would lose
the record of what dot linked and where it moved the files that were there before.
"""

import fcntl
import json
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from dot.errors import DotError
from dot.paths import Paths, replace_file


@dataclass
class Record:
    """A link dot made, and where it moved what was there before."""

    path: Path
    target: Path
    backup: Path | None = None


@dataclass
class ToolRecord:
    """A tool dot installed. It's enough to uninstall it, even once dot.toml no longer has it."""

    method: str
    version: str
    links: list[Record] = field(default_factory=list)
    package: str = ""  # uv tools: the name uv knows it by
    url: str = ""  # uv tools: the git repository it came from, if not from PyPI
    previous: str = ""  # the version before this one, for dot rollback
    folder: Path | None = None  # where its files are, if not in dot's own folder


@dataclass
class State:
    configs: dict[str, list[Record]] = field(default_factory=dict)
    tools: dict[str, ToolRecord] = field(default_factory=dict)

    def owners(self) -> dict[Path, str]:
        """Every link dot made, and what it's for: "config zsh" or "tool fzf"."""
        records = {f"config {name}": links for name, links in self.configs.items()}
        records |= {f"tool {name}": tool.links for name, tool in self.tools.items()}
        return {record.path: owner for owner, links in records.items() for record in links}


@dataclass
class Profile:
    dotfiles: str | None = None
    configs: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    hold: dict[str, str] = field(default_factory=dict)  # tools that upgrades leave alone, and their version


@contextmanager
def locked(paths: Paths) -> Iterator[None]:
    """Held from reading the state until it's saved, so two runs can't undo each other's changes."""
    paths.state.mkdir(parents=True, exist_ok=True)
    with open(paths.state / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DotError("another dot is running (or waiting for an answer): finish that one first") from None
        yield


def load_state(paths: Paths) -> State:
    file = paths.state_file
    try:
        data = json.loads(file.read_text())
        return State(
            {name: [_record(r) for r in config["links"]] for name, config in data["configs"].items()},
            {
                name: ToolRecord(
                    tool["method"],
                    tool["version"],
                    [_record(r) for r in tool["links"]],
                    tool.get("package", ""),
                    tool.get("url", ""),
                    tool.get("previous", ""),
                    Path(tool["folder"]) if "folder" in tool else None,
                )
                for name, tool in data.get("tools", {}).items()
            },
        )
    except FileNotFoundError:
        return State()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise DotError(
            f"can't read {paths.tilde(file)}, dot's record of what it installed and linked ({type(e).__name__}: {e}). "
            "Repair it, or move it away to start a new one."
        ) from None


def _record(data: dict) -> Record:
    return Record(Path(data["path"]), Path(data["target"]), Path(data["backup"]) if data["backup"] else None)


def save_state(state: State, paths: Paths) -> None:
    def links(records: list[Record]) -> list[dict]:
        return [
            {"path": str(r.path), "target": str(r.target), "backup": str(r.backup) if r.backup else None}
            for r in records
        ]

    data = {
        "configs": {name: {"links": links(records)} for name, records in state.configs.items()},
        "tools": {
            name: {"method": tool.method, "version": tool.version, "links": links(tool.links)}
            | {key: str(value) for key in ("package", "url", "previous", "folder") if (value := getattr(tool, key))}
            for name, tool in state.tools.items()
        },
    }
    replace_file(paths.state_file, json.dumps(data, indent=2, sort_keys=True) + "\n")


def load_profile(paths: Paths) -> Profile:
    file = paths.profile
    try:
        data = tomllib.loads(file.read_text())
    except FileNotFoundError:
        return Profile()
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise DotError(f"can't read {paths.tilde(file)}: {e}") from None
    if unknown := sorted(set(data) - {"dotfiles", "configs", "tools", "hold"}):
        raise DotError(f"{paths.tilde(file)} has an unknown setting: {', '.join(unknown)}")
    profile = Profile(data.get("dotfiles"), data.get("configs", []), data.get("tools", []), data.get("hold", {}))
    if not isinstance(profile.dotfiles, str | None):
        raise DotError(f"{paths.tilde(file)}: dotfiles must be a path in quotes")
    for key, names in (("configs", profile.configs), ("tools", profile.tools)):
        if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
            raise DotError(f"{paths.tilde(file)}: {key} must be a list of names in quotes")
    if not isinstance(profile.hold, dict) or not all(isinstance(version, str) for version in profile.hold.values()):
        raise DotError(f'{paths.tilde(file)}: hold must be a table of tool = "version"')
    return profile


def set_holds(names: list[str], hold: bool, paths: Paths) -> Profile:
    """Hold tools at the version they have, or let them go."""
    state, profile = load_state(paths), load_profile(paths)
    if other := [name for name in names if name not in state.tools and name not in profile.hold]:
        raise DotError(f"not installed by dot: {', '.join(other)}")
    for name in names:
        if not hold:
            profile.hold.pop(name, None)
        elif name in state.tools:
            profile.hold[name] = state.tools[name].version
    save_profile(profile, paths)
    return profile


def save_profile(profile: Profile, paths: Paths) -> None:
    def quoted(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    lines = ["# What this machine uses, written by dot. dot sync installs and links it again."]
    if profile.dotfiles:
        lines.append(f"dotfiles = {quoted(profile.dotfiles)}")
    for key, names in (("configs", profile.configs), ("tools", profile.tools)):
        lines.append(f"{key} = [{', '.join(quoted(name) for name in sorted(set(names)))}]")
    hold = [f"{quoted(name)} = {quoted(version)}" for name, version in sorted(profile.hold.items())]
    lines.append(f"hold = {{ {', '.join(hold)} }}" if hold else "hold = {}")
    replace_file(paths.profile, "\n".join(lines) + "\n")
