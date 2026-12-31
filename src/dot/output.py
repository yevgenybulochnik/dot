"""Printing: plain lines, warnings and tables, coloured when there's a terminal."""

import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager

GREEN, YELLOW, RED, DIM, BOLD = "32", "33", "31", "2", "1"
STATUS_COLORS = {"✓": GREEN, "↑": YELLOW, "≠": YELLOW, "?": YELLOW, "✗": RED, "!": RED}


_sink: Callable[[str], None] | None = None


@contextmanager
def lines_to(sink: Callable[[str], None]) -> Iterator[None]:
    """Send everything that would be printed to the interface instead, a line or more at a time."""
    global _sink
    before, _sink = _sink, sink
    try:
        yield
    finally:
        _sink = before


def paint(text: str, code: str) -> str:
    if not text or os.environ.get("NO_COLOR") or not (_sink or sys.stdout.isatty()):
        return text
    return f"\033[{code}m{text}\033[0m"


def say(message: str = "") -> None:
    if _sink:
        _sink(message)
    else:
        print(message, flush=True)


def warn(message: str) -> None:
    text = paint(f"warning: {message}", YELLOW)
    if _sink:
        _sink(text)
    else:
        print(text, file=sys.stderr, flush=True)


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'s' * (count != 1)}"


def since(seconds: float) -> str:
    if seconds < 90:
        return "just now"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min ago"
    return f"{seconds / 3600:.0f} h ago" if seconds < 172800 else f"{seconds / 86400:.0f} days ago"


def print_table(header: list[str], rows: list[list[str]], status_column: int) -> None:
    """Columns padded to fit, the status coloured, and after them a dim note with no heading."""
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(len(header))]
    say(paint("  ".join(h.ljust(w) for h, w in zip(header, widths, strict=True)).rstrip(), BOLD))
    for *cells, note in rows:
        cells = [cell.ljust(width) for cell, width in zip(cells, widths, strict=True)]
        cells[status_column] = paint(cells[status_column], STATUS_COLORS.get(cells[status_column][:1], DIM))
        say(("  ".join(cells) + "  " + paint(note, DIM)).rstrip())
