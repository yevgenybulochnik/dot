"""Printing."""


def say(message: str = "") -> None:
    print(message, flush=True)


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'s' * (count != 1)}"
