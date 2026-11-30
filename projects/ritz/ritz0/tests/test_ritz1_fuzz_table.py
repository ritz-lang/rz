"""AGAST #5256: ritz1 emits fuzz-mode edge counters and the `[[fuzz]]` table.

A fuzz binary is a target file compiled with `--fuzz-table`, its dependencies
with `--fuzz-counters`, and ritzunit's driver linked as `main`.  The compiler
counts every basic-block edge into two shared slots the driver installs:

    @__ritz_edges_cells   ptr   -- *u64, a fixed table
    @__ritz_edges_prev    ptr   -- *u64, the previous block's id
    @__ritz_edges_install ptr, ptr -> i64   -- stores them, returns the size

and emits the target table the driver iterates:

    @__ritz_fuzzes        [N x { {ptr, i64}, ptr }]
    @__ritz_fuzzes_count  i64 N
    @__ritz_fuzz_table    ptr (ptr count)

Outside a fuzz build none of these symbols exist.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
import test_ir

RITZ_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.integration

SOURCE = """\
[[fuzz]]
fn fuzz_first(input: [u8]) -> i32
    0

fn not_a_target(input: [u8]) -> i32
    0

[[fuzz]]
fn fuzz_wide(input: [u8]) -> i64
    input.len

[[fuzz]]
fn fuzz_unit(input: [u8])
    let x: i32 = 1
