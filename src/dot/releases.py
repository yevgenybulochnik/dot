"""GitHub releases: picking the right file, unpacking it, and the links into it.

  ~/.local/share/dot/NAME/VERSION/   an unpacked release, kept whole
  ~/.local/share/dot/NAME/current    a link to the version in use

Every link outside goes through `current`, so changing version is one atomic step.
"""

import fnmatch
import os
import re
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
from dot.versions import tags_for

KEEP = 2  # versions on disk: the one in use and the one before


@dataclass(frozen=True)
class Asset:
    """One file of a release."""

    name: str
    url: str
    size: int | None


def find_asset(tool: Tool, version: str, tag: str | None = None) -> Asset:
    """The file to download for this machine, from the release with this tag or version."""
    for candidate in [tag] if tag else tags_for(tool, version):
        assets = net.release_assets(tool.repo, candidate)
        if assets is not None:
            return _choose(tool, version, assets)
    raise DotError(f"{tool.repo} has no release {version}")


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


def check_version(version: str) -> None:
    if not re.fullmatch(r"\w[\w.+-]*", version):
        raise DotError(f'"{version}" can\'t be used as a version (if its tags have a prefix, set tag_prefix)')


def install(tool: Tool, version: str, asset: Asset, paths: Paths) -> None:
    """Download and unpack a release in a temporary folder, then switch to it."""
    check_version(version)
    folder = folder_of(tool.name, paths)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".new-", dir=folder))
    try:
        size = f" ({asset.size / 1e6:.1f} MB)" if asset.size else ""
        say(f"  downloading {asset.name}{size}")
        net.download(asset.url, tmp / "download")
        files = _unpack(tmp / "download", tmp / "files")
        if (folder / version).exists():
            (folder / version).rename(tmp / "old")
        files.rename(folder / version)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    use_version(tool.name, version, paths)
    for old in other_versions(tool.name, paths)[KEEP - 1 :]:
        shutil.rmtree(folder / old)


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
    os.utime(folder / version)  # other_versions sorts by when each was last used


def other_versions(name: str, paths: Paths) -> list[str]:
    """Versions on disk that aren't in use, the most recently used first."""
    folder = folder_of(name, paths)
    current = os.readlink(folder / "current") if (folder / "current").is_symlink() else None
    versions = [
        v for v in folder.iterdir() if v.is_dir() and not v.is_symlink() and v.name[0] != "." and v.name != current
    ]
    return [v.name for v in sorted(versions, key=lambda v: v.stat().st_mtime, reverse=True)]


def bin_links(tool: Tool, paths: Paths) -> list[Link]:
    current = folder_of(tool.name, paths) / "current"
    return [Link(paths.bin / name, current / file) for name, file in tool.bins.items()]
