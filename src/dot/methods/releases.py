"""Downloaded releases: picking the right file, unpacking it, and the links into it.

  ~/.local/share/dot/NAME/VERSION/   an unpacked release, kept whole
  ~/.local/share/dot/NAME/current    a link to the version in use

Every link outside goes through `current`, so changing version is one atomic step.
"""

import fnmatch
import gzip
import lzma
import os
import re
import shlex
import shutil
import stat
import tarfile
import tempfile
import zipfile
import zlib
from pathlib import Path

from dot import net, system
from dot.catalog import Tool
from dot.errors import DotError
from dot.links import Link
from dot.methods.base import SKILL, Asset, Method, Step, folder_of
from dot.output import say, warn
from dot.paths import Paths
from dot.state import ToolRecord
from dot.versions import tags_for, version_of

KEEP = 2  # versions on disk: the one in use and the one before
TAR = (".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz")
NOT_BUILDS = (
    *(".sha256", ".sha256sum", ".sha512", ".sig", ".asc", ".pem", ".sbom", ".json", ".jsonl", ".txt", ".md"),
    *(".deb", ".rpm", ".apk", ".msi", ".exe", ".dmg", ".pkg", ".appimage", ".zsync"),
)


def kind_of(name: str) -> str | None:
    """tar, zip, gz (one compressed file), raw (the program itself), or None for something dot can't install."""
    name = name.lower()
    if name.endswith(TAR):
        return "tar"
    if name.endswith(NOT_BUILDS):
        return None
    return next((kind for kind in ("zip", "gz") if name.endswith("." + kind)), "raw")


class Release(Method):
    """Any method that downloads and unpacks a release."""

    def find_asset(self, tool: Tool, version: str, tag: str | None) -> Asset:
        """The file to download for this machine."""
        raise NotImplementedError

    def installed(self, tool: Tool, record: ToolRecord, paths: Paths) -> str | None:
        return record.version if is_complete(tool, record.version, paths) else None

    def prepare(self, tool: Tool, version: str, latest: str | None, record: ToolRecord | None, paths: Paths) -> Step:
        check_version(version)
        asset = self.find_asset(tool, version, latest)
        size = f", {asset.size / 1e6:.1f} MB" if asset.size else ""
        warning = "" if asset.sha256 else ", no checksum to check it against"
        return Step(version, f"{asset.name}{size}{warning}", exact=not latest, asset=asset)

    def prepare_previous(self, tool: Tool, version: str, record: ToolRecord, paths: Paths) -> Step:
        if has_files(tool, version, paths):
            return Step(version, "on disk already")
        return super().prepare_previous(tool, version, record, paths)

    def is_on_disk(self, tool: Tool, version: str, paths: Paths) -> bool:
        return has_files(tool, version, paths)

    def install(self, tool: Tool, step: Step, backups: Path, paths: Paths) -> str:
        if step.asset:
            download_and_unpack(tool, step.version, step.asset, paths)
        else:
            use_version(tool.name, step.version, paths)
        return step.version

    def files_of(self, tool: Tool, paths: Paths) -> Path:
        return folder_of(tool.name, paths) / "current"

    def command_links(self, tool: Tool, paths: Paths) -> list[Link]:
        current = self.files_of(tool, paths)
        return [Link(paths.bin / name, current / file) for name, file in tool.bins.items()]

    def unwritten_skills(self, tool: Tool, paths: Paths) -> dict[str, str]:
        commands = {name: source["cmd"] for name, source in tool.skills.items() if not isinstance(source, str)}
        folder = self.files_of(tool, paths) / ".dot/skills"
        return {name: cmd for name, cmd in commands.items() if _read(folder / f"{name}.cmd") != cmd}

    def write_skills(self, tool: Tool, paths: Paths) -> None:
        files = self.files_of(tool, paths)
        for name, cmd in self.unwritten_skills(tool, paths).items():
            folder = files / ".dot/skills" / name
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            worked, out, error = system.try_run(_own_command(tool, files, cmd), timeout=30)
            if worked and out.startswith("---"):  # every skill does, and a version without one may print anything
                (folder / SKILL).write_text(out)
            else:
                problem = f"{cmd} didn't print one" if worked else error.splitlines()[0]
                warn(f"{tool.name} has no skill {name}: {problem}")
            folder.with_name(f"{name}.cmd").write_text(cmd)  # also when it has none, so dot doesn't keep trying

    def all_links(self, tool: Tool, paths: Paths) -> list[Link]:
        return super().all_links(tool, paths) + _extra_links(tool, paths)

    def problem_running(self, tool: Tool, paths: Paths) -> str | None:
        """Run the new program once, so a missing library shows up now and not later."""
        command = _own_command(tool, folder_of(tool.name, paths) / "current", tool.version_command)
        worked, _, error = system.try_run(command, timeout=30)
        return None if worked else error.splitlines()[0]


