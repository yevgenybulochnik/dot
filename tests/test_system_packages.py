"""System packages with --system, using a sudo and an apt that only act inside the test's home folder."""

import shutil
import signal
import subprocess
import sys

import pytest
from fake_github import NVM

from dot import system


def test_packages_go_first(apt, home):
    out = apt("install", "demo", "--yes")
    assert "To install the system packages, run:\n  sudo apt install extra" in out
    assert not (home / "ran").exists()  # --yes on its own never runs sudo
    apt("uninstall", "demo", "--yes")

    out = apt("install", "demo", "--system", "--yes")
    assert "System packages (needs sudo)\n  sudo apt install -y extra\n" in out
    assert "skip" not in out and "To install the system packages" not in out
    assert out.index("$ sudo apt install -y extra") < out.index("installing demo 1.1")
    assert (home / "ran").read_text() == "sudo apt install -y extra\n"
    assert "$ sudo" not in apt("install", "demo", "--system", "--yes")  # it's there now


def test_nothing_else_happens_when_apt_fails(apt, home):
    (home / "sudo-fails").touch()
    out = apt("install", "demo", "--system", "--yes", code=1)
    assert "dot: sudo apt install -y extra failed, so dot hasn't changed anything" in out
    assert "sudo apt update" in out
    assert "installing demo" not in out and not (home / ".local/bin/demo").exists()


@pytest.fixture
def answers(monkeypatch) -> list[str]:
    """What to answer when dot asks. Each answer is used once."""
    answers: list[str] = []
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _: answers.pop(0))
    return answers


def test_saying_no_changes_nothing(apt, home, answers):
    answers += ["n"]
    assert "Nothing changed." in apt("install", "demo", "--system")
    assert not (home / "ran").exists() and not (home / ".local/bin/demo").exists()


def test_asks_once_unless_there_is_more_to_do(apt, home, repo, answers, monkeypatch):
    answers += ["y"]
    out = apt("install", "demo", "--system")
    assert "$ sudo apt install extra\n" in out  # apt asks its own question
    assert out.count("Plan\n") == 1 and (home / ".local/bin/demo").exists()

    # Without git, dot can't plan anything for nvm until apt has installed it.
    (home / "git").symlink_to(shutil.which("git"))
    (home / "fake/bash").symlink_to(shutil.which("bash"))
    monkeypatch.setenv("PATH", f"{home}/fake:{home}/.local/bin")
    apt.toml(NVM + 'requires = ["git"]\n[tool.git]\nmethod = "system"\napt = "git"\n')
    answers += ["y", "n"]
    out = apt("install", "nvm", "--system")
    assert "nvm: git isn't installed" in out
    assert "There's more to do now that the system packages are here.\nPlan\n  install  nvm 1.1" in out
    assert "Nothing else changed." in out and not (home / ".local/share/dot/nvm").exists()
    (home / "fake/git").unlink()
    assert "install  nvm 1.1" in apt("install", "nvm", "--system", "--yes")
    assert (home / ".local/share/dot/nvm/file").read_text() == "two"


def test_only_system_packages(apt, home):
    out = apt("install", "extra", "--system", "--yes")
    assert out == "System packages (needs sudo)\n  sudo apt install -y extra\n\n$ sudo apt install -y extra\n  done\n\n"
    apt.toml('[tool.lib]\nmethod = "system"\nlib = "nope"\napt = "libnope1"\n[tool.odd]\nmethod = "system"\n')
    out = apt("install", "lib", "odd", "--system", "--yes", code=1)
    assert "Plan\n  skip     odd" in out and "install odd with your package manager" in out
    assert "warning: apt finished, but dot still can't find lib" in out and "Not installed: lib, odd" in out


def test_root_needs_no_sudo(apt, home, monkeypatch):
    monkeypatch.setattr("os.geteuid", lambda: 0)
    (home / "fake/sudo").unlink()
    assert "✗ missing  apt install extra" in apt("status")
    out = apt("install", "extra", "--system", "--yes")
    assert out.startswith("System packages\n  apt install -y extra\n")


def test_sync_gets_what_tools_and_configs_need(apt, home, paths):
    toml = (apt.folder / "dot.toml").read_text()
    apt.toml(
        toml + '[tool.shell]\nmethod = "system"\napt = "shell"\n'
        '[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\nrequires = ["shell"]\n'
    )
    paths.profile.write_text('dotfiles = "~/dotfiles"\nconfigs = ["zsh"]\ntools = ["demo"]\n')
    out = apt("sync", "--system", "--yes")
    assert (home / "ran").read_text() == "sudo apt install -y extra shell\n"
    assert out.index("$ sudo") < out.index("installing demo") < out.index("linked zsh")
    assert "Everything is in place: 1 tool and 1 config." in apt("sync", "--system")

    (home / "fake/shell").unlink()  # its config is still linked
    out = apt("sync")
    assert out == "To install the system packages, run:\n  sudo apt install shell\n"
    apt("sync", "--system", "--yes")
    assert (home / "fake/shell").exists()


def test_ctrl_c_is_for_the_program(home):
    before = signal.signal(signal.SIGINT, signal.default_int_handler)  # whatever pytest does with it
    try:
        assert not system.run_here(["sh", "-c", "kill -INT $PPID; sleep 0.1; exit 130"])
        assert signal.getsignal(signal.SIGINT) is signal.default_int_handler  # as before, once it's finished
    except KeyboardInterrupt:
        pytest.fail("it stopped dot too")
    finally:
        signal.signal(signal.SIGINT, before)


def test_a_script_piped_to_bash_is_not_input_for_apt():
    dot = "from dot.system import run_here; run_here(['cat'])"
    result = subprocess.run(
        [sys.executable, "-c", dot], input=b"the rest of bootstrap.sh", capture_output=True, check=False
    )
    assert (result.stdout, result.returncode) == (b"", 0)


def test_brew_needs_no_sudo(apt, home, monkeypatch):
    monkeypatch.setattr(system, "OS", "macos")
    (home / "fake/apt").rename(home / "fake/brew")
    apt.toml(
        '[tool.extra]\nmethod = "system"\nbrew = "extra"\n[tool.nope-cc]\nmethod = "system"\nmacos = "xcode-select -i"\n'
    )
    out = apt("install", "extra", "nope-cc", "--system", "--yes", code=1)
    assert "System packages\n  brew install extra\n" in out and "$ brew install extra\n  done" in out
    assert "To install the system packages, run:\n  xcode-select -i\nNot installed: nope-cc" in out  # it opens a window
    assert not (home / "ran").exists()
