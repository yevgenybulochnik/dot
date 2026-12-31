"""What dot remembers: profile.toml (what this machine uses)."""

from dataclasses import dataclass, field

from dot.paths import Paths


@dataclass
class Profile:
    dotfiles: str | None = None
    configs: list[str] = field(default_factory=list)


def save_profile(profile: Profile, paths: Paths) -> None:
    def quoted(value: str) -> str:
        return f'"{value}"'

    lines = ["# What this machine uses, written by dot."]
    if profile.dotfiles:
        lines.append(f"dotfiles = {quoted(profile.dotfiles)}")
    lines.append(f"configs = [{', '.join(quoted(c) for c in sorted(set(profile.configs)))}]")
    paths.profile.parent.mkdir(parents=True, exist_ok=True)
    paths.profile.write_text("\n".join(lines) + "\n")
