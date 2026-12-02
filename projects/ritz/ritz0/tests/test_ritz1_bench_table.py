"""AGAST #5276: ritz1 emits the `[[bench]]` table `rz bench` runs.

`ritz1 --bench-table` compiles a file as the root of a bench binary, the
same table ritz0 emits (LANGUAGE_SPEC §17.1):

    @__ritz_benches        [N x { { ptr, i64 } name, ptr run }]
    @__ritz_benches_count  i64 N
    @__ritz_bench_table    ptr (ptr count)   -- what the driver calls
    @_start                calls the driver's main(argc, argv)

with one entry per `[[bench]]` fn of the input file, in source order. `run`
is always `void (Bencher*)`: a bench declaring an integer result goes
through an internal void wrapper. Bench mode must neither read nor write the
sig cache, as test mode must not.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
import test_ir

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap"

pytestmark = pytest.mark.integration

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


def _compile(tmp_path: Path, src: str, *flags: str, name: str = "t"):
    path = tmp_path / f"{name}.ritz"
    if not path.exists() or path.read_text() != src:
        path.write_text(src)
    ll = tmp_path / f"{name}.ll"
    if ll.exists():
        ll.unlink()
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    proc = subprocess.run([str(RITZ1_BIN), str(path), "-o", str(ll), *flags],
                          cwd=tmp_path, env=env, capture_output=True, text=True,
                          timeout=120)
    return proc, ll


def _ir(tmp_path: Path, src: str, bench_mode: bool = True) -> str:
    proc, ll = _compile(tmp_path, src, *(["--bench-table"] if bench_mode else []))
    assert proc.returncode == 0, proc.stderr
    return ll.read_text()


def _table(ir: str) -> str:
    table = re.search(r'^@__ritz_benches = .*$', ir, re.M)
    assert table, f"no @__ritz_benches in bench-mode IR:\n{ir}"
    return table.group(0)


def _table_names(ir: str) -> list:
    """Names in @__ritz_benches, in order, decoded from their string constants."""
    names = []
    for gname, length in re.findall(r'ptr @(__ritz_bench_name\.\d+), i64 (\d+)', _table(ir)):
        const = re.search(rf'^@{re.escape(gname)} = .*c"([^"]*)"', ir, re.M)
        assert const.group(1).endswith("\\00"), "names are NUL-terminated"
        names.append(const.group(1)[:-3])
        assert int(length) == len(names[-1]), "len excludes the NUL"
    return names


def _clang_ok(tmp_path: Path, ir: str) -> None:
    ll = tmp_path / "verify.ll"
    ll.write_text(ir)
    r = subprocess.run(["clang", "-c", "-O2", "--target=x86_64-unknown-linux-gnu", str(ll),
                        "-o", str(tmp_path / "verify.o")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_table_lists_exactly_the_bench_attributed_functions_in_order(ritz1_bin, tmp_path):
    """[[bench]] decides membership, not a name: the plain helper stays out."""
    assert _table_names(_ir(tmp_path, SOURCE)) == ["bench_first", "bench_second"]


def test_count_and_accessor_are_emitted_with_external_linkage(ritz1_bin, tmp_path):
    ir = _ir(tmp_path, SOURCE)
    assert re.search(r'^@__ritz_benches_count = constant i64 2$', ir, re.M), ir
    accessor = re.search(r'^define .*@__ritz_bench_table\(.*$', ir, re.M)
    assert accessor, ir
    assert "internal" not in accessor.group(0) and "private" not in accessor.group(0)
    assert re.search(r'store i64 2, ptr %count', ir), ir


def test_a_void_bench_is_referenced_directly(ritz1_bin, tmp_path):
    table = _table(_ir(tmp_path, SOURCE))
    assert re.search(rf"ptr {test_ir.symbol('bench_first')} \}}", table), table
    assert re.search(rf"ptr {test_ir.symbol('bench_second')} \}}", table), table


def test_an_integer_result_is_wrapped_into_a_void_entry(ritz1_bin, tmp_path):
    """A no-annotation fn is i32 at the ABI; the table entry stays void."""
    src = ("struct Bencher\n    n: i64\n\n[[bench]]\n"
           "fn b(x: @&Bencher) -> i32\n    x.n = x.n + 1\n    1\n")
    ir = _ir(tmp_path, src)
    assert re.search(r'^define internal void @__ritz_bench_run\.0\(ptr %b\)',
                     ir, re.M), ir
    assert re.search(r'call i32 ' + test_ir.symbol("b") + r'\(ptr %b\)', ir), ir
    assert re.search(r"ptr @__ritz_bench_run\.0 \}", _table(ir)), _table(ir)


def test_bench_mode_drops_the_files_own_main(ritz1_bin, tmp_path):
    ir = _ir(tmp_path, SOURCE + "\nfn main() -> i32\n    42\n")
    assert not re.search(r'^define .*@main\(', ir, re.M), ir
    assert "define void @_start() naked" in ir
    assert "call main" in ir


def test_normal_mode_emits_no_table(ritz1_bin, tmp_path):
    ir = _ir(tmp_path, SOURCE + "\nfn main() -> i32\n    42\n", bench_mode=False)
    assert "__ritz_benches" not in ir and "__ritz_bench_table" not in ir
    assert re.search(r'^define .*@main\(', ir, re.M), ir


def test_a_bench_without_the_bencher_parameter_is_rejected(ritz1_bin, tmp_path):
    proc, ll = _compile(tmp_path, "[[bench]]\nfn b(x: i64)\n    pass\n",
                        "--bench-table")
    assert proc.returncode != 0 and not ll.exists()
    assert re.search(r"\[\[bench\]\] function 'b'.*`b: @&Bencher`", proc.stderr), proc.stderr


def test_a_bench_with_two_parameters_is_rejected(ritz1_bin, tmp_path):
    proc, ll = _compile(tmp_path,
                        "struct Bencher\n    n: i64\n\n"
                        "[[bench]]\nfn b(x: @&Bencher, y: @&Bencher)\n    pass\n",
                        "--bench-table")
    assert proc.returncode != 0 and not ll.exists()
    assert re.search(r"\[\[bench\]\] function 'b'.*exactly one parameter", proc.stderr), proc.stderr


def test_a_bench_with_a_non_integer_result_is_rejected(ritz1_bin, tmp_path):
    proc, ll = _compile(tmp_path,
                        "struct Bencher\n    n: i64\n\n"
                        "[[bench]]\nfn b(x: @&Bencher) -> *u8\n    null\n",
                        "--bench-table")
    assert proc.returncode != 0 and not ll.exists()
    assert re.search(r"\[\[bench\]\] function 'b'.*must return", proc.stderr), proc.stderr


def test_imported_benches_are_not_this_files_benches(ritz1_bin, tmp_path):
    """A [[bench]] fn of an imported module belongs to that module's binary."""
    (tmp_path / "dep.ritz").write_text(
        "struct Bencher\n    n: i64\n\n[[bench]]\npub fn bench_in_dep(b: @&Bencher)\n    b.n = 0\n")
    ir = _ir(tmp_path,
             "import dep\n\nstruct Bencher\n    n: i64\n\n"
             "[[bench]]\nfn bench_here(b: @&Bencher)\n    b.n = 0\n")
    assert _table_names(ir) == ["bench_here"]


def test_file_without_benches_has_an_empty_table(ritz1_bin, tmp_path):
    ir = _ir(tmp_path, "fn helper() -> i32\n    0\n")
    assert re.search(r'^@__ritz_benches_count = constant i64 0$', ir, re.M), ir
    assert re.search(r'^@__ritz_benches = constant \[0 x .*zeroinitializer$', ir, re.M), ir
    _clang_ok(tmp_path, ir)


def test_bench_mode_ir_passes_clang(ritz1_bin, tmp_path):
    _clang_ok(tmp_path, _ir(tmp_path, SOURCE + "\nfn main() -> i32\n    42\n"))


def test_bench_mode_neither_reads_nor_writes_the_sig_cache(ritz1_bin, tmp_path):
    """Normal, bench, normal, bench: each output is its own mode's IR."""
    src = SOURCE + "\nfn main() -> i32\n    42\n"
    for _ in range(2):
        normal = _ir(tmp_path, src, bench_mode=False)
        assert "__ritz_benches" not in normal and re.search(r'^define .*@main\(', normal, re.M)
        bench = _ir(tmp_path, src)
        assert "__ritz_benches" in bench and not re.search(r'^define .*@main\(', bench, re.M)
