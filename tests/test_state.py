import pytest

from dot.state import Profile, Record, State, load_profile, load_state, locked, save_profile, save_state


def test_state_and_profile_round_trip(paths, home):
    state = State({"a": [Record(home / "x", home / "d/x", home / "b/x"), Record(home / "y", home / "d/y")]})
    save_state(state, paths)
    assert load_state(paths) == state
    save_profile(Profile('~/my "dötfiles"', ["b", "a", "b"]), paths)
    assert load_profile(paths) == Profile('~/my "dötfiles"', ["a", "b"])


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"configs": {"zsh": {"links": [{"path": "/x"}]}}}'])
def test_unreadable_state_is_never_saved_over(dot, paths, text):
    paths.state_file.write_text(text)
    assert "state.json" in dot("link", "zsh", code=1)
    assert paths.state_file.read_text() == text
    assert not (paths.home / ".zshrc").is_symlink()


@pytest.mark.parametrize("text", ["configs = [", "configs = 1\n", 'dotfile = "~/dotfiles"\n', 'hold = ["demo"]\n'])
def test_unreadable_profile_is_never_saved_over(dot, paths, monkeypatch, text):
    paths.profile.write_text(text)
    monkeypatch.setenv("DOT_DIR", str(dot.folder))
    assert "profile.toml" in dot("link", "zsh", code=1)
    assert "profile.toml" in dot("init", str(dot.folder), code=1)
    assert paths.profile.read_text() == text


def test_only_one_dot_changes_things_at_a_time(dot, paths):
    with locked(paths):
        assert "another dot is running" in dot("link", "zsh", code=1)
        assert "not linked" in dot("status")  # reading is fine
