"""AGAST #2521: only a String, Vec or Span slices, on all three compilers.

LANGUAGE_SPEC §3.4, and R9 rules 5 and 6: `a[lo..hi]` on an array, `p[lo..hi]` on
a raw `*i32`, and `pp[lo..hi]` on a `**Vec<i32>` (one level: what's behind `pp`
is a pointer, not the Vec) are no slices.

ritz1_bootstrap and ritz1 lowered each to a bare address held in an `i64`, so
`t[0]` read 20 for the first two and garbage for the third, without a word.
ritz0 refused each, but with no location: a `ValueError` for the first two and an
LLVM "Type of #1 arg mismatch" for the third, which stripped every pointer level
and handed `vec_slice` the `*Vec`.

Now each is one located refusal, at the same line:col on all three, as the
`*[4]i32` one already was on ritz1.
"""

import re

import pytest

from test_index_through_reference import HEADER
from test_slice_value_local import BOXES, compile_with  # noqa: F401  (fixture)

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]
ONLY_THREE = "(only String, Vec and Span can)"

# Each: the program, and what the refusal names.  The slice is `{base}[1..3]`
# on main.ritz line SLICE_LINE, so the base's column is the same on all rows.
ARRAY_LOCAL = (f"{HEADER}pub fn main() -> i32\n    var a: [4]i32 = [10, 20, 30, 40]\n"
               "    let t = a[1..3]\n    return t[0]\n")
RAW_POINTER = (f"{HEADER}fn f(p: *i32) -> i32\n    let t = p[1..3]\n    return t[0]\n\n"
               "pub fn main() -> i32\n    var a: [4]i32 = [10, 20, 30, 40]\n    return f(@a[0])\n")
POINTER_TO_POINTER = (f"{HEADER}fn f(pp: **Vec<i32>) -> i32\n    let t = pp[1..3]\n    return t[0]\n\n"
                      f"pub fn main() -> i32\n{BOXES['Vec'][0]}    var p: *Vec<i32> = @v\n"
                      "    return f(@p)\n")
POINTER_TO_ARRAY = (f"{HEADER}fn f(p: *[4]i32) -> i32\n    let t = p[1..3]\n    return 0\n\n"
                    "pub fn main() -> i32\n    var a: [4]i32 = [10, 20, 30, 40]\n    return f(@a)\n")
INCLUSIVE = ARRAY_LOCAL.replace("a[1..3]", "a[1..=2]")
# Not a name: a field, and a call's result.  ritz1 asks the base's type.
FIELD = (f"{HEADER}struct H\n    a: [4]i32\n\npub fn main() -> i32\n"
         "    var h = H { a: [10, 20, 30, 40] }\n    let t = h.a[1..3]\n    return t[0]\n")
CALL = (f"{HEADER}fn g() -> *i32\n    return null\n\npub fn main() -> i32\n"
        "    let t = g()[1..3]\n    return t[0]\n")
# AGAST #3146: an i32 field is "this", as ritz1 says; ritz0 called it "a struct".
INT_FIELD = (f"{HEADER}struct H\n    k: i32\n\npub fn main() -> i32\n"
             "    var h = H { k: 1 }\n    let t = h.k[0..2]\n    return t[0]\n")
# A struct that isn't one of the three is still "a struct".
STRUCT_LOCAL = (f"{HEADER}struct H\n    k: i32\n\npub fn main() -> i32\n"
                "    var h = H { k: 1 }\n    let t = h[0..2]\n    return 0\n")
# AGAST #2536: the raw-pointer range typed as an element pointer (#1975) is gone,
# so a dereferenced or compared one is the same single refusal as a bare one.
RAW_DEREF = RAW_POINTER.replace("let t = p[1..3]\n    return t[0]", "let t = *(p[1..3])\n    return t")
RAW_COMPARE = RAW_POINTER.replace("let t = p[1..3]\n    return t[0]",
                                  "let t = p[1..3] != p + 1\n    return 0")
# AGAST #3403: a range on a full-rank N-D array is the same refusal as on a
# 1-D one.  ritz1 lowered the range as an index value (emit_nd_index_value) and
# refused it unlocated, as "unknown expression kind".
ND_LOCAL = (f"{HEADER}pub fn main() -> i32\n    var a: [2][3]f32\n"
            "    let t = a[1][0..2] + 1.0\n    return 0\n")
ND_GLOBAL = (f"{HEADER}var g: [2][3]f64\n\npub fn main() -> i32\n"
             "    let t = g[1][0..2] + 1.0\n    return 0\n")
