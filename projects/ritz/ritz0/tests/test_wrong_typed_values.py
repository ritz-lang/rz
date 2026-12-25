"""A value of the wrong type is refused in the same words by all three
compilers, whatever shape the value or its slot has: a pointer read from a Vec
or unwrapped from an Option, an `if` or a `match`, a slot three pointers deep, a
target in parentheses, a variant constructor.

Each row is `fn g(sig)` and its body; the `^` marks the line and column every
compiler reports the refusal at.  The rows of a plain value in a plain slot are
test_type_mismatch_wording.py's.
"""

import re

import pytest

from test_ref_into_value import COMPILERS, _assert_refused, _compile, _located, _run
from test_type_mismatch_wording import OTHER_REFERENT, P_TO_I64, Q_TO_P, STORES

SHAPES = STORES + """\
struct Views
    v: Vec<*u8>
    b: *u8

enum Mine
    Nothing
    Full(i64)

var GI: i64 = 0

fn bytes(s: [u8]) -> i64
    0

fn view(s: StrView) -> i64
    0

fn whole(s: P) -> i64
    0

fn num(n: i64) -> i64
    0

fn raw(p: *u8) -> i64
    0

fn structs(p: *P) -> i64
    0

fn rbytes(s: @[u8]) -> i64
    0

fn mbytes(s: @&[u8]) -> i64
    0

fn rwhole(p: @P) -> i64
    0

fn rview(s: @StrView) -> i64
    0

fn opt_u8() -> Option<*u8>
    None

fn opt_p() -> Option<*P>
    None

fn res_u8() -> Result<*u8, i32>
    Err(1)

fn pi() -> *i64
    null

fn ppi() -> **i64
    null

fn pppp() -> ***P
    null

fn same(r: @&i64) -> @&i64
    r

"""


def _shape(sig, *body):
    return (SHAPES + f"fn g({sig})\n" + "".join(f"    {line}\n" for line in body)
            + "\nfn main() -> i32\n    0\n")


def _is_a(fn, declared, what, param="s"):
    return (f"argument 1 of `{fn}` has the wrong type: parameter `{param}` is declared "
            f"`{declared}` but its argument is {what}")


BYTES = _is_a("bytes", "Span$u8", "a pointer")
RBYTES = _is_a("rbytes", "@Span$u8", "a `*u8`")
THROUGH_POINTER = ("a reference or pointer doesn't fit a by-value slot: write `*` to read "
                   "through it")
VALUE_IN_REFERENCE = "a value doesn't fit a reference slot: write `@x` to borrow it"
SHARED_WRITE = "cannot write through an `@T`: make it `@&T`"
P_TO_PP = "cannot store P to **P: mismatching types"
NO_ENUM_CONTEXT = ("variant constructor has no enum context: the parameter or slot it goes "
                   "into is not an Option/Result")

# A pointer out of a Vec, a Span or an Option into a by-value slot.
HELD_POINTERS = {
    "vec_into_span": ("v: @Vec<*u8>", "bytes(^v[0])", BYTES),
    "vec_local_into_span": ("k: i64", "var v = vec_new<*u8>()", "bytes(^v[0])", BYTES),
    "vec_field_into_span": ("h: @Views", "bytes(^h.v[0])", BYTES),
    "vec_offset_into_span": ("v: @Vec<*u8>", "bytes(^v[0] + 1)", BYTES),
    "span_into_span": ("v: Span<*u8>", "bytes(^v[0])", BYTES),
    "vec_deep_into_span": ("v: @Vec<**u8>", "bytes(^v[0])", BYTES),
    "vec_into_view": ("v: @Vec<*u8>", "view(^v[0])", _is_a("view", "StrView", "a pointer")),
    "vec_into_struct": ("v: @Vec<*u8>", "whole(^v[0])", _is_a("whole", "P", "a pointer")),
    "vec_of_structs_into_span": ("v: @Vec<*P>", "bytes(^v[0])", BYTES),
    "vec_of_structs_into_struct": ("v: @Vec<*P>", "whole(^v[0])", THROUGH_POINTER),
    "vec_let": ("v: @Vec<*u8>", "^let s: [u8] = v[0]", "cannot initialize Span<u8> with *u8"),
    "vec_into_i32": ("v: @Vec<*u8>", "^var n: i32 = v[0]", "cannot initialize i32 with *u8"),
    "vec_store": ("v: @&Vec<*u8>", "^v[0] = mk()", "cannot store P to *u8: mismatching types"),
    "unwrap_into_span": ("o: Option<*u8>", "bytes(^o.unwrap())", BYTES),
    "unwrap_call_into_span": ("k: i64", "bytes(^opt_u8().unwrap())", BYTES),
    "unwrap_result_into_span": ("k: i64", "bytes(^res_u8().unwrap())", BYTES),
    "unwrap_into_struct": ("k: i64", "whole(^opt_p().unwrap())", THROUGH_POINTER),
    "unwrap_let": ("o: Option<*u8>", "^let s: [u8] = o.unwrap()",
                   "cannot initialize Span<u8> with *u8"),
}

