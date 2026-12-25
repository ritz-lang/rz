"""An impl's method may have the name of a float's built-in one.

`ceil`, `floor`, `round`, `trunc` and `abs` are built in on f32 and f64 only
(LANGUAGE_SPEC §9): on any other type they are whatever its `impl` says, with
the parameters it says, and the receiver is evaluated once.
"""

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_runs

pytestmark = pytest.mark.integration

PROGRAM = """\
struct Tally
    n: i32

impl Tally
    fn NAME(self: @&Tally, by: i32) -> i32
        self.n = self.n + by
        self.n

struct Holder
    tally: Tally

var made: i32 = 0

fn make() -> Tally
    made = made + 1
    Tally { n: 20 }

pub fn main() -> i32
    var t = Tally { n: 1 }
    var h = Holder { tally: Tally { n: 10 } }
    let named: i32 = t.NAME(2)
    let field: i32 = h.tally.NAME(3)
    var tallies: [2]Tally = [Tally { n: 5 }, Tally { n: 6 }]
    let element: i32 = tallies[1].NAME(1)
    var got = make()
    let last: i32 = got.NAME(made)
    named + field + element + last
"""


NAMES = ("ceil", "floor", "round", "trunc", "abs")
ROWS = {name: (PROGRAM.replace("NAME", name), 3 + 13 + 7 + 21) for name in NAMES}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_impl_method_with_a_float_builtins_name(compiler, tmp_path):
    assert_runs(compiler, tmp_path, ROWS)
