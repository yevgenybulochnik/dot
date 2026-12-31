"""The interface, driven with real key presses in a terminal that isn't there."""

import asyncio

import pytest
from fake_github import DEMO
from textual.widgets import DataTable, Static

from dot import cli
from dot.errors import DotError
from dot.tui import DotApp, run_tui


class Screen:
    """Presses keys and reads what's shown."""

    def __init__(self, app, pilot):
        self.app, self.pilot, self.main = app, pilot, app.screen

    async def until(self, ready, what: str = "") -> None:
        for _ in range(500):
            await self.pilot.pause(0.01)
            if ready():
                return
        raise AssertionError(f"waited too long for {what or ready}: {self.app.screen} {self.app.screen.sub_title}")

    async def loaded(self) -> None:
        def ready() -> bool:
            workers = [w for w in self.app.workers if w.group == "load" and not w.is_finished]
            return self.app.screen is self.main and self.main.overview is not None and not workers

        await self.until(ready, "the list")

    async def press(self, *keys: str) -> None:
        await self.pilot.press(*keys)
        await self.pilot.pause()

    def rows(self, table: str = "tools") -> dict[str, str]:
        found = self.app.screen.query_one(f"#{table}", DataTable)
        return {key.value: " | ".join(map(str, found.get_row(key))) for key in found.rows}

    @property
    def detail(self) -> str:
        return str(self.main.query_one("#detail-text", Static).content)

    @property
    def messages(self) -> str:
        return "\n".join(note.message for note in self.app._notifications)


@pytest.fixture
def tui(paths):
    """Runs a test's steps in the interface."""

    def drive(steps, size: tuple[int, int] = (110, 34)) -> None:
        async def go() -> None:
            app = DotApp(paths)
            async with app.run_test(size=size, notifications=True) as pilot:
                screen = Screen(app, pilot)
                await screen.loaded()
                await steps(screen)

        asyncio.run(go())

    return drive


@pytest.mark.parametrize("size", [(110, 34), (44, 20)])
def test_the_tools(ready, tui, capsys, size):
    async def steps(s: Screen) -> None:
        assert "- | 1.1 | ✗ missing" in s.rows()["demo"] and "not installed" in s.detail

    capsys.readouterr()
    tui(steps, size)
    assert capsys.readouterr() == ("", "")  # all of it went to the interface


def test_what_dot_did_not_install(dot, tui, home, github):
    (home / ".local/bin").mkdir(parents=True)
    dot.toml('[tool.sh]\nmethod = "system"\n[tool.nope]\nmethod = "system"\napt = "nope-dev"\n')

    async def steps(s: Screen) -> None:
        assert "system" in s.rows()["sh"] and "nope-dev" in s.rows()["nope"]

    tui(steps)


def test_a_mistake_in_dot_toml_keeps_the_list(ready, tui):
    async def steps(s: Screen) -> None:
        ready.toml("[tool.demo")
        await s.press("r")
        await s.until(lambda: "dot.toml" in s.messages)
        assert "demo" in s.rows()
        ready.toml(DEMO.replace("tool.demo", "tool.other"))
        await s.press("r")
        await s.loaded()
        assert list(s.rows()) == ["other"]

    tui(steps)


def test_moving_around(dot, tui, github):
    names = [f"t{i:02}" for i in range(40)]
    dot.toml("".join(f'[tool.{name}]\nmethod = "system"\n' for name in names))

    async def steps(s: Screen) -> None:
        for key, row in (("j", 1), ("G", 39), ("k", 38), ("g", 0)):
            await s.press(key)
            assert s.main.current() == names[row], key
        await s.press("ctrl+d")
        assert int(s.main.current()[1:]) > 5
        await s.press("m")
        assert "showing missing" in s.main.sub_title and len(s.rows()) == 40
        await s.press("u")
        assert s.rows() == {} and "Nothing to upgrade" in s.detail
        await s.press("u")
        assert len(s.rows()) == 40
        await s.press("question_mark")
        assert s.main.query("HelpPanel")
        await s.press("question_mark")
        assert not s.main.query("HelpPanel")

    tui(steps)


def test_without_a_connection(ready, tui, github):
    github.server.shutdown()
    github.server.server_close()

    async def steps(s: Screen) -> None:
        assert "check failed: can't reach" in s.rows()["demo"]

    tui(steps)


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
