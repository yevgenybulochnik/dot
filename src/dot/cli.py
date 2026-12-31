"""The command line."""

import argparse
import os
import sys
import time
from collections.abc import Iterable
from pathlib import Path

from dot.catalog import FILE_NAME, Catalog, Tool, load_catalog
from dot.configs import config_status, missing_tools, plan_links, short_destinations, unlink_config
from dot.errors import DotError
from dot.latest import latest_versions
from dot.methods import METHODS
from dot.output import BOLD, DIM, GREEN, RED, paint, plural, print_table, say, warn
from dot.paths import Paths
from dot.run import Plans, confirm, run_plans
from dot.session import Session, open_catalog, open_session
from dot.state import State, load_profile, load_state, locked, save_profile
from dot.tools import (
    ToolPlan,
    detect_all,
    plan_installs,
    plan_rollbacks,
    plan_upgrades,
    tool_status,
    uninstall,
)


def cmd_init(args: argparse.Namespace, paths: Paths) -> int:
    folder = Path(os.path.abspath(os.path.expanduser(args.folder)))
    if not folder.is_dir():
        raise DotError(f"{paths.tilde(folder)} isn't a folder")
    catalog = load_catalog(folder, paths)
    with locked(paths):
        profile = load_profile(paths)
        profile.dotfiles = paths.tilde(folder)
        save_profile(profile, paths)
    found = f"{plural(len(catalog.configs), 'config')} and {plural(len(catalog.tools), 'tool')}"
    say(f"dot now uses {paths.tilde(folder / FILE_NAME)}: {found}. See them with dot list.")
    if os.environ.get("DOT_DIR"):
        warn("DOT_DIR is set, and it's used instead of this folder")
    return 0


def cmd_list(args: argparse.Namespace, paths: Paths) -> int:
    catalog = open_catalog(paths)
    width = max(map(len, [*catalog.tools, *catalog.configs]), default=0)
    sections = [
        ("Configs", [(c.name, c.description, short_destinations(c, paths)) for c in catalog.configs.values()]),
        ("Tools", [(t.name, t.description, t.method) for t in catalog.tools.values()]),
    ]
    for i, (title, rows) in enumerate(sections):
        if i:
            say()
        say(paint(title, BOLD))
        described = max((len(description) for _, description, _ in rows), default=0)
        for name, description, detail in rows:
            say(f"  {name:<{width}}  {description:<{described}}  {paint(detail, DIM)}")
        if not rows:
            say(paint("  none", DIM))
    return 0


def cmd_status(args: argparse.Namespace, paths: Paths) -> int:
    session = open_session(paths)
    catalog, state = session.catalog, session.state
    names = list(dict.fromkeys(args.names))
    if unknown := [name for name in names if name not in catalog.configs and name not in catalog.tools]:
        raise DotError(f"no such config or tool: {', '.join(unknown)} (dot list shows them)")
    configs = [name for name in catalog.configs if not names or name in names]
    tools = [catalog.tools[name] for name in catalog.tools if not names or name in names]
    if configs:
        show_configs(configs, catalog, state, paths, each_link=bool(names))
    if tools:
        if configs:
            say()
        rows, summary = tool_rows(tools, session, args)
        print_table(TOOL_HEADER, rows, 3)
        say(paint(f"\n{summary}", DIM))
    if not names:
        for kind, gone, remove in (
            ("config", set(state.configs) - set(catalog.configs), "unlink"),
            ("tool", set(state.tools) - set(catalog.tools), "uninstall"),
        ):
            for name in sorted(gone):
                warn(f"{kind} {name} is no longer in {FILE_NAME}: dot {remove} {name} removes it")
    return 0


def show_configs(names: list[str], catalog: Catalog, state: State, paths: Paths, each_link: bool) -> None:
    statuses = {name: config_status(catalog.configs[name], catalog, state, paths) for name in names}
    rows = []
    for name, status in statuses.items():
        config = catalog.configs[name]
        needs = missing_tools(config, catalog, paths)
        note = "; ".join(x for x in (status.note, needs and f"needs {', '.join(needs)}") if x)
        rows.append([name, status.label, short_destinations(config, paths), note])
    print_table(["CONFIG", "STATUS", "LINKS"], rows, 1)
    if not each_link:
        linked = sum(status.label.startswith("✓") for status in statuses.values())
        say(paint(f"\n{plural(len(rows), 'config')}, {linked} linked", DIM))
        return
    for name, status in statuses.items():
        if status.links:
            say()
            say(paint(name, BOLD))
        for link, how in status.links:
            source = link.target.relative_to(catalog.folder)
            say(f"  {paths.tilde(link.path)} -> {source}  {paint(how, GREEN if how == 'linked' else DIM)}")


