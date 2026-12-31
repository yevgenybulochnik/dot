"""Uninstalling tools and unlinking configs. Both work without a catalog, so they can clean up what left it."""

from dot.configs import unlink_config
from dot.errors import DotError
from dot.methods import METHODS
from dot.output import BOLD, DIM, RED, paint, plural, say
from dot.paths import Paths
from dot.run import Progress
from dot.session import open_catalog
from dot.state import Profile, State, save_profile
from dot.tools import uninstall


def show_removal(kind: str, names: list[str], state: State, paths: Paths) -> None:
    say(paint("Uninstall" if kind == "tool" else "Unlink", BOLD))
    for name in names:
        if kind == "tool":
            _show_uninstall(name, state, paths)
            continue
        say(f"  {name}")
        for record in state.configs[name]:
            back = ", and puts back what was there" if record.backup else ""
            say(paint(f"    removes {paths.tilde(record.path)}{back}", DIM))


def _show_uninstall(name: str, state: State, paths: Paths) -> None:
    tool = state.tools[name]
    say(f"  {name} {tool.version}")
    say(paint(f"    {METHODS[tool.method].removal(name, tool, paths)}", DIM))
    if users := linked_configs_that_need(name, state, paths):
        say(f"    still needed by {plural(len(users), 'linked config')}: {', '.join(users)}")
    for record in tool.links:
        if record.backup:
            say(paint(f"    puts back {paths.tilde(record.path)}", DIM))


def linked_configs_that_need(tool: str, state: State, paths: Paths) -> list[str]:
    try:
        catalog = open_catalog(paths)
    except DotError:  # it's only a hint
        return []
    linked = [config for name, config in catalog.configs.items() if name in state.configs]
    return [config.name for config in linked if tool in catalog.needed_tools(config)]


def carry_out_removal(
    kind: str, names: list[str], state: State, profile: Profile, paths: Paths, progress: Progress | None = None
) -> list[str]:
    """Returns the ones that failed. What worked is saved, also when it's interrupted."""
    progress, failed = progress or Progress(), []
    try:
        for name in names:
            if progress.stopping:
                say(f"not removed: {name}")
                continue
            progress.update(kind, name, None)
            try:
                if kind == "tool":
                    uninstall(name, state, paths)
                else:
                    unlink_config(name, state, paths)
            except (DotError, OSError) as e:
                failed.append(name)
                progress.update(kind, name, False)
                say(f"{paint('failed', RED)} {name}: {e}")
                continue
            if kind == "tool":
                profile.tools = [tool for tool in profile.tools if tool != name]
                profile.hold.pop(name, None)
            else:
                profile.configs = [config for config in profile.configs if config != name]
            progress.update(kind, name, True)
            say(f"{'uninstalled' if kind == 'tool' else 'unlinked'} {name}")
    finally:
        save_profile(profile, paths)
    return failed
