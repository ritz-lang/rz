"""`?` over a LOCAL's Result, in ritz1.

`let listed = make()` then `let bytes = listed?` left `bytes` untyped in
ritz1: try_operand_carrier (emitter_decl.ritz) typed a call's, a method's and
a field's Result, but not a local's, so `bytes.len()` was "Cannot call method
'len' on unknown type" and a struct Ok payload was stored as an i64 (invalid
IR). Found in ritzlib/netif.ritz, which closes its socket before it
propagates the ioctl's error.

Each program's exit code is checked on all three compilers (ritz0 the oracle).
"""

import pytest

import test_ritz1_for_header as for_header

pytestmark = pytest.mark.batched

compile_with = for_header.compile_with
run_with = for_header.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1_selfhosted"]

PROGRAMS = {
    # The repro: a Vec Ok payload through a local, its method called after.
    "vec_payload": (
        """\
import ritzlib.gvec
enum E
    Bad
fn make() -> Result<Vec<u8>, E>
    var v: Vec<u8> = vec_new<u8>()
    if not v.push(1) or not v.push(2)
        return Err(E.Bad)
    Ok(v)
fn count() -> Result<i64, E>
    let listed = make()
    let bytes = listed?
    Ok(bytes.len())
pub fn main() -> i32
    match count()
        Ok(n) => n as i32
        Err(_) => 100
""",
        2,
    ),
    # A plain struct payload, and the Err short-circuit through the local.
    "struct_payload_and_err": (
        """\
struct P
    a: i32
    b: i32
fn mk(n: i32) -> Result<P, i32>
    if n == 0
        return Err(9)
    Ok(P { a: n, b: n * 2 })
fn sum(n: i32) -> Result<i32, i32>
    let got = mk(n)
    let p = got?
    Ok(p.a + p.b)
pub fn main() -> i32
    let ok = match sum(5)
        Ok(v) => v
        Err(_) => 100
    let bad = match sum(0)
        Ok(_) => 100
        Err(e) => e
    ok + bad
""",
        24,
    ),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_try_over_a_local_result(run_with, name, compiler):
    program, expected = PROGRAMS[name]
    assert run_with(compiler, name, program) == expected
