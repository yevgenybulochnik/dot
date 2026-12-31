import os

from dot import links as links_module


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
