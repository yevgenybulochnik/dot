"""The command line."""

import argparse
import os
import sys
import time
from collections.abc import Iterable
from pathlib import Path

from dot.catalog import FILE_NAME, Catalog, Tool, load_catalog
from dot.configs import (
    LinkPlan,
    config_status,
    describe,
    link_config,
    missing_tools,
    plan_links,
    short_destinations,
    unlink_config,
)
from dot.errors import DotError
from dot.latest import latest_versions
from dot.methods import METHODS
from dot.methods.packages import how_to_install
from dot.output import BOLD, DIM, GREEN, RED, paint, plural, print_table, say, warn
from dot.paths import Paths
from dot.state import State, load_profile, load_state, locked, save_profile
from dot.tools import ToolPlan, carry_out, detect_all, plan_installs, tool_status, uninstall


def open_catalog(paths: Paths) -> Catalog:
    """The dotfiles folder is $DOT_DIR, else the one dot init saved. It never depends on the current folder."""
    if chosen := os.environ.get("DOT_DIR"):
        return load_catalog(Path(os.path.abspath(os.path.expanduser(chosen))), paths)
    if saved := load_profile(paths).dotfiles:
        return load_catalog(paths.expand(saved), paths)
    raise DotError("which folder has your dotfiles? Tell dot once, for example: dot init ~/dotfiles")


def confirm(question: str, yes: bool) -> bool:
    if yes:
        return True
    if not sys.stdin.isatty():
        raise DotError("no terminal to ask on: pass --yes to go ahead")
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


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
    catalog, state = open_catalog(paths), load_state(paths)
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
        rows, summary = tool_rows(tools, state, paths, args)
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


def tool_rows(tools: list[Tool], state: State, paths: Paths, args: argparse.Namespace) -> tuple[list[list[str]], str]:
    """A table row per tool, and a line that sums them up."""
    installed = detect_all(tools, state, paths)
    latest = latest_versions(tools, paths, refresh=args.refresh, offline=args.offline)
    rows = []
    for tool in tools:
        now, newest = installed[tool.name], latest.get(tool.name)
        status = tool_status(tool, now, newest)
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
    catalog, state = open_catalog(paths), load_state(paths)
    check_tools(args.names, catalog)
    tools = [tool for name, tool in catalog.tools.items() if name in (args.names or state.tools)]
    rows, summary = tool_rows(tools, state, paths, args)
    if outdated := [row for row in rows if row[3].startswith("↑")]:
        print_table(TOOL_HEADER, outdated, 3)
    unchecked = [row[0] for row in rows if "check failed" in row[4]]
    if unchecked:
        warn(f"couldn't check {', '.join(unchecked)} (dot status says why)")
    elif not outdated:
        say(f"Everything is up to date ({summary})." if tools else "dot hasn't installed any tools yet.")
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


def new_backups(paths: Paths) -> Path:
    return paths.backups / time.strftime("%Y%m%d-%H%M%S")


