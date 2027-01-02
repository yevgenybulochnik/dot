"""Git tools with a path: the checkout goes where the project itself expects it."""

import json

from fake_github import NVM

DEFAULT = ".local/share/dot/nvm"


def test_uninstall_deletes_the_folder_in_the_record(dot, home, repo, paths):
    dot.toml(NVM)
    dot("install", "nvm", "--yes")
    state = json.loads(paths.state_file.read_text())
    assert "folder" not in state["tools"]["nvm"]  # only kept when it's not the usual one, which older records also mean
    state["tools"]["nvm"]["folder"] = str(home / ".nvm")
    paths.state_file.write_text(json.dumps(state))
    (home / DEFAULT).rename(home / ".nvm")
    (home / DEFAULT).mkdir()
    dot.toml("")
    assert "deletes ~/.nvm and everything in it" in dot("uninstall", "nvm", "--yes")
    assert not (home / ".nvm").exists() and (home / DEFAULT).exists()
