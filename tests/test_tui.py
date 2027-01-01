"""The interface, driven with real key presses in a terminal that isn't there."""

import asyncio
import io
import signal
import threading
from contextlib import contextmanager, redirect_stdout

import pytest
from fake_github import DEMO, demo, run
from rich.color import ColorSystem
from test_methods import WITH
from test_skills import PRINTS, SKILL, skill, with_skill
from textual.widgets import DataTable, RichLog, Static

from dot import cli, net
from dot.errors import DotError
from dot.state import load_profile, load_state, locked
from dot.tui import DotApp, ReviewScreen, RunScreen, run_tui

ZSH = '[config.zsh]\ndescription = "my shell"\nlinks = { ".zshrc" = "~/.zshrc" }\nrequires = ["demo"]\n'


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

    async def review(self, *keys: str) -> str:
        """Press keys that open a review, and return its text."""
        await self.pilot.press(*keys)
        await self.until(lambda: isinstance(self.app.screen, ReviewScreen), "the review")
        return str(self.app.screen.query_one("#review Static", Static).content)

    async def versions(self) -> None:
        """Open the versions of the current tool, and wait for the list."""
        await self.pilot.press("v")
        await self.until(lambda: self.app.screen is not self.main and self.rows("versions"), "the versions")

    async def review_again(self, key: str) -> str:
        """Press a key that ends this review and opens another one, and return its text."""
        before = self.app.screen
        await self.pilot.press(key)
        await self.until(lambda: self.app.screen not in (before, self.main), "another screen")
        assert isinstance(self.app.screen, ReviewScreen)
        return str(self.app.screen.query_one("#review Static", Static).content)

    async def go(self, key: str = "enter") -> str:
        """Go ahead, and return the log once it's finished."""
        await self.pilot.press(key)
        await self.until(lambda: isinstance(self.app.screen, RunScreen) and self.app.screen.finished, "the run")
        return self.log()

    def log(self) -> str:
        return "\n".join(line.text for line in self.app.screen.query_one(RichLog).lines)

    async def back(self) -> None:
        await self.pilot.press("escape")
        await self.loaded()

    def rows(self, table: str = "") -> dict[str, str]:
        found = self.app.screen.query_one(f"#{table or self.main.tab}", DataTable)
        return {key.value: " | ".join(map(str, found.get_row(key))) for key in found.rows}

    @property
    def keys(self) -> dict[str, str]:
        """What the footer says this screen's own keys do."""
        active = self.app.screen.active_bindings.values()
        return {a.binding.key: a.binding.description for a in active if a.node is self.app.screen and a.binding.show}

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
def test_install_upgrade_roll_back_and_uninstall(ready, tui, home, github, paths, capsys, size):
    async def steps(s: Screen) -> None:
        assert "- | 1.1 | ✗ missing" in s.rows()["demo"] and "not installed" in s.detail
        assert "install  demo 1.1" in await s.review("i")
        assert not (home / ".local/bin/demo").exists()
        assert "installing demo 1.1" in await s.go() and "done" in s.rows("progress")["tool demo"]
        await s.back()
        assert "1.1 | 1.1 | ✓ latest" in s.rows()["demo"]

        github.release("me/demo", "v1.2", demo("1.2"))
        await s.press("r")
        await s.loaded()
        assert "1.1 | 1.2 | ↑ upgrade" in s.rows()["demo"] and "1 upgrade" in s.main.sub_title
        assert "upgrade  demo 1.1 -> 1.2" in await s.review("U", "i")
        await s.go()
        await s.back()
        assert "1.1: b goes back to it" in s.detail

        assert "on disk already" in await s.review("b")
        await s.go()
        await s.back()
        assert run(home) == "demo 1.1" and "held" in s.rows()["demo"] and "H lets it go" in s.detail
        await s.press("H")
        assert "Can upgrade again: demo" in s.messages and "↑ upgrade" in s.rows()["demo"]

        assert "deletes ~/.local/share/dot/demo" in await s.review("x")
        await s.go()
        await s.back()
        assert "✗ missing" in s.rows()["demo"]

    capsys.readouterr()
    tui(steps, size)
    assert capsys.readouterr() == ("", "")  # all of it went to the interface
    assert load_state(paths).tools == {} and load_profile(paths).tools == []