class GitHubRelease(Release):
    def notes_url(self, tool: Tool, tag: str | None) -> str:
        return net.release_page(tool.repo, tag)

    def source(self, tool: Tool) -> str:
        return f"github:{tool.repo}"

    def fetch_latest(self, tool: Tool) -> str:
        return net.latest_tag(tool.repo)

    def fetch_versions(self, tool: Tool) -> list[tuple[str, str]]:
        return net.release_tags(tool.repo)

    def version_of(self, tool: Tool, tag: str) -> str:
        return version_of(tool, tag)

    def find_asset(self, tool: Tool, version: str, tag: str | None) -> Asset:
        return _github_asset(tool, version, tag)


class Download(Release):
    """Projects that publish releases on their own site. Go is the only one dot knows (source = "go")."""

    def source(self, tool: Tool) -> str:
        return tool.source

    def fetch_latest(self, tool: Tool) -> str:
        return net.go_releases()[0]["version"].removeprefix("go")

    def fetch_versions(self, tool: Tool) -> list[tuple[str, str]]:
        return [(release["version"], "") for release in net.go_releases(every_version=True) if release["stable"]]

    def version_of(self, tool: Tool, tag: str) -> str:
        return tag.removeprefix("go")

    def notes_url(self, tool: Tool, tag: str | None) -> str:
        return "https://go.dev/doc/devel/release"

    def find_asset(self, tool: Tool, version: str, tag: str | None) -> Asset:
        os_name = {"linux": "linux", "macos": "darwin"}.get(system.OS)
        arch_name = {"x86_64": "amd64", "arm64": "arm64"}.get(system.ARCH)
        for every_version in (False, True):  # the short list first: the full one is big
            for release in net.go_releases(every_version):
                if release["version"] != f"go{version}":
                    continue
                for file in release["files"]:
                    if (file["os"], file["arch"], file["kind"]) == (os_name, arch_name, "archive"):
                        url = f"{net.GO}/dl/{file['filename']}"
                        return Asset(file["filename"], url, file["sha256"], file["size"])
                raise DotError(f"Go {version} has no build for {system.OS} {system.ARCH}")
        raise DotError(f"there's no Go {version}")


def _github_asset(tool: Tool, version: str, tag: str | None = None) -> Asset:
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
    found = [a for a in assets if fnmatch.fnmatchcase(a["name"], pattern) and kind_of(a["name"])]
    if len(found) != 1:
        names = ", ".join(a["name"] for a in found or assets) or "none"
        what = f"{len(found)} files match" if found else "no file matches"
        raise DotError(f"{what} {pattern} in {tool.repo} {version}, so change its asset in dot.toml (files: {names})")
    asset = found[0]
    digest = asset.get("digest") or ""
    sha256 = digest.removeprefix("sha256:") if digest.startswith("sha256:") else None
    return Asset(asset["name"], asset["browser_download_url"], sha256, asset.get("size"))


# --- on disk ----------------------------------------------------------------------


def check_version(version: str) -> None:
    if not re.fullmatch(r"\w[\w.+-]*", version):
        raise DotError(f'"{version}" can\'t be used as a version (if its tags have a prefix, set tag_prefix)')


def is_complete(tool: Tool, version: str, paths: Paths) -> bool:
    """Whether this version is the one in use and its commands are there."""
    current = folder_of(tool.name, paths) / "current"
    return current.is_symlink() and os.readlink(current) == version and has_files(tool, version, paths)


def has_files(tool: Tool, version: str, paths: Paths) -> bool:
    folder = folder_of(tool.name, paths) / version
    return all((folder / file).is_file() for file in tool.bins.values())


