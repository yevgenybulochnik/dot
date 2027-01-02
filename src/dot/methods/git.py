"""Git checkouts, kept in ~/.local/share/dot/NAME or in the tool's `path`.

A tool with a `repo` sits on its latest GitHub release tag. One with a `url` follows
the branch the project shows first, and its version is a commit.
"""

import shutil
from pathlib import Path

from dot import net
from dot.catalog import Tool
from dot.errors import DotError
from dot.links import move_aside, occupied
from dot.methods.base import Installed, Method, Step, folder_of
from dot.paths import Paths
from dot.state import ToolRecord
from dot.system import last_lines, run, try_run
from dot.versions import tags_for, version_of

NO_PROMPT = {"GIT_TERMINAL_PROMPT": "0"}  # fail instead of asking for a password nobody can see
SHORT = 7  # characters of a commit to show


def _git(*args: str | Path, timeout: int = 60) -> str:
    return run(["git", *args], timeout=timeout, env=NO_PROMPT).strip()


def newest_commit(url: str) -> str:
    """On the branch the project shows first."""
    if found := _git("ls-remote", url, "HEAD", timeout=net.TIMEOUT):
        return found.split()[0]
    raise DotError(f"{url} has no commits")


def web_page(url: str) -> str | None:
    return url.removesuffix(".git") if url.startswith("https://") else None


def _url(tool: Tool) -> str:
    return tool.url or f"{net.GITHUB}/{tool.repo}.git"


def _not_dots(folder: Path, paths: Paths) -> DotError:
    return DotError(f"{paths.tilde(folder)} is there already, so dot leaves it alone: move it away first")


def _is_replaced(record: ToolRecord) -> bool:
    """Whether the checkout is gone from its path, and something else is there now."""
    return bool(record.folder) and occupied(record.folder) and not (record.folder / ".git").exists()


class Git(Method):
    def source(self, tool: Tool) -> str:
        return f"github:{tool.repo}" if tool.repo else f"git:{tool.url}"

    def fetch_latest(self, tool: Tool) -> str:
        if tool.repo:
            return net.latest_tag(tool.repo)
        return newest_commit(tool.url)

    def fetch_versions(self, tool: Tool) -> list[tuple[str, str]]:
        if not tool.repo:
            raise DotError(f"{tool.name} follows {tool.url}, which has no versions to choose from")
        return net.release_tags(tool.repo)

    def version_of(self, tool: Tool, tag: str) -> str:
        return version_of(tool, tag) if tool.repo else tag[:SHORT]

    def notes_url(self, tool: Tool, tag: str | None) -> str | None:
        if tool.repo:
            return net.release_page(tool.repo, tag)
        return web_page(tool.url)

    def find(self, tool: Tool, paths: Paths) -> Installed:
        there = [folder for folder in tool.elsewhere if folder.is_dir()]
        if tool.path and occupied(tool.path):  # whatever it is, it isn't dot's to replace
            there.insert(0, tool.path)
        for folder in there:
            version = self._version_at(tool, folder)
            return Installed("other", version, f"in {paths.tilde(folder)}, which dot leaves alone")
        return Installed("missing")

    def files_of(self, tool: Tool, paths: Paths) -> Path:
        return tool.path or folder_of(tool.name, paths)

    def record(self, tool: Tool, version: str) -> ToolRecord:
        return ToolRecord(tool.method, version, folder=tool.path)

    def removal(self, name: str, record: ToolRecord, paths: Paths) -> str:
        if _is_replaced(record):
            return f"leaves {paths.tilde(record.folder)} alone: it's not dot's checkout any more"
        return super().removal(name, record, paths)

    def remove(self, name: str, record: ToolRecord, paths: Paths) -> None:
        if not _is_replaced(record):
            super().remove(name, record, paths)

    def installed(self, tool: Tool, record: ToolRecord, paths: Paths) -> str | None:
        return self._version_at(tool, self.files_of(tool, paths))

    def _version_at(self, tool: Tool, folder: Path) -> str | None:
        if not (folder / ".git").exists():
            return None
        if tool.repo:
            on_a_tag, tag, _ = try_run(["git", "-C", folder, "describe", "--tags", "--exact-match"], timeout=10)
            if on_a_tag:
                return version_of(tool, tag.strip())
        worked, commit, _ = try_run(["git", "-C", folder, "rev-parse", "HEAD"], timeout=10)
        return commit[:SHORT] if worked else None

    def prepare(self, tool: Tool, version: str, latest: str | None, record: ToolRecord | None, paths: Paths) -> Step:
        if not shutil.which("git"):
            raise DotError("git isn't installed")
        if not tool.repo and not latest:
            raise DotError(f"it follows {tool.url}, which has no versions to choose from")
        folder = self.files_of(tool, paths)
        if record and self._version_at(tool, folder):
            return Step(
                version, f"git {'checkout' if tool.repo else 'pull'} in {paths.tilde(folder)}", exact=not latest
            )
        if tool.path and occupied(folder):
            raise _not_dots(folder, paths)
        detail = f"git clone {_url(tool)}" + (f" {paths.tilde(folder)}" if tool.path else "")
        if folder.exists():
            detail += f", after moving {paths.tilde(folder)} aside (it isn't a checkout dot knows)"
        if tool.setup:
            detail += ", then its setup"
        return Step(version, detail, exact=not latest, clone=True)

    def install(self, tool: Tool, step: Step, backups: Path, paths: Paths) -> str:
        folder = self.files_of(tool, paths)
        if step.clone:
            self._clone(tool, step.version, folder, backups, paths)
        elif tool.repo:
            _git("-C", folder, "fetch", "--quiet", "--tags", "--force", timeout=600)
            self._check_out(tool, step.version, folder)
        else:
            _git("-C", folder, "pull", "--quiet", "--ff-only", timeout=600)
        return self._version_at(tool, folder) or step.version

    def _clone(self, tool: Tool, version: str, folder: Path, backups: Path, paths: Paths) -> None:
        # Never deleted: it may hold more than the checkout, like the Node.js versions in nvm's.
        moved = move_aside(folder, backups, paths) if folder.exists() and not tool.path else None
        folder.parent.mkdir(parents=True, exist_ok=True)
        try:
            folder.mkdir()  # git is fine with an empty folder, and this way a failure only deletes what dot put there
        except FileExistsError:
            raise _not_dots(folder, paths) from None
        try:
            _git("clone", "--quiet", _url(tool), folder, timeout=600)
            if tool.repo:
                self._check_out(tool, version, folder)
            if tool.setup:
                worked, out, error = try_run(["bash", "-c", tool.setup], timeout=1800, cwd=folder)
                if not worked:
                    raise DotError(f"its setup failed:\n{last_lines(error or out)}")
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)  # half set up is worse than not there
            if moved:
                shutil.move(moved, folder)
            raise

    def _check_out(self, tool: Tool, version: str, folder: Path) -> None:
        for tag in tags_for(tool, version):
            if try_run(["git", "-C", folder, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"], timeout=10)[0]:
                _git("-C", folder, "-c", "advice.detachedHead=false", "checkout", "--quiet", f"refs/tags/{tag}")
                return
        raise DotError(f"{tool.repo} has no release {version}")
