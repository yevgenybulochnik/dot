"""The interface that plain dot opens."""

import pytest

from dot import cli
from dot.errors import DotError
from dot.tui import run_tui


def test_dot_without_a_command(dot, monkeypatch, paths):
    assert "CONFIG" in dot()  # not a terminal, so it's the status
    opened = []
    monkeypatch.setattr("dot.tui.run_tui", lambda paths: opened.append(paths) or 0)
    monkeypatch.setattr(cli.sys, "stdin", type("Terminal", (), {"isatty": lambda self: True})())
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True, raising=False)
    dot()
    assert opened == [paths]


def test_problems_are_reported_before_it_opens(dot, paths):
    dot.toml("[tool.demo")
    with pytest.raises(DotError, match=r"dot\.toml"):
        run_tui(paths)
