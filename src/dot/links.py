"""Making and removing symlinks."""

import os
from dataclasses import dataclass
from pathlib import Path

from dot.errors import DotError
from dot.paths import Paths
from dot.state import Record


@dataclass(frozen=True)
class Link:
    path: Path  # where the link goes
    target: Path  # the file or folder in the dotfiles folder


def occupied(path: Path) -> bool:
    return path.is_symlink() or path.exists()


def points_to(path: Path, target: Path) -> bool:
    return path.is_symlink() and path.readlink() == target


def make_symlink(link: Link) -> None:
    link.path.parent.mkdir(parents=True, exist_ok=True)
    tmp = link.path.with_name(f".{link.path.name}.dot-{os.getpid()}")
    tmp.unlink(missing_ok=True)
    os.symlink(link.target, tmp)
    os.replace(tmp, link.path)  # atomic: the link is never missing


def remove_link(record: Record) -> None:
    if occupied(record.path):
        record.path.unlink()


def apply_links(wanted: list[Link], records: list[Record], paths: Paths) -> None:
    """Make every wanted link."""
    for link in wanted:
        if not points_to(link.path, link.target):
            if occupied(link.path):
                raise DotError(f"{paths.tilde(link.path)} is already there")
            make_symlink(link)
        record = Record(link.path, link.target)
        if record not in records:
            records.append(record)
