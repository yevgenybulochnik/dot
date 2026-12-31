"""Everything a command works with, loaded together."""

import os
from dataclasses import dataclass
from pathlib import Path

from dot.catalog import Catalog, load_catalog
from dot.errors import DotError
from dot.paths import Paths
from dot.state import Profile, State, load_profile, load_state


@dataclass
class Session:
    paths: Paths
    catalog: Catalog
    state: State
    profile: Profile


def open_catalog(paths: Paths) -> Catalog:
    """The dotfiles folder is $DOT_DIR, else the one dot init saved. It never depends on the current folder."""
    if chosen := os.environ.get("DOT_DIR"):
        return load_catalog(Path(os.path.abspath(os.path.expanduser(chosen))), paths)
    if saved := load_profile(paths).dotfiles:
        return load_catalog(paths.expand(saved), paths)
    raise DotError("which folder has your dotfiles? Tell dot once, for example: dot init ~/dotfiles")


def open_session(paths: Paths) -> Session:
    return Session(paths, open_catalog(paths), load_state(paths), load_profile(paths))
