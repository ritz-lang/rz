#!/usr/bin/env python3
"""A reference doesn't fit a by-value slot, and nothing moves out through one
(LANGUAGE_SPEC §13.2-13.4, LARB ruling R1, AGAST #2336).

Rule 1: an `@T`, `@&T` or `*T` where a `T` goes is a located error at every
slot: there's no implicit deref. `@x` into a by-value slot is the same mistake.
Rule 2: `*r`, `r.f`, `p[i]` and a by-value `self` read a copy type through a
reference, and are "cannot move out of a reference" for a move-only one, behind
`@T`, `@&T`, `*T` and `:&` alike, checked after monomorphisation.
`ptr_read<T>` is the escape: the caller takes ownership of what it reads.

Each row runs on ritz0, ritz1_bootstrap and ritz1, and all three must report
the same `line:col: message`.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import batching
import fast_link

from ref_rules import ADDR_INTO_VALUE, MOVE_OUT_OF_REF, REF_INTO_VALUE
from ritz0_inproc import run_ritz0

pytestmark = pytest.mark.integration

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"
COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

REFS = {"shared": "@C", "mutable": "@&C", "pointer": "*C"}

COPY = """\
struct C
    x: i32

struct W
    c: C

enum E
    V(C)
    N

impl C
    fn get(self: C) -> i32
        self.x
    fn plus(self: @C, o: C) -> i32
        self.x + o.x

fn val(c: C) -> i32
    c.x

"""

# Rule 1's slots. `{R}` is the reference type; `^` marks where the error lands.
SLOTS = {
    "argument": "fn f(r: {R}) -> i32\n    val(^r)\n",
    "method_argument": "fn f(r: {R}, d: C) -> i32\n    d.plus(^r)\n",
    "let": "fn f(r: {R}) -> i32\n    let d: C = ^r\n    d.x\n",
    "var": "fn f(r: {R}) -> i32\n    var d: C = ^r\n    d.x\n",
    "assign": "fn f(r: {R}, e: C) -> i32\n    var d: C = e\n    d = ^r\n    d.x\n",
    "field_assign": "fn f(r: {R}, e: C) -> i32\n    var w = W { c: e }\n    w.c = ^r\n    w.c.x\n",
    "return": "fn f(r: {R}) -> C\n    return ^r\n",
    "tail": "fn f(r: {R}) -> C\n    ^r\n",
    "field": "fn f(r: {R}) -> i32\n    let w = W { c: ^r }\n    w.c.x\n",
    "element": "fn f(r: {R}) -> i32\n    let a: [1]C = [^r]\n    a[0].x\n",
    "payload": "fn f(r: {R}) -> i32\n    let e: E = E.V(^r)\n    0\n",
    "if_arm": "fn f(r: {R}, b: i32) -> C\n    if b > 0\n        ^r\n    else\n        *r\n",
    "match_arm": "fn f(r: {R}, b: i32) -> C\n    match b\n        0 => ^r\n        _ => *r\n",
    "generic_instance": "fn g<T>(r: *T) -> T\n    return ^r\n\nfn f(r: {R}) -> C\n    g<C>(r)\n",
}

# `match @&g` lends its payload `n` as an `@&i32` (§8.2).
LENT = """\
enum EN
    I(i32)
    O

fn f(b: i32) -> i32
    var g: EN = EN.I(2)
    match @&g
        I(n) => {ARM}
        O => 0
