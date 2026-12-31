"""Linking configs: working out what a config wants, what's there now, and making the change."""

from dataclasses import dataclass, field
from pathlib import Path

from dot.catalog import Catalog, Config
from dot.links import Link, apply_links, occupied, points_to, remove_link
from dot.paths import Paths
from dot.state import Record, State, save_state


def wanted_links(config: Config, catalog: Catalog) -> list[Link]:
    return [Link(spec.destination, catalog.folder / spec.source) for spec in config.links]


def destinations(config: Config, paths: Paths) -> list[str]:
    return [paths.tilde(spec.destination) for spec in config.links]


def _is_dots(path: Path, records: list[Record]) -> bool:
    """Whether what's at path is still a link dot made."""
    return any(r.path == path and points_to(path, r.target) for r in records)


# --- status -----------------------------------------------------------------------


@dataclass
class ConfigStatus:
    label: str
    note: str = ""
    links: list[tuple[Link, str]] = field(default_factory=list)  # each link, and how it is now


def config_status(config: Config, catalog: Catalog, state: State, paths: Paths) -> ConfigStatus:
    name, records = config.name, state.configs.get(config.name)
    wanted = wanted_links(config, catalog)

    def now(link: Link) -> str:
        if points_to(link.path, link.target):
            return "linked"
        if occupied(link.path) and not _is_dots(link.path, records or []):
            return f"{describe(link.path, paths)} is there"
        return "not linked"

    links = [(link, now(link)) for link in wanted]
    unlinked = [link for link, how in links if how != "linked"]
    if records is None:
        if not unlinked:
            return ConfigStatus("✓ linked", "linked outside dot", links)
        in_the_way = [paths.tilde(link.path) for link, how in links if how not in ("linked", "not linked")]
        return ConfigStatus("- not linked", f"{_some(in_the_way)} will be moved aside" if in_the_way else "", links)
    recorded = {(r.path, r.target) for r in records}
    if lost := [paths.tilde(link.path) for link in unlinked if (link.path, link.target) in recorded]:
        return ConfigStatus("! broken", f"{_some(lost)} no longer linked: dot link {name} repairs it", links)
    if recorded != {(link.path, link.target) for link in wanted}:
        return ConfigStatus("! changed", f"dot link {name} updates its links", links)
    return ConfigStatus("✓ linked", "", links)


def _some(items: list[str], most: int = 2) -> str:
    more = len(items) - most
    return ", ".join(items[:most]) + (f" and {more} more" if more > 0 else "")


def short_destinations(config: Config, paths: Paths) -> str:
    return _some(destinations(config, paths))


def describe(path: Path, paths: Paths) -> str:
    if path.is_symlink():
        return f"a link to {paths.tilde(path.readlink())}"
    return "a folder" if path.is_dir() else "a file"


# --- linking ----------------------------------------------------------------------


@dataclass
class LinkPlan:
    config: Config
    links: list[Link] = field(default_factory=list)
    moves: list[Path] = field(default_factory=list)  # in the way: moved aside first

    @property
    def is_done(self) -> bool:
        return all(points_to(link.path, link.target) for link in self.links)


def plan_links(configs: list[Config], catalog: Catalog, state: State, paths: Paths) -> list[LinkPlan]:
    plans = []
    for config in configs:
        plan = LinkPlan(config)
        plans.append(plan)
        records = state.configs.get(config.name, [])
        plan.links = wanted_links(config, catalog)
        for link in plan.links:
            if occupied(link.path) and not points_to(link.path, link.target) and not _is_dots(link.path, records):
                plan.moves.append(link.path)
    return plans


def link_config(plan: LinkPlan, state: State, backups: Path, paths: Paths) -> None:
    records = state.configs.setdefault(plan.config.name, [])
    apply_links(plan.links, records, backups, paths)
    save_state(state, paths)


def unlink_config(name: str, state: State, paths: Paths) -> None:
    """Works from dot's record alone, so a config that's gone from dot.toml can still be unlinked."""
    for record in state.configs.pop(name):
        remove_link(record, paths)
    save_state(state, paths)
