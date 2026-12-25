"""A reference to a `name:& T` parameter stored in a field, and what a by-value
field copies (AGAST #1302, #2250, #2279, #2337).

    fn mk(c:& C) -> R
        var r: R = R {}
        r.ch = @&c

`c` is an alias of the caller's place, so it has type `C` all through the body and
a `C` never fits a reference field (LANGUAGE_SPEC §13.4, LARB ruling R1). The
reference is written, `@&c` for an `@&T` or `:&` field and `@c` for a `*T` one, and
gives the caller's address. The move checker agrees: that isn't a move out of the
parameter, so a Drop type can be stored this way. A by-value field copies. A bare
`c` in a reference field is refused, as test_value_into_ref.py has it at each slot.

The ticket's other error was a tempest source bug: lib/document.ritz dereferenced
`vec_get`'s result, which is a `T` now. `./rz build tempest` still fails on other
tickets (#2221, #1858, #2222), so that file is compiled on its own here.

Every program returns 3 on success, and writes through the stored reference
after it was stored, so a pointer to a temporary copy can't pass.

ritz1 binds `n:& i32` as an `i32` local whose slot is the caller's pointer, and
leaves `c:& C` a local that reads as the pointer, so #2250 and #2279 hold it to
ritz0 on every by-value path: stores into a field or an element, `return`, a tail,
`let`/`var` with or without a type, a by-value argument and an array-literal
element. A whole `a:& [N]T` copies into a field or a local. A move-only referent
is rejected at each. RITZ1_GAPS lists what's still open.

`@x` doesn't fit a `:&` param (#2339), so one is only ever given `@&x` here.

The matrices are table rows (test_table_rows.py, AGAST #4141), each under the
id its parametrised test had less `test_` and the compiler
(`slot_holds_what_it_is_given[stmt_array]`, `an_i64_into_a_pointer_to_pointer_slot_is_refused[let-bare]`).
`test_every_row[<compiler>-<chunk>]` checks the ritz0/ritz1 rows (PAIR_ROWS)
with this file's build, `test_every_refusal[<compiler>]` the located refusals
on all three (REFUSAL_ROWS), and a failure names each row that failed; a
RITZ1_GAPS entry is a strict xfail on ritz1, as it was.
test_by_value_slot_of_another_type_is_refused compiles and links each row on
its own, as before.  A refusal must leave no main.ll (`_no_ll`).

`_compile`, `_run`, `_batch_compile` and RITZ_ROOT are imported by a few dozen
other modules: keep them.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import batching

import fast_link

from array_rules import ELEMENT_MISMATCH
from index_rules import needs_index
from let_rules import (another_struct, another_struct_argument, another_struct_assign,
                       another_struct_field, another_struct_return)
from ref_rules import REF_INTO_VALUE, REF_TO_OTHER_TYPE, VALUE_INTO_SHARED_REF
from ritz0_inproc import run_ritz0
import test_ref_into_value as ref_into_value
from test_ref_into_value import COMPILERS

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"

TYPES = """\
struct C
    x: i32
    y: i64

struct R
    n: i32
    ch:& C

struct P
    ch: *C

struct A
    ch: @&C
"""

MAIN_R = """\
pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    var r: R = mk(@&c)
    r.ch.x = r.ch.x + 2
    return c.x
"""

STORES = {
    "assign": TYPES + """
fn mk(c:& C) -> R
    var r: R = R {}
    r.ch = @&c
    return r
""" + MAIN_R,
    "assign_ptr_field": TYPES + """
fn mk(c:& C) -> P
    var p: P = P {}
    p.ch = @c
    return p

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    var p: P = mk(@&c)
    p.ch.x = p.ch.x + 2
    return c.x
""",
    "assign_at_amp_field": TYPES + """
fn mk(c:& C) -> A
    var a: A = A {}
    a.ch = @&c
    return a

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    var a: A = mk(@&c)
    a.ch.x = a.ch.x + 2
    return c.x
""",
    "assign_through_pointer": TYPES + """
fn fill(r: *R, c:& C)
    r.ch = @&c

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    var r: R = R {}
    fill(@r, @&c)
    r.ch.x = r.ch.x + 2
    return c.x
""",
    "literal": TYPES + """
fn mk(c:& C) -> R
    return R { n: 1, ch: @&c }
""" + MAIN_R,
    "literal_ptr_field": TYPES + """
fn mk(c:& C) -> P
    return P { ch: @c }

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    var p: P = mk(@&c)
    p.ch.x = p.ch.x + 2
    return c.x
""",
    # A generic struct's field type comes from its arguments.
    "literal_generic_struct": """\
struct C
    x: i32

struct G<T>
    p: *T

fn mk(c:& C) -> G<C>
    return G<C> { p: @c }

pub fn main() -> i32
    var c: C = C { x: 1 }
    var g: G<C> = mk(@&c)
    g.p.x = g.p.x + 2
    return c.x
""",
    # The referent is an integer, and `@n` is the caller's address of it.
    "assign_primitive": """\
struct Q
    p: *i32

fn mk(n:& i32) -> Q
    var q: Q
    q.p = @n
    return q

pub fn main() -> i32
    var n: i32 = 1
    var q: Q = mk(@&n)
    *q.p = 3
    return n
""",
    "literal_primitive": """\
struct Q
    p: *i32

fn mk(n:& i32) -> Q
    return Q { p: @n }

pub fn main() -> i32
    var n: i32 = 1
    var q: Q = mk(@&n)
    *q.p = 3
    return n
""",
}

# The other ways to reach a `*T` field of a primitive.
PRIMITIVE = """\
struct Q
    p: *i32

struct O
    q: Q

struct QA
    a: [2]Q

struct G<T>
    p: *T

struct RI
    p:& i32

struct AI
    p: @&i32
"""

MAIN_FILL_Q = """
pub fn main() -> i32
    var n: i32 = 1
    var q: Q
    fill(@q, @&n)
    *q.p = 3
    return n
"""

STORES.update({
    "nested_primitive": PRIMITIVE + """
fn mk(n:& i32) -> O
    var o: O = O {}
    o.q.p = @n
    return o

pub fn main() -> i32
    var n: i32 = 1
    var o: O = mk(@&n)
    *o.q.p = 3
    return n
""",
    "nested_literal_primitive": PRIMITIVE + """
fn mk(n:& i32) -> O
    var o: O = O {}
    o.q = Q { p: @n }
    return o

pub fn main() -> i32
    var n: i32 = 1
    var o: O = mk(@&n)
    *o.q.p = 3
    return n
""",
    "through_pointer_primitive": PRIMITIVE + """
fn fill(q: *Q, n:& i32)
    q.p = @n
""" + MAIN_FILL_Q,
    "through_explicit_deref_primitive": PRIMITIVE + """
fn fill(q: *Q, n:& i32)
    (*q).p = @n
""" + MAIN_FILL_Q,
    "through_borrow_primitive": PRIMITIVE + """
fn fill(q:& Q, n:& i32)
    q.p = @n
""" + MAIN_FILL_Q.replace("fill(@q", "fill(@&q"),
    "array_element_field_primitive": PRIMITIVE + """
fn fill(a: *QA, n:& i32)
    a.a[1].p = @n

pub fn main() -> i32
    var n: i32 = 1
    var a: QA = QA {}
    fill(@a, @&n)
    *a.a[1].p = 3
    return n
""",
    "local_array_element_field_primitive": PRIMITIVE + """
fn run(n:& i32)
    var a: [2]Q = [Q {}; 2]
    a[1].p = @n
    *a[1].p = 3

pub fn main() -> i32
    var n: i32 = 1
    run(@&n)
    return n
""",
    "global_field_primitive": PRIMITIVE + """
var GQ: Q

fn fill(n:& i32)
    GQ.p = @n

pub fn main() -> i32
    var n: i32 = 1
    fill(@&n)
    *GQ.p = 3
    return n
""",
    # A `:&` or `@&` field of a primitive lowers to a `*T` field.
    "borrow_field_primitive": PRIMITIVE + """
fn mk(n:& i32) -> RI
    var r: RI = RI {}
    r.p = @&n
    return r

pub fn main() -> i32
    var n: i32 = 1
    var r: RI = mk(@&n)
    *r.p = 3
    return n
""",
    "borrow_field_literal_primitive": PRIMITIVE + """
fn mk(n:& i32) -> RI
    return RI { p: @&n }

pub fn main() -> i32
    var n: i32 = 1
    var r: RI = mk(@&n)
    *r.p = 3
    return n
""",
    "at_amp_field_primitive": PRIMITIVE + """
fn mk(n:& i32) -> AI
    var a: AI = AI {}
    a.p = @&n
    return a

pub fn main() -> i32
    var n: i32 = 1
    var a: AI = mk(@&n)
    *a.p = 3
    return n
""",
    # A generic field's pointee comes from its arguments.
    "generic_struct_primitive": PRIMITIVE + """
fn mk(n:& i32) -> G<i32>
    return G<i32> { p: @n }

pub fn main() -> i32
    var n: i32 = 1
    var g: G<i32> = mk(@&n)
    *g.p = 3
    return n
""",
    "generic_fn_primitive": PRIMITIVE + """
fn mk<T>(n:& T) -> G<T>
    return G<T> { p: @n }

pub fn main() -> i32
    var n: i32 = 1
    var g: G<i32> = mk<i32>(@&n)
    *g.p = 3
    return n
""",
    # Each width takes the same path. Sign doesn't matter here: `*i32` and
    # `u32` are the same LLVM pointee.
    "width_u8": """\
struct Q
    p: *u8

fn mk(n:& u8) -> Q
    var q: Q
    q.p = @n
    return q

pub fn main() -> i32
    var n: u8 = 1
    var q: Q = mk(@&n)
    *q.p = 3
    return n as i32
""",
    "width_i16": """\
struct Q
    p: *i16

fn mk(n:& i16) -> Q
    return Q { p: @n }

pub fn main() -> i32
    var n: i16 = 1
    var q: Q = mk(@&n)
    *q.p = 3
    return n as i32
""",
    "width_i64": """\
struct Q
    p: *i64

fn mk(n:& i64) -> Q
    return Q { p: @n }

pub fn main() -> i32
    var n: i64 = 1
    var q: Q = mk(@&n)
    *q.p = 3
    return n as i32
""",
    # Another sign is another type: `as` says so.
    "sign_cast": """\
struct Q
    p: *i32

fn mk(n:& u32) -> Q
    return Q { p: @n as *i32 }

pub fn main() -> i32
    var n: u32 = 1
    var q: Q = mk(@&n)
    *q.p = 3
    return n as i32
""",
    # A method binds its params on a path of its own.
    "method_param_primitive": PRIMITIVE + """
impl O
    fn keep(self: @O, n:& i32) -> Q
        return Q { p: @n }

pub fn main() -> i32
    var o: O = O {}
    var n: i32 = 1
    var q: Q = o.keep(@&n)
    *q.p = 3
    return n
""",
    # `@n` of a float or of `self` is the pointer ritz1 already holds.
    "float_pointer_field": """\
struct Q
    p: *f64

fn mk(n:& f64) -> Q
    var q: Q
    q.p = @n
    return q

pub fn main() -> i32
    var n: f64 = 1.0
    var q: Q = mk(@&n)
    *q.p = 3.0
    return n as i32
""",
    "self_pointer_field": TYPES + """
impl C
    fn keep(self:& C) -> P
        return P { ch: @self }

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    var p: P = c.keep()
    p.ch.x = 3
    return c.x
""",
})

# A large literal is built in place, on a path of its own. ritz0 only:
# clang lowers ritz1's copy of it to a `memset` call, and -nostdlib has none.
LARGE_LITERAL = """\
struct C
    x: i32

struct L
    ch:& C
    pad: [8192]u8

fn fill(l: *L, c:& C)
    *l = L { ch: @&c, pad: [0; 8192] }

pub fn main() -> i32
    var c: C = C { x: 1 }
    var l: L = L {}
    fill(@l, @&c)
    l.ch.x = l.ch.x + 2
    return c.x
"""

# Each slot holds what it's given: a value of its own type, as it is.
CONTROLS = {
    # `c` has type `*C`: that pointer is what the field holds, not the address
    # of the caller's pointer variable.
    "referent_is_a_pointer": TYPES + """
fn mk(c:& *C) -> P
    var p: P = P {}
    p.ch = c
    return p

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    var q: *C = @c
    var p: P = mk(@&q)
    p.ch.x = p.ch.x + 2
    return c.x
""",
    # The same with an integer pointee, a pointer being as wide as an `i64`.
    "referent_is_a_pointer_of_the_same_width": """\
struct Q
    p: *i64

fn mk(n:& *i64) -> Q
    var q: Q
    q.p = n
    return q

pub fn main() -> i32
    var n: i64 = 1
    var m: *i64 = @n
    var q: Q = mk(@&m)
    *q.p = 3
    return n as i32
