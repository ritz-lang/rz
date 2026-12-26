"""A struct array element as the payload of the builtin `Option` (AGAST #5336).

`Some(t.cells[i])` with no ritzlib import had no payload type: the builtin
`Option$Cell`'s declared payload is a struct the expression form has to name,
and `variant_payload_aggregate` had no `Index` arm.  The `%Cell` that
`emit_expr_index` loads was then stored as an i64:

    store i64 %.7, ptr %.10

which clang rejects ("defined with type '%Cell' but expected 'i64'").  With
`import ritzlib.option` the monomorphized enum's tuple field names the struct,
so `declared_payload_aggregate` hides it.

Each row checks the payload's bytes, not just `n`: a load that stays an i64
would read the first byte and a narrow `n` would still match.  Every program
exits 42 under ritz0 (the oracle) and must under ritz1.
"""

import pytest

from test_ritz1_qualified_variant_ctor import EXPECTED, _run

CELL = """\
struct Cell
    n: i64
    bytes: [4]u8

fn checked(c: Cell) -> i32
    if c.bytes[0] != 9
        return 100
    (c.n as i32) + 2
"""

PROGRAMS = {
    # The ticket's repro: an array field read through `@Table`.
    "some_field_array": CELL
    + """\
struct Table
    cells: [2]Cell

fn cell_at(t: @Table, i: i64) -> Option<Cell>
    Some(t.cells[i])

pub fn main() -> i32
    var t: Table = Table {}
    t.cells[0].n = 40
    t.cells[0].bytes[0] = 9
    match cell_at(@t, 0)
        Some(c) => return checked(c)
        None => return 1
""",
    # A local array of the struct.
    "some_local_array": CELL
    + """\
fn pick(i: i64) -> Option<Cell>
    var a: [2]Cell = [Cell {}; 2]
    a[0].n = 40
    a[0].bytes[0] = 9
    a[1].n = 7
    Some(a[i])

pub fn main() -> i32
    match pick(0)
        Some(c) => return checked(c)
        None => return 1
""",
    # A global array of the struct.
    "some_global_array": CELL
    + """\
var cells: [2]Cell

fn cell_at(i: i64) -> Option<Cell>
    Some(cells[i])

pub fn main() -> i32
    cells[0].n = 40
    cells[0].bytes[0] = 9
    match cell_at(0)
        Some(c) => return checked(c)
        None => return 1
""",
    # `p[i]` through a pointer to the struct.
    "some_pointer": CELL
    + """\
fn cell_at(p: *Cell, i: i64) -> Option<Cell>
    Some(p[i])

pub fn main() -> i32
    var a: [2]Cell = [Cell {}; 2]
    a[0].n = 40
    a[0].bytes[0] = 9
    a[1].n = 7
    match cell_at(@a[0], 0)
        Some(c) => return checked(c)
        None => return 1
""",
    # An array reached through a reference (`a: @[N]Cell`).
    "some_array_ref": CELL
    + """\
fn cell_at(a: @[2]Cell, i: i64) -> Option<Cell>
    Some(a[i])

pub fn main() -> i32
    var a: [2]Cell = [Cell {}; 2]
    a[0].n = 40
    a[0].bytes[0] = 9
    a[1].n = 7
    match cell_at(@a, 0)
        Some(c) => return checked(c)
        None => return 1
""",
    # `a[i][j]`: an element of an array of pointers, dereferenced.
    "some_element_pointer": CELL
    + """\
fn cell_at(a: @[2]*Cell, i: i64, j: i64) -> Option<Cell>
    Some(a[i][j])

pub fn main() -> i32
    var a: [2]Cell = [Cell {}; 2]
    a[0].n = 7
    a[1].n = 40
    a[1].bytes[0] = 9
    var ps: [2]*Cell = [null; 2]
    ps[0] = @a[0]
    ps[1] = @a[1]
    match cell_at(@ps, 1, 0)
        Some(c) => return checked(c)
        None => return 1
""",
    # `gp[i]` through a global `*Cell`.
    "some_global_pointer": CELL
    + """\
var pointed_at: *Cell

fn cell_at(i: i64) -> Option<Cell>
    Some(pointed_at[i])

pub fn main() -> i32
    var a: [2]Cell = [Cell {}; 2]
    a[0].n = 40
    a[0].bytes[0] = 9
    a[1].n = 7
    pointed_at = @a[0]
    match cell_at(0)
        Some(c) => return checked(c)
        None => return 1
""",
    # `Ok(a[i])`: a Result payload, not just Option's.
    "ok_index": CELL
    + """\
fn cell_at(a: @[2]Cell, i: i64) -> Result<Cell, i32>
    Ok(a[i])

pub fn main() -> i32
    var a: [2]Cell = [Cell {}; 2]
    a[0].n = 40
    a[0].bytes[0] = 9
    a[1].n = 7
    match cell_at(@a, 0)
        Ok(c) => return checked(c)
        Err(e) => return 1
""",
    # `Err(a[i])`: the Result's other side.
    "err_index": CELL
    + """\
fn cell_at(a: @[2]Cell, i: i64) -> Result<i32, Cell>
    Err(a[i])

pub fn main() -> i32
    var a: [2]Cell = [Cell {}; 2]
    a[0].n = 40
    a[0].bytes[0] = 9
    a[1].n = 7
    match cell_at(@a, 0)
        Ok(e) => return 1
        Err(c) => return checked(c)
""",
}


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_ritz0_is_the_oracle(tmp_path, name):
    assert _run("ritz0", tmp_path, name, PROGRAMS[name]) == EXPECTED


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_ritz1_builtin_option_index_payload(ritz1_bin, tmp_path, name):
    assert _run("ritz1_bootstrap", tmp_path, name, PROGRAMS[name]) == EXPECTED
