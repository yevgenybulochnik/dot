"""The command line."""

import argparse
import os
import sys
from pathlib import Path

from dot.catalog import FILE_NAME, Catalog, load_catalog
from dot.configs import (
    config_status,
    link_config,
    short_destinations,
)
from dot.errors import DotError
from dot.output import BOLD, DIM, paint, plural, print_table, say, warn
from dot.paths import Paths
from dot.state import load_profile, load_state, save_profile


def open_catalog(paths: Paths) -> Catalog:
    """The dotfiles folder is $DOT_DIR, else the one dot init saved. It never depends on the current folder."""
    if chosen := os.environ.get("DOT_DIR"):
        return load_catalog(Path(os.path.abspath(os.path.expanduser(chosen))), paths)
    if saved := load_profile(paths).dotfiles:
        return load_catalog(paths.expand(saved), paths)
    raise DotError("which folder has your dotfiles? Tell dot once, for example: dot init ~/dotfiles")


def cmd_init(args: argparse.Namespace, paths: Paths) -> int:
    folder = Path(os.path.abspath(os.path.expanduser(args.folder)))
    if not folder.is_dir():
        raise DotError(f"{paths.tilde(folder)} isn't a folder")
    catalog = load_catalog(folder, paths)
    profile = load_profile(paths)
    profile.dotfiles = paths.tilde(folder)
    save_profile(profile, paths)
    found = f"{plural(len(catalog.configs), 'config')} and {plural(len(catalog.tools), 'tool')}"
    say(f"dot now uses {paths.tilde(folder / FILE_NAME)}: {found}. See them with dot list.")
    if os.environ.get("DOT_DIR"):
        warn("DOT_DIR is set, and it's used instead of this folder")
    return 0


def cmd_list(args: argparse.Namespace, paths: Paths) -> int:
    catalog = open_catalog(paths)
    width = max(map(len, [*catalog.tools, *catalog.configs]))
    sections = [
        ("Configs", [(c.name, c.description, short_destinations(c, paths)) for c in catalog.configs.values()]),
        ("Tools", [(t.name, t.description, t.method) for t in catalog.tools.values()]),
    ]
    for i, (title, rows) in enumerate(sections):
        if i:
            say()
        say(paint(title, BOLD))
        described = max((len(description) for _, description, _ in rows), default=0)
        for name, description, detail in rows:
            say(f"  {name:<{width}}  {description:<{described}}  {paint(detail, DIM)}")
        if not rows:
            say(paint("  none", DIM))
    return 0


def cmd_status(args: argparse.Namespace, paths: Paths) -> int:
    catalog = open_catalog(paths)
    statuses = {name: config_status(catalog.configs[name], catalog, paths) for name in catalog.configs}
    rows = []
    for name, status in statuses.items():
        config = catalog.configs[name]
        rows.append([name, status.label, short_destinations(config, paths), ""])
    print_table(["CONFIG", "STATUS", "LINKS"], rows, 1)
    linked = sum(status.label.startswith("✓") for status in statuses.values())
    say(paint(f"\n{plural(len(rows), 'config')}, {linked} linked", DIM))
    return 0


def cmd_link(args: argparse.Namespace, paths: Paths) -> int:
    catalog, state, profile = open_catalog(paths), load_state(paths), load_profile(paths)
    names = list(catalog.configs) if args.all else list(dict.fromkeys(args.names))
    for name in names:
        link_config(catalog.configs[name], catalog, state, paths)
        say(f"linked {name}")
    profile.configs += names
    save_profile(profile, paths)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dot", description="Link the configs in your dotfiles into place.")
    commands = parser.add_subparsers(metavar="COMMAND")

    def add(name: str, func, help: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help, description=help[0].upper() + help[1:] + ".")
        command.set_defaults(func=func)
        return command

    p = add("init", cmd_init, f"choose the folder that has your dotfiles and {FILE_NAME}")
    p.add_argument("folder", metavar="FOLDER")
    add("list", cmd_list, f"list every config and tool in {FILE_NAME}")
    add("status", cmd_status, "show which configs are linked")
    p = add("link", cmd_link, "link configs into place")
    p.add_argument("names", nargs="*", metavar="CONFIG")
    p.add_argument("--all", action="store_true", help=f"every config in {FILE_NAME}")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        args = parser.parse_args(["status"])
    try:
        return args.func(args, Paths.from_env())
    except (DotError, OSError) as e:
        print(f"dot: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
