"""Making and removing symlinks, and keeping what was there before."""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from dot.output import say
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


def move_aside(path: Path, backups: Path, paths: Paths) -> Path:
    relative = path.relative_to(paths.home) if path.is_relative_to(paths.home) else Path(path.name)
    backup, n = backups / relative, 1
    while occupied(backup):
        backup, n = backups / relative.with_name(f"{relative.name}.{n}"), n + 1
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(path, backup)
    say(f"  moved {paths.tilde(path)} to {paths.tilde(backup)}")
    return backup


def remove_link(record: Record, paths: Paths) -> None:
    """Remove a link dot made and put back what it replaced."""
    path, backup = record.path, record.backup
    if occupied(path):
        path.unlink()
    if backup and occupied(backup):
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(backup, path)
        say(f"  put back {paths.tilde(path)}")


def apply_links(wanted: list[Link], records: list[Record], backups: Path, paths: Paths) -> None:
    """Make every wanted link, moving aside anything in the way that isn't a link dot made."""
    for link in wanted:
        record = next((r for r in records if r.path == link.path), None)
        backup = record.backup if record else None
        if not points_to(link.path, link.target):
            moved = None
            if occupied(link.path):
                moved = move_aside(link.path, backups, paths)
            make_symlink(link)
            backup = moved or backup
        if record:
            record.target, record.backup = link.target, backup
        else:
            records.append(Record(link.path, link.target, backup))
