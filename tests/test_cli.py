from dot.cli import main


def test_asks_for_init_first(home, capsys):
    assert main(["status"]) == 1
    assert "dot init ~/dotfiles" in capsys.readouterr().err


def test_init_needs_a_folder_with_a_catalog(dot, home, paths):
    before = paths.profile.read_text()
    assert "isn't a folder" in dot("init", str(home / "nope"), code=1)
    (home / "empty").mkdir()
    assert "~/empty has no dot.toml" in dot("init", str(home / "empty"), code=1)
    assert (
        paths.profile.read_text()
        == before
        == '# What this machine uses, written by dot. dot sync installs and links it again.\ndotfiles = "~/dotfiles"\nconfigs = []\ntools = []\nhold = {}\n'
    )


def test_dot_dir_wins_and_the_current_folder_does_not_matter(dot, home, monkeypatch):
    other = home / "other"
    other.mkdir()
    (other / "dot.toml").write_text('[config.vim]\nlinks = { v = "~/v" }\n')
    monkeypatch.chdir(other)
    assert "zsh" in dot("list")
    monkeypatch.setenv("DOT_DIR", str(other))
    assert "vim" in dot("list")


def test_no_command_shows_status(dot):
    assert dot() == dot("status")


def test_empty_catalog_and_wrong_names(dot):
    assert "no such config: nope (dot list shows them)" in dot("link", "nope", code=1)
    assert "name the configs" in dot("link", code=1)
    assert "nope: not linked by dot" in dot("unlink", "nope")
    dot.toml('[tool.fzf]\nmethod = "system"\n')
    assert "fzf" in dot("list")
    assert "TOOL" in dot("status")
    assert "fzf is a tool" in dot("link", "fzf", code=1)
    dot.toml("")
    dot("list")