def test_configs(ready, tui, home):
    ready.toml(DEMO + ZSH)
    (home / ".zshrc").write_text("mine")

    async def steps(s: Screen) -> None:
        await s.press("tab")
        assert "~/.zshrc will be moved aside; needs demo" in s.rows()["zsh"]
        assert "a file is there" in s.detail and "demo ✗" in s.detail and "my shell" in s.detail
        assert "Moved aside first" in await s.review("i")
        assert "zsh needs tools that aren't installed: demo" in await s.go()
        await s.back()
        assert "✓ linked" in s.rows()["zsh"] and "puts back ~/.zshrc" in s.detail
        assert "install  demo 1.1" in await s.review("n")
        await s.go()
        await s.back()
        assert "demo ✓" in s.detail
        await s.press("n")
        assert "Everything zsh needs is installed" in s.messages
        await s.review("x")
        await s.go()
        await s.back()
        assert "- not linked" in s.rows()["zsh"]

    tui(steps)
    assert (home / ".zshrc").read_text() == "mine"


def test_going_back_changes_nothing(ready, tui, paths, home):
    async def steps(s: Screen) -> None:
        await s.press("space")
        assert "●" in s.rows()["demo"] and "1 selected" in s.main.sub_title
        await s.review("i")
        with pytest.raises(DotError, match="another dot is running"), locked(paths):
            pass  # what's reviewed can't change under it
        await s.back()
        assert "●" in s.rows()["demo"]  # still selected
        with locked(paths):
            await s.press("i")
            await s.until(lambda: "another dot is running" in s.messages)
        await s.review("i")  # and it works again once the other one is done

    tui(steps)
    assert load_state(paths).tools == {} and not (home / ".local/bin/demo").exists()


def test_nothing_to_change(ready, tui):
    ready("install", "demo", "--yes")

    async def steps(s: Screen) -> None:
        assert "1.1 is the latest version" in await s.review("i")
        await s.press("enter")
        assert isinstance(s.app.screen, ReviewScreen)  # there's nothing to go ahead with
        await s.back()
        assert "Everything is in place: 1 tool and 0 configs." in await s.review("s")
        await s.back()
        assert "dot has only had 1.1" in await s.review("b")
        await s.back()
        await s.press("U")
        assert "Nothing to upgrade" in s.messages

    tui(steps)


def test_what_dot_did_not_install(dot, tui, home, github):
    (home / ".local/bin").mkdir(parents=True)
    dot.toml('[tool.sh]\nmethod = "system"\n[tool.nope]\nmethod = "system"\napt = "nope-dev"\n')

    async def steps(s: Screen) -> None:
        assert "system" in s.rows()["sh"] and "nope-dev" in s.rows()["nope"]
        await s.press("x")
        await s.press("H")
        assert "dot didn't install sh" in s.messages and "not installed by dot: sh" in s.messages
        await s.press("j")
        assert "sudo apt install nope-dev" in await s.review("i")

    tui(steps)


def test_sync_and_warnings_show_in_the_review(ready, tui, home, paths):
    ready.toml(DEMO + ZSH)
    paths.profile.write_text('dotfiles = "~/dotfiles"\nconfigs = ["zsh"]\ntools = ["demo", "gone"]\n')

    async def steps(s: Screen) -> None:
        text = await s.review("s")
        assert "tool gone is in" in text and "install  demo 1.1" in text and "link     zsh" in text
        await s.go()
        assert list(s.rows("progress")) == ["tool demo", "config zsh"]

    tui(steps)
    assert run(home) == "demo 1.1" and (home / ".zshrc").is_symlink()


TWO = DEMO + '[tool.last]\nrepo = "me/demo"\nasset = "demo-*-linux-amd64.tar.gz"\nbin = { last = "demo" }\n'


