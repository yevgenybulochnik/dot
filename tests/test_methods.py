"""Tools that aren't GitHub releases: uv tools, git checkouts, system packages and Go."""

import os
import subprocess

import pytest
from fake_github import program, row, tar

from dot import system
from dot.methods import packages

UV = """#!/bin/sh
# Stands in for uv: a file per tool in ~/uv-tools, holding its version.
tools=$HOME/uv-tools bin=$HOME/.local/bin
mkdir -p "$tools" "$bin"
echo "$*" >> "$HOME/uv-log"
case "$2" in
list) for f in "$tools"/*; do [ -f "$f" ] && echo "$(basename "$f") v$(cat "$f")" && echo "- command"; done ;;
dir) echo "$bin" ;;
install)
    case "$4" in
    *==*) name=${4%%==*} version=${4#*==} ;;
    *@latest) name=${4%@latest} version=1.5 ;;
    esac
    [ "$version" = 99 ] && echo "error: there is no version of $name==99" >&2 && exit 1
    echo "$version" > "$tools/$name"
    printf '#!/bin/sh\\necho %s %s\\n' "$name" "$version" > "$bin/$name" && chmod +x "$bin/$name" ;;
uninstall) rm "$tools/$3" "$bin/$3" ;;
esac
exit 0
"""


# --- uv ---------------------------------------------------------------------------


@pytest.fixture
def uv(dot, home, github, monkeypatch):
    (home / "fake").mkdir()
    (home / "fake/uv").write_text(UV)
    (home / "fake/uv").chmod(0o755)
    monkeypatch.setenv("PATH", f"{home}/fake:{os.environ['PATH']}")
    github.pypi["lint"] = "1.5"
    dot.toml('[tool.lint]\nmethod = "uv-tool"\npackage = "lint"\n')
    return dot


def test_uv_tool(uv, home, github):
    assert "✗ missing" in row(uv, "lint")
    assert "uv tool install lint@latest" in uv("install", "lint", "--yes")
    assert "tool install --quiet lint@latest\n" in (home / "uv-log").read_text()
    assert "1.5        1.5     ✓ latest" in row(uv, "lint")
    github.pypi["lint"] = "1.6"
    assert "↑ upgrade" in row(uv, "lint", "--refresh")
    assert "lint 1.5 -> 1.4" in uv("install", "lint@1.4", "--yes")
    assert "1.4 " in row(uv, "lint")
    assert "uv tool uninstall lint" in uv("uninstall", "lint", "--yes")
    assert "✗ missing" in row(uv, "lint") and not (home / ".local/bin/lint").exists()


def test_uv_errors_are_shown_and_change_nothing(uv, home, github):
    uv("install", "lint@1.4", "--yes")
    assert "there is no version of lint==99" in uv("install", "lint@99", "--yes", code=1)
    assert "1.4 " in row(uv, "lint")
    uv("uninstall", "lint", "--yes")
    (home / ".local/bin/lint").write_text("mine\n")
    assert "~/.local/bin/lint is there already and uv won't replace it" in uv("install", "lint", "--yes", code=1)
    del github.pypi["lint"]
    assert "PyPI has no package lint" in uv("status", "--refresh")


def test_tool_uv_already_has_is_adopted(uv, home):
    subprocess.run([home / "fake/uv", "tool", "install", "--quiet", "lint==1.2"], check=True)
    assert "uv      installed with uv" in row(uv, "lint")
    assert "adopt" in uv("install", "lint")  # nothing changes, so nothing to ask
    assert "tool install" not in (home / "uv-log").read_text().split("lint==1.2")[1]
    assert "1.2        1.5     ↑ upgrade" in row(uv, "lint")


def test_uv_tool_removed_or_changed_behind_dots_back(uv, home):
    uv("install", "lint", "--yes")
    subprocess.run([home / "fake/uv", "tool", "uninstall", "lint"], check=True)
    assert "files are missing" in row(uv, "lint")
    uv("uninstall", "lint", "--yes")
    uv("install", "lint", "--yes")
    uv.toml('[tool.lint]\nmethod = "system"\n')
    assert "dot installed it as uv-tool lint, and dot.toml has changed" in row(uv, "lint")
    assert "dot.toml has changed" in uv("install", "lint", "--yes", code=1)
    uv.toml("")
    uv("uninstall", "lint", "--yes")
    assert not (home / ".local/bin/lint").exists()


# --- git --------------------------------------------------------------------------


