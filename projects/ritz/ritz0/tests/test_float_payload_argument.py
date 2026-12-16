"""A variant's payload fits its field, in every slot the variant lands in.

ritzlib's `Json.Number` holds an i64, and `v.push(Json.Number(1.0))` built a
Json from a float: ritz0 truncated it with an `fptosi` it was never asked
for, and ritz1 stored the double as an i64, IR clang refused (`'%.6' defined
with type 'double' but expected 'i64'`).  A float is no integer (§7.5): both
refuse it at the value, as they refuse a float argument for an i64 param.

A float payload in a float field builds and is read back right wherever the
variant lands: a plain fn's argument, a generic fn's, a generic struct's
method's, a fn's return, beside an integer field.
"""

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

ENUM = ("enum E\n    Num(f64)\n    Small(f32)\n    Int(i64)\n    Pair(i64, f64)\n\n"
        "fn take(e: E) -> i32\n"
        "    match e\n"
        "        Num(x) => (x * 2.0) as i32\n"
        "        Small(x) => (x * 2.0) as i32\n"
        "        Int(n) => n as i32\n"
        "        Pair(n, x) => (n as f64 + x * 2.0) as i32\n\n")

BOX = ("struct Box<T>\n    item: T\n\n"
       "impl<T> Box<T>\n"
       "    fn set(self: @&Box<T>, x: T)\n"
       "        self.item = x\n\n"
       "fn put<T>(x: T) -> Box<T>\n    Box { item: x }\n\n")


def _main(body):
    return ENUM + BOX + "fn main() -> i32\n" + body


RUN_ROWS = {
    "f64_argument": (_main("    take(E.Num(1.5))\n"), 3),
    "f32_argument": (_main("    take(E.Small(2.5))\n"), 5),
    "generic_fn_argument": (_main("    let b: Box<E> = put<E>(E.Num(3.5))\n    take(b.item)\n"), 7),
    "generic_method_argument": (_main(
        "    var b: Box<E> = put<E>(E.Int(0))\n    b.set(E.Num(4.5))\n    take(b.item)\n"), 9),
    "returned": (ENUM + "fn make() -> E\n    E.Num(5.5)\n\n"
                 "fn main() -> i32\n    take(make())\n", 11),
    "mixed_fields": (_main("    take(E.Pair(4, 1.5))\n"), 7),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_float_payload_built_in_an_argument_runs(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUN_ROWS)


INT_GOT_F64 = "payload 1 of `E.Int`: expected i64, got f64"

REFUSED_ROWS = {
    "argument": (_main("    take(E.Int(^1.5))\n"), INT_GOT_F64),
    "typed_let": (_main("    let e: E = E.Int(^1.5)\n    take(e)\n"), INT_GOT_F64),
    "bare_in_generic_method": (_main(
        "    var b: Box<E> = put<E>(E.Int(0))\n    b.set(Int(^2.5))\n    take(b.item)\n"),
        INT_GOT_F64),
    "f32_value": (_main("    let x: f32 = 1.5\n    take(E.Int(^x))\n"),
                  "payload 1 of `E.Int`: expected i64, got f32"),
    "mixed_fields": (_main("    take(E.Pair(^1.5, 2.0))\n"),
                     "payload 1 of `E.Pair`: expected i64, got f64"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_float_in_an_integer_payload_is_refused(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, REFUSED_ROWS)