def test_stopping_and_quitting_during_a_run(ready, tui, home, monkeypatch, paths):
    ready.toml(TWO)
    started, go_on = threading.Event(), threading.Event()
    download = net.download

    def slow(*args, **kwargs):
        started.set()
        go_on.wait(10)
        return download(*args, **kwargs)

    monkeypatch.setattr(net, "download", slow)

    async def steps(s: Screen) -> None:
        await s.press("space", "space")
        await s.review("i")
        await s.press("enter")
        await s.until(started.is_set)
        await s.press("ctrl+q")
        still_running, messages, keys = s.app.is_running, s.messages, s.keys
        await s.press("q")
        title = s.app.screen.sub_title
        go_on.set()
        await s.until(lambda: s.app.screen.finished)  # before any check, so a failure can't leave it hanging
        assert still_running and "Still working. q stops after this one" in messages
        assert keys["q"] == "Stop after this one" and "stopping after this one" in title
        assert "Stopped before: last" in s.log()
        assert "done" in s.rows("progress")["tool demo"] and "waiting" in s.rows("progress")["tool last"]
        await s.back()
        assert "✓ latest" in s.rows()["demo"] and "✗ missing" in s.rows()["last"]
        await s.press("q")
        await s.until(lambda: not s.app.is_running)

    tui(steps)
    assert run(home) == "demo 1.1" and load_profile(paths).tools == ["demo"]


def test_q_goes_back_one_screen_at_a_time(ready, tui):
    async def steps(s: Screen) -> None:
        await s.review("i")
        assert s.keys["q"] == "Back" and "escape" not in s.keys
        await s.press("q")
        await s.loaded()
        await s.versions()
        assert s.keys["q"] == "Back" and "escape" not in s.keys
        await s.press("q")
        assert s.app.screen is s.main and s.app.is_running
        await s.review("i")
        await s.go()
        assert s.keys["q"] == "Back to the list"
        await s.press("q")
        await s.loaded()
        await s.press("q")
        await s.until(lambda: not s.app.is_running)

    tui(steps)


def test_a_failure_shows_and_the_rest_goes_on(ready, tui, home, github):
    ready.toml(TWO.replace('bin = { last = "demo" }', 'bin = { last = "not-in-it" }'))

    async def steps(s: Screen) -> None:
        await s.press("space", "space")
        await s.review("i")
        log = await s.go()
        assert "Not installed: last" in log and "not-in-it" in log
        assert "failed" in s.rows("progress")["tool last"] and "done" in s.rows("progress")["tool demo"]

    tui(steps)
    assert run(home) == "demo 1.1"


def test_a_bug_shows_and_leaves_the_interface_working(ready, tui, monkeypatch):
    def broken(*args):
        raise ZeroDivisionError("oops")

    monkeypatch.setattr("dot.run.carry_out", broken)

    async def steps(s: Screen) -> None:
        await s.review("i")
        assert "failed: oops" in await s.go()
        await s.back()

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


def test_messages_keep_their_square_brackets(ready, tui):
    async def steps(s: Screen) -> None:
        ready.toml('[tools.demo]\nmethod = "system"\n')
        await s.press("r")
        await s.until(lambda: s.app.screen.query("Toast"), "the message")
        assert "[config.NAME], not [tools]" in s.app.screen.query("Toast").last().render().plain

    tui(steps)


def test_what_left_dot_toml_is_mentioned(ready, tui):
    ready("install", "demo", "--yes")
    ready.toml("")

    async def steps(s: Screen) -> None:
        assert "dot uninstall demo removes it" in s.messages
        assert "dot.toml has no tools yet" in s.detail
        await s.press("i", "x", "space", "H", "b", "u", "l", "i", "n", "x")  # none of them have anything to act on
        assert "dot.toml has no configs yet" in s.detail and s.app.screen is s.main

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


def test_colors(ready, tui):
    def shown(color, colors: ColorSystem) -> str:
        """How it looks in a terminal with this many colors."""
        return color.rich_color.downgrade(colors).get_truecolor().hex

    async def steps(s: Screen) -> None:
        table = s.main.table()
        behind = s.main.styles.background
        assert behind.brightness < 0.06 and behind.b > behind.r  # dark, and blue rather than grey
        current = table.get_component_styles("datatable--cursor").background
        for colors in (ColorSystem.TRUECOLOR, ColorSystem.EIGHT_BIT, ColorSystem.STANDARD):
            assert shown(current, colors) != shown(behind, colors), colors  # the current row always stands out
        assert s.app.ansi_theme.ansi_colors[2] == (0x9E, 0xCE, 0x6A)  # so "green" goes with the rest

    tui(steps)


