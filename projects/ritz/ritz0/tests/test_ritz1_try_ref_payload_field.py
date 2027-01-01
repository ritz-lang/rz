"""A field of what a `?` unwraps through a `@S` payload, and a method on it.

`self.at(k)?.inner.get(i)` with `at` returning `Result<@Outer, E>`: ritz1's
monomorphiser did not type a field of a `?`, so `.get` was wanted at every
instance, `Vec<Outer>.get` included, refused "cannot move out of a
reference" (Outer holds a Vec<u8>). Its emitter read a field of a `?` only
when the payload was the struct itself, so `self.at(k)?.inner.n` was
"unhandled EXPR_MEMBER", and `f(..)?.m()` on an `Option<@S>` was "Cannot call
method 'm' on unknown type". z8's `feedback_at(s, i)?.callee(pc, c)` is
that shape.

The same payload held in an untyped `let`, or read through a written `*`, had
no field in ritz1 either: HELD's rows.

Each program's exit code is checked on all three compilers (ritz0 the oracle).
"""

import pytest

import test_ritz1_for_header as for_header
from test_table_rows import assert_runs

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


# ---- the payload in an untyped `let`, or behind a `*` ----------------------

_P = """\
enum E
    A
    B

struct Q
    z: i16
    w: f64

struct P
    x: i32
    y: i32
    e: E
    q: Q
    a: [3]i32

impl P
    fn sum(self: @P) -> i32
        self.x + self.y

    fn bump(self: @&P)
        self.y += 1

fn pick(p: @P, k: i32) -> Result<@P, i32>
    if k == 0
        return Err(3)
    Ok(p)

fn pick_mut(p: @&P, k: i32) -> Result<@&P, i32>
    if k == 0
        return Err(3)
    Ok(p)

fn maybe(p: @P, k: i32) -> Option<@P>
    if k == 0
        return None
    Some(p)

fn byte(b: @&u8) -> Result<@&u8, i32>
    Ok(b)

"""


def _seven(*lines) -> tuple:
    """`g(p, k)` ends with `lines`, which give 7 at k == 1 and `?`'s Err at 0."""
    return (_P + "fn g(p: @&P, k: i32) -> Result<i32, i32>\n    " + "\n    ".join(lines) + """

fn digit(p: @&P, k: i32) -> i32
    match g(p, k)
        Ok(v) => v
        Err(e) => e * 10

fn main() -> i32
    var p: P = P { x: 1, y: 7, e: E.B, q: Q { z: 7, w: 7.0 }, a: [5, 6, 7] }
    digit(@&p, 0) + digit(@&p, 1)
""", 37)


_LET = "let r = pick(p, k)?"
_STAR = "(*(pick(p, k)?))"
_UNWRAPPED = "(*(pick(p, k).unwrap()))"
HELD = {
    "let": _seven(_LET, "Ok(r.y)"),
    "let_deref": _seven(_LET, "Ok((*r).y)"),
    "let_copy": _seven(_LET, "let c: P = *r", "Ok(c.y)"),
    "let_nested": _seven(_LET, "Ok(r.q.z as i32)"),
    "let_float": _seven(_LET, "Ok((r.q.w + 0.0) as i32)"),
    "let_array": _seven(_LET, "Ok(r.a[2])"),
    "let_enum": _seven(_LET, "Ok(if r.e == E.B then 7 else 0)"),
    "let_field_address": _seven(_LET, "let y: @i32 = @r.y", "Ok(*y)"),
    "let_method": _seven(_LET, "Ok(r.sum() - 1)"),
    "let_passed_on": _seven(_LET, "let s = pick(r, 1)?", "Ok(s.y)"),
    "let_of_an_option": _seven("let o: Option<i32> = h(p, k)", "if o.is_none()", "    return Err(3)", "Ok(o.unwrap())"),
    "let_mut_store": _seven("let r = pick_mut(p, k)?", "r.y += 2", "Ok(p.y - 2)"),
    "let_mut_method": _seven("let r = pick_mut(p, k)?", "r.bump()", "Ok(p.y - 1)"),
    "let_mut_byte": _seven(_LET, "var b: [2]u8 = [3, 9]", "let c = byte(@&b[0])?", "*c = 6",
                           "Ok(b[0] as i32 + b[1] as i32 - 8)"),
    "star": _seven(f"Ok({_STAR}.y)"),
    "star_nested": _seven(f"Ok({_STAR}.q.z as i32)"),
    "star_float": _seven(f"Ok(({_STAR}.q.w + 0.0) as i32)"),
    "star_array": _seven(f"Ok({_STAR}.a[2])"),
    "star_enum": _seven(f"Ok(if {_STAR}.e == E.B then 7 else 0)"),
    "star_match": _seven(f"let v: i32 = match {_STAR}.e", "    E.B => 7", "    E.A => 0", "Ok(v)"),
    "star_into_a_let": _seven(f"let q = {_STAR}.q", "Ok(q.z as i32)"),
    "star_method": _seven(f"Ok({_STAR}.sum() - 1)"),
    "star_mut": _seven("Ok((*(pick_mut(p, k)?)).y)"),
    "star_mut_store": _seven("(*(pick_mut(p, k)?)).y += 2", "Ok(p.y - 2)"),
    "star_unwrap": _seven(_LET, f"Ok({_UNWRAPPED}.y)"),
    "star_unwrap_array": _seven(_LET, f"Ok({_UNWRAPPED}.a[2])"),
    "star_unwrap_enum": _seven(_LET, f"Ok(if {_UNWRAPPED}.e == E.B then 7 else 0)"),
    "star_unwrap_store": _seven(_LET, "(*(pick_mut(p, k).unwrap())).y = 9", "Ok(p.y - 2)"),
}
_OPTION = """fn h(p: @P, k: i32) -> Option<i32>
    let r = maybe(p, k)?
    Some(r.y + (*(maybe(p, k)?)).y - 7)

fn g("""
HELD["let_of_an_option"] = (HELD["let_of_an_option"][0].replace("fn g(", _OPTION, 1), 37)


@pytest.mark.integration
def test_a_held_ref_payload_has_its_fields(tmp_path):
    for compiler in COMPILERS:
        work = tmp_path / compiler
        work.mkdir()
        assert_runs(compiler, work, HELD)
