"""What the configs in dot.toml link."""

from dot.catalog import Config
from dot.paths import Paths

# --- status -----------------------------------------------------------------------


def short_destinations(config: Config, paths: Paths) -> str:
    return ", ".join(paths.tilde(link.destination) for link in config.links)