ND_FIELD = (f"{HEADER}struct M\n    m: [2][3]i32\n\npub fn main() -> i32\n    var h: M\n"
            "    let t = h.m[1][0..2] + 1\n    return 0\n")
ND_INCLUSIVE = (f"{HEADER}pub fn main() -> i32\n    var a: [2][2][3]i32\n"
                "    let t = a[1][0][0..=2] + 1\n    return 0\n")
# AGAST #1552: a 1-D global `[N]T`.  ritz1 took the pointer path here: g[0]'s
# value as a base address, and the ticket's repro (the typed row, verbatim)
# segfaulted.  The N-D global above goes through nd_index_shape; this doesn't.
GLOBAL = (f"{HEADER}var g: [4]i64\n\npub fn main() -> i32\n    g[2] = 7\n"
          "    let t = g[1..3]\n    return t[1] as i32\n")
GLOBAL_TYPED = GLOBAL.replace("let t = g", "let t: *i64 = g")
# A plane pointer, `@g[1]` of a `[2][2][3]i32`, is a `*[2][3]i32`.
PLANE = (f"{HEADER}var g: [2][2][3]i32\n\npub fn main() -> i32\n    let a = @g[1]\n"
         "    let t = a[1][0..2] + 1\n    return 0\n")
# A field read off the range, `.ptr` or `.len`, is the same refusal.  ritz1
# lowered the member first and gave up on it as "unhandled EXPR_MEMBER".
MEMBER_PTR = ARRAY_LOCAL.replace("let t = a[1..3]\n    return t[0]",
                                 "let t = a[1..3].ptr\n    return 0")
FIELD_LEN = FIELD.replace("let t = h.a[1..3]\n    return t[0]",
                          "let t = h.a[1..3].len\n    return t as i32")

CASES = {
    "array": (ARRAY_LOCAL, "an array can't be sliced"),
    "array_inclusive": (INCLUSIVE, "an array can't be sliced"),
    "field": (FIELD, "an array can't be sliced"),
    "int_field": (INT_FIELD, "this can't be sliced"),
    "struct_local": (STRUCT_LOCAL, "a struct can't be sliced"),
    "call": (CALL, "a pointer can't be sliced"),
    "raw_pointer": (RAW_POINTER, "a pointer can't be sliced"),
    "raw_pointer_deref": (RAW_DEREF, "a pointer can't be sliced"),
    "raw_pointer_compare": (RAW_COMPARE, "a pointer can't be sliced"),
    "pointer_to_pointer": (POINTER_TO_POINTER, "a pointer to a pointer can't be sliced"),
    "pointer_to_array": (POINTER_TO_ARRAY, "a pointer to an array can't be sliced"),
    "global": (GLOBAL, "an array can't be sliced"),
    "global_typed": (GLOBAL_TYPED, "an array can't be sliced"),
    "nd_local": (ND_LOCAL, "an array can't be sliced"),
    "nd_global": (ND_GLOBAL, "an array can't be sliced"),
    "nd_field": (ND_FIELD, "an array can't be sliced"),
    "nd_inclusive": (ND_INCLUSIVE, "an array can't be sliced"),
    "plane": (PLANE, "an array can't be sliced"),
    "member_ptr": (MEMBER_PTR, "an array can't be sliced"),
    "field_member_len": (FIELD_LEN, "an array can't be sliced"),
}


def _where(program):
    """main.ritz line:col of the slice's base, as all three locate an index."""
    for n, line in enumerate(program.splitlines(), 1):
        m = re.search(r"let t(?:: [^=]+)? = [*(]*([\w.()]+)\[", line)
        if m:
            return n, m.start(1) + 1
    raise AssertionError("no slice in the program")


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("case", sorted(CASES))
def test_only_string_vec_and_span_slice(compile_with, case, compiler):
    program, what = CASES[case]
    comp, _, _ = compile_with(compiler, case, program)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0, f"{compiler} took {case}"
    line, col = _where(program)
    sep = "" if compiler == "ritz0" else "error: "   # ritz1: diag (AGAST #3445)
    assert f"main.ritz:{line}:{col}: {sep}{what} {ONLY_THREE}" in out, out[-1000:]
    # One refusal, not a cascade, and no Python traceback from ritz0.
    assert out.count(ONLY_THREE) == 1, out[-1000:]
    assert "Traceback" not in out, out[-1000:]
