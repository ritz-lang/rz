"""AGAST #6286: `[v; N]` whose element is an enum, in ritz1.

    let a: [16]Mode = [Mode.Dc; 16]     # store i64 <%Mode> into [16 x i64] slots

An `[N]E` element is the `%E` aggregate, as in `[E.A, E.B]` (the array
literal path); the fill path looked the name up as a struct, missed, and fell
through to the i64 scalar stores, which clang rejects.  ritz0 compiled all of
it already: its rows pin that the three compilers agree.

Each program returns 0, or the number of the first check that failed.
"""

import pytest

from test_ritz1_array_elem_slot import COMPILERS, MAIN, _ind, run_with  # noqa: F401

pytestmark = [pytest.mark.integration, pytest.mark.batched]

# A unit-variant enum and a payload one.  Ve is the last variant, so a
# zero-filled (unwritten) slot reads Dc and fails the check.
_MODE = "enum Mode\n    Dc\n    Tm\n    Ve\n\n"
_VAL = "enum Val\n    Nothing\n    Int(i64)\n\n"


def _all_ve(arr: str, n: int) -> str:
    return _ind(f"var i: i32 = 0\nwhile i < {n}\n    if {arr}[i] != Mode.Ve\n"
                f"        return 1 + i\n    i = i + 1\n")


def _all_int(arr: str, n: int) -> str:
    return _ind(f"var i: i32 = 0\nwhile i < {n}\n    match {arr}[i]\n"
                f"        Val.Int(x) =>\n            if x != -7000000000\n                return 1 + i\n"
                f"        Val.Nothing =>\n            return 1 + i\n    i = i + 1\n")


# Canaries either side of the field show up a wrong stride or size.
_H = _MODE + "struct H\n    lo: i64\n    m: [16]Mode\n    hi: i64\n\n"
_HV = "struct HV\n    lo: i64\n    v: [5]Val\n    hi: i64\n\n"
_CANARIES = _ind("if h.lo != 11 or h.hi != 22\n    return 99\n")

ENUM_FILLS = {
    "local_n1": _MODE + MAIN + "    let a: [1]Mode = [Mode.Ve; 1]\n" + _all_ve("a", 1) + "    0\n",
    "local_n16": _MODE + MAIN + "    let a: [16]Mode = [Mode.Ve; 16]\n" + _all_ve("a", 16) + "    0\n",
    "local_large": _MODE + MAIN + "    let a: [300]Mode = [Mode.Ve; 300]\n" + _all_ve("a", 300) + "    0\n",
    "field": (_H + MAIN + "    let h: H = H { lo: 11, m: [Mode.Ve; 16], hi: 22 }\n"
              + _CANARIES + _all_ve("h.m", 16) + "    0\n"),
    "return": (_MODE + "fn make() -> [16]Mode\n    [Mode.Ve; 16]\n\n" + MAIN
               + "    let a: [16]Mode = make()\n" + _all_ve("a", 16) + "    0\n"),
    # A fill value that is not a variant expression: evaluated once.
    "from_local": (_MODE + MAIN + "    let m: Mode = Mode.Ve\n    let a: [4]Mode = [m; 4]\n"
                   + _all_ve("a", 4) + "    0\n"),
    "payload_local": (_VAL + MAIN + "    let a: [40]Val = [Val.Int(-7000000000); 40]\n"
                      + _all_int("a", 40) + "    0\n"),
    "payload_field": (_VAL + _HV + MAIN
                      + "    let h: HV = HV { lo: 11, v: [Val.Int(-7000000000); 5], hi: 22 }\n"
                      + _CANARIES + _all_int("h.v", 5) + "    0\n"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("shape", sorted(ENUM_FILLS))
def test_an_enum_array_fill_stores_the_variant(run_with, compiler, shape):  # noqa: F811
    assert run_with(compiler, f"enum_fill_{shape}", ENUM_FILLS[shape]) == 0
