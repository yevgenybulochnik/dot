"""Linking configs: working out what a config wants, what's there now, and making the change."""

from dataclasses import dataclass

from dot.catalog import Catalog, Config
from dot.links import Link, apply_links, points_to, remove_link
from dot.paths import Paths
from dot.state import State, save_state


def wanted_links(config: Config, catalog: Catalog) -> list[Link]:
    return [Link(spec.destination, catalog.folder / spec.source) for spec in config.links]


# --- status -----------------------------------------------------------------------


@dataclass
class ConfigStatus:
    label: str


def config_status(config: Config, catalog: Catalog, paths: Paths) -> ConfigStatus:
    if all(points_to(link.path, link.target) for link in wanted_links(config, catalog)):
        return ConfigStatus("✓ linked")
    return ConfigStatus("- not linked")


def short_destinations(config: Config, paths: Paths) -> str:
    return ", ".join(paths.tilde(link.destination) for link in config.links)


# --- linking ----------------------------------------------------------------------


def link_config(config: Config, catalog: Catalog, state: State, paths: Paths) -> None:
    apply_links(wanted_links(config, catalog), state.configs.setdefault(config.name, []), paths)
    save_state(state, paths)


def unlink_config(name: str, state: State, paths: Paths) -> None:
    for record in state.configs.pop(name):
        remove_link(record)
    save_state(state, paths)
