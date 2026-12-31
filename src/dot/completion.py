"""Tab completion for dot itself: what can come next on its command line."""

import argparse

from dot.errors import DotError
from dot.paths import Paths
from dot.session import open_catalog
from dot.state import load_profile, load_state

ASK = "__complete"  # what the shells run: dot __complete and the words so far, with the one to complete last


def suggest(parser: argparse.ArgumentParser, words: list[str], paths: Paths) -> dict[str, str]:
    """What could be in place of the last word, each with a description. The shell leaves out what doesn't match."""
    *before, word = words or [""]
    commands = next(action.choices for action in parser._actions if action.nargs == argparse.PARSER)
    if not before:
        if word.startswith("-"):
            return _options(parser)
        return {name: command.description for name, command in commands.items()}
    if before[0] not in commands:
        return {}
    options = {name: text for name, text in _options(commands[before[0]]).items() if name not in before}
    if word.startswith("-"):
        return options
    try:
        names = _names(before[0], paths)
    except DotError, OSError:  # a mistake in dot.toml, for example: running the command says what it is
        names = {}
    given = {word.split("@")[0] for word in before[1:]}
    if before[0] == "versions" and given & set(names):
        names = {}  # it takes only one
    return {name: " ".join(text.split()) for name, text in names.items() if name not in given} or options


def _options(parser: argparse.ArgumentParser) -> dict[str, str]:
    return {action.option_strings[-1]: action.help or "" for action in parser._actions if action.option_strings}


def _names(command: str, paths: Paths) -> dict[str, str]:
    """The configs and tools a command can work on."""
    if command == "unlink":
        return dict.fromkeys(load_state(paths).configs, "")
    if command == "unhold":
        return {name: f"held at {version}" for name, version in load_profile(paths).hold.items()}
    if command in ("outdated", "upgrade", "rollback", "hold", "uninstall"):
        return {name: tool.version for name, tool in load_state(paths).tools.items()}
    if command not in ("status", "link", "install", "versions"):
        return {}
    catalog = open_catalog(paths)
    configs = {name: config.description for name, config in catalog.configs.items()}
    tools = {name: tool.description for name, tool in catalog.tools.items()}
    return {"status": configs | tools, "link": configs}.get(command, tools)
