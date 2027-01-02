# dot

Install the tools my dotfiles use and link their configs, per user. It never uses sudo unless you tell it to.

## Use

```bash
uv tool install git+https://github.com/yevgenybulochnik/dot
dot init ~/dotfiles    # the folder with your dot.toml: only needed once
dot                    # opens the interface
dot status             # what's linked and installed, and what isn't
dot link nvim agents   # or --all
dot install nvim fzf   # or --all, or fzf@0.60.0 for a given version
dot outdated           # installed tools with a newer version
dot upgrade --all      # or the tools you name
dot versions nvim      # every version there is to choose from
dot rollback nvim      # back to the version before, held there until dot unhold nvim
dot sync               # install and link what this machine uses, and repair it
dot sync --system      # the same, plus the system packages it needs, with sudo
dot unlink nvim
dot uninstall nvim
```

**No `dot.toml` yet?** `dot init` offers to create one. It has an example of each kind of config, tool and agent skill, and a list of every setting. The examples are commented out, so nothing is managed until you remove the `#` from the ones you want.

[example/dot.toml](example/dot.toml) is a filled-in one, and [example/bootstrap.sh](example/bootstrap.sh) sets up a new machine.

- **Mistakes in `dot.toml`** are listed all together, and nothing is changed until they're fixed. `dot status` is a quick way to check the file.
- **Nothing is lost:** a file that's in the way is moved to `~/.local/state/dot/backups`, and `dot unlink` or `dot uninstall` puts it back.
- **Editing** a linked file changes it in your dotfiles, so there's nothing to run afterwards.
- **`"folder/*"`** links each item in a folder on its own. Run `dot link` again after adding or removing one; `dot status` shows `! changed` until you do.
- **Two configs can link to the same place**, such as one for home and one for work. dot links only one of them at a time: `dot unlink` one before linking the other.

### Interface

`dot` on its own opens a list of your tools, with a second tab for configs. Every change shows its plan first: `enter` goes ahead and `q` goes back.

| Key | What it does |
| --- | --- |
| `tab`, or `h` and `l` | Switch between tools and configs |
| `j` `k` `g` `G` `ctrl+d` `ctrl+u` | Move, as in vim. The arrow keys and the mouse work too |
| `space` | Select. Without a selection, keys act on the current row |
| `i` | Install, upgrade or repair a tool, or link a config |
| `x` | Uninstall a tool, or unlink a config |
| `n` | Install the tools a config needs |
| `b` / `H` | Roll back / hold, or let go of a hold |
| `v` | List a tool's versions, and install the one you choose |
| `U` | Select everything with an upgrade |
| `u` / `m` | Show only upgrades / only what's missing |
| `s` / `r` | Sync / check for new versions now |
| `?` / `q` | List all keys / go back a screen, or quit from the list |

While it's installing, `q` stops after the current tool. `escape` works like `q`, except that it never quits.

If something needs system packages, `S` in the review installs them first. The interface makes way for the terminal, so `sudo` can ask for your password there, and comes back when `apt` or `brew` is done. `enter` goes ahead without them.

### Tools

A tool's `method` in `dot.toml` says where it comes from:

| `method` | What dot does |
| --- | --- |
| `github-release` (the default) | Downloads a GitHub release |
| `download` | The same, from the project's own site. Go is the only one so far: `source = "go"` |
| `uv-tool` | Runs `uv tool install`, for a package on PyPI or, with a `url`, in a git repository. A tool uv already has isn't installed again |
| `git` | Clones a repository, into its `path` if it has one, and runs its `setup`. A checkout of your own, there or in one of its `elsewhere` folders, is left alone |
| `system` | Shows the `apt` or `brew` command to run, or runs it with `--system` |

Releases are kept whole in `~/.local/share/dot/NAME/VERSION`, with links to their commands in `~/.local/bin`, plus their man pages and shell completions. The version before the current one stays on disk. Git checkouts are in `~/.local/share/dot/NAME`, or in the tool's `path`.

- **Checksums:** a download that doesn't match the checksum GitHub publishes isn't installed. dot warns when there isn't one.
- **`path`** puts a git checkout where the project itself expects it, such as `path = "~/.nvm"`. Then `.zshrc` can load it from there on every machine, with or without dot. What's there already is never replaced, moved or deleted: `dot status` shows it as `other`.
- **Changing `path` later** doesn't move the checkout. `dot status` says where it is, and to uninstall the tool and install it again.
- **Uninstalling a git tool** deletes its checkout and everything in it. For nvm, that includes the Node.js versions it installed, and their global npm packages.
- **A `url` for a `uv-tool`** is for Python tools that aren't on PyPI. It follows the repository's main branch: `url = "https://github.com/me/tool.git"`. Its `package` is the name in the project's `pyproject.toml`, with any extras, such as `package = "tool[fast]"`.
- **`with`** installs other packages next to a `uv-tool`, for features that need them. `with = ["tabulate"]` lets VisiData save tables as `github`, for example. After changing it, run `dot install` again; `dot status` shows when that's needed.
- **`pin`** in `dot.toml` keeps a tool on one version. After changing it, run `dot install` again to switch.
- **Requests:** GitHub allows 60 an hour without a login. dot uses the token from `GITHUB_TOKEN` or `gh auth login` if there is one.
- **zsh completions** need `fpath=(~/.local/share/zsh/site-functions $fpath)` in `.zshrc`, before `compinit`. That includes dot's own: `dot init` sets up `tab` for its commands, options, and the tools and configs in your `dot.toml`. bash finds them by itself if it has the `bash-completion` package.