"""

# What the value is, rather than where it lands.
SHAPES = {
    "self": "impl C\n    fn me(self: @C) -> C\n        return ^self\n",
    "scalar_argument": "fn v(n: i32) -> i32\n    n\n\nfn f(r: @i32) -> i32\n    v(^r)\n",
    "scalar_return": "fn f(r: *i32) -> i32\n    return ^r\n",
    "scalar_let": "fn f(r: @&i32) -> i32\n    let n: i32 = ^r\n    n\n",
    "i64_let": "fn f(r: *i64) -> i64\n    let n: i64 = ^r\n    n\n",
    "i64_return": "fn f(r: @i64) -> i64\n    return ^r\n",
    "float_return": "fn f(r: @f64) -> f64\n    return ^r\n",
    # In an f64 slot's arm beside a float, still this rule's,
    # not "cannot use a pointer as a float" (test_let_float_pointer.py).
    "float_slot_arm": "fn f(r: @f64, b: i32) -> f64\n    let d: f64 = if b > 0 then ^r else 1.5\n    d\n",
    "inferred_reference": "fn f(d: C) -> i32\n    let p = @d\n    val(^p)\n",
    "inferred_scalar": "fn v(n: i32) -> i32\n    n\n\nfn f(n: i32) -> i32\n    let p = @n\n    v(^p)\n",
    "global_pointer": "var G: *C = null\n\nfn f() -> i32\n    val(^G)\n",
    "pointer_field": "struct P\n    p: *C\n\nfn f(q: P) -> i32\n    val(^q.p)\n",
    "call_result": "fn g(r: *C) -> *C\n    r\n\nfn f(r: *C) -> i32\n    val(^g(r))\n",
    "reference_result": "fn g(r: @C) -> @C\n    r\n\nfn f(r: @C) -> i32\n    val(^g(r))\n",
    "method_result": "impl C\n    fn me(self: @C) -> @C\n        self\n\nfn f(r: @C) -> i32\n    val(^r.me())\n",
    "offset": "fn f(r: *C) -> i32\n    val((^r + 1))\n",
    "cast": "fn f(n: i64) -> i32\n    val(^n as *C)\n",
    "some_payload": "fn f(r: @C) -> Option<C>\n    return Some(^r)\n",
    "array_fill": "fn f(r: @C) -> i32\n    let a: [2]C = [^r; 2]\n    a[1].x\n",
    "nested_call": "fn f(r: @C) -> i32\n    val(C { x: val(^r) })\n",
    "element_store": "fn f(r: @C, e: C) -> i32\n    var a: [1]C = [e]\n    a[0] = ^r\n    a[0].x\n",
    "through_a_pointer": "fn f(r: @C, q: *C)\n    *q = ^r\n",
    "field_through_a_pointer": "fn f(r: @C, q: *W)\n    q.c = ^r\n",
    "nested_arm": "fn f(r: @C, b: i32) -> C\n    if b > 0\n        if b > 1\n            ^r\n        else\n            *r\n    else\n        *r\n",
    "statement_arm_return": "fn f(r: @C, b: i32) -> C\n    match b\n        0 => return ^r\n        _ => return *r\n",
    "bare_payload": "fn f(r: @C) -> i32\n    let e = V(^r)\n    0\n",
    "tuple_element": "fn f(r: @C) -> i32\n    let t: (C, i32) = (^r, 1)\n    t.1\n",
    "fn_pointer": "fn f(r: @C, g: fn(C) -> i32) -> i32\n    g(^r)\n",
    "assign_in_an_arm": "fn f(r: @C, e: C, b: i32) -> i32\n    var d = e\n    match b\n        0 => d = ^r\n        _ => d = *r\n    d.x\n",
    "value_arm": "fn f(r: @C, b: i32) -> i32\n    let d: C = if b > 0\n        ^r\n    else\n        *r\n    d.x\n",
    # A match arm's `@C` payload binding is a reference like any other.
    "match_payload": "enum EP\n    S(@C)\n    M\n\nfn f(e: EP) -> i32\n    match e\n        EP.S(v) => val(^v)\n        _ => 0\n",
    # `**r` of an `@**T` is the `*T`; `***r` is the T (PTR_PTR_READS).
    "ptr_ptr_param": "fn f(r: @**i32) -> i32\n    ^**r\n",
    "ptr_ptr_local": "fn f(q: **i32) -> i32\n    let r: @**i32 = @q\n    let n: i32 = ^**r\n    n\n",
    "ptr_ptr_field": "struct H\n    r: @**i32\n\nfn f(h: @H) -> i32\n    ^**h.r\n",
    "ptr_ptr_struct": "fn f(r: @**C) -> i32\n    val(^**r)\n",
    "ptr_ptr_method_argument": "fn f(r: @**C, d: C) -> i32\n    d.plus(^**r)\n",
    # A binary is the pointer its operand is, so the slot refuses the whole of
    # it; test_pointer_difference_typing.py has the operators that refuse the
    # operand themselves.
    "lent_payload_right": LENT.replace("{ARM}", "^b + n"),
    "lent_payload_after_a_call": LENT.replace("{ARM}", "^val(C { x: 3 }) + n"),
    "lent_payload_left": LENT.replace("{ARM}", "^n - b"),
    "lent_payload_times": LENT.replace("{ARM}", "^n * b"),
    "lent_payload_over": LENT.replace("{ARM}", "^n / b"),
    "lent_payload_negated": LENT.replace("{ARM}", "^-n"),
    "int_plus_reference": "fn f(b: i32, r: @i32) -> i32\n    ^b + r\n",
    "int_plus_pointer": "fn f(b: i32, p: *i32) -> i32\n    ^b + p\n",
    "raw_ptr_ptr": "fn f(r: **i32) -> i32\n    ^*r\n",
    "reference_to_a_pointer": "fn f(r: @*i32) -> i32\n    ^*r\n",
}

# Empty: no known gaps.
SHAPE_GAPS = {}

ADDR_SLOTS = {
    "shared": "fn f(d: C) -> i32\n    val(^@d)\n",
    "mutable": "fn f(e: C) -> i32\n    var d = e\n    val(^@&d)\n",
    "field": "fn f(w: W) -> i32\n    val(^@w.c)\n",
    "method_argument": "fn f(d: C) -> i32\n    d.plus(^@d)\n",
    # An inferred `let b = t.as_bytes()` is a Span<u8> as much as an annotated
    # one: ritz1 lowers the call inline, with no FnDef to type it.
    "inferred_as_bytes": "fn g(b: Span<u8>) -> i32\n    b.len() as i32\n\n"
                         "fn f(t: StrView) -> i32\n    let b = t.as_bytes()\n    g(^@b)\n",
}

# A method of a ritzlib type, dispatched to a free fn that takes the receiver
# as its first param (`a.cmp(b)` lowers to `StrView_cmp` on ritz1;
# on ritz0), judges its arguments as that free fn's call does.
# One row per receiver kind each compiler resolves its own way.
UFCS = ("import ritzlib.strview\nimport ritzlib.cmp\nimport ritzlib.string\n"
        "import ritzlib.gvec\n\n" + COPY)
UFCS_SLOTS = {
    "strview_addr": ("fn f(a: StrView, b: StrView) -> i32\n    a.cmp(^@b)\n", ADDR_INTO_VALUE),
    "strview_ref": ("fn f(r: @StrView, a: StrView) -> i32\n    a.cmp(^r)\n", REF_INTO_VALUE),
    "string_addr": ("fn f(s: @&String, sv: StrView) -> i32\n    s.push_str(^@sv)\n", ADDR_INTO_VALUE),
    "vec_addr": ("fn f(v: @&Vec<C>, c: C) -> i32\n    v.push(^@c)\n", ADDR_INTO_VALUE),
    "vec_ref": ("fn f(v: @&Vec<C>, r: *C) -> i32\n    v.push(^r)\n", REF_INTO_VALUE),
}

# The same calls written right, and their receivers, behind a reference too,
# left alone: no error, and IR clang takes.
UFCS_READS = """\
fn f(r: @StrView, a: StrView, sv: StrView, s: @&String, v: @&Vec<C>, c: C, p: *C) -> i32
    s.push_str(sv)
    v.push(c)
    v.push(*p)
    var n: i32 = 0
    if r.cmp(sv) == Ordering.Equal
        n += 1
    if a.cmp(*r) == Ordering.Equal
        n += 1
    if a.cmp(sv) == Ordering.Equal
        n += 1
    n