""",
    # Locals are reused from one function to the next: `@m` is `m`'s own address,
    # not what `m` holds, whatever the last function's `n` was.
    "plain_param_after_a_borrow": """\
struct Q
    p: *i32

fn peek(n:& i32) -> i32
    return n

fn mk(m: i32) -> i32
    var q: Q
    q.p = @m
    return *q.p

pub fn main() -> i32
    var n: i32 = 3
    return mk(peek(@&n))
""",
    # A by-value field copies: the write lands in the copy.
    "by_value_field_copies": TYPES + """
struct V
    c: C

fn mk(c:& C) -> V
    var v: V = V {}
    v.c = c
    return v

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var v: V = mk(@&c)
    v.c.x = 9
    return c.x
""",
    "by_value_literal_copies": TYPES + """
struct V
    c: C

fn mk(c:& C) -> V
    return V { c: c }

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var v: V = mk(@&c)
    v.c.x = 9
    return c.x
""",
    # An integer field reads the referent, by either route.
    "integer_field_copies": """\
struct I
    n: i32

fn mk(n:& i32) -> I
    var v: I = I {}
    v.n = n
    return v

pub fn main() -> i32
    var n: i32 = 3
    var v: I = mk(@&n)
    v.n = 9
    return n
""",
    "integer_literal_copies": """\
struct I
    n: i32

fn mk(n:& i32) -> I
    return I { n: n }

pub fn main() -> i32
    var n: i32 = 3
    var v: I = mk(@&n)
    v.n = 9
    return n
""",
    "generic_integer_field_copies": """\
struct GV<T>
    v: T

fn mk(n:& i32) -> GV<i32>
    return GV<i32> { v: n }

pub fn main() -> i32
    var n: i32 = 3
    var g: GV<i32> = mk(@&n)
    g.v = 9
    return n
""",
}

# Every by-value slot takes a copy of the referent. Each program
# changes the original afterwards, or the copy, and then reads the other, so a
# stored pointer can't pass.
LARGE = """\
struct B
    x: i32
    pad: [64]i64

"""

ENUM = """\
enum E
    Nope
    Full(i32)

"""

ARRAY_H = """\
struct H
    a: [2]i32

"""

DROP_COUNT = """\
var DROPS: i32 = 0

struct Counted
    h: i32

impl Drop for Counted
    fn drop(self: @&Counted)
        DROPS = DROPS + 1

"""

# A move-only enum matched through a `:&` param: 2 from the payload, plus 1
# drop of `s` when g returns.  The match moving or dropping it makes that 4.
LENT_SLOT = """\
enum Slot
    Full(Counted)
    Empty

"""

LENT_SLOT_MAIN = """
fn g() -> i32
    var s: Slot = Slot.Full(Counted { h: 2 })
    return f(@&s)

pub fn main() -> i32
    let h: i32 = g()
    return h + DROPS
"""

BY_VALUE = TYPES + """
struct V
    c: C

struct O
    v: V

struct VA
    a: [2]C

struct GV<T>
    v: T

enum E
    A
    B(i32)

struct HE
    e: E
"""

MAIN_V = """
pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var v: V = mk(@&c)
    c.x = 9
    return v.c.x
"""

MAIN_O = """
pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var o: O = mk(@&c)
    c.x = 9
    return o.v.c.x
"""

MAIN_FILL_V = """
pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var v: V = V {}
    fill(@v, @&c)
    c.x = 9
    return v.c.x
"""

MAIN_E = """
pub fn main() -> i32
    var e: E = E.B(3)
    var h: HE = mk(@&e)
    e = E.A
    match h.e
        E.B(n) => return n
        E.A => return 0
"""

CONTROLS.update({
    "by_value_field_reads_the_copy": BY_VALUE + """
fn mk(c:& C) -> V
    var v: V = V {}
    v.c = c
    return v
""" + MAIN_V,
    "by_value_literal_reads_the_copy": BY_VALUE + """
fn mk(c:& C) -> V
    return V { c: c }
""" + MAIN_V,
    "by_value_nested": BY_VALUE + """
fn mk(c:& C) -> O
    var o: O = O {}
    o.v.c = c
    return o
""" + MAIN_O,
    "by_value_nested_literal": BY_VALUE + """
fn mk(c:& C) -> O
    var o: O = O {}
    o.v = V { c: c }
    return o
""" + MAIN_O,
    "by_value_through_pointer": BY_VALUE + """
fn fill(v: *V, c:& C)
    v.c = c
""" + MAIN_FILL_V,
    "by_value_through_borrow": BY_VALUE + """
fn fill(v:& V, c:& C)
    v.c = c
""" + MAIN_FILL_V.replace("fill(@v", "fill(@&v"),
    "by_value_global_field": BY_VALUE + """
var GV0: V

fn fill(c:& C)
    GV0.c = c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    fill(@&c)
    c.x = 9
    return GV0.c.x
""",
    "by_value_generic_struct": BY_VALUE + """
fn mk(c:& C) -> GV<C>
    return GV<C> { v: c }

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var g: GV<C> = mk(@&c)
    c.x = 9
    return g.v.x
""",
    "by_value_generic_struct_assign": BY_VALUE + """
fn mk(c:& C) -> GV<C>
    var g: GV<C> = GV<C> {}
    g.v = c
    return g

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var g: GV<C> = mk(@&c)
    c.x = 9
    return g.v.x
""",
    "by_value_generic_fn": BY_VALUE + """
fn mk<T>(c:& T) -> GV<T>
    return GV<T> { v: c }

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var g: GV<C> = mk<C>(@&c)
    c.x = 9
    return g.v.x
""",
    "by_value_enum_field": BY_VALUE + """
fn mk(e:& E) -> HE
    var h: HE = HE {}
    h.e = e
    return h
""" + MAIN_E,
    "by_value_enum_literal": BY_VALUE + """
fn mk(e:& E) -> HE
    return HE { e: e }
""" + MAIN_E,
    "by_value_self": BY_VALUE + """
impl C
    fn wrap(self:& C) -> V
        return V { c: self }

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var v: V = c.wrap()
    c.x = 9
    return v.c.x
""",
    # Bare `self:&` is the same borrow, and so is a free fn's
    # `self:& C`, which binds as a `:&` local rather than an impl's `*C`.
    "by_value_self_bare": BY_VALUE + """
impl C
    fn wrap(self:&) -> V
        return V { c: self }

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var v: V = c.wrap()
    c.x = 9
    return v.c.x
""",
    "by_value_self_free": BY_VALUE + """
fn wrap(self:& C) -> V
    return V { c: self }

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var v: V = wrap(@&c)
    c.x = 9
    return v.c.x
""",
    "by_value_method_param": BY_VALUE + """
impl O
    fn wrap(self: @O, c:& C) -> V
        return V { c: c }

pub fn main() -> i32
    var o: O = O {}
    var c: C = C { x: 3, y: 0 }
    var v: V = o.wrap(@&c)
    c.x = 9
    return v.c.x
""",
    "by_value_strview": """\
import ritzlib.strview

struct HS
    s: StrView

fn mk(v:& StrView) -> HS
    return HS { s: v }

pub fn main() -> i32
    var v: StrView = "abc"
    var h: HS = mk(@&v)
    return h.s.len as i32
""",
    "by_value_deref_store": BY_VALUE + """
fn fill(p: *C, c:& C)
    *p = c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = C { x: 0, y: 0 }
    fill(@d, @&c)
    c.x = 9
    return d.x
""",
    "by_value_local_assign": BY_VALUE + """
fn f(c:& C) -> i32
    var d: C = C { x: 0, y: 0 }
    d = c
    c.x = 9
    return d.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_field_array_element": BY_VALUE + """
fn fill(a: *VA, c:& C)
    a.a[1] = c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var a: VA = VA {}
    fill(@a, @&c)
    c.x = 9
    return a.a[1].x
""",
    "by_value_nested_array_element": BY_VALUE + """
struct OV
    va: VA

fn fill(o: *OV, c:& C)
    o.va.a[1] = c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var o: OV = OV {}
    fill(@o, @&c)
    c.x = 9
    return o.va.a[1].x
""",
    "by_value_local_field_array_element": BY_VALUE + """
fn run(c:& C) -> i32
    var a: VA = VA {}
    a.a[1] = c
    c.x = 9
    return a.a[1].x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return run(@&c)
""",
    "by_value_local_array_element": BY_VALUE + """
fn run(c:& C) -> i32
    var a: [2]C = [C {}; 2]
    a[1] = c
    c.x = 9
    return a[1].x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return run(@&c)
""",
    "by_value_pointer_element": BY_VALUE + """
fn fill(p: *C, c:& C)
    p[1] = c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var a: [2]C = [C {}; 2]
    fill(@a[0], @&c)
    c.x = 9
    return a[1].x
""",
    # No borrow at all. The store strides and writes a whole `C`,
    # so a[0] is left alone and a[1].y lands 8 bytes into a[1], not in a[0].
    "plain_pointer_element": BY_VALUE + """
fn fill(p: *C, d: C)
    p[1] = d

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 1, y: 0 }
    var d: C = C { x: 2, y: 7 }
    fill(@a[0], d)
    if a[1].y != 7
        return 0
    return a[0].x + a[1].x
""",
    # The same store through a global `*C`.
    "plain_global_pointer_element": BY_VALUE + """
var GP: *C

fn fill(d: C)
    GP[1] = d

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 1, y: 0 }
    GP = @a[0]
    var d: C = C { x: 2, y: 7 }
    fill(d)
    if a[1].y != 7
        return 0
    return a[0].x + a[1].x
""",
    # The same store as `(*r)[i] = d` through a `**C`
    # path), and a `@&*C`.  ritz1 strode and stored i64 there: a segfault.
    "plain_deref_pointer_element": BY_VALUE + """
fn fill(r: **C, d: C)
    (*r)[1] = d

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 1, y: 0 }
    var p: *C = @a[0]
    var d: C = C { x: 2, y: 7 }
    fill(@p, d)
    if a[1].y != 7
        return 0
    return a[0].x + a[1].x
""",
    "plain_deref_mut_ref_pointer_element": BY_VALUE + """
fn fill(r: @&*C, d: C)
    (*r)[1] = d

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 1, y: 0 }
    var p: *C = @a[0]
    var d: C = C { x: 2, y: 7 }
    fill(@&p, d)
    if a[1].y != 7
        return 0
    return a[0].x + a[1].x
""",
    # An `@*T` / `@&*T` PARAM is two levels deep, as a `**T` param
    # and an `@&*T` local are.  ritz1 recorded no inner pointee
    # for one, so `(*r)[i]` loaded `*r`, read a byte there and used it as the
    # element's address: a segfault for a store and a byte for a load.
    "plain_deref_mut_ref_pointer_scalar_element": BY_VALUE + """
fn fill(r: @&*i32, d: i32)
    (*r)[1] = d

pub fn main() -> i32
    var a: [2]i32 = [0; 2]
    a[0] = 1
    var p: *i32 = @a[0]
    fill(@&p, 2)
    return a[0] + a[1]
""",
    "plain_deref_ref_pointer_scalar_element": BY_VALUE + """
fn fill(r: @*i32, d: i32)
    (*r)[1] = d

pub fn main() -> i32
    var a: [2]i32 = [0; 2]
    a[0] = 1
    var p: *i32 = @a[0]
    fill(@p, 2)
    return a[0] + a[1]
""",
    "read_deref_ref_pointer_scalar_element": BY_VALUE + """
fn get(r: @*i32) -> i32
    (*r)[1]

pub fn main() -> i32
    var a: [2]i32 = [0; 2]
    a[0] = 1
    a[1] = 258
    var p: *i32 = @a[0]
    return get(@p) - 255
""",
    "read_deref_mut_ref_pointer_scalar_element": BY_VALUE + """
fn get(r: @&*i16) -> i16
    (*r)[1]

pub fn main() -> i32
    var a: [2]i16 = [0; 2]
    a[0] = 1
    a[1] = 258
    var p: *i16 = @a[0]
    return get(@&p) as i32 - 255
""",
    # A whole struct read `(*r)[i]`, as the store does.  ritz1
    # took the byte path (`load i8` + zext) and handed clang an i64 for a `%C`.
    "read_deref_pointer_struct_element": BY_VALUE + """
fn get(r: **C) -> i64
    let c: C = (*r)[1]
    c.y

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 1, y: 0 }
    a[1] = C { x: 2, y: 258 }
    var p: *C = @a[0]
    return (get(@p) - 255) as i32
""",
    "read_deref_mut_ref_pointer_struct_element": BY_VALUE + """
fn get(r: @&*C) -> C
    (*r)[1]

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 1, y: 0 }
    a[1] = C { x: 2, y: 258 }
    var p: *C = @a[0]
    let c: C = get(@&p)
    return (c.y - 255) as i32 + c.x - 2
