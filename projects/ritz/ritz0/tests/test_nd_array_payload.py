"""An `[N][M]..T` carried by an enum, and an array field of plane pointers.

A variant's payload, an Option's and a Result's are laid out, filled, bound
and dropped at their own shape on every compiler, and so is the value an
`if` or a `match` of them gives.  A struct field `[K]*[N][M]T` is indexed
through its planes as such a local is, and `r: @[N][M]T` as `(*s.r)[i][j]`.
"""

import pytest
from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

pytestmark = pytest.mark.integration

MAIN = "pub fn main() -> i32\n"
ROWS = "[ [1, 2, 3], [4, 5, 6] ]"
GRID = "enum G\n    M([2][3]i32)\n    N\n\n"
CARRIERS = "import ritzlib.option\nimport ritzlib.result\n\n"


def _built(ctor, before="", top="", arm="xs[1][2] * 10 + xs[0][1]"):
    return (GRID + top + MAIN + before + f"    let g: G = {ctor}\n    match g\n"
            f"        M(xs) => {arm}\n        N => 0\n", 62)


_LOCAL = f"    let a: [2][3]i32 = {ROWS}\n"
BUILT = {
    "literal": _built(f"G.M({ROWS})"),
    "unqualified": _built(f"M({ROWS})"),
    "local": _built("G.M(a)", _LOCAL),
    "call": _built("G.M(mk())", top=f"fn mk() -> [2][3]i32\n    {ROWS}\n\n"),
    "field": _built("G.M(h.m)", f"    let h: H = H {{ m: {ROWS} }}\n", "struct H\n    m: [2][3]i32\n\n"),
    "behind_a_pointer": _built("G.M(*p)", f"    var a: [2][3]i32 = {ROWS}\n    let p: *[2][3]i32 = @&a\n"),
    "plane": _built("G.M(c[1])", f"    let c: [2][2][3]i32 = [ [ [0; 3]; 2], {ROWS}]\n"),
    "if": _built("G.M(if a[0][0] == 1 then a else [ [0; 3]; 2])", _LOCAL),
    "passed_on": _built(f"G.M({ROWS})", top="fn f(x: [2][3]i32) -> i32\n    x[1][2] * 10 + x[0][1]\n\n", arm="f(xs)"),
    "borrowed": _built(f"G.M({ROWS})", top="fn f(x: @[2][3]i32) -> i32\n    (*x)[1][2] * 10 + (*x)[0][1]\n\n",
                       arm="f(@xs)"),
}


def _leaf(ty, lit, read, top=""):
    return (top + f"enum K\n    A(u8, [2][2]{ty}, u8)\n    B\n\n" + MAIN
            + f"    let g: K = K.A(1, {lit}, 1)\n    match g\n"
            f"        A(a, xs, b) => {read}\n        B => 0\n", 50)


LEAVES = {
    "u8": _leaf("u8", "[ [1, 2], [3, 250] ]", "xs[1][1] as i32 - 200"),
    "i16": _leaf("i16", "[ [1, 2], [3, -50] ]", "0 - xs[1][1] as i32"),
    "i64": _leaf("i64", "[ [1, 2], [3, 50] ]", "xs[1][1] as i32"),
    "f32": _leaf("f32", "[ [1.5, 2.5], [3.5, 50.0] ]", "xs[1][1] as i32"),
    "f64": _leaf("f64", "[ [1.5, 2.5], [3.5, 50.0] ]", "xs[1][1] as i32"),
    "bool": _leaf("bool", "[ [true, false], [false, true] ]", "if xs[1][1] and not xs[1][0] then 50 else 1"),
    "struct": _leaf("P", "[ [P { id: 1 }, P { id: 2 }], [P { id: 3 }, P { id: 50 }] ]", "xs[1][1].id as i32",
                    "struct P\n    id: i64\n\n"),
    "rank_3": (f"enum K\n    A([2][2][2]i32)\n    B\n\n{MAIN}"
               "    match K.A([ [ [1, 2], [3, 4] ], [ [5, 6], [7, 8] ] ])\n"
               "        A(xs) => xs[1][0][1]\n        B => 0\n", 6),
    "generic": (f"enum K<T>\n    A([2][2]T)\n    B\n\n{MAIN}    let g: K<i32> = A([ [1, 2], [3, 4] ])\n"
                "    match g\n        A(xs) => xs[1][0]\n        B => 0\n", 3),
    "named_fields": (f"enum K\n    A\n        t: u8\n        m: [2][3]i32\n        u: i64\n    B\n\n{MAIN}"
                     f"    let g: K = K.A {{ t: 9, m: {ROWS}, u: 3 }}\n    match g\n"
                     "        A(t, m, u) => m[1][2] + t as i32 + u as i32\n        B => 0\n", 18),
}