"""

# The same reads, written out: what rule 1's error tells you to do.
READS = {
    "argument": ("fn f(r: {R}) -> i32\n    val(*r)\n", 3),
    "let": ("fn f(r: {R}) -> i32\n    let d: C = *r\n    d.x\n", 3),
    "assign": ("fn f(r: {R}) -> i32\n    var d = C { x: 0 }\n    d = *r\n    d.x\n", 3),
    "return": ("fn g(r: {R}) -> C\n    return *r\n\nfn f(r: {R}) -> i32\n    var d = g(r)\n    d.x\n", 3),
    "tail": ("fn g(r: {R}) -> C\n    *r\n\nfn f(r: {R}) -> i32\n    var d = g(r)\n    d.x\n", 3),
    "var": ("fn f(r: {R}) -> i32\n    var d: C = *r\n    d.x\n", 3),
    "field": ("fn f(r: {R}) -> i32\n    let w = W { c: *r }\n    w.c.x\n", 3),
    "field_assign": ("fn f(r: {R}) -> i32\n    var w = W { c: C { x: 0 } }\n    w.c = *r\n    w.c.x\n", 3),
    "element": ("fn f(r: {R}) -> i32\n    let a: [1]C = [*r]\n    a[0].x\n", 3),
    "payload": ("fn f(r: {R}) -> i32\n    let e: E = E.V(*r)\n    match e\n        V(c) => c.x\n        N => 0\n", 3),
    "method_argument": ("fn f(r: {R}) -> i32\n    let d = C { x: 0 }\n    d.plus(*r)\n", 3),
    "if_arm": ("fn g(r: {R}, b: i32) -> C\n    if b > 0\n        *r\n    else\n        *r\n\n"
               "fn f(r: {R}) -> i32\n    var d = g(r, 1)\n    d.x\n", 3),
    "match_arm": ("fn g(r: {R}, b: i32) -> C\n    match b\n        0 => *r\n        _ => *r\n\n"
                  "fn f(r: {R}) -> i32\n    var d = g(r, 1)\n    d.x\n", 3),
    "copy_field": ("fn f(r: {R}) -> i32\n    let n = r.x\n    n\n", 3),
    "value_self": ("fn f(r: {R}) -> i32\n    r.get()\n", 3),
    # A reference is a value too, in a slot of its own type.
    "reference_binding": ("fn f(r: {R}) -> i32\n    let q = r\n    q.x\n", 3),
    "reference_field_read": ("fn f(r: {R}) -> i32\n    let n: i32 = (*r).x\n    n\n", 3),
    # A field of the by-value result, read with no `let` between.
    "result_field": ("fn g(r: {R}) -> C\n    return *r\n\nfn f(r: {R}) -> i32\n    return g(r).x\n", 3),
}

# Empty: no known gaps.
READ_GAPS = {}

MOVE = """\
var DROPS: i32 = 0

struct T
    id: i32

impl Drop for T
    fn drop(self: @&T)
        DROPS = DROPS + 1

