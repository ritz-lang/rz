"""AGAST #5525: `@*p` for `p: @Vec<T>` / `*Vec<T>` passed to a `[T]` / `Span<T>`
parameter is the same Span as `p`, as ritz0 builds it.

`@*p` addresses the Vec `p` points at, so the Span is `{ p.data, p.len }`.
ritz1_bootstrap and ritz1 emitted `@*p`'s `ptr` where the `%Span$u8` goes and
exited 0 on IR clang refused ("defined with type 'ptr' but expected
'%Span$u8'"); passing `p` itself coerced.  Each callee folds the length and
the last byte it sees into its result, so a wrong data pointer, length or
offset shows as a wrong exit code.
"""

import pytest

import test_table_rows as table_rows
from test_table_rows import ALL, Row, Run

pytestmark = pytest.mark.integration

HEAD = """\
import ritzlib.endian { endian_read_u64_le }
import ritzlib.gvec { Vec, vec_new }

struct H
    n: i64

impl H
    pub fn rec(self: @H, a: [u8]) -> i64
        self.n + (a.len as i64) + 10 * (a[a.len - 1] as i64)

    pub fn stat(a: [u8]) -> i64
        (a.len as i64) + 10 * (a[a.len - 1] as i64)

fn take(a: [u8]) -> i64
    (a.len as i64) + 10 * (a[a.len - 1] as i64)

fn bytes() -> Vec<u8>
    var v: Vec<u8> = vec_new<u8>()
    v.push(1)
    v.push(2)
    v.push(3)
    v

fn eight() -> Vec<u8>
    var v: Vec<u8> = vec_new<u8>()
    v.push(1)
    v.push(2)
    v.push(3)
    v.push(4)
    v.push(5)
    v.push(6)
    v.push(7)
    v.push(8)
    v
"""

# name -> (fn under test, data fn, main's call, expected exit status)
FORMS = {
    # The ticket's repro: a free fn's `[u8]` parameter.
    "free_arg_ref": ("""\
fn go(image: @Vec<u8>) -> i64
    take(@*image)
""", "bytes", "go(@v)", 33),
    # A raw `*Vec<T>` parameter, lent from a `var` Vec.
    "free_arg_ptr": ("""\
fn go(image: *Vec<u8>) -> i64
    take(@*image)
""", "bytes", "go(@&v)", 33),
    # The mutable-reference spelling through the same pointer.
    "free_arg_ptr_addrmut": ("""\
fn go(image: *Vec<u8>) -> i64
    take(@&*image)
""", "bytes", "go(@&v)", 33),
    # A method's `[u8]` parameter.
    "method_arg_ref": ("""\
fn go(image: @Vec<u8>) -> i64
    let h = H { n: 100 }
    h.rec(@*image)
""", "bytes", "go(@v)", 133),
    # A static method's `[u8]` parameter.
    "static_method_arg_ref": ("""\
fn go(image: @Vec<u8>) -> i64
    H.stat(@*image)
""", "bytes", "go(@v)", 33),
    # The ticket verbatim: endian_read_u64_le over the Vec behind `@*image`.
    "endian_read_u64_le": ("""\
fn go(image: @Vec<u8>) -> i64
    (endian_read_u64_le(@*image, 0) >> 56) as i64
""", "eight", "go(@v)", 8),
}


def _program(name: str) -> str:
    fn, data, call, _want = FORMS[name]
    return (HEAD + "\n" + fn + "\npub fn main() -> i32\n"
            + f"    var v: Vec<u8> = {data}()\n    {call} as i32\n")


ROWS = [Row(f"at_deref_span[{name}]", ALL, Run(_program(name), FORMS[name][3]))
        for name in sorted(FORMS)]


@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(ROWS),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(ROWS)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    table_rows.assert_ritzlib_rows(compiler, table_rows.chunk(ROWS, compiler, chunk), ritz1_bin, tmp_path)
