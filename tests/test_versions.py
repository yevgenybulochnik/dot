"""Changing versions over time: upgrade, rollback, hold, and sync."""

import pytest
from fake_github import DEMO, demo, row, run

from dot import tools


def test_upgrade(ready, home, github):
    assert "not installed: dot install demo" in ready("upgrade", "demo")
    ready("install", "demo", "--yes")
    out = ready("upgrade", "demo")
    assert "1.1 is the latest version" in out and "Nothing to upgrade" in out
    github.release("me/demo", "v1.2", demo("1.2"))
    assert "pass --yes" in ready("upgrade", "--all", code=1)
    assert "demo 1.1 -> 1.2" in ready("upgrade", "--all", "--yes")  # upgrades always check again
    assert run(home) == "demo 1.2"
    assert ready("upgrade", "--all") == "Nothing to upgrade.\n"
    assert "or pass --all" in ready("upgrade", code=1)


def test_upgrade_leaves_pinned_and_unordered_versions(ready, home, github):
    ready.toml(DEMO + 'pin = "1.0"\n')
    ready("install", "demo", "--yes")
    assert "pinned to 1.0 in dot.toml" in ready("upgrade", "demo")
    assert "change the pin" in ready("install", "demo@1.1", "--yes", code=1)
    assert "change the pin" in ready("rollback", "demo", "--yes", code=1)
    ready.toml(DEMO)
    github.release("me/demo", "nightly", demo("nightly"))
    ready("install", "demo@nightly", "--yes")
    github.latest["me/demo"] = "v1.1"
    assert "≠ differs" in row(ready, "demo", "--refresh")
    assert "dot install demo@1.1 switches to it" in ready("upgrade", "demo")
    assert run(home) == "demo nightly"


def test_upgrade_needs_a_fresh_check(ready, home, github):
    ready("install", "demo", "--yes")
    github.server.shutdown()
    github.server.server_close()
    assert "can't find the latest version: can't reach" in ready("upgrade", "--all", code=1)
    assert run(home) == "demo 1.1"


def test_rollback_uses_the_version_on_disk_and_holds_it(ready, home, github, paths):
    ready("install", "demo", "--yes")
    assert "dot has only had 1.1" in ready("rollback", "demo", "--yes", code=1)
    github.release("me/demo", "v1.2", demo("1.2"))
    ready("upgrade", "demo", "--yes")
    downloads = github.asked("/storage")

    out = ready("rollback", "demo", "--yes")
    assert "demo 1.2 -> 1.1  on disk already" in out and "held at 1.1" in out
    assert run(home) == "demo 1.1"
    assert "held" in row(ready, "demo") and 'hold = { "demo" = "1.1" }' in paths.profile.read_text()
    assert "held at 1.1: dot unhold demo lets it upgrade" in ready("upgrade", "--all", "--yes")
    assert run(home) == "demo 1.1"

    assert "no longer held" in ready("rollback", "demo", "--yes")  # and forward again
    assert run(home) == "demo 1.2" and "✓ latest" in row(ready, "demo")
    assert github.asked("/storage") == downloads


def test_rollback_downloads_a_version_that_is_gone(ready, home, github, paths):
    ready("install", "demo@1.0", "--yes")
    ready("install", "demo@1.1", "--yes")
    (paths.tools / "demo/1.0/demo").unlink()
    assert "demo-1.0-linux-amd64.tar.gz" in ready("rollback", "demo", "--yes")
    assert run(home) == "demo 1.0"


def test_hold_and_unhold(ready, home, github, paths):
    assert "not installed by dot: demo" in ready("hold", "demo", code=1)
    ready("install", "demo", "--yes")
    assert "Held: demo 1.1" in ready("hold", "demo")
    github.release("me/demo", "v1.2", demo("1.2"))
    ready("upgrade", "--all", "--yes")
    assert run(home) == "demo 1.1"
    assert "Held: nothing" in ready("unhold", "demo")
    ready("upgrade", "--all", "--yes")
    assert run(home) == "demo 1.2"
    ready("hold", "demo")
    ready("uninstall", "demo", "--yes")
    assert "hold = {}" in paths.profile.read_text()