impl T
    fn burn(self: T) -> i32
        self.id
    fn look(self: @T) -> i32
        self.id

struct H
    t: T
    n: i32

struct W
    t: T

enum E
    V(T)
    N

fn eat(t: T) -> i32
    t.id

"""

TS = {"shared": "@T", "mutable": "@&T", "pointer": "*T"}
HS = {"shared": "@H", "mutable": "@&H", "pointer": "*H"}

# Rule 2's sites. `{T}` is a reference to T, `{H}` to a holder of one.
MOVES = {
    "deref_argument": "fn f(r: {T}) -> i32\n    eat(^*r)\n",
    "deref_let": "fn f(r: {T}) -> i32\n    let x = ^*r\n    0\n",
    "deref_var": "fn f(r: {T}) -> i32\n    var x = ^*r\n    0\n",
    "deref_assign": "fn f(r: {T}, s: T) -> i32\n    var x = s\n    x = ^*r\n    0\n",
    "deref_return": "fn f(r: {T}) -> T\n    return ^*r\n",
    "deref_tail": "fn f(r: {T}) -> T\n    ^*r\n",
    "deref_field": "fn f(r: {T}) -> i32\n    let w = W { t: ^*r }\n    0\n",
    "deref_element": "fn f(r: {T}) -> i32\n    let a: [1]T = [^*r]\n    0\n",
    "deref_payload": "fn f(r: {T}) -> i32\n    let e: E = E.V(^*r)\n    0\n",
    "field_argument": "fn f(h: {H}) -> i32\n    eat(^h.t)\n",
    "field_binding": "fn f(h: {H}) -> i32\n    var x = ^h.t\n    0\n",
    "field_return": "fn f(h: {H}) -> T\n    return ^h.t\n",
    "receiver": "fn f(r: {T}) -> i32\n    ^r.burn()\n",
    # LARB R9: `(*r).burn()` is `r.burn()`, a by-value `self` copying `*r`.
    "deref_receiver": "fn f(r: {T}) -> i32\n    (^*r).burn()\n",
    "field_receiver": "fn f(h: {H}) -> i32\n    ^h.t.burn()\n",
}

# Behind a raw pointer only, or written for `:&`.
POINTER_MOVES = {
    "index": "fn f(p: *T) -> i32\n    eat(^p[0])\n",
    "offset": "fn f(p: *T) -> i32\n    eat(^*(p + 1))\n",
}

LENT_MOVES = {
    "whole": "fn f(t:& T) -> i32\n    eat(^t)\n",
    "field": "fn f(h:& H) -> i32\n    eat(^h.t)\n",
    "deref": "fn f(t:& T) -> i32\n    eat(^*t)\n",
    "receiver": "fn f(t:& T) -> i32\n    ^t.burn()\n",
}

GENERIC_MOVES = {
    "fn": "fn g<X>(p: *X) -> X\n    ^*p\n\nfn f(r: *T) -> T\n    g<T>(r)\n",
    "impl": ("struct B<X>\n    p: *X\n\nimpl<X> B<X>\n    fn first(self: @B<X>) -> X\n"
             "        ^*self.p\n\nfn f(r: *T) -> T\n    let b = B<T> { p: r }\n    b.first()\n"),
}

# What stays legal around a move-only value.
NOT_MOVES = {
    "copy_field": "fn f(h: {H}) -> i32\n    h.n\n",
    "field_of_the_field": "fn f(h: {H}) -> i32\n    h.t.id\n",
    "lent_receiver": "fn f(r: {T}) -> i32\n    r.look()\n",
    # ... and `(*r).look()` lends the pointee: nothing is copied (LARB R9).
    "deref_lent_receiver": "fn f(r: {T}) -> i32\n    (*r).look()\n",
    "field_lent_receiver": "fn f(h: {H}) -> i32\n    h.t.look()\n",
    "borrow_the_field": "fn g(t: @T) -> i32\n    t.id\n\nfn f(h: {H}) -> i32\n    g(@h.t)\n",
    "deref_read": "fn f(r: {T}) -> i32\n    (*r).id\n",
    "pass_it_on": "fn g(t: @T) -> i32\n    t.id\n\nfn f(r: {T}) -> i32\n    g(r)\n",
    # A match through a reference reads: it takes nothing from the owner.
    "match_deref": "fn g(e: E) -> i32\n    0\n\nfn f(r: {T}) -> i32\n    match (*r).id\n        4 => 4\n        _ => 0\n",
}

# `r as T` is the plain slot's mistake when T is move-only: the
# cast would copy the value out, and both owners drop it. Where the cast lands
# doesn't matter, so one site is enough for each kind of reference.
CAST_MOVES = {
    "let_shared": "fn f(r: @T) -> i32\n    let d: T = ^r as T\n    d.id\n",
    "let_mutable": "fn f(r: @&T) -> i32\n    let d: T = ^r as T\n    d.id\n",
    "let_pointer": "fn f(r: *T) -> i32\n    let d: T = ^r as T\n    d.id\n",
    "argument": "fn f(r: @T) -> i32\n    eat(^r as T)\n",
}

# ... and what stays legal: `n * 10 + DROPS` from main.
CAST_CONTROLS = {
    # Two by-value types: the cast moves `t`, so one drop.
    "value_to_value": ("fn f() -> i32\n    var t = T { id: 4 }\n    let d: T = t as T\n    d.id\n\n"
                       "pub fn main() -> i32\n    let n = f()\n    n * 10 + DROPS\n", 41),
    # To a pointer type: still a reference, nothing is copied or dropped.
    "to_pointer": ("fn f(r: @T) -> i32\n    let p = r as *T\n    p.id\n\n"
                   "pub fn main() -> i32\n    var t = T { id: 4 }\n    let n = f(@t)\n    n * 10 + DROPS\n", 40),
}

# A copy type reads through the cast; only a move-only one is this rule.
# `r as C` with C copy reads the referent: `d` is a copy, so a
# later write through `r` leaves it at 4.  ritz1 stored the reference's i64 as
# the `%C` and clang refused the IR.  `{W}` writes through `r` where it can.
COPY_CASTS = {
    "shared": ("@C", "", "@c"),
    "mutable": ("@&C", "    r.x = 9\n", "@&c"),
    "pointer": ("*C", "    *r = C { x: 9 }\n", "@c"),
}
COPY_CAST = ("fn f(r: {R}) -> i32\n    let d: C = r as C\n{W}    d.x\n\n"
             "pub fn main() -> i32\n    var c = C { x: 4 }\n    f({A})\n")
# Where else the cast's `C` lands, and the by-value cast it shares a path with.
COPY_CAST_SITES = {
    "untyped_let": "fn f(r: @C) -> i32\n    let d = r as C\n    d.x\n",
    "argument": "fn f(r: @C) -> i32\n    val(r as C)\n",
    "return": "fn g(r: @C) -> C\n    return r as C\n\nfn f(r: @C) -> i32\n    g(r).x\n",
    "by_value": "fn f(r: @C) -> i32\n    let c: C = *r\n    let d: C = c as C\n    d.x\n",
}

# `as` between two different structs, by value or through a reference, is a
# located refusal at the `as` (LARB R72).  ritz0 copied by value
# and, through a reference, bound `d` to the pointer with C's fields; ritz1
# emitted IR clang refused.  `@` and `*` take one path in ritz0, so one row each
# for a value and a reference; `@&` adds nothing.
STRUCT_CASTS = {
    "by_value": "fn f(c: C) -> i32\n    let d: D = c ^as D\n    d.x\n",
    "shared": "fn f(r: @C) -> i32\n    let d: D = r ^as D\n    d.x\n",
    "pointer": "fn f(r: *C) -> i32\n    let d: D = r ^as D\n    d.x\n",
}
STRUCT_D = "struct D\n    x: i32\n\n"
STRUCT_CAST_ERROR = "cannot cast `C` to `D`: `as` doesn't convert between structs: build a `D` from the fields"
# What R72 leaves legal: an address to another pointer type.
ADDR_AS_OTHER_POINTER = ("fn f(r: *D) -> i32\n    r.x\n\npub fn main() -> i32\n"
                         "    var c = C { x: 4 }\n    f(@c as *D)\n")

MATCHES = {
    "deref": "fn f(e: {E}) -> i32\n    match *e\n        V(t) => 4\n        N => 0\n",
    "field": "fn f(w: {W}) -> i32\n    match w.e\n        V(t) => 4\n        N => 0\n",
}
ES = {"shared": "@E", "mutable": "@&E", "pointer": "*E"}
WS = {"shared": "@Y", "mutable": "@&Y", "pointer": "*Y"}

GENERIC_COPY = "fn g<X>(p: *X) -> X\n    *p\n\npub fn main() -> i32\n    var n: i32 = 3\n    g<i32>(@n)\n"

# A pointer as an integer is a different question: this rule leaves it alone.
INT_CONTROLS = {
    "pointer_of_another_width": ("fn a(n: i64) -> i32\n    0\n\npub fn main() -> i32\n"
                                 "    var b: i32 = 3\n    let p: *i32 = @b\n    a(p)\n    b\n", 3),
}

# Two instances of one enum: `Some` means whichever the slot says, and the
# other instance's payload is no reason to refuse it (angelo's font registry).
TWO_INSTANCES = """\
import ritzlib.option

