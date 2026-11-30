"""AGAST #5402: a nested field through a spilled `*T` param is a GEP + load.

THE DEFECT

A `*T` parameter is spilled to a local slot like any other, so `w.core.state`
with `w: *Outer` and `core` a struct field reached the general path and
materialised the whole nested struct first:

    %p     = load ptr, ptr %w
    %core  = load %Core, ptr %f          ; the WHOLE nested struct
    %state = extractvalue %Core %core, 0

For squeeze's GzipWriter/DeflateStream (one nested struct of ~290 KB) that
`load %Core` crashed LLVM 21.1.8 in `SelectionDAG::ReplaceAllUsesWith` at
-O0, which is what failed the fuzz build of projects/squeeze/fuzz/gzip.ritz.

THE FIX

`_struct_place_addr` reads the pointer out of a `*T` local slot, so the chain
GEPs to the field and loads only it.
"""

import subprocess

import pytest

from test_large_struct_copy import _ll

COMPILERS = ("ritz0", "ritz1_bootstrap", "ritz1_selfhosted")

# The shape of squeeze's DeflateStream: tall enough that a whole-struct load
# crashes LLVM 21.1.8 at -O0, not merely wasteful.
SOURCE = """\
struct Core
    state: i32
    a: [32768]u8
    b: [32768]i32
    c: [32768]i32

struct Outer
    core: Core

pub fn read_state(w: *Outer) -> i32
    w.core.state

pub fn write_state(w: *Outer, v: i32)
    w.core.state = v
"""


def _whole_core_loads(text: str) -> list:
    """`load %<module>.Core, ptr` lines: the nested struct read first-class."""
    return [
        ln.strip()
        for ln in text.splitlines()
        if "load %" in ln and "Core" in ln.split("load %", 1)[1].split(",", 1)[0]
    ]


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_nested_field_loads_only_the_field(ritz1_bin, tmp_path, compiler):
    text = _ll(compiler, tmp_path, "nested_field", SOURCE).read_text()
    loads = _whole_core_loads(text)
    assert not loads, f"whole nested-struct loads survive: {loads}"


@pytest.mark.integration
def test_nested_field_ir_compiles_with_clang_at_o0(ritz1_bin, tmp_path):
    ir = _ll("ritz0", tmp_path, "nested_field_clang", SOURCE)
    obj = tmp_path / "nested_field.o"
    proc = subprocess.run(
        ["clang", "-c", "-O0", str(ir), "-o", str(obj)],
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0 and obj.exists(), (
        f"clang -O0 failed on the nested-field IR:\n{proc.stderr[-2000:]}"
    )
