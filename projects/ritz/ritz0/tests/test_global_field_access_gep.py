#!/usr/bin/env python3
"""A field read or write on a struct place GEPs to the field, never loads the
struct.

AGAST #1914. `g.count` on a global `var g: Big` was emitted as::

    %v = load %Big, %Big* @g        ; the whole struct, as one SSA value
    %c = extractvalue %Big %v, 2

Locals already took the GEP path; globals, and nested chains on either
(`l.inner.x`, `g.inner.x`), did not. LLVM's -O2 folds the aggregate load away,
but at -O0 SelectionDAG expands it into one node per scalar. http's
HpackDecoder is ~74 KB (an [8192 x i8] plus two 64-entry arrays) and its test
file reads `g_decoder.<field>` 20 times: the -O0 lowering of that one test
binary took 29-56 s and was the critical path of `rz test --all`.

AGAST #5032. Two more places read a field through a whole struct value: an
array's struct element (`self.tasks[i].state` on a `[256]Task` array) and a
`@T` / `@&T` reference param (`self.pool.active_count`, whose `pool` is a
`TaskPool` field). Task is ~16 KB and TaskPool a `[256]Task` array, ~4 MB, so
clang -O0 on `ritzlib/async/tasks.ritz` ran over 300 s and 3.5 GB — hidden
only because the CAS cache serves the object. The store path already
addressed both in place; only the read path loaded the whole struct.

These tests pin the IR shape (no first-class load of a struct-typed place for
a field read or write) and that the values read are still right.
"""

import re
import sys
import textwrap
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0

RITZ0_DIR = Path(__file__).parents[1].resolve()
RITZ_DIR = RITZ0_DIR.parent
sys.path.insert(0, str(RITZ0_DIR))

import test_runner  # noqa: E402
import test_ir  # noqa: E402

pytestmark = pytest.mark.integration

SOURCE = textwrap.dedent(
    """\
    struct Inner
        pad: [4096]u8
        x: i64

    struct Big
        inner: Inner
        bytes: [8192]u8
        count: i32

    struct Pool
        items: [4]Big
        active: i32

    struct Server
        pool: Pool

    var g: Big
    var gp: Pool

    fn global_count() -> i32
        g.count

    fn global_nested() -> i64
        g.inner.x

    fn local_nested() -> i64
        var l: Big = Big {}
        let p: *Inner = @l.inner
        p.x = 9
        l.inner.x

    fn pool_count(p: *Pool, i: i32) -> i32
        p.items[i].count

    fn pool_nested(p: *Pool, i: i32) -> i64
        p.items[i].inner.x

    fn global_element(i: i32) -> i32
        gp.items[i].count

    fn local_count() -> i32
        var l: Pool = Pool {}
        l.items[2].count = 9
        l.items[2].count

    fn ref_active(s: @Server) -> i32
        s.pool.active

    fn ref_item(s: @Server, i: i32) -> i32
        s.pool.items[i].count
    """
)


def _ir(tmp_path) -> str:
    src = tmp_path / "unit.ritz"
    src.write_text(SOURCE)
    out = tmp_path / "unit.ll"
    run_ritz0([str(src), "-o", str(out), "--no-runtime"])
    return out.read_text()


def _function(ir: str, name: str) -> str:
    match = re.search(test_ir.define(name) + r'.*?\n}\n', ir, re.S)
    assert match, f"{name} not in IR"
    return match.group(0)


def _aggregate_loads(body: str):
    """First-class loads of a named struct value, not a pointer to one.

    `load %"struct.X"*` loads a `*X`; only `load %"struct.X", ...` (the type
    ending in `"`, not `*`, before the comma) loads the whole struct.
    """
    return [l for l in re.findall(r'= load %"?struct\.[^,]*', body)
            if not l.rstrip().endswith('*')]


READ_FNS = [
    "global_count", "global_nested", "local_nested",
    "pool_count", "pool_nested", "global_element", "local_count",
    "ref_active", "ref_item",
]


def test_field_read_does_not_load_the_struct(tmp_path):
    ir = _ir(tmp_path)
    for fn in READ_FNS:
        body = _function(ir, fn)
        assert _aggregate_loads(body) == [], (
            f"{fn} loads a whole struct to read one field:\n{body}")


def test_field_reads_through_gep_read_the_right_values(tmp_path, monkeypatch):
    """The GEP path reads the same fields the aggregate path did."""
    monkeypatch.setenv("RITZ_PATH", str(RITZ_DIR))
    (tmp_path / "ritz.toml").write_text(textwrap.dedent(f"""\
        [package]
        name = "global_field_gep"
        version = "0.1.0"
        sources = ["test"]

        [dependencies]
        ritzlib = {{ path = "{RITZ_DIR / 'ritzlib'}", sources = ["."] }}
        """))
    (tmp_path / "test").mkdir()
    test_file = tmp_path / "test" / "test_global_field_gep.ritz"
    test_file.write_text(SOURCE + textwrap.dedent("""\

        [[test]]
        fn test_global_fields() -> i32
            g.count = 7
            g.inner.x = 11
            g.bytes[8191] = 3
            gp.items[1].count = 7
            gp.items[1].inner.x = 11
            gp.items[3].bytes[8191] = 5
            gp.active = 13
            assert global_count() == 7
            assert global_nested() == 11
            assert g.bytes[8191] == 3
            assert g.inner.pad[0] == 0
            assert global_element(1) == 7
            assert gp.items[1].inner.x == 11
            assert gp.items[3].bytes[8191] == 5
            0

        [[test]]
        fn test_local_nested() -> i32
            assert local_nested() == 9
            assert local_count() == 9
            0

        [[test]]
        fn test_ref_param_fields() -> i32
            var s: Server = Server {}
            s.pool.active = 21
            s.pool.items[1].count = 22
            assert ref_active(@s) == 21
            assert ref_item(@s, 1) == 22
            0
        """))
    passed, failed, failures = test_runner.run_test_file(str(test_file))
    assert (passed, failed) == (3, 0), failures


ASSIGN_SOURCE = SOURCE + textwrap.dedent("""\

    fn global_assign()
        g.count = 1
        g.inner.x = 2

    fn local_assign() -> i64
        var l: Big = Big {}
        l.inner.x = 3
        l.count = 4
        0

    fn ref_assign(s: @&Server)
        s.pool.active = 5

    fn array_assign(p: *Pool, i: i32)
        p.items[i].count = 6
    """)


ASSIGN_FNS = ["global_assign", "local_assign", "ref_assign", "array_assign"]


def test_field_assignment_does_not_load_the_struct(tmp_path):
    """`g.f = v` stores through a GEP; the struct is not loaded first."""
    src = tmp_path / "assign.ritz"
    src.write_text(ASSIGN_SOURCE)
    out = tmp_path / "assign.ll"
    run_ritz0([str(src), "-o", str(out), "--no-runtime"])
    ir = out.read_text()
    for fn in ASSIGN_FNS:
        body = _function(ir, fn)
        assert _aggregate_loads(body) == [], (
            f"{fn} loads a whole struct to assign one field:\n{body}")