struct C
    x: i32

fn by_ref(r: @C) -> Option<@C>
    return Some(r)

fn by_value(c: C) -> Option<C>
    return Some(c)

pub fn main() -> i32
    var c = C { x: 3 }
    by_value(c)
    by_ref(@c)
    c.x
"""

PTR_READ = MOVE + """\
import ritzlib.ptr

fn f() -> i32
    # Raw storage for one T: an array of T needs an initialiser (LARB R39).
    var a: [1]i32
    var t = T { id: 5 }
    write_slot(@a as *T, @t)
    let n = eat(ptr_read<T>(@a as *T))
    return n

fn write_slot(d: *T, s: *T)
    let dp: *u8 = d as *u8
    let sp: *u8 = s as *u8
    var i: i64 = 0
    while i < sizeof(T)
        *(dp + i) = *(sp + i)
        i = i + 1

pub fn main() -> i32
    let n = f()
    return n * 10 + DROPS
"""


def _emit(compiler, path, ll, work):
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        return run_ritz0([str(path), "-o", str(ll)], cwd=work, env=env, timeout=300)
    binary = RITZ1_BUILD / compiler
    # Never skip: the gate builds both ritz1 binaries before pytest.
    assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
    return subprocess.run([str(binary), str(path), "-o", str(ll)], cwd=work, env=env,
                          capture_output=True, text=True, timeout=300)


def _compile(compiler, tmp_path, name, src):
    batching.per_row()
    work = tmp_path / f"{name}_{compiler}"
    work.mkdir()
    path = work / "main.ritz"
    path.write_text(src)
    ll = work / "main.ll"
    return _emit(compiler, path, ll, work), ll, work


def _link(compiler, ll, work):
    exe = work / "main"
    cmd = ["clang", "--target=x86_64-unknown-linux-gnu", str(ll), "-o", str(exe), "-nostdlib", "-no-pie"]
    if compiler != "ritz0":
        cmd.insert(1, str(RITZ_START))
    return fast_link.clang(cmd, cwd=work, capture_output=True, text=True), exe


def _batch_build(compiler, path, work):
    """batching.run's `build`: compile and link a batch the way `_run` does a row."""
    ll = work / "main.ll"
    comp = _emit(compiler, path, ll, work)
    if comp.returncode != 0 or not ll.exists():
        return False, comp.stdout + comp.stderr, None
    link, exe = _link(compiler, ll, work)
    return link.returncode == 0, link.stderr, exe


