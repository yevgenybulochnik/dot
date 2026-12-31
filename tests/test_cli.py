def test_init_needs_a_folder_with_a_catalog(dot, home, paths):
    before = paths.profile.read_text()
    assert "isn't a folder" in dot("init", str(home / "nope"), code=1)
    (home / "empty").mkdir()
    assert "~/empty has no dot.toml" in dot("init", str(home / "empty"), code=1)
    assert (
        paths.profile.read_text()
        == before
        == '# What this machine uses, written by dot.\ndotfiles = "~/dotfiles"\nconfigs = []\n'
    )
