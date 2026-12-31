"""Where dot reads and writes: all under the home folder, and the XDG_* variables are honoured."""

import os
import threading
from dataclasses import dataclass
from pathlib import Path

from dot.errors import DotError


@dataclass(frozen=True)
class Paths:
    home: Path
    config: Path  # ~/.config, for every program
    data: Path  # ~/.local/share, for every program
    state: Path  # dot's own folder: state.json, the lock and the backups
    cache: Path  # dot's own folder: only things it can fetch again
    bin: Path  # ~/.local/bin, for every program: this is what goes on PATH

    @classmethod
    def from_env(cls) -> Paths:
        home = Path.home()

        def xdg(var: str, default: str) -> Path:
            value = os.environ.get(var, "")
            return Path(value) if os.path.isabs(value) else home / default

        return cls(
            home=home,
            config=xdg("XDG_CONFIG_HOME", ".config"),
            data=xdg("XDG_DATA_HOME", ".local/share"),
            state=xdg("XDG_STATE_HOME", ".local/state") / "dot",
            cache=xdg("XDG_CACHE_HOME", ".cache") / "dot",
            bin=xdg("XDG_BIN_HOME", ".local/bin"),
        )

    @property
    def profile(self) -> Path:
        return self.config / "dot" / "profile.toml"

    @property
    def state_file(self) -> Path:
        return self.state / "state.json"

    @property
    def backups(self) -> Path:
        return self.state / "backups"

    @property
    def tools(self) -> Path:
        return self.data / "dot"

    @property
    def zsh_completions(self) -> Path:
        return self.data / "zsh" / "site-functions"

    @property
    def bash_completions(self) -> Path:
        return self.data / "bash-completion" / "completions"

    @property
    def latest_cache(self) -> Path:
        return self.cache / "latest.json"

    @property
    def versions_cache(self) -> Path:
        return self.cache / "versions.json"

    @property
    def skills(self) -> tuple[Path, ...]:
        """Where agents look for skills: Claude Code in the first, opencode and pi in the second."""
        return self.home / ".claude/skills", self.home / ".agents/skills"

    def expand(self, text: str) -> Path:
        """An absolute path from one written with ~, {config} or {data}."""
        for start, folder in (("~", self.home), ("{config}", self.config), ("{data}", self.data)):
            if text == start or text.startswith(start + "/"):
                return Path(os.path.normpath(folder / text[len(start) :].lstrip("/")))
        if os.path.isabs(text):
            return Path(os.path.normpath(text))
        raise DotError(f'"{text}" must start with ~/, {{config}}/, {{data}}/ or /')

    def tilde(self, path: Path | str) -> str:
        """The path as people write it, with ~ for the home folder."""
        text, home = str(path), str(self.home)
        return "~" + text[len(home) :] if text == home or text.startswith(home + os.sep) else text


def replace_file(path: Path, text: str) -> None:
    """Write a whole file in one step, so it's never half written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(text)
    os.replace(tmp, path)