def _batch_compile(compiler, path, work):
    comp = _emit(compiler, path, work / "main.ll", work)
    return comp.returncode, comp.stdout + comp.stderr


def _run(compiler, tmp_path, name, src):
    got = batching.run(compiler, src, _batch_build, compile=_batch_compile)  # None unless batched
    if got is not None:
        return got
    comp, ll, work = _compile(compiler, tmp_path, name, src)
    out = comp.stdout + comp.stderr
    assert comp.returncode == 0 and ll.exists(), f"{compiler} refused {name}:\n{src}\n{out[-2000:]}"
    link, exe = _link(compiler, ll, work)
    assert link.returncode == 0, f"{compiler}: {name} would not link:\n{link.stderr[-2000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


def _located(text):
    """`text` without its `^`, and where the `^` was as `line:col`."""
    before = text[:text.index("^")]
    line = before.count("\n") + 1
    return text.replace("^", "", 1), f"{line}:{len(before) - before.rfind(chr(10))}"


def _assert_refused(compiler, tmp_path, name, marked, message):
    src, where = _located(marked)
    got = batching.refused(compiler, src, _batch_compile, at=tuple(map(int, where.split(":"))))
    if got is not None:  # This row's diagnostics from its chunk's batch
        out, where = got
    else:
        comp, ll, _ = _compile(compiler, tmp_path, name, src)
        out = comp.stdout + comp.stderr
        assert comp.returncode != 0, f"{compiler} accepted {name}:\n{src}"
        assert not ll.exists()
    found = re.findall(r"main\.ritz:(\d+:\d+): (?:error: )?(.*)", out)
    # A parse diagnostic may end with `; expected one of: ...`;
    # the row pins the message, not the grammar's FIRST set.
    found = [(at, msg.split("; expected ")[0]) for at, msg in found]
    assert (where, message) in found, f"{compiler}: {name}, wanted {where}:\n{src}\n{out[-2000:]}"


def _main(body, entry):
    return f"{body}\npub fn main() -> i32\n{entry}"


CALL_F = "    var c = C { x: 3 }\n    0\n"
CALL_T = "    0\n"


def _ids(table):
    return sorted(table)


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("ref", _ids(REFS))
@pytest.mark.parametrize("site", _ids(SLOTS))
def test_reference_into_a_by_value_slot(tmp_path, compiler, site, ref):
    body = SLOTS[site].replace("{R}", REFS[ref])
    _assert_refused(compiler, tmp_path, f"{site}_{ref}", COPY + _main(body, CALL_F), REF_INTO_VALUE)


def _shape_params():
    for shape in _ids(SHAPES):
        for compiler in COMPILERS:
            gap = SHAPE_GAPS.get(shape) if compiler != "ritz0" else None
            marks = [pytest.mark.xfail(strict=True, reason=f"AGAST #{gap}")] if gap else []
            yield pytest.param(shape, compiler, marks=marks)