def test_without_a_connection(ready, tui, github):
    github.server.shutdown()
    github.server.server_close()

    async def steps(s: Screen) -> None:
        assert "check failed: can't reach" in s.rows()["demo"]
        assert "can't" in await s.review("i")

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


# --- system packages --------------------------------------------------------------


@pytest.fixture
def terminal(monkeypatch) -> list[str]:
    """What was shown on the terminal while the interface was out of the way."""
    shown: list[str] = []

    @contextmanager
    def suspend(self):
        with redirect_stdout(io.StringIO()) as out:
            yield
        shown.append(out.getvalue())

    monkeypatch.setattr(DotApp, "suspend", suspend)
    return shown


def test_going_ahead_without_system_packages(apt, tui, home, terminal):
    async def steps(s: Screen) -> None:
        text = await s.review("i")
        assert "install  demo 1.1" in text and "System packages (needs sudo)\n  sudo apt install extra" in text
        assert s.keys["enter"] == "Go ahead without them" and s.keys["S"] == "Go ahead with them"
        assert "To install the system packages, run:\n  sudo apt install extra" in await s.go()

    tui(steps)
    assert terminal == [] and not (home / "ran").exists() and run(home) == "demo 1.1"


def test_system_packages_first(apt, tui, home, terminal):
    async def steps(s: Screen) -> None:
        await s.review("i")
        log = await s.go("S")  # straight on to the rest, as that was in the review too
        assert "installing demo 1.1" in log and "To install the system packages" not in log
        assert list(s.rows("progress")) == ["tool demo"]
        await s.back()
        assert "✓ latest" in s.rows()["demo"] and "system" in s.rows()["extra"]
        await s.review("x")
        assert "S" not in s.keys and s.keys["enter"] == "Go ahead"

    tui(steps)
    assert terminal == ["$ sudo apt install extra\n  done\n\n"]
    assert (home / "ran").read_text() == "sudo apt install extra\n"


def test_only_system_packages(apt, tui, home, terminal):
    async def steps(s: Screen) -> None:
        await s.press("j")
        await s.review("i")
        assert "enter" not in s.keys and s.keys["S"] == "Install them"
        await s.press("S")
        await s.loaded()  # nothing else to do, so it's back at the list
        assert "Installed extra" in s.messages and "system" in s.rows()["extra"]

    tui(steps)
    assert len(terminal) == 1 and not (home / ".local/bin/demo").exists()


def test_system_packages_that_fail(apt, tui, home, terminal, monkeypatch):
    (home / "sudo-fails").touch()

    def wait(prompt: str) -> str:
        print(prompt)
        signal.raise_signal(signal.SIGINT)  # a second ctrl+c, while the error is still on screen
        return ""

    monkeypatch.setattr("builtins.input", wait)

    async def steps(s: Screen) -> None:
        await s.review("i")
        text = await s.review_again("S")
        assert text.startswith("sudo apt install extra failed, so dot hasn't changed anything")
        assert "install  demo 1.1" in text and s.keys["S"] == "Go ahead with them"
        assert "failed" in terminal[0] and "Press enter to go back to dot" in terminal[0]  # so it can be read
        (home / "sudo-fails").unlink()
        assert "installing demo 1.1" in await s.go("S")

    tui(steps)
    assert (home / "ran").read_text() == "sudo apt install extra\n" * 2


def test_reviewing_again_when_there_is_more_to_do(apt, tui, home, terminal, monkeypatch):
    # Nothing dot could plan before, like a git tool on a machine without git.
    new = '[tool.new]\nrepo = "me/demo"\nasset = "demo-*-linux-amd64.tar.gz"\nbin = { new = "demo" }\n'
    toml = DEMO + 'requires = ["new"]\n' + new
    monkeypatch.setattr("dot.tui.install_packages", lambda command: apt.toml(toml))

    async def steps(s: Screen) -> None:
        await s.review("i")
        text = await s.review_again("S")
        assert text.startswith("There's more to do now that the system packages are here.")
        assert "install  new" in text and "S" not in s.keys

    tui(steps)
    assert not (home / ".local/bin/demo").exists()


