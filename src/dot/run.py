"""What every command that changes something does: show the plan, ask, carry it out, and say what's next."""

import os
import shlex
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from dot import system
from dot.catalog import Tool
from dot.configs import LinkPlan, config_status, describe, link_config, missing_tools, short_destinations
from dot.errors import DotError
from dot.methods import METHODS
from dot.methods.packages import how_to_install, install_command, package_of
from dot.output import BOLD, DIM, GREEN, RED, paint, say, warn
from dot.paths import Paths
from dot.session import Session
from dot.state import save_profile
from dot.tools import ToolPlan, carry_out
from dot.versions import compare


@dataclass
class Plans:
    tools: list[ToolPlan] = field(default_factory=list)
    configs: list[LinkPlan] = field(default_factory=list)
    system: list[Tool] = field(default_factory=list)  # packages that are missing, and need the package manager
    remember: bool = False  # add what was asked for to this machine's profile, for dot sync
    nothing: str = ""  # what to say when there's nothing to change
    strict: bool = False  # tools were asked for by name, so it's a failure if dot can't install one

    @property
    def has_changes(self) -> bool:
        return any(plan.changes for plan in self.tools) or any(
            not plan.error and not plan.is_done for plan in self.configs
        )

    @property
    def effects(self) -> set[str]:
        """Everything these would change, to tell whether other plans go further than what was agreed to."""
        tools = [plan for plan in self.tools if plan.changes]
        configs = [plan for plan in self.configs if not plan.error and not plan.is_done]
        return (
            {f"{plan.action} {plan.tool.name} {plan.version}" for plan in tools}
            | {f"link {plan.config.name}" for plan in configs}
            | {f"move {path}" for plan in [*tools, *configs] for path in plan.moves}
        )

    @property
    def needs_a_yes(self) -> bool:
        """Links with nothing in their way are made without asking."""
        return any(plan.installs or plan.moves for plan in self.tools if plan.changes) or any(
            plan.moves for plan in self.configs if not plan.error
        )


@dataclass
class Result:
    tools: list[ToolPlan] = field(default_factory=list)  # changed
    configs: list[LinkPlan] = field(default_factory=list)  # linked, or linked already
    failed_tools: list[str] = field(default_factory=list)
    failed_configs: list[str] = field(default_factory=list)
    stopped: list[str] = field(default_factory=list)  # not started, because it was told to stop


class Progress:
    """Told how each tool and config is going. The command line only needs the printed lines, so this does nothing."""

    stopping = False  # set it to stop after the one being worked on

    def update(self, kind: str, name: str, worked: bool | None) -> None:
        """worked is None when it starts."""


def confirm(question: str, yes: bool) -> bool:
    if yes:
        return True
    if not sys.stdin.isatty():
        raise DotError("no terminal to ask on: pass --yes to go ahead")
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def run_plans(
    plans: Plans,
    session: Session,
    yes: bool,
    not_done: str = "Not installed",
    replan: Callable[[], Plans] | None = None,
) -> int:
    """The whole flow for the command line. Returns the exit code.

    With replan it runs the package manager first, and then makes the plans again: there's more to work with.
    """
    agreed: set[str] | None = None
    if replan and (command := install_command(plans.system, yes)):
        if not _agree(plans, session, yes, command):
            say("Nothing changed.")
            return 0
        install_packages(command)
        agreed, plans = plans.effects, replan()
        if missing := still_missing(plans):
            warn(missing)
        if plans.effects - agreed:
            say(MORE_TO_DO)
    ask = bool(plans.tools or plans.configs) if agreed is None else bool(plans.effects - agreed)
    if ask and not _agree(plans, session, yes):
        say("Nothing changed." if agreed is None else "Nothing else changed.")
        return 0
    return carry_out_and_report(plans, session, not_done)


MORE_TO_DO = "There's more to do now that the system packages are here."


def still_missing(plans: Plans) -> str:
    """What to say if these plans, made after the package manager finished, still need something from it."""
    if not (command := install_command(plans.system)):
        return ""
    manager = next(word for word in command if word != "sudo")
    missing = ", ".join(tool.name for tool in plans.system if package_of(tool))
    return f"{manager} finished, but dot still can't find {missing}"


