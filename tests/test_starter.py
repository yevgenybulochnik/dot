"""The dot.toml that dot init offers to create."""

import re
from pathlib import Path

import pytest

from dot.catalog import load_catalog


@pytest.fixture
def new(home) -> Path:
    """A dotfiles folder without a dot.toml."""
    (home / "new").mkdir()
    return home / "new"


@pytest.fixture
def starter(dot, new) -> str:
    dot("init", str(new), "--yes")
    return (new / "dot.toml").read_text()


def examples(text: str) -> str:
    """The examples in some of the file, without the # in front."""
    found = re.findall(r"^# \[.*(?:\n# .*)*", text, re.MULTILINE)
    return "\n\n".join(re.sub("^# ", "", example, flags=re.MULTILINE) for example in found)


def test_init_offers_to_create_it(dot, new, paths, monkeypatch):
    asked, answers = [], ["n", "y"]
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda question: asked.append(question) or answers.pop(0))
    before = paths.profile.read_text()
    assert "Nothing changed" in dot("init", str(new))
    assert not (new / "dot.toml").exists() and paths.profile.read_text() == before
    assert "created ~/new/dot.toml" in dot("init", str(new))
    assert asked == ["~/new has no dot.toml. Create one with examples? [y/N] "] * 2
    assert 'dotfiles = "~/new"' in paths.profile.read_text()


def test_a_script_has_to_ask_for_it(dot, new):
    assert "~/new has no dot.toml: add --yes to create one with examples" in dot("init", str(new), code=1)
    assert not (new / "dot.toml").exists()


def test_init_leaves_a_dot_toml_alone(dot):
    before = (dot.folder / "dot.toml").read_text()
    assert "created" not in dot("init", str(dot.folder), "--yes")
    assert (dot.folder / "dot.toml").read_text() == before


def test_it_manages_nothing_until_you_choose(dot, new, starter, paths):
    catalog = load_catalog(new, paths)
    assert not catalog.configs and not catalog.tools
    dot("status")


def test_every_example_works_on_its_own_and_with_the_rest(new, starter, paths):
    parts = [examples(part) for part in starter.split("\n# ---- ")]
    parts = [part for part in parts if part]
    assert len(parts) >= 8
    for text in [*parts, "\n\n".join(parts)]:
        (new / "dot.toml").write_text(text)
        catalog = load_catalog(new, paths)
    assert {tool.method for tool in catalog.tools.values()} == {
        "github-release",
        "download",
        "uv-tool",
        "git",
        "system",
    }


def test_it_shows_each_kind_of_skill(new, starter, paths):
    (new / "dot.toml").write_text(examples(starter))
    catalog = load_catalog(new, paths)
    assert "agents/skills" in [link.source for link in catalog.configs["agents"].links]
    assert {"marimo-pair", "herdr"} <= {name for name, tool in catalog.tools.items() if tool.skills}


def test_it_lists_the_same_settings_as_the_example(starter):
    example = (Path(__file__).parent.parent / "example/dot.toml").read_text()
    _, settings = example.split("\n\n")[0].split("\n", 1)
    assert settings in starter
