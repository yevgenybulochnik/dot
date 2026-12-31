"""Linking configs: working out what a config wants, what's there now, and making the change."""

from dataclasses import dataclass, field
from pathlib import Path

from dot.catalog import Catalog, Config
from dot.errors import DotError
from dot.links import Link, apply_links, is_dots, is_inside, occupied, points_to, remove_link
from dot.paths import Paths
from dot.state import State, save_state
from dot.tools import is_installed

ONLY_ONE = "only one of them can be linked"


def wanted_links(config: Config, catalog: Catalog, paths: Paths) -> list[Link]:
    """Every link a config asks for. The items of a "folder/*" are looked up each time."""
    links: list[Link] = []
    for spec in config.links:
        source = catalog.folder / spec.source
        if not source.exists():
            raise DotError(f"{spec.source} isn't in {paths.tilde(catalog.folder)}")
        if not spec.each:
            links += [Link(destination, source) for destination in spec.destinations]
            continue
        if not source.is_dir():
            raise DotError(f"{spec.source} isn't a folder, so it can't be linked as {spec.source}/*")
        items = sorted(item for item in source.iterdir() if not item.name.startswith("."))
        links += [Link(folder / item.name, item) for folder in spec.destinations for item in items]
    seen: set[Path] = set()
    for link in links:
        if link.path in seen:
            raise DotError(f"two files would be linked to {paths.tilde(link.path)}")
        seen.add(link.path)
    return links


def destinations(config: Config, paths: Paths) -> list[str]:
    """Where a config's links go, as written in dot.toml."""
    return [paths.tilde(d) + ("/*" if spec.each else "") for spec in config.links for d in spec.destinations]


def missing_tools(config: Config, catalog: Catalog, paths: Paths) -> list[str]:
    return [name for name in catalog.needed_tools(config) if not is_installed(catalog.tools[name], paths)]


# --- status -----------------------------------------------------------------------


@dataclass
class ConfigStatus:
    label: str
    note: str = ""
    links: list[tuple[Link, str]] = field(default_factory=list)  # each link, and how it is now


def config_status(config: Config, catalog: Catalog, state: State, paths: Paths) -> ConfigStatus:
    name, records = config.name, state.configs.get(config.name)
    try:
        wanted = wanted_links(config, catalog, paths)
    except DotError as e:
        return ConfigStatus("! broken", str(e))

    def now(link: Link) -> str:
        if points_to(link.path, link.target):
            return "linked"
        if occupied(link.path) and not is_dots(link.path, records or []):
            return f"{describe(link.path, paths)} is there"
        return "not linked"

    links = [(link, now(link)) for link in wanted]
    unlinked = [link for link, how in links if how != "linked"]
    taken = _taken(config, wanted, state.owners(), paths)
    if records is None:
        if not wanted:
            return ConfigStatus("- not linked", "nothing to link: its folder is empty")
        if not unlinked:
            return ConfigStatus("✓ linked", "linked outside dot", links)
        if shared := taken or _wanted_twice(config, wanted, catalog, paths):
            return ConfigStatus("- not linked", shared, links)
        in_the_way = [paths.tilde(link.path) for link, how in links if how not in ("linked", "not linked")]
        return ConfigStatus("- not linked", f"{_some(in_the_way)} will be moved aside" if in_the_way else "", links)
    recorded = {(r.path, r.target) for r in records}
    if lost := [paths.tilde(link.path) for link in unlinked if (link.path, link.target) in recorded]:
        return ConfigStatus("! broken", f"{_some(lost)} no longer linked: dot link {name} repairs it", links)
    if recorded != {(link.path, link.target) for link in wanted}:
        return ConfigStatus("! changed", taken or f"dot link {name} updates its links", links)
    return ConfigStatus("✓ linked", "", links)


