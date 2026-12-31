import os

import pytest
from fake_github import program, tar

from dot import system

DEMO = """
[tool.demo]
repo = "me/demo"
asset = "demo-*-{os}-{arch}.tar.gz"
arch = { x86_64 = "amd64" }
"""


def demo(version: str) -> dict[str, bytes]:
    files = {"demo": program(f"demo {version}"), "README": b""}
    build = tar({f"demo-{version}/{name}": data for name, data in files.items()})
    return {f"demo-{version}-linux-amd64.tar.gz": build, f"demo-{version}-darwin-amd64.tar.gz": b"", "SHA256SUMS": b""}


@pytest.fixture
def ready(dot, github):
    """dot with a catalog that has demo, and releases 1.0 and 1.1 of it."""
    dot.toml(DEMO)
    for version in ("1.0", "1.1"):
        github.release("me/demo", f"v{version}", demo(version))
    return dot


def run(home, command: str = "demo") -> str:
    worked, out, error = system.try_run([home / ".local/bin" / command, "--version"], 5)
    return out.strip() if worked else error


def row(dot, name: str, *args: str) -> str:
    return next(line for line in dot("status", name, *args).splitlines() if line.startswith(name))


def test_install_and_uninstall(ready, home, paths, github):
    assert "✗ missing" in row(ready, "demo")
    out = ready("install", "demo", "--yes")
    assert "demo 1.1  demo-1.1-linux-amd64.tar.gz" in out
    assert run(home) == "demo 1.1"
    assert sorted(p.name for p in (home / ".local/share/dot/demo").iterdir()) == ["1.1", "current"]
    assert 'tools = ["demo"]' in paths.profile.read_text()
    assert "✓ latest" in row(ready, "demo")

    assert "1.1 is already installed" in ready("install", "demo")  # nothing to ask, so no --yes
    ready("uninstall", "demo", "--yes")
    left = [p for p in home.rglob("*") if p.is_symlink() or "demo" in p.name]
    assert left == [] and "tools = []" in paths.profile.read_text()


def test_nothing_happens_without_a_yes(ready, home):
    assert "pass --yes" in ready("install", "demo", code=1)
    assert not (home / ".local/share/dot").exists()


def test_versions_and_outdated(ready, home, github):
    assert "hasn't installed any tools" in ready("outdated")
    ready("install", "demo@v1.0", "--yes")  # v1.0 and 1.0 are the same version
    assert run(home) == "demo 1.0"
    assert "↑ upgrade" in row(ready, "demo")
    assert "demo  1.0        1.1     ↑ upgrade" in ready("outdated")
    assert "demo 1.0 -> 1.1" in ready("install", "demo@1.1", "--yes")
    assert run(home) == "demo 1.1"
    assert "up to date" in ready("outdated")
    github.release("me/demo", "v1.2", demo("1.2"))
    assert "up to date" in ready("outdated")  # checked a moment ago
    assert "1.2" in ready("outdated", "--refresh")
    ready("install", "demo@1.2", "--yes")
    assert sorted(p.name for p in (home / ".local/share/dot/demo").iterdir()) == ["1.1", "1.2", "current"]
    assert "me/demo has no release 9" in ready("install", "demo@9", "--yes", code=1)
    assert "can't be used as a version" in ready("install", "demo@../../x", "--yes", code=1)
    assert run(home) == "demo 1.2"


def test_a_program_already_there_is_put_back(ready, home):
    mine = home / ".local/bin/demo"
    mine.parent.mkdir(parents=True)
    mine.write_bytes(program("mine 0.9"))
    mine.chmod(0o755)
    assert "0.9        1.1     other   ~/.local/bin/demo, not installed by dot" in row(ready, "demo")
    assert "~/.local/bin/demo (a file)" in ready("install", "demo", "--yes")
    assert run(home) == "demo 1.1"
    ready("uninstall", "demo", "--yes")
    assert run(home) == "mine 0.9"


def test_uninstall_works_without_the_catalog(ready, home):
    ready("install", "demo", "--yes")
    ready.toml("")
    assert "dot uninstall demo" in ready("status")
    (ready.folder / "dot.toml").unlink()
    ready("uninstall", "demo", "--yes")
    assert not os.path.lexists(home / ".local/bin/demo")


def test_offline(ready, home, github):
    ready("install", "demo@1.0", "--yes")
    assert "? unknown" in row(ready, "demo", "--offline")
    ready("status")
    github.server.shutdown()
    github.server.server_close()
    out = row(ready, "demo", "--refresh")
    assert "↑ upgrade" in out and "check failed: can't reach 127.0.0.1" in out
    assert "couldn't check demo" in ready("outdated", "--refresh")
