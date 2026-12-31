# dot

Install the tools my dotfiles use and link their configs, per user, with no sudo.

> [!NOTE]
> Linking configs works. Installing tools doesn't yet: dot reads the `[tool.NAME]` entries, but only to say which tools a config still needs.

## Use

```bash
uv tool install git+https://github.com/yevgenybulochnik/dot
dot init ~/dotfiles    # the folder with your dot.toml: only needed once
dot status             # what's linked and what isn't
dot link nvim agents   # or --all
dot unlink nvim
```

[example/dot.toml](example/dot.toml) shows the file format, and [example/bootstrap.sh](example/bootstrap.sh) sets up a new machine.

- **Nothing is lost:** a file that's in the way is moved to `~/.local/state/dot/backups`, and `dot unlink` puts it back.
- **Editing** a linked file changes it in your dotfiles, so there's nothing to run afterwards.
- **`"folder/*"`** links each item in a folder on its own. Run `dot link` again after adding or removing one; `dot status` shows `! changed` until you do.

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