TOOL_HEADER = ["TOOL", "INSTALLED", "LATEST", "STATUS"]


def tool_rows(tools: list[Tool], session: Session, args: argparse.Namespace) -> tuple[list[list[str]], str]:
    """A table row per tool, and a line that sums them up."""
    installed = detect_all(tools, session.state, session.paths)
    latest = latest_versions(tools, session.paths, refresh=args.refresh, offline=args.offline)
    rows = []
    for tool in tools:
        now, newest = installed[tool.name], latest.get(tool.name)
        status = tool_status(tool, now, newest, tool.name in session.profile.hold)
        notes = [now.note]
        if status == "! changed":
            notes.append(f"{FILE_NAME} pins {tool.pin}: dot install {tool.name} switches to it")
        if newest and newest.error:
            notes.append(f"check failed: {newest.error}")
        shown = (newest.version or "?") if newest else "-"
        rows.append([tool.name, now.version or "-", shown, status, "; ".join(note for note in notes if note)])
    upgrades = sum(row[3].startswith("↑") for row in rows)
    summary = f"{plural(len(rows), 'tool')}, {plural(upgrades, 'upgrade')}"
    if checked := [newest.checked for newest in latest.values() if newest.checked]:
        summary += f", latest versions checked {age(time.time() - min(checked))}"
    return rows, summary


def age(seconds: float) -> str:
    if seconds < 90:
        return "just now"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min ago"
    return f"{seconds / 3600:.0f} h ago" if seconds < 172800 else f"{seconds / 86400:.0f} days ago"


def cmd_outdated(args: argparse.Namespace, paths: Paths) -> int:
    session = open_session(paths)
    check_tools(args.names, session.catalog)
    tools = [tool for name, tool in session.catalog.tools.items() if name in (args.names or session.state.tools)]
    rows, summary = tool_rows(tools, session, args)
    if outdated := [row for row in rows if row[3].startswith("↑")]:
        print_table(TOOL_HEADER, outdated, 3)
    unchecked = [row[0] for row in rows if "check failed" in row[4]]
    if unchecked:
        warn(f"couldn't check {', '.join(unchecked)} (dot status says why)")
    elif not tools:
        say("dot hasn't installed any tools yet.")
    elif not outdated:
        say(f"Nothing to upgrade ({summary}).")
    if held := [f"{row[0]} {row[1]}" for row in rows if row[3] == "held" and row[1] != row[2]]:
        say(
            f"Held, though {'there are newer versions' if len(held) > 1 else 'there is a newer version'}: {', '.join(held)}"
        )
    return 0


def check_configs(names: list[str], catalog: Catalog) -> None:
    if unknown := [name for name in names if name not in catalog.configs]:
        tools = [name for name in unknown if name in catalog.tools]
        hint = f"{', '.join(tools)} is a tool" if len(tools) == len(unknown) == 1 else "dot list shows them"
        raise DotError(f"no such config: {', '.join(unknown)} ({hint})")


def check_tools(names: Iterable[str], catalog: Catalog) -> None:
    if unknown := [name for name in names if name not in catalog.tools]:
        hint = (
            f"{unknown[0]} is a config: dot link {unknown[0]}"
            if unknown[0] in catalog.configs
            else "dot list shows them"
        )
        raise DotError(f"no such tool: {', '.join(unknown)} ({hint})")