"""


def _compile(tmp_path: Path, src: str, *flags: str, name: str = "t"):
    path = tmp_path / f"{name}.ritz"
    if not path.exists() or path.read_text() != src:
        path.write_text(src)
    ll = tmp_path / f"{name}.ll"
    if ll.exists():
        ll.unlink()
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    proc = subprocess.run([str(RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap"),
                           str(path), "-o", str(ll), *flags],
                          cwd=tmp_path, env=env, capture_output=True, text=True,
                          timeout=120)
    return proc, ll


def _ir(tmp_path: Path, src: str, *flags: str) -> str:
    proc, ll = _compile(tmp_path, src, *flags)
    assert proc.returncode == 0, proc.stderr
    return ll.read_text()


def _table(ir: str) -> str:
    table = re.search(r'^@__ritz_fuzzes = .*$', ir, re.M)
    assert table, f"no @__ritz_fuzzes in fuzz-mode IR:\n{ir}"
    return table.group(0)


def _table_names(ir: str) -> list:
    names = []
    for gname, length in re.findall(r'ptr @(__ritz_fuzz_name\.\d+), i64 (\d+)', _table(ir)):
        const = re.search(rf'^@{re.escape(gname)} = .*c"([^"]*)"', ir, re.M)
        assert const.group(1).endswith("\\00"), "names are NUL-terminated"
        name = const.group(1)[:-3]
        assert int(length) == len(name), "len excludes the NUL"
        names.append(name)
    return names


def _clang_ok(tmp_path: Path, ir: str) -> None:
    ll = tmp_path / "verify.ll"
    ll.write_text(ir)
    r = subprocess.run(["clang", "-c", "-O2", "--target=x86_64-unknown-linux-gnu",
                        str(ll), "-o", str(tmp_path / "verify.o")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_table_lists_exactly_the_fuzz_attributed_functions_in_order(ritz1_bin, tmp_path):
    ir = _ir(tmp_path, SOURCE, "--fuzz-table")
    assert _table_names(ir) == ["fuzz_first", "fuzz_wide", "fuzz_unit"]


def test_every_entry_is_called_as_fn_returning_i32(ritz1_bin, tmp_path):
    ir = _ir(tmp_path, SOURCE, "--fuzz-table")
    table = _table(ir)
    assert re.search(rf"ptr {test_ir.symbol('fuzz_first')} \}}", table), table
    for name in ("fuzz_wide", "fuzz_unit"):
        assert not re.search(rf"ptr {test_ir.symbol(name)} ", table), (
            f"{name} must be wrapped: {table}")
    assert re.search(rf"call i64 {test_ir.symbol('fuzz_wide')}\(", ir), ir
    assert re.search(rf"call void {test_ir.symbol('fuzz_unit')}\(", ir), ir


def test_a_fuzz_binary_installs_the_edge_table_and_counts_edges(ritz1_bin, tmp_path):
    ir = _ir(tmp_path, SOURCE, "--fuzz-table")
    assert re.search(r'^@__ritz_edges_cells = global ptr @', ir, re.M), ir
    assert re.search(r'^@__ritz_edges_prev = global ptr @__ritz_edges_prev_scratch$', ir, re.M), ir
    assert re.search(r'^@__ritz_edges_enabled = global i8 0$', ir, re.M), ir
    assert re.search(r'^define i64 @__ritz_edges_install\(ptr %cells\)', ir, re.M), ir
    assert re.search(r"store ptr %cells, ptr @__ritz_edges_cells", ir), ir
    assert re.search(r"store i64 0, ptr @__ritz_edges_prev_scratch", ir), (
        "the driver resets the private previous-block slot, not a shared one")
    assert re.search(r"store i8 1, ptr @__ritz_edges_enabled", ir), ir
    assert re.search(r"store i64 \d+, ptr %__rzp\d+", ir), ir
    assert re.search(r"@__ritz_edges_cells = external global", ir) is None, (
        "the root defines the slot, not declares it")


def test_fuzz_mode_starts_in_the_drivers_main(ritz1_bin, tmp_path):
    ir = _ir(tmp_path, SOURCE + "\nfn main() -> i32\n    42\n", "--fuzz-table")
    assert "define void @_start() naked" in ir
    assert "call main" in ir
    assert not re.search(r'^define .*@main\(', ir, re.M), ir


def test_normal_mode_emits_no_table_and_no_counters(ritz1_bin, tmp_path):
    ir = _ir(tmp_path, SOURCE + "\nfn main() -> i32\n    42\n")
    assert "__ritz_fuzz" not in ir and "__ritz_edges" not in ir and "__rz" not in ir
    assert re.search(r'^define .*@main\(', ir, re.M), ir


def test_a_dependency_counts_edges_without_a_table(ritz1_bin, tmp_path):
    ir = _ir(tmp_path, "fn classify(n: i32) -> i32\n    if n > 0\n        return 1\n    0\n",
             "--fuzz-counters")
    for decl in ("@__ritz_edges_cells = external global ptr",
                 "@__ritz_edges_prev = external global ptr",
                 "@__ritz_edges_enabled = external global i8",
                 "@__ritz_edges_scratch = external global [65536 x i64]"):
        assert decl in ir, decl
    assert "__ritz_fuzz_table" not in ir and "@_start" not in ir
    assert re.search(r"%__rzi\d+ = and i64 %__rzx\d+, 65535", ir), ir
    assert re.search(r"%__rzb\d+ = select i1 %__rzo\d+, ptr %__rzc\d+, ptr @__ritz_edges_scratch",
                     ir), ir


def test_fuzz_target_with_no_inputs_is_rejected(ritz1_bin, tmp_path):
    proc, ll = _compile(tmp_path, "[[fuzz]]\nfn oops() -> i32\n    0\n", "--fuzz-table")
    assert proc.returncode != 0 and not ll.exists()
    assert re.search(r"\[\[fuzz\]\] function 'oops'.*exactly one parameter", proc.stderr), proc.stderr


def test_fuzz_target_input_must_be_bytes(ritz1_bin, tmp_path):
    proc, ll = _compile(tmp_path, "[[fuzz]]\nfn oops(x: StrView) -> i32\n    0\n",
                        "--fuzz-table")
    assert proc.returncode != 0 and not ll.exists()
    assert re.search(r"\[\[fuzz\]\] function 'oops'.*`\[u8\]`", proc.stderr), proc.stderr


def test_fuzz_target_result_must_be_an_integer(ritz1_bin, tmp_path):
    src = "struct S\n    n: i32\n\n[[fuzz]]\nfn oops(input: [u8]) -> S\n    S { n: 0 }\n"
    proc, ll = _compile(tmp_path, src, "--fuzz-table")
    assert proc.returncode != 0 and not ll.exists()
    assert re.search(r"\[\[fuzz\]\] function 'oops'.*must return", proc.stderr), proc.stderr


def test_fuzz_ir_passes_clang(ritz1_bin, tmp_path):
    _clang_ok(tmp_path, _ir(tmp_path, SOURCE + "\nfn main() -> i32\n    42\n", "--fuzz-table"))
    _clang_ok(tmp_path, _ir(tmp_path, "fn classify(n: i32) -> i32\n    if n > 0\n        return 1\n    0\n",
                            "--fuzz-counters"))


def test_edge_probe_waits_for_a_merge_block_phi(ritz1_bin, tmp_path):
    """An `if` yielding a value merges at a PHI, which must open its block.

    The probe is normally the block's first instruction; emitted there it
    pushed the merge block's `phi` down, which clang rejects
    ("PHI nodes not grouped at top of basic block").
    """
    src = ("fn pick(c: bool) -> i32\n"
           "    let v: i32 = if c\n"
           "        1\n"
           "    else\n"
           "        2\n"
           "    v\n")
    ir = _ir(tmp_path, src, "--fuzz-counters")
    phi = re.search(r"^L\d+:\n  (%\.\d+ = phi [^\n]+)$", ir, re.M)
    assert phi, "the `if` value merges at a PHI that opens its block"
    same_block = ir[phi.end():].split("\nL", 1)[0]
    assert re.search(r"store i64 \d+, ptr %__rzp\d+", same_block), (
        "the edge probe must follow the PHI")
    _clang_ok(tmp_path, ir)
