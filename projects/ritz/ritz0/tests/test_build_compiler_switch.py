"""`build.py build --compiler X` must relink a binary another compiler produced.

AGAST #1360: `<pkg>/build/debug/<bin>` was not keyed on the compiler that
built it. Building with ritz1 and then with ritz0 (no clean) left ritz1's
binary in place while printing `🔨 ... ✓`, and vice versa: whichever compiler
ran first won. The per-compiler object caches (.ritz-cache, .ritz-cache-ritz1)
were already partitioned; the linked output was not.

#1382's provenance manifest (`build/<profile>/<name>.manifest.json`) records
the compiler name and hash, which closes this. tools/test_build_binary_provenance.py
covers it only by REWRITING the manifest's compiler field. These tests run the
real switch, end to end, with both real compilers, in both directions.

The two compilers are told apart by the binary's bytes: ritz0 and ritz1 emit
different IR for the same source, so their linked binaries differ. The
`distinct` fixture asserts that precondition. If ritz1 ever reaches byte
parity with ritz0 on this fixture, it fails loudly instead of letting the
switch tests pass for the wrong reason. Swap the fixture then.

The fixture reaches ritzlib (a Vec, its iterator and a formatted print), so
hosted --gc-sections leaves enough of each compiler's code to tell them apart;
a struct and a loop alone link byte-identical.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

# xdist_group("tree") (AGAST #1804): build.py without --no-cache reads and writes the
# shared projects/ritz/.ritz-cache{,-ritz1}.  Tests in the group
# run on one xdist worker, one at a time; see conftest.py.
pytestmark = pytest.mark.xdist_group("tree")

RITZ_ROOT = Path(__file__).resolve().parents[2]
BUILD_PY = RITZ_ROOT / "build.py"
RITZ1_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap"
BIN_NAME = "exitcode"

# ritz0 and ritz1 link this to different bytes; both exit 42 (0+1+2+3 + 36).
FIXTURE_TOML = f'''[package]
name = "{BIN_NAME}"
version = "0.1.0"
'''
FIXTURE_SRC = """\
import ritzlib.gvec { Vec, vec_new }

struct Pair
    a: i32
    b: i32

fn sum(p: Pair) -> i32
    p.a + p.b

fn main() -> i32
    var xs: Vec<i64> = vec_new<i64>()
    for i in 0..4
        xs.push(i)
    var total: i64 = 0
    for x in xs
        total = total + x
    print("total {total}\\n")
    sum(Pair { a: total as i32, b: 36 })
"""


@pytest.fixture
def pkg(tmp_path, ritz1_bin):
    dst = tmp_path / "pkg"
    (dst / "src").mkdir(parents=True)
    (dst / "ritz.toml").write_text(FIXTURE_TOML)
    (dst / "src" / "main.ritz").write_text(FIXTURE_SRC)
    return dst


def binary(pkg: Path) -> Path:
    return pkg / "build" / "debug" / BIN_NAME


def manifest(pkg: Path) -> dict:
    return json.loads((pkg / "build" / "debug" / f"{BIN_NAME}.manifest.json").read_text())


def build(pkg: Path, compiler: str) -> str:
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    r = subprocess.run(
        [sys.executable, str(BUILD_PY), "build", str(pkg), "--compiler", compiler],
        capture_output=True, text=True, cwd=RITZ_ROOT, env=env, timeout=600,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def clean(pkg: Path) -> None:
    shutil.rmtree(pkg / "build", ignore_errors=True)


def run_exit(pkg: Path) -> int:
    return subprocess.run([str(binary(pkg))], timeout=30).returncode


@pytest.fixture
def distinct(pkg):
    """Clean-build reference hashes per compiler, and the precondition that they differ."""
    ref = {}
    for compiler in ("ritz0", "ritz1_bootstrap"):
        clean(pkg)
        build(pkg, compiler)
        assert run_exit(pkg) == 42, f"{compiler} miscompiled the fixture"
        ref[compiler] = sha(binary(pkg))
    assert ref["ritz0"] != ref["ritz1_bootstrap"], (
        "ritz0 and ritz1 now link byte-identical binaries for this fixture, so "
        "these tests can no longer tell which compiler built the output. "
        "Pick a fixture where they differ (see module docstring)."
    )
    clean(pkg)
    return ref


@pytest.mark.integration
@pytest.mark.parametrize("first,second", [("ritz1_bootstrap", "ritz0"), ("ritz0", "ritz1_bootstrap")])
def test_switching_compiler_relinks_build_debug(pkg, distinct, first, second):
    """The ticket's repro: steps A->B (ritz1 then ritz0) and C->D (ritz0 then ritz1)."""
    build(pkg, first)
    assert sha(binary(pkg)) == distinct[first]

    out = build(pkg, second)  # no clean in between
    assert sha(binary(pkg)) == distinct[second], (
        f"--compiler {second} left {first}'s binary in build/debug:\n{out}"
    )
    assert "up to date" not in out


@pytest.mark.integration
def test_switching_back_relinks_again(pkg, distinct):
    """ritz0 -> ritz1 -> ritz0: the stamp tracks the LAST compiler, not the first."""
    for compiler in ("ritz0", "ritz1_bootstrap", "ritz0"):
        build(pkg, compiler)
        assert sha(binary(pkg)) == distinct[compiler], f"after --compiler {compiler}"


@pytest.mark.integration
def test_manifest_records_the_last_compiler(pkg, distinct):
    """The stamp next to the binary names whichever compiler linked it most recently."""
    for compiler in ("ritz1_bootstrap", "ritz0", "ritz1_bootstrap"):
        build(pkg, compiler)
        assert manifest(pkg)["compiler"] == compiler


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap"])
def test_same_compiler_rebuild_stays_up_to_date(pkg, distinct, compiler):
    """Control: keying on the compiler must not disable the fast path."""
    build(pkg, compiler)
    out = build(pkg, compiler)
    assert "up to date" in out, out
    assert sha(binary(pkg)) == distinct[compiler]
