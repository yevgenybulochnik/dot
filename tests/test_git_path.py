"""Git tools with a path: the checkout goes where the project itself expects it."""

import json
import os
import subprocess

import pytest
from fake_github import NVM, row

AT = NVM.replace('elsewhere = ["~/.nvm"]', 'path = "~/.nvm"')
DEFAULT = ".local/share/dot/nvm"


def test_the_checkout_goes_to_path_and_is_managed_there(dot, home, repo):
    dot.toml(AT)
    folder = home / ".nvm"
    assert "/me/nvm.git ~/.nvm, then its setup" in dot("install", "nvm@1.0", "--yes")
    assert (folder / "file").read_text() == "one" and (folder / "set-up").read_text() == f"{folder}\n"
    assert not (home / DEFAULT).exists()
    (folder / "node").write_text("installed by nvm\n")
    dot("unhold", "nvm")
    assert "git checkout in ~/.nvm" in dot("upgrade", "nvm", "--yes")
    assert (folder / "file").read_text() == "two" and "✓ latest" in row(dot, "nvm")
    dot("rollback", "nvm", "--yes")
    assert (folder / "file").read_text() == "one" and (folder / "node").exists()
    dot.toml("")
    assert "deletes ~/.nvm and everything in it" in dot("uninstall", "nvm", "--yes")
    assert not folder.exists()


def test_a_missing_checkout_is_repaired_there(dot, home, repo):
    dot.toml(AT)
    dot("install", "nvm@1.0", "--yes")
    (home / ".nvm").rename(home / "gone")
    assert "files are missing: dot install nvm repairs it" in row(dot, "nvm")
    dot("sync", "--yes")
    assert (home / ".nvm/file").read_text() == "one" and not (home / DEFAULT).exists()


def a_folder(path):
    path.mkdir()
    (path / "mine").write_text("mine\n")


@pytest.mark.parametrize(
    "make", [a_folder, lambda path: path.write_text("mine\n"), lambda path: os.symlink("nowhere", path)]
)
def test_what_is_there_already_is_left_alone(dot, home, repo, paths, make):
    def now() -> tuple[int, int]:
        there = os.lstat(home / ".nvm")
        return there.st_ino, there.st_mtime_ns  # not when it was last read, which looking at it changes

    make(home / ".nvm")
    before = now()
    dot.toml(AT)
    assert "other   in ~/.nvm, which dot leaves alone" in row(dot, "nvm")
    assert "keep" in dot("install", "nvm", "--yes") and "keep" in dot("upgrade", "nvm", "--yes")
    assert "it's in ~/.nvm, which dot leaves alone" in dot("install", "nvm@1.0", "--yes", code=1)
    assert "not installed by dot" in dot("uninstall", "nvm", "--yes")
    assert now() == before and not paths.backups.exists() and not (home / DEFAULT).exists()


def test_what_gets_there_after_the_plan_is_left_alone(dot, home, repo, paths, monkeypatch):
    def answer(_):
        a_folder(home / ".nvm")
        return "y"

    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", answer)
    dot.toml(AT)
    assert "~/.nvm is there already, so dot leaves it alone" in dot("install", "nvm", code=1)
    assert (home / ".nvm/mine").read_text() == "mine\n" and not paths.backups.exists()


def test_a_repair_moves_nothing_at_path_aside(dot, home, repo, paths):
    dot.toml(AT)
    dot("install", "nvm", "--yes")
    (home / ".nvm").rename(home / "gone")
    a_folder(home / ".nvm")
    assert "~/.nvm is there already, so dot leaves it alone" in dot("install", "nvm", "--yes", code=1)
    assert (home / ".nvm/mine").read_text() == "mine\n" and not paths.backups.exists()


def test_uninstall_leaves_what_replaced_the_checkout(dot, home, repo):
    dot.toml(AT)
    dot("install", "nvm", "--yes")
    (home / ".nvm").rename(home / "gone")
    a_folder(home / ".nvm")
    assert "leaves ~/.nvm alone: it's not dot's checkout any more" in dot("uninstall", "nvm", "--yes")
    assert (home / ".nvm/mine").exists() and "other   in ~/.nvm" in row(dot, "nvm")


