"""Tab completion for dot's own command line."""

import shutil
import subprocess
import sys

import pytest
from fake_github import DEMO

TOOLS = '[tool.b]\ndescription = "the b\\ntool"\nmethod = "system"\n[tool.c]\nmethod = "system"\n'


@pytest.fixture
def suggest(dot):
    """What dot suggests for the last word, as {suggestion: description}."""

    def suggest(*words: str) -> dict[str, str]:
        return dict(line.split("\t") for line in dot("__complete", *words).splitlines())

    return suggest


def test_commands_and_options(suggest):
    commands = suggest("")
    assert commands["link"] == "Link configs into place, moving aside what's there."
    assert {"init", "status", "sync"} <= set(commands) and "__complete" not in commands
    assert "--help" in suggest("-") and "link" not in suggest("-")
    assert suggest("install", "--")["--all"] == "every tool in dot.toml"
    assert "--all" not in suggest("install", "--all", "--")
    assert "--system" in suggest("sync", "")  # it has nothing else to suggest


def test_names_from_dot_toml(dot, suggest):
    dot.toml('[config.zsh]\ndescription = "my shell"\nlinks = { ".zshrc" = "~/.zshrc" }\n' + TOOLS)
    assert suggest("install", "") == {"b": "the b tool", "c": ""}
    assert suggest("link", "") == {"zsh": "my shell"}
    assert list(suggest("status", "")) == ["zsh", "b", "c"]
    assert list(suggest("install", "b@1.0", "--yes", "")) == ["c"]
    assert list(suggest("versions", "")) == ["b", "c"] and "b" not in suggest("versions", "c", "")
    assert "b" not in suggest("nope", "")


def test_names_of_what_is_there(ready, dot, suggest):
    dot.toml(DEMO + TOOLS + '[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\n')
    assert "demo" not in suggest("uninstall", "") and "zsh" not in suggest("unlink", "")
    dot("install", "demo", "--yes")
    dot("link", "zsh")
    for command in ("upgrade", "outdated", "rollback", "hold", "uninstall"):
        assert suggest(command, "") == {"demo": "1.1"}
    assert "demo" not in suggest("unhold", "")
    dot("hold", "demo")
    assert suggest("unhold", "") == {"demo": "held at 1.1"}
    dot.toml("[tool.demo")  # what's installed doesn't depend on it
    assert list(suggest("uninstall", "")) == ["demo"] and list(suggest("unlink", "")) == ["zsh"]
    assert "demo" not in suggest("install", "") and "install" in suggest("")


@pytest.fixture
def command(home) -> None:
    """dot as a command that a shell can run."""
    file = home / ".local/bin/dot"
    file.parent.mkdir(parents=True)
    file.write_text(f"#!{sys.executable}\nimport sys\nfrom dot.cli import main\nsys.exit(main())\n")
    file.chmod(0o755)


# Runs the function the way each shell does, and prints what it would show.
ASK_ZSH = """
compdef() { :; }
_describe() { print -l -- "${(@P)2}"; }
_directories() { print directories; }
source ~/.local/share/zsh/site-functions/_dot
words=(dot "$@") CURRENT=$(( $# + 1 ))
_dot
"""
ASK_BASH = """
source ~/.local/share/bash-completion/completions/dot
compopt() { echo "${@: -1}"; }
COMP_WORDS=(dot "$@") COMP_CWORD=$#
_dot
printf '%s\\n' "${COMPREPLY[@]}"
"""


@pytest.mark.parametrize(
    ("shell", "script", "names", "options", "folders"),
    [
        ("zsh", ASK_ZSH, ["b:the b tool", "c:"], ["--no-deps:leave out the tools these require"], ["directories"]),
        ("bash", ASK_BASH, ["b", "c"], ["--no-deps"], ["dirnames", ""]),
    ],
)
def test_the_shells_ask_dot(dot, command, shell, script, names, options, folders):
    if not shutil.which(shell):
        pytest.skip(f"no {shell} here")

    def ask(*words: str) -> list[str]:
        quiet = ["-f"] if shell == "zsh" else ["--norc"]
        run = subprocess.run([shell, *quiet, "-c", script, shell, *words], capture_output=True, text=True, check=True)
        assert not run.stderr
        return run.stdout.removesuffix("\n").split("\n")

    dot.toml(TOOLS)
    assert ask("install", "") == names
    assert options[0] in ask("install", "b", "--no")
    assert ask("init", "") == folders


def test_init_saves_what_the_shells_load(dot, home):
    zsh, bash = home / ".local/share/zsh/site-functions/_dot", home / ".local/share/bash-completion/completions/dot"
    assert zsh.read_text().startswith("#compdef dot\n") and "complete" in bash.read_text()
    zsh.write_text("mine\n")
    bash.write_text(bash.read_text() + "# from an older dot\n")
    dot("init", str(dot.folder))
    assert zsh.read_text() == "mine\n" and "older" not in bash.read_text()

    (home / ".zshrc").write_text("compinit\n")
    assert "add that to fpath in .zshrc, before compinit" in dot("init", str(dot.folder))
    (home / ".zshrc").write_text("fpath=(~/.local/share/zsh/site-functions $fpath)\ncompinit\n")
    assert "fpath" not in dot("init", str(dot.folder))
