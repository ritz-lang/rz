"""base64 decoding is table-free and constant time (AGAST #5246).

The decode value and encode character maps are the only place a data byte
selects a value.  A load from a table indexed by a secret byte leaks through
the cache; the module computes both maps arithmetically instead.  This guard
fixes that shape:

- each mapping function's body has no `[` (so no table index) and no branch
  (`if`/`match`/`while`/`for`), so every byte takes the same path;
- the module declares no const or static array, which is what a 64- or
  256-entry lookup table would be.

RFC 4648 vectors and the round-trip property in `ritzlib/tests/test_base64.ritz`
cover the behaviour; this covers the timing argument the module's header makes.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RITZ_ROOT = Path(__file__).resolve().parent.parent
BASE64 = RITZ_ROOT / "ritzlib" / "base64.ritz"

# Every byte-to-value and value-to-byte map.  A branch or a table in any of
# them is a timing channel on the data.
MAPPING_FUNCTIONS = ["flag_mask", "mask_range", "mask_char", "b64_value", "b64_valid", "b64_char"]

CONTROL_FLOW = re.compile(r"\b(if|match|while|for|loop)\b")
CONST_ARRAY = re.compile(r"^\s*(?:const|static)\s+\w+\s*:\s*\[", re.MULTILINE)


def function_body(text: str, name: str) -> str:
    """The indented lines of `fn name(`, up to the line that dedents past it."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        match = re.match(r"^(\s*)fn " + re.escape(name) + r"\s*\(", line)
        if not match:
            continue
        base_indent = len(match.group(1))
        body = []
        for nxt in lines[i + 1:]:
            if nxt.strip() == "":
                body.append(nxt)
                continue
            if len(nxt) - len(nxt.lstrip(" ")) <= base_indent:
                break
            body.append(nxt)
        return "\n".join(body)
    raise AssertionError(f"fn {name} not found in {BASE64}")


def test_mapping_functions_are_branchless_and_table_free():
    text = BASE64.read_text(encoding="utf-8")
    for name in MAPPING_FUNCTIONS:
        body = function_body(text, name)
        assert "[" not in body, f"{name} indexes a table; compute the map instead"
        assert not CONTROL_FLOW.search(body), f"{name} branches on the data"


def test_base64_declares_no_lookup_table():
    text = BASE64.read_text(encoding="utf-8")
    offender = CONST_ARRAY.search(text)
    assert offender is None, f"a const/static array is a secret-indexed table: {offender.group(0).strip()}"


def test_function_body_extracts_only_the_named_function():
    sample = "\n".join([
        "fn first(x: u8) -> u8",
        "    let y: u8 = x",
        "    y",
        "",
        "fn second(x: u8) -> u8",
        "    x + 1",
    ])
    assert function_body(sample, "first").strip() == "let y: u8 = x\n    y"
    assert function_body(sample, "second").strip() == "x + 1"
    with pytest.raises(AssertionError):
        function_body(sample, "missing")
