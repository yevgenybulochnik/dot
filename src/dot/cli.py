"""The command line."""

import argparse
import os
import sys
from pathlib import Path

from dot.catalog import FILE_NAME, load_catalog
from dot.errors import DotError
from dot.output import plural, say
from dot.paths import Paths
from dot.state import Profile, save_profile


def cmd_init(args: argparse.Namespace, paths: Paths) -> int:
    folder = Path(os.path.abspath(os.path.expanduser(args.folder)))
    if not folder.is_dir():
        raise DotError(f"{paths.tilde(folder)} isn't a folder")
    catalog = load_catalog(folder, paths)
    save_profile(Profile(paths.tilde(folder)), paths)
    found = f"{plural(len(catalog.configs), 'config')} and {plural(len(catalog.tools), 'tool')}"
    say(f"dot now uses {paths.tilde(folder / FILE_NAME)}: {found}.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dot", description="Link the configs in your dotfiles into place.")
    commands = parser.add_subparsers(metavar="COMMAND", required=True)

    def add(name: str, func, help: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help, description=help[0].upper() + help[1:] + ".")
        command.set_defaults(func=func)
        return command

    p = add("init", cmd_init, f"choose the folder that has your dotfiles and {FILE_NAME}")
    p.add_argument("folder", metavar="FOLDER")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args, Paths.from_env())
    except (DotError, OSError) as e:
        print(f"dot: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