BOUND = {
    "written_in_place": (f"{GRID}{MAIN}    var g: G = G.M({ROWS})\n    match @&g\n"
                         "        M(xs) => (*xs)[1][2] = 50\n        N => pass\n    match g\n"
                         "        M(ys) => ys[1][2] + ys[1][1]\n        N => 0\n", 55),
    "walked": (f"{GRID}{MAIN}    var s: i32 = 0\n    match G.M({ROWS})\n        M(xs) =>\n"
               "            for row in xs\n                for v in row\n                    s += v\n"
               "        N => pass\n    s\n", 21),
    "copied": (f"{GRID}{MAIN}    match G.M({ROWS})\n        M(xs) =>\n            let a: [2][3]i32 = xs\n"
               "            a[1][2]\n        N => 0\n", 6),
    "the_matchs_value": (f"{GRID}fn un(g: G) -> [2][3]i32\n    match g\n        M(xs) => xs\n"
                         f"        N => [ [0; 3]; 2]\n\n{MAIN}    let a: [2][3]i32 = un(G.M({ROWS}))\n"
                         "    a[1][2]\n", 6),
    "into_a_field": (f"{GRID}struct H\n    m: [2][3]i32\n\n{MAIN}    var h: H = H {{ m: [ [0; 3]; 2] }}\n"
                     f"    h.m = match G.M({ROWS})\n        M(xs) => xs\n        N => h.m\n    h.m[1][2]\n", 6),
}

_OPT = f"fn mk(c: bool) -> Option<[2][3]i32>\n    if c\n        return Some({ROWS})\n    None\n\n"
_RES = f"fn mk(c: bool) -> Result<[2][3]i32, i32>\n    if c\n        return Ok({ROWS})\n    Err(7)\n\n"
_TRY = ("fn f(c: bool) -> Result<i32, i32>\n    let a: [2][3]i32 = mk(c)?\n    Ok(a[1][2])\n\n" + MAIN
        + "    match f({0})\n        Ok(v) => v\n        Err(e) => e\n")
CARRIED = {
    "some": (CARRIERS + _OPT + MAIN + "    match mk(true)\n        Some(xs) => xs[1][2] * 10 + xs[0][1]\n"
             "        None => 0\n", 62),
    "none": (CARRIERS + _OPT + MAIN + "    match mk(false)\n        Some(xs) => xs[1][2]\n        None => 5\n", 5),
    "ok": (CARRIERS + _RES + MAIN + "    match mk(true)\n        Ok(xs) => xs[1][2]\n        Err(e) => e\n", 6),
    "err_beside_one": (CARRIERS + _RES + MAIN + "    match mk(false)\n        Ok(xs) => xs[1][2]\n"
                       "        Err(e) => e\n", 7),
    "err": (CARRIERS + f"fn mk() -> Result<i32, [2][3]i32>\n    Err({ROWS})\n\n{MAIN}    match mk()\n"
            "        Ok(x) => x\n        Err(e) => e[1][2]\n", 6),
    "question_mark": (CARRIERS + _RES + _TRY.format("true"), 6),
    "question_mark_of_err": (CARRIERS + _RES + _TRY.format("false"), 7),
    "f32": (CARRIERS + "fn mk() -> Option<[2][2]f32>\n    Some([ [1.0, 2.0], [3.0, 50.0] ])\n\n" + MAIN
            + "    match mk()\n        Some(xs) => xs[1][1] as i32\n        None => 1\n", 50),
    "nested": (CARRIERS + MAIN + f"    let g: Option<Option<[2][3]i32>> = Some(Some({ROWS}))\n    match g\n"
               "        Some(i) =>\n            match i\n                Some(xs) => xs[1][2]\n"
               "                None => 1\n        None => 0\n", 6),
}

