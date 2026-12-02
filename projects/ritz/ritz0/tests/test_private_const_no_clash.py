"""A private const is visible only in its own module (AGAST #5478,
LANGUAGE_SPEC §15.2, §15.3).

Two modules may each declare a private `const K` without a clash: neither is
visible outside its own file, so neither lands in the importer's namespace.
Once, every private const was merged into one flat namespace, so two modules'
private constants of one name were compared and rejected as "Conflicting
constant definition" even when no file saw both; packages renamed theirs to
dodge it.

A private const does not clash with an imported `pub const` of the same name
either, even when the two types differ (ritzlib's private `IPPROTO_TCP: i32`
beside netstack's `pub IPPROTO_TCP: u8`).

A use of another module's private const is an error in the importer, not a
silent read.

Every case runs ritz0 and both ritz1 binaries, compiles each file to its own
object as build.py does, links and runs.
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

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

CONFLICT = "Conflicting constant definition"


def _write(tmp_path, files):
    for name, text in files.items():
        (tmp_path / f"{name}.ritz").write_text(text)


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


def _run(compiler, tmp_path, names):
    """Compile each file to its own object, link, run; return the exit code."""
    objs = [str(RITZ_START)]
    for name in names:
        proc, ll = _compile(compiler, tmp_path, name)
        out = proc.stderr + proc.stdout
        assert proc.returncode == 0 and ll.exists(), f"{compiler} rejected {name}:\n{out}"
        assert CONFLICT not in out, out
        objs.append(str(ll))
    exe = tmp_path / f"t_{compiler}"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                           "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler}: link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


def _k_module(fn, value):
    """A module whose `pub fn {fn}` reads through its own private `K`."""
    return (f"const K: i32 = {value}\n\n"
            f"pub fn {fn}() -> i32\n"
            f"    K\n")


MA = _k_module("fa", 3)
MB = _k_module("fb", 4)
MAIN_AB = "import ma\nimport mb\n\nfn main() -> i32\n    fa() * 10 + fb()\n"


@pytest.mark.parametrize("compiler", COMPILERS)
def test_two_imports_each_with_a_private_k(compiler, tmp_path):
    """The acceptance case: each module's calls reach its own K."""
    _write(tmp_path, {"ma": MA, "mb": MB, "t": MAIN_AB})
    assert _run(compiler, tmp_path, ["ma", "mb", "t"]) == 34


@pytest.mark.parametrize("compiler", COMPILERS)
def test_importer_private_beside_an_imports_private(compiler, tmp_path):
    """The compiled file's own private K is the one its body reads."""
    _write(tmp_path, {
        "ma": MA,
        "t": "import ma\n\nconst K: i32 = 5\n\n"
             "fn main() -> i32\n    fa() * 10 + K\n"})
    assert _run(compiler, tmp_path, ["ma", "t"]) == 35


@pytest.mark.parametrize("compiler", COMPILERS)
def test_private_beside_an_unseen_pub_const(compiler, tmp_path):
    """ma's private K and mb's `pub` one: t sees only mb's, ma only its own."""
    _write(tmp_path, {
        "ma": MA,
        "mb": "pub const K: i32 = 4\n\npub fn fb() -> i32\n    K\n",
        "t": "import ma\nimport mb\n\nfn main() -> i32\n"
             "    fa() * 9 + fb() * 2 + K\n"})
    assert _run(compiler, tmp_path, ["ma", "mb", "t"]) == 39


@pytest.mark.parametrize("compiler", COMPILERS)
def test_private_const_beside_a_pub_const_of_another_type(compiler, tmp_path):
    """The netstack case: a private `K: i32` beside a `pub K: u8`."""
    _write(tmp_path, {
        "ma": MA,
        "mb": "pub const K: u8 = 6\n\npub fn fb() -> i32\n    K as i32\n",
        "t": "import ma\nimport mb\n\nfn main() -> i32\n"
             "    fa() * 10 + (K as i32)\n"})
    assert _run(compiler, tmp_path, ["ma", "mb", "t"]) == 36


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_generic_body_reads_its_own_files_private_const(compiler, tmp_path):
    """A generic's body is its file's code wherever it is instantiated
    (LANGUAGE_SPEC §15.2): `ma`'s instance emitted in t's object reads ma's
    private K, not mb's `pub` K of the same name."""
    _write(tmp_path, {
        "ma": "const K: i32 = 3\n\n"
              "pub fn fa<T>(x: T) -> i32\n    K\n",
        "mb": "pub const K: i32 = 4\n\npub fn fb() -> i32\n    K\n",
        "t": "import ma\nimport mb\n\nfn main() -> i32\n"
             "    fa<i32>(1) * 10 + fb() + K\n"})
    assert _run(compiler, tmp_path, ["ma", "mb", "t"]) == 38


@pytest.mark.parametrize("compiler", COMPILERS)
def test_nested_private_beside_its_importers_private(compiler, tmp_path):
    """mb imports mc; both have a private K, and so does ma."""
    _write(tmp_path, {
        "ma": MA,
        "mc": _k_module("fc", 1),
        "mb": "import mc\n\nconst K: i32 = 2\n\n"
              "pub fn fb() -> i32\n    fc() * 10 + K\n",
        "t": MAIN_AB})
    # fa = 3, fb = fc * 10 + 2 = 12
    assert _run(compiler, tmp_path, ["ma", "mc", "mb", "t"]) == 42