""",
    # The same param on a method, which binds its params apart (emitter.ritz).
    "plain_deref_mut_ref_pointer_scalar_element_method": BY_VALUE + """
struct F
    k: i32

impl F
    fn fill(self: @F, r: @&*i32, d: i32)
        (*r)[1] = d

pub fn main() -> i32
    var a: [2]i32 = [0; 2]
    a[0] = 1
    var p: *i32 = @a[0]
    let f = F { k: 2 }
    f.fill(@&p, f.k)
    return a[0] + a[1]
""",
    # A field of that element, `(*r)[i].f`.  ritz1 read it through
    # a `**C` but not an `@*C` / `@&*C` param or local: "unhandled EXPR_MEMBER".
    "read_deref_pointer_element_field": BY_VALUE + """
fn get(r: **C) -> i64
    (*r)[1].y

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[1] = C { x: 1, y: 3 }
    var p: *C = @a[0]
    return get(@p) as i32
""",
    "read_deref_ref_pointer_element_field": BY_VALUE + """
fn get(r: @*C) -> i64
    (*r)[1].y

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[1] = C { x: 1, y: 3 }
    var p: *C = @a[0]
    return get(@p) as i32
""",
    "read_deref_mut_ref_pointer_element_field": BY_VALUE + """
fn get(r: @&*C) -> i64
    (*r)[1].y

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[1] = C { x: 1, y: 3 }
    var p: *C = @a[0]
    return get(@&p) as i32
""",
    "read_local_deref_ref_pointer_element_field": BY_VALUE + """
pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[1] = C { x: 1, y: 3 }
    var p: *C = @a[0]
    let r: @*C = @p
    return (*r)[1].y as i32
""",
    "read_local_deref_mut_ref_pointer_element_field": BY_VALUE + """
pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[1] = C { x: 1, y: 3 }
    var p: *C = @a[0]
    let r: @&*C = @&p
    return (*r)[1].y as i32
""",
    # The store `(*r)[i].f = v` too (emit_assign's
    # EXPR_MEMBER arm reaches deref_ptr_local_struct through emit_member_ptr).
    # Each writes element 0 as well as element 1, so a wrong stride lands
    # `.y = 2` in a[0] and the sum is not 3.  `**C` is the control.
    "plain_deref_pointer_element_field": BY_VALUE + """
fn set(r: **C)
    (*r)[0].x = 1
    (*r)[1].y = 2

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 0, y: 0 }
    a[1] = C { x: 0, y: 0 }
    var p: *C = @a[0]
    set(@p)
    return a[0].x + a[1].y as i32
""",
    "plain_deref_ref_pointer_element_field": BY_VALUE + """
fn set(r: @*C)
    (*r)[0].x = 1
    (*r)[1].y = 2

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 0, y: 0 }
    a[1] = C { x: 0, y: 0 }
    var p: *C = @a[0]
    set(@p)
    return a[0].x + a[1].y as i32
""",
    "plain_deref_mut_ref_pointer_element_field": BY_VALUE + """
fn set(r: @&*C)
    (*r)[0].x = 1
    (*r)[1].y = 2

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 0, y: 0 }
    a[1] = C { x: 0, y: 0 }
    var p: *C = @a[0]
    set(@&p)
    return a[0].x + a[1].y as i32
""",
    "plain_local_deref_ref_pointer_element_field": BY_VALUE + """
pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 0, y: 0 }
    a[1] = C { x: 0, y: 0 }
    var p: *C = @a[0]
    let r: @*C = @p
    (*r)[0].x = 1
    (*r)[1].y = 2
    return a[0].x + a[1].y as i32
""",
    "plain_local_deref_mut_ref_pointer_element_field": BY_VALUE + """
pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 0, y: 0 }
    a[1] = C { x: 0, y: 0 }
    var p: *C = @a[0]
    let r: @&*C = @&p
    (*r)[0].x = 1
    (*r)[1].y = 2
    return a[0].x + a[1].y as i32
""",
    # Through a `*[2]C` it's `(*p)[i]`, which already stored a `C`.
    "plain_deref_array_pointer_element": BY_VALUE + """
fn fill(r: *[2]C, d: C)
    (*r)[1] = d

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0] = C { x: 1, y: 0 }
    var d: C = C { x: 2, y: 7 }
    fill(@a, d)
    if a[1].y != 7
        return 0
    return a[0].x + a[1].x
""",
    "by_value_deref_pointer_element": BY_VALUE + """
fn fill(r: **C, c:& C)
    (*r)[1] = c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var a: [2]C = [C {}; 2]
    var p: *C = @a[0]
    fill(@p, @&c)
    c.x = 9
    return a[1].x
""",
    "by_value_global_array_element": BY_VALUE + """
var GA: [2]C

fn fill(c:& C)
    GA[1] = c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    fill(@&c)
    c.x = 9
    return GA[1].x
""",
})

# An integer isn't a pointer, of any pointee. `^` is where the reference
# goes: bare, each is a value in a reference field. Written out, each is R1's
# "pointees must be the same type".
MISMATCHED = """\
struct S
    x: i32

struct G<T>
    p: *T

struct W
    p: *i64

struct F
    p: *f32

struct B
    p: *bool

struct T
    p: *S
"""

ENTRY = """
pub fn main() -> i32
    return 0
"""

MISMATCHES = {
    "width": MISMATCHED + """
fn mk(n:& i32) -> W
    var w: W = W {}
    w.p = ^n
    return w
""" + ENTRY,
    # A `**i64` holds pointers, which are as wide as `n`.
    "pointer_of_the_same_width": MISMATCHED + """
struct PP
    p: **i64

fn mk(n:& i64) -> PP
    return PP { p: ^n }
""" + ENTRY,
    "float_of_the_same_width": MISMATCHED + """
fn mk(n:& i32) -> F
    return F { p: ^n }
""" + ENTRY,
    "bool_of_the_same_width": MISMATCHED + """
fn mk(n:& u8) -> B
    return B { p: ^n }
""" + ENTRY,
    "struct_of_the_same_width": MISMATCHED + """
fn mk(n:& i32) -> T
    return T { p: ^n }
""" + ENTRY,
    "generic_float": MISMATCHED + """
fn mk(n:& i32) -> G<f32>
    return G<f32> { p: ^n }
""" + ENTRY,
    "generic_bool": MISMATCHED + """
fn mk(n:& u8) -> G<bool>
    return G<bool> { p: ^n }
""" + ENTRY,
    # Exactly the same type, not the same width.
    "sign_differs": MISMATCHED + """
struct Q
    p: *i32

fn mk(n:& u32) -> Q
    return Q { p: ^n }
""" + ENTRY,
    "sign_differs_store": MISMATCHED + """
struct Q
    p: *i32

fn mk(n:& u32) -> Q
    var q: Q
    q.p = ^n
    return q
""" + ENTRY,
}
# test_value_into_ref.py's lent_field_other_pointee is this, bare.
MISMATCHES_BARE = sorted(set(MISMATCHES) - {"width", "sign_differs", "sign_differs_store"})

# A `**i64` slot refers to a `*i64`, so neither `n` of an `i64` nor `@n` fits it,
# at a `let`, an `=` or a field store. The field literal is
# MISMATCHES' pointer_of_the_same_width. `^` is where the value starts.
POINTER_TO_POINTER = {
    "let": """\
fn mk(n:& i64) -> i32
    let p: **i64 = ^n
    return 0
""",
    "assign": """\
fn mk(n:& i64) -> i32
    var p: **i64 = null
    p = ^n
    return 0
""",
    "assign_global": """\
var G: **i64 = null

fn mk(n:& i64) -> i32
    G = ^n
    return 0
""",
    "store": """\
struct PP
    p: **i64

fn mk(n:& i64) -> PP
    var w: PP = PP {}
    w.p = ^n
    return w
""",
}

# Nor does a `*i64`: a `**i64` refers to one, so the `*i64` itself is the value
# and `@q` the reference (no implicit `*T` ->
# `**T`). A `*U` of another U is a pointer as an integer and stays.
POINTER_INTO_POINTER_TO_POINTER = {
    "let": """\
fn mk(n:& *i64) -> i32
    var q: *i64 = n
    let p: **i64 = ^q
    return 0
""",
    "let_bare_param": """\
fn mk(n:& *i64) -> i32
    let p: **i64 = ^n
    return 0
""",
    "assign": """\
fn mk(q: *i64) -> i32
    var p: **i64 = null
    p = ^q
    return 0
""",
    "assign_global": """\
var G: **i64 = null

fn mk(q: *i64) -> i32
    G = ^q
    return 0
""",
    "store": """\
struct PP
    p: **i64

fn mk(q: *i64) -> PP
    var w: PP = PP {}
    w.p = ^q
    return w
""",
    "struct": """\
struct S
    x: i64

fn mk(q: *S) -> i32
    let p: **S = ^q
    return 0
""",
}

# What a `**i64` does take: the address of a `*i64`, another `**i64`, a `*i64`
# cast to one on purpose, and a `*u8`.
CONTROLS.update({
    "pointer_to_pointer_of_address": """\
fn get(q: *i64) -> i64
    var r: *i64 = q
    let p: **i64 = @r
    return **p

pub fn main() -> i32
    var x: i64 = 3
    return get(@x) as i32
""",
    "pointer_to_pointer_of_value": """\
fn get(pp: **i64) -> i64
    var p: **i64 = null
    p = pp
    return **p

pub fn main() -> i32
    var x: i64 = 3
    var q: *i64 = @x
    return get(@q) as i32
""",
    "pointer_to_pointer_cast": """\
fn get(q: *i64) -> i64
    let p: **i64 = q as **i64
    return *(*p)

pub fn main() -> i32
    var x: i64 = 3
    var q: *i64 = @x
    return get(@q as *i64) as i32
""",
    # A `*U` of another U is a pointer as an integer: not judged here.
    "pointer_to_pointer_of_bytes": """\
fn get(b: *u8) -> i64
    let p: **i64 = b
    return **p

pub fn main() -> i32
    var x: i64 = 3
    var q: *i64 = @x
    return get(@q as *u8) as i32
""",
})

# by-value fields fed from a float or a bool borrow, once gaps;
# (float) and (bool) bind the borrow as a local of its type.
CONTROLS.update({
    "by_value_float_field": """\
struct F
    f: f64

fn mk(n:& f64) -> F
    var v: F = F {}
    v.f = n
    return v

pub fn main() -> i32
    var n: f64 = 3.0
    var v: F = mk(@&n)
    return v.f as i32
""",
    "by_value_float_literal": """\
struct F
    f: f64

fn mk(n:& f64) -> F
    return F { f: n }

pub fn main() -> i32
    var n: f64 = 3.0
    var v: F = mk(@&n)
    return v.f as i32
""",
    "by_value_bool_field": """\
struct B
    b: bool

fn mk(n:& bool) -> B
    var v: B = B {}
    v.b = n
    return v

pub fn main() -> i32
    var n: bool = true
    var v: B = mk(@&n)
    if v.b
        return 3
    return 0
""",
    "by_value_bool_literal": """\
struct B
    b: bool

fn mk(n:& bool) -> B
    return B { b: n }

pub fn main() -> i32
    var n: bool = true
    var v: B = mk(@&n)
    if v.b
        return 3
    return 0
""",
    "by_value_from_at_amp_param": BY_VALUE + """
fn mk(c: @&C) -> V
    var v: V = V {}
    v.c = c
    return v

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var v: V = mk(@&c)
    return v.c.x
""",
    "by_value_from_pointer_param": BY_VALUE + """
fn mk(c: *C) -> V
    return V { c: c }

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var v: V = mk(@c)
    return v.c.x
""",
    "by_value_let": BY_VALUE + """
fn f(c:& C) -> i32
    let d: C = c
    return d.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_argument": BY_VALUE + """
fn g(c: C) -> i32
    return c.x

fn f(c:& C) -> i32
    return g(c)

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_return": BY_VALUE + """
fn f(c:& C) -> C
    return c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@&c)
    return d.x
""",
    "by_value_array_referent": """\
struct H
    a: [2]i32

fn mk(a:& [2]i32) -> H
    var h: H = H {}
    h.a = a
    return h

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    var h: H = mk(@&a)
    return h.a[1]
""",
    # The reads that aren't stores.  Every one is a by-value slot.
    "by_value_var": BY_VALUE + """
fn f(c:& C) -> i32
    var d: C = c
    return d.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_untyped_let": BY_VALUE + """
fn f(c:& C) -> i32
    let d = c
    return d.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    # An unannotated binding is a copy as well: aliasing the referent
    # would let the write below reach the caller.
    "by_value_untyped_var_copies": BY_VALUE + """
fn f(c:& C) -> i32
    var d = c
    d.x = 9
    return c.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_var_copies": BY_VALUE + """
