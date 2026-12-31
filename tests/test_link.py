import os

import pytest

from dot import links as links_module

AGENTS = """
[config.agents.links]
"agents/AGENTS.md" = ["~/.claude/CLAUDE.md", "{config}/opencode/AGENTS.md", "~/.pi/agent/AGENTS.md"]
"agents/skills/*" = ["~/.claude/skills", "~/.agents/skills"]
"""


def state_of(dot, name: str) -> str:
    """A config's line in dot status."""
    return next(line for line in dot("status").splitlines() if line.startswith(name))


def test_link_and_unlink(dot, home, paths):
    assert "- not linked" in state_of(dot, "zsh")
    dot("link", "zsh")
    assert (home / ".zshrc").readlink() == dot.folder / ".zshrc"
    assert "✓ linked" in state_of(dot, "zsh")
    assert 'configs = ["zsh"]' in paths.profile.read_text()
    assert "already linked" in dot("link", "zsh")
    dot("unlink", "zsh", "--yes")
    assert not links_module.occupied(home / ".zshrc")
    assert "configs = []" in paths.profile.read_text()


def test_what_was_there_is_moved_aside_and_put_back(dot, home):
    (home / ".zshrc").write_text("mine\n")
    assert "~/.zshrc will be moved aside" in dot("status")
    assert "pass --yes" in dot("link", "zsh", code=1)  # no terminal to ask on
    assert (home / ".zshrc").read_text() == "mine\n"
    assert "~/.zshrc (a file)" in dot("link", "zsh", "--yes")
    assert (home / ".zshrc").is_symlink()
    dot("unlink", "zsh", "--yes")
    assert not (home / ".zshrc").is_symlink()
    assert (home / ".zshrc").read_text() == "mine\n"


def test_saying_no_changes_nothing(dot, home, monkeypatch):
    (home / ".zshrc").write_text("mine\n")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert "Nothing changed" in dot("link", "zsh")
    assert not (home / ".zshrc").is_symlink()


def test_relative_link_made_by_hand_counts_as_linked(dot, home):
    os.symlink("dotfiles/.zshrc", home / ".zshrc")
    assert "linked outside dot" in state_of(dot, "zsh")
    assert "moved" not in dot("link", "zsh")
    assert os.readlink(home / ".zshrc") == "dotfiles/.zshrc"


def test_link_the_user_repointed_is_kept_as_a_backup(dot, home):
    dot("link", "zsh")
    (home / ".zshrc").unlink()
    (home / ".zshrc").symlink_to(home / "other")
    assert "! broken" in state_of(dot, "zsh")
    dot("link", "zsh", "--yes")
    assert (home / ".zshrc").readlink() == dot.folder / ".zshrc"
    dot("unlink", "zsh", "--yes")
    assert (home / ".zshrc").readlink() == home / "other"


def test_unlink_leaves_a_file_that_replaced_the_link(dot, home):
    dot("link", "zsh")
    (home / ".zshrc").unlink()
    (home / ".zshrc").write_text("written by some app\n")
    assert "isn't dot's link any more" in dot("unlink", "zsh", "--yes")
    assert (home / ".zshrc").read_text() == "written by some app\n"


def test_moving_the_dotfiles_folder(dot, home):
    dot("link", "zsh")
    moved = dot.folder.rename(home / "elsewhere")
    assert "has no dot.toml" in dot("status", code=1)
    dot("init", str(moved))
    assert "! changed" in state_of(dot, "zsh")
    assert "moved" not in dot("link", "zsh")
    assert (home / ".zshrc").read_text() == "dotfiles .zshrc\n"


def test_config_gone_from_the_catalog_can_be_unlinked(dot, home):
    dot("link", "zsh")
    dot.toml("")
    assert "dot unlink zsh" in dot("status")
    (dot.folder / "dot.toml").unlink()
    dot("unlink", "zsh", "--yes")
    assert not links_module.occupied(home / ".zshrc")


def test_agents(dot, home):
    dot.files("agents/AGENTS.md", "agents/skills/one/SKILL.md", "agents/skills/.DS_Store")
    dot.toml(AGENTS)
    theirs = home / ".claude/skills/rex/SKILL.md"
    theirs.parent.mkdir(parents=True)
    theirs.write_text("not dot's\n")
    dot("link", "agents")
    for path in (".claude/CLAUDE.md", ".config/opencode/AGENTS.md", ".pi/agent/AGENTS.md"):
        assert (home / path).readlink() == dot.folder / "agents/AGENTS.md"
    assert sorted(p.name for p in (home / ".claude/skills").iterdir()) == ["one", "rex"]
    assert (home / ".agents/skills/one").readlink() == dot.folder / "agents/skills/one"
    assert "~/.agents/skills/one -> agents/skills/one  linked" in dot("status", "agents")

    dot.files("agents/skills/two/SKILL.md")  # a new skill
    assert "! changed" in state_of(dot, "agents")
    dot("link", "agents")
    assert "✓ linked" in state_of(dot, "agents")
    assert (home / ".claude/skills/two").is_symlink()

    (dot.folder / "agents/skills/one/SKILL.md").unlink()  # and one that's gone
    (dot.folder / "agents/skills/one").rmdir()
    assert "! changed" in state_of(dot, "agents")
    assert "removes ~/.claude/skills/one" in dot("link", "agents")
    assert sorted(p.name for p in (home / ".claude/skills").iterdir()) == ["rex", "two"]

    dot("unlink", "agents", "--yes")
    assert theirs.read_text() == "not dot's\n"
    assert list((home / ".agents/skills").iterdir()) == []