@pytest.mark.parametrize("shape,compiler", list(_shape_params()))
def test_every_shape_of_reference_is_refused(tmp_path, compiler, shape):
    _assert_refused(compiler, tmp_path, shape, COPY + _main(SHAPES[shape], CALL_F), REF_INTO_VALUE)


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("site", _ids(ADDR_SLOTS))
def test_address_of_into_a_by_value_slot(tmp_path, compiler, site):
    _assert_refused(compiler, tmp_path, site, COPY + _main(ADDR_SLOTS[site], CALL_F), ADDR_INTO_VALUE)


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("site", _ids(UFCS_SLOTS))
def test_a_ritzlib_method_argument_is_a_by_value_slot(tmp_path, compiler, site):
    body, message = UFCS_SLOTS[site]
    _assert_refused(compiler, tmp_path, f"ufcs_{site}", UFCS + _main(body, CALL_F), message)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_ritzlib_method_argument_read_right_compiles(tmp_path, compiler):
    """The rows above, with `*r` and no `@`. Compiled, not linked: gvec and
    string need ritzlib.memory's objects, which only build.py links."""
    comp, ll, work = _compile(compiler, tmp_path, "ufcs_reads", UFCS + _main(UFCS_READS, CALL_F))
    assert comp.returncode == 0 and ll.exists(), (comp.stdout + comp.stderr)[-2000:]
    cc = subprocess.run(["clang", "-c", "--target=x86_64-unknown-linux-gnu", str(ll), "-o", str(work / "main.o")],
                        capture_output=True, text=True)
    assert cc.returncode == 0, cc.stderr[-2000:]


def _read_params():
    for site in _ids(READS):
        for ref in _ids(REFS):
            for compiler in COMPILERS:
                gap = READ_GAPS.get(site) if compiler != "ritz0" else None
                marks = [pytest.mark.xfail(strict=True, reason=f"AGAST #{gap}")] if gap else []
                yield pytest.param(site, ref, compiler, marks=marks)


@pytest.mark.parametrize("site,ref,compiler", list(_read_params()))
def test_copy_type_reads_through_a_reference(tmp_path, compiler, site, ref):
    body, want = READS[site]
    arg = "@&c" if ref == "mutable" else "@c"
    entry = f"    var c = C {{ x: 3 }}\n    f({arg})\n"
    src = COPY + _main(body.replace("{R}", REFS[ref]), entry)
    assert _run(compiler, tmp_path, f"{site}_{ref}", src) == want