fn f(c:& C) -> i32
    var d: C = c
    c.x = 9
    return d.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_argument_copies": BY_VALUE + """
fn g(c: C) -> i32
    var d: C = c
    d.x = 9
    return d.x

fn f(c:& C) -> i32
    g(c)
    return c.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_second_argument": BY_VALUE + """
fn g(a: i32, c: C) -> i32
    return a + c.x

fn f(c:& C) -> i32
    return g(0, c)

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_method_argument": BY_VALUE + """
struct M
    k: i32

impl M
    fn take(self: @M, c: C) -> i32
        return c.x

fn f(m: @M, c:& C) -> i32
    return m.take(c)

pub fn main() -> i32
    var m: M = M { k: 0 }
    var c: C = C { x: 3, y: 0 }
    return f(@m, @&c)
""",
    "by_value_static_method_argument": BY_VALUE + """
impl C
    fn take(c: C) -> i32
        return c.x

fn f(c:& C) -> i32
    return C.take(c)

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_generic_argument": BY_VALUE + """
fn g<T>(c: T) -> T
    return c

fn f(c:& C) -> C
    return g<C>(c)

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@&c)
    return d.x
""",
    "by_value_tail": BY_VALUE + """
fn f(c:& C) -> C
    c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@&c)
    return d.x
""",
    "by_value_return_in_branch": BY_VALUE + """
fn f(c:& C, k: i32) -> C
    if k == 0
        return c
    return C { x: 0, y: 0 }

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@&c, 0)
    return d.x
""",
    "by_value_return_generic": BY_VALUE + """
fn id<T>(c:& T) -> T
    return c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = id<C>(@&c)
    return d.x
""",
    "by_value_return_from_method": BY_VALUE + """
struct M
    k: i32

impl M
    fn pick(self: @M, c:& C) -> C
        return c

pub fn main() -> i32
    var m: M = M { k: 0 }
    var c: C = C { x: 3, y: 0 }
    var d: C = m.pick(@&c)
    return d.x
""",
    "by_value_tail_from_method": BY_VALUE + """
struct M
    k: i32

impl M
    fn pick(self: @M, c:& C) -> C
        c

pub fn main() -> i32
    var m: M = M { k: 0 }
    var c: C = C { x: 3, y: 0 }
    var d: C = m.pick(@&c)
    return d.x
""",
    # Too big for a register: these take the sret and byval paths.
    "by_value_large_return": LARGE + """
fn f(b:& B) -> B
    return b

pub fn main() -> i32
    var b: B = B {}
    b.x = 3
    var d: B = f(@&b)
    return d.x
""",
    "by_value_large_tail": LARGE + """
fn f(b:& B) -> B
    b

pub fn main() -> i32
    var b: B = B {}
    b.x = 3
    var d: B = f(@&b)
    return d.x
""",
    "by_value_large_let": LARGE + """
fn f(b:& B) -> i32
    let d: B = b
    return d.x

pub fn main() -> i32
    var b: B = B {}
    b.x = 3
    return f(@&b)
""",
    "by_value_large_argument": LARGE + """
fn g(b: B) -> i32
    return b.x

fn f(b:& B) -> i32
    return g(b)

pub fn main() -> i32
    var b: B = B {}
    b.x = 3
    return f(@&b)
""",
    "by_value_enum_return": ENUM + """
fn f(e:& E) -> E
    return e

pub fn main() -> i32
    var e: E = E.Full(3)
    var d: E = f(@&e)
    return match d
        Full(n) => n
        Nope => 0
""",
    "by_value_enum_let": ENUM + """
fn f(e:& E) -> i32
    let d: E = e
    return match d
        Full(n) => n
        Nope => 0

pub fn main() -> i32
    var e: E = E.Full(3)
    return f(@&e)
""",
    "by_value_enum_argument": ENUM + """
fn g(e: E) -> i32
    return match e
        Full(n) => n
        Nope => 0

fn f(e:& E) -> i32
    return g(e)

pub fn main() -> i32
    var e: E = E.Full(3)
    return f(@&e)
""",
    "by_value_array_literal_element": BY_VALUE + """
fn f(c:& C) -> i32
    let a: [2]C = [c, c]
    return a[1].x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    # An integer `:&` already reads as its value: nothing to copy.
    "integer_untyped_let": """\
fn f(n:& i32) -> i32
    let m = n
    return m

pub fn main() -> i32
    var n: i32 = 3
    return f(@&n)
""",
    "integer_untyped_var_copies": """\
fn f(n:& i32) -> i32
    var m = n
    m = 9
    return n

pub fn main() -> i32
    var n: i32 = 3
    return f(@&n)
""",
    # The referent is read before the fn's own locals drop, and they still do.
    "return_drops_locals": BY_VALUE + DROP_COUNT + """
fn f(c:& C) -> C
    var r: Counted = Counted { h: 1 }
    return c

pub fn main() -> i32
    var c: C = C { x: 2, y: 0 }
    var d: C = f(@&c)
    return d.x + DROPS
""",
    "tail_drops_locals": BY_VALUE + DROP_COUNT + """
fn f(c:& C) -> C
    var r: Counted = Counted { h: 1 }
    c

pub fn main() -> i32
    var c: C = C { x: 2, y: 0 }
    var d: C = f(@&c)
    return d.x + DROPS
""",
    "large_return_drops_locals": LARGE + DROP_COUNT + """
fn f(b:& B) -> B
    var r: Counted = Counted { h: 1 }
    return b

pub fn main() -> i32
    var b: B = B {}
    b.x = 2
    var d: B = f(@&b)
    return d.x + DROPS
""",
    # A written reference is the caller's address: writes through it reach them.
    "let_reference_keeps_the_borrow": BY_VALUE + """
fn f(c:& C) -> i32
    let p: @C = @c
    return p.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "reborrow_keeps_the_borrow": BY_VALUE + """
fn g(c:& C)
    c.x = 3

fn f(c:& C)
    g(c)

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    f(@&c)
    return c.x
""",
    "reference_argument_keeps_the_borrow": BY_VALUE + """
fn g(c: @&C)
    c.x = 3

fn f(c:& C)
    g(@&c)

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    f(@&c)
    return c.x
""",
    "pointer_argument_keeps_the_borrow": BY_VALUE + """
fn g(c: *C)
    c.x = 3

fn f(c:& C)
    g(@c)

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    f(@&c)
    return c.x
""",
    # A whole-array referent copies, at every element kind and destination.
    "array_referent_literal": ARRAY_H + """
fn mk(a:& [2]i32) -> H
    return H { a: a }

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    var h: H = mk(@&a)
    return h.a[1]
""",
    "array_referent_through_pointer": ARRAY_H + """
fn fill(h: *H, a:& [2]i32)
    h.a = a

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    var h: H = H {}
    fill(@h, @&a)
    return h.a[1]
""",
    "array_referent_nested_field": ARRAY_H + """
struct O
    h: H

fn fill(o: *O, a:& [2]i32)
    o.h.a = a

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    var o: O = O {}
    fill(@o, @&a)
    return o.h.a[1]
""",
    "array_referent_method_param": ARRAY_H + """
impl H
    fn set(self: @&H, a:& [2]i32)
        self.a = a

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    var h: H = H {}
    h.set(@&a)
    return h.a[1]
""",
    "array_referent_let": """\
fn f(a:& [2]i32) -> i32
    let b: [2]i32 = a
    return b[1]

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    return f(@&a)
""",
    "array_referent_untyped_let": """\
fn f(a:& [2]i32) -> i32
    let b = a
    return b[1]

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    return f(@&a)
""",
    "array_referent_assign": """\
fn f(a:& [2]i32) -> i32
    var b: [2]i32 = [0, 0]
    b = a
    return b[1]

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    return f(@&a)
""",
    # The write lands in the copy: reading `a` again still gives 3.
    "array_referent_copies": """\
fn f(a:& [2]i32) -> i32
    var b: [2]i32 = a
    b[1] = 9
    let c: [2]i32 = a
    return c[1]

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    return f(@&a)
""",
    "array_referent_untyped_copies": """\
fn f(a:& [2]i32) -> i32
    var b = a
    b[1] = 9
    let c: [2]i32 = a
    return c[1]

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    return f(@&a)
""",
    "array_referent_of_structs": BY_VALUE + """
fn mk(a:& [2]C) -> VA
    var h: VA = VA {}
    h.a = a
    return h

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[1].x = 3
    var h: VA = mk(@&a)
    return h.a[1].x
""",
    "array_referent_of_bytes": """\
struct H
    a: [2]u8

fn fill(h: *H, a:& [2]u8)
    h.a = a

pub fn main() -> i32
    var a: [2]u8 = [1, 3]
    var h: H = H {}
    fill(@h, @&a)
    return h.a[1] as i32
""",
    "array_referent_large": """\
struct H
    a: [64]i64

fn fill(h: *H, a:& [64]i64)
    h.a = a

pub fn main() -> i32
    var a: [64]i64 = [0; 64]
    a[63] = 3
    var h: H = H {}
    fill(@h, @&a)
    return h.a[63] as i32
""",
    "array_referent_generic": ARRAY_H + """
fn fill<T>(h: *H, a:& [2]T)
    h.a = a

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    var h: H = H {}
    fill<i32>(@h, @&a)
    return h.a[1]
""",
    "array_referent_generic_structs": BY_VALUE + """
fn fill<T>(h: *VA, a:& [2]T)
    h.a = a

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[1].x = 3
    var h: VA = VA {}
    fill<C>(@h, @&a)
    return h.a[1].x
""",
    "array_reborrow_keeps_the_borrow": """\
fn g(a:& [2]i32) -> i32
    return 3

fn f(a:& [2]i32) -> i32
    return g(a)

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    return f(@&a)
""",
})

# Reads ritz1 doesn't do yet, each held to ritz0's answer by a strict xfail.
CONTROLS.update({
    "address_of_borrow_let": BY_VALUE + """
fn f(c:& C) -> i32
    let p: *C = @c
    return p.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "address_of_borrow_argument": BY_VALUE + """
fn h(p: *C) -> i32
    return p.x

fn f(c:& C) -> i32
    return h(@c)

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "mut_address_of_borrow": BY_VALUE + """
fn f(c:& C) -> i32
    let p: @&C = @&c
    return p.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_if_arm": BY_VALUE + """
fn f(c:& C, k: i32) -> i32
    let d: C = if k == 0
        c
    else
        c
    return d.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c, 0)
""",
    "by_value_if_tail": BY_VALUE + """
fn f(c:& C, k: i32) -> C
    if k == 0
        c
    else
        c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@&c, 0)
    return d.x
""",
    "by_value_match_arm": BY_VALUE + """
fn f(c:& C, k: i32) -> C
    return match k
        0 => c
        _ => c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@&c, 0)
    return d.x
""",
    "by_value_match_tail": BY_VALUE + """
fn f(c:& C, k: i32) -> C
    match k
        0 => c
        _ => c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@&c, 0)
    return d.x
""",
    "by_value_variant_payload": BY_VALUE + """
enum W
    Nil
    Held(C)

fn f(c:& C) -> i32
    let w: W = W.Held(c)
    return match w
        Held(d) => d.x
        Nil => 0

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_bare_variant_payload": BY_VALUE + """
enum W
    Nil
    Held(C)

fn f(c:& C) -> i32
    let w: W = Held(c)
    return match w
        Held(d) => d.x
        Nil => 0

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_some_payload": "import ritzlib.option\n\n" + BY_VALUE + """
fn f(c:& C) -> Option<C>
    return Some(c)

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var o: Option<C> = f(@&c)
    return match o
        Some(d) => d.x
        None => 0
""",
    "by_value_array_fill": BY_VALUE + """
fn f(c:& C) -> i32
    let a: [2]C = [c; 2]
    return a[1].x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "by_value_cast": BY_VALUE + """
fn f(c:& C) -> i32
    let d: C = c as C
    return d.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    # The payload's declared type decides, for each variant.
    "by_value_ok_payload": "import ritzlib.result\n\n" + BY_VALUE + """
fn f(c:& C) -> Result<C, i32>
    return Ok(c)

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var r: Result<C, i32> = f(@&c)
    return match r
        Ok(d) => d.x
        Err(e) => e
""",
    "by_value_err_payload": "import ritzlib.result\n\n" + BY_VALUE + """
fn f(c:& C) -> Result<i32, C>
    return Err(c)

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var r: Result<i32, C> = f(@&c)
    return match r
        Ok(n) => n
        Err(d) => d.x
""",
    # A `*C` payload keeps the pointer: the write through it reaches `c`.
    "pointer_payload_keeps_pointer": BY_VALUE + """
enum W
    Nil
    Held(*C)

fn f(c:& C) -> W
    return W.Held(@c)

fn set(p: *C)
    p.x = 3

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    let w: W = f(@&c)
    match w
        Held(p) => set(p)
        Nil => pass
    return c.x