def test_a_checkout_of_your_own_is_left_alone_wherever_it_is(dot, home, repo):
    dot.toml(AT + 'elsewhere = ["~/mine"]\n')
    subprocess.run(["git", "clone", "--quiet", "--branch", "v1.0", repo.folder, home / "mine"], check=True)
    assert "1.0        1.1     other   in ~/mine, which dot leaves alone" in row(dot, "nvm")
    (home / "mine").rename(home / ".nvm")
    assert "1.0        1.1     other   in ~/.nvm, which dot leaves alone" in row(dot, "nvm")


OTHER = AT.replace("~/.nvm", "~/other")


@pytest.mark.parametrize(
    ("before", "after", "was", "now"),
    [(NVM, AT, f"~/{DEFAULT}", "~/.nvm"), (AT, OTHER, "~/.nvm", "~/other"), (AT, NVM, "~/.nvm", f"~/{DEFAULT}")],
)
def test_changing_path_later(dot, home, repo, before, after, was, now):
    old, new = (home / folder.removeprefix("~/") for folder in (was, now))
    dot.toml(before)
    dot("install", "nvm@1.0", "--yes")
    dot("install", "nvm@1.1", "--yes")
    (old / "node").write_text("installed by nvm\n")
    dot.toml(after)
    note = f"dot installed it in {was}, and dot.toml now says {now}: dot uninstall nvm, then install it again"
    assert note in row(dot, "nvm")
    for command in ("install", "upgrade", "rollback"):
        assert note in dot(command, "nvm", "--yes", code=1)
    assert note in dot("sync", "--yes", code=1)
    assert (old / "node").exists() and not new.exists()

    assert f"deletes {was} and everything in it" in dot("uninstall", "nvm", "--yes")
    assert not old.exists()
    dot("install", "nvm", "--yes")
    assert (new / "file").read_text() == "two" and "✓ latest" in row(dot, "nvm")


def test_writing_the_usual_folder_as_path_changes_nothing(dot, home, repo):
    dot.toml(NVM)
    dot("install", "nvm", "--yes")
    dot.toml(AT.replace("~/.nvm", "{data}/dot/nvm/"))
    assert "✓ latest" in row(dot, "nvm") and "already installed" in dot("install", "nvm", "--yes")


def test_failed_setup_leaves_nothing_at_path(dot, home, repo):
    dot.toml(AT.replace("echo", "touch node; false; exit 3 #"))
    assert "its setup failed" in dot("install", "nvm", "--yes", code=1)
    assert not os.path.lexists(home / ".nvm") and "✗ missing" in row(dot, "nvm")


def test_a_config_needs_it_at_path(dot, home, repo):
    dot.toml(AT + '[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\nrequires = ["nvm"]\n')
    (home / DEFAULT / ".git").mkdir(parents=True)  # where .zshrc doesn't look
    assert "needs nvm" in dot("status", "zsh")
    dot("install", "nvm", "--yes")
    assert "needs nvm" not in dot("status", "zsh")


def test_uninstall_deletes_the_folder_in_the_record(dot, home, repo, paths):
    dot.toml(NVM)
    dot("install", "nvm", "--yes")
    state = json.loads(paths.state_file.read_text())
    assert "folder" not in state["tools"]["nvm"]  # only kept when it's not the usual one, which older records also mean
    state["tools"]["nvm"]["folder"] = str(home / ".nvm")
    paths.state_file.write_text(json.dumps(state))
    (home / DEFAULT).rename(home / ".nvm")
    (home / DEFAULT).mkdir()
    dot.toml("")
    assert "deletes ~/.nvm and everything in it" in dot("uninstall", "nvm", "--yes")
    assert not (home / ".nvm").exists() and (home / DEFAULT).exists()
