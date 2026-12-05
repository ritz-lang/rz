"""A fn value bound from an enum payload is called with its own signature.

THE DEFECT

`Op.Paint(f) => f(out, 5)`, `Paint` carrying a `fn(@&Buf, i64)`:

* ritz1 bound `f` as an untyped i64 local (ritz1/src/emitter_match.ritz,
  the payload bind), so the call was `call i64 %f(i64 %out, i64 5)` over a
  `ptr` argument, which clang rejected.  The bind now takes the variant
  field's fn signature, as a fn-typed param or let does (AGAST #1671).
* ritz0 called a procedure through a fn value without recording it as one
  (emitter/calls.py, _emit_indirect_call), so a statement match with that
  call in one arm and `pass` in another merged a void call into its phi and
  crashed with an AssertionError.

Oracle: ritz0 builds and runs every program with the same exit code.
"""

import pytest

from test_ritz1_builtin_struct_shadow import _run

PRELUDE = """
struct Buf
    n: i64

fn bump(b: @&Buf, by: i64)
    b.n += by
"""

ONE_PAYLOAD = PRELUDE + """
type Painter = fn(@&Buf, i64)

enum Op
    Paint(Painter)
    Skip

fn run(op: Op, out: @&Buf)
    match op
        Op.Paint(f) =>
            f(out, 5)
        Op.Skip => pass

pub fn main(args: Span<StrView>) -> i32
    var b: Buf = Buf { n: 1 }
    run(Op.Paint(bump), @&b)
    run(Op.Skip, @&b)
    b.n as i32
"""

TWO_PAYLOADS = PRELUDE + """
enum Op
    Paint(fn(@&Buf, i64), i64)
    Skip

fn run(op: Op, out: @&Buf)
    match op
        Op.Paint(f, by) =>
            f(out, by)
        Op.Skip => pass

pub fn main(args: Span<StrView>) -> i32
    var b: Buf = Buf { n: 1 }
    run(Op.Paint(bump, 9), @&b)
    b.n as i32
"""

FN_LOCAL_BESIDE_PASS = PRELUDE + """
enum K
    A
    B

fn run(k: K, out: @&Buf)
    let f: fn(@&Buf, i64) = bump
    match k
        K.A =>
            f(out, 3)
        K.B => pass

pub fn main(args: Span<StrView>) -> i32
    var b: Buf = Buf { n: 1 }
    run(K.A, @&b)
    run(K.B, @&b)
    b.n as i32
"""

CASES = {
    "fn_local_beside_pass": (FN_LOCAL_BESIDE_PASS, 4),
    "one_payload": (ONE_PAYLOAD, 6),
    "two_payloads": (TWO_PAYLOADS, 10),
}


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(CASES))
def test_ritz0_fn_payload_call(tmp_path, name):
    """ritz0 crashed on a procedure called through a fn value beside `pass`."""
    program, want = CASES[name]
    assert _run("ritz0", tmp_path, name, program) == want


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(CASES))
def test_ritz1_fn_payload_call(ritz1_bin, tmp_path, name):
    """ritz1 called a fn-typed payload binding as i64(i64, ...)."""
    program, want = CASES[name]
    assert _run("ritz1_bootstrap", tmp_path, name, program) == want