""",
    # The arm is a copy: a write to it leaves the caller's `c` alone.
    "by_value_if_arm_copies": BY_VALUE + """
fn f(c:& C, k: i32) -> i32
    var d: C = if k == 0
        c
    else
        C { x: 1, y: 0 }
    d.x = 9
    return c.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c, 0)
""",
    # A literal arm types the phi first.
    "by_value_match_arm_after_literal": BY_VALUE + """
fn f(c:& C, k: i32) -> C
    return match k
        0 => C { x: 1, y: 0 }
        _ => c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@&c, 1)
    return d.x
""",
    "match_borrow_scrutinee": ENUM + """
fn f(e:& E) -> i32
    match e
        Full(n) => return n
        Nope => return 0

pub fn main() -> i32
    var e: E = E.Full(3)
    return f(@&e)
""",
    "match_borrow_scrutinee_value": ENUM + """
fn f(e:& E) -> i32
    return match e
        Full(n) => n
        Nope => 0

pub fn main() -> i32
    var e: E = E.Full(3)
    return f(@&e)
""",
    "match_borrow_scrutinee_grouped": ENUM + """
fn f(e:& E) -> i32
    match (e)
        Full(n) => return n
        Nope => return 0

pub fn main() -> i32
    var e: E = E.Full(3)
    return f(@&e)
""",
    # A lent scrutinee is lent to the match, not copied into it,
    # so only the caller drops it.
    "match_borrow_scrutinee_drops_once": DROP_COUNT + LENT_SLOT + """
fn f(s:& Slot) -> i32
    match s
        Full(r) => return r.h
        Empty => return 0
""" + LENT_SLOT_MAIN,
    "match_borrow_scrutinee_value_drops_once": DROP_COUNT + LENT_SLOT + """
fn f(s:& Slot) -> i32
    return match s
        Full(r) => r.h
        Empty => 0
""" + LENT_SLOT_MAIN,
    "array_borrow_index": """\
fn f(a:& [2]i32) -> i32
    return a[1]

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    return f(@&a)
""",
    "array_borrow_index_store": """\
fn f(a:& [2]i32)
    a[1] = 3

pub fn main() -> i32
    var a: [2]i32 = [1, 1]
    f(@&a)
    return a[1]
""",
    "array_borrow_reference_argument": """\
fn g(a: @[2]i32) -> i32
    return 3

fn f(a:& [2]i32) -> i32
    return g(@a)

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    return f(@&a)
""",
    "array_referent_argument": """\
fn g(a: [2]i32) -> i32
    return a[1]

fn f(a:& [2]i32) -> i32
    return g(a)

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    return f(@&a)
""",
    "array_referent_return": """\
fn f(a:& [2]i32) -> [2]i32
    return a

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    var b: [2]i32 = f(@&a)
    return b[1]
""",
    "array_referent_deref_store": """\
fn f(p: *[2]i32, a:& [2]i32)
    *p = a

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    var b: [2]i32 = [0, 0]
    f(@b, @&a)
    return b[1]
""",
    "array_referent_global": """\
var G: [2]i32

fn f(a:& [2]i32)
    G = a

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    f(@&a)
    return G[1]
""",
    # No borrow: [4]i32, because a first 8 bytes that hold the answer hide this.
    "plain_array_argument": """\
fn g(a: [4]i32) -> i32
    return a[3]

pub fn main() -> i32
    var a: [4]i32 = [0, 0, 0, 3]
    return g(a)
""",
    "plain_array_deref_store": """\
fn s(p: *[4]i32)
    var a: [4]i32 = [0, 0, 0, 3]
    *p = a

pub fn main() -> i32
    var b: [4]i32 = [0, 0, 0, 0]
    s(@b)
    return b[3]
""",
    "plain_array_global_store": """\
var G: [4]i32

pub fn main() -> i32
    var a: [4]i32 = [0, 0, 0, 3]
    G = a
    return G[3]
""",
    "generic_struct_array_field": """\
struct G<T>
    a: [2]T

fn fill(g: *G<i32>, a:& [2]i32)
    g.a = a

pub fn main() -> i32
    var a: [2]i32 = [1, 3]
    var g: G<i32> = G<i32> {}
    fill(@g, @&a)
    return g.a[1]
""",
})

# ritz0 reads these by value.  ritz1 loaded the local's slot as the struct and
# returned garbage, silently.  Until they compile they must not compile wrong.
USED_TO_RETURN_GARBAGE = {
    "return_from_reference": BY_VALUE + """
fn f(c: @C) -> C
    return c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@c)
    return d.x
""",
    "return_from_mut_reference": BY_VALUE + """
fn f(c: @&C) -> C
    return c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@&c)
    return d.x
""",
    "return_from_pointer": BY_VALUE + """
fn f(c: *C) -> C
    return c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@c)
    return d.x
""",
    "tail_from_reference": BY_VALUE + """
fn f(c: @C) -> C
    c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@c)
    return d.x
""",
    "tail_from_pointer": BY_VALUE + """
fn f(c: *C) -> C
    c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = f(@c)
    return d.x
""",
    "return_from_borrowed_pointer": BY_VALUE + """
fn f(p:& *C) -> C
    return p

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var q: *C = @c
    var d: C = f(@&q)
    return d.x
""",
    "return_self_by_value": BY_VALUE + """
impl C
    fn me(self: C) -> C
        return self

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = c.me()
    return d.x
""",
    "return_bare_self": BY_VALUE + """
impl C
    fn me(self) -> C
        return self

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: C = c.me()
    return d.x
""",
}
CONTROLS.update(USED_TO_RETURN_GARBAGE)
# A by-value `self` is a by-value param: it reads as `s: C` does.
for _name in ("return_self_by_value", "return_bare_self"):
    USED_TO_RETURN_GARBAGE.pop(_name)

RES = """\
struct Res
    h: i32

impl Drop for Res
    fn drop(self: @&Res)
        self.h = 0

struct H
    r:& Res

struct V
    r: Res
"""

# A reference to a Drop type moves nothing and drops nothing.
DROP_STORES = {
    "assign": RES + """
fn mk(t:& Res) -> H
    var h: H = H {}
    h.r = @&t
    return h

pub fn main() -> i32
    var r: Res = Res { h: 1 }
    var h: H = mk(@&r)
    h.r.h = 3
    return r.h
""",
    "literal": RES + """
fn mk(t:& Res) -> H
    return H { r: @&t }

pub fn main() -> i32
    var r: Res = Res { h: 1 }
    var h: H = mk(@&r)
    h.r.h = 3
    return r.h
""",
}

DROP_STORES.update({
    # Only a by-value slot moves.
    # A bare `t` mid-block is discarded, and so is a `defer`
    # body's last one; `t.h` reads a field.  None of them move `t`.
    "stmt_mid_block": RES + """
fn f(t:& Res) -> i32
    t
    return t.h

pub fn main() -> i32
    var r: Res = Res { h: 3 }
    return f(@&r)
""",
    "stmt_field_tail": RES + """
fn f(t:& Res)
    t.h

pub fn main() -> i32
    var r: Res = Res { h: 3 }
    f(@&r)
    return r.h
""",
    "stmt_defer_tail": RES + """
fn f(t:& Res) -> i32
    defer
        t
    return t.h

pub fn main() -> i32
    var r: Res = Res { h: 3 }
    return f(@&r)
""",
    "stmt_copy_tail": """
fn f(t:& i32)
    t

pub fn main() -> i32
    var n: i32 = 3
    f(@&n)
    return n
""",
    "let_reference": RES + """
fn f(t:& Res) -> i32
    let p: @Res = @t
    return p.h

pub fn main() -> i32
    var r: Res = Res { h: 3 }
    return f(@&r)
""",
    "let_pointer": RES + """
fn f(t:& Res) -> i32
    let p: *Res = @t
    return p.h

pub fn main() -> i32
    var r: Res = Res { h: 3 }
    return f(@&r)
""",
    "reborrow": RES + """
fn g(t:& Res) -> i32
    return t.h

fn f(t:& Res) -> i32
    return g(t)

pub fn main() -> i32
    var r: Res = Res { h: 3 }
    return f(@&r)
""",
    "reference_argument": RES + """
fn g(t: @Res) -> i32
    return t.h

fn f(t:& Res) -> i32
    return g(@t)

pub fn main() -> i32
    var r: Res = Res { h: 3 }
    return f(@&r)
""",
    # A match statement that isn't the block's last discards its
    # value, so an expression arm's `t` reads nothing; nor does one in a match
    # that is such an arm.  ritz1 refused both.  A block arm's `t` is that
    # block's tail and is still read (MOVE_OUT `stmt_match_block_arm`).
    "stmt_match_expr_arm": RES + """
fn f(t:& Res, k: i32)
    match k
        0 => t
        _ => pass
    let z: i32 = k

pub fn main() -> i32
    var r: Res = Res { h: 3 }
    f(@&r, 0)
    return r.h
""",
    # `_ => Res { h: 9 }` types the outer phi: with `pass` there it is an i64
    # over the inner match's %Res, a nested-match bug of its own.
    "stmt_match_nested_arm": RES + """
fn f(t:& Res, k: i32)
    match k
        0 => match k
            0 => t
            _ => pass
        _ => pass
    let z: i32 = k

pub fn main() -> i32
    var r: Res = Res { h: 3 }
    f(@&r, 0)
    return r.h
""",
})

# A by-value field of the same type really would take it from the caller.
MOVE_OUT = {
    "assign": RES + """
fn mk(t:& Res) -> V
    var v: V = V {}
    v.r = t
    return v

pub fn main() -> i32
    return 0
""",
    "literal": RES + """
fn mk(t:& Res) -> V
    return V { r: t }

pub fn main() -> i32
    return 0
""",
    # A `self:& T` / `self:&` receiver is a borrow too.
    "self": RES + """
impl Res
    fn mk(self:& Res) -> V
        return V { r: self }

pub fn main() -> i32
    return 0
""",
    "self_bare": RES + """
impl Res
    fn mk(self:&) -> V
        return V { r: self }

pub fn main() -> i32
    return 0
""",
    # Every slot ritz1 now loads a referent for.
    "nested": RES + """
struct O
    v: V

fn mk(t:& Res) -> O
    var o: O = O {}
    o.v.r = t
    return o

pub fn main() -> i32
    return 0
""",
    "through_pointer": RES + """
fn fill(v: *V, t:& Res)
    v.r = t

pub fn main() -> i32
    return 0
""",
    "deref_store": RES + """
fn fill(p: *Res, t:& Res)
    *p = t

pub fn main() -> i32
    return 0
""",
    "local_assign": RES + """
fn f(t:& Res)
    var r: Res = Res { h: 1 }
    r = t

pub fn main() -> i32
    return 0
""",
    "field_array_element": RES + """
struct AR
    a: [2]Res

fn fill(a: *AR, t:& Res)
    a.a[1] = t

pub fn main() -> i32
    return 0
""",
    "local_array_element": RES + """
fn f(t:& Res)
    var a: [2]Res
    a[1] = t

pub fn main() -> i32
    return 0
""",
    "pointer_element": RES + """
fn fill(p: *Res, t:& Res)
    p[1] = t

pub fn main() -> i32
    return 0
""",
    # `(*r)[i] = t` through a `**Res`.
    "deref_pointer_element": RES + """
fn fill(r: **Res, t:& Res)
    (*r)[1] = t

pub fn main() -> i32
    return 0
""",
    "global_array_element": RES + """
var GA: [2]Res

fn fill(t:& Res)
    GA[1] = t

pub fn main() -> i32
    return 0
""",
    # Move-only because of what it holds, not because of an impl of its own.
    "drop_field_inside": RES + """
struct W
    r: Res

struct HW
    w: W

fn mk(w:& W) -> HW
    return HW { w: w }

pub fn main() -> i32
    return 0
""",
    # The reads that aren't stores, as ritz0 rejects them.
    "return": RES + """
fn f(t:& Res) -> Res
    return t

pub fn main() -> i32
    return 0
""",
    "tail": RES + """
fn f(t:& Res) -> Res
    t

pub fn main() -> i32
    return 0
""",
    "let": RES + """
fn f(t:& Res)
    let d: Res = t

pub fn main() -> i32
    return 0
""",
    "var": RES + """
fn f(t:& Res)
    var d: Res = t

pub fn main() -> i32
    return 0
""",
    "untyped_let": RES + """
fn f(t:& Res)
    let d = t

pub fn main() -> i32
    return 0
""",
    "untyped_var": RES + """
fn f(t:& Res)
    var d = t

pub fn main() -> i32
    return 0
""",
    "argument": RES + """
fn g(t: Res) -> i32
    return t.h

fn f(t:& Res) -> i32
    return g(t)

pub fn main() -> i32
    return 0
""",
    "method_argument": RES + """
struct M
    k: i32