def test_system_packages_that_are_still_missing(apt, tui, home, terminal, monkeypatch):
    monkeypatch.setattr("dot.tui.install_packages", lambda command: None)

    async def steps(s: Screen) -> None:
        await s.review("i")
        text = await s.review_again("S")
        assert text.startswith("apt finished, but dot still can't find extra") and "Installed" not in s.messages
        assert "installing demo 1.1" in await s.go()

    tui(steps)


def test_the_list_is_up_to_date_after_a_failure(apt, tui, home, terminal, monkeypatch):
    def halfway(command: list[str]) -> None:
        (home / "fake/extra").symlink_to("/bin/true")
        raise DotError("it failed halfway")

    monkeypatch.setattr("dot.tui.install_packages", halfway)
    monkeypatch.setattr("builtins.input", lambda prompt: "")

    async def steps(s: Screen) -> None:
        await s.press("space")
        await s.review("i")
        assert "it failed halfway" in await s.review_again("S")
        await s.back()
        assert "system" in s.rows()["extra"] and "●" in s.rows()["demo"]

    tui(steps)


# --- versions ---------------------------------------------------------------------


def test_choosing_a_version(ready, tui, home):
    ready("install", "demo", "--yes")

    async def steps(s: Screen) -> None:
        assert s.keys["v"] == "Versions"
        await s.versions()
        assert list(s.rows("versions")) == ["1.1", "1.0"]
        assert "2026-01-02 | ✓ installed, latest" in s.rows("versions")["1.1"]
        assert "demo: 2 versions · checked just now" in s.app.screen.sub_title
        await s.press("escape")
        assert s.app.screen is s.main

        await s.versions()
        await s.press("j")
        assert "install  demo 1.1 -> 1.0" in await s.review("enter")
        assert "held at 1.0" in await s.go()
        await s.back()
        assert "1.0 | 1.1 | held" in s.rows()["demo"]
        await s.versions()
        assert "on disk" in s.rows("versions")["1.1"]
        assert "install  demo 1.0 -> 1.1" in await s.review("k", "enter")  # it starts at the installed one

    tui(steps)
    assert run(home) == "demo 1.0"


def test_versions_that_cannot_be_listed(ready, tui, github):
    ready.toml('[tool.sh]\nmethod = "system"\n' + DEMO)

    async def steps(s: Screen) -> None:
        await s.press("v")
        await s.until(lambda: "sh comes from your package manager" in s.messages and s.app.screen is s.main)
        await s.press("j")
        await s.versions()
        github.fail = 403
        await s.press("r")
        await s.until(lambda: "this is the list from before: GitHub's request limit is used up" in s.messages)
        assert list(s.rows("versions")) == ["1.1", "1.0"]
        github.fail = None
        github.release("me/demo", "v1.2", {})
        await s.press("r")
        await s.until(lambda: list(s.rows("versions")) == ["1.2", "1.1", "1.0"])
        await s.press("escape", "l", "v")  # configs have no versions
        assert s.app.screen is s.main

    tui(steps)


# --- skills -----------------------------------------------------------------------


def test_changed_skills_in_the_interface(ready, tui, home, github):
    github.release("me/demo", "v2.0", with_skill("2.0"))
    ready("install", "demo", "--yes")
    ready.toml(PRINTS)

    async def steps(s: Screen) -> None:
        assert "its skills aren't linked" in s.detail
        assert "relink   demo" in await s.review("i")
        await s.go()
        await s.back()
        assert "its skills aren't linked" not in s.detail

    tui(steps)
    assert skill(home, "demo") == f"{SKILL}2.0\n"


# --- extra packages ---------------------------------------------------------------


def test_changed_extra_packages_in_the_interface(uv, tui, home):
    uv("install", "lint", "--yes")
    uv.toml(WITH)

    async def steps(s: Screen) -> None:
        assert "its extra packages aren't as in dot.toml" in s.detail
        assert "install  lint 1.5  uv tool install --with plug" in await s.review("i")
        await s.go()
        await s.back()
        assert "its extra packages" not in s.detail

    tui(steps)
    assert "plug" in (home / "uv-with/lint").read_text()
