"""Tab completion for dot's own command line."""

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
