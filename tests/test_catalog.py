import pytest

from dot.catalog import load_catalog
from dot.errors import DotError


@pytest.fixture
def load(tmp_path, paths):
    def load(text: str):
        (tmp_path / "dot.toml").write_text(text)
        return load_catalog(tmp_path, paths)

    return load


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[config.a\n", "can't read"),
        ("[configs.a]\n", r"not \[configs\]"),
        ('[config]\nlinks = "x"\n', r"\[config.NAME\]"),
        ("[config.a]\n", "links nothing"),
        ('[config.a]\nlink = { x = "~/x" }\n', "did you mean links?"),
        ('[config.a]\nlinks = { x = "x" }\n', "must start with ~/"),
        ('[config.a]\nlinks = { x = "~other/x" }\n', "must start with ~/"),
        ("[config.a]\nlinks = { x = 1 }\n", "must link to a path"),
        ('[config.a.links]\ninit.lua = "~/x"\n', "in quotes"),
        ('[config.a]\nlinks = { "../x" = "~/x" }\n', "inside the dotfiles folder"),
        ('[config.a]\nlinks = { "/x" = "~/x" }\n', "inside the dotfiles folder"),
        ('[config.a]\nlinks = { x = "~/x" }\nrequires = ["nope"]\n', "requires nope"),
        ('[config.a]\nlinks = { x = "~/x" }\nrequires = "nope"\n', "requires must be a list"),
        ('[tool.a]\nmethod = "magic"\n', "unknown method, magic"),
        ('[tool.a]\nmethod = "git"\n', "a url or a repo"),
        ('[tool.a]\nrequires = ["b"]\n[tool.b]\nrequires = ["a"]\n', "loop: a -> b -> a"),
    ],
)
def test_mistakes_are_explained(load, text, message):
    with pytest.raises(DotError, match=message):
        load(text)
