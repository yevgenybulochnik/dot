def test_status(dot, home):
    assert "- not linked" in state_of(dot, "zsh")
    (home / ".zshrc").symlink_to(dot.folder / ".zshrc")
    assert "✓ linked" in state_of(dot, "zsh")


def state_of(dot, name: str) -> str:
    """A config's line in dot status."""
    return next(line for line in dot("status").splitlines() if line.startswith(name))
