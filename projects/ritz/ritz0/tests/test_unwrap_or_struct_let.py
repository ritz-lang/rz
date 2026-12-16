"""AGAST #6532: `let x = r.unwrap_or(d)` over a struct payload is that struct.

ritz1 typed `let x = r.unwrap()` as the payload `S` but left
`let x = r.unwrap_or(d)` untyped, so a use Sema checks on `x` (an argument of
another struct, a write through the `let`) was accepted, where ritz0 and the
`unwrap()` form refuse it.  The runtime rows are in
ritz0/test/test_unwrap_or_struct_payload.ritz.
"""

import re

import pytest

from test_ref_into_value import COMPILERS, _compile

pytestmark = pytest.mark.integration

SOURCE = """\
struct Point
    x: i64
    y: i64

struct Other
    z: i64

fn take_other(o: Other) -> i64
    o.z

fn point_of(ok: bool) -> Result<Point, i32>
    if ok then Ok(Point {{ x: 1, y: 2 }}) else Err(1)

fn maybe_point(some: bool) -> Option<Point>
    if some then Some(Point {{ x: 1, y: 2 }}) else None

fn main() -> i32
    let p = {init}
    {use}
    0
"""

INITS = {
    "result": "point_of(true).unwrap_or(Point {{ x: 0, y: 0 }})",
    "option": "maybe_point(true).unwrap_or(Point {{ x: 0, y: 0 }})",
}

USES = {
    "argument_of_another_struct": (
        "take_other(p)",
        "parameter `o` is declared `Other` but its argument is a `Point`",
    ),
    "write_through_let": (
        "p.x = 3",
        "cannot assign through `let` binding `p`; declare it `var`",
    ),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("init", INITS)
@pytest.mark.parametrize("use", USES)
def test_unwrap_or_let_is_the_payload_struct(request, tmp_path, compiler, init, use):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    src = SOURCE.format(init=INITS[init].format(), use=USES[use][0])
    comp, ll, _ = _compile(compiler, tmp_path, f"{init}_{use}", src)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0 and not ll.exists(), f"{compiler} accepted it:\n{out}"
    assert re.search(re.escape(USES[use][1]), out), f"{compiler}:\n{out}"
