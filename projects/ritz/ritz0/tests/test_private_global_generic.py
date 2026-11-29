"""A generic fn's instance reads its own file's private globals (AGAST #5045).

A generic is instantiated in the module that names it at a type, so its body
is emitted there, not in the file that declares it.  ritz0 gave a private
module-level `var` internal linkage, so an instance in another module named a
symbol the linker could not see: ritz1's `sema_probe_expr<E>` failed to link
with "undefined reference to `g_sema_probe_map'".

Module-level variable names are unique across a ritz0 program (import
resolution refuses a duplicate, private or not), so there a private global
needs no per-file symbol the way a private fn does (#1858): it is a plain
symbol of its name. ritz1 links the ritzunit runner, whose private `g_out`
a test file may declare too, so since #5027 it names a private global as a
private fn, by its file's hash (`g_out__5e0ed276`), externally linked.

Every case runs ritz0 and both ritz1 binaries, compiles each file to its own
object as build.py does, links and runs (test_private_fn_no_clash.py's way).
"""

import os
import subprocess
from pathlib import Path

import pytest

import fast_link

from ritz0_inproc import run_ritz0

pytestmark = pytest.mark.integration

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1_selfhosted"]


def _compile(compiler, tmp_path, name):
    src = tmp_path / f"{name}.ritz"
    ll = tmp_path / f"{name}_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{tmp_path}")
    args = [str(src), "-o", str(ll)]
    if compiler == "ritz0":
        proc = run_ritz0(args + ["--no-runtime"], cwd=tmp_path, env=env, timeout=300)
    else:
        binary = RITZ1_BUILD / compiler
        # Never skip (#1327): the gate builds both ritz1 binaries before pytest.
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary)] + args, cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=300)
    return proc, ll


def _run(compiler, tmp_path, files):
    """Write `files`, compile each to its own object, link, run: the exit code."""
    objs = [str(RITZ_START)]
    for name, text in files.items():
        (tmp_path / f"{name}.ritz").write_text(text)
    for name in files:
        proc, ll = _compile(compiler, tmp_path, name)
        assert proc.returncode == 0 and ll.exists(), f"{compiler} rejected {name}:\n{proc.stderr}{proc.stdout}"
        objs.append(str(ll))
    exe = tmp_path / f"t_{compiler}"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                           "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler}: link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


# `check` adds what the trait answers to a private counter, which the importer's
# instance `check$Two` reads and writes; `probe_count`, a plain fn of the
# declaring file, reads the same storage back.
PROBE = """\
pub trait Answers
    fn kind_of(self: @Self, x: i64) -> i64

var probe_counter: i64 = 0

pub fn check<E: Answers>(em: @E, x: i64) -> i64
    probe_counter = probe_counter + em.kind_of(x)
    probe_counter

pub fn probe_count() -> i64
    probe_counter
"""

MAIN = """\
import probe

struct Two
    n: i64

impl Answers for Two
    fn kind_of(self: @Two, x: i64) -> i64
        self.n * x

fn main() -> i32
    let t: Two = Two { n: 2 }
    let a: i64 = check(@t, 3)
    let b: i64 = check(@t, 4)
    if a != 6 or b != 14 or probe_count() != 14
        return 1
    42
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_instance_in_an_importer_reads_its_files_private_global(compiler, tmp_path):
    assert _run(compiler, tmp_path, {"probe": PROBE, "main": MAIN}) == 42
