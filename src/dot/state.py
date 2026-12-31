"""What dot remembers: profile.toml (what this machine uses)."""

import tomllib
from dataclasses import dataclass, field

from dot.paths import Paths


@dataclass
class Profile:
    dotfiles: str | None = None
    configs: list[str] = field(default_factory=list)


def load_profile(paths: Paths) -> Profile:
    file = paths.profile
    try:
        data = tomllib.loads(file.read_text())
    except OSError, ValueError:
        return Profile()
    return Profile(data.get("dotfiles"), data.get("configs", []))


def save_profile(profile: Profile, paths: Paths) -> None:
    def quoted(value: str) -> str:
        return f'"{value}"'

    lines = ["# What this machine uses, written by dot."]
    if profile.dotfiles:
        lines.append(f"dotfiles = {quoted(profile.dotfiles)}")
    lines.append(f"configs = [{', '.join(quoted(c) for c in sorted(set(profile.configs)))}]")
    paths.profile.parent.mkdir(parents=True, exist_ok=True)
    paths.profile.write_text("\n".join(lines) + "\n")
