"""System packages with --system, using a sudo and an apt that only act inside the test's home folder."""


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
