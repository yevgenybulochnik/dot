"""This machine: its OS and CPU, and running other programs."""

import platform
import subprocess
from pathlib import Path

OS = {"Linux": "linux", "Darwin": "macos"}.get(platform.system(), platform.system().lower())
ARCH = {"amd64": "x86_64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())


def try_run(command: list[str | Path], timeout: int) -> tuple[bool, str, str]:
    """Whether a command worked, with its output and errors. It never waits for input."""
    try:
        result = subprocess.run(command, check=False, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return False, "", str(e)
    out, err = result.stdout.decode(errors="replace"), result.stderr.decode(errors="replace")
    return result.returncode == 0, out, err.strip() or f"exit code {result.returncode}"
