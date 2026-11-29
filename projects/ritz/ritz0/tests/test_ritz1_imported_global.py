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
    "ritz1_bootstrap": RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap",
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
    """`@name`'s line after the `=`; a private global's symbol is
    `name__<8 hex digits of its file's hash>` (ritz1, AGAST #5027)."""
    m = re.search(rf'^@"?{name}(?:__[0-9a-f]{{8}})?"? = ([^\n]*)$', ir, re.MULTILINE)
    assert m, f"no @{name} in the IR:\n{ir[:2000]}"
    return m.group(1)


def _symbol(ir: str, name: str) -> str:
    m = re.search(rf'^@"?({name}(?:__[0-9a-f]{{8}})?)"? = ', ir, re.MULTILINE)
    assert m, f"no @{name} in the IR:\n{ir[:2000]}"
    return m.group(1)


def _tree(tmp_path: Path) -> Path:
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "g.ritz").write_text(G)
    (tmp_path / "main.ritz").write_text(MAIN)
    return tmp_path


def _importer_checks(compiler: str, root: Path) -> list[str]:
    """What is wrong with `compiler`'s IR for the tree, one line each."""
    wrong = []
    main = _emit_ir(compiler, root / "main.ritz", root / f"main.{compiler}.ll", root)
    g = _emit_ir(compiler, root / "a" / "g.ritz", root / f"g.{compiler}.ll", root)
    # The ticket's repro: main.ll references @big and holds none of its bytes.
    line = _global_line(main, "big")
    if not line.startswith("external global ") or "zeroinitializer" in line:
        wrong.append(f"@big in main.ll is not an external declaration: {line[:200]}")
    # `counter` is g's private global: main.ll names neither as storage.
    defined = [n.split("__")[0] for n in
               re.findall(r'^@"?(\w+)"? = (?:weak_odr |internal |)global ', main, re.MULTILINE)]
    if "big" in defined or "counter" in defined:
        wrong.append(f"main.ll defines an import's global: {defined}")
    # g.ll still holds the storage, initialiser included.
    big, counter = _global_line(g, "big"), _global_line(g, "counter")
    if "global [100000 x i8] zeroinitializer" not in big or "external" in big:
        wrong.append(f"g.ll does not define @big: {big[:200]}")
    if "global i64 7" not in counter:
        wrong.append(f"g.ll does not define @counter as 7: {counter[:200]}")
    # As ritz0: nothing merges by name, so neither is ODR (weak_odr), and
    # both are external, so a generic's instance in an importer links to a
    # private one (AGAST #5045). ritz1 names a private one by its file's
    # hash, as a private fn (AGAST #5027), so two files' are still two.
    if not big.startswith("global ") or _symbol(g, "big") != "big":
        wrong.append(f"pub @big is not plain external linkage under its name: {big[:200]}")
    if not counter.startswith("global "):
        wrong.append(f"private @counter is not external: {counter[:200]}")
    if compiler != "ritz0" and _symbol(g, "counter") == "counter":
        wrong.append("private @counter's symbol has no file hash")
    return wrong


def test_an_imported_global_is_declared_in_the_importer_defined_in_its_module(tmp_path):
    """One table over the compilers (suite cap, AGAST #5027): each row is a
    compiler's IR for the tree, checked four ways."""
    root = _tree(tmp_path)
    wrong = {c: _importer_checks(c, root) for c in COMPILERS}
    assert not any(wrong.values()), "\n".join(
        f"{c}: {w}" for c, ws in wrong.items() for w in ws)


# Two files' private `buf`s of two sizes (a program ritz0 refuses: its module
# vars share one namespace), as the ritzunit runner's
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


def test_two_files_private_globals_of_one_name_stay_two(tmp_path):
    (tmp_path / "small.ritz").write_text(SMALL)
    (tmp_path / "big.ritz").write_text(BIG)
    for compiler in sorted(RITZ1_BINS):
        small_ll, big_ll = tmp_path / f"small.{compiler}.ll", tmp_path / f"big.{compiler}.ll"
        small = _emit_ir(compiler, tmp_path / "small.ritz", small_ll, tmp_path)
        big = _emit_ir(compiler, tmp_path / "big.ritz", big_ll, tmp_path)
        assert _global_line(small, "buf").startswith("global [8 x i8]"), compiler
        assert _global_line(big, "buf").startswith("global [64 x i8]"), compiler
        assert _symbol(small, "buf") != _symbol(big, "buf"), f"{compiler}: one symbol for two bufs"
        exe = tmp_path / f"two_bufs.{compiler}"
        # small.ll first: the order in which weak_odr kept its 8-byte buffer.
        link = subprocess.run(
            ["clang", str(RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"),
             str(small_ll), str(big_ll), "-o", str(exe), "-nostdlib"],
            capture_output=True, text=True, timeout=300, check=False)
        assert link.returncode == 0, f"{compiler}: {link.stderr[-2000:]}"
        assert subprocess.run([str(exe)], timeout=60).returncode == 0, compiler
