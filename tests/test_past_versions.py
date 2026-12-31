"""dot versions: which versions a tool has had, and the list dot saves so it needn't ask every time."""

import json

from fake_github import demo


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
