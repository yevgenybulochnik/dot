"""What dot remembers: state.json (what it linked) and profile.toml (what this machine uses)."""

import fcntl
import json
import os
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from dot.errors import DotError
from dot.paths import Paths


@dataclass
class Record:
    """A link dot made, and where it moved what was there before."""

    path: Path
    target: Path
    backup: Path | None = None


@dataclass
class State:
    configs: dict[str, list[Record]] = field(default_factory=dict)


@dataclass
class Profile:
    dotfiles: str | None = None
    configs: list[str] = field(default_factory=list)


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


def _replace(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text(text)
    os.replace(tmp, path)


def load_state(paths: Paths) -> State:
    file = paths.state_file
    try:
        configs = json.loads(file.read_text())["configs"]
        return State({name: [_record(r) for r in config["links"]] for name, config in configs.items()})
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        return State()


def _record(data: dict) -> Record:
    return Record(Path(data["path"]), Path(data["target"]), Path(data["backup"]) if data["backup"] else None)


def save_state(state: State, paths: Paths) -> None:
    configs = {
        name: {
            "links": [
                {"path": str(r.path), "target": str(r.target), "backup": str(r.backup) if r.backup else None}
                for r in records
            ]
        }
        for name, records in state.configs.items()
    }
    _replace(paths.state_file, json.dumps({"configs": configs}, indent=2, sort_keys=True) + "\n")


def load_profile(paths: Paths) -> Profile:
    file = paths.profile
    try:
        data = tomllib.loads(file.read_text())
    except OSError, ValueError:
        return Profile()
    return Profile(data.get("dotfiles"), data.get("configs", []))


def save_profile(profile: Profile, paths: Paths) -> None:
    def quoted(value: str) -> str:
        return f'"{value}"'

    lines = ["# What this machine uses, written by dot."]
    if profile.dotfiles:
        lines.append(f"dotfiles = {quoted(profile.dotfiles)}")
    lines.append(f"configs = [{', '.join(quoted(c) for c in sorted(set(profile.configs)))}]")
    _replace(paths.profile, "\n".join(lines) + "\n")
