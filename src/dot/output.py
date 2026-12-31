"""Printing: plain lines and warnings, coloured when there's a terminal."""

import os
import sys

YELLOW, DIM, BOLD = "33", "2", "1"


def paint(text: str, code: str) -> str:
    if not text or not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{code}m{text}\033[0m"


def say(message: str = "") -> None:
    print(message, flush=True)


def warn(message: str) -> None:
    print(paint(f"warning: {message}", YELLOW), file=sys.stderr, flush=True)


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'s' * (count != 1)}"