def download_and_unpack(tool: Tool, version: str, asset: Asset, paths: Paths) -> None:
    """Download, check and unpack a release in a temporary folder, then switch to it."""
    check_version(version)
    folder = folder_of(tool.name, paths)
    folder.mkdir(parents=True, exist_ok=True)
    for leftover in folder.glob(".new-*"):  # from a run that was killed
        shutil.rmtree(leftover, ignore_errors=True)
    tmp = Path(tempfile.mkdtemp(prefix=".new-", dir=folder))
    try:
        size = f" ({asset.size / 1e6:.1f} MB)" if asset.size else ""
        say(f"  downloading {asset.name}{size}")
        net.download(asset.url, tmp / "download", asset.sha256, asset.size)
        if not asset.sha256:
            warn(f"{asset.name} has no published checksum, so it couldn't be checked")
        files = _unpack(tmp / "download", tmp / "files", asset.name, tool)
        for file in tool.bins.values():
            (files / file).chmod(stat.S_IMODE((files / file).stat().st_mode) | 0o755)
        _write_completions(tool, files)
        if (folder / version).exists():
            (folder / version).rename(tmp / "old")
        files.rename(folder / version)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    use_version(tool.name, version, paths)
    for old in other_versions(tool.name, paths)[KEEP - 1 :]:
        shutil.rmtree(folder / old)


def _unpack(archive: Path, to: Path, asset_name: str, tool: Tool) -> Path:
    """Unpack and return the folder that holds the tool's files: archives often have one folder at the top."""
    to.mkdir()
    kind, commands = kind_of(asset_name), list(tool.bins.values())
    try:
        if kind == "tar":
            with tarfile.open(archive) as tar:
                tar.extractall(to, filter="data")
        elif kind == "zip":
            with zipfile.ZipFile(archive) as z:
                for info in z.infolist():
                    file, mode = z.extract(info, to), (info.external_attr >> 16) & 0o777
                    if mode and not info.is_dir():
                        os.chmod(file, mode)
        else:
            (to / commands[0]).parent.mkdir(parents=True, exist_ok=True)
            with (gzip.open if kind == "gz" else open)(archive, "rb") as source, open(to / commands[0], "wb") as out:
                shutil.copyfileobj(source, out)
    except (tarfile.TarError, zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, NotImplementedError) as e:
        raise DotError(f"can't unpack {asset_name}: {e}") from None
    top = [item for item in to.iterdir() if item.is_dir() and not item.is_symlink()]
    for folder in [to, *(top if len(list(to.iterdir())) == 1 else [])]:
        if all((folder / file).is_file() for file in commands):
            return folder
    root = top[0] if len(top) == 1 else to
    missing = [file for file in commands if not (root / file).is_file()]
    runnable = [str(f.relative_to(root)) for f in sorted(root.rglob("*")) if f.is_file() and os.access(f, os.X_OK)]
    hint = f" (programs in it: {', '.join(runnable[:8])})" if runnable else ""
    raise DotError(f"{asset_name} has no {', '.join(missing)}, so change its bin in dot.toml{hint}")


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


# --- links and completions --------------------------------------------------------


def _completion_name(shell: str, tool: Tool) -> str:
    return f"_{tool.command}" if shell == "zsh" else tool.command


def _own_command(tool: Tool, files: Path, command: str) -> list[str | Path]:
    """A command line from dot.toml, run with the program in this release instead of the one on PATH."""
    program, *args = shlex.split(command)
    return [files / tool.bins.get(program, program), *args]


def _read(file: Path) -> str | None:
    return file.read_text() if file.is_file() else None


def _write_completions(tool: Tool, files: Path) -> None:
    for shell, source in tool.completions.items():
        if isinstance(source, str):
            continue
        worked, out, error = system.try_run(_own_command(tool, files, source["cmd"]), timeout=30)
        if not worked:
            warn(f"{tool.name} has no {shell} completions: {error.splitlines()[0]}")
            continue
        (files / ".dot").mkdir(exist_ok=True)
        (files / ".dot" / _completion_name(shell, tool)).write_text(out)


def _extra_links(tool: Tool, paths: Paths) -> list[Link]:
    """Man pages and completions."""
    current, links = folder_of(tool.name, paths) / "current", []
    for pattern in tool.man:
        for page in sorted(current.glob(pattern)):
            if section := re.fullmatch(r".+\.(\d)\w*(\.gz)?", page.name):
                links.append(Link(paths.data / "man" / f"man{section[1]}" / page.name, page))
    for shell, source in tool.completions.items():
        name = _completion_name(shell, tool)
        file = current / (source if isinstance(source, str) else f".dot/{name}")
        if file.is_file():
            links.append(Link((paths.zsh_completions if shell == "zsh" else paths.bash_completions) / name, file))
        elif isinstance(source, str):
            warn(f"{tool.name} has no {shell} completions: {source} isn't in the release")
    return links
