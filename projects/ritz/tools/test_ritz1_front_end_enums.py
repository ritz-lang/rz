"""ritz1's front end names its kinds with enums, not runs of i32 constants.

A *const ladder* is three or more consecutive `const PREFIX_X: i32 = n`
lines sharing PREFIX: an enum spelled as integers, so nothing checks that a
field holds one of them or that a branch on it covers them all.  Each ladder
the front end had is listed below by file and prefix; none may come back.
A run that is really a bit set stays const, and says so: every name in it
carries `_BIT` or `_MASK`.

The enums that replaced them are branched on with `match`: the kind-ladder
scanner of test_ritz1_kind_match.py runs over them too.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import test_ritz1_kind_match as kind_match
from case_table import assert_rows

TOOLS = Path(__file__).resolve().parent
SRC = TOOLS.parent / "ritz1" / "src"

# (file, prefix) of every front-end ladder that was converted.
LADDERS = (
    ("ast.ritz", "LIT"),
    ("ast.ritz", "PAT"),
    ("ast.ritz", "ASM"),
    ("ast.ritz", "INNER"),
    ("ast.ritz", "CONST"),
    ("ast.ritz", "POSTFIX"),
    ("ast_helpers.ritz", "ATTR"),
    ("ast_helpers.ritz", "ENUM"),
    ("ast_query.ritz", "MEM"),
    ("ast_query.ritz", "LV"),
    ("lexer.ritz", "CLASS"),
    ("main_abi.ritz", "MAIN"),
    ("struct_variants.ritz", "TYPE"),
)

# The enums those ladders became.
ENUMS = (
    "LitKind", "PatKind", "AsmDir", "GpReg", "InnerRef", "ConstFold",
    "PostfixKind", "VariantShape", "MemBuiltin", "ByteClass", "MainShape",
    "TypeNote",
)

_CONST = re.compile(r"^(?:pub )?const ([A-Z]+)_(\w+): i32 = ")


def const_ladders(text: str) -> list[tuple[int, str, list[str]]]:
    """(1-based line, prefix, names) of each run of >= 3 same-prefix i32 consts."""
    runs: list[tuple[int, str, list[str]]] = []
    start, prefix, names = 0, None, []
    for i, line in enumerate(text.splitlines() + [""]):
        m = _CONST.match(line)
        if m and m.group(1) == prefix:
            names.append(f"{m.group(1)}_{m.group(2)}")
            continue
        if len(names) >= 3:
            runs.append((start + 1, prefix, names))
        start, prefix = i, m.group(1) if m else None
        names = [f"{m.group(1)}_{m.group(2)}"] if m else []
    return runs


def is_bit_set(names: list[str]) -> bool:
    return all("_BIT" in n or "_MASK" in n for n in names)


@pytest.mark.unit
def test_scanner_finds_a_ladder_and_spares_a_bit_set():
    text = "const K_A: i32 = 0\nconst K_B: i32 = 1\nconst K_C: i32 = 2\nconst J_A: i32 = 0\n"
    assert const_ladders(text) == [(1, "K", ["K_A", "K_B", "K_C"])]
    assert not is_bit_set(["K_A", "K_B", "K_C"])
    assert is_bit_set(["K_BIT_A", "K_BIT_B", "K_MASK_AB"])


@pytest.mark.unit
def test_front_end_ladders_are_enums():
    def gone(name, prefix):
        left = [
            (line, names)
            for line, p, names in const_ladders((SRC / name).read_text())
            if p == prefix and not is_bit_set(names)
        ]
        assert left == [], f"{name}: {prefix}_* is an enum spelled as i32 consts"

    assert_rows(gone, [(f"{n}-{p}", (n, p)) for n, p in LADDERS])
    text = "\n".join(p.read_text() for p in SRC.glob("*.ritz"))
    missing = [e for e in ENUMS if not re.search(rf"^(?:pub )?enum {e}\b", text, re.M)]
    assert missing == []


@pytest.mark.unit
def test_front_end_enums_are_branched_with_match(monkeypatch):
    test = re.compile(r"^(.+?)\s*==\s*(" + "|".join(ENUMS) + r")\.[A-Za-z_]\w*$")
    monkeypatch.setattr(kind_match, "_TEST", test)
    found = kind_match.scan(SRC)
    assert found == [], "\n".join(f"{f}:{ln}: {t}" for f, ln, t in found)