impl M
    fn take(self: @M, t: Res) -> i32
        return t.h

fn f(m: @M, t:& Res) -> i32
    return m.take(t)

pub fn main() -> i32
    return 0
""",
    "method_tail": RES + """
struct M
    k: i32

impl M
    fn pick(self: @M, t:& Res) -> Res
        t

pub fn main() -> i32
    return 0
""",
    "return_drop_field_inside": RES + """
struct W
    r: Res

fn f(w:& W) -> W
    return w

pub fn main() -> i32
    return 0
""",
    "array_literal_element": RES + """
fn f(t:& Res)
    let a: [1]Res = [t]

pub fn main() -> i32
    return 0
""",
    "array_referent_field": RES + """
struct HR
    a: [2]Res

fn f(h: *HR, a:& [2]Res)
    h.a = a

pub fn main() -> i32
    return 0
""",
    "array_referent_let": RES + """
fn f(a:& [2]Res)
    let b: [2]Res = a

pub fn main() -> i32
    return 0
""",
    "array_referent_untyped": RES + """
fn f(a:& [2]Res)
    var b = a

pub fn main() -> i32
    return 0
""",
    "if_arm": RES + """
fn f(t:& Res, k: i32) -> Res
    return if k == 0
        t
    else
        t

pub fn main() -> i32
    return 0
""",
    # The rest of the by-value reads.
    "if_tail": RES + """
fn f(t:& Res, k: i32) -> Res
    if k == 0
        t
    else
        t

pub fn main() -> i32
    return 0
""",
    "match_arm": RES + """
fn f(t:& Res, k: i32) -> Res
    match k
        0 => t
        _ => t

pub fn main() -> i32
    return 0
""",
    "variant_payload": RES + """
enum W
    Nil
    Held(Res)

fn f(t:& Res) -> W
    return W.Held(t)

pub fn main() -> i32
    return 0
""",
    "some_payload": "import ritzlib.option\n\n" + RES + """
fn f(t:& Res) -> Option<Res>
    return Some(t)

pub fn main() -> i32
    return 0
""",
    "array_fill": RES + """
fn f(t:& Res)
    let a: [2]Res = [t; 2]

pub fn main() -> i32
    return 0
""",
    "cast": RES + """
fn f(t:& Res)
    let d: Res = t as Res

pub fn main() -> i32
    return 0
""",
    "array_return": RES + """
fn f(a:& [2]Res) -> [2]Res
    return a

pub fn main() -> i32
    return 0
""",
    "array_argument": RES + """
fn g(a: [2]Res) -> i32
    return 0

fn f(a:& [2]Res) -> i32
    return g(a)

pub fn main() -> i32
    return 0
""",
    # A block's last statement is its value, so a bare `t` there
    # reads the referent, in a void fn too.  The `if` arm has it alone.
    "stmt_tail": RES + """
fn f(t:& Res, k: i32)
    t

pub fn main() -> i32
    return 0
""",
    "stmt_method_tail": RES + """
struct M
    k: i32

impl M
    fn g(self: @M, t:& Res)
        t

pub fn main() -> i32
    return 0
""",
    "stmt_while": RES + """
fn f(t:& Res, k: i32)
    var i: i32 = 0
    while i < k
        i = i + 1
        t

pub fn main() -> i32
    return 0
""",
    "stmt_for": RES + """
fn f(t:& Res, k: i32)
    for i in 0..k
        t

pub fn main() -> i32
    return 0
""",
    "stmt_match_arm": RES + """
fn f(t:& Res, k: i32)
    match k
        0 =>
            let z: i32 = 1
            t
        _ => pass
    let y: i32 = k

pub fn main() -> i32
    return 0
""",
    # A one-statement block arm is a block, unlike `0 => t`.
    "stmt_match_block_arm": RES + """
fn f(t:& Res, k: i32)
    match k
        0 =>
            t
        _ => pass
    let y: i32 = k

pub fn main() -> i32
    return 0
""",
    # ... in a generic fn's clone too (monomorph.ritz).
    "stmt_match_block_arm_generic": RES + """
fn f<T>(t:& Res, x: T, k: i32)
    match k
        0 =>
            t
        _ => pass
    let y: i32 = k

pub fn main() -> i32
    var r: Res = Res { h: 3 }
    f(@&r, 1, 0)
    return 0
""",
    "stmt_array": RES + """
fn f(a:& [2]Res, k: i32)
    a

pub fn main() -> i32
    return 0
""",
}


# A reference in a by-value slot: ritz0 read through it and ritz1 failed at clang
# or returned garbage. There's no implicit deref (§13.2).
NO_IMPLICIT_DEREF = {name: CONTROLS.pop(name) for name in (
    "by_value_from_at_amp_param", "by_value_from_pointer_param",
    "return_from_reference", "return_from_mut_reference", "return_from_pointer",
    "tail_from_reference", "tail_from_pointer", "return_from_borrowed_pointer",
)}
for _name in NO_IMPLICIT_DEREF:
    USED_TO_RETURN_GARBAGE.pop(_name, None)


# Keyed by program, across STORES, CONTROLS and MOVE_OUT.
RITZ1_GAPS = {}

# `@n` into a `*i32` that isn't a field: the caller's address, so the write
# through it reaches them.
POINTER_SLOTS = {
    "let": """\
fn f(n:& i32)
    let p: *i32 = @n
    *p = 3

pub fn main() -> i32
    var n: i32 = 1
    f(@&n)
    return n
""",
    "var": """\
fn f(n:& i32)
    var p: *i32 = @n
    *p = 3

pub fn main() -> i32
    var n: i32 = 1
    f(@&n)
    return n
""",
    "alias": """\
type IP = *i32

fn f(n:& i32)
    let p: IP = @n
    *p = 3

pub fn main() -> i32
    var n: i32 = 1
    f(@&n)
    return n
""",
    "return": """\
fn f(n:& i32) -> *i32
    return @n

pub fn main() -> i32
    var n: i32 = 1
    let p: *i32 = f(@&n)
    *p = 3
    return n
""",
    "generic_return": """\
fn id<T>(n:& T) -> *T
    return @n

pub fn main() -> i32
    var n: i32 = 1
    let p: *i32 = id<i32>(@&n)
    *p = 3
    return n
""",
    "argument": """\
fn g(p: *i32)
    *p = 3

fn f(n:& i32)
    g(@n)

pub fn main() -> i32
    var n: i32 = 1
    f(@&n)
    return n
""",
    "array_element": """\
fn f(n:& i32)
    var a: [2]*i32 = [null; 2]
    a[1] = @n
    *a[1] = 3

pub fn main() -> i32
    var n: i32 = 1
    f(@&n)
    return n
""",
    # A `**T` field takes `@q` of a `*T`, written and stored.
    "pointer_to_pointer_field": """\
struct PP
    p: **i32

fn f(n:& i32)
    var q: *i32 = @n
    let w = PP { p: @q }
    var v: PP = PP {}
    v.p = @q
    let r: *i32 = *v.p
    let t: *i32 = *w.p
    *r = 1
    *t = *t + 2

pub fn main() -> i32
    var n: i32 = 0
    f(@&n)
    return n
""",
}


def _compile(compiler, ritz1_bin, tmp_path: Path, name: str, program: str):
    batching.per_row()
    work = tmp_path / f"{name}_{compiler}"
    work.mkdir()
    src = work / "main.ritz"
    src.write_text(program)
    ll = work / "main.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        comp = run_ritz0([str(src), "-o", str(ll)], cwd=work, env=env, timeout=300)
    else:
        comp = subprocess.run([str(ritz1_bin), str(src), "-o", str(ll)], cwd=work,
                              env=env, capture_output=True, text=True, timeout=300)
    return comp, ll, work


def _batch_compile(ritz1_bin):
    """batching.run's `compile`: the compile alone, into `work/main.ll` (AGAST #2867)."""
    def compile(compiler, src, work):
        ll = work / "main.ll"
        env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
        if compiler == "ritz0":
            comp = run_ritz0([str(src), "-o", str(ll)], cwd=work, env=env, timeout=300)
        else:
            comp = subprocess.run([str(ritz1_bin), str(src), "-o", str(ll)], cwd=work,
                                  env=env, capture_output=True, text=True, timeout=300, check=False)
        return comp.returncode, comp.stdout + comp.stderr
    return compile


def _batch_build(ritz1_bin):
    """batching.run's `build`: compile and link a batch the way `_run` does a row."""
    def build(compiler, src, work):
        ll = work / "main.ll"
        code, output = _batch_compile(ritz1_bin)(compiler, src, work)
        if code != 0 or not ll.exists():
            return False, output, None
        exe = work / "main"
        cmd = ["clang", str(ll), "-o", str(exe), "-nostdlib"]
        if compiler == "ritz1_bootstrap":
            cmd.insert(2, str(RITZ_START))
        link = fast_link.clang(cmd, cwd=work, capture_output=True, text=True)
        return link.returncode == 0, link.stderr, exe
    return build


def _run(compiler, ritz1_bin, tmp_path: Path, name: str, program: str) -> int:
    got = batching.run(compiler, program, _batch_build(ritz1_bin),
                       compile=_batch_compile(ritz1_bin))
    if got is not None:
        return got
    comp, ll, work = _compile(compiler, ritz1_bin, tmp_path, name, program)
    assert comp.returncode == 0 and ll.exists(), (
        f"{compiler} failed on {name}:\n{comp.stdout[-2000:]}\n{comp.stderr[-2000:]}")
    exe = work / "main"
    cmd = ["clang", str(ll), "-o", str(exe), "-nostdlib"]
    if compiler == "ritz1_bootstrap":
        cmd.insert(2, str(RITZ_START))
    link = fast_link.clang(cmd, cwd=work, capture_output=True, text=True)
    assert link.returncode == 0, f"{name} would not link:\n{link.stderr[-2000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


@pytest.mark.integration
def test_tempest_document_compiles(tmp_path):
    tempest = RITZ_ROOT.parent / "tempest"
    ll = tmp_path / "document.ll"
    env = dict(os.environ, RITZ_PATH=f"{tempest.parent}:{tempest}")
    comp = run_ritz0(["lib/document.ritz", "--no-runtime", "--project-root", ".",
                      "-o", str(ll)], cwd=tempest, env=env, timeout=300)
    assert comp.returncode == 0 and ll.exists(), comp.stdout[-2000:] + comp.stderr[-2000:]


# A by-value slot only copies a referent of its own type: reading one as
# another would be a silent reinterpretation, so neither compiler may produce
# a program.  A `C` into a `D` slot is located (ANOTHER_STRUCT_SLOT).

# Nor does a `**C`, whether a `c:& **C` borrows it or `c: **C`
# is one: refused at the slot on all three compilers, in ritz0's words
# (REFUSAL_ROWS).  ritz1 bound the borrow untyped and named no `**C`, so it
# compiled all three.  `^` marks where it's reported; ritz0 spells the store's
# types as LLVM's, so that row pins its words up to them.
POINTER_TO_POINTER_SLOT = {
    "pointer_referent": (TYPES + """
struct V
    c: C

fn mk(c:& **C) -> V
    var v: V = V {}
    ^v.c = c
    return v

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var p: *C = @c
    var q: **C = @p
    var v: V = mk(@&q)
    return v.c.x
""", "cannot assign to field `c`: cannot store "),
    "pointer_referent_return": (TYPES + """
fn f(c:& **C) -> C
    ^return c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var p: *C = @c
    var q: **C = @p
    var d: C = f(@&q)
    return d.x
""", "return type **C doesn't match expected C"),
    "pointer_pointer_return": (TYPES + """
fn f(c: **C) -> C
    ^return c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var p: *C = @c
    var q: **C = @p
    var d: C = f(q)
    return d.x
""", "return type **C doesn't match expected C"),
}

# An array of `C` names `C` as well: the slot must not get its first element.
ARRAY_REFERENT = TYPES + """
struct V
    c: C

fn mk(c:& [2]C) -> V
    var v: V = V {}
    v.c = c
    return v

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0].x = 3
    var v: V = mk(@&a)
    return v.c.x
"""

# The same refusals where the read isn't a store.  `return` must not read the
# local's slot as the struct: these would compile and return garbage.
ANOTHER_D = TYPES + """
struct D
    a: i64
    b: i64
"""

