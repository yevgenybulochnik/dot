from pathlib import Path

import pytest

from dot.cli import main
from dot.paths import Paths


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch) -> Path:
    """An empty home folder: no test can reach the real one."""
    home = tmp_path / "home"
    home.mkdir()
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "DOT_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(home))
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
