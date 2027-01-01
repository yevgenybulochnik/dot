"""What each command, or key in the interface, would change. run.py shows the plan and carries it out."""

from collections.abc import Iterable

from dot.catalog import FILE_NAME, Tool
from dot.configs import missing_tools, plan_links
from dot.latest import latest_versions
from dot.methods import METHODS
from dot.output import plural, warn
from dot.run import Plans
from dot.session import Session
from dot.tools import ToolPlan, detect_all, plan_installs, plan_rollbacks, plan_upgrades


def install(requested: dict[str, str | None], session: Session, deps: bool = True) -> Plans:
    """requested has each tool's version, or None for the latest one."""
    tools = _installs(requested, session, deps)
    return Plans(tools, system=_system_packages(tools), remember=True)


def _installs(requested: dict[str, str | None], session: Session, deps: bool = True) -> list[ToolPlan]:
    catalog, state, paths = session.catalog, session.state, session.paths
    names = catalog.with_requires(requested) if deps else list(requested)
    tools = [catalog.tools[name] for name in names]
    installed = detect_all(tools, state, paths)
    here = ("dot", "uv", "system")
    unknown = [t for t in tools if requested.get(t.name) or (installed[t.name].source not in here and not t.pin)]
    return plan_installs(requested, names, catalog, installed, latest_versions(unknown, paths), state, paths)


def _system_packages(plans: list[ToolPlan], needs: Iterable[Tool] = ()) -> list[Tool]:
    """What the package manager has to install, for the tools planned and any others that are needed."""
    tools = {plan.tool.name: plan.tool for plan in plans if plan.action == "skip"}
    return list((tools | {tool.name: tool for tool in needs if not METHODS[tool.method].installs}).values())


def upgrade(names: Iterable[str] | None, session: Session) -> Plans:
    """Without names it's every tool, but only those that upgrade (or can't) and what's held: the rest is up to date."""
    plans = _upgrades(list(session.state.tools) if names is None else list(names), session, asked=names is not None)
    if names is None:
        plans = [plan for plan in plans if plan.action != "keep" or plan.tool.name in session.profile.hold]
    return Plans(tools=plans, nothing="Nothing to upgrade.")


def _upgrades(names: list[str], session: Session, asked: bool) -> list[ToolPlan]:
    catalog, state, paths = session.catalog, session.state, session.paths
    tools = [tool for name, tool in catalog.tools.items() if name in names]
    installed = detect_all(tools, state, paths)
    latest = latest_versions([tool for tool in tools if tool.name in state.tools], paths, refresh=True)
    return plan_upgrades(tools, asked, installed, latest, session.profile.hold, state, paths)


def install_or_upgrade(names: list[str], session: Session) -> Plans:
    """The interface has one key for both: upgrade what dot has in working order, and install or repair the rest."""
    tools = [session.catalog.tools[name] for name in names]
    installed = detect_all(tools, session.state, session.paths)

    def is_ready(tool: Tool) -> bool:
        return installed[tool.name].source == "dot" and tool.pin in (None, installed[tool.name].version)

    ready = [tool.name for tool in tools if is_ready(tool)]
    plans = _upgrades(ready, session, asked=False) if ready else []
    # An upgrade also brings the skills and extra packages in dot.toml. Without one, installing it again does.
    changed = [name for name, now in installed.items() if now.skills_changed or now.packages_changed]
    plans = [plan for plan in plans if plan.action != "keep" or plan.tool.name not in changed]
    ready = [plan.tool.name for plan in plans]
    if rest := [name for name in names if name not in ready]:
        plans = [plan for plan in _installs(dict.fromkeys(rest), session) if plan.tool.name not in ready] + plans
    return Plans(plans, system=_system_packages(plans), remember=True)


def rollback(names: Iterable[str], session: Session) -> Plans:
    tools = [session.catalog.tools[name] for name in dict.fromkeys(names)]
    return Plans(tools=plan_rollbacks(tools, session.state, session.paths))


def link(names: Iterable[str], session: Session) -> Plans:
    configs = [session.catalog.configs[name] for name in dict.fromkeys(names)]
    return Plans(configs=plan_links(configs, session.catalog, session.state, session.paths), remember=True)


def sync(session: Session) -> Plans:
    """Everything this machine's profile lists that isn't in place."""
    catalog, profile, paths = session.catalog, session.profile, session.paths
    for kind, names, known in (("tool", profile.tools, catalog.tools), ("config", profile.configs, catalog.configs)):
        for name in names:
            if name not in known:
                warn(f"{kind} {name} is in {paths.tilde(paths.profile)} but no longer in {FILE_NAME}: skipped")
    tools = [name for name in profile.tools if name in catalog.tools]
    configs = [name for name in profile.configs if name in catalog.configs]
    if not tools and not configs:
        return Plans(nothing=f"{paths.tilde(paths.profile)} lists nothing yet: dot install and dot link add to it.")
    requested = {name: _held_version(catalog.tools[name], session) for name in tools}
    installs = [plan for plan in _installs(requested, session) if plan.action != "keep"]
    links = [plan for plan in link(configs, session).configs if plan.error or not plan.is_done]
    needs = [catalog.tools[tool] for name in configs for tool in missing_tools(catalog.configs[name], catalog, paths)]
    plans = Plans(installs, links, _system_packages(installs, needs))
    if not plans.tools and not plans.configs and not plans.system:
        plans.nothing = f"Everything is in place: {plural(len(tools), 'tool')} and {plural(len(configs), 'config')}."
    return plans


def _held_version(tool: Tool, session: Session) -> str | None:
    """The version a held tool should get on a machine that doesn't have it yet."""
    if tool.name in session.state.tools or tool.pin or tool.url:
        return None
    return session.profile.hold.get(tool.name)
