"""Where dot reads and writes: all under the home folder, and the XDG_* variables are honoured."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    home: Path
    config: Path  # ~/.config, for every program

    @classmethod
    def from_env(cls) -> Paths:
        home = Path.home()

        def xdg(var: str, default: str) -> Path:
            value = os.environ.get(var, "")
            return Path(value) if os.path.isabs(value) else home / default

        return cls(
            home=home,
            config=xdg("XDG_CONFIG_HOME", ".config"),
        )

    @property
    def profile(self) -> Path:
        return self.config / "dot" / "profile.toml"

    def tilde(self, path: Path | str) -> str:
        """The path as people write it, with ~ for the home folder."""
        text, home = str(path), str(self.home)
        return "~" + text[len(home) :] if text == home or text.startswith(home + os.sep) else text
