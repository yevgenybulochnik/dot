"""Linking configs: working out what a config wants, and what's there now."""

from dataclasses import dataclass

from dot.catalog import Catalog, Config
from dot.links import Link, points_to
from dot.paths import Paths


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
