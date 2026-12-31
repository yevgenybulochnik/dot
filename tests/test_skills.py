"""Agent skills that come with a tool: linked where Claude Code, opencode and pi look for them."""

import os

import pytest
from fake_github import DEMO, demo, program, row, tar

SKILL = "---\nname: pair\ndescription: how to pair\n---\n"
PAIR = '[tool.pair]\nmethod = "git"\nrepo = "me/pair"\nskills = ["skills/pair"]\n'


def skill(home, name: str = "pair") -> str:
    """The skill as Claude Code reads it, after checking that the others read the same one."""
    claude, others = (home / folder / name for folder in (".claude/skills", ".agents/skills"))
    assert os.path.realpath(claude) == os.path.realpath(others)
    return (claude / "SKILL.md").read_text()


def skills(home) -> list[str]:
    """What's in both folders, broken links too."""
    return sorted(str(p.relative_to(home)) for d in (".claude", ".agents") for p in (home / d).glob("skills/*"))


@pytest.fixture
def pair(dot, repo, github):
    """dot with a skill from a git repository, which has releases v1.0 and v1.1."""
    repo.folder.rename(repo.folder.with_name("pair.git"))
    repo.folder = repo.folder.with_name("pair.git")
    (repo.folder / "skills/pair").mkdir(parents=True)
    for tag in ("v2.0", "v2.1"):
        (repo.folder / "skills/pair/SKILL.md").write_text(f"{SKILL}{tag}\n")
        repo.commit(tag, tag)
    github.release("me/pair", "v2.1", {})
    dot.toml(PAIR)
    return dot


def test_skills_in_a_checkout(pair, home):
    pair("install", "pair@2.0", "--yes")
    assert skill(home) == f"{SKILL}v2.0\n" and "2.0" in row(pair, "pair")
    pair("unhold", "pair")
    pair("upgrade", "pair", "--yes")
    assert skill(home) == f"{SKILL}v2.1\n"
    pair("uninstall", "pair", "--yes")
    assert skills(home) == []


def test_a_skill_already_there_is_put_back(pair, home):
    mine = home / ".claude/skills/pair"
    mine.mkdir(parents=True)
    (mine / "SKILL.md").write_text("mine")
    (mine.parent / "other").mkdir()
    out = pair("install", "pair", "--yes")
    assert "Moved aside first (dot uninstall puts them back)\n  ~/.claude/skills/pair (" in out
    assert skill(home) == f"{SKILL}v2.1\n"
    pair("uninstall", "pair", "--yes")
    assert (mine / "SKILL.md").read_text() == "mine" and skills(home) == [".claude/skills/other", ".claude/skills/pair"]


def test_a_skill_from_a_config_is_not_replaced(pair, home):
    pair.files("skills/pair/SKILL.md")
    pair.toml(PAIR + '[config.agents]\nlinks = { "skills/*" = "~/.claude/skills" }\n')
    pair("link", "agents", "--yes")
    assert "~/.claude/skills/pair is already linked by config agents" in pair("install", "pair", "--yes", code=1)
    assert (home / ".claude/skills/pair/SKILL.md").read_text() == "dotfiles skills/pair/SKILL.md\n"


def test_a_skill_that_moved(pair, home, repo, github):
    pair("install", "pair", "--yes")
    repo.git("mv", "skills/pair", "skills/pairing")
    repo.commit("moved", "v2.2")
    github.release("me/pair", "v2.2", {})
    out = pair("upgrade", "pair", "--yes")
    assert "warning: pair has no skill pair: there's no SKILL.md in skills/pair" in out and skills(home) == []


