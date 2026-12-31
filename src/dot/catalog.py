"""The catalog: dot.toml, in the dotfiles folder, lists the tools and the configs."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from dot.errors import DotError
from dot.paths import Paths

FILE_NAME = "dot.toml"


@dataclass(frozen=True)
class Tool:
    name: str
    method: str
    description: str


@dataclass(frozen=True)
class LinkSpec:
    """One line of a config's links."""

    source: str  # a path in the dotfiles folder
    destination: Path


@dataclass(frozen=True)
class Config:
    name: str
    description: str
    links: tuple[LinkSpec, ...]


@dataclass(frozen=True)
class Catalog:
    folder: Path  # the dotfiles folder
    tools: dict[str, Tool]
    configs: dict[str, Config]


def load_catalog(folder: Path, paths: Paths) -> Catalog:
    file = folder / FILE_NAME
    try:
        data = tomllib.loads(file.read_text())
    except FileNotFoundError:
        raise DotError(f"{paths.tilde(folder)} has no {FILE_NAME}") from None
    tools = {name: _tool(name, entry) for name, entry in data.get("tool", {}).items()}
    configs = {name: _config(name, entry, paths) for name, entry in data.get("config", {}).items()}
    return Catalog(folder, tools, configs)


def _tool(name: str, entry: dict) -> Tool:
    return Tool(name, entry.get("method", "github-release"), entry.get("description", ""))


def _config(name: str, entry: dict, paths: Paths) -> Config:
    links = tuple(LinkSpec(source, paths.expand(to)) for source, to in entry["links"].items())
    return Config(name, entry.get("description", ""), links)
