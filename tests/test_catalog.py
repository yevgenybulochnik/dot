from pathlib import Path

import pytest

from dot.catalog import load_catalog
from dot.errors import DotError


@pytest.fixture
def load(tmp_path, paths):
    def load(text: str):
        (tmp_path / "dot.toml").write_text(text)
        return load_catalog(tmp_path, paths)

    return load


def test_example_loads(paths):
    catalog = load_catalog(Path(__file__).parent.parent / "example", paths)
    assert {"nvim", "agents"} <= set(catalog.configs)
    assert {"nvim", "ripgrep"} <= set(catalog.tools)


def test_link_forms(load, home):
    links = load('[config.a.links]\nx = "~/x"\n"s/*" = ["{config}/s", "{data}/s"]\n').configs["a"].links
    assert (links[0].source, links[0].each, links[0].destinations) == ("x", False, (home / "x",))
    assert (links[1].source, links[1].each) == ("s", True)
    assert links[1].destinations == (home / ".config/s", home / ".local/share/s")


def test_needed_tools_come_after_what_they_require(load):
    catalog = load(
        '[config.a]\nlinks = { x = "~/x" }\nrequires = ["c"]\n[tool.c]\nmethod = "system"\nrequires = ["b"]\n[tool.b]\nmethod = "system"\nrequires = ["a"]\n[tool.a]\nmethod = "system"\n'
    )
    assert catalog.needed_tools(catalog.configs["a"]) == ["a", "b", "c"]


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
        ("[config.a]\nlinks = { x = [] }\n", "a list of paths"),
        ('[config.a.links]\ninit.lua = "~/x"\n', "in quotes"),
        ('[config.a]\nlinks = { "*.md" = "~/x" }\n', r"can only use \*"),
        ('[config.a]\nlinks = { "a/*/b" = "~/x" }\n', r"can only use \*"),
        ('[config.a]\nlinks = { "../x" = "~/x" }\n', "inside the dotfiles folder"),
        ('[config.a]\nlinks = { "/x" = "~/x" }\n', "inside the dotfiles folder"),
        ('[config.a]\nlinks = { x = "~/x" }\nrequires = ["nope"]\n', "requires nope"),
        ('[config.a]\nlinks = { x = "~/x" }\nrequires = "nope"\n', "requires must be a list"),
        ('[tool.a]\nmethod = "magic"\n', "unknown method, magic"),
        ("[tool.a]\n", "needs repo and asset"),
        ('[tool.a]\nmethod = "git"\nurl = "x"\npin = "1"\n', "can't have a pin"),
        ('[tool.a]\nmethod = "download"\nsource = "rust"\n', "a source dot knows"),
        ('[tool.a]\nmethod = "system"\nonly = "Linux"\n', "only must be linux or macos"),
        ('[tool.a]\nrepo = "a"\nasset = "a"\n', '"owner/name"'),
        ('[tool.a]\nrepo = "a/a"\nasset = "a-{version}-{os}"\n', r"can't use \{version\}, only \{os\} and \{arch\}"),
        ('[tool.a]\nrepo = "a/a"\nasset = "a"\nbin = ["../a"]\n', "inside the release"),
        ('[tool.a]\nrepo = "a/a"\nasset = "a"\nbin = []\n', "at least one bin"),
        ('[tool.a]\nrepo = "a/a"\nasset = "a"\ncompletions = { fish = "x" }\n', "not fish"),
        ('[tool.a]\nrepo = "a/a"\nasset = "a"\ncompletions = { zsh = { run = "x" } }\n', "cmd ="),
        ('[tool.a]\nrepo = "a/a"\nasset = "a"\nskills = ["../a"]\n', "inside the release"),
        ('[tool.a]\nrepo = "a/a"\nasset = "a"\nskills = ["."]\n', 'give it a name: skills = { NAME = "." }'),
        ('[tool.a]\nrepo = "a/a"\nasset = "a"\nskills = { "a/b" = "a" }\n', '"a/b" can\'t be the name of a skill'),
        (
            '[tool.a]\nrepo = "a/a"\nasset = "a"\nskills = { a = { run = "a" } }\n',
            "skill a must be a folder in the release or",
        ),
        ('[tool.a]\nrepo = "a/a"\nasset = "a"\nskills = { a = { cmd = "a \'" } }\n', "can't read the command"),
        (
            '[tool.a]\nmethod = "git"\nrepo = "a/a"\nskills = { a = { cmd = "a" } }\n',
            "skill a must be a folder in the checkout",
        ),
        (
            '[tool.a]\nmethod = "system"\nskills = ["a"]\n',
            "tool a can't have skills: its package manager has the files",
        ),
        (
            '[tool.a]\nmethod = "uv-tool"\nskills = { a = { cmd = "a" } }\n',
            "skill a must be a folder in the installed package",
        ),
        ('[tool.a]\nmethod = "uv-tool"\nskills = { a = "." }\n', "skill a must be a folder in the installed package"),
        (
            '[tool.a]\nmethod = "uv-tool"\ncompletions = { zsh = { cmd = "a" } }\n',
            "tool a can't have completions: only releases can",
        ),
        ('[tool.a]\nmethod = "git"\nurl = "a"\nman = ["a.1"]\n', "tool a can't have man: only releases can"),
        ('[tool.a]\nmethod = "git"\nurl = "a"\nwith = ["b"]\n', "tool a can't have with: only uv-tool can"),
        ('[tool.a]\nmethod = "uv-tool"\npath = "~/a"\n', "tool a can't have path: only git tools can"),
        ('[tool.a]\nmethod = "uv-tool"\nurl = "git@github.com:a/a.git"\n', "url must start with https:// or ssh://"),
        ('[tool.a]\nmethod = "uv-tool"\nurl = "https://a/a"\npin = "1"\n', "follows a url, so it can't have a pin"),
        (
            '[tool.a]\nmethod = "uv-tool"\nrepo = "a/a"\n',
            "tool a can't have a repo: uv-tool takes the url of a git repo",
        ),
        ('[tool.a]\nmethod = "system"\nurl = "https://a/a"\n', "tool a can't have a url: only git and uv-tool can"),
        ('[tool.a]\nmethod = "git"\nurl = "a"\npath = "a"\n', 'tool a: "a" must start with ~/'),
        ('[tool.a]\nmethod = "git"\nurl = "a"\npath = ""\n', 'tool a: "" must start with ~/'),
        ('[tool.a]\nmethod = "git"\nurl = "a"\npath = "~/.local/"\n', "path must be a folder of its own, not ~/.local"),
        ('[tool.a]\nmethod = "git"\nurl = "a"\npath = "{data}/dot"\n', "path must be a folder of its own"),
        (
            '[tool.a]\nmethod = "uv-tool"\nwith = ["b c"]\n',
            'with needs packages on PyPI, like "NAME" or "NAME>=1.0", not "b c"',
        ),
        ('[tool.a]\nmethod = "uv-tool"\nwith = ["b @ https://example.com/b.zip"]\n', "with needs packages on PyPI"),
        ('[tool.a]\nmethod = "system"\nversion_regex = "x"\n', "around the version"),
        ('[tool.a]\nmethod = "system"\nversion_cmd = "a \'"\n', "can't read the command"),
        ('[tool."../a"]\nmethod = "system"\n', "can only have letters"),
        ('[tool.a]\nmethod = "git"\n', "a url or a repo"),
        (
            '[tool.a]\nmethod = "system"\nrequires = ["b"]\n[tool.b]\nmethod = "system"\nrequires = ["a"]\n',
            "loop: a -> b -> a",
        ),
    ],
)
def test_mistakes_are_explained(load, text, message):
    with pytest.raises(DotError, match=message):
        load(text)


