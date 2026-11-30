"""AGAST #5249: ritz0 emits the `[[bench]]` table that `rz bench` runs.

A bench binary is one `bench/*.ritz` file compiled in bench mode, linked with
ritzunit's bench driver (src/bench_main.ritz). In bench mode the compiler
emits

    @__ritz_benches        [N x { StrView name, void (Bencher*)* run }]
    @__ritz_benches_count  i64 N
    @__ritz_bench_table    %entry* (i64* count)   -- what the driver calls

with one entry per `[[bench]]` function of the file being compiled, in source
order. A bench takes exactly one `b: @&Bencher` and returns nothing. These
tests are in-process: they parse and emit, nothing is spawned. The source
declares its own `Bencher` because this path does not resolve imports; the
real driver uses ritzunit.bench's.
"""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from emitter_llvmlite import EmitError, emit  # noqa: E402
from instantiate import prepare  # noqa: E402
from lexer import Lexer  # noqa: E402
from parser import Parser  # noqa: E402

pytestmark = pytest.mark.unit

SOURCE = """\
struct Bencher
    n: i64

[[bench]]
fn bench_first(b: @&Bencher)
    b.n = b.n + 1

fn helper_not_a_bench() -> i32
    0

[[bench]]
fn bench_second(b: @&Bencher)
    b.n = b.n + 2
"""


def _ir(src: str, bench_mode: bool) -> str:
    module = Parser(Lexer(src, "t.ritz").tokenize()).parse_module()
    return emit(prepare(module, False), bench_mode=bench_mode, source_file="t.ritz")


def _table_names(ir: str) -> list:
    """Names in @__ritz_benches, in order, decoded from their string constants."""
    table = re.search(r'^@"?__ritz_benches"? = .*$', ir, re.M)
    assert table, f"no @__ritz_benches in bench-mode IR:\n{ir}"
    names = []
    for gname in re.findall(r'@"?(__ritz_bench_name\.\d+)"?', table.group(0)):
        const = re.search(rf'^@"?{re.escape(gname)}"? = .*c"([^"]*)"', ir, re.M)
        assert const.group(1).endswith("\\00"), "names are NUL-terminated"
        names.append(const.group(1)[:-3])
    return names


def test_table_lists_exactly_the_bench_attributed_functions_in_order():
    """[[bench]] decides membership, not a name: the plain helper stays out."""
    assert _table_names(_ir(SOURCE, True)) == ["bench_first", "bench_second"]


def test_count_and_accessor_are_emitted_with_external_linkage():
    ir = _ir(SOURCE, True)
    assert re.search(r'^@"?__ritz_benches_count"? = (dso_local )?constant i64 2', ir, re.M), ir
    accessor = re.search(r'^define .*@"?__ritz_bench_table"?\(.*$', ir, re.M)
    assert accessor, ir
    assert "internal" not in accessor.group(0) and "private" not in accessor.group(0)


def test_each_entry_is_a_void_function_taking_a_bencher_pointer():
    ir = _ir(SOURCE, True)
    entries = re.search(r'^@"?__ritz_benches"? = .*$', ir, re.M).group(0)
    assert "void (" in entries and "i32 ()*" not in entries, entries
    assert "Bencher" in entries or "%0" in entries, entries


def test_normal_mode_emits_no_table():
    ir = _ir(SOURCE, False)
    assert "__ritz_benches" not in ir and "__ritz_bench_table" not in ir


def test_a_bench_without_the_bencher_parameter_is_refused():
    src = "struct Bencher\n    n: i64\n\n[[bench]]\nfn b(x: i64)\n    pass\n"
    with pytest.raises(EmitError, match=r"must take `b: @&Bencher`"):
        _ir(src, True)


def test_an_integer_result_is_wrapped_into_a_void_entry():
    """A no-annotation fn is i32 at the ABI; the table entry stays void."""
    src = ("struct Bencher\n    n: i64\n\n[[bench]]\n"
           "fn b(x: @&Bencher) -> i32\n    x.n = x.n + 1\n    1\n")
    ir = _ir(src, True)
    entries = re.search(r'^@"?__ritz_benches"? = .*$', ir, re.M).group(0)
    assert "void (" in entries and "i32 (" not in entries, entries
    assert re.search(r'define internal void @"?__ritz_bench_run\.0"?\(', ir), ir
