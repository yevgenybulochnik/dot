"""dot versions: which versions a tool has had, and the list dot saves so it needn't ask every time."""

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
