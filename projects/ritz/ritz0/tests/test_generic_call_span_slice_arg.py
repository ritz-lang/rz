"""A Vec slice passed to a generic fn's `[T]` / `Span<T>` parameter is a
view, as it is for a plain fn's (LANGUAGE_SPEC §3.4: "unless a `Span` is
expected ... a `Span<T>` (or `[T]`) `let`, return value, argument").

ritz1_bootstrap and ritz1 looked up a call's parameter slots only for a
plain fn, so `f<T>(.., v[lo..hi])` passed vec_slice's copy, a `%Vec$u8`,
where `f$T` takes a `%Span$u8`, and clang refused the IR (AGAST #5784,
goliath's pool walk). ritz0 was right.

Each callee folds the length and the bytes it sees into its result, so a
copy, a wrong length or a view at the wrong offset shows as a wrong exit
code.
"""

import pytest

import test_table_rows as table_rows
from test_table_rows import ALL, Row, Run

pytestmark = pytest.mark.integration

HEAD = """\
import ritzlib.gvec
import ritzlib.span

trait Weight
    fn weight(self: @Self) -> i64

struct One
    w: i64

impl Weight for One
    fn weight(self: @One) -> i64
        self.w

# 100 * len + 10 * a[0] + a[len - 1], plus `k`
fn take<T>(k: T, a: [u8]) -> i64
    100 * a.len + 10 * (a[0] as i64) + (a[a.len - 1] as i64)

# The same over a bound type parameter
fn weigh<D: Weight>(d: @D, a: [u8]) -> i64
    d.weight() + 100 * a.len + 10 * (a[0] as i64) + (a[a.len - 1] as i64)

# The span's element is the type parameter
fn count<T>(a: [T]) -> i64
    a.len

# A generic fn that slices its own Vec into another generic call
fn walk<D: Weight>(d: @D) -> i64
    var block: Vec<u8> = vec_new<u8>()
    block.push(1)
    block.push(2)
    block.push(3)
    block.push(4)
    weigh<D>(d, block[1..3])

fn bytes() -> Vec<u8>
    var v: Vec<u8> = vec_new<u8>()
    v.push(1)
    v.push(2)
    v.push(3)
    v.push(4)
    v
"""

# name -> (main's body, expected exit status)
FORMS = {
    # An explicit type argument, the span after another argument.
    "explicit_type_arg": ("""\
    let v: Vec<u8> = bytes()
    (take<i64>(7, v[1..3]) - 200) as i32
""", 23),
    # A `[T]` parameter whose element is the type argument.
    "span_of_type_param": ("""\
    let v: Vec<u8> = bytes()
    count<u8>(v[0..3]) as i32
""", 3),
    # goliath's shape: a generic fn passes its Vec's slice to a bound generic.
    "inside_generic": ("""\
    let o: One = One { w: 5 }
    (walk<One>(@o) - 200) as i32
""", 28),
}


def _program(name: str) -> str:
    body, _want = FORMS[name]
    return HEAD + "\npub fn main() -> i32\n" + body


ROWS = [Row(f"generic_call_span_slice_arg[{name}]", ALL, Run(_program(name), FORMS[name][1]))
        for name in sorted(FORMS)]


@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(ROWS),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(ROWS)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    table_rows.assert_ritzlib_rows(compiler, table_rows.chunk(ROWS, compiler, chunk), ritz1_bin, tmp_path)