class Repo:
    """A repository on disk that stands in for one on GitHub."""

    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(parents=True)
        self.git("init", "--quiet", "-b", "main")

    def git(self, *args: str) -> str:
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        return subprocess.run(
            ["git", "-C", self.folder, *who, *args], check=True, capture_output=True, text=True
        ).stdout

    def commit(self, text: str, tag: str | None = None) -> str:
        (self.folder / "file").write_text(text)
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", text)
        if tag:
            self.git("tag", tag)
        return self.git("rev-parse", "HEAD")[:7]


@pytest.fixture
def repo(dot, home, tmp_path, github) -> Repo:
    """https://github.com/me/nvm, with releases v1.0 and v1.1 and a newer commit."""
    repo = Repo(tmp_path / "repos/me/nvm.git")
    (home / ".gitconfig").write_text(f'[url "file://{tmp_path}/repos/"]\n\tinsteadOf = {github.url}/\n')
    repo.commit("one", "v1.0")
    repo.commit("two", "v1.1")
    repo.commit("not released")
    github.release("me/nvm", "v1.1", {})
    return repo


NVM = '[tool.nvm]\nmethod = "git"\nrepo = "me/nvm"\nsetup = \'echo "$PWD" > set-up\'\nelsewhere = ["~/.nvm"]\n'


def test_git_release_tags(dot, home, repo):
    dot.toml(NVM)
    folder = home / ".local/share/dot/nvm"
    assert "then its setup" in dot("install", "nvm", "--yes")
    assert (folder / "file").read_text() == "two" and (folder / "set-up").read_text() == f"{folder}\n"
    assert "1.1        1.1     ✓ latest" in row(dot, "nvm")
    (folder / "node").write_text("installed by nvm\n")
    dot("install", "nvm@1.0", "--yes")
    assert "1.0        1.1     held" in row(dot, "nvm")
    repo.commit("three", "v1.2")
    dot("install", "nvm@v1.2", "--yes")  # a tag made since the clone
    assert (folder / "file").read_text() == "three" and (folder / "node").exists()
    assert "me/nvm has no release 9" in dot("install", "nvm@9", "--yes", code=1)
    assert "deletes ~/.local/share/dot/nvm and everything in it" in dot("uninstall", "nvm", "--yes")
    assert not folder.exists()


def test_git_branch(dot, home, repo, github):
    dot.toml(f'[tool.plug]\nmethod = "git"\nurl = "{github.url}/me/nvm.git"\n')
    dot("install", "plug", "--yes")
    now = repo.git("rev-parse", "HEAD")[:7]
    assert f"{now}    {now}  ✓ latest" in row(dot, "plug")
    later = repo.commit("later")
    assert f"{now}    {later}  ↑ upgrade" in row(dot, "plug", "--refresh")
    assert "has no versions to choose from" in dot("install", "plug@1", "--yes", code=1)


def test_git_checkout_elsewhere_is_left_alone(dot, home, repo):
    dot.toml(NVM)
    (home / ".nvm").mkdir()
    assert "other   in ~/.nvm, which dot leaves alone" in row(dot, "nvm")
    assert "keep" in dot("install", "nvm")
    assert "leaves alone" in dot("install", "nvm@1.0", "--yes", code=1)
    assert not (home / ".local/share/dot/nvm").exists()


def test_failed_setup_leaves_nothing_behind(dot, home, repo):
    folder = home / ".local/share/dot/nvm"
    dot.toml(NVM.replace("echo", "echo no node for you >&2; false; exit 3 #"))
    assert "its setup failed:\n    no node for you" in dot("install", "nvm", "--yes", code=1)
    assert not folder.exists() and "✗ missing" in row(dot, "nvm")


def test_folder_dot_has_no_record_of_is_never_deleted(dot, home, repo, paths):
    folder = home / ".local/share/dot/nvm"
    folder.mkdir(parents=True)
    (folder / "node").write_text("installed by nvm\n")
    dot.toml(NVM.replace("echo", "false #"))
    dot("install", "nvm", "--yes", code=1)
    assert (folder / "node").exists()  # put back when the install failed
    dot.toml(NVM)
    assert "after moving ~/.local/share/dot/nvm aside" in dot("install", "nvm", "--yes")
    assert [p.read_text() for p in paths.backups.rglob("node")] == ["installed by nvm\n"]
    assert (folder / "file").read_text() == "two"


# --- system packages and Go -------------------------------------------------------