def test_folder_link_can_become_a_link_per_item(dot, home):
    dot.files("skills/one/SKILL.md")
    (home / "s").mkdir()
    (home / "s/mine").write_text("mine\n")
    dot.toml('[config.s]\nlinks = { "skills" = "~/s" }\n')
    dot("link", "s", "--yes")
    dot.toml('[config.s]\nlinks = { "skills/*" = "~/s" }\n')
    dot("link", "s")
    assert (home / "s/mine").read_text() == "mine\n"  # put back, since ~/s is a real folder again
    assert (home / "s/one").readlink() == dot.folder / "skills/one"
    assert (dot.folder / "skills/one/SKILL.md").is_file()


def test_never_moves_the_dotfiles_through_a_linked_folder(dot, home):
    dot.files("skills/one/SKILL.md")
    (home / "s").symlink_to(dot.folder / "skills")  # linked by hand
    dot.toml('[config.s]\nlinks = { "skills/*" = "~/s" }\n')
    assert "already inside ~/dotfiles" in dot("link", "s", "--yes", code=1)
    assert (dot.folder / "skills/one/SKILL.md").read_text() == "dotfiles skills/one/SKILL.md\n"


@pytest.mark.parametrize("to", ["~", "{config}", "~/dotfiles", "~/.local", "~/.claude"])
def test_refuses_to_replace_a_whole_folder_with_a_file(dot, home, to):
    (home / ".claude").mkdir()
    dot.toml(f'[config.zsh]\nlinks = {{ ".zshrc" = "{to}" }}\n')
    assert "/.zshrc" in dot("link", "zsh", "--yes", code=1)
    assert dot.folder.is_dir() and not (home / ".claude").is_symlink()


def test_two_configs_cannot_share_a_destination(dot, home):
    dot.files("work")
    dot.toml('[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\n[config.work]\nlinks = { work = "~/.zshrc" }\n')
    assert "is linked by config zsh" in dot("link", "--all", code=1)
    assert "is linked by config zsh" in dot("link", "work", "--yes", code=1)
    dot("unlink", "zsh", "--yes")
    dot("link", "work")
    assert (home / ".zshrc").readlink() == dot.folder / "work"


def test_status_points_out_a_shared_destination(dot):
    dot.files("work", "b")
    dot.toml('[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\n[config.work]\nlinks = { work = "~/.zshrc" }\n')
    out = dot("status")
    assert "config work links ~/.zshrc too: only one of them can be linked" in out
    assert "config zsh links ~/.zshrc too: only one of them can be linked" in out
    dot("link", "zsh")
    out = dot("status")
    assert "~/.zshrc is linked by config zsh: only one of them can be linked" in out
    assert "too:" not in out and "moved aside" not in out


def test_status_points_out_a_new_link_that_another_config_has(dot):
    dot.files("work", "b")
    dot.toml('[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\n[config.work]\nlinks = { b = "~/b" }\n')
    dot("link", "--all")
    dot.toml(
        '[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\n[config.work]\nlinks = { b = "~/b", work = "~/.zshrc" }\n'
    )
    assert "~/.zshrc is linked by config zsh: only one of them can be linked" in dot("status")


def test_missing_source_is_an_error_but_other_configs_still_link(dot, home):
    dot.toml('[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\n[config.no]\nlinks = { nope = "~/nope" }\n')
    assert "nope isn't in ~/dotfiles" in dot("status")
    assert "Not linked: no" in dot("link", "--all", code=1)
    assert (home / ".zshrc").is_symlink()


def test_failure_puts_the_file_back_and_remembers_the_rest(dot, home, monkeypatch):
    dot.files("b")
    dot.toml('[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc", b = "~/b" }\n')
    (home / ".zshrc").write_text("mine\n")
    (home / "b").write_text("my b\n")
    make_symlink = links_module.make_symlink

    def fail_on_b(link):
        if link.path.name == "b":
            raise PermissionError("no")
        make_symlink(link)

    monkeypatch.setattr(links_module, "make_symlink", fail_on_b)
    assert "failed zsh" in dot("link", "zsh", "--yes", code=1)
    assert (home / "b").read_text() == "my b\n"
    dot("unlink", "zsh", "--yes")
    assert (home / ".zshrc").read_text() == "mine\n"


def test_needs_lists_missing_tools(dot, home, monkeypatch):
    monkeypatch.setenv("PATH", str(home / "bin"))
    dot.toml(
        '[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\nrequires = ["here", "gone", "plug"]\n'
        '[tool.here]\nmethod = "system"\n[tool.gone]\nmethod = "system"\n[tool.plug]\nmethod = "git"\nurl = "x"\nelsewhere = ["~/.plug"]\n'
    )
    (home / "bin").mkdir()
    (home / "bin/here").write_text("")
    (home / "bin/here").chmod(0o755)
    (home / ".plug").mkdir()
    assert "needs gone\n" in dot("status")
    assert "zsh needs tools that aren't installed: gone\n" in dot("link", "zsh")