def test_every_mistake_is_listed_at_once(load):
    with pytest.raises(DotError) as error:
        load(
            '[config.git]\nlink = { x = "~/x" }\nrequires = ["gti", "fzf"]\n'
            '[tool.fzf]\nrepo = "fzf"\nasset = "fzf-{version}"\nbin = ["../fzf"]\n'
            '[confg.vim]\nlinks = { x = "~/x" }\n'
            '[config.a.links]\n"../x" = "~/x"\ny = "y"\n'
        )
    first, *mistakes = str(error.value).splitlines()
    assert first.endswith("dot.toml has 8 mistakes:")
    assert [line.split(" (")[0] for line in mistakes] == [
        "  config git has an unknown field, link",
        "  config git requires gti, which isn't a tool here",
        '  config a: "../x" must be a path inside the dotfiles folder',
        '  config a: "y" must start with ~/, {config}/, {data}/ or /',
        '  tool fzf: bin "../fzf" must be a path inside the release',
        '  tool fzf: repo must be "owner/name", as on GitHub',
        "  tool fzf: asset can't use {version}, only {os} and {arch}",
        "  use [tool.NAME] or [config.NAME], not [confg]",
    ]


def test_mistakes_that_follow_from_another_are_left_out(load):
    with pytest.raises(DotError) as error:
        load(
            '[config.a]\nlinks = { x = "~/x" }\nrequires = ["b", "c"]\n'
            '[tool.b]\nrepoo = "b/b"\nasset = "b"\n[tools.c]\nmethod = "system"\n'
        )
    assert [line.strip().split(" (")[0] for line in str(error.value).splitlines()[1:]] == [
        "tool b has an unknown field, repoo",
        "use [tool.NAME] or [config.NAME], not [tools]",
    ]
