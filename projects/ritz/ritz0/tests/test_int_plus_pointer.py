"""`i + p` is the pointer `p + i` is (LANGUAGE_SPEC §7.1), on every compiler.

ritz0 swaps the operands before it scales, so each row holds ritz1 to it: the
stride, the width a load or store through the sum has, and what an inferred
`let` holds.  The operands are still evaluated left then right.

The second table is a pointer no declaration names (an `if`'s value, what
`unwrap` or `?` gives), stepped or read through either way round.  The values
are negative where a load wider than the pointee would show.
"""

import pytest
from test_ref_into_value import COMPILERS
from test_table_rows import ALL, Row, Run, assert_refusals, assert_ritzlib_rows, assert_runs

pytestmark = pytest.mark.integration

_S = "struct S\n    a: i32\n    b: i64\n\nstruct H\n    p: *i32\n\n"
_INTS = "    var a: [3]i32 = [5, -6, 7]\n    let p: *i32 = @a[0]\n"
_STRUCTS = "    var a: [2]S = [S { a: 1, b: 2 }, S { a: 3, b: 4 }]\n    let p: *S = @a[0]\n"
_PTRS = ("    var x: i32 = 5\n    var y: i32 = 6\n"
         "    var a: [2]*i32 = [@&x, @&y]\n    let q: **i32 = @a[0]\n")
_IS_SECOND = " == -6 then 6 else 1\n"


def _main(body, before=""):
    return f"{before}fn main() -> i32\n{body}"


SUMS = {
    "let": (_main(_INTS + "    let r: *i32 = 1 + p\n    if *r" + _IS_SECOND), 6),
    "untyped_let": (_main(_INTS + "    let r = 1 + p\n    if *r" + _IS_SECOND), 6),
    "deref": (_main(_INTS + "    if *(1 + p)" + _IS_SECOND), 6),
    "deref_i64": (_main("    var a: [2]i64 = [5, 600000000006]\n    let p: *i64 = @a[0]\n"
                        "    if *(1 + p) == 600000000006 then 6 else 1\n"), 6),
    "deref_f32": (_main("    var a: [2]f32 = [5.0, 6.5]\n    let p: *f32 = @a[0]\n"
                        "    (*(1 + p) * 2.0) as i32\n"), 13),
    "deref_bool": (_main("    var a: [2]bool = [false, true]\n    let p: *bool = @a[0]\n"
                         "    if *(1 + p) then 6 else 1\n"), 6),
    "struct": (_main(_STRUCTS + "    let s: S = *(1 + p)\n"
                     "    s.a + (*(1 + p)).b as i32 + (1 + p).a\n", _S), 10),
    "enum": (_main("    var a: [2]E = [E.N, E.V(4)]\n    let p: *E = @a[0]\n"
                   "    match *(1 + p)\n        V(x) => x\n        N => 9\n",
                   "enum E\n    V(i32)\n    N\n\n"), 4),
    "pointer_to_pointer": (_main(_PTRS + "    let r = 1 + q\n    **r + **(1 + q)\n"), 12),
    "row": (_main("    var g: [2][2]i32 = [ [1, 2], [3, 4] ]\n    let q: *[2]i32 = @g[0]\n"
                  "    let r: *[2]i32 = 1 + q\n    let s: *[2]i32 = 1 + (@g[0] as *[2]i32)\n"
                  "    (*r)[1] + (*s)[0]\n"), 7),
    "chain": (_main(_INTS + "    *(1 + p + 1)\n"), 7),
    "chain_to_the_right": (_main(_INTS + "    let r: *i32 = 1 + (1 + p)\n    *r\n"), 7),
    "sum_of_ints": (_main(_INTS + "    let n: i32 = 1\n    *(n + 1 + p)\n"), 7),
    "store": (_main(_INTS + "    *(1 + p) = 9\n    a[1] + a[2]\n"), 16),
    "compound_store": (_main(_INTS + "    *(1 + p) += 9\n    a[1] + a[2]\n"), 10),
    "index": (_main(_INTS + "    (1 + p)[1]\n"), 7),
    "distance": (_main(_INTS + "    ((2 + p) - p) as i32 * 10 + (p - (1 + p)) as i32\n"), 19),
    "field": (_main(_INTS + "    let h: H = H { p: 1 + p }\n    *(1 + h.p)\n", _S), 7),
    "call": (_main(_INTS + "    *(1 + next(p))\n", "fn next(p: *i32) -> *i32\n    1 + p\n\n"), 7),
    # An arm's own `let` and a pattern's binding are typed in the arm's scope.
    "arm": (_main(_INTS + "    let v: i32 = if a[0] == 5\n        let q: *i32 = p\n"
                  "        *(2 + q)\n    else\n        0\n    v\n"), 7),
    "arm_binding": (_main(_INTS + "    match E.P(p)\n        P(q) => *(2 + q)\n        N => 0\n",
                          "enum E\n    P(*i32)\n    N\n\n"), 7),
    "generic": (_main(_STRUCTS + "    at<S>(p).a + at<i32>(@p.a)\n",
                      _S + "fn at<T>(p: *T) -> T\n    *(1 + p)\n\n"), 3),
    "evaluated_left_first": (_main(
        "    var a: [2]i32 = [0, 0]\n    var n: i32 = 0\n    let r: *i32 = one(@&n) + two(@&n, @a[0])\n    n\n",
        "fn one(n: @&i32) -> i32\n    *n = *n * 10 + 1\n    1\n\n"
        "fn two(n: @&i32, p: *i32) -> *i32\n    *n = *n * 10 + 2\n    p\n\n"), 12),
}

