import gzip
import os

import pytest
from fake_github import program, tar, zipped

from dot import system
from dot.methods.base import folder_of

DEMO = """
[tool.demo]
repo = "me/demo"
asset = "demo-*-{os}-{arch}.tar.gz"
arch = { x86_64 = "amd64" }
man = ["man/*.1"]
completions = { zsh = { cmd = "demo completion zsh" }, bash = "demo.bash" }
"""


def demo(version: str) -> dict[str, bytes]:
    files = {"demo": program(f"demo {version}"), "man/demo.1": b"page", "man/README": b"", "demo.bash": b"complete"}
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
    assert "demo 1.1  demo-1.1-linux-amd64.tar.gz" in out and "warning" not in out
    assert run(home) == "demo 1.1"
    share = home / ".local/share"
    assert (share / "man/man1/demo.1").read_text() == "page"
    assert (share / "zsh/site-functions/_demo").read_text() == "completions for zsh\n"
    assert (share / "bash-completion/completions/demo").read_text() == "complete"
    assert sorted(p.name for p in (share / "dot/demo").iterdir()) == ["1.1", "current"]
    assert 'tools = ["demo"]' in paths.profile.read_text()
    assert "✓ latest" in row(ready, "demo")

    assert "1.1 is already installed" in ready("install", "demo")  # nothing to ask, so no --yes
    ready("uninstall", "demo", "--yes")
    left = [p for p in home.rglob("*") if p.is_symlink() or "demo" in p.name]
    assert left == [] and "tools = []" in paths.profile.read_text()


def test_nothing_happens_without_a_yes(ready, home):
    assert "pass --yes" in ready("install", "demo", code=1)
    assert not (home / ".local/share/dot").exists()


def test_the_token_only_goes_to_the_api(ready, github):
    ready("install", "demo", "--yes")
    assert {path.split("/")[1]: auth for path, auth in github.requests} == {
        "me": None,
        "api": "Bearer secret",
        "get": None,
        "storage": None,
    }


def test_the_token_does_not_follow_a_redirect(ready, home, github):
    github.moved = True
    ready("install", "demo", "--yes")
    assert run(home) == "demo 1.1"
    assert [auth for path, auth in github.requests if path.startswith(("/api", "/moved"))] == ["Bearer secret", None]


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


def test_changing_the_pin_changes_the_version(ready, home):
    ready.toml(DEMO + 'pin = "1.0"\n')
    ready("install", "demo", "--yes")
    assert run(home) == "demo 1.0" and "pinned" in row(ready, "demo")
    ready.toml(DEMO + 'pin = "1.1"\n')
    assert "! changed" in row(ready, "demo")
    ready("install", "demo", "--yes")
    assert run(home) == "demo 1.1"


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


def test_a_bad_download_changes_nothing(ready, home, github):
    ready("install", "demo@1.0", "--yes")
    github.corrupt = True
    assert "doesn't match its published checksum" in ready("install", "demo@1.1", "--yes", code=1)
    assert run(home) == "demo 1.0"
    assert sorted(p.name for p in (home / ".local/share/dot/demo").iterdir()) == ["1.0", "current"]
    github.corrupt, github.digests = False, False
    out = ready("install", "demo@1.1", "--yes")
    assert "no checksum to check it against" in out and "couldn't be checked" in out


def test_damage_is_noticed_and_repaired(ready, home, github):
    ready("install", "demo", "--yes")
    (home / ".local/bin/demo").unlink()
    assert "its links are missing" in row(ready, "demo")
    downloads = github.asked("/storage")
    ready("install", "demo")
    assert run(home) == "demo 1.1" and github.asked("/storage") == downloads
    (home / ".local/share/dot/demo/1.1/demo").unlink()
    assert "files are missing" in row(ready, "demo")
    ready("install", "demo", "--yes")
    assert run(home) == "demo 1.1"


def test_uninstall_works_without_the_catalog(ready, home):
    ready("install", "demo", "--yes")
    ready.toml("")
    assert "dot uninstall demo" in ready("status")
    (ready.folder / "dot.toml").unlink()
    ready("uninstall", "demo", "--yes")
    assert not os.path.lexists(home / ".local/bin/demo")


def test_requires_and_system_packages(ready, home, github):
    github.release("me/app", "app-2", {"app.gz": gzip.compress(program("app 2"))})
    app = '[tool.app]\nrepo = "me/app"\nasset = "app.gz"\ntag_prefix = "app-"\nrequires = ["demo", "zzz"]\n'
    ready.toml(DEMO + app + '[tool.zzz]\nmethod = "system"\n[config.app]\nlinks = { ".zshrc" = "~/.apprc" }\n')
    out = ready("install", "app", "--yes")
    assert run(home, "app") == "app 2" and run(home) == "demo 1.1"
    assert "skip     zzz       not installed" in out and "run:\n  install zzz with your package manager" in out
    assert "Not linked yet: dot link app" in out
    assert "Not installed: zzz" in ready("install", "zzz", code=1)
    ready("uninstall", "app", "demo", "--yes")
    ready("install", "app", "--no-deps", "--yes")
    assert not (home / ".local/bin/demo").exists()


