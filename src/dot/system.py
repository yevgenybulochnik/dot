"""This machine: its OS and CPU."""

import platform

OS = {"Linux": "linux", "Darwin": "macos"}.get(platform.system(), platform.system().lower())
ARCH = {"amd64": "x86_64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
