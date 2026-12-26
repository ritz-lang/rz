"""AGAST #2767: an N-D scalar element compared with (or fed) a literal.

    var x: [2][3]f32 = [ [0.0; 3]; 2]
    x[1][1] = 1.5
    if x[1][1] != 1.5           # ritz1: `fcmp one double` on a `float` load
        return 4
    return 9                    # ritz0: 9

ritz1 typed the N-D element right for its load (a `float`) but not for the
literal beside it: the expression type of an index chain past the first rank
didn't report the scalar leaf, so the `1.5` stayed a double and clang rejected
the IR, unlocated.  1-D `[3]f32` and `*f32` derefs were fine.

Each program writes two neighbouring elements, then reads both back through
every comparison and arithmetic shape a literal can sit in, so a red cell says
which one broke (the return value) on which type and rank.

AGAST #2768: bool takes the comparison shapes on every rank too.  An N-D bool
element store (`x[1][1] = true`) was refused "cannot use bool as an integer":
the element's expression type fell to i64, so bool_check saw an integer slot.

The cases are table rows (AGAST #3889): `test_rows_exit_right[<compiler>]`
checks every row with test_table_rows.assert_runs, each under the id its
parametrised test had less the compiler (`nd_scalar_element_with_literal[2d-field-f32]`),
and a failure names its rows.
"""

import pytest

from test_ritz1_array_ptr_element import COMPILERS, SCALARS
from test_table_rows import assert_runs
from zero_init import zero_locals

# Where the array lives: its spelling, what comes before main, and the top of
# main (`{ty}` is the full array type).
BASES = {
    "local": ("x", "", "    var x: {ty}\n"),
    "global": ("g", "var g: {ty}\n\n", ""),
    "field": ("h.m", "struct H\n    n: i64\n    m: {ty}\n\n", "    var h: H = H {{}}\n"),
}

# Each rank's dims; the last is 3 so element [..][1] has a neighbour [..][2].
RANKS = {"1d": [3], "2d": [2, 3], "3d": [2, 2, 3], "4d": [2, 2, 2, 3]}

# What main checks; `{a}` is the target element, `{n}` its neighbour.
_CHECKS = """\
    if {a} != {v0}
        return 1
    if {n} != {v1}
        return 2
    if {v0} != {a}
        return 3
    if {a} == {v1}
        return 4
    if !({a} == {v0})
        return 5
    let c = {a}
    if c != {v0}
        return 6
"""

# Arithmetic and ordering with a literal, on numbers only.
_NUMERIC = """\
    if {a} + {one} - {one} != {v0}
        return 7
    if {a} > {a} + {one}
        return 8
    {a} = {a} + {one}
    if {a} - {one} != {v0}
        return 9
    {a} = {v3}
    if {a} != {v3}
        return 10
    if {n} != {v1}
        return 11
"""

NUMERIC = sorted(t for t in SCALARS if t != "bool")


def _program(rank, base, ty):
    dims = RANKS[rank]
    spell, pre, top = BASES[base]
    arr = "".join(f"[{d}]" for d in dims) + ty
    # Every index but the last: [1][0].. (none on 1-D).
    lead = ("[1]" + "[0]" * (len(dims) - 2)) if len(dims) > 1 else ""
    a, n = f"{spell}{lead}[1]", f"{spell}{lead}[2]"
    v0, v1, _, v3 = SCALARS[ty]
    body = _CHECKS
    if ty != "bool":
        body += _NUMERIC
    one = "1.0" if ty.startswith("f") else "1"
    body = body.format(a=a, n=n, v0=v0, v1=v1, v3=v3, one=one)
    return (f"{pre.format(ty=arr)}pub fn main() -> i32\n{zero_locals(top.format(ty=arr))}"
            f"    {a} = {v0}\n    {n} = {v1}\n{body}    return 42\n")


def _cells():
    for rank in sorted(RANKS):
        for base in sorted(BASES):
            yield rank, base


def _rows():
    """{old id less the compiler: (program, exit)}."""
    rows = {}
    for rank, base in _cells():
        for ty in NUMERIC:  # every numeric scalar, rank and base
            rows[f"nd_scalar_element_with_literal[{rank}-{base}-{ty}]"] = (_program(rank, base, ty), 42)
        # bool on every rank and base
        rows[f"bool_element_with_literal[{rank}-{base}]"] = (_program(rank, base, "bool"), 42)
    for rank in sorted(TICKET):
        rows[f"ticket_repro[{rank}]"] = (TICKET[rank], 9)
    return rows


# The ticket's own repro, verbatim, plus its 3-D twin.
TICKET = {
    "2d": ("pub fn main() -> i32\n    var x: [2][3]f32 = [ [0.0; 3]; 2]\n    x[1][1] = 1.5\n"
           "    if x[1][1] != 1.5\n        return 4\n    return 9\n"),
    "3d": ("pub fn main() -> i32\n    var x: [2][2][3]f32 = [ [ [0.0; 3]; 2]; 2]\n    x[1][0][1] = 1.5\n"
           "    if x[1][0][1] != 1.5\n        return 4\n    return 9\n"),
    # The repro, verbatim, plus a read back.
    "bool_2d": "pub fn main() -> i32\n    var x: [2][3]bool = [ [false; 3]; 2]\n    x[1][1] = true\n    return 9\n",
    "bool_3d": ("pub fn main() -> i32\n    var x: [2][2][3]bool = [ [ [false; 3]; 2]; 2]\n    x[1][0][1] = true\n"
                "    if !x[1][0][1]\n        return 4\n    return 9\n"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_rows_exit_right(ritz1_bin, tmp_path, compiler):
    assert_runs(compiler, tmp_path, _rows())
