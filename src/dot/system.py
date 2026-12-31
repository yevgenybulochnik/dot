"""This machine: its OS and CPU, and running other programs."""

import os
import platform
import shlex
import signal
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from dot.errors import DotError

OS = {"Linux": "linux", "Darwin": "macos"}.get(platform.system(), platform.system().lower())
ARCH = {"amd64": "x86_64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())


def try_run(
    command: list[str | Path], timeout: int, cwd: Path | None = None, env: dict[str, str] | None = None
) -> tuple[bool, str, str]:
    """Whether a command worked, with its output and errors. It never waits for input."""
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            cwd=cwd,
            env={**os.environ, **(env or {})},
        )
    except (OSError, subprocess.SubprocessError) as e:
        return False, "", str(e)
    out, err = result.stdout.decode(errors="replace"), result.stderr.decode(errors="replace")
    return result.returncode == 0, out, err.strip() or f"exit code {result.returncode}"


def run(command: list[str | Path], timeout: int, env: dict[str, str] | None = None) -> str:
    """A command's output. If it fails, the error says why."""
    worked, out, error = try_run(command, timeout, env=env)
    if not worked:
        raise DotError(f"{shlex.join(map(str, command))} failed:\n{last_lines(error)}")
    return out


def run_here(command: list[str]) -> bool:
    """Run a program in dot's own terminal, so it can ask for things and show its output. Returns whether it worked."""
    # In curl ... | bash, what's left of the script is waiting on stdin. sudo asks on the terminal itself.
    stdin = None if sys.stdin.isatty() else subprocess.DEVNULL
    try:
        with ignoring_ctrl_c():
            return subprocess.run(command, check=False, stdin=stdin).returncode == 0
    except OSError as e:
        raise DotError(f"can't run {command[0]}: {e}") from None


@contextmanager
def ignoring_ctrl_c() -> Iterator[None]:
    """The terminal sends ctrl+c to dot too. This leaves it to the program, so it can clean up while dot waits."""
    # Not SIG_IGN: the program would inherit that, and ignore ctrl+c as well.
    before = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


def last_lines(text: str, most: int = 8) -> str:
    return "\n".join(f"    {line}" for line in text.strip().splitlines()[-most:])
