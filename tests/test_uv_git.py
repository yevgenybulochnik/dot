"""Python tools that uv installs straight from a git repository."""

import subprocess

import pytest
from fake_github import row
from test_skills import SKILL, skill, skills


@pytest.fixture
def url(github) -> str:
    return f"{github.url}/me/nvm.git"


@pytest.fixture
def lint(uv, repo, url) -> str:
    """A tool whose repository has commits, and releases that don't matter."""
    return f'[tool.lint]\nmethod = "uv-tool"\npackage = "lint[fast]"\nurl = "{url}"\n'


def by_hand(home, *args: str) -> None:
    subprocess.run([home / "fake/uv", "tool", "install", "--quiet", *args], check=True)


def test_it_follows_the_repository(uv, home, repo, url, lint):
    uv.toml(lint)
    first = repo.git("rev-parse", "HEAD")[:7]
    assert "✗ missing" in row(uv, "lint")
    assert f"lint {first}  uv tool install 'lint[fast] @ git+{url}@{first}'" in uv("install", "lint", "--yes")
    assert f"{first}    {first}  ✓ latest" in row(uv, "lint")
    later = repo.commit("later")
    assert f"{first}    {later}  ↑ upgrade" in row(uv, "lint", "--refresh")
    uv.toml(lint + 'with = ["plug"]\n')  # doesn't upgrade it too
    assert f"lint {first}  uv tool install --with plug 'lint[fast] @ git+{url}@{first}'" in uv("sync", "--yes")
    assert f"lint {first} -> {later}  uv tool install --with plug" in uv("upgrade", "lint", "--yes")
    assert f"{later}    {later}  ✓ latest" in row(uv, "lint")
    assert "uv tool uninstall lint" in uv("uninstall", "lint", "--yes")
    assert "✗ missing" in row(uv, "lint") and not (home / ".local/bin/lint").exists()


def test_it_has_no_versions_to_choose_from(uv, repo, url, lint):
    uv.toml(lint)
    uv("install", "lint", "--yes")
    repo.commit("later")
    uv("upgrade", "lint", "--yes")
    for command in (("install", "lint@1.0", "--yes"), ("versions", "lint")):
        assert f"follows {url}, which has no versions to choose from" in uv(*command, code=1)
    assert f"it follows {url}, which has no versions to go back to" in uv("rollback", "lint", "--yes", code=1)


def test_a_copy_uv_already_has(uv, home, repo, url, lint):
    uv.toml(lint)
    commit = repo.git("rev-parse", "HEAD")[:7]
    by_hand(home, "lint==1.2")
    note = f"uv has it, but not from {url}: dot install lint changes that"
    assert note in row(uv, "lint")
    assert f"install  lint {commit}  uv tool install" in uv("install", "lint", "--yes")
    assert f"{commit}    {commit}  ✓ latest" in row(uv, "lint")

    uv("uninstall", "lint", "--yes")
    by_hand(home, f"lint @ git+{url}@{commit}")
    assert f"uv already has {commit}, and dot will manage it from now on" in uv("install", "lint")


def test_a_copy_that_was_replaced_by_hand(uv, home, repo, lint):
    uv.toml(lint)
    uv("install", "lint", "--yes")
    by_hand(home, "lint==1.2")
    assert "1.2 " in row(uv, "lint") and "↑ upgrade" in row(uv, "lint")
    uv("upgrade", "lint", "--yes")
    assert "✓ latest" in row(uv, "lint")


def test_changing_where_it_comes_from(uv, home, repo, url, lint):
    plain = (uv.folder / "dot.toml").read_text()
    for before, after, was, now in ((plain, lint, "PyPI", url), (lint, plain, url, "PyPI")):
        uv.toml(before)
        uv("install", "lint", "--yes")
        uv.toml(after)
        note = f"dot installed it from {was}, and dot.toml now says {now}: dot uninstall lint, then install it again"
        assert note in row(uv, "lint")
        assert note in uv("install", "lint", "--yes", code=1) and note in uv("upgrade", "lint", "--yes", code=1)
        uv("uninstall", "lint", "--yes")
        uv("install", "lint", "--yes")
        assert "✓ latest" in row(uv, "lint")
        uv("uninstall", "lint", "--yes")


def test_skills_in_the_installed_package(uv, home, repo, lint):
    def commit(text: str) -> None:
        (repo.folder / "lint/skill").mkdir(parents=True, exist_ok=True)
        (repo.folder / "lint/skill/SKILL.md").write_text(f"{SKILL}{text}\n")
        repo.commit(text)

    commit("one")
    uv.toml(lint)
    uv("install", "lint", "--yes")
    uv.toml(lint + 'skills = { linting = "lint/skill" }\n')
    assert "its skills aren't linked as in dot.toml" in row(uv, "lint")
    assert "relink   lint  links its skills" in uv("sync", "--yes")
    assert skill(home, "linting") == f"{SKILL}one\n" and "✓ latest" in row(uv, "lint")
    commit("two")
    uv("upgrade", "lint", "--yes")
    assert skill(home, "linting") == f"{SKILL}two\n"
    uv("uninstall", "lint", "--yes")
    assert skills(home) == []

    uv.toml(lint + 'skills = ["src/lint/skill"]\n')  # where it is in the repository
    assert "lint has no skill skill: there's no SKILL.md in src/lint/skill" in uv("install", "lint", "--yes")
    assert skills(home) == [] and "✓ latest" in row(uv, "lint")
