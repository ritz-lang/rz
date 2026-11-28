"""AGAST #5027: an imported `var` is declared, not defined, in the importer.

ritz1's emit_global_vars walked every global the module could see, its
imports' included, and defined each one `weak_odr` with its full storage.
The linker kept one copy as the symbol, but every importer's object still
carried its own copy's bytes: a ritz1-built harland kernel's .bss was
24 MiB (ritz0: 3 MiB) and ran over OVMF's ACPI NVS at 8 MiB.  ritz0 defines
a global only in the module that declares it and emits an importer's
reference as `external global`; ritz1 now does the same.

    # a/g.ritz                       # main.ritz
    pub var big: [100000]u8          import a.g { big, touch }
    pub fn touch() -> u8
        big[1] = 3                   fn main() -> i32
        big[1]                           touch()
                                         big[1] as i32 - 3
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from test_ref_into_value import COMPILERS

pytestmark = pytest.mark.integration

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BINS = {
    "ritz1": RITZ_ROOT / "ritz1" / "build" / "ritz1",
    "ritz1_selfhosted": RITZ_ROOT / "ritz1" / "build" / "ritz1_selfhosted",
}

G = """\
pub var big: [100000]u8
var counter: i64 = 7

pub fn touch() -> u8
    big[1] = 3
    counter = counter + 1
    big[1]
"""

MAIN = """\
import a.g { big, touch }

fn main() -> i32
    touch()
    big[1] as i32 - 3
"""


def _emit_ir(compiler: str, src: Path, out: Path, root: Path) -> str:
    env = dict(os.environ, RITZ_PATH=f"{root}:{RITZ_ROOT}")
    if compiler == "ritz0":
        cmd = ["python3", str(RITZ_ROOT / "ritz0" / "ritz0.py"), "--no-runtime",
               str(src), "-o", str(out)]
    else:
        cmd = [str(RITZ1_BINS[compiler]), str(src), "-o", str(out)]
    proc = subprocess.run(cmd, cwd=root, env=env, capture_output=True,
                          text=True, timeout=600, check=False)
    assert proc.returncode == 0 and out.exists(), proc.stdout[-2000:] + proc.stderr[-2000:]
    return out.read_text()


def _global_line(ir: str, name: str) -> str:
    m = re.search(rf'^@"?{name}"? = ([^\n]*)$', ir, re.MULTILINE)
    assert m, f"no @{name} in the IR:\n{ir[:2000]}"
    return m.group(1)


def _tree(tmp_path: Path) -> Path:
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "g.ritz").write_text(G)
    (tmp_path / "main.ritz").write_text(MAIN)
    return tmp_path


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_importer_declares_the_global_external(tmp_path, compiler):
    """The ticket's repro: main.ll references @big; it holds none of its bytes."""
    root = _tree(tmp_path)
    ir = _emit_ir(compiler, root / "main.ritz", root / "main.ll", root)
    line = _global_line(ir, "big")
    assert line.startswith("external global "), f"@big in main.ll: {line[:200]}"
    assert "zeroinitializer" not in line, line[:200]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_importer_defines_none_of_the_imports_globals(tmp_path, compiler):
    """`counter` is g's private global: main.ll names it nowhere as storage."""
    root = _tree(tmp_path)
    ir = _emit_ir(compiler, root / "main.ritz", root / "main.ll", root)
    defined = re.findall(r'^@"?(\w+)"? = (?:weak_odr |internal |)global ', ir, re.MULTILINE)
    assert "big" not in defined and "counter" not in defined, defined


@pytest.mark.parametrize("compiler", COMPILERS)
def test_the_declaring_module_defines_the_global(tmp_path, compiler):
    """g.ll still holds the storage, initialiser included."""
    root = _tree(tmp_path)
    ir = _emit_ir(compiler, root / "a" / "g.ritz", root / "g.ll", root)
    big = _global_line(ir, "big")
    assert "global [100000 x i8] zeroinitializer" in big, big[:200]
    assert "external" not in big, big[:200]
    counter = _global_line(ir, "counter")
    assert "global i64 7" in counter, counter[:200]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_pub_global_is_external_and_a_private_one_internal(tmp_path, compiler):
    """As ritz0: nothing merges by name, so neither is ODR (weak_odr)."""
    root = _tree(tmp_path)
    ir = _emit_ir(compiler, root / "a" / "g.ritz", root / "g.ll", root)
    assert _global_line(ir, "big").startswith("global "), _global_line(ir, "big")[:200]
    assert _global_line(ir, "counter").startswith("internal global "), \
        _global_line(ir, "counter")[:200]


# Two files' private `buf`s of two sizes, as the ritzunit runner's
# `var g_out: [8192]u8` and squeeze's test_fixed_huffman_pin `[65536]u8`.
# weak_odr bound both names to one buffer (the first object's), and the
# larger file's writes ran past it into the next global.
SMALL = """\
var buf: [8]u8

pub fn small_fill() -> i32
    for i in 0..8
        buf[i] = 1
    buf[7] as i32
"""

BIG = """\
import small { small_fill }

var buf: [64]u8

fn main() -> i32
    for i in 0..64
        buf[i] = 2
    small_fill()
    for i in 0..64
        if buf[i] != 2
            return (10 + i) as i32
    0
"""


@pytest.mark.parametrize("compiler", sorted(RITZ1_BINS))
def test_two_files_private_globals_of_one_name_stay_two(tmp_path, compiler):
    (tmp_path / "small.ritz").write_text(SMALL)
    (tmp_path / "big.ritz").write_text(BIG)
    small = _emit_ir(compiler, tmp_path / "small.ritz", tmp_path / "small.ll", tmp_path)
    big = _emit_ir(compiler, tmp_path / "big.ritz", tmp_path / "big.ll", tmp_path)
    assert _global_line(small, "buf").startswith("internal global [8 x i8]")
    assert _global_line(big, "buf").startswith("internal global [64 x i8]")
    exe = tmp_path / "two_bufs"
    # small.ll first: the order in which weak_odr kept its 8-byte buffer.
    link = subprocess.run(
        ["clang", str(RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"),
         str(tmp_path / "small.ll"), str(tmp_path / "big.ll"),
         "-o", str(exe), "-nostdlib"],
        capture_output=True, text=True, timeout=300, check=False)
    assert link.returncode == 0, link.stderr[-2000:]
    assert subprocess.run([str(exe)], timeout=60).returncode == 0