REFUSED_READS = {
    "array_referent_return": TYPES + """
fn mk(c:& [2]C) -> C
    return c

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0].x = 3
    var v: C = mk(@&a)
    return v.x
""",
    "array_referent_tail": TYPES + """
fn mk(c:& [2]C) -> C
    c

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0].x = 3
    var v: C = mk(@&a)
    return v.x
""",
    "array_referent_let": TYPES + """
fn mk(c:& [2]C) -> i32
    let d: C = c
    return d.x

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0].x = 3
    return mk(@&a)
""",
    "array_referent_argument": TYPES + """
fn g(c: C) -> i32
    return c.x

fn mk(c:& [2]C) -> i32
    return g(c)

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0].x = 3
    return mk(@&a)
""",
    # Monomorph rewrites a bare `T` pointee: `[2]T` has to stay an array.
    "generic_array_referent_return": TYPES + """
fn mk<T>(c:& [2]T) -> T
    return c

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0].x = 3
    var v: C = mk<C>(@&a)
    return v.x
""",
    "generic_array_referent_field": TYPES + """
struct V
    c: C

fn mk<T>(c:& [2]T) -> V
    var v: V = V {}
    v.c = c
    return v

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    a[0].x = 3
    var v: V = mk<C>(@&a)
    return v.c.x
""",
    # A type isn't a receiver, however `self` is spelled.
    "static_call_of_self_method": TYPES + """
impl C
    fn get(self: C) -> i32
        return self.x

fn f(c:& C) -> i32
    return C.get(c)

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    # Nor a struct local: ritz1 passed its `%C` to the `ptr` and segfaulted
    # test_by_value_self.py holds the message and place.
    "static_call_of_self_method_local": TYPES + """
impl C
    fn get(self: C) -> i32
        return self.x

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return C.get(c)
""",
    # Not a borrow at all: an array local isn't its first element either.
    "array_local_return": TYPES + """
fn f() -> C
    var a: [2]C = [C {}; 2]
    a[0].x = 3
    return a

pub fn main() -> i32
    var d: C = f()
    return d.x
""",
}

# An array copy has to match in length and element type.  ritz0 misses the
# element type, so these are ritz1's alone, and ritz1 says why.
ARRAY_MISMATCH = {
    "length_field": ("""\
struct H
    a: [2]i32

fn mk(a:& [3]i32) -> H
    var h: H = H {}
    h.a = a
    return h

pub fn main() -> i32
    var a: [3]i32 = [1, 3, 5]
    var h: H = mk(@&a)
    return h.a[1]
""", "array length does not match"),
    "length_let": ("""\
fn f(a:& [3]i32) -> i32
    let b: [2]i32 = a
    return b[1]

pub fn main() -> i32
    var a: [3]i32 = [1, 3, 5]
    return f(@&a)
""", "array length does not match"),
    "element_field": ("""\
struct H
    a: [2]i32

fn mk(a:& [2]i64) -> H
    var h: H = H {}
    h.a = a
    return h

pub fn main() -> i32
    var a: [2]i64 = [1, 3]
    var h: H = mk(@&a)
    return h.a[1]
""", ELEMENT_MISMATCH),
    # A struct borrow isn't an array, whatever length it reads as: Sema
    # refuses the `let` in slot_kind's words.
    "struct_referent": (TYPES + """
fn f(c:& C) -> i32
    let b: [2]i32 = c
    return b[1]

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""", "`b` is declared `[2]i32` but its initialiser has type `C`"),
    "element_let": ("""\
fn f(a:& [2]i64) -> i32
    let b: [2]i32 = a
    return b[1]

pub fn main() -> i32
    var a: [2]i64 = [1, 3]
    return f(@&a)
""", ELEMENT_MISMATCH),
}


REFUSED = {
    "array_referent": ARRAY_REFERENT,
    **REFUSED_READS,
}


# A typed `let` or `var` of a struct of another type is refused at
# the binding, on all three compilers.  ritz0 must not keep `d` a `C` (so that only a
# later `d.a` fails, as "Unknown field 'a' in struct 'C'", and a body that reads
# no `D` field runs), and ritz1 must not leave it to clang.  None of these reads `d`, so
# nothing later in the body can be the error.  `^` marks where it's reported.
ANOTHER_STRUCT_BINDING = {
    # The alias of the caller's place: ritz0 loads it, ritz1 reads the pointer.
    "borrow_let": """
fn f(c:& C) -> i32
    ^let d: D = c
    return 3

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""",
    "local_let": """
pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    ^let d: D = c
    return 3
""",
    # ritz0's `var` refused this already, naming LLVM types.
    "local_var": """
pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    ^var d: D = c
    return 3
""",
    "call_let": """
fn mk() -> C
    return C { x: 3, y: 0 }

pub fn main() -> i32
    ^let d: D = mk()
    return 3
""",
}


# A struct of another type returned, by `return` or as the tail, is
# refused there, on all three compilers, in one set of words.  ritz1 loaded a `C`
# local's slot as the `D` and ran (rc 3); ritz0 and a borrow left it to clang.
# `^` marks where it's reported: the `return`, or the tail value.
ANOTHER_STRUCT_RETURN = {
    "local_return": """
fn f() -> D
    var c: C = C { x: 3, y: 0 }
    ^return c
""",
    "local_tail": """
fn f() -> D
    var c: C = C { x: 3, y: 0 }
    ^c
""",
    "borrow_return": """
fn f(c:& C) -> D
    ^return c
""",
    "borrow_tail": """
fn f(c:& C) -> D
    ^c
""",
    "call_return": """
fn mk() -> C
    return C { x: 3, y: 0 }

fn f() -> D
    ^return mk()
""",
    # A `return` inside a match arm, and a method's tail.
    "arm_return": """
fn f(n: i32) -> D
    var c: C = C { x: 3, y: 0 }
    match n
        0 => ^return c
        _ => return D { a: 1, b: 2 }
""",
    "method_tail": """
impl C
    fn as_d(self: C) -> D
        let c: C = self
        ^c
""",
}


# The same rule at the other slots a value is copied into.  ritz0
# refused `d = c` and `g(c)` naming LLVM types, and `v.d = c` and ritz1's
# three were left to clang.  `^` marks where it's reported: the statement for a
# store, the argument for a call.
ANOTHER_STRUCT_SLOT = {
    "local_assign": ("""
pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var d: D = D { a: 1, b: 2 }
    ^d = c
    return 3
""", another_struct_assign("d", "D", "C")),
    "borrow_assign": ("""
fn f(c:& C) -> i32
    var d: D = D { a: 1, b: 2 }
    ^d = c
    return 3

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""", another_struct_assign("d", "D", "C")),
    "local_argument": ("""
fn g(d: D) -> i32
    return 3

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return g(^c)
""", another_struct_argument("d", "D", "C")),
    "borrow_argument": ("""
fn g(d: D) -> i32
    return 3

fn f(c:& C) -> i32
    return g(^c)

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    return f(@&c)
""", another_struct_argument("d", "D", "C")),
    "call_argument": ("""
fn mk() -> C
    return C { x: 3, y: 0 }

fn g(n: i32, d: D) -> i32
    return n

pub fn main() -> i32
    return g(3, ^mk())
""", another_struct_argument("d", "D", "C")),
    "local_field": ("""
struct VD
    d: D

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var v: VD = VD { d: D { a: 1, b: 2 } }
    ^v.d = c
    return 3
""", another_struct_field("d", "D", "C")),
    "borrow_field": ("""
struct VD
    d: D

fn mk(c:& C) -> VD
    var v: VD = VD { d: D { a: 1, b: 2 } }
    ^v.d = c
    return v

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    var v: VD = mk(@&c)
    return 3
""", another_struct_field("d", "D", "C")),
}


# An enum is a type of its own, as a struct is: an enum value is
# never a struct of another type, nor the reverse, nor one enum another.  The
# same rule and words as a struct's, at each slot, on all three compilers; a
# generic instance is named as ritz1 spells it.  `^` marks where it's reported.
ANOTHER_ENUM = {
    # The ticket's program: a fn changed to return a Result, its caller not.
    "result_into_vec_let": ("""
import ritzlib.gvec { Vec, vec_new }
import ritzlib.result { Result }

enum E
    Bad

fn make() -> Result<Vec<u8>, E>
    Ok(vec_new<u8>())

fn size(v: @Vec<u8>) -> i64
    v.len

pub fn main() -> i32
    ^let out: Vec<u8> = make()
    size(@out) as i32
""", another_struct("out", "Vec$u8", "Result$Vec$u8$E")),
    "option_into_struct_var": ("""
fn mk() -> Option<D>
    Some(D { a: 1, b: 2 })

pub fn main() -> i32
    ^var d: D = mk()
    return 3
""", another_struct("d", "D", "Option$D")),
    "unit_enum_into_struct_let": ("""
enum E
    Bad

fn mk() -> E
    E.Bad

pub fn main() -> i32
    ^let d: D = mk()
    return 3
""", another_struct("d", "D", "E")),
    "struct_into_result_let": ("""
enum E
    Bad

fn mk() -> D
    D { a: 1, b: 2 }

pub fn main() -> i32
    ^let r: Result<D, E> = mk()
    return 3
""", another_struct("r", "Result$D$E", "D")),
    "option_into_result_let": ("""
enum E
    Bad

fn mk() -> Option<D>
    None

pub fn main() -> i32
    ^let r: Result<D, E> = mk()
    return 3
""", another_struct("r", "Result$D$E", "Option$D")),
    "result_return": ("""
enum E
    Bad

fn mk() -> Result<D, E>
    Err(E.Bad)

fn f() -> D
    ^return mk()

pub fn main() -> i32
    return 3
""", another_struct_return("D", "Result$D$E")),
    "result_argument": ("""
enum E
    Bad

fn mk() -> Result<D, E>
    Err(E.Bad)

fn g(n: i32, d: D) -> i32
    return n

pub fn main() -> i32
    return g(3, ^mk())
""", another_struct_argument("d", "D", "Result$D$E")),
}


# A written reference returned is the caller's address.
# test_borrow_param_ref_slot.py has the rest of the slots.
RETURNS_THE_BORROW = {
    "pointer": TYPES + """
fn f(c:& C) -> *C
    return @c

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    let p: *C = f(@&c)
    p.x = 3
    return c.x
""",
    "reference": TYPES + """
fn f(c:& C) -> @C
    return @c

pub fn main() -> i32
    var c: C = C { x: 3, y: 0 }
    let p: @C = f(@&c)
    return p.x
""",
    "mut_reference": TYPES + """
fn f(c:& C) -> @&C
    return @&c

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    let p: @&C = f(@&c)
    p.x = 3
    return c.x
""",
    "mut_reference_tail": TYPES + """
fn f(c:& C) -> @&C
    @&c

pub fn main() -> i32
    var c: C = C { x: 1, y: 0 }
    let p: @&C = f(@&c)
    p.x = 3
    return c.x
""",
}


# The strict xfails say these aren't done; this says what they do meanwhile.
# Reverting the guard in emit_return turns them back into garbage, which an
# xfail can't see: a wrong exit code is the failure it expects.
@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(USED_TO_RETURN_GARBAGE))
def test_ritz1_refuses_what_it_used_to_miscompile(ritz1_bin, tmp_path, name):
    comp, ll, work = _compile("ritz1_bootstrap", ritz1_bin, tmp_path, name, USED_TO_RETURN_GARBAGE[name])
    if comp.returncode != 0:
        return
    link = subprocess.run(["clang", str(ll), "-o", str(work / "main"), "-nostdlib",
                           str(RITZ_START)], cwd=work, capture_output=True, text=True)
    assert link.returncode != 0
    assert "defined with type" in link.stderr


# `*r` through a `r:& *T` param is the T the borrowed pointer points
# at, a value, so `(*r)[i]` indexes a `C` or an `i32`: §7.8's refusal, at the `[`
# (`^`).  ritz1 read the `C` as an address (invalid IR) and the `i32` as one (a
# segfault); ritz0 refused the `C` and crashed on the `i32`.  A plain `*T` param
# binds the same local in ritz1, so one row each holds that to ritz0 too.
NOT_INDEXED = {
    "borrow_ptr_struct_store": ("C", TYPES + """
fn fill(r:& *C, d: C)
    (*r)^[1] = d

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    var p: *C = @a[0]
    fill(@&p, C { x: 3, y: 0 })
    return a[1].x
"""),
    "borrow_ptr_struct_read": ("C", TYPES + """
fn get(r:& *C) -> i32
    let c: C = (*r)^[1]
    return c.x

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    var p: *C = @a[0]
    return get(@&p)
"""),
    "borrow_ptr_scalar_store": ("i32", """\
fn fill(r:& *i32, d: i32)
    (*r)^[1] = d

pub fn main() -> i32
    var a: [2]i32 = [0; 2]
    var p: *i32 = @a[0]
    fill(@&p, 3)
    return a[1]
"""),
    "borrow_ptr_scalar_read": ("i32", """\
fn get(r:& *i32) -> i32
    (*r)^[1]

pub fn main() -> i32
    var a: [2]i32 = [0; 2]
    a[1] = 3
    var p: *i32 = @a[0]
    return get(@&p)
"""),
    "pointer_struct_store": ("C", TYPES + """
fn fill(p: *C, d: C)
    (*p)^[1] = d

pub fn main() -> i32
    var a: [2]C = [C {}; 2]
    fill(@a[0], C { x: 3, y: 0 })
    return a[1].x
"""),
    "pointer_scalar_read": ("i32", """\
fn get(p: *i32) -> i32
    (*p)^[1]

pub fn main() -> i32
    var a: [2]i32 = [0; 2]
    a[1] = 3
    return get(@a[0])
"""),
}


# ---- the rows ---------------------------------------------------
#
# test_table_rows is imported in the tests, not up top: it imports
# test_ritz1_for_header, which imports test_ritz1_for_iterable, which imports
# `_compile` / `_run` from here, so whichever of us comes first, a module-level
# import of it sees the other half-built.  For the same reason the chunks are
# cut here, CHUNK rows at a time in source order, not by table_rows.chunks.

PAIR = ("ritz0", "ritz1_bootstrap")
CHUNK = 64  # table_rows.CHUNK; test_every_row checks they agree

MOVE_OUT_OF_A_REFERENCE = "cannot move out of a reference"

# ritz1 refuses `[t; 2]` first by `[v; n]`'s own rule, on Sema since AGAST
# Which stops the compile before the emitter's move check.
MOVE_OUT_SEMA_FIRST = {
    "array_fill": "`[v; n]` copies `v` into every element: a move-only value fills one, `[v; 1]`",
}


# A bare `t` or `t.h` whose value is discarded (LARB R69) has no effect, so
# both compilers refuse it with R64's words before the move question
# arises.  The rows run on both and
# say that, wherever their source lands; ritz0 also pins the exact wording in
# test_ritz0_a_bare_reference_alone_has_no_effect.
NO_EFFECT_ROWS = {
    "stmt_mid_block", "stmt_field_tail", "stmt_defer_tail", "stmt_copy_tail",
    "stmt_tail", "stmt_method_tail", "stmt_while", "stmt_for", "stmt_match_arm",
    "stmt_match_expr_arm", "stmt_match_nested_arm", "stmt_match_block_arm",
    "stmt_match_block_arm_generic",
}

NO_EFFECT = "statement has no effect: the value of `t"


def _pair_rows():
    """(row id, compilers, program, kind, expectation) for every row checked on
    ritz0 and ritz1 with this file's build, in the old tests' order.

    kind "run": the program exits `expectation`; "at": refused, a `main.ritz:`
    diagnostic starting with `expectation`; "anywhere": refused, saying
    `expectation` somewhere, located or not.
    """
    for name in sorted(STORES):
        yield f"ref_field_holds_the_written_reference[{name}]", PAIR, STORES[name], "run", 3
    yield "large_literal_holds_the_written_reference", ("ritz0",), LARGE_LITERAL, "run", 3
    for name in sorted(CONTROLS):
        yield f"slot_holds_what_it_is_given[{name}]", PAIR, CONTROLS[name], "run", 3
    for name in sorted(DROP_STORES):
        rid = f"reference_to_a_drop_type_is_not_a_move[{name}]"
        if name in NO_EFFECT_ROWS:
            yield rid, PAIR, DROP_STORES[name], "anywhere", NO_EFFECT
        else:
            yield rid, PAIR, DROP_STORES[name], "run", 3
    # Loading the referent would hand one value to two owners, so ritz1 has to
    # refuse here rather than leave the rejection to clang. The error names a
    # line in the source, which clang's never could.
    for name in sorted(MOVE_OUT):
        rid = f"by_value_field_is_still_a_move_out[{name}]"
        if name in MOVE_OUT_SEMA_FIRST:
            yield rid, ("ritz0",), MOVE_OUT[name], "at", MOVE_OUT_OF_A_REFERENCE
            yield rid, ("ritz1_bootstrap",), MOVE_OUT[name], "at", MOVE_OUT_SEMA_FIRST[name]
            continue
        if name in NO_EFFECT_ROWS:
            yield rid, PAIR, MOVE_OUT[name], "anywhere", NO_EFFECT
        else:
            yield rid, PAIR, MOVE_OUT[name], "at", MOVE_OUT_OF_A_REFERENCE
    for name in sorted(NO_IMPLICIT_DEREF):
        yield f"a_reference_is_not_its_referent[{name}]", PAIR, NO_IMPLICIT_DEREF[name], "at", REF_INTO_VALUE
    for name in sorted(POINTER_SLOTS):
        yield f"pointer_slot_holds_the_written_reference[{name}]", PAIR, POINTER_SLOTS[name], "run", 3
    for name in MISMATCHES_BARE:
        yield (f"a_value_into_a_field_of_another_pointee_is_refused[{name}]", PAIR,
               MISMATCHES[name].replace("^", ""), "at", VALUE_INTO_SHARED_REF)
    for name in sorted(RETURNS_THE_BORROW):
        yield f"returned_reference_is_the_callers_address[{name}]", PAIR, RETURNS_THE_BORROW[name], "run", 3
    for name in sorted(ARRAY_MISMATCH):
        program, message = ARRAY_MISMATCH[name]
        yield f"ritz1_array_referent_must_match_its_slot[{name}]", ("ritz1_bootstrap",), program, "anywhere", message


PAIR_ROWS = list(_pair_rows())

# ritz1's strict xfails: RITZ1_GAPS is keyed by program, across STORES,
# CONTROLS and MOVE_OUT.
RITZ1_ROW_GAPS = {f"{test}[{name}]": RITZ1_GAPS[name]
                  for test, programs in (("ref_field_holds_the_written_reference", STORES),
                                         ("slot_holds_what_it_is_given", CONTROLS),
                                         ("by_value_field_is_still_a_move_out", MOVE_OUT))
                  for name in sorted(programs) if name in RITZ1_GAPS}


def _cut(compiler):
    """`compiler`'s rows of PAIR_ROWS, as near-even chunks of at most CHUNK."""
    mine = [row for row in PAIR_ROWS if compiler in row[1]]
    count = -(-len(mine) // CHUNK)
    size = -(-len(mine) // count)
    return [mine[i:i + size] for i in range(0, len(mine), size)]


PAIR_CHUNKS = [(compiler, i) for compiler in PAIR for i in range(len(_cut(compiler)))]


def _spec(kind, program, expectation):
    from test_table_rows import Prefix, Refused, Run
    if kind == "run":
        return Run(program, expectation)
    if kind == "at":
        return Refused(program, Prefix(expectation))
    return Refused(program, expectation, located=False)


def _no_ll(compile):
    """`compile`, but a refusal that leaves a main.ll behind counts as a
    compile: the per-case tests asserted `not ll.exists()`."""
    def checked(compiler, src, work):
        code, output = compile(compiler, src, work)
        if code != 0 and (work / "main.ll").exists():
            return 0, output + "\nmain.ll was written, though it was refused"
        return code, output
    return checked


@pytest.mark.integration
@pytest.mark.parametrize("compiler,chunk", PAIR_CHUNKS, ids=[f"{c}-{i}" for c, i in PAIR_CHUNKS])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    import test_table_rows as table_rows
    assert table_rows.CHUNK == CHUNK
    rows = [table_rows.Row(rid, compilers, _spec(kind, program, expectation))
            for rid, compilers, program, kind, expectation in _cut(compiler)[chunk]]
    table_rows.assert_rows(compiler, rows, build=_batch_build(ritz1_bin),
                           compile=_no_ll(_batch_compile(ritz1_bin)), work=tmp_path,
                           gaps=RITZ1_ROW_GAPS if compiler == "ritz1_bootstrap" else {})


@pytest.mark.integration
def test_ritz0_a_bare_reference_alone_has_no_effect(tmp_path):
    """Each row compiled on its own, as its case was: a batch can't say the
    move-out error is absent, only that something refused."""
    failures = []
    for name in sorted(NO_EFFECT_ROWS):
        src = DROP_STORES.get(name) or MOVE_OUT[name]
        comp, _, _ = _compile("ritz0", None, tmp_path, name, src)
        out = comp.stdout + comp.stderr
        if comp.returncode == 0:
            why = "accepted it"
        elif "statement has no effect: the value of `t" not in out:
            why = "no R64 'statement has no effect'"
        elif MOVE_OUT_OF_A_REFERENCE in out:
            why = "said 'cannot move out of a reference' too"
        else:
            continue
        failures.append(f"ritz0 a_bare_reference_alone_has_no_effect[{name}]: {why}:\n{out[-800:]}")
    assert not failures, (f"ritz0: {len(failures)} of {len(NO_EFFECT_ROWS)} rows failed:\n"
                          + "\n".join(failures))


def _refusal_rows():
    """{row id: (program with `^` where it's reported, the whole message)}, on
    all three compilers through test_ref_into_value's build."""
    rows = {}
    for name in sorted(MISMATCHES):
        rows[f"a_written_reference_into_a_field_of_another_pointee_is_refused[{name}]"] = (
            MISMATCHES[name].replace("^", "^@"), REF_TO_OTHER_TYPE)
    for name in sorted(POINTER_TO_POINTER):
        for form_id, form, message in (("bare", "", VALUE_INTO_SHARED_REF), ("written", "@", REF_TO_OTHER_TYPE)):
            rows[f"an_i64_into_a_pointer_to_pointer_slot_is_refused[{name}-{form_id}]"] = (
                POINTER_TO_POINTER[name].replace("^", "^" + form) + ENTRY, message)
    for name in sorted(POINTER_INTO_POINTER_TO_POINTER):
        rows[f"a_pointer_into_a_pointer_to_pointer_slot_is_refused[{name}]"] = (
            POINTER_INTO_POINTER_TO_POINTER[name] + ENTRY, VALUE_INTO_SHARED_REF)
    for name in sorted(ANOTHER_STRUCT_BINDING):
        rows[f"a_binding_of_another_struct_is_refused_at_the_binding[{name}]"] = (
            ANOTHER_D + ANOTHER_STRUCT_BINDING[name], another_struct("d", "D", "C"))
    for name in sorted(ANOTHER_STRUCT_RETURN):
        rows[f"a_struct_of_another_type_returned_is_refused_at_the_return[{name}]"] = (
            ANOTHER_D + ANOTHER_STRUCT_RETURN[name] + "\npub fn main() -> i32\n    return 3\n",
            another_struct_return("D", "C"))
    for name in sorted(ANOTHER_STRUCT_SLOT):
        program, message = ANOTHER_STRUCT_SLOT[name]
        rows[f"a_struct_of_another_type_in_a_by_value_slot_is_refused_at_the_slot[{name}]"] = (
            ANOTHER_D + program, message)
    for name in sorted(ANOTHER_ENUM):
        program, message = ANOTHER_ENUM[name]
        rows[f"a_value_of_another_named_type_is_refused_at_the_slot[{name}]"] = (
            ANOTHER_D + program, message)
    for name in sorted(NOT_INDEXED):
        type_name, program = NOT_INDEXED[name]
        rows[f"deref_of_a_pointer_to_a_value_is_not_indexed[{name}]"] = (program, needs_index(type_name))
    return rows


REFUSAL_ROWS = _refusal_rows()


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_every_refusal(tmp_path, compiler):
    import test_table_rows as table_rows
    # The `**C` rows pin a prefix: ritz0 spells the store's types as LLVM's.
    # Wrapped here: test_table_rows can't be imported as this module loads.
    rows = dict(REFUSAL_ROWS)
    for name in sorted(POINTER_TO_POINTER_SLOT):
        program, message = POINTER_TO_POINTER_SLOT[name]
        rows[f"by_value_slot_of_another_type_is_refused[{name}]"] = (program, table_rows.Prefix(message))
    table_rows.assert_refusals(compiler, tmp_path, rows,
                               compile=_no_ll(ref_into_value._batch_compile))


def _not_a_program(compiler, ritz1_bin, tmp_path, name):
    """Why REFUSED[name] makes a program on `compiler`, or None: refused, or
    its module won't link as the type it claims."""
    comp, ll, work = _compile(compiler, ritz1_bin, tmp_path, name, REFUSED[name])
    if comp.returncode != 0:
        return None
    link = subprocess.run(["clang", str(ll), "-o", str(work / "main"), "-nostdlib",
                           str(RITZ_START)], cwd=work, capture_output=True, text=True)
    if link.returncode == 0:
        return "compiled and linked"
    if not re.search(r"defined with type|doesn't match function result type", link.stderr):
        return f"wouldn't link, but not for its type:\n{link.stderr[-600:]}"
    return None


# Each compiled on its own, as before: whether clang takes the module is no
# batch's to say.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", PAIR)
def test_by_value_slot_of_another_type_is_refused(ritz1_bin, tmp_path, compiler):
    failures = [f"{compiler} by_value_slot_of_another_type_is_refused[{name}]: {why}"
                for name in sorted(REFUSED)
                for why in [_not_a_program(compiler, ritz1_bin, tmp_path, name)] if why]
    assert not failures, f"{compiler}: {len(failures)} of {len(REFUSED)} rows failed:\n" + "\n".join(failures)