def test_one_failure_does_not_stop_the_rest(ready, home):
    ready.toml(DEMO + '[tool.gone]\nrepo = "me/gone"\nasset = "x"\n')
    out = ready("install", "--all", "--yes", code=1)
    assert "error    gone: can't find the latest version" in out and "Not installed: gone" in out
    assert run(home) == "demo 1.1"


@pytest.mark.parametrize(
    ("files", "extra", "message"),
    [
        ({"x-linux": b""}, "", "no file matches demo-linux-x86_64* in me/demo 1"),
        ({"demo-linux-x86_64.zip": b"", "demo-linux-x86_64.tgz": b""}, "", "2 files match"),
        ({"demo-linux-x86_64.zip": b"junk"}, "", "can't unpack demo-linux-x86_64.zip"),
        ({"demo-linux-x86_64.tgz": tar({"d/bin/demo": b""})}, "", "has no demo, so change its bin in dot.toml"),
        ({"demo-linux-x86_64.tgz": tar({"../demo": b""})}, "", "can't unpack"),
    ],
)
def test_files_that_do_not_fit_are_explained(dot, home, github, files, extra, message):
    github.release("me/demo", "v1", files)
    dot.toml('[tool.demo]\nrepo = "me/demo"\nasset = "demo-{os}-{arch}*"\n')
    out = dot("install", "demo", "--yes", code=1)
    assert message in out
    assert not os.path.lexists(home / ".local/bin/demo")


@pytest.mark.parametrize(
    "files",
    [
        {"demo-linux-x86_64": program("demo 1")},
        {"demo-linux-x86_64.zip": zipped({"demo": program("demo 1")})},  # a zip needn't say it's a program
        {"demo-linux-x86_64.tar.gz": tar({"demo": program("demo 1")}, mode=0o644)},
        {"demo-linux-x86_64.tar.gz": tar({"demo": program("demo 1")}), "demo-linux-x86_64.deb": b""},
    ],
)
def test_ways_to_pack_a_program(dot, home, github, files):
    github.release("me/demo", "v1", files)
    dot.toml('[tool.demo]\nrepo = "me/demo"\nasset = "demo-{os}-{arch}*"\n')
    dot("install", "demo", "--yes")
    assert run(home) == "demo 1"


def test_two_names_for_one_program_and_a_shared_name(dot, home, github):
    github.release("me/bun", "v1", {"bun": program("bun 1")})
    dot.toml(
        '[tool.bun]\nrepo = "me/bun"\nasset = "bun"\nbin = { bun = "bun", bunx = "bun" }\n'
        '[tool.other]\nrepo = "me/bun"\nasset = "bun"\nbin = ["bunx"]\n'
    )
    assert "~/.local/bin/bunx is already linked by tool bun" in dot("install", "--all", "--yes", code=1)
    assert run(home, "bun") == run(home, "bunx") == "bun 1"


def test_a_program_that_does_not_run_is_reported(dot, home, github):
    github.release("me/demo", "v1", {"demo": program("missing libfoo", code=1)})
    dot.toml('[tool.demo]\nrepo = "me/demo"\nasset = "demo"\n')
    assert "is installed but doesn't run" in dot("install", "demo", "--yes")


def test_offline(ready, home, github):
    ready("install", "demo@1.0", "--yes")
    assert "? unknown" in row(ready, "demo", "--offline")
    ready("status")
    github.server.shutdown()
    github.server.server_close()
    out = row(ready, "demo", "--refresh")
    assert "↑ upgrade" in out and "check failed: can't reach 127.0.0.1" in out
    assert "couldn't check demo" in ready("outdated", "--refresh")


@pytest.mark.parametrize(("code", "message"), [(403, "request limit"), (401, "refused your token"), (500, "500")])
def test_github_errors(ready, github, code, message):
    github.fail = code
    assert message in ready("install", "demo", "--yes", code=1)


def test_links_that_fail_can_still_be_undone(ready, home):
    (home / ".local/share").mkdir(parents=True)
    (home / ".local/share/man").write_text("in the way of the man folder\n")
    assert "failed" in ready("install", "demo", "--yes", code=1)
    ready("uninstall", "demo", "--yes")
    assert not os.path.lexists(home / ".local/bin/demo")


def test_leftovers_of_a_killed_run_are_removed(ready, home, paths):
    leftover = folder_of("demo", paths) / ".new-old"
    leftover.mkdir(parents=True)
    ready("install", "demo", "--yes")
    assert not leftover.exists()


def test_config_needs_and_uninstall_mention_each_other(ready, home):
    ready.toml(DEMO + '[config.c]\nlinks = { ".zshrc" = "~/.c" }\nrequires = ["demo"]\n')
    assert "c needs tools that aren't installed: demo\nTo install them: dot install demo\n" in ready("link", "c")
    ready("install", "demo", "--yes")
    assert "still needed by 1 linked config: c" in ready("uninstall", "demo", "--yes")
