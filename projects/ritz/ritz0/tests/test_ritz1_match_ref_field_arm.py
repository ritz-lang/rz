"""ritz1 types a match whose arms read a struct field through a reference.

THE DEFECT

`match k` with arms `K.X => p.x` where `p: @Pair` and `x` is a struct
emitted `phi i64 [%C ...]`, which clang rejected. member_field_arm_type
(ritz1/src/emitter_match.ritz) gave the merge phi the field's struct type
only when `p` was a struct local; a `@Pair` or `@&Pair` parameter is a
reference local, and `t.pair.x` is a chain, so the phi fell back to i64. A theme's
`fn surface(self: @Theme, role: Surface) -> Color` is this shape.

Oracle: ritz0 builds and runs every program with the same exit code.
"""

import pytest

from test_ritz1_builtin_struct_shadow import _run

PRELUDE = """
struct C
    r: u8
    a: u8

struct Pair
    x: C
    y: C

enum K
    X
    Y
"""

THROUGH_REF = PRELUDE + """
fn pick(p: @Pair, k: K) -> C
    match k
        K.X => p.x
        K.Y => p.y

pub fn main(args: Span<StrView>) -> i32
    let p: Pair = Pair { x: C { r: 1, a: 2 }, y: C { r: 3, a: 4 } }
    let c: C = pick(@p, K.Y)
    (c.r + c.a) as i32
"""

THROUGH_MUT_REF = PRELUDE + """
fn pick(p: @&Pair, k: K) -> C
    match k
        K.X => p.x
        K.Y => p.y

pub fn main(args: Span<StrView>) -> i32
    var p: Pair = Pair { x: C { r: 5, a: 6 }, y: C { r: 3, a: 4 } }
    let c: C = pick(@&p, K.X)
    (c.r + c.a) as i32
"""

DOWN_A_CHAIN = PRELUDE + """
struct Theme
    pair: Pair
    n: i64

fn pick(t: @Theme, k: K) -> C
    match k
        K.X => t.pair.x
        K.Y => t.pair.y

pub fn main(args: Span<StrView>) -> i32
    let t: Theme = Theme { pair: Pair { x: C { r: 1, a: 2 }, y: C { r: 8, a: 9 } }, n: 0 }
    let c: C = pick(@t, K.Y)
    (c.r + c.a) as i32
"""

CASES = {
    "down_a_chain": (DOWN_A_CHAIN, 17),
    "through_ref": (THROUGH_REF, 7),
    "through_mut_ref": (THROUGH_MUT_REF, 11),
}


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(CASES))
def test_ritz0_oracle(tmp_path, name):
    """The reference answer. If this changes, the oracle moved, not ritz1."""
    program, want = CASES[name]
    assert _run("ritz0", tmp_path, name, program) == want


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(CASES))
def test_ritz1_match_ref_field_arm(ritz1_bin, tmp_path, name):
    """ritz1 typed the merge phi i64 over a field read through a reference."""
    program, want = CASES[name]
    assert _run("ritz1_bootstrap", tmp_path, name, program) == want
