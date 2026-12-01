"""AGAST #5403: `@[a, b]`, the address of an array literal, is accepted.

ritz1 refused `@[x]` with "cannot take address" because the address-of
lowering had no ArrayLit case: it materialised the literal only for a typed
`[N]T` slot.  It now builds an addressable `[N]T` temporary, takes its
address, and a Span parameter gets `{ &literal[0], N }`.

Every row runs on ritz0, ritz1 and ritz1_selfhosted, and answers 0 on success
or the number of the first check that failed.
"""

from pathlib import Path

import pytest

from test_borrow_param_ref_field import _compile, _run

RITZ_ROOT = Path(__file__).resolve().parents[2]
SELFHOSTED_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1_selfhosted"
COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1_selfhosted"]

pytestmark = pytest.mark.integration

ROWS = {
    # The repro: one element, a local `i32`.
    "one": """\
fn first(xs: [i32]) -> i32
    xs[0]

pub fn main() -> i32
    var x: i32 = 7
    if first(@[x]) != 7
        return 1
    0
""",
    # Two elements: a wrong element stride would read the second wrong.
    "two": """\
fn sum2(xs: [i32]) -> i32
    xs[0] + xs[1]

pub fn main() -> i32
    var a: i32 = 3
    var b: i32 = 4
    if sum2(@[a, b]) != 7
        return 1
    0
""",
    # `@&[..]`: the mutable address of a literal.
    "addr_mut": """\
fn first(xs: [i32]) -> i32
    xs[0]

pub fn main() -> i32
    var x: i32 = 9
    if first(@&[x]) != 9
        return 1
    0
""",
}


def _bin(compiler, ritz1_bin):
    return {"ritz0": None, "ritz1_bootstrap": ritz1_bin,
            "ritz1_selfhosted": SELFHOSTED_BIN}[compiler]


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(ROWS))
def test_array_lit_address(compiler, name, ritz1_bin, tmp_path):
    # `_run` names the link the bootstrap makes for both ritz1 builds: the
    # selfhosted one emits the same `main` and takes the same start object.
    link_as = "ritz1_bootstrap" if compiler != "ritz0" else "ritz0"
    got = _run(link_as, _bin(compiler, ritz1_bin), tmp_path, name, ROWS[name])
    assert got == 0, f"{compiler} {name}: exit {got}"