_OPT = "import ritzlib.option\n\nfn some(p: *i32) -> Option<*i32>\n    Some(p)\n\n"
_IF = "(if a[0] == 5 then p else @a[2])"
UNNAMED = {
    "if": (_main(_INTS + f"    let r: *i32 = {_IF} + 1\n    if *r" + _IS_SECOND), 6),
    "if_on_the_right": (_main(_INTS + f"    if *(1 + {_IF})" + _IS_SECOND), 6),
    "if_minus": (_main(_INTS + "    let last: *i32 = @a[2]\n    let r = (if a[0] == 5 then last else p) - 1\n    if *r" + _IS_SECOND), 6),
    "if_read": (_main("    var a: [3]i32 = [-6, 5, 7]\n    let p: *i32 = @a[0]\n"
                      "    if *(if a[1] == 5 then p else @a[2])" + _IS_SECOND), 6),
    "if_f64": (_main("    var a: [2]f64 = [5.0, 6.5]\n    let p: *f64 = @a[0]\n    let c: bool = a[0] == 5.0\n"
                     "    let x: f64 = *((if c then p else p) + 1)\n    (x * 2.0) as i32\n"), 13),
    "if_struct": (_main(_STRUCTS + "    let c: bool = a[0].a == 1\n    let q = (if c then p else p) + 1\n"
                        "    let s: S = *((if c then p else p) + 1)\n    q.a + s.b as i32\n", _S), 7),
    "if_pointer_to_pointer": (_main(_PTRS + "    let r: **i32 = (if x == 5 then q else q) + 1\n    **r\n"), 6),
    "unwrap": (_main(_INTS + "    let r: *i32 = some(p).unwrap() + 1\n    if *r" + _IS_SECOND, _OPT), 6),
    "unwrap_on_the_right": (_main(_INTS + "    if *(1 + some(p).unwrap())" + _IS_SECOND, _OPT), 6),
    "unwrap_read": (_main(_INTS + "    if *(some(@a[1]).unwrap())" + _IS_SECOND, _OPT), 6),
    "try": (_main(_INTS + "    second(p).unwrap_or(1)\n", _OPT + "fn second(p: *i32) -> Option<i32>\n"
                  "    if *(some(p)? + 1) == -6 then Some(6) else None\n\n"), 6),
}

PLACEHOLDER = _main(
    _INTS + "    var out: String = string_new()\n    format_into(@&out, \"{*(1 + p)}\")\n"
    "    if out.as_view().eq(\"-6\") then 6 else 1\n",
    "import ritzlib.fmt\nimport ritzlib.string\nimport ritzlib.strview\n\n")

_DROPS = ("struct D\n    n: i32\n\nimpl Drop for D\n    fn drop(self: @&D)\n        self.n = 0\n\n"
          "fn eat(d: D) -> i32\n    d.n\n\nfn at(d: @D, p: *i32) -> *i32\n    p\n\n")
REFUSED = {
    # `eat(d)` runs first, so `@d` is after the move.
    "use_after_the_offset_moved": (
        _main(_INTS + "    let d: D = D { n: 1 }\n    let r: *i32 = eat(d) + at(^@d, p)\n    *r\n", _DROPS),
        "cannot borrow `d` - value has been moved"),
    "wrong_slot": (_main(_INTS + "    let r: *i64 = ^1 + p\n    *r as i32\n"),
                   "a reference to one type doesn't fit a reference to another: cast it with `as`"),
    "mixed_distance": (_main(_INTS + "    let q: *u8 = p as *u8\n    ((^1 + p) - q) as i32\n"),
                       "pointer difference needs two pointers to the same type, got `i32*` and `i8*`"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_int_plus_a_pointer_steps_elements(tmp_path, compiler):
    assert_runs(compiler, tmp_path, SUMS)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_pointer_no_declaration_names(tmp_path, compiler):
    assert_runs(compiler, tmp_path, UNNAMED)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_print_placeholder_holds_the_sum(ritz1_bin, tmp_path, compiler):
    assert_ritzlib_rows(compiler, [Row("placeholder", ALL, Run(PLACEHOLDER, 6))], ritz1_bin, tmp_path)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_the_sum_is_checked_as_written(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, REFUSED)
