"""Looking at symlinks."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Link:
    path: Path  # where the link goes
    target: Path  # the file or folder in the dotfiles folder


def points_to(path: Path, target: Path) -> bool:
    return path.is_symlink() and path.readlink() == target