# A pointer to a scalar or a pointer into a reference to a struct.
SCALAR_POINTERS = {
    "param": ("p: *u8", "rbytes(^p)", RBYTES),
    "literal": ("k: i64", 'rbytes(^c"a")', RBYTES),
    "offset": ("p: *u8", "rbytes(^p + 1)", RBYTES),
    "field": ("h: @Views", "rbytes(^h.b)", RBYTES),
    "vec": ("v: @Vec<*u8>", "rbytes(^v[0])", RBYTES),
    "unwrap": ("o: Option<*u8>", "rbytes(^o.unwrap())", RBYTES),
    "arms": ("p: *u8, k: i64", "rbytes(^if k > 0 then p else p)", RBYTES),
    "reference": ("p: @u8", "rbytes(^p)", _is_a("rbytes", "@Span$u8", "a `@u8`")),
    "into_mut": ("p: *u8", "mbytes(^p)", _is_a("mbytes", "@&Span$u8", "a `*u8`")),
    "into_view": ("p: *u8", "rview(^p)", _is_a("rview", "@StrView", "a `*u8`")),
    "into_struct": ("p: *i64", "rwhole(^p)", _is_a("rwhole", "@P", "a `*i64`", "p")),
    "pointer_to_pointer": ("p: **P", "rwhole(^p)", _is_a("rwhole", "@P", "a `**P`", "p")),
}

