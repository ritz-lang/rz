"""Four semantic errors, said in one wording at one place by all three compilers (AGAST #6407).

The refusal-wording replay (tools/refusal_parity.py) found ritz0 and ritz1
refusing each of these at the same line in different words:

    a method on a scalar a call returned   ritz1 had no name for the type:
        let v = mystery()   # -> i32       "Cannot call method 'len' on unknown type"
        v.len()
    a Vec slice with no `impl Vec<T>`      ritz1 named the missing method,
        `slice` in scope                   not the import that provides it
    a const naming no const                ritz1 did not name it
    an async fn's call in a slot typed     ritz0 said only "unknown type
        `<fn>_Future`                      `add_one_Future`"

Each now has the more specific of the two wordings on all three.
"""

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals

MYSTERY = "fn mystery() -> i32\n    7\n\n"

# A Vec with `len` but no `slice`: ritzlib.gvec, which has both, not imported.
VEC_NO_SLICE = (
    "struct Vec<T>\n    data: *T\n    len: i64\n\n"
    "fn vec_new<T>() -> Vec<T>\n    Vec<T> { data: 0 as *T, len: 0 }\n\n"
    "impl<T> Vec<T>\n    pub fn len(self: @Vec<T>) -> i64\n        self.len\n\n")

ADD_ONE = "async fn add_one(x: i32) -> i32\n    x + 1\n\n"

# name -> (program with `^` at the diagnostic, its whole message)
REFUSED = {
    "method_on_a_called_scalar": (
        MYSTERY + "fn main() -> i32\n    let v = mystery()\n    v.^len()\n    0\n",
        "No method 'len' found for type 'i32'"),
    "method_on_a_scalar_param": (
        "fn f(n: u16) -> i64\n    n.^len()\n\nfn main() -> i32\n    0\n",
        "No method 'len' found for type 'u16'"),
    "vec_slice_without_gvec": (
        VEC_NO_SLICE + "fn main() -> i32\n    let v = vec_new<u8>()\n    let w = ^v[1..3]\n    0\n",
        "Vec slicing requires `impl Vec<T>` with `slice` to be defined (import ritzlib.gvec)"),
    "const_names_an_unknown_const": (
        "^const X: i64 = K + 1\n\nfn main() -> i32\n    0\n",
        "const 'X': value is not a constant expression (Unknown constant 'K' in constant expression)"),
    "const_names_an_unknown_const_inside_a_cast": (
        "const A: i64 = 1\n^const X: i32 = (A + NOPE * 2) as i32\n\nfn main() -> i32\n    0\n",
        "const 'X': value is not a constant expression (Unknown constant 'NOPE' in constant expression)"),
    "future_type_spelled_out": (
        ADD_ONE + "fn main() -> i32\n    ^var future: add_one_Future = add_one(10)\n    0\n",
        "`future` is declared `add_one_Future` but `add_one(...)` is an async fn call, "
        "which without `await` is its future: write `await add_one(...)`"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_semantic_errors_are_worded_alike(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, REFUSED)
