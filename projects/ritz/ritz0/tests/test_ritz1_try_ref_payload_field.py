"""A field of what a `?` unwraps through a `@S` payload, and a method on it.

`self.at(k)?.inner.get(i)` with `at` returning `Result<@Outer, E>`: ritz1's
monomorphiser did not type a field of a `?`, so `.get` was wanted at every
instance, `Vec<Outer>.get` included, refused "cannot move out of a
reference" (Outer holds a Vec<u8>). Its emitter read a field of a `?` only
when the payload was the struct itself, so `self.at(k)?.inner.n` was
"unhandled EXPR_MEMBER", and `f(..)?.m()` on an `Option<@S>` was "Cannot call
method 'm' on unknown type". z8's `feedback_at(s, i)?.callee(pc, c)` is
that shape.

Each program's exit code is checked on all three compilers (ritz0 the oracle).
"""

import pytest

import test_ritz1_for_header as for_header

pytestmark = pytest.mark.batched

compile_with = for_header.compile_with
run_with = for_header.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

STORE = """\
import ritzlib.gvec { Vec, vec_new }

struct Inner
    n: i64

impl Inner
    fn get(self: @Inner, i: i64) -> Option<i64>
        if i < self.n then Some(i * 2) else None

struct Outer
    inner: Inner
    label: Vec<u8>

struct Store
    objs: Vec<Outer>

impl Store
    fn at(self: @Store, k: i64) -> Result<@Outer, i64>
        if k >= self.objs.len
            return Err(k)
        Ok(@self.objs[k])

    fn probe(self: @Store, k: i64, i: i64) -> Result<i64, i64>
        match self.at(k)?.inner.get(i)
            Some(v) => Ok(v)
            None => Ok(50)

    fn count(self: @Store, k: i64) -> Result<i64, i64>
        Ok(self.at(k)?.inner.n)

trait Sized2
    fn size(self: @Self) -> i64

impl Sized2 for Store
    fn size(self: @Store) -> i64
        self.objs.len

# A free fn, and a generic one, handing out a `@Inner` in an Option.
fn inner_at(s: @Store, k: i64) -> Option<@Inner>
    if k >= s.objs.len
        return None
    Some(@s.objs[k].inner)

fn inner_at_g<S: Sized2>(z: @S, s: @Store, k: i64) -> Option<@Inner>
    if k >= z.size()
        return None
    Some(@s.objs[k].inner)

fn free_probe(s: @Store, k: i64, i: i64) -> Option<i64>
    inner_at(s, k)?.get(i)

fn generic_probe(s: @Store, k: i64, i: i64) -> Option<i64>
    inner_at_g(s, s, k)?.get(i)

fn store() -> Store
    var s: Store = Store { objs: vec_new<Outer>() }
    s.objs.push(Outer { inner: Inner { n: 5 }, label: vec_new<u8>() })
    s.objs.push(Outer { inner: Inner { n: 9 }, label: vec_new<u8>() })
    s
"""

PROGRAMS = {
    # Inner.get on the second Outer: 3 * 2.
    "method_on_field": (
        STORE
        + """pub fn main() -> i32
    let s: Store = store()
    match s.probe(1, 3)
        Ok(v) => v as i32
        Err(_) => 100
""",
        6,
    ),
    # Inner.get's None: 7 is not below the first Outer's 5.
    "method_on_field_none": (
        STORE
        + """pub fn main() -> i32
    let s: Store = store()
    match s.probe(0, 7)
        Ok(v) => v as i32
        Err(_) => 100
""",
        50,
    ),
    # The Err of `self.at(4)?` is returned before the field is read.
    "method_on_field_err": (
        STORE
        + """pub fn main() -> i32
    let s: Store = store()
    match s.probe(4, 0)
        Ok(_) => 100
        Err(k) => k as i32
""",
        4,
    ),
    # A field read through the payload's address: the second Outer's 9.
    "field_read": (
        STORE
        + """pub fn main() -> i32
    let s: Store = store()
    match s.count(1)
        Ok(n) => n as i32
        Err(_) => 100
""",
        9,
    ),
    # A method straight on `inner_at(..)?`, an Option<@Inner> from a free fn:
    # 4 * 2.
    "method_on_free_fn_try": (
        STORE
        + """pub fn main() -> i32
    let s: Store = store()
    free_probe(@s, 1, 4).unwrap_or(100) as i32
""",
        8,
    ),
    # Its None is returned before the method runs.
    "method_on_free_fn_try_none": (
        STORE
        + """pub fn main() -> i32
    let s: Store = store()
    free_probe(@s, 3, 0).unwrap_or(77) as i32
""",
        77,
    ),
    # The same through a generic free fn: 2 * 2.
    "method_on_generic_fn_try": (
        STORE
        + """pub fn main() -> i32
    let s: Store = store()
    generic_probe(@s, 0, 2).unwrap_or(100) as i32
""",
        4,
    ),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_field_of_a_try_through_a_ref_payload(run_with, name, compiler):
    program, expected = PROGRAMS[name]
    assert run_with(compiler, name, program) == expected