# An `if` or a `match` as the value.
ARMS = {
    "local": ("k: i64", "var n: i64 = 0", "^n = if k > 0 then mk() else mk()",
              "cannot assign to `n`: " + P_TO_I64),
    "global": ("k: i64", "^GI = if k > 0 then mk() else mk()",
               "cannot assign to `GI`: " + P_TO_I64),
    "scalar_place": ("p: *i64, k: i64", "^*p = if k > 0 then mk() else mk()", P_TO_I64),
    "struct_place": ("p: *P, k: i64", "^*p = if k > 0 then 1 else 2",
                     "cannot store i64 to P: mismatching types"),
    "other_struct_place": ("p: *P, k: i64", "^*p = if k > 0 then mq() else mq()", Q_TO_P),
    "element": ("p: *P, k: i64", "^p[0] = if k > 0 then mq() else mq()", Q_TO_P),
    "field": ("h: @&H, k: i64", "^h.n = if k > 0 then mk() else mk()",
              "cannot assign to field `n`: " + P_TO_I64),
    "struct_field": ("h: @&H, k: i64", "^h.s = if k > 0 then mq() else mq()",
                     "field `s` is declared `P` but the value assigned is a `Q`"),
    "struct_local": ("k: i64", "var c: P = mk()", "^c = if k > 0 then mq() else mq()",
                     "`c` is declared `P` but the value assigned is a `Q`"),
    "float_into_int": ("p: *i64, k: i64", "^*p = if k > 0 then 1.5 else 2.5",
                       "cannot assign f64 to i64"),
    "struct_into_float": ("p: *f64, k: i64", "^*p = if k > 0 then mk() else mk()",
                          "cannot store P to f64: mismatching types"),
    "pointer_into_int": ("p: *i32, q: *P, k: i64", "^*p = if k > 0 then q else q",
                         "cannot assign *P to i32"),
    "null_into_int": ("p: *i64, k: i64", "^*p = if k > 0 then null else null",
                      "cannot assign null to i64"),
    "null_into_struct": ("p: *P, k: i64", "^*p = if k > 0 then null else null",
                         "cannot store null to P: mismatching types"),
    "enum_into_int": ("p: *i64, k: i64", "^*p = if k > 0 then E.A else E.B",
                      "expected i64, found enum 'E'; convert with `as`"),
    "enum_into_struct": ("p: *P, k: i64", "^*p = if k > 0 then E.A else E.B",
                         "cannot store E to P: mismatching types"),
    "blocks": ("p: *i64, k: i64", "^*p = if k > 0", "    let c = mk()", "    c", "else",
               "    mk()", P_TO_I64),
    "nested": ("p: *i64, k: i64",
               "^*p = if k > 0 then (if k > 1 then mk() else mk()) else mk()", P_TO_I64),
    "match": ("p: *i64, k: i64", "^*p = match k", "    0 => mk()", "    _ => mk()", P_TO_I64),
    "match_binding": ("p: *i64, o: Option<P>", "^*p = match o", "    Some(c) => c",
                      "    None => mk()", P_TO_I64),
    "match_leaves_first": ("p: *i64, o: Option<P>", "^*p = match o", "    None => return",
                           "    Some(c) => c", P_TO_I64),
    "let": ("k: i64", "^let n: i64 = if k > 0 then mk() else mk()",
            "`n` is declared `i64` but its initialiser has type `P`"),
    "let_struct": ("k: i64", "^let n: P = if k > 0 then mq() else mq()",
                   "`n` is declared `P` but its initialiser is a `Q`"),
    "let_int_into_struct": ("k: i64", "^let n: P = if k > 0 then 1 else 2",
                            "`n` is declared `P` but its initialiser has type `i64`"),
    "let_float_into_int": ("k: i64", "^let n: i64 = if k > 0 then 1.5 else 2.5",
                           "cannot initialize i64 with f64"),
    "let_null_into_int": ("k: i64", "^let n: i64 = if k > 0 then null else null",
                          "cannot initialize i64 with null"),
    "let_match": ("k: i64", "^let n: i64 = match k", "    0 => mk()", "    _ => mk()",
                  "`n` is declared `i64` but its initialiser has type `P`"),
    "argument": ("k: i64", "num(^if k > 0 then mk() else mk())",
                 _is_a("num", "i64", "a `P`", "n")),
    "struct_argument": ("k: i64", "whole(^if k > 0 then mq() else mq())",
                        "parameter `s` is declared `P` but its argument is a `Q`"),
    "literal_field": ("k: i64", "let q = Q { n: ^if k > 0 then mk() else mk() }",
                      "field `n` of `Q` is `i64`, not `P`"),
}