COUNTED = """var drops: i64 = 0

struct D
    id: i64

impl Drop for D
    fn drop(self: @&D)
        drops += self.id

"""
FLAT = ("[2]D", "[D { id: 4 }, D { id: 6 }]")
DEEP = ("[2][2]D", "[ [D { id: 1 }, D { id: 2 }], [D { id: 3 }, D { id: 4 }] ]")


def _dropped(body, held=DEEP, top="", want=10):
    ty, lit = held
    text = (f"enum G\n    M({ty})\n    N\n\n" + top + MAIN + body + "    drops as i32\n")
    return CARRIERS + COUNTED + text.replace("LIT", lit).replace("TYPE", ty), want


_TAIL = "fn un(g: G) -> TYPE\n    match g\n        M(x) => x\n        N => LIT\n\n"
_INNER = ("fn un(c: bool, g: G) -> TYPE\n    if c\n        match g\n            M(x) => x\n"
          "            N => LIT\n    else\n        LIT\n\n")
DROPS = {
    "never_matched": _dropped("    if true\n        let g: G = G.M(LIT)\n"),
    "ignored": _dropped("    match G.M(LIT)\n        M(_) => pass\n        N => pass\n"),
    "bound": _dropped("    match G.M(LIT)\n        M(xs) =>\n            drops += xs[1][1].id * 10\n"
                      "        N => pass\n", want=50),
    "replaced": _dropped("    var g: G = G.M(LIT)\n    g = G.N\n"),
    "moved_on": _dropped("    match G.M(LIT)\n        M(xs) => eat(xs)\n        N => pass\n",
                         top="fn eat(x: TYPE)\n    pass\n\n"),
    "returned_by_a_tail_match": _dropped("    if true\n        let a: TYPE = un(G.M(LIT))\n", top=_TAIL),
    "returned_by_a_tail_match_flat": _dropped("    if true\n        let a: TYPE = un(G.M(LIT))\n", FLAT, _TAIL),
    "returned_by_a_match_in_an_if": _dropped("    if true\n        let a: TYPE = un(true, G.M(LIT))\n", top=_INNER),
    "returned_by_a_match_in_an_if_flat": _dropped("    if true\n        let a: TYPE = un(true, G.M(LIT))\n",
                                                  FLAT, _INNER),
    "kept_by_the_other_branch": _dropped("    if true\n        let a: TYPE = un(false, G.M(LIT))\n",
                                         top=_INNER, want=20),
    "option": _dropped("    match mk()\n        Some(_) => pass\n        None => pass\n",
                       top="fn mk() -> Option<TYPE>\n    Some(LIT)\n\n"),
    "through_a_question_mark": _dropped("    f()\n", top="fn mk() -> Option<TYPE>\n    Some(LIT)\n\n"
                                        "fn f() -> Option<i32>\n    let a: TYPE = mk()?\n    Some(1)\n\n"),
    "the_field_an_if_replaces": _dropped("    if true\n        var h: H = H { m: LIT }\n"
                                         "        h.m = if drops == 0 then LIT else LIT\n",
                                         top="struct H\n    m: TYPE\n\n", want=20),
}


def _planes(body, top="", ty="i32", lits=("[ [1, 2], [3, 4] ]", "[ [5, 6], [7, 8] ]"), init="var"):
    return (f"struct H\n    a: i64\n    planes: [2]*[2][2]{ty}\n    b: i64\n\n{top}{MAIN}"
            f"    var g: [2][2]{ty} = {lits[0]}\n    var k: [2][2]{ty} = {lits[1]}\n"
            f"    {init} h: H = H {{ a: 100, planes: [@&g, @&k], b: 200 }}\n{body}")