### Agent skills

A tool can come with skills for coding agents. List them in `skills`, and dot links each one into `~/.claude/skills` for Claude Code and `~/.agents/skills` for opencode and pi:

```toml
[tool.marimo-pair]
method = "git"
repo = "marimo-team/marimo-pair"
skills = ["skills/marimo-pair"]                # a folder with a SKILL.md

[tool.herdr]
repo = "herdrdev/herdr"
asset = "herdr-{os}-{arch}"
os = { macos = "macos" }
arch = { arm64 = "aarch64" }
skills = { herdr = { cmd = "herdr --skill" } } # a command that prints the skill
```

- **They follow the tool:** upgrading or rolling back changes the skill too, and uninstalling removes it. Set `pin` to stay on a version you've read, as your agents do what a skill says.
- **`{ NAME = "folder" }`** gives a skill another name. The folder is `"."` when the whole repository is the skill.
- **For a `uv-tool`**, it's a folder in the installed package. `src/tool/skill` in the repository is usually `tool/skill` there.
- **A skill of your own with the same name** is moved aside, and `dot uninstall` puts it back.
- **After changing `skills`** in `dot.toml`, run `dot install NAME` again.
- **Skills you write yourself** can stay in your dotfiles. Link them with a config, as `agents` does in [`example/dot.toml`](example/dot.toml).

### System packages

Some tools need a package from the system, like the `libatomic1` that Node.js needs on Linux. dot shows the command for you to run. With `--system`, `dot install` and `dot sync` run it themselves:

- **They go first**, so tools that need them work straight away. The plan shows the exact command before you agree to it.
- **If it fails** or you press `ctrl+c`, dot stops there and hasn't changed anything itself. If `apt` can't find a package, run `sudo apt update` and try again.
- **`--yes` alone never runs it.** `--system --yes` does, and `apt` doesn't ask either. With passwordless sudo, that sets up a machine with nobody watching.
- **Uninstalling** is up to you, because other programs may use the package too.

### Versions

- **`dot upgrade`** always checks for new versions first. It leaves held and pinned tools alone.
- **`dot rollback`** goes back to the version a tool had before, without a download if it's still on disk. Run it again to go forward.
- **`dot versions`** lists what you can install with `dot install TOOL@VERSION`, except pre-releases. It marks the version you have and any still on disk. GitHub gives the last 100, and older ones can be installed too.
- **The lists are saved** in `~/.cache/dot`, until there's a newer version or a week has passed. `--refresh` gets one again now.
- **Holds:** rolling back or installing an older version holds the tool there. `dot hold` does it by hand, and `dot unhold` lets it upgrade again.
- **Pin or hold?** A `pin` is in `dot.toml`, so it applies on every machine. A hold is only for this one.
- **`dot sync`** works from `~/.config/dot/profile.toml`, where dot keeps what you installed, linked and held on this machine. Copy that file to set up another one the same way: held tools get the version they're held at, and the rest get the latest. It never upgrades what's already there. Add `--system` for the system packages those tools and configs need; one that nothing in the profile needs isn't included.

### Coding agents

The `agents` config in the example shares one `AGENTS.md` and one folder of skills between Claude Code, opencode and pi. To support another agent, add its paths to the lists.

- Change your global instructions in the dotfiles folder: Claude Code won't edit a file through a link.
- opencode also reads `~/.claude/skills`, so it sees skills you link only for Claude Code.

## Development

```bash
uv sync
uv run pytest
uv run ruff check
uv run ruff format --check
```

The tests use a temporary home folder. To try dot by hand on a clean machine, run `docker compose run --rm ubuntu`.

[pre-commit](https://pre-commit.com) runs ruff and checks the commit message each time you commit. Set it up once per clone, and it covers every worktree:

```bash
uv tool install pre-commit
pre-commit install --allow-missing-config
```

### Commits

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org): `type(scope): summary`.

| Type | Typically includes |
| --- | --- |
| `feat` | A new command, option or `dot.toml` field, or other new behaviour |
| `fix` | A correction to something that didn't work as intended |
| `docs` | The README, help for contributors, and the files in `example/` |
| `test` | New or updated tests, with no change to what dot does |
| `refactor` | Code moved, renamed or simplified, with no change to what dot does |
| `chore` | Everything else: project setup, dependencies, CI and dev tooling |

- **Scope:** optional, named after what users see, such as `install`, `link` or `catalog`
- **Breaking changes:** add `!` before the colon when changing the CLI, the `dot.toml` format or saved state

```
feat(link): link configs into place
fix(install): pick the right asset on arm64
feat(catalog)!: rename requires to needs
```
