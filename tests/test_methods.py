"""Tools that aren't GitHub releases: uv tools."""

import os
import subprocess

import pytest

UV = """#!/bin/sh
# Stands in for uv: a file per tool in ~/uv-tools, holding its version.
tools=$HOME/uv-tools bin=$HOME/.local/bin
mkdir -p "$tools" "$bin"
echo "$*" >> "$HOME/uv-log"
case "$2" in
list) for f in "$tools"/*; do [ -f "$f" ] && echo "$(basename "$f") v$(cat "$f")" && echo "- command"; done ;;
dir) echo "$bin" ;;
install)
    case "$4" in
    *==*) name=${4%%==*} version=${4#*==} ;;
    *@latest) name=${4%@latest} version=1.5 ;;
    esac
    [ "$version" = 99 ] && echo "error: there is no version of $name==99" >&2 && exit 1
    echo "$version" > "$tools/$name"
    printf '#!/bin/sh\\necho %s %s\\n' "$name" "$version" > "$bin/$name" && chmod +x "$bin/$name" ;;
uninstall) rm "$tools/$3" "$bin/$3" ;;
esac
exit 0
"""


def row(dot, name: str, *args: str) -> str:
    return next(line for line in dot("status", name, *args).splitlines() if line.startswith(name))


# --- uv ---------------------------------------------------------------------------


@pytest.fixture
def uv(dot, home, github, monkeypatch):
    (home / "fake").mkdir()
    (home / "fake/uv").write_text(UV)
    (home / "fake/uv").chmod(0o755)
    monkeypatch.setenv("PATH", f"{home}/fake:{os.environ['PATH']}")
    github.pypi["lint"] = "1.5"
    dot.toml('[tool.lint]\nmethod = "uv-tool"\npackage = "lint"\n')
    return dot


def test_uv_tool(uv, home, github):
    assert "✗ missing" in row(uv, "lint")
    assert "uv tool install lint@latest" in uv("install", "lint", "--yes")
    assert "tool install --quiet lint@latest\n" in (home / "uv-log").read_text()
    assert "1.5        1.5     ✓ latest" in row(uv, "lint")
    github.pypi["lint"] = "1.6"
    assert "↑ upgrade" in row(uv, "lint", "--refresh")
    assert "lint 1.5 -> 1.4" in uv("install", "lint@1.4", "--yes")
    assert "1.4 " in row(uv, "lint")
    assert "uv tool uninstall lint" in uv("uninstall", "lint", "--yes")
    assert "✗ missing" in row(uv, "lint") and not (home / ".local/bin/lint").exists()


def test_uv_errors_are_shown_and_change_nothing(uv, home, github):
    uv("install", "lint@1.4", "--yes")
    assert "there is no version of lint==99" in uv("install", "lint@99", "--yes", code=1)
    assert "1.4 " in row(uv, "lint")
    uv("uninstall", "lint", "--yes")
    (home / ".local/bin/lint").write_text("mine\n")
    assert "~/.local/bin/lint is there already and uv won't replace it" in uv("install", "lint", "--yes", code=1)
    del github.pypi["lint"]
    assert "PyPI has no package lint" in uv("status", "--refresh")


def test_tool_uv_already_has_is_adopted(uv, home):
    subprocess.run([home / "fake/uv", "tool", "install", "--quiet", "lint==1.2"], check=True)
    assert "uv      installed with uv" in row(uv, "lint")
    assert "adopt" in uv("install", "lint")  # nothing changes, so nothing to ask
    assert "tool install" not in (home / "uv-log").read_text().split("lint==1.2")[1]
    assert "1.2        1.5     ↑ upgrade" in row(uv, "lint")


def test_uv_tool_removed_or_changed_behind_dots_back(uv, home):
    uv("install", "lint", "--yes")
    subprocess.run([home / "fake/uv", "tool", "uninstall", "lint"], check=True)
    assert "files are missing" in row(uv, "lint")
    uv("uninstall", "lint", "--yes")
    uv("install", "lint", "--yes")
    uv.toml('[tool.lint]\nmethod = "system"\n')
    assert "dot installed it as uv-tool lint, and dot.toml has changed" in row(uv, "lint")
    assert "dot.toml has changed" in uv("install", "lint", "--yes", code=1)
    uv.toml("")
    uv("uninstall", "lint", "--yes")
    assert not (home / ".local/bin/lint").exists()