def cmd_install(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        catalog, state, profile = open_catalog(paths), load_state(paths), load_profile(paths)
        requested: dict[str, str | None] = dict.fromkeys(catalog.tools) if args.all else {}
        for text in args.names:
            name, _, version = text.partition("@")
            requested[name] = version or None
        if not requested:
            raise DotError("name the tools to install (dot list shows them), or pass --all")
        check_tools(requested, catalog)
        names = list(requested) if args.no_deps else catalog.with_requires(requested)
        installed = detect_all([catalog.tools[name] for name in names], state, paths)
        unknown = [
            n
            for n in names
            if installed[n].source not in ("dot", "uv", "system") and not requested.get(n) and not catalog.tools[n].pin
        ]
        latest = latest_versions([catalog.tools[name] for name in unknown], paths)
        plans = plan_installs(requested, names, catalog, installed, latest, state, paths)
        show_installs(plans, paths)
        changes = [plan for plan in plans if plan.action in ("install", "relink", "adopt")]
        if any(plan.action == "install" or plan.moves for plan in changes) and not confirm("Go ahead?", args.yes):
            say("Nothing changed.")
            return 0
        backups, failed = new_backups(paths), [plan.tool.name for plan in plans if plan.action == "error"]
        say()
        for plan in changes:
            label = f"{plan.tool.name} {plan.version}"
            say(paint(f"{'installing' if plan.action == 'install' else 'updating'} {label}", BOLD))
            try:
                carry_out(plan, state, backups, paths)
                say(f"  {paint('done', GREEN)}")
            except (DotError, OSError) as e:
                failed.append(plan.tool.name)
                say(f"  {paint('failed', RED)}: {e}")
        profile.tools += [name for name in requested if name in state.tools and name not in failed]
        save_profile(profile, paths)
        for line in after_install(changes, failed, catalog, state, paths):
            say(line)
    say_how_to_install([plan.tool for plan in plans if plan.action == "skip"])
    skipped = [plan.tool.name for plan in plans if plan.action == "skip" and plan.asked and not args.all]
    if failed or skipped:
        say(paint(f"Not installed: {', '.join(failed + skipped)}", RED))
    return 1 if failed or skipped else 0


def say_how_to_install(tools: list[Tool]) -> None:
    """The commands for system packages, which dot never runs because they need sudo."""
    if tools:
        say("To install the system packages, run:")
        for command in how_to_install(tools):
            say(f"  {command}")


def show_installs(plans: list[ToolPlan], paths: Paths) -> None:
    say(paint("Plan", BOLD))
    labels = {}
    for plan in plans:
        version = f"{plan.old_version} -> {plan.version}" if plan.old_version else plan.version
        labels[plan.tool.name] = f"{plan.tool.name} {version}" if plan.action == "install" else plan.tool.name
    width = max(map(len, labels.values()))
    for plan in plans:
        note = plan.note
        if plan.action == "error":
            say(f"  {paint('error  ', RED)}  {plan.tool.name}: {note}")
        elif note:  # nothing to say about a tool that's here some other way
            say(f"  {plan.action:<7}  {labels[plan.tool.name]:<{width}}  {paint(note, DIM)}")
        elif plan.asked:
            say(f"  {plan.action:<7}  {labels[plan.tool.name]:<{width}}  {paint('already here, not from dot', DIM)}")
    show_moves([path for plan in plans for path in plan.moves], "uninstall", paths)


def after_install(
    changes: list[ToolPlan], failed: list[str], catalog: Catalog, state: State, paths: Paths
) -> list[str]:
    done = [plan.tool for plan in changes if plan.tool.name not in failed]
    if not done:
        return []
    lines = []
    if any(tool.bins for tool in done) and str(paths.bin) not in os.environ.get("PATH", "").split(os.pathsep):
        lines.append(f"{paths.tilde(paths.bin)} isn't on PATH, so add it to find these commands.")
    zshrc, folder = paths.home / ".zshrc", paths.zsh_completions
    has_completions = any("zsh" in tool.completions for tool in done)
    if has_completions and zshrc.is_file() and folder.name not in zshrc.read_text(errors="replace"):
        lines.append(f"zsh completions are in {paths.tilde(folder)}: add that to fpath in .zshrc, before compinit.")
    unlinked = [t.name for t in done if t.name in catalog.configs and t.name not in state.configs]
    unlinked = [
        n for n in unlinked if not config_status(catalog.configs[n], catalog, state, paths).label.startswith("✓")
    ]
    if unlinked:
        lines.append(f"Not linked yet: dot link {' '.join(unlinked)}")
    return lines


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
        save_profile(profile, paths)
    return 1 if failed else 0


def cmd_link(args: argparse.Namespace, paths: Paths) -> int:
    with locked(paths):
        catalog, state, profile = open_catalog(paths), load_state(paths), load_profile(paths)
        names = list(catalog.configs) if args.all else list(dict.fromkeys(args.names))
        if not names:
            raise DotError("name the configs to link (dot list shows them), or pass --all")
        check_configs(names, catalog)
        plans = plan_links([catalog.configs[name] for name in names], catalog, state, paths)
        show_plans(plans, paths)
        if any(plan.moves for plan in plans if not plan.error) and not confirm("Go ahead?", args.yes):
            say("Nothing changed.")
            return 0
        backups = new_backups(paths)
        done, failed = [], [plan.config.name for plan in plans if plan.error]
        say()
        for plan in plans:
            name = plan.config.name
            if plan.error:
                continue
            was_done = plan.is_done
            try:
                link_config(plan, catalog, state, backups, paths)
            except (DotError, OSError) as e:
                failed.append(name)
                say(f"{paint('failed', RED)} {name}: {e}")
                continue
            done.append(name)
            say(f"{paint('already linked' if was_done else 'linked', GREEN)} {name}")
        profile.configs += done
        save_profile(profile, paths)
    missing: dict[str, None] = {}
    for name in done:
        if needs := missing_tools(catalog.configs[name], catalog, paths):
            say(f"{name} needs tools that aren't installed: {', '.join(needs)}")
            missing |= dict.fromkeys(needs)
    if can := [name for name in missing if METHODS[catalog.tools[name].method].installs]:
        say(f"To install them: dot install {' '.join(can)}")
    say_how_to_install([catalog.tools[name] for name in missing if name not in can])
    if failed:
        say(paint(f"Not linked: {', '.join(failed)}", RED))
    return 1 if failed else 0


def show_plans(plans: list[LinkPlan], paths: Paths) -> None:
    say(paint("Plan", BOLD))
    width = max(len(plan.config.name) for plan in plans)
    for plan in plans:
        if plan.error:
            say(f"  {paint('error', RED)} {plan.config.name}: {plan.error}")
            continue
        detail = "already linked" if plan.is_done else short_destinations(plan.config, paths)
        say(f"  link  {plan.config.name:<{width}}  {paint(detail, DIM)}")
        for path in plan.removes:
            say(f"        removes {paths.tilde(path)}, which it no longer has")
    show_moves([path for plan in plans if not plan.error for path in plan.moves], "unlink", paths)


def show_moves(moves: list[Path], undo: str, paths: Paths) -> None:
    if moves:
        say(paint(f"Moved aside first (dot {undo} puts them back)", BOLD))
    for path in moves:
        say(f"  {paths.tilde(path)} ({describe(path, paths)})")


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
        command.set_defaults(func=func)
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