def test_system_packages_are_only_suggested(dot, home, monkeypatch):
    monkeypatch.setattr(
        packages.shutil, "which", lambda name: f"/bin/{name}" if name in ("apt", "brew", "sh") else None
    )
    dot.toml(
        '[tool.zsh]\nmethod = "system"\napt = "zsh"\nbrew = "zsh"\n'
        '[tool.cc]\nmethod = "system"\napt = "build-essential"\nmacos = "xcode-select --install"\n'
        '[tool.sh]\nmethod = "system"\n[tool.odd]\nmethod = "system"\n'
        '[tool.lib]\nmethod = "system"\nlib = "nope"\nonly = "linux"\napt = "libnope1"\n'
        '[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\nrequires = ["zsh"]\n'
    )
    assert "✗ missing  sudo apt install zsh" in dot("status")
    commands = "run:\n  sudo apt install zsh build-essential libnope1\n  install odd with your package manager\n"
    assert commands in dot("install", "--all")
    assert "Not installed: zsh" in dot("install", "zsh", code=1)
    assert "from your package manager" in dot("install", "zsh@5", code=1)
    assert "run:\n  sudo apt install zsh\n" in dot("link", "zsh")
    monkeypatch.setattr(system, "OS", "macos")
    assert "run:\n  brew install zsh\n  xcode-select --install\n  install odd" in dot("install", "--all")
    assert "not needed on macos" in dot("status")


def test_go(dot, home, github):
    for version in ("1.27.5", "1.26.12"):  # newest first, as on go.dev
        github.go[f"go{version}"] = tar({"go/bin/go": program(f"go version go{version}"), "go/bin/gofmt": program("")})
    dot.toml(
        '[tool.go]\nmethod = "download"\nsource = "go"\nbin = ["bin/go", "bin/gofmt"]\nversion_cmd = "go version"\n'
    )
    dot("install", "go", "--yes")
    assert "1.27.5     1.27.5  ✓ latest" in row(dot, "go")
    dot("install", "go@1.26.12", "--yes")
    assert system.try_run([home / ".local/bin/go", "version"], 5)[1] == "go version go1.26.12\n"
    assert "there's no Go 1.0" in dot("install", "go@1.0", "--yes", code=1)


# --- going forward and back -------------------------------------------------------


def test_uv_upgrade_and_rollback(uv, home, github):
    uv("install", "lint@1.4", "--yes")
    assert "held at 1.4" in uv("upgrade", "lint")
    uv("unhold", "lint")
    assert "lint 1.4 -> 1.5  uv tool install lint@latest" in uv("upgrade", "--all", "--yes")
    assert "lint 1.5 -> 1.4  uv tool install lint==1.4" in uv("rollback", "lint", "--yes")
    assert "1.4        1.5     held" in row(uv, "lint")


def test_git_upgrade_and_rollback(dot, home, repo, github):
    dot.toml(NVM + f'[tool.plug]\nmethod = "git"\nurl = "{github.url}/me/nvm.git"\n')
    dot("install", "--all", "--yes")
    folder = home / ".local/share/dot"
    repo.commit("three", "v1.2")
    github.release("me/nvm", "v1.2", {})
    out = dot("upgrade", "--all", "--yes")
    assert "nvm 1.1 -> 1.2" in out and "git pull in ~/.local/share/dot/plug" in out
    assert (folder / "nvm/file").read_text() == (folder / "plug/file").read_text() == "three"
    dot("rollback", "nvm", "--yes")
    assert (folder / "nvm/file").read_text() == "two"
    assert "has no versions to go back to" in dot("rollback", "plug", "--yes", code=1)
    (folder / "plug/file").write_text("changed by hand")
    repo.commit("four")
    assert "Not upgraded: plug" in dot("upgrade", "plug", "--yes", code=1)
    assert (folder / "plug/file").read_text() == "changed by hand"


def test_uv_and_system_tools_dot_did_not_install(uv):
    uv.toml('[tool.lint]\nmethod = "uv-tool"\n[tool.sh]\nmethod = "system"\n')
    subprocess.run(["uv", "tool", "install", "--quiet", "lint==1.2"], check=True)
    out = uv("upgrade", "lint", "sh")
    assert "installed with uv: dot install lint to manage it here" in out and "not installed by dot" in out
    assert "dot didn't install it" in uv("rollback", "sh", code=1)
    assert "not installed by dot: sh" in uv("hold", "sh", code=1)
