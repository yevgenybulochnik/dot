"""The command line."""

import argparse
import os
import sys
import time
from collections.abc import Iterable
from pathlib import Path

from dot import planning
from dot.catalog import FILE_NAME, Catalog, Tool, create_catalog, load_catalog
from dot.completion import ASK, fpath_hint, save_for_shells, suggest
from dot.configs import config_note, config_status, missing_tools, short_destinations
from dot.errors import DotError
from dot.history import FROM_BEFORE, history
from dot.latest import latest_versions
from dot.output import BOLD, DIM, GREEN, paint, plural, print_table, say, since, warn
from dot.paths import Paths
from dot.remove import carry_out_removal, show_removal
from dot.run import Plans, confirm, run_plans
from dot.session import Session, left_behind, open_catalog, open_session
from dot.state import State, load_profile, load_state, locked, save_profile, set_holds
from dot.tools import detect_all, tool_note, tool_status


def cmd_init(args: argparse.Namespace, paths: Paths) -> int:
    folder = Path(os.path.abspath(os.path.expanduser(args.folder)))
    if not folder.is_dir():
        raise DotError(f"{paths.tilde(folder)} isn't a folder")
    file = folder / FILE_NAME
    new = not os.path.lexists(file)
    if new:
        missing = f"{paths.tilde(folder)} has no {FILE_NAME}"
        if not args.yes and not sys.stdin.isatty():
            raise DotError(f"{missing}: add --yes to create one with examples")
        if not confirm(f"{missing}. Create one with examples?", args.yes):
            say("Nothing changed.")
            return 0
        create_catalog(folder)
    catalog = load_catalog(folder, paths)
    with locked(paths):
        profile = load_profile(paths)
        profile.dotfiles = paths.tilde(folder)
        save_profile(profile, paths)
        save_for_shells(paths)
    if new:
        say(f"created {paths.tilde(file)}. It only has examples so far: open it to choose what dot manages.")
    else:
        found = f"{plural(len(catalog.configs), 'config')} and {plural(len(catalog.tools), 'tool')}"
        say(f"dot now uses {paths.tilde(file)}: {found}. See them with dot list.")
    if hint := fpath_hint(paths):
        say(hint)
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
        for message in left_behind(session):
            warn(message)
    return 0


def show_configs(names: list[str], catalog: Catalog, state: State, paths: Paths, each_link: bool) -> None:
    statuses = {name: config_status(catalog.configs[name], catalog, state, paths) for name in names}
    rows = []
    for name, status in statuses.items():
        config = catalog.configs[name]
        note = config_note(status, missing_tools(config, catalog, paths))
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
        shown = (newest.version or "?") if newest else "-"
        rows.append([tool.name, now.version or "-", shown, status, tool_note(tool, now, newest, status)])
    upgrades = sum(row[3].startswith("↑") for row in rows)
    summary = f"{plural(len(rows), 'tool')}, {plural(upgrades, 'upgrade')}"
    if checked := [newest.checked for newest in latest.values() if newest.checked]:
        summary += f", latest versions checked {since(time.time() - min(checked))}"
    return rows, summary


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


RECENT = 20  # versions to list without --all


def cmd_versions(args: argparse.Namespace, paths: Paths) -> int:
    session = open_session(paths)
    check_tools([args.name], session.catalog)
    found = history(session.catalog.tools[args.name], session, refresh=args.refresh)
    if found.error:
        warn(f"{FROM_BEFORE}: {found.error}")
    shown = [r for i, r in enumerate(found.releases) if args.all or i < RECENT or r.status]
    print_table(["VERSION", "RELEASED", "STATUS"], [[r.version, r.date or "-", r.status, ""] for r in shown], 2)
    summary = f"{plural(len(found.releases), 'version')}, checked {since(time.time() - found.checked)}."
    if more := len(found.releases) - len(shown):
        summary += f" --all lists the other {more}."
    say(paint(f"\n{summary} To install one: dot install {args.name}@VERSION", DIM))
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

        def plan() -> Plans:
            plans = planning.install(requested, session, deps=not args.no_deps)
            plans.strict = not args.all
            return plans

        return run_plans(plan(), session, args.yes, replan=plan if args.system else None)


