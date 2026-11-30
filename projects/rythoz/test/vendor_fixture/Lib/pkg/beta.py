"""Fixture module: pkg.beta."""

from .alpha import VALUE


def doubled() -> int:
    return VALUE * 2
