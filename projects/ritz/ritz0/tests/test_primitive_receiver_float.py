"""A float a trait method on a primitive receiver returns, on every compiler.

`k.tw()` is the impl's `f32`, so an operator beside it runs at f32.  An f64
hides a caller that takes the result for a double, so it is only the control.
"""

import pytest
from test_ref_into_value import COMPILERS
from test_table_rows import assert_runs

pytestmark = pytest.mark.integration


def _tw(body, ty="f32", result="f32"):
    return (f"trait Tw\n    fn tw(self: @Self) -> {result}\n\n"
            f"impl Tw for {ty}\n    fn tw(self: @{ty}) -> {result}\n{body}\n")


def _main(test, before=""):
    return f"fn main() -> i32\n    let k: f32 = 2.0\n{before}    if {test} then 0 else 1\n"


_DOUBLE = "        *self * 2.0\n"
RUNS = {
    "let_of_self": (_tw("        let k: f32 = *self\n        k * 2.0\n") + _main("k.tw() == 4.0"), 0),
    "negated_self": (_tw("        -*self\n") + _main("k.tw() == -2.0"), 0),
    "self_plus_other": ("trait Ad\n    fn ad(self: @Self, other: @Self) -> f32\n\n"
                        "impl Ad for f32\n    fn ad(self: @f32, other: @f32) -> f32\n"
                        "        *self + *other\n\n"
                        + _main("k.ad(@j) == 3.5", "    let j: f32 = 1.5\n"), 0),
    "call_as_an_operand": (_tw(_DOUBLE) + _main("-k.tw() * 3.0 + k.tw() == -8.0"), 0),
    "untyped_let_of_the_call": (_tw(_DOUBLE) + _main("r * 2.0 == 8.0", "    let r = k.tw()\n"), 0),
    "through_a_reference": (_tw(_DOUBLE) + "fn g(r: @f32) -> f32\n    r.tw() * 2.0\n\n" + _main("g(@k) == 8.0"), 0),
    "generic_bound": (_tw(_DOUBLE) + "fn g<T: Tw>(x: @T) -> f32\n    x.tw() * 2.0\n\n" + _main("g(@k) == 8.0"), 0),
    "on_an_i32": (_tw("        *self as f32 * 0.5\n", ty="i32")
                  + _main("n.tw() * 2.0 == 3.0", "    let n: i32 = 3\n"), 0),
    "f64": (_tw(_DOUBLE, ty="f64", result="f64") + _main("d.tw() == 4.0", "    let d: f64 = 2.0\n"), 0),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_primitive_receivers_float_result(tmp_path, compiler):
    assert_runs(compiler, tmp_path, RUNS)
