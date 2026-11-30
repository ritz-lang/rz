"""A module exercising the token forms a parser sees together."""

from __future__ import annotations

import json
from typing import Any, Iterable


CONSTANT: int = 0x10
NAMES = ("alpha", "beta", b"gamma", r"raw\path")


def load(path: str, *, strict: bool = False) -> dict[str, Any]:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if strict and not data:
        raise ValueError(f"{path}: empty document")
    return data


async def fetch(urls: Iterable[str]) -> list[bytes]:
    results = []
    for index, url in enumerate(urls):
        chunk = await get(url)
        results.append(chunk[: index + 1])
    return results


class Registry:
    __slots__ = ("items",)

    def __init__(self) -> None:
        self.items: dict[str, int] = {}

    def add(self, name: str, value: int = 0) -> None:
        self.items[name] = self.items.get(name, 0) + value

    @staticmethod
    def describe() -> str:
        return "registry"


def classify(value):
    match value:
        case [first, *rest]:
            return f"list {first!r} + {len(rest)}"
        case {"kind": kind, **extra}:
            return f"mapping {kind=} {extra=}"
        case int() | float() as number if number > 0:
            return f"positive {number:.2f}"
        case _:
            return None
