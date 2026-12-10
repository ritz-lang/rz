"""A fn type as a generic argument keeps its signature.

`Option<fn(K) -> Option<M>>` and `Vec<fn(K) -> Option<M>>` as fields of a
generic struct, as Iris's `Node<M>.on_key` stores a key handler.  ritz1
mangled the fn type it passed to `Option$` / `Vec$` without its signature, so
the field's type and the call through it disagreed and clang refused the IR.
Each row calls the stored fn and exits with what it returned, so a lost
signature shows as a refused compile and a wrong call as a wrong exit code.
"""

import pytest

import test_table_rows as table_rows
from test_table_rows import ALL, Row, Run

pytestmark = pytest.mark.integration

HEAD = """\
import ritzlib.gvec { Vec, vec_new }

struct Key
    code: i64

fn double(k: Key) -> Option<i64>
    Some(k.code * 2)

fn ignore(k: Key) -> Option<i64>
    None

struct Node<M>
    on_key: Option<fn(Key) -> Option<M>>
    table: Vec<fn(Key) -> Option<M>>

fn node<M>(h: Option<fn(Key) -> Option<M>>) -> Node<M>
    Node<M> { on_key: h, table: vec_new<fn(Key) -> Option<M>>() }

fn fire<M>(n: @Node<M>, k: Key) -> Option<M>
    match n.on_key
        Some(h) => h(k)
        None => None

fn fire_all<M>(n: @Node<M>, k: Key) -> Option<M>
    for h in n.table
        let answer = h(k)
        if answer.is_some()
            return answer
    None
"""

# name -> (main's body, expected exit status)
FORMS = {
    # An `Option<fn ..>` local outside any generic, matched and called.
    "option_local": ("""\
    let o: Option<fn(Key) -> Option<i64>> = Some(double)
    match o
        Some(h) => h(Key { code: 2 }).unwrap_or(1) as i32
        None => 2
""", 4),
    # The Option field, set and called.
    "option_some": ("""\
    let n = node<i64>(Some(double))
    fire<i64>(@n, Key { code: 5 }).unwrap_or(1) as i32
""", 10),
    # The Option field left empty: the call is not made.
    "option_none": ("""\
    let n = node<i64>(None)
    fire<i64>(@n, Key { code: 5 }).unwrap_or(3) as i32
""", 3),
    # The Vec field: the first handler that answers wins.
    "vec_table": ("""\
    var n = node<i64>(None)
    n.table.push(ignore)
    n.table.push(double)
    fire_all<i64>(@n, Key { code: 7 }).unwrap_or(1) as i32
""", 14),
    # An element of the Vec read out and called directly.
    "vec_index": ("""\
    var n = node<i64>(None)
    n.table.push(double)
    let h = n.table[0]
    h(Key { code: 9 }).unwrap_or(1) as i32
""", 18),
}


def _program(name: str) -> str:
    body, _want = FORMS[name]
    return HEAD + "\npub fn main() -> i32\n" + body


ROWS = [Row(f"fn_type_generic_arg[{name}]", ALL, Run(_program(name), FORMS[name][1]))
        for name in sorted(FORMS)]


@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(ROWS),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(ROWS)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    table_rows.assert_ritzlib_rows(compiler, table_rows.chunk(ROWS, compiler, chunk), ritz1_bin, tmp_path)
