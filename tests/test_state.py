from dot import state


def test_only_one_dot_changes_things_at_a_time(dot, paths):
    with state.locked(paths):
        assert "another dot is running" in dot("link", "zsh", code=1)
        assert "not linked" in dot("status")  # reading is fine
