"""ritz1: `g = "..."` into a `StrView` global (AGAST #6379).

THE DEFECT

ritz1 emits a bare `"..."` as a `%Span$u8`, and an un-annotated `let x =
"..."` local is one too. Every store site rebuilds such a value as the
layout-equal `%StrView` when the slot is a `StrView` (coerce_struct_ret_value)
except assignment to a struct-typed global, which stored the `%Span$u8`
register under `%StrView`. clang refused it ("'%.21' defined with type
'%"Span$u8"' but expected '%StrView'").

Found in harland: kfs.ritz takes `StrView` through `serial`'s re-export and
switches `g_kfs_boot_path` between two literals, so any host test whose import
closure reached kfs (one importing drivers.virtio.gpu) failed to compile.
The program has the same shape: two modules, `StrView` through a re-export.

Covered: a literal and a literal local, each into a `StrView` global; the
global is read back through the other module. The program returns 42, else a
distinct code per failed check. ritz0 is the oracle.

Cost (docs/TESTING.md "What a ritz0 pytest case costs"): each compiler
compiles the two modules on their own and fast_link links them with the
runtime start object.  No ritzlib body is called (`text` compares the bytes
itself), so nothing of ritzlib is compiled or linked; build.py did both,
at 325 CPU-s for the three rows.
"""

import os
import shutil
import subprocess
from pathlib import Path

import fast_link
import pytest
from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"

TEXT = """\
pub import ritzlib.strview { StrView }

pub fn text_len(s: StrView) -> i64
    s.len

pub fn same(a: StrView, b: StrView) -> bool
    if a.len != b.len
        return false
    for i in 0..a.len
        if a.ptr[i] != b.ptr[i]
            return false
    true
"""

MAIN = """\
import text { StrView, text_len, same }

var g_path: StrView = "/var/boots"

fn pick(home: bool)
    if home
        g_path = "/home/boots"
    else
        g_path = "/var/boots"

fn pick_local()
    let tmp = "/tmp/b"
    g_path = tmp

pub fn main() -> i32
    pick(true)
    if text_len(g_path) != 11 or not same(g_path, "/home/boots")
        return 1
    pick(false)
    if text_len(g_path) != 10 or not same(g_path, "/var/boots")
        return 2
    pick_local()
    if not same(g_path, "/tmp/b")
        return 3
    42
"""


def _compile(compiler: str, src: Path, tmp_path: Path) -> Path:
    """`src` compiled by `compiler` (no runtime) to `<stem>.ll`."""
    ll = src.with_suffix(".ll")
    env = dict(
        os.environ,
        RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}",
        RITZ_CACHE_DIR=str(tmp_path / "cas"),
    )
    if compiler == "ritz0":
        proc = run_ritz0(
            ["--no-runtime", str(src), "-o", str(ll)],
            cwd=tmp_path,
            env=env,
            timeout=300,
        )
    else:
        binary = RITZ1_BUILD / compiler
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run(
            [str(binary), str(src), "-o", str(ll)],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    assert proc.returncode == 0, (
        f"{compiler} {src.name}:\n{(proc.stdout + proc.stderr)[-2000:]}"
    )
    return ll


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("clang") is None, reason="clang not on PATH")
@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap", "ritz1"])
def test_strview_global_takes_a_literal(ritz1_bin, tmp_path, compiler):
    """Before the fix, ritz1: `store %StrView <%Span$u8>` -> clang error."""
    (tmp_path / "text.ritz").write_text(TEXT)
    (tmp_path / "main.ritz").write_text(MAIN)
    lls = [
        str(_compile(compiler, tmp_path / f, tmp_path))
        for f in ("text.ritz", "main.ritz")
    ]
    exe = tmp_path / "svglob"
    link = fast_link.clang(
        ["clang", "-w", *lls, str(RITZ_START), "-o", str(exe), "-nostdlib"],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert link.returncode == 0, link.stderr[-2000:]
    run = subprocess.run([str(exe)], capture_output=True, timeout=60, check=False)
    assert run.returncode == 42