def test_skills_in_a_release_or_at_the_top_of_a_repository(pair, home, repo, github):
    files = {"demo": program("demo 1.2"), "docs/skill/SKILL.md": SKILL.encode()}
    github.release("me/demo", "v1.2", {"demo-1.2-linux-amd64.tar.gz": tar(files)})
    pair.toml(DEMO + 'skills = { guide = "docs/skill" }\n' + PAIR.replace('["skills/pair"]', '{ top = "." }'))
    (repo.folder / "SKILL.md").write_text(SKILL)
    repo.commit("a skill at the top", "v2.2")
    github.release("me/pair", "v2.2", {})
    pair("install", "demo", "pair", "--yes")
    assert skill(home, "guide") == skill(home, "top") == SKILL
    github.release("me/demo", "v1.3", demo("1.3"))  # one without the skill
    assert "demo has no skill guide" in pair("upgrade", "demo", "--yes")
    pair("rollback", "demo", "--yes")
    assert skill(home, "guide") == SKILL


# --- skills a program prints ------------------------------------------------------

PRINTS = DEMO + 'skills = { demo = { cmd = "demo --skill" } }\n'


def with_skill(version: str) -> dict[str, bytes]:
    """A release of a demo that prints its skill."""
    prints = (
        f'#!/bin/sh\nif [ "$1" = --skill ]; then cat <<END\n{SKILL}{version}\nEND\nelse echo "demo {version}"; fi\n'
    )
    return {f"demo-{version}-linux-amd64.tar.gz": tar({"demo": prints.encode()})}


def test_a_skill_the_program_prints(ready, home, github):
    ready.toml(PRINTS)
    for version in ("2.0", "2.1"):
        github.release("me/demo", f"v{version}", with_skill(version))
    ready("install", "demo@2.0", "--yes")
    assert skill(home, "demo") == f"{SKILL}2.0\n"
    ready("install", "demo@2.1", "--yes")
    assert skill(home, "demo") == f"{SKILL}2.1\n"
    ready("rollback", "demo", "--yes")
    assert skill(home, "demo") == f"{SKILL}2.0\n"
    ready("uninstall", "demo", "--yes")
    assert skills(home) == []


def test_a_program_that_prints_no_skill(ready, home):
    ready.toml(PRINTS)  # demo 1.1 prints its version, whatever it's asked
    out = ready("install", "demo", "--yes")
    assert "warning: demo has no skill demo: demo --skill didn't print one" in out and skills(home) == []
    ready.toml(PRINTS.replace("demo --skill", "nope"))
    assert "warning: demo has no skill demo: " in ready("install", "demo@1.0", "--yes") and skills(home) == []


# --- when dot.toml changes --------------------------------------------------------


def test_changing_the_skills_of_an_installed_tool(ready, home, github):
    github.release("me/demo", "v2.0", with_skill("2.0"))
    ready("install", "demo", "--yes")
    ready.toml(PRINTS)
    note = "its skills aren't linked as in dot.toml: dot install demo changes that"
    assert "✓ latest" in row(ready, "demo") and note in row(ready, "demo")
    assert "relink   demo  links its skills as in dot.toml" in ready("sync", "--yes")
    assert skill(home, "demo") == f"{SKILL}2.0\n" and note not in row(ready, "demo")
    assert "Everything is in place" in ready("sync")

    (home / ".agents/skills/demo").unlink()
    assert note in row(ready, "demo")
    ready("install", "demo", "--yes")
    assert skill(home, "demo") == f"{SKILL}2.0\n"

    ready.toml(PRINTS.replace("demo = {", "renamed = {"))
    ready("install", "demo", "--yes")
    assert skills(home) == [".agents/skills/renamed", ".claude/skills/renamed"]
    ready.toml(DEMO)
    assert note in row(ready, "demo")
    ready("install", "demo", "--yes")
    assert skills(home) == [] and note not in row(ready, "demo")


def test_a_command_that_prints_no_skill_is_only_tried_again_once_it_changes(ready, home, github):
    github.release("me/demo", "v2.0", with_skill("2.0"))
    ready.toml(PRINTS.replace("--skill", "--skil"))
    assert "didn't print one" in ready("install", "demo", "--yes")
    assert "aren't linked" not in row(ready, "demo") and "Everything is in place" in ready("sync")
    ready.toml(PRINTS)
    ready("install", "demo", "--yes")
    assert skill(home, "demo") == f"{SKILL}2.0\n"