# Every level read: param + local + field, 7 each.
PTR_PTR_READS = COPY + """\
struct H
    r: @**i32

fn param(r: @**i32) -> i32
    ***r

fn field(h: @H) -> i32
    ***h.r

pub fn main() -> i32
    var x: i32 = 7
    var p: *i32 = @&x
    var q: **i32 = @&p
    let r: @**i32 = @q
    let n: i32 = ***r
    let h = H { r: @q }
    param(@q) + n + field(@h)
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_every_level_of_a_reference_to_a_ptr_ptr_reads(tmp_path, compiler):
    assert _run(compiler, tmp_path, "ptr_ptr_reads", PTR_PTR_READS) == 21


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("ref", _ids(TS))
@pytest.mark.parametrize("site", _ids(MOVES))
def test_move_out_of_a_reference(tmp_path, compiler, site, ref):
    body = MOVES[site].replace("{T}", TS[ref]).replace("{H}", HS[ref])
    _assert_refused(compiler, tmp_path, f"{site}_{ref}", MOVE + _main(body, CALL_T), MOVE_OUT_OF_REF)


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("site", _ids(POINTER_MOVES))
def test_move_out_through_a_raw_pointer(tmp_path, compiler, site):
    _assert_refused(compiler, tmp_path, site, MOVE + _main(POINTER_MOVES[site], CALL_T), MOVE_OUT_OF_REF)


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("site", _ids(LENT_MOVES))
def test_move_out_of_a_lent_param(tmp_path, compiler, site):
    _assert_refused(compiler, tmp_path, site, MOVE + _main(LENT_MOVES[site], CALL_T), MOVE_OUT_OF_REF)


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("site", _ids(GENERIC_MOVES))
def test_move_out_is_judged_per_instance(tmp_path, compiler, site):
    _assert_refused(compiler, tmp_path, site, MOVE + _main(GENERIC_MOVES[site], CALL_T), MOVE_OUT_OF_REF)


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("site", _ids(CAST_MOVES))
def test_a_cast_does_not_copy_a_move_only_value_out(tmp_path, compiler, site):
    _assert_refused(compiler, tmp_path, site, MOVE + _main(CAST_MOVES[site], CALL_T), REF_INTO_VALUE)


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", _ids(CAST_CONTROLS))
def test_casts_that_copy_nothing_out(tmp_path, compiler, name):
    src, want = CAST_CONTROLS[name]
    assert _run(compiler, tmp_path, name, MOVE + src) == want


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("ref", _ids(COPY_CASTS))
def test_a_copy_type_cast_from_a_reference_is_not_this_rule(tmp_path, compiler, ref):
    r, write, arg = COPY_CASTS[ref]
    src = COPY + COPY_CAST.replace("{R}", r).replace("{W}", write).replace("{A}", arg)
    assert _run(compiler, tmp_path, f"copy_cast_{ref}", src) == 4


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("site", _ids(COPY_CAST_SITES))
def test_a_copy_type_cast_lands_as_the_referent(tmp_path, compiler, site):
    entry = "    var c = C { x: 4 }\n    f(@c)\n"
    assert _run(compiler, tmp_path, f"copy_cast_{site}", COPY + _main(COPY_CAST_SITES[site], entry)) == 4


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("site", _ids(STRUCT_CASTS))
def test_as_between_two_structs_is_refused(tmp_path, compiler, site):
    src = COPY + STRUCT_D + _main(STRUCT_CASTS[site], CALL_F)
    _assert_refused(compiler, tmp_path, f"struct_cast_{site}", src, STRUCT_CAST_ERROR)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_address_as_another_struct_pointer_stays_legal(tmp_path, compiler):
    assert _run(compiler, tmp_path, "addr_as_other_pointer", COPY + STRUCT_D + ADDR_AS_OTHER_POINTER) == 4


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_generic_read_is_fine_at_a_copy_type(tmp_path, compiler):
    assert _run(compiler, tmp_path, "generic_copy", GENERIC_COPY) == 3


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("ref", _ids(TS))
@pytest.mark.parametrize("site", _ids(NOT_MOVES))
def test_reads_that_leave_the_owner_alone(tmp_path, compiler, site, ref):
    body = NOT_MOVES[site].replace("{T}", TS[ref]).replace("{H}", HS[ref])
    amp = "@&" if ref == "mutable" else "@"
    arg = f"{amp}h" if "{H}" in NOT_MOVES[site] else f"{amp}h.t"
    entry = f"    var h = H {{ t: T {{ id: 4 }}, n: 4 }}\n    f({arg})\n"
    assert _run(compiler, tmp_path, f"{site}_{ref}", MOVE + _main(body, entry)) == 4


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("ref", _ids(ES))
@pytest.mark.parametrize("site", _ids(MATCHES))
def test_a_match_through_a_reference_reads(tmp_path, compiler, site, ref):
    amp = "@&" if ref == "mutable" else "@"
    body = MATCHES[site].replace("{E}", ES[ref]).replace("{W}", WS[ref])
    arg = f"{amp}y" if site == "field" else f"{amp}y.e"
    entry = f"    var y = Y {{ e: E.V(T {{ id: 4 }}) }}\n    f({arg})\n"
    src = MOVE + "struct Y\n    e: E\n\n" + _main(body, entry)
    assert _run(compiler, tmp_path, f"{site}_{ref}", src) == 4


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", _ids(INT_CONTROLS))
def test_a_pointer_as_an_integer_is_not_this_rule(tmp_path, compiler, name):
    src, want = INT_CONTROLS[name]
    assert _run(compiler, tmp_path, name, src) == want


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_pointer_to_another_type_is_not_this_rule(tmp_path, compiler):
    """`*r` wouldn't help, so the error must not say it would."""
    src = COPY + "struct D\n    x: i32\n\nfn f(r: *D) -> i32\n    val(r)\n\npub fn main() -> i32\n    0\n"
    comp, _, _ = _compile(compiler, tmp_path, "another", src)
    assert REF_INTO_VALUE not in comp.stdout + comp.stderr


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_payload_is_judged_by_its_own_instance(tmp_path, compiler):
    comp, ll, _ = _compile(compiler, tmp_path, "two_instances", TWO_INSTANCES)
    assert comp.returncode == 0, (comp.stdout + comp.stderr)[-2000:]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_ptr_read_hands_the_caller_ownership(tmp_path, compiler):
    """5 read, and two drops: the one `eat` took and `t` itself.

    Built as a package, not a lone .ll: ptr_read copies with ritzlib.str's
    memcpy (AGAST #3452), which only a package build links."""
    assert _build_package_and_run(compiler, tmp_path, "ptr_read", PTR_READ) == 52


def _build_package_and_run(compiler, tmp_path, name, src):
    """Build `src` with build.py, which links the ritzlib modules it imports."""
    pkg = tmp_path / f"{name}_{compiler}"
    (pkg / "src").mkdir(parents=True)
    (pkg / "src" / "main.ritz").write_text(src)
    (pkg / "ritz.toml").write_text(f'[package]\nname = "{name}"\nversion = "0.1.0"\n')
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    proc = subprocess.run(["python3", str(RITZ_ROOT / "build.py"), "build", str(pkg),
                           "--no-cache", "--compiler", compiler],
                          cwd=RITZ_ROOT, env=env, capture_output=True, text=True, timeout=600)
    exe = pkg / "build" / "debug" / name
    assert proc.returncode == 0 and exe.exists(), \
        f"{compiler} failed to build {name}:\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