def cmd_install(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        session = open_session(paths)
        requested: dict[str, str | None] = dict.fromkeys(session.catalog.tools) if args.all else {}
        for text in args.names:
            name, _, version = text.partition("@")
            requested[name] = version or None
        if not requested:
            raise DotError("name the tools to install (dot list shows them), or pass --all")
        check_tools(requested, session.catalog)
        plans = Plans(tools=install_plans(requested, session, deps=not args.no_deps), remember=True)
        code = run_plans(plans, session, args.yes)
    if skipped := [plan.tool.name for plan in plans.tools if plan.action == "skip" and plan.asked and not args.all]:
        say(paint(f"Not installed: {', '.join(skipped)}", RED))
    return 1 if skipped else code


def install_plans(requested: dict[str, str | None], session: Session, deps: bool = True) -> list[ToolPlan]:
    catalog, state, paths = session.catalog, session.state, session.paths
    names = catalog.with_requires(requested) if deps else list(requested)
    tools = [catalog.tools[name] for name in names]
    installed = detect_all(tools, state, paths)
    here = ("dot", "uv", "system")
    unknown = [t for t in tools if requested.get(t.name) or (installed[t.name].source not in here and not t.pin)]
    return plan_installs(requested, names, catalog, installed, latest_versions(unknown, paths), state, paths)


def cmd_upgrade(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        session = open_session(paths)
        catalog, state = session.catalog, session.state
        if not args.names and not args.all:
            raise DotError("name the tools to upgrade (dot outdated shows them), or pass --all")
        check_tools(args.names, catalog)
        tools = [tool for name, tool in catalog.tools.items() if name in (state.tools if args.all else args.names)]
        installed = detect_all(tools, state, paths)
        latest = latest_versions([tool for tool in tools if tool.name in state.tools], paths, refresh=True)
        plans = plan_upgrades(tools, not args.all, installed, latest, session.profile.hold, state, paths)
        # With --all, only what upgrades (or can't) and what's held: the rest is up to date.
        shown = [p for p in plans if not args.all or p.action != "keep" or p.tool.name in session.profile.hold]
        if shown:
            code = run_plans(Plans(tools=shown), session, args.yes, not_done="Not upgraded")
        if not any(plan.changes for plan in plans):
            say("Nothing to upgrade.")
        return code if shown else 0


def cmd_rollback(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        session = open_session(paths)
        check_tools(args.names, session.catalog)
        tools = [session.catalog.tools[name] for name in dict.fromkeys(args.names)]
        plans = Plans(tools=plan_rollbacks(tools, session.state, paths))
        return run_plans(plans, session, args.yes, not_done="Not rolled back")


def cmd_hold(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        state, profile = load_state(paths), load_profile(paths)
        if other := [name for name in args.names if name not in state.tools and name not in profile.hold]:
            raise DotError(f"not installed by dot: {', '.join(other)}")
        for name in args.names:
            if args.command == "unhold":
                profile.hold.pop(name, None)
            elif name in state.tools:
                profile.hold[name] = state.tools[name].version
        save_profile(profile, paths)
    say(f"Held: {', '.join(f'{name} {version}' for name, version in sorted(profile.hold.items())) or 'nothing'}")
    return 0


def held_version(tool: Tool, session: Session) -> str | None:
    """The version a held tool should get on a machine that doesn't have it yet."""
    if tool.name in session.state.tools or tool.pin or tool.url:
        return None
    return session.profile.hold.get(tool.name)


def cmd_sync(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        session = open_session(paths)
        catalog, profile = session.catalog, session.profile
        for kind, names, known in (
            ("tool", profile.tools, catalog.tools),
            ("config", profile.configs, catalog.configs),
        ):
            for name in names:
                if name not in known:
                    warn(f"{kind} {name} is in {paths.tilde(paths.profile)} but no longer in {FILE_NAME}: skipped")
        tools = [name for name in profile.tools if name in catalog.tools]
        configs = [catalog.configs[name] for name in profile.configs if name in catalog.configs]
        if not tools and not configs:
            say(f"{paths.tilde(paths.profile)} lists nothing yet: dot install and dot link add to it.")
            return 0
        requested = {name: held_version(catalog.tools[name], session) for name in tools}
        plans = Plans(
            [plan for plan in install_plans(requested, session) if plan.action != "keep"],
            [plan for plan in plan_links(configs, catalog, session.state, paths) if plan.error or not plan.is_done],
        )
        if not plans.tools and not plans.configs:
            say(f"Everything is in place: {plural(len(tools), 'tool')} and {plural(len(configs), 'config')}.")
            return 0
        return run_plans(plans, session, args.yes)


def linked_configs_that_need(tool: str, state: State, paths: Paths) -> list[str]:
    try:
        catalog = open_catalog(paths)
    except DotError:  # it's only a hint: uninstalling works without a catalog
        return []
    linked = [config for name, config in catalog.configs.items() if name in state.configs]
    return [config.name for config in linked if tool in catalog.needed_tools(config)]


def cmd_uninstall(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        state, profile = load_state(paths), load_profile(paths)
        names = []
        for name in dict.fromkeys(args.names):
            if name in state.tools:
                names.append(name)
            else:
                say(f"{name}: not installed by dot, so dot leaves it alone")
        if not names:
            return 0
        say(paint("Uninstall", BOLD))
        for name in names:
            tool = state.tools[name]
            say(f"  {name} {tool.version}")
            say(paint(f"    {METHODS[tool.method].removal(name, tool, paths)}", DIM))
            if users := linked_configs_that_need(name, state, paths):
                say(f"    still needed by {plural(len(users), 'linked config')}: {', '.join(users)}")
            for record in tool.links:
                if record.backup:
                    say(paint(f"    puts back {paths.tilde(record.path)}", DIM))
        if not confirm("Go ahead?", args.yes):
            say("Nothing changed.")
            return 0
        failed = []
        for name in names:
            try:
                uninstall(name, state, paths)
                say(f"uninstalled {name}")
            except (DotError, OSError) as e:
                failed.append(name)
                say(f"{paint('failed', RED)} {name}: {e}")
                continue
            profile.tools = [t for t in profile.tools if t != name]
            profile.hold.pop(name, None)
        save_profile(profile, paths)
    return 1 if failed else 0


def cmd_link(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        session = open_session(paths)
        catalog = session.catalog
        names = list(catalog.configs) if args.all else list(dict.fromkeys(args.names))
        if not names:
            raise DotError("name the configs to link (dot list shows them), or pass --all")
        check_configs(names, catalog)
        plans = plan_links([catalog.configs[name] for name in names], catalog, session.state, paths)
        return run_plans(Plans(configs=plans, remember=True), session, args.yes)


def cmd_unlink(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        state, profile = load_state(paths), load_profile(paths)
        names = []
        for name in dict.fromkeys(args.names):
            if name in state.configs:
                names.append(name)
            else:
                say(f"{name}: not linked by dot, so dot leaves it alone")
        if not names:
            return 0
        say(paint("Unlink", BOLD))
        for name in names:
            records = state.configs[name]
            say(f"  {name}")
            for record in records:
                back = ", and puts back what was there" if record.backup else ""
                say(paint(f"    removes {paths.tilde(record.path)}{back}", DIM))
        if not confirm("Go ahead?", args.yes):
            say("Nothing changed.")
            return 0
        failed = []
        for name in names:
            try:
                unlink_config(name, state, paths)
            except OSError as e:
                failed.append(name)
                say(f"{paint('failed', RED)} {name}: {e}")
                continue
            profile.configs = [c for c in profile.configs if c != name]
            say(f"unlinked {name}")
        save_profile(profile, paths)
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dot", description="Install the tools your dotfiles use and link their configs, per user, with no sudo."
    )
    commands = parser.add_subparsers(metavar="COMMAND")

    def add(name: str, func, help: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help, description=help[0].upper() + help[1:] + ".")
        command.set_defaults(func=func, command=name)
        return command

    p = add("init", cmd_init, f"choose the folder that has your dotfiles and {FILE_NAME}")
    p.add_argument("folder", metavar="FOLDER")
    add("list", cmd_list, f"list every config and tool in {FILE_NAME}")
    p = add("status", cmd_status, "show which configs are linked and which tools are installed")
    p.add_argument("names", nargs="*", metavar="NAME", help="a config (lists each of its links) or a tool")
    q = add("outdated", cmd_outdated, "show the tools dot installed that have a newer version")
    q.add_argument("names", nargs="*", metavar="TOOL")
    for command in (p, q):
        command.add_argument("--refresh", action="store_true", help="check for new versions now")
        command.add_argument("--offline", action="store_true", help="only use versions found earlier")
    p = add("link", cmd_link, "link configs into place, moving aside what's there")
    p.add_argument("names", nargs="*", metavar="CONFIG")
    p.add_argument("--all", action="store_true", help=f"every config in {FILE_NAME}")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before moving files aside")
    p = add("install", cmd_install, "install tools, and the tools those require")
    p.add_argument("names", nargs="*", metavar="TOOL", help="TOOL for the latest version, or TOOL@VERSION")
    p.add_argument("--all", action="store_true", help=f"every tool in {FILE_NAME}")
    p.add_argument("--no-deps", action="store_true", help="leave out the tools these require")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before changing anything")
    p = add("upgrade", cmd_upgrade, "upgrade tools dot installed, except held and pinned ones")
    p.add_argument("names", nargs="*", metavar="TOOL")
    p.add_argument("--all", action="store_true", help="every tool with a newer version")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before upgrading")
    p = add("rollback", cmd_rollback, "go back to the version a tool had before, and hold it there")
    p.add_argument("names", nargs="+", metavar="TOOL")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before changing anything")
    p = add("hold", cmd_hold, "keep tools at the version they have")
    p.add_argument("names", nargs="+", metavar="TOOL")
    p = add("unhold", cmd_hold, "let held tools upgrade again")
    p.add_argument("names", nargs="+", metavar="TOOL")
    p = add("sync", cmd_sync, "install and link everything this machine's profile lists, and repair what's broken")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before changing anything")
    p = add("uninstall", cmd_uninstall, "remove tools dot installed and put back what they replaced")
    p.add_argument("names", nargs="+", metavar="TOOL")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before removing them")
    p = add("unlink", cmd_unlink, "remove configs' links and put back what they replaced")
    p.add_argument("names", nargs="+", metavar="CONFIG")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before removing links")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        args = parser.parse_args(["status"])
    try:
        return args.func(args, Paths.from_env())
    except (DotError, OSError) as e:
        print(f"dot: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
