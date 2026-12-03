"""AGAST #5539: ritz1 emits DWARF line tables for debuggers (rdb).

ritz1 wrote `.symtab` and nothing else, so a debugger could name a function
but not a source line.  ritz0 has emitted `DICompileUnit` / `DISubprogram` /
`DILocation` since its first debugger (emitter_llvmlite.py
`_setup_debug_info`); ritz1 now does too.  These tests compile a small
program with both ritz1 binaries, check the metadata in the IR, and check
that clang turns it into the DWARF 5 `.debug_line` that rdb/lib/lines.ritz
reads.

The suite lives in ritz1/tools because it drives the built compiler, which
`make ritz1-tools-unit` builds first (as it does for mono_metrics.sh).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
RITZ = TOOLS.parents[1]
COMPILERS = (
    RITZ / "ritz1" / "build" / "ritz1_bootstrap",
    RITZ / "ritz1" / "build" / "ritz1",
)

# Lines 2-5 each hold a statement, so each must reach the line table.
SOURCE = """pub fn main() -> i32
    let a: i32 = 1
    let b: i32 = 2
    let c: i32 = a + b
    c
"""
STMT_LINES = (2, 3, 4, 5)


def compiler_names() -> list[str]:
    return [p.name for p in COMPILERS]


def require(path: Path) -> Path:
    if not path.exists():
        pytest.fail(f"no {path.name} at {path}; "
                    f"run `make -C {RITZ} ritz1-bootstrap`")
    if shutil.which("clang") is None:
        pytest.fail("clang is not on PATH; it compiles the emitted IR")
    return path


def compile_ir(compiler: Path, tmp_path: Path) -> Path:
    src = tmp_path / "hello.ritz"
    src.write_text(SOURCE)
    ll = tmp_path / f"{compiler.name}.ll"
    env = {"RITZ_PATH": str(RITZ), "PATH": "/usr/bin:/bin"}
    r = subprocess.run([str(compiler), str(src), "-o", str(ll)],
                       capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0, r.stderr
    return ll


def object_from(ll: Path, tmp_path: Path) -> Path:
    obj = tmp_path / (ll.stem + ".o")
    r = subprocess.run(["clang", "-c", "--target=x86_64-unknown-linux-gnu",
                        "-O0", str(ll), "-o", str(obj)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return obj


def sections(obj: Path) -> str:
    r = subprocess.run(["readelf", "-S", str(obj)],
                       capture_output=True, text=True, check=True)
    return r.stdout


def decoded_line(obj: Path) -> str:
    r = subprocess.run(["readelf", "--debug-dump=decodedline", str(obj)],
                       capture_output=True, text=True, check=True)
    return r.stdout


@pytest.mark.parametrize("compiler", COMPILERS, ids=compiler_names())
def test_ir_carries_the_debug_metadata(compiler: Path, tmp_path: Path):
    ir = compile_ir(require(compiler), tmp_path).read_text()
    assert "!llvm.dbg.cu = !{!0}" in ir, "the compile unit is named"
    assert "distinct !DICompileUnit(" in ir
    assert '!DIFile(filename: "hello.ritz"' in ir
    assert "distinct !DISubprogram(" in ir, "a scope for main's lines"
    for line in STMT_LINES:
        assert re.search(rf"!DILocation\(line: {line},", ir), (
            f"no !DILocation for source line {line}")
    assert re.search(r", !dbg !\d+\n", ir), "no instruction carries !dbg"


@pytest.mark.parametrize("compiler", COMPILERS, ids=compiler_names())
def test_clang_writes_a_debug_line_section(compiler: Path, tmp_path: Path):
    obj = object_from(compile_ir(require(compiler), tmp_path), tmp_path)
    assert ".debug_line" in sections(obj)


@pytest.mark.parametrize("compiler", COMPILERS, ids=compiler_names())
def test_the_line_table_names_the_statements_source_lines(compiler: Path,
                                                          tmp_path: Path):
    obj = object_from(compile_ir(require(compiler), tmp_path), tmp_path)
    dump = decoded_line(obj)
    assert "hello.ritz" in dump, "the table must name the source file"
    for line in STMT_LINES:
        assert re.search(rf"hello\.ritz\s+{line}\s+0x", dump), (
            f"line {line} has no address in the line table")
