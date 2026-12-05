"""ritz1 passes `v[lo..hi]` to a generic fn's `[T]` parameter as a view.

THE DEFECT

A Vec slice argument takes its parameter's slot type (AGAST #2877): into a
`[u8]` it is a view of the Vec, `Span$u8 { v.data + lo, hi - lo }`. The
monomorphiser's slice_callee (ritz1/src/monomorph.ritz) gave slots only to a
non-generic callee, so into `fn fill<T>(xs: [u8], t: T)` the argument fell
back to `v.slice(lo, hi)`, a copy: writes through `xs` never reached `v`,
and a move-only element (`Vec<Image>`) failed to compile in Vec.slice with
"cannot move out of a reference". A param whose type names a type parameter
(`ys: [T]`) still takes no slot until the call names T.

ritz0 made the view, but its monomorphiser wanted `Vec<T>.slice` for every
Vec slice, so a move-only T failed the same move check even in a Span slot.
It no longer instantiates the copy for a move-only T: there is none to make.

Oracle: ritz0 builds and runs every program with the same exit code.
"""

import pytest

from test_ritz1_builtin_struct_shadow import _run_pkg

WRITES_REACH_THE_VEC = """
import ritzlib.gvec { Vec, vec_new }

fn fill<T>(xs: [u8], t: T)
    for i in 0..xs.len
        xs[i] = 7

pub fn main(args: Span<StrView>) -> i32
    var v: Vec<u8> = vec_new<u8>()
    v.push(1)
    v.push(2)
    v.push(3)
    fill(v[1..3], 0)
    (v[0] + v[1] + v[2]) as i32
"""

MOVE_ONLY_ELEMENTS = """
import ritzlib.gvec { Vec, vec_new }
import ritzlib.string { String, string_from }

struct Named
    name: String

fn total<T>(xs: [Named], t: T) -> i64
    var n: i64 = 0
    for i in 0..xs.len
        n += xs[i].name.len()
    n

pub fn main(args: Span<StrView>) -> i32
    var v: Vec<Named> = vec_new<Named>()
    v.push(Named { name: string_from("abc") })
    v.push(Named { name: string_from("de") })
    total(v[0..v.len()], 1) as i32
"""

CASES = {
    "move_only_elements": (MOVE_ONLY_ELEMENTS, 5),
    "writes_reach_the_vec": (WRITES_REACH_THE_VEC, 15),
}


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(CASES))
def test_ritz0_oracle(tmp_path, name):
    """The reference answer. If this changes, the oracle moved, not ritz1."""
    program, want = CASES[name]
    assert _run_pkg("ritz0", tmp_path, name, program) == want


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(CASES))
def test_ritz1_generic_call_span_arg(ritz1_bin, tmp_path, name):
    """ritz1 copied a Vec slice passed to a generic fn's concrete `[T]` param."""
    program, want = CASES[name]
    assert _run_pkg("ritz1_bootstrap", tmp_path, name, program) == want