def _agree(plans: Plans, session: Session, yes: bool, command: list[str] | None = None) -> bool:
    show_plans(plans, session.paths, command)
    if (command or plans.needs_a_yes) and not confirm("Go ahead?", yes):
        return False
    say()
    return True


def carry_out_and_report(
    plans: Plans, session: Session, not_done: str = "Not installed", progress: Progress | None = None
) -> int:
    result = carry_out_plans(plans, session, progress or Progress())
    show_next_steps(plans, result, session)
    if result.stopped:
        say(paint(f"Stopped before: {', '.join(result.stopped)}", RED))
    if result.failed_tools:
        say(paint(f"{not_done}: {', '.join(result.failed_tools)}", RED))
    if result.failed_configs:
        say(paint(f"Not linked: {', '.join(result.failed_configs)}", RED))
    if plans.nothing and not plans.has_changes:
        say(plans.nothing)
    skipped = [plan.tool.name for plan in plans.tools if plan.action == "skip" and plan.asked and plans.strict]
    if skipped:
        say(paint(f"Not installed: {', '.join(skipped)}", RED))
    return 1 if result.failed_tools or result.failed_configs or skipped else 0


# --- the plan ---------------------------------------------------------------------


def show_plans(plans: Plans, paths: Paths, command: list[str] | None = None) -> None:
    """command is the package manager's, if it can be run."""
    lines: list[tuple[str, str, str]] = []  # action, name, note
    for plan in plans.tools:
        name = plan.tool.name
        if command and plan.action == "skip" and package_of(plan.tool):
            continue
        if plan.installs:
            name += f" {plan.old_version} -> {plan.version}" if plan.old_version else f" {plan.version}"
        # A tool that's here some other way only gets a line if it was asked for.
        if plan.note or plan.asked:
            lines.append((plan.action, name, plan.note or "already here, not from dot"))
    for plan in plans.configs:
        note = "already linked" if plan.is_done else short_destinations(plan.config, paths)
        lines.append(("error" if plan.error else "link", plan.config.name, plan.error or note))
        lines += [("", "", f"removes {paths.tilde(path)}, which it no longer has") for path in plan.removes]
    width = max((len(name) for action, name, _ in lines if action != "error"), default=0)
    if lines or not command:
        say(paint("Plan", BOLD))
    for action, name, note in lines:
        if action == "error":
            say(f"  {paint('error   ', RED)} {name}: {note}")
        else:
            say(f"  {action:<8} {name:<{width}}  {paint(note, DIM)}")
    for undo, moves in (
        ("uninstall", [path for plan in plans.tools for path in plan.moves]),
        ("unlink", [path for plan in plans.configs if not plan.error for path in plan.moves]),
    ):
        if moves:
            say(paint(f"Moved aside first (dot {undo} puts them back)", BOLD))
        for path in moves:
            say(f"  {paths.tilde(path)} ({describe(path, paths)})")
    if command:
        say(paint(f"System packages{' (needs sudo)' if command[0] == 'sudo' else ''}", BOLD))
        say(f"  {shlex.join(command)}")


# --- doing it ---------------------------------------------------------------------


def install_packages(command: list[str]) -> None:
    text = shlex.join(command)
    say(paint(f"$ {text}", BOLD))
    if not system.run_here(command):
        hint = " If apt couldn't find a package, run sudo apt update and try again." if "apt" in command else ""
        raise DotError(f"{text} failed, so dot hasn't changed anything.{hint}")
    say(f"  {paint('done', GREEN)}")
    say()


DOING = {"install": "installing", "upgrade": "upgrading", "rollback": "rolling back"}


