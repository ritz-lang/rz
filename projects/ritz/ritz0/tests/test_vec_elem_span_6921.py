"""AGAST #6921: `@v[i]`, a `Vec<T>` element, into a `[T]` / `Span<T>` slot is
the element's own Span `{ v[i].data, v[i].len }`, as `@w` of a Vec local is.

ritz1_bootstrap and ritz1 passed the element's `ptr` where the `%Span$u8`
goes and exited 0 on IR clang refused ("defined with type 'ptr' but expected
'%Span$u8'").  Each row folds the length and the last byte it sees into its
exit status, so a wrong data pointer, length or element shows as a wrong
exit code.
"""

import pytest

import test_table_rows as table_rows
from test_table_rows import ALL, Row, Run

pytestmark = pytest.mark.integration

HEAD = """\
import ritzlib.gvec { Vec, vec_new }

struct Rows
    rows: Vec<Vec<u8>>

struct H
    n: i64

impl H
    pub fn rec(self: @H, a: [u8]) -> i64
        self.n + take(a)

fn take(a: [u8]) -> i64
    (a.len as i64) + 10 * (a[a.len - 1] as i64)

fn row(a: u8, b: u8) -> Vec<u8>
    var r: Vec<u8> = vec_new<u8>()
    r.push(a)
    r.push(b)
    r

fn grid() -> Vec<Vec<u8>>
    var v: Vec<Vec<u8>> = vec_new<Vec<u8>>()
    v.push(row(1, 2))
    v.push(row(3, 4))
    v.push(row(5, 6))
    v
"""

# name -> (main's body, expected exit status)
FORMS = {
    # The ticket's repro: a literal index into a local `Vec<Vec<u8>>`.
    "local_lit_index": ("""\
    let v: Vec<Vec<u8>> = grid()
    take(@v[0]) as i32
""", 22),
    # A computed index picks the right row.
    "local_var_index": ("""\
    let v: Vec<Vec<u8>> = grid()
    let i: i64 = 2
    take(@v[i]) as i32
""", 62),
    # Through a struct field.
    "field_index": ("""\
    let s: Rows = Rows { rows: grid() }
    take(@s.rows[1]) as i32
""", 42),
    # A method's `[u8]` parameter.
    "method_arg": ("""\
    let v: Vec<Vec<u8>> = grid()
    let h: H = H { n: 100 }
    h.rec(@v[1]) as i32
""", 142),
    # A `[u8]` binding, not a call argument.
    "let_binding": ("""\
    let v: Vec<Vec<u8>> = grid()
    let b: [u8] = @v[2]
    take(b) as i32
""", 62),
    # An element of an inline `[N]Vec<u8>` array.
    "array_of_vec": ("""\
    let a: [2]Vec<u8> = [row(7, 8), row(9, 3)]
    take(@a[1]) as i32
""", 32),
}


def _program(name: str) -> str:
    body, _want = FORMS[name]
    return HEAD + "\npub fn main() -> i32\n" + body


ROWS = [Row(f"vec_elem_span[{name}]", ALL, Run(_program(name), FORMS[name][1]))
        for name in sorted(FORMS)]


@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(ROWS),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(ROWS)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    table_rows.assert_ritzlib_rows(compiler, table_rows.chunk(ROWS, compiler, chunk), ritz1_bin, tmp_path)
