"""An enum variant with a payload, named through its enum and not called, is a
fn value (LANGUAGE_SPEC §10.2, "A variant as a fn value"; Iris DESIGN.md §4.5,
L2): `Msg.Count` is a `fn(i32) -> Msg`, as the named fn
`fn count(n: i32) -> Msg` would be.  All three compilers.

Each compiler generates that constructor as an ordinary fn (`Msg__Count`), so
a call through the value takes the fn ABI whatever the payload: one program
reaches it passed, bound bare and typed, stored in a field, called through
parentheses, from a struct-declared variant, with a struct payload and from a
generic fn's instance.
"""

import pytest

from test_ref_into_value import COMPILERS, _run

pytestmark = pytest.mark.integration

ENUM = """\
enum Msg
    Count(i32)
    Pair(i64, i64)
    Resize
        width: i32
        height: i32
    Query(StrView)
    Quit

struct Handlers
    on_count: fn(i32) -> Msg

fn apply(f: fn(i32) -> Msg, n: i32) -> Msg
    f(n)

fn score(m: Msg) -> i64
    match m
        Count(n) => n as i64
        Pair(a, b) => a + b
        Resize(w, h) => (w * h) as i64
        Query(text) => text.len
        Quit => 1000

fn via<T>(x: T) -> Msg
    apply(Msg.Count, 2)
"""

# 7 + 5 + 30 + 12 + 4 + 3 + 2 + 1000: each form reaches its own term.
USES = ENUM + """\
pub fn main() -> i32
    let f = Msg.Count
    let g: fn(i64, i64) -> Msg = Msg.Pair
    let h = Handlers { on_count: Msg.Count }
    var total: i64 = score(apply(Msg.Count, 7))
    total += score(f(5))
    total += score(g(10, 20))
    total += score((Msg.Resize)(3, 4))
    total += score(h.on_count(4))
    let on_text: fn(StrView) -> Msg = Msg.Query
    total += score(on_text("abc"))
    total += score(via<i32>(0))
    total += score(Msg.Quit)
    if total == 1063 then 0 else 1
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_payload_variant_is_its_constructor_fn(tmp_path, compiler):
    assert _run(compiler, tmp_path, "variant_fn", USES) == 0