# A slot that is itself a pointer to a pointer.
DEEP_SLOTS = {
    "struct": ("r: ***P", "^*r = mk()", P_TO_PP),
    "struct_element": ("r: ***P", "^r[0] = mk()", P_TO_PP),
    "struct_into_scalar": ("r: ***i64", "^*r = mk()", "cannot store P to **i64: mismatching types"),
    "struct_deeper": ("r: ****P", "^*r = mk()", "cannot store P to ***P: mismatching types"),
    "float": ("r: ***P, f: f64", "^*r = f", "cannot store f64 to **P: mismatching types"),
    "text": ("r: ***P", '^*r = "a"', "cannot store StrView to **P: mismatching types"),
    "narrow_int": ("r: ***P, n: i32", "^*r = n", "cannot assign i32 to **P"),
    "one_level_short": ("r: ***P, q: *P", "*r = ^q", VALUE_IN_REFERENCE),
    "one_level_short_scalar": ("r: ***i64, q: *i64", "*r = ^q", VALUE_IN_REFERENCE),
    "one_level_short_element": ("r: ***P, q: *P", "r[0] = ^q", VALUE_IN_REFERENCE),
    "one_level_short_deeper": ("r: ****P, q: **P", "*r = ^q", VALUE_IN_REFERENCE),
    "other_struct": ("r: ***P, q: **Q", "*r = ^q", OTHER_REFERENT),
    "other_struct_short": ("r: ***P, q: *Q", "*r = ^q", OTHER_REFERENT),
    "other_scalar": ("r: ***P, q: **i64", "*r = ^q", OTHER_REFERENT),
    "local": ("k: i64", "var x: **P = null", "^x = mk()", "cannot assign to `x`: " + P_TO_PP),
    "local_other_struct": ("q: **Q", "var x: **P = null", "x = ^q", OTHER_REFERENT),
    "local_deeper_value": ("q: ***P", "var x: **P = null", "x = ^q", OTHER_REFERENT),
    "local_narrow_int": ("n: i32", "var x: **P = null", "^x = n", "cannot assign i32 to **P"),
    "let": ("k: i64", "^let x: **P = mk()", "cannot initialize **P with P"),
}

# A pointer an unannotated `let` took from what gave it.
INFERRED_POINTERS = {
    "call": ("k: i64", "let q = pi()", "^*q = mk()", P_TO_I64),
    "call_two_levels": ("k: i64", "let q = ppi()", "^*q = mk()",
                        "cannot store P to *i64: mismatching types"),
    "call_two_levels_through": ("k: i64", "let q = ppi()", "^**q = mk()", P_TO_I64),
    "call_two_levels_float": ("k: i64", "let q = ppi()", "^**q = 1.5",
                              "cannot assign f64 to i64"),
    "call_three_levels": ("k: i64", "let q = pppp()", "^*q = mk()", P_TO_PP),
    "call_three_levels_through": ("k: i64", "let q = pppp()", "**q = ^mk()", VALUE_IN_REFERENCE),
    "reference_call": ("k: @&i64", "let q = same(k)", "^*q = mk()", P_TO_I64),
    "reference_call_float": ("k: @&i64", "let q = same(k)", "^*q = 1.5",
                             "cannot assign f64 to i64"),
    "vec": ("v: @Vec<*i64>", "let q = v[0]", "^*q = mk()", P_TO_I64),
    "vec_of_structs": ("v: @Vec<*P>", "let q = v[0]", "^*q = mq()", Q_TO_P),
    "arms": ("k: i64", "let q = if k > 0 then pi() else pi()", "^*q = mk()", P_TO_I64),
}

# A target that starts with a parenthesis is reported at the parenthesis.
PARENTHESES = {
    "array": ("p: *[2]i64", "^(*p)[0] = mk()", P_TO_I64),
    "vec": ("p: *Vec<i64>", "^(*p)[0] = mk()", P_TO_I64),
    "deref": ("p: *i64", "^(*p) = mk()", P_TO_I64),
    "deref_offset": ("p: *P", "^(*(p + 1)) = mq()", Q_TO_P),
    "offset": ("p: *i64", "^(p + 1)[0] = mk()", P_TO_I64),
    "offset_field": ("p: *P", "^(p + 1).a = mk()", "cannot assign to field `a`: " + P_TO_I64),
    "field": ("p: *H", "^((*p).n) = mk()", "cannot assign to field `n`: " + P_TO_I64),
    "nested": ("p: *i64", "^((*p)) = mk()", P_TO_I64),
    "float": ("p: **i64", "^(*p)[0] = 1.5", "cannot assign f64 to i64"),
    # A write through an `@T` is reported at the place inside.
    "shared": ("r: @i64", "(^*r) = 1", SHARED_WRITE),
    "shared_element": ("r: @[2]i64", "(^*r)[0] = 1", SHARED_WRITE),
}

