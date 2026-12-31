"""GitHub releases: picking the right file, unpacking it, and the links into it.

  ~/.local/share/dot/NAME/VERSION/   an unpacked release, kept whole
  ~/.local/share/dot/NAME/current    a link to the version in use

Every link outside goes through `current`, so changing version is one atomic step.
"""

import fnmatch
import os
import shutil
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path

from dot import net, system
from dot.catalog import Tool
from dot.errors import DotError
from dot.links import Link
from dot.output import say
from dot.paths import Paths


@dataclass(frozen=True)
class Asset:
    """One file of a release."""

    name: str
    url: str
    size: int | None


def find_asset(tool: Tool, version: str, tag: str) -> Asset:
    """The file to download for this machine, from the release with this tag."""
    assets = net.release_assets(tool.repo, tag)
    if assets is None:
        raise DotError(f"{tool.repo} has no release {version}")
    return _choose(tool, version, assets)


def _choose(tool: Tool, version: str, assets: list[dict]) -> Asset:
    os_name = ({"linux": "linux", "macos": "darwin"} | tool.os).get(system.OS)
    arch_name = ({"x86_64": "x86_64", "arm64": "arm64"} | tool.arch).get(system.ARCH)
    if not os_name or not arch_name:
        raise DotError(f"dot doesn't know its files for {system.OS} {system.ARCH}")
    pattern = tool.asset.replace("{os}", os_name).replace("{arch}", arch_name)
    found = [a for a in assets if fnmatch.fnmatchcase(a["name"], pattern)]
    asset = found[0]
    return Asset(asset["name"], asset["browser_download_url"], asset.get("size"))


# --- on disk ----------------------------------------------------------------------


def folder_of(name: str, paths: Paths) -> Path:
    return paths.tools / name


def install(tool: Tool, version: str, asset: Asset, paths: Paths) -> None:
    """Download and unpack a release in a temporary folder, then switch to it."""
    folder = folder_of(tool.name, paths)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".new-", dir=folder))
    try:
        size = f" ({asset.size / 1e6:.1f} MB)" if asset.size else ""
        say(f"  downloading {asset.name}{size}")
        net.download(asset.url, tmp / "download")
        files = _unpack(tmp / "download", tmp / "files")
        files.rename(folder / version)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    use_version(tool.name, version, paths)


def _unpack(archive: Path, to: Path) -> Path:
    """Unpack and return the folder that holds the tool's files: archives often have one folder at the top."""
    with tarfile.open(archive) as tar:
        tar.extractall(to, filter="data")
    top = list(to.iterdir())
    return top[0] if len(top) == 1 and top[0].is_dir() else to


def use_version(name: str, version: str, paths: Paths) -> None:
    folder = folder_of(name, paths)
    link = folder / ".current"
    link.unlink(missing_ok=True)
    os.symlink(version, link)
    os.replace(link, folder / "current")


def bin_links(tool: Tool, paths: Paths) -> list[Link]:
    current = folder_of(tool.name, paths) / "current"
    return [Link(paths.bin / name, current / file) for name, file in tool.bins.items()]
