from dot import links as links_module


def state_of(dot, name: str) -> str:
    """A config's line in dot status."""
    return next(line for line in dot("status").splitlines() if line.startswith(name))


def test_link_and_unlink(dot, home, paths):
    assert "- not linked" in state_of(dot, "zsh")
    dot("link", "zsh")
    assert (home / ".zshrc").readlink() == dot.folder / ".zshrc"
    assert "✓ linked" in state_of(dot, "zsh")
    assert 'configs = ["zsh"]' in paths.profile.read_text()
    dot("link", "zsh")
    dot("unlink", "zsh", "--yes")
    assert not links_module.occupied(home / ".zshrc")
    assert "configs = []" in paths.profile.read_text()
