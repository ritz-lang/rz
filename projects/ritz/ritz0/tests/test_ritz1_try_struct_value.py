"""`?` whose Ok payload is a struct, used as a place and as an `if` arm.

`make(n)?.b` reads a field of the payload: ritz1 had no member access on a
`?` and refused it "unhandled EXPR_MEMBER". `if c then make(1)? else make(2)?`
joins two struct payloads: ritz1 joined them in an `i64` phi, which clang
refused. Both are coreutils' (`stat(path)?.st_dev` in df,
`if follow then stat(name)? else lstat(name)?` in stat).

Each program's exit code is checked on all three compilers (ritz0 the oracle).
"""

import pytest

import test_ritz1_for_header as for_header

pytestmark = pytest.mark.batched

compile_with = for_header.compile_with
run_with = for_header.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

MAKE = """\
struct P
    a: i64
    b: i64
fn make(n: i64) -> Result<P, i64>
    if n < 0
        return Err(n)
    Ok(P { a: n, b: n + 10 })
"""

PROGRAMS = {
    # A field of the payload: 3 + 10.
    "field_of_try": (
        MAKE
        + """fn field(n: i64) -> Result<i64, i64>
    let b: i64 = make(n)?.b
    Ok(b)
pub fn main() -> i32
    match field(3)
        Ok(b) => b as i32
        Err(_) => 100
""",
        13,
    ),
    # The Err of `make(-4)?.b` is returned before the field is read.
    "field_of_try_err": (
        MAKE
        + """fn field(n: i64) -> Result<i64, i64>
    let b: i64 = make(n)?.b
    Ok(b + 1000)
pub fn main() -> i32
    match field(-4)
        Ok(_) => 100
        Err(e) => (0 - e) as i32
""",
        4,
    ),
    # Two struct `?` arms of an `if` join as the struct: (1 + 10) + (2 + 10).
    "if_of_tries": (
        MAKE
        + """fn pick(flag: bool) -> Result<P, i64>
    let p: P = if flag then make(1)? else make(2)?
    Ok(p)
pub fn main() -> i32
    match pick(true)
        Ok(x) =>
            match pick(false)
                Ok(y) => (x.b + y.b) as i32
                Err(_) => 101
        Err(_) => 100
""",
        23,
    ),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_try_of_a_struct_payload(run_with, name, compiler):
    program, expected = PROGRAMS[name]
    assert run_with(compiler, name, program) == expected