# `Some(v)` / `None` into a slot that is no Option.
CONSTRUCTORS = {
    "some_place": ("p: *i64", "*p = ^Some(1)", NO_ENUM_CONTEXT),
    "none_place": ("p: *i64", "*p = ^None", NO_ENUM_CONTEXT),
    "some_struct_place": ("p: *P", "*p = ^Some(1)", NO_ENUM_CONTEXT),
    "none_struct_place": ("p: *P", "*p = ^None", NO_ENUM_CONTEXT),
    "none_pointer_place": ("p: **P", "*p = ^None", NO_ENUM_CONTEXT),
    "some_element": ("p: *P", "p[0] = ^Some(1)", NO_ENUM_CONTEXT),
    "none_element": ("p: *i64", "p[0] = ^None", NO_ENUM_CONTEXT),
    "some_local": ("k: i64", "var n: i64 = 0", "n = ^Some(1)", NO_ENUM_CONTEXT),
    "none_struct_local": ("k: i64", "var c: P = mk()", "c = ^None", NO_ENUM_CONTEXT),
    "some_field": ("h: @&H", "h.n = ^Some(1)", NO_ENUM_CONTEXT),
    "none_struct_field": ("h: @&H", "h.s = ^None", NO_ENUM_CONTEXT),
    "some_let": ("k: i64", "let n: i64 = ^Some(1)", NO_ENUM_CONTEXT),
    "none_let": ("k: i64", "let n: i64 = ^None", NO_ENUM_CONTEXT),
    "some_struct_let": ("k: i64", "let c: P = ^Some(1)", NO_ENUM_CONTEXT),
    "some_argument": ("k: i64", "num(^Some(1))", NO_ENUM_CONTEXT),
    "none_struct_argument": ("k: i64", "whole(^None)", NO_ENUM_CONTEXT),
    "none_literal_field": ("k: i64", "let q = Q { n: ^None }", NO_ENUM_CONTEXT),
}

TABLES = {
    "held": HELD_POINTERS, "scalar_pointer": SCALAR_POINTERS, "arms": ARMS, "deep": DEEP_SLOTS,
    "inferred": INFERRED_POINTERS, "paren": PARENTHESES, "constructor": CONSTRUCTORS,
}


def _failures(rows, check):
    """What `check(name, row)` asserts of each row that fails it: every row is tried."""
    failed = []
    for name, row in rows.items():
        try:
            check(name, row)
        except AssertionError as wrong:
            failed.append(f"{name}: {wrong}")
    return "\n".join(failed)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("table", list(TABLES))
def test_wrong_typed_values_are_refused(compiler, table, tmp_path):
    def refused(name, row):
        sig, *body, message = row
        _assert_refused(compiler, tmp_path, name, _shape(sig, *body), message)

    assert not (wrong := _failures(TABLES[table], refused)), wrong


