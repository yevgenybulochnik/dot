import os
from pathlib import Path

import pytest
from fake_github import DEMO, UV, FakeGitHub, Repo, demo

from dot import net, system
from dot.cli import main
from dot.paths import Paths


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch) -> Path:
    """An empty home folder: no test can reach the real one."""
    home = tmp_path / "home"
    home.mkdir()
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_BIN_HOME", "DOT_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{home}/.local/bin:/usr/bin:/bin")
    monkeypatch.setattr(net, "GITHUB", "http://127.0.0.1:9")  # nor the real GitHub, unless a test sets up its own
    monkeypatch.setattr(net, "GITHUB_API", "http://127.0.0.1:9")
    monkeypatch.setattr("os.geteuid", lambda: 1000)
    monkeypatch.setattr(system, "OS", "linux")
    monkeypatch.setattr(system, "ARCH", "x86_64")
    monkeypatch.setattr(net, "PYPI", "http://127.0.0.1:9")
    monkeypatch.setattr(net, "GO", "http://127.0.0.1:9")
    net.github_token.cache_clear()
    return home


@pytest.fixture
def paths(home) -> Paths:
    return Paths.from_env()


class Dot:
    """Runs dot's command line, and writes the dotfiles it works on."""

    def __init__(self, folder: Path, capsys):
        self.folder, self.capsys = folder, capsys
        folder.mkdir()

    def files(self, *names: str) -> None:
        for name in names:
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"dotfiles {name}\n")

    def toml(self, text: str) -> None:
        (self.folder / "dot.toml").write_text(text)

    def __call__(self, *args: str, code: int = 0) -> str:
        self.capsys.readouterr()
        result = main(list(args))
        out, err = self.capsys.readouterr()
        assert result == code, out + err
        return out + err


@pytest.fixture
def dot(home, capsys) -> Dot:
    """dot, set up with ~/dotfiles and one config: zsh."""
    dot = Dot(home / "dotfiles", capsys)
    dot.files(".zshrc")
    dot.toml('[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\n')
    dot("init", str(dot.folder))
    return dot


@pytest.fixture
def github(monkeypatch):
    github = FakeGitHub()
    monkeypatch.setattr(net, "GITHUB", github.url)
    monkeypatch.setattr(net, "GITHUB_API", f"{github.url}/api")
    monkeypatch.setattr(net, "PYPI", github.url)
    monkeypatch.setattr(net, "GO", github.url)
    monkeypatch.setenv("GH_TOKEN", "secret")
    yield github
    github.server.shutdown()
    github.server.server_close()


SUDO = """#!/bin/sh
echo "sudo $*" >> "$HOME/ran"
[ -f "$HOME/sudo-fails" ] && echo "sudo: a password is required" >&2 && exit 1
exec "$@"
"""
APT = """#!/bin/sh
# Stands in for apt: every package is a command with the same name.
for word; do
    case $word in install|-*) continue ;; esac
    [ "$word" = git ] && /bin/ln -s "$HOME/git" "$HOME/fake/git" && continue
    printf '#!/bin/sh\\necho 1.0\\n' > "$HOME/fake/$word" && /bin/chmod +x "$HOME/fake/$word"
done
"""


@pytest.fixture
def apt(ready, home, monkeypatch):
    """dot with a demo that requires the system package extra. What sudo ran is in ~/ran."""
    (home / "fake").mkdir()
    for name, text in {"sudo": SUDO, "apt": APT}.items():
        (home / "fake" / name).write_text(text)
        (home / "fake" / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{home}/fake:{home}/.local/bin:/usr/bin:/bin")
    ready.toml(DEMO + 'requires = ["extra"]\n[tool.extra]\nmethod = "system"\napt = "extra"\n')
    return ready


@pytest.fixture
def ready(dot, github):
    """dot with a catalog that has demo, and releases 1.0 and 1.1 of it."""
    dot.toml(DEMO)
    for version in ("1.0", "1.1"):
        github.release("me/demo", f"v{version}", demo(version))
    return dot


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


@pytest.fixture
def uv(dot, home, github, monkeypatch):
    (home / "fake").mkdir()
    (home / "fake/uv").write_text(UV)
    (home / "fake/uv").chmod(0o755)
    monkeypatch.setenv("PATH", f"{home}/fake:{os.environ['PATH']}")
    github.pypi["lint"] = "1.5"
    dot.toml('[tool.lint]\nmethod = "uv-tool"\npackage = "lint"\n')
    return dot
