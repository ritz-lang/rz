"""ritz0 returns a large struct through sret with no first-class copy, even
when a drop runs between the value and the `ret`.

THE DEFECT

A function that moves a Drop-typed parameter into a large struct literal and
returns it emitted

    %v = load %Big, %Big* %lit.tmp
    br i1 %o.drop_flag, label %drop.o, label %drop.o.cont   ; the moved param
    ...
    store %Big %v, %Big* %ret.sret

The load and the store sit in different blocks with calls between them, so
#1732's pointer-to-pointer rewrite does not apply, and the first-class
`store %T` of a 22 KB value kept clang -O2 busy for minutes (tempest-dump's
`html_parser_new<Layout>`, whose sink owns Strings, never finished).

THE FIX

_SretAwareBuilder.ret copies such a value as it was at its load (#3692's
snapshot) into the sret slot with @__ritz_sret_copy instead of storing it.
"""

import re

import pytest

from test_ritz1_large_struct_ret import _assert_no_libc_mem, _link_run, _o2_object, _ritz0_ll

PROGRAM = """\
struct Row
    id: i32
    name: [32]u8
    pat: [128]u8
    a: i32
    b: i32

struct Owner
    n: i32

var g_drops: i32 = 0

impl Drop for Owner
    fn drop(self: @&Owner)
        g_drops = g_drops + 1

struct BigOwned
    rows: [128]Row
    owner: Owner

pub fn big_owned(o: Owner, id: i32) -> BigOwned
    BigOwned { rows: [Row { id: id, name: [0; 32], pat: [0; 128], a: 0, b: 0 }; 128], owner: o }

pub fn main() -> i32
    let big = big_owned(Owner { n: 7 }, 3)
    if big.owner.n != 7 or big.rows[127].id != 3
        return 1
    if g_drops != 0
        return 2
    42
"""

FIRST_CLASS_STORE = re.compile(r'store %"?[\w.]*BigOwned"? ')


@pytest.mark.integration
def test_large_return_past_a_drop_has_no_first_class_store(tmp_path):
    text = _ritz0_ll(tmp_path, "ret_drop", PROGRAM).read_text()
    bad = [ln.strip() for ln in text.splitlines() if FIRST_CLASS_STORE.search(ln)]
    assert not bad, f"first-class large-struct store survives: {bad[:3]}"


@pytest.mark.integration
def test_large_return_past_a_drop_compiles_at_O2_and_keeps_its_value(tmp_path):
    obj = _o2_object(_ritz0_ll(tmp_path, "ret_drop", PROGRAM))
    _assert_no_libc_mem(obj)
    assert _link_run([obj], tmp_path / "ret_drop", with_start=False) == 42