def test_choosing_the_latest_version_lets_go_of_a_hold(ready):
    assert "held at 1.0" in ready("install", "demo@1.0", "--yes")
    assert "no longer held" in ready("install", "demo@1.1", "--yes")
    assert "held" not in ready("install", "demo@1.1", "--yes")


def test_a_repair_keeps_the_version(ready, home, paths):
    ready("install", "demo@1.0", "--yes")
    (paths.tools / "demo/1.0/demo").unlink()
    assert "dot install demo repairs it" in ready("upgrade", "demo", code=1)
    ready("install", "demo", "--yes")
    assert run(home) == "demo 1.0" and "held" in row(ready, "demo")


SYNC = DEMO + '[config.zsh]\nlinks = { ".zshrc" = "~/.zshrc" }\nrequires = ["demo"]\n'


def test_sync_sets_up_a_machine_from_its_profile(ready, home, paths):
    ready.toml(SYNC)
    assert "lists nothing yet" in ready("sync")
    paths.profile.write_text('dotfiles = "~/dotfiles"\nconfigs = ["zsh", "old"]\ntools = ["demo", "gone"]\n')
    assert "pass --yes" in ready("sync", code=1)
    out = ready("sync", "--yes")
    assert (
        "tool gone is in ~/.config/dot/profile.toml but no longer in dot.toml: skipped" in out and "config old" in out
    )
    assert run(home) == "demo 1.1" and (home / ".zshrc").is_symlink()
    assert "needs tools" not in out
    assert '"gone"' in paths.profile.read_text()  # it may only be missing from this branch of the dotfiles


def test_sync_gives_a_new_machine_the_held_version(ready, home, paths):
    ready.toml(SYNC)
    paths.profile.write_text('dotfiles = "~/dotfiles"\ntools = ["demo"]\nhold = { demo = "1.0" }\n')
    ready("sync", "--yes")
    assert run(home) == "demo 1.0" and "held" in row(ready, "demo")
    ready("unhold", "demo")
    ready("upgrade", "demo", "--yes")
    assert "Everything is in place" in ready("sync") and run(home) == "demo 1.1"


def test_sync_repairs_and_then_has_nothing_to_do(ready, home, github):
    ready.toml(SYNC)
    ready("install", "demo", "--yes")
    ready("link", "zsh")
    assert "Everything is in place: 1 tool and 1 config." in ready("sync")
    (home / ".zshrc").unlink()
    (home / ".local/bin/demo").unlink()
    github.release("me/demo", "v1.2", demo("1.2"))
    ready("sync")  # only links to put back, so nothing to ask
    assert run(home) == "demo 1.1" and (home / ".zshrc").is_symlink()  # sync doesn't upgrade
    ready.toml(SYNC.replace("[config", 'pin = "1.0"\n[config'))
    ready("sync", "--yes")
    assert run(home) == "demo 1.0"


def test_tools_that_were_only_required_are_not_remembered(ready, home, paths):
    app = '[tool.app]\nrepo = "me/demo"\nasset = "demo-*-linux-amd64.tar.gz"\nbin = { app = "demo" }\n'
    ready.toml(DEMO + app + 'requires = ["demo"]\n')
    ready("install", "app", "--yes")
    assert run(home, "app") == run(home) == "demo 1.1"
    assert 'tools = ["app"]' in paths.profile.read_text()


def test_ctrl_c_keeps_what_was_done(ready, home, github, paths, monkeypatch):
    ready.toml(DEMO + '[tool.last]\nrepo = "me/demo"\nasset = "demo-*-linux-amd64.tar.gz"\nbin = { last = "demo" }\n')
    carry_out = tools.carry_out

    def stop_at_last(plan, *args):
        if plan.tool.name == "last":
            raise KeyboardInterrupt
        carry_out(plan, *args)

    monkeypatch.setattr("dot.run.carry_out", stop_at_last)
    ready("install", "--all", "--yes", code=130)
    assert run(home) == "demo 1.1" and 'tools = ["demo"]' in paths.profile.read_text()


@pytest.mark.parametrize("command", ["upgrade", "rollback", "install", "uninstall", "hold"])
def test_a_config_is_not_a_tool(ready, command):
    ready.toml(SYNC)
    ready(command, "zsh", code=0 if command == "uninstall" else 1)