def _taken(config: Config, wanted: list[Link], owners: dict[Path, str], paths: Paths) -> str:
    """Why it can't be linked, if dot already linked something else in one of the same places."""
    me = f"config {config.name}"
    for link in wanted:
        if (owner := owners.get(link.path, me)) != me:
            return f"{paths.tilde(link.path)} is linked by {owner}: {ONLY_ONE}"
    return ""


def _wanted_twice(config: Config, wanted: list[Link], catalog: Catalog, paths: Paths) -> str:
    """Which other config links to one of the same places, if any does."""
    for other in catalog.configs.values():
        try:
            theirs = {link.path for link in wanted_links(other, catalog, paths)} if other is not config else set()
        except DotError:  # its own status says what's wrong
            continue
        if both := [paths.tilde(link.path) for link in wanted if link.path in theirs]:
            return f"config {other.name} links {_some(both)} too: {ONLY_ONE}"
    return ""


def config_note(status: ConfigStatus, needs: list[str]) -> str:
    return "; ".join(note for note in (status.note, needs and f"needs {', '.join(needs)}") if note)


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
    removes: list[Path] = field(default_factory=list)  # links dot made that the config no longer has
    error: str = ""

    @property
    def is_done(self) -> bool:
        return not self.removes and all(points_to(link.path, link.target) for link in self.links)


def plan_links(configs: list[Config], catalog: Catalog, state: State, paths: Paths) -> list[LinkPlan]:
    plans = []
    owners = state.owners()
    for config in configs:
        plan, me = LinkPlan(config), f"config {config.name}"
        plans.append(plan)
        records = state.configs.get(config.name, [])
        try:
            plan.links = wanted_links(config, catalog, paths)
            wanted = {link.path for link in plan.links}
            plan.removes = [r.path for r in records if r.path not in wanted]
            leaving = [path for path in plan.removes if is_dots(path, records)]
            if taken := _taken(config, plan.links, owners, paths):
                raise DotError(taken)
            for link in plan.links:
                if any(folder in leaving for folder in link.path.parents):
                    continue  # its folder is one of dot's own links, about to go
                _check_destination(link, catalog, paths)
                if occupied(link.path) and not points_to(link.path, link.target) and not is_dots(link.path, records):
                    plan.moves.append(link.path)
        except (DotError, OSError) as e:
            plan.error = str(e)
            continue
        owners |= dict.fromkeys(wanted, me)
    return plans


def _check_destination(link: Link, catalog: Catalog, paths: Paths) -> None:
    """Refuse a destination that would move aside something dot must not touch."""
    where = paths.tilde(link.path)
    for needed in (paths.home, catalog.folder, paths.state, paths.profile):
        if link.path == needed or link.path in needed.parents:
            raise DotError(f"linking to {where} would replace the whole folder: write {where}/{link.target.name}")
    if points_to(link.path, link.target):
        return
    if is_inside(link.path, catalog.folder):
        raise DotError(f"{where} is already inside {paths.tilde(catalog.folder)}: one of its folders is a link there")
    if link.target.is_file() and link.path.is_dir() and not link.path.is_symlink():
        raise DotError(f"{where} is a folder but {link.target.name} is a file: write {where}/{link.target.name}")


def link_config(plan: LinkPlan, catalog: Catalog, state: State, backups: Path, paths: Paths) -> None:
    name = plan.config.name
    records = state.configs.setdefault(name, [])
    try:
        apply_links(plan.links, records, backups, paths, dotfiles=catalog.folder)
    finally:  # what did get linked is remembered, even if the rest failed
        if not records:
            del state.configs[name]
        save_state(state, paths)


def unlink_config(name: str, state: State, paths: Paths) -> None:
    """Works from dot's record alone, so a config that's gone from dot.toml can still be unlinked."""
    records = state.configs[name]
    try:
        for record in list(records):
            remove_link(record, paths)
            records.remove(record)
    finally:
        if not records:
            del state.configs[name]
        save_state(state, paths)