def carry_out_plans(plans: Plans, session: Session, progress: Progress) -> Result:
    """Tools first, then configs. One failure doesn't stop the rest, and state is saved after each."""
    paths, state, profile = session.paths, session.state, session.profile
    backups = paths.backups / time.strftime("%Y%m%d-%H%M%S")
    result = Result(
        failed_tools=[plan.tool.name for plan in plans.tools if plan.action == "error"],
        failed_configs=[plan.config.name for plan in plans.configs if plan.error],
    )
    try:
        for plan in plans.tools:
            if not plan.changes:
                continue
            if progress.stopping:
                result.stopped.append(plan.tool.name)
                continue
            progress.update("tool", plan.tool.name, None)
            to = "to " if plan.action == "rollback" else ""
            say(paint(f"{DOING.get(plan.action, 'updating')} {plan.tool.name} {to}{plan.version}", BOLD))
            try:
                carry_out(plan, state, backups, paths)
            except (DotError, OSError) as e:
                result.failed_tools.append(plan.tool.name)
                progress.update("tool", plan.tool.name, False)
                say(f"  {paint('failed', RED)}: {e}")
                continue
            result.tools.append(plan)
            _update_hold(plan, session)
            progress.update("tool", plan.tool.name, True)
            say(f"  {paint('done', GREEN)}")
        for plan in plans.configs:
            if plan.error:
                continue
            if progress.stopping:
                result.stopped.append(plan.config.name)
                continue
            progress.update("config", plan.config.name, None)
            was_done = plan.is_done
            try:
                link_config(plan, session.catalog, state, backups, paths)
            except (DotError, OSError) as e:
                result.failed_configs.append(plan.config.name)
                progress.update("config", plan.config.name, False)
                say(f"{paint('failed', RED)} {plan.config.name}: {e}")
                continue
            result.configs.append(plan)
            progress.update("config", plan.config.name, True)
            say(f"{paint('already linked' if was_done else 'linked', GREEN)} {plan.config.name}")
    finally:  # also when it's interrupted: what got done stays in the profile
        if plans.remember:
            asked = [plan.tool.name for plan in plans.tools if plan.asked]
            profile.tools += [name for name in asked if name in state.tools and name not in result.failed_tools]
            profile.configs += [plan.config.name for plan in result.configs]
        save_profile(profile, paths)
    return result


def _update_hold(plan: ToolPlan, session: Session) -> None:
    """Choosing an older version holds the tool there. Choosing the newest one, or rolling forward, lets it go."""
    tool, hold = plan.tool, session.profile.hold
    if plan.action == "rollback":
        older = compare(tool, plan.version, plan.old_version) != "same"
    elif plan.chosen:
        older = not plan.latest or compare(tool, plan.version, plan.latest) == "upgrade"
    else:
        return
    if older and hold.get(tool.name) != plan.version:
        hold[tool.name] = plan.version
        say(f"  held at {plan.version}, so upgrades leave it alone until dot unhold {tool.name}")
    elif not older and tool.name in hold:
        del hold[tool.name]
        say("  no longer held, so it can upgrade again")


# --- what's next ------------------------------------------------------------------


def show_next_steps(plans: Plans, result: Result, session: Session) -> None:
    catalog, state, paths = session.catalog, session.state, session.paths
    new = [plan.tool for plan in result.tools if plan.action in ("install", "adopt")]
    if any(tool.bins for tool in new) and str(paths.bin) not in os.environ.get("PATH", "").split(os.pathsep):
        say(f"{paths.tilde(paths.bin)} isn't on PATH, so add it to find these commands.")
    if any("zsh" in tool.completions for tool in new) and not _zsh_finds_completions(paths):
        folder = paths.tilde(paths.zsh_completions)
        say(f"zsh completions are in {folder}: add that to fpath in .zshrc, before compinit.")
    configs = [catalog.configs[tool.name] for tool in new if tool.name in catalog.configs]
    linked = [config for config in configs if config_status(config, catalog, state, paths).label.startswith("✓")]
    if unlinked := [config.name for config in configs if config not in linked]:
        say(f"Not linked yet: dot link {' '.join(unlinked)}")

    by_hand = {tool.name: tool for tool in plans.system}
    can_install: dict[str, Tool] = {}
    for plan in result.configs:
        needs = [catalog.tools[name] for name in missing_tools(plan.config, catalog, paths)]
        if needs:
            say(f"{plan.config.name} needs tools that aren't installed: {', '.join(tool.name for tool in needs)}")
        for tool in needs:
            (can_install if METHODS[tool.method].installs else by_hand)[tool.name] = tool
    if can_install:
        say(f"To install them: dot install {' '.join(can_install)}")
    if by_hand:  # dot only runs these when it's told to, because they need sudo
        say("To install the system packages, run:")
        for command in how_to_install(list(by_hand.values())):
            say(f"  {command}")


def _zsh_finds_completions(paths: Paths) -> bool:
    """Whether .zshrc mentions the folder. Without a .zshrc there's nobody to tell."""
    zshrc: Path = paths.home / ".zshrc"
    return not zshrc.is_file() or paths.zsh_completions.name in zshrc.read_text(errors="replace")