_F32 = ("[ [1.5, 2.5], [3.5, 4.5] ]", "[ [5.5, 6.5], [7.5, 8.5] ]")
_BOOLS = ("[ [false, false], [false, false] ]", "[ [false, false], [true, false] ]")
PLANES = {
    "read": (_planes("    h.planes[1][1][0] + h.planes[0][0][1]\n", init="let"), 9),
    "the_fields_around_it": (_planes("    (h.a + h.b) as i32 - 290\n"), 10),
    "written": (_planes("    h.planes[1][1][0] = 40\n    k[1][0]\n"), 40),
    "added_to": (_planes("    h.planes[1][1][0] += 3\n    k[1][0]\n"), 10),
    "repointed": (_planes("    h.planes[0] = @&k\n    h.planes[0][0][0]\n"), 5),
    "behind_a_reference": (_planes("    f(@h)\n", "fn f(x: @H) -> i32\n    x.planes[1][1][1]\n\n"), 8),
    "dereferenced": (_planes("    (*h.planes[1])[1][0]\n"), 7),
    "as_an_argument": (_planes("    f(h.planes[1])\n", "fn f(q: *[2][2]i32) -> i32\n    q[1][0]\n\n"), 7),
    "the_plane_copied": (_planes("    let c: [2][2]i32 = *h.planes[1]\n    c[1][0]\n"), 7),
    "a_row_walked": (_planes("    var s: i32 = 0\n    for v in h.planes[1][1]\n        s += v\n    s\n"), 15),
    "f32": (_planes("    (h.planes[1][1][0] * 2.0) as i32\n", ty="f32", lits=_F32), 15),
    "bool": (_planes("    if h.planes[1][1][0] and not h.planes[1][0][0] then 7 else 1\n", ty="bool", lits=_BOOLS), 7),
    "f32_local": (MAIN + f"    var g: [2][2]f32 = {_F32[0]}\n    var k: [2][2]f32 = {_F32[1]}\n"
                  "    let p: [2]*[2][2]f32 = [@&g, @&k]\n    (p[1][1][0] * 2.0) as i32\n", 15),
    "behind_a_reference_field": (
        f"struct H\n    r: @&[2][3]i32\n\n{MAIN}    var g: [2][3]i32 = {ROWS}\n"
        "    let h: H = H { r: @&g }\n    (*h.r)[0][1] = 40\n    g[0][1] + (*h.r)[1][2]\n", 46),
    "length_from_a_const": (f"const N: i32 = 2\n\nstruct H\n    planes: [N]*[2][N]i32\n\n{MAIN}"
                            "    var g: [2][2]i32 = [ [1, 2], [3, 4] ]\n"
                            "    var k: [2][2]i32 = [ [5, 6], [7, 8] ]\n"
                            "    let h: H = H { planes: [@&g, @&k] }\n    h.planes[1][1][0]\n", 7),
}

_BYTES = "enum S\n    M([2][2]u8)\n    N\n\n"
REFUSED = {
    "payload_element_too_wide": (_BYTES + MAIN + "    let d: S = S.M([ [1, 2], [3, ^300] ])\n    0\n",
                                 "`300` does not fit in `u8`"),
    "field_element_too_wide": ("struct S\n    m: [2][2]u8\n\n" + MAIN
                               + "    let d: S = S { m: [ [1, 2], [3, ^300] ] }\n    0\n",
                               "`300` does not fit in `u8`"),
    "short_row": (_BYTES + MAIN + "    let d: S = S.M([ [1, 2], ^[3] ])\n    0\n",
                  "an array literal of 1 element for a `[2]u8`"),
    "another_shape": (_BYTES + MAIN + "    let a: [2][3]u8 = [ [0; 3]; 2]\n    let d: S = S.M(^a)\n    0\n",
                      "an array only fits a slot of the same element type: write a loop to convert it"),
    "another_leaf": (_BYTES + MAIN + "    let a: [2][2]i32 = [ [0; 2]; 2]\n    let d: S = S.M(^a)\n    0\n",
                     "an array only fits a slot of the same element type: write a loop to convert it"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("table", [BUILT, LEAVES, BOUND, CARRIED, DROPS, PLANES],
                         ids=["built", "leaves", "bound", "carried", "drops", "planes"])
def test_runs(tmp_path, compiler, table):
    assert_runs(compiler, tmp_path, table)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_refused(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, REFUSED)
