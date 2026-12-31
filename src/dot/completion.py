"""Tab completion for dot itself: what can come next on its command line."""

import argparse

from dot.errors import DotError
from dot.links import occupied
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


# --- the shells -------------------------------------------------------------------

MADE_BY_DOT = "Tab completion for dot, saved by dot init. It asks dot what can come next."

ZSH = f"""#compdef dot
# {MADE_BY_DOT}
_dot() {{
    if (( CURRENT > 2 )) && [[ $words[2] == init ]]; then
        _directories
        return
    fi
    local line
    local -a found
    for line in "${{(@f)$(command dot {ASK} "${{(@Q)words[2,CURRENT]}}" 2>/dev/null)}}"; do
        [[ -n $line ]] && found+=("${{line%%$'\\t'*}}:${{line#*$'\\t'}}")
    done
    _describe dot found
}}
if [[ $funcstack[1] == _dot ]]; then
    _dot "$@"
else
    compdef _dot dot
fi
"""

BASH = f"""# {MADE_BY_DOT}
_dot() {{
    local IFS=$'\\n'
    COMPREPLY=()
    if [ "$COMP_CWORD" -gt 1 ] && [ "${{COMP_WORDS[1]}}" = init ]; then
        compopt -o dirnames
        return
    fi
    local found=$(command dot {ASK} "${{COMP_WORDS[@]:1:COMP_CWORD}}" 2>/dev/null | cut -f1)
    COMPREPLY=($(compgen -W "$found" -- "${{COMP_WORDS[COMP_CWORD]}}"))
}}
complete -F _dot dot
"""


def save_for_shells(paths: Paths) -> None:
    """Put the scripts where zsh and bash look for them, unless there's one that isn't dot's."""
    for file, script in ((paths.zsh_completions / "_dot", ZSH), (paths.bash_completions / "dot", BASH)):
        if not occupied(file) or (file.is_file() and MADE_BY_DOT in file.read_text(errors="replace")):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(script)


def fpath_hint(paths: Paths) -> str:
    """What .zshrc still needs before zsh finds completions. Without a .zshrc there's nobody to tell."""
    zshrc, folder = paths.home / ".zshrc", paths.zsh_completions
    if not zshrc.is_file() or folder.name in zshrc.read_text(errors="replace"):
        return ""
    return f"zsh completions are in {paths.tilde(folder)}: add that to fpath in .zshrc, before compinit."
