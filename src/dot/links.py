"""Making and removing symlinks, and keeping what was there before."""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from dot.errors import DotError
from dot.output import say, warn
from dot.paths import Paths
from dot.state import Record


@dataclass(frozen=True)
class Link:
    path: Path  # where the link goes
    target: Path  # the file or folder in the dotfiles folder


def occupied(path: Path) -> bool:
    return path.is_symlink() or path.exists()


def real_place(path: Path) -> Path:
    """Where a path really is, following links in its folder but not the path itself."""
    return Path(os.path.realpath(path.parent), path.name)


def points_to(path: Path, target: Path) -> bool:
    """Whether path is a link to target, however the link is written (relative, or through another link)."""
    return path.is_symlink() and real_place(path.parent / os.readlink(path)) == real_place(target)


def is_dots(path: Path, records: list[Record]) -> bool:
    """Whether what's at path is still a link dot made."""
    return any(r.path == path and points_to(path, r.target) for r in records)


def is_inside(path: Path, folder: Path) -> bool:
    """Whether path is really in folder, for example because one of its parents is a link into it."""
    return real_place(path).is_relative_to(os.path.realpath(folder))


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
    """Remove a link dot made and put back what it replaced; leave anything else that's there now."""
    path, backup = record.path, record.backup
    if points_to(path, record.target):
        path.unlink()
    elif occupied(path):
        kept = f" (what dot moved aside is still at {paths.tilde(backup)})" if backup else ""
        warn(f"left {paths.tilde(path)} alone: it isn't dot's link any more{kept}")
        return
    if backup and occupied(backup):
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(backup, path)
        say(f"  put back {paths.tilde(path)}")


def apply_links(
    wanted: list[Link], records: list[Record], backups: Path, paths: Paths, dotfiles: Path | None = None
) -> None:
    """Make every wanted link, moving aside anything in the way that isn't a link dot made.

    Links dot made before but no longer wants go first, and what they replaced is put back.
    `records` is updated after each link, so it's right even if a later one fails.
    """
    paths_wanted = {link.path for link in wanted}
    for record in [r for r in records if r.path not in paths_wanted]:
        remove_link(record, paths)
        records.remove(record)
    for link in wanted:
        record = next((r for r in records if r.path == link.path), None)
        backup = record.backup if record else None
        if not points_to(link.path, link.target):
            if dotfiles and is_inside(link.path, dotfiles):  # moving it aside would move the dotfiles
                raise DotError(f"{paths.tilde(link.path)} is already inside {paths.tilde(dotfiles)}")
            moved = None
            if occupied(link.path) and not is_dots(link.path, records):
                moved = move_aside(link.path, backups, paths)
            try:
                make_symlink(link)
            except BaseException:
                if moved:
                    shutil.move(moved, link.path)
                raise
            if moved and backup and occupied(backup):
                say(f"  an earlier copy is still at {paths.tilde(backup)}")
            backup = moved or backup
        if record:
            record.target, record.backup = link.target, backup
        else:
            records.append(Record(link.path, link.target, backup))