def cmd_upgrade(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        session = open_session(paths)
        if not args.names and not args.all:
            raise DotError("name the tools to upgrade (dot outdated shows them), or pass --all")
        check_tools(args.names, session.catalog)
        plans = planning.upgrade(None if args.all else args.names, session)
        return run_plans(plans, session, args.yes, not_done="Not upgraded")


def cmd_rollback(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        session = open_session(paths)
        check_tools(args.names, session.catalog)
        return run_plans(planning.rollback(args.names, session), session, args.yes, not_done="Not rolled back")


def cmd_hold(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        held = set_holds(args.names, args.command == "hold", paths).hold
    say(f"Held: {', '.join(f'{name} {version}' for name, version in sorted(held.items())) or 'nothing'}")
    return 0


def cmd_sync(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        session = open_session(paths)
        replan = (lambda: planning.sync(session)) if args.system else None
        return run_plans(planning.sync(session), session, args.yes, replan=replan)


def cmd_link(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        session = open_session(paths)
        names = list(session.catalog.configs) if args.all else args.names
        if not names:
            raise DotError("name the configs to link (dot list shows them), or pass --all")
        check_configs(names, session.catalog)
        return run_plans(planning.link(names, session), session, args.yes)


def cmd_remove(args: argparse.Namespace, paths: Paths) -> int:
    """dot uninstall and dot unlink."""
    kind, done = ("tool", "installed") if args.command == "uninstall" else ("config", "linked")
    with locked(paths):
        state, profile = load_state(paths), load_profile(paths)
        names, known = list(dict.fromkeys(args.names)), state.tools if kind == "tool" else state.configs
        for name in names:
            if name not in known:
                say(f"{name}: not {done} by dot, so dot leaves it alone")
        names = [name for name in names if name in known]
        if not names:
            return 0
        show_removal(kind, names, state, paths)
        if not confirm("Go ahead?", args.yes):
            say("Nothing changed.")
            return 0
        return 1 if carry_out_removal(kind, names, state, profile, paths) else 0


SYSTEM_HELP = "also install the system packages these need, with apt (uses sudo) or brew"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dot",
        description="Install the tools your dotfiles use and link their configs, per user. "
        "It never uses sudo without --system.",
        epilog="Without a command, dot opens an interface for your tools and configs.",
    )
    commands = parser.add_subparsers(metavar="COMMAND")

    def add(name: str, func, help: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help, description=help[0].upper() + help[1:] + ".")
        command.set_defaults(func=func, command=name)
        return command

    p = add("init", cmd_init, f"choose the folder that has your dotfiles and {FILE_NAME}")
    p.add_argument("folder", metavar="FOLDER")
    p.add_argument("-y", "--yes", action="store_true", help=f"create {FILE_NAME} without asking, if there isn't one")
    add("list", cmd_list, f"list every config and tool in {FILE_NAME}")
    p = add("status", cmd_status, "show which configs are linked and which tools are installed")
    p.add_argument("names", nargs="*", metavar="NAME", help="a config (lists each of its links) or a tool")
    q = add("outdated", cmd_outdated, "show the tools dot installed that have a newer version")
    q.add_argument("names", nargs="*", metavar="TOOL")
    for command in (p, q):
        command.add_argument("--refresh", action="store_true", help="check for new versions now")
        command.add_argument("--offline", action="store_true", help="only use versions found earlier")
    p = add("versions", cmd_versions, "list the versions a tool has had, to install one with dot install TOOL@VERSION")
    p.add_argument("name", metavar="TOOL")
    p.add_argument("--all", action="store_true", help=f"every version dot knows of, not only the last {RECENT}")
    p.add_argument("--refresh", action="store_true", help="get the list again now")
    p = add("link", cmd_link, "link configs into place, moving aside what's there")
    p.add_argument("names", nargs="*", metavar="CONFIG")
    p.add_argument("--all", action="store_true", help=f"every config in {FILE_NAME}")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before moving files aside")
    p = add("install", cmd_install, "install tools, and the tools those require")
    p.add_argument("names", nargs="*", metavar="TOOL", help="TOOL for the latest version, or TOOL@VERSION")
    p.add_argument("--all", action="store_true", help=f"every tool in {FILE_NAME}")
    p.add_argument("--no-deps", action="store_true", help="leave out the tools these require")
    p.add_argument("--system", action="store_true", help=SYSTEM_HELP)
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
    p.add_argument("--system", action="store_true", help=SYSTEM_HELP)
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before changing anything")
    p = add("uninstall", cmd_remove, "remove tools dot installed and put back what they replaced")
    p.add_argument("names", nargs="+", metavar="TOOL")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before removing them")
    p = add("unlink", cmd_remove, "remove configs' links and put back what they replaced")
    p.add_argument("names", nargs="+", metavar="CONFIG")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask before removing links")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = build_parser()
    if argv[:1] == [ASK]:
        for word, text in suggest(parser, argv[1:], Paths.from_env()).items():
            print(f"{word}\t{text}")
        return 0
    args = parser.parse_args(argv)
    try:
        if not hasattr(args, "func"):
            if sys.stdin.isatty() and sys.stdout.isatty():
                from dot.tui import run_tui

                return run_tui(Paths.from_env())
            args = parser.parse_args(["status"])
        return args.func(args, Paths.from_env())
    except (DotError, OSError) as e:
        print(f"dot: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
