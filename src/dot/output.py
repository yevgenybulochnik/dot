"""Printing: plain lines, warnings and tables, coloured when there's a terminal."""

import os
import sys

GREEN, YELLOW, RED, DIM, BOLD = "32", "33", "31", "2", "1"
STATUS_COLORS = {"✓": GREEN, "↑": YELLOW, "≠": YELLOW, "?": YELLOW, "✗": RED, "!": RED}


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
