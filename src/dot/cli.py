"""The command line."""

import argparse
import sys

from dot.errors import DotError
from dot.paths import Paths


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dot", description="Link the configs in your dotfiles into place.")
    commands = parser.add_subparsers(metavar="COMMAND", required=True)

    def add(name: str, func, help: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help, description=help[0].upper() + help[1:] + ".")
        command.set_defaults(func=func)
        return command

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
