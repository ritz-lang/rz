"""The compiler names every CLI and build path accepts (AGAST #5068).

`ritz0` is the Python bootstrap, `ritz1_bootstrap` is the compiler it builds,
and `ritz1` is the compiler that builds itself (formerly `ritz1_selfhosted`).
The retired name is accepted for one release as an alias so callers can move
on their own schedule; it resolves to `ritz1` and prints a deprecation notice,
never silently selecting a different compiler.
"""

from __future__ import annotations

import sys

COMPILERS = ("ritz0", "ritz1_bootstrap", "ritz1")

ALIASES = {"ritz1_selfhosted": "ritz1"}

_warned: set[str] = set()


def reset_alias_warnings() -> None:
    """Forget which aliases have warned; tests use this for a clean capture."""
    _warned.clear()


def normalize(name: str) -> str:
    """The canonical compiler name for `name`, warning once per alias."""
    target = ALIASES.get(name)
    if target is None:
        return name
    if name not in _warned:
        _warned.add(name)
        print(
            f"warning: compiler name {name!r} is deprecated; use {target!r}",
            file=sys.stderr,
        )
    return target
