"""dot versions: which versions a tool has had, and the list dot saves so it needn't ask every time."""

import json

from fake_github import NVM, demo


def table(out: str) -> list[str]:
    """The versions it lists, without the heading and what comes after."""
    return [line.rstrip() for line in out.split("\n\n")[0].splitlines()[1:]]


def test_github_releases(ready, github):
    for tag in ("nightly", "v1.2-beta"):
        github.pre_releases.add(tag)
        github.releases["me/demo", tag] = {}
    github.releases["me/demo", "stable"] = {}  # it moves from version to version, so it isn't one
    github.release("me/demo", "v1.2", demo("1.2"))
    ready("install", "demo@1.1", "--yes")
    ready("install", "demo@1.0", "--yes")
    out = ready("versions", "demo")
    assert out.startswith("VERSION  RELEASED    STATUS\n")
    assert table(out) == [
        "1.2      2026-01-06  latest",
        "1.1      2026-01-02  on disk",
        "1.0      2026-01-01  ✓ installed, held",
    ]
    assert "3 versions, checked just now. To install one: dot install demo@VERSION\n" in out
    assert "no such tool: nope" in ready("versions", "nope", code=1)


def test_the_list_is_saved_until_there_is_a_newer_version(ready, github, paths):
    def lists() -> int:
        return github.asked("/api/repos/me/demo/releases?")

    def let_time_pass(name: str, hours: int) -> None:
        file = paths.cache / name
        saved = json.loads(file.read_text())
        for hit in saved.values():
            hit["checked"] -= hours * 3600
        file.write_text(json.dumps(saved))

    first = ready("versions", "demo")
    assert ready("versions", "demo") == first and lists() == 1

    let_time_pass("versions.json", 7)
    let_time_pass("latest.json", 7)  # so it checks for a newer version, which there isn't
    assert "2 versions, checked 7 h ago" in ready("versions", "demo") and lists() == 1

    github.release("me/demo", "v1.2", demo("1.2"))
    let_time_pass("latest.json", 7)
    assert table(ready("versions", "demo"))[0] == "1.2      2026-01-03  latest" and lists() == 2
    ready("versions", "demo", "--refresh")
    assert lists() == 3
    let_time_pass("versions.json", 7 * 24 + 1)  # there could be a fix for an older version by now
    ready("versions", "demo")
    assert lists() == 4


def test_a_list_that_cannot_be_updated(ready, github, paths):
    github.fail = 403
    assert "dot: GitHub's request limit is used up" in ready("versions", "demo", code=1)
    github.fail = None
    ready("versions", "demo")
    github.fail = 403
    out = ready("versions", "demo", "--refresh")
    assert "warning: this is the list from before: GitHub's request limit is used up" in out and "latest" in out
    (paths.cache / "versions.json").write_text("{broken")
    assert "request limit" in ready("versions", "demo", code=1)


def test_uv_tools(uv, github):
    def files(day: str, yanked: bool = False) -> list[dict]:
        return [{"upload_time": f"{day}T10:00:00", "yanked": yanked}]

    github.pypi_files["lint"] = {  # PyPI doesn't put them in order
        "1.10": files("2026-03-02"),
        "1.5": files("2026-04-01"),  # a fix for the older 1.x, after 1.10
        "1.9": files("2026-02-01"),
        "1.4": files("2026-01-01", yanked=True),
        "2.0b1": files("2026-05-01"),
        "1.3": [],
        "not-a-version": files("2020-01-01"),
    }
    uv("install", "lint", "--yes")
    assert table(uv("versions", "lint")) == [
        "1.5      2026-04-01  ✓ installed, latest",
        "1.10     2026-03-02",
        "1.9      2026-02-01",
    ]
    github.pypi.clear()
    uv.toml('[tool.other]\nmethod = "uv-tool"\npackage = "other"\n')
    assert "PyPI has no package other" in uv("versions", "other", code=1)


def test_go(dot, github):
    for version in ("1.28rc1", "1.27.5", "1.26.12"):
        github.go[f"go{version}"] = b""
    dot.toml('[tool.go]\nmethod = "download"\nsource = "go"\nbin = ["bin/go"]\nversion_cmd = "go version"\n')
    assert table(dot("versions", "go"))[-2:] == ["1.27.5   -", "1.26.12  -"]  # go.dev doesn't say when


def test_tools_without_versions(dot, repo):
    dot.toml(
        NVM + '[tool.plug]\nmethod = "git"\nurl = "https://example.com/plug.git"\n'
        '[tool.zsh]\nmethod = "system"\n[tool.empty]\nrepo = "me/empty"\nasset = "x.tar.gz"\n'
    )
    assert table(dot("versions", "nvm")) == ["1.1      2026-01-01  latest"]
    out = dot("versions", "plug", code=1)
    assert "dot: plug follows https://example.com/plug.git, which has no versions to choose from" in out
    assert "dot: zsh comes from your package manager, so dot can't choose its version" in dot("versions", "zsh", code=1)
    assert "dot: me/empty has no releases on GitHub" in dot("versions", "empty", code=1)


def test_a_long_list_is_cut_short(ready, github):
    for minor in range(2, 31):
        github.release("me/demo", f"v1.{minor}", {})
    github.release("me/demo", "v1.31", demo("1.31"))
    ready("install", "demo@1.0", "--yes")
    out = ready("versions", "demo")
    assert [line.split()[0] for line in table(out)] == [f"1.{minor}" for minor in range(31, 11, -1)] + ["1.0"]
    assert "✓ installed" in table(out)[-1]  # however old it is
    assert "32 versions, checked just now. --all lists the other 11. To install" in out
    assert len(table(ready("versions", "demo", "--all"))) == 32


def test_only_releases_named_like_the_latest(dot, github):
    dot.toml(
        '[tool.app]\nrepo = "me/app"\nasset = "app-*"\n[tool.lib]\nrepo = "me/app"\nasset = "lib-*"\ntag_prefix = "lib-v"\n'
    )
    for tag in ("0.9", "lib-v0.1", "v1.0", "lib-v0.2", "v1.1"):  # it has used v since 1.0
        github.release("me/app", tag, {})
    assert [line.split()[0] for line in table(dot("versions", "app"))] == ["1.1", "1.0", "0.9"]
    github.latest["me/app"] = "lib-v0.2"
    assert [line.split()[0] for line in table(dot("versions", "lib", "--refresh"))] == ["0.2", "0.1"]
