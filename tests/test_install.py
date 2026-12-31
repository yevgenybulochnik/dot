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


def test_install(ready, home, paths, github):
    out = ready("install", "demo", "--yes")
    assert "demo 1.1  demo-1.1-linux-amd64.tar.gz" in out
    assert run(home) == "demo 1.1"
    assert sorted(p.name for p in (home / ".local/share/dot/demo").iterdir()) == ["1.1", "current"]
    assert 'tools = ["demo"]' in paths.profile.read_text()

    assert "1.1 is already installed" in ready("install", "demo")  # nothing to ask, so no --yes


def test_nothing_happens_without_a_yes(ready, home):
    assert "pass --yes" in ready("install", "demo", code=1)
    assert not (home / ".local/share/dot").exists()
