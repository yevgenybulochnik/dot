# dot

Install the tools my dotfiles use and link their configs, per user, with no sudo.

## Development

```bash
uv sync
uv run ruff check
uv run ruff format --check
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