# Arms that don't agree are refused as that, and not by the slot too.
MIXED_ARMS = {
    "let_mixed_match": ("k: i64", "^let n: P = match k", "    0 => 1", "    _ => mk()",
                        "`n` is declared `P` but its initialiser has no single value type: its "
                        "match / if arms yield values that cannot be merged at that type"),
    "let_mixed_float": ("k: i64", "let n: i64 = ^if k > 0 then 1 else 2.5",
                        "match arms yield both an integer and a float value; write the integer "
                        "arm as a float (`0.0`) or annotate the binding"),
    "let_mixed_pointer": ("p: *u8, k: i64", "let n: P = if k > 0 then ^p else 1.5",
                          "cannot use a pointer as a float"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_arms_that_disagree_are_refused_once(compiler, tmp_path):
    def once(name, row):
        sig, *body, message = row
        src, where = _located(_shape(sig, *body))
        comp, _, _ = _compile(compiler, tmp_path, name, src)
        out = comp.stdout + comp.stderr
        assert re.findall(r"main\.ritz:(\d+:\d+): (?:error: )?(.*)", out) == [(where, message)], out

    assert not (wrong := _failures(MIXED_ARMS, once)), wrong


ACCEPTED = {
    "held_pointers": (
        "v: @Vec<*u8>, w: @Vec<*P>, x: @Vec<**u8>, o: Option<*u8>, m: Option<*P>",
        "raw(v[0])", "let a = v[0]", "raw(a)", "let b: u8 = *a", "let c = w[0]",
        "let d: i64 = c.a", "whole(*w[0])", "structs(w[0])", "let e = x[0]", "raw(*e)",
        "let f: *u8 = o.unwrap()", "structs(m.unwrap())", "let i: u8 = *v[0]", "raw(v[0] + 1)"),
    "reference_params": ("p: @[u8], q: *Span<u8>, s: Span<u8>, u: *u8, r: *P",
                         "rbytes(p)", "rbytes(q)", "rbytes(@s)", "rbytes(u as *Span<u8>)",
                         "rwhole(r)"),
    "deep_slots": ("r: ***P, q: **P, s: *P, t: ***P, n: i64", "*r = q", "**r = s", "*r = null",
                   "***r = mk()", "r[1] = q", "*r = *t", "**r = **t", "*r = n"),
    "deep_scalar_slots": ("r: ***i64, q: **i64, s: *i64", "*r = q", "**r = s", "***r = 5"),
    "inferred": ("k: @&i64", "let q = ppi()", "*q = pi()", "**q = 4", "let r = same(k)",
                 "*r = 5", "let s = pppp()", "*s = null", "***s = mk()"),
    "arms": ("p: *P, q: *i64, f: *f64, r: **P, o: Option<P>, k: i64",
             "*p = if k > 0 then mk() else mk()", "*q = if k > 0 then 1 else 2",
             "*f = if k > 0 then 1.5 else 2.5", "*r = if k > 0 then null else p",
             "*p = match o", "    Some(c) => c", "    None => return",
             "let n: P = if k > 0 then mk() else *p"),
    "enum_arms": ("p: *E, s: *S, o: *Option<i64>, k: i64", "*p = if k > 0 then E.A else E.B",
                  "*s = if k > 0 then One(1) else Two", "*o = if k > 0 then Some(1) else None"),
    "text_arms": ("p: *Span<u8>, q: *StrView, k: i64", '*p = if k > 0 then "a" else "b"',
                  '*q = if k > 0 then "a" else "b"'),
    "narrow_float_arms": ("p: *f32, k: i64", "*p = if k > 0 then 1.5 else 2.5"),
    "parentheses": ("p: *[2]i64, q: *i64, h: *H", "(*p)[0] = 5", "(*q) = 5", "(q + 1)[0] = 5",
                    "((*h).n) = 5", "(*p)[1] += 2"),
    "constructors": ("o: *Option<i64>, r: *Result<i64, i32>, m: *Mine", "*o = Some(4)",
                     "*o = None", "*r = Ok(1)", "*r = Err(2)", "*m = Full(3)", "*m = Nothing"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_values_of_the_slots_type_are_accepted(compiler, tmp_path):
    def accepted(name, row):
        assert _run(compiler, tmp_path, name, _shape(*row)) == 0

    assert not (wrong := _failures(ACCEPTED, accepted)), wrong


# Whole-value copies between places typed `*Option<i64>`, and stores at every
# depth of a `***i64`.
COPIES = """\
import ritzlib.option

fn sum(p: *Option<i64>, q: *Option<i64>) -> i64
    *p = *q
    let first: Option<i64> = *p
    p[1] = q[1]
    let second: Option<i64> = p[1]
    p[0] = *(q + 1)
    let third: Option<i64> = p[0]
    *p = q[2]
    let last: Option<i64> = *p
    first.unwrap_or(0) + second.unwrap_or(0) + third.unwrap_or(0) + last.unwrap_or(9)

fn main() -> i32
    var a: [3]Option<i64> = [None, None, None]
    var b: [3]Option<i64> = [Some(1), Some(20), None]
    var n: i64 = 0
    var m: i64 = 0
    var pn: *i64 = null
    var ppn: **i64 = null
    let r: ***i64 = @&ppn
    *r = @&pn
    **r = @&n
    ***r = 3
    **r = @&m
    ***r = 4
    return (sum(@&a[0], @&b[0]) + n + m) as i32
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_whole_values_are_copied_through_pointers(compiler, tmp_path):
    assert _run(compiler, tmp_path, "copies", COPIES) == 1 + 20 + 20 + 9 + 3 + 4


# A generic struct's `**T` field, at a pointer and as one of two parameters.
DEEP_FIELDS = """\
struct P
    a: i64

struct Deep<T>
    own: **T

struct Two<A, B>
    a: A
    b: **B

fn main() -> i32
    var v: u8 = 7
    var p: *u8 = @&v
    var pp: **u8 = @&p
    let d: Deep<*u8> = Deep<*u8> { own: @&pp }
    let t: Two<i32, u8> = Two<i32, u8> { a: 1, b: pp }
    var s = P { a: 5 }
    var q: *P = @&s
    let u: Two<u8, P> = Two<u8, P> { a: 1, b: @&q }
    let w: *P = *u.b
    (***d.own as i32) + (**t.b as i32) + (w.a as i32)
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_generics_deep_field_takes_its_own_type(compiler, tmp_path):
    assert _run(compiler, tmp_path, "deep_fields", DEEP_FIELDS) == 7 + 7 + 5


# Text and an `f32` out of an `if` or a `match`, into each kind of slot.
ARM_VALUES = """\
import ritzlib.strview

struct H
    f: f32
    s: Span<u8>
    v: StrView

fn n(s: Span<u8>) -> i64
    s.len

fn m(s: StrView) -> i64
    s.len

fn r(k: i64) -> Span<u8>
    if k > 0 then "a" else "bb"

fn r2(k: i64) -> StrView
    return if k > 0 then "a" else "bb"

fn r3(k: i64) -> Span<u8>
    return if k > 0 then "a" else "bb"

fn b(k: i64, s: Span<u8>, v: StrView) -> StrView
    let z: Span<u8> = if k > 0 then s else "a"
    let y: Span<u8> = if k > 0 then "a" else s
    let x: StrView = if k > 0 then v else "a"
    let w: StrView = match k
        0 => "a"
        _ => v
    if z.len + y.len == 2
        return x
    w

fn main() -> i32
    let k: i64 = 0
    var h: H = H { f: 1.0, s: if k > 0 then "a" else "bb", v: if k > 0 then "a" else "bb" }
    let y: Span<u8> = if k > 0 then "a" else "bb"
    let z: StrView = if k > 0 then "a" else "bb"
    var total: i64 = y.len + z.len + h.s.len + h.v.len
    h.s = if k > 0 then "a" else "bb"
    h.v = if k > 0 then "a" else "bb"
    let p: *Span<u8> = @&h.s
    *p = if k > 0 then "a" else "bb"
    total += h.s.len + h.v.len
    let f: *f32 = @&h.f
    *f = if k > 0 then 1.5 else 2.5
    f[0] = if k > 0 then 1.5 else 2.5
    var a: [2]Span<u8> = ["", ""]
    a[0] = if k > 0 then "a" else "bb"
    total += n(if k > 0 then "a" else "bb") + m(if k > 0 then "a" else "bb") + a[0].len
    total += r(k).len + r2(k).len + r3(k).len + h.s.len
    total += b(k, "xx", "yy").len
    (total as i32) + (h.f as i32)
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_arms_text_or_float_fills_its_slot(compiler, tmp_path):
    assert _run(compiler, tmp_path, "arm_values", ARM_VALUES) == 12 + 6 + 8 + 1 + 2
