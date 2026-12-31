"""The catalog: dot.toml, in the dotfiles folder, lists the tools and the configs."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from dot.errors import DotError
from dot.paths import Paths

FILE_NAME = "dot.toml"


@dataclass(frozen=True)
class Catalog:
    tools: dict[str, dict]
    configs: dict[str, dict]


def load_catalog(folder: Path, paths: Paths) -> Catalog:
    file = folder / FILE_NAME
    try:
        data = tomllib.loads(file.read_text())
    except FileNotFoundError:
        raise DotError(f"{paths.tilde(folder)} has no {FILE_NAME}") from None
    return Catalog(data.get("tool", {}), data.get("config", {}))
