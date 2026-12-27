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
        # Never skip: the gate builds both ritz1 binaries before pytest.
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


def _run_table(compiler, tmp_path, programs):
    """Build and run each of `programs` (name -> (files, link order, exit
    code)) in a directory of its own.  One case per compiler holds every
    program (docs/TESTING.md, "What a ritz0 pytest case costs"); each that
    fails is named with its compiler, and every one runs."""
    failures = []
    for name, (files, order, want) in programs.items():
        where = tmp_path / name
        where.mkdir()
        _write(where, files)
        try:
            got = _run(compiler, where, order)
        except AssertionError as err:
            failures.append(f"{name} [{compiler}]: {err}")
            continue
        if got != want:
            failures.append(f"{name} [{compiler}]: exit {got}, want {want}")
    assert not failures, "\n\n".join(failures)


def _k_module(fn, value):
    """A module whose `pub fn {fn}` reads through its own private `K`."""
    return (f"const K: i32 = {value}\n\n"
            f"pub fn {fn}() -> i32\n"
            f"    K\n")


MA = _k_module("fa", 3)
MB = _k_module("fb", 4)
MAIN_AB = "import ma\nimport mb\n\nfn main() -> i32\n    fa() * 10 + fb()\n"


# A private f64 PI in one import beside a `pub` f32 PI in the other: the f32
# is the one the importer reads, its type and its value, whichever module is
# imported first.  Each check is an exit code of its own, so a wrong read
# names the expression it broke.
TRIG = ("const PI: f64 = 3.1415926535897931160e+00\n\n"
        "pub fn half_turn() -> f64\n    PI\n")
ANGLE = "pub const PI: f32 = 3.1415927\n"
PI_READER = ("\nfn main() -> i32\n"
             "    let top: f32 = PI\n"
             "    if (top * 1000000.0) as i64 != 3141592\n        return 1\n"
             "    if ((PI * 2.0) * 1000.0) as i64 != 6283\n        return 2\n"
             "    if not (1.5 < PI)\n        return 3\n"
             "    if (half_turn() * 1000.0) as i64 != 3141\n        return 4\n"
             "    0\n")
PI_IMPORTS = {
    "private_first": "import trig { half_turn }\nimport angle { PI }\n",
    "pub_first": "import angle { PI }\nimport trig { half_turn }\n",
}

# The same clash where Sema judges the const on its own: a bool condition and
# an integer narrowed into a `u8` slot.  `hid` has the private const, `seen` the `pub` one the
# importer reads.
CLASHES = {
    "bool": ("const K: i64 = 0\n",
             "pub const K: bool = true\n",
             "    if K\n        return 0\n    1\n"),
    "narrowed": ("const K: i64 = 300\n",
                 "pub const K: u8 = 200\n",
                 "    let k: u8 = K\n    (k as i32) - 200\n"),
}


def _clash(kind, hid_first):
    hid, seen, body = CLASHES[kind]
    hid_import, seen_import = "import hid { hid_k }\n", "import seen { K }\n"
    imports = hid_import + seen_import if hid_first else seen_import + hid_import
    return ({"hid": hid + "\npub fn hid_k() -> i32\n    1\n",
             "seen": seen,
             "t": imports + "\nfn main() -> i32\n" + body},
            ["hid", "seen", "t"], 0)


# name -> (files, link order, exit code).
PROGRAMS = {
    # The acceptance case: each module's calls reach its own K.
    "two_imports_each_with_a_private_k": (
        {"ma": MA, "mb": MB, "t": MAIN_AB}, ["ma", "mb", "t"], 34),
    # The compiled file's own private K is the one its body reads.
    "importer_private_beside_an_imports_private": (
        {"ma": MA,
         "t": "import ma\n\nconst K: i32 = 5\n\n"
              "fn main() -> i32\n    fa() * 10 + K\n"},
        ["ma", "t"], 35),
    # ma's private K and mb's `pub` one: t sees only mb's, ma only its own.
    "private_beside_an_unseen_pub_const": (
        {"ma": MA,
         "mb": "pub const K: i32 = 4\n\npub fn fb() -> i32\n    K\n",
         "t": "import ma\nimport mb\n\nfn main() -> i32\n"
              "    fa() * 9 + fb() * 2 + K\n"},
        ["ma", "mb", "t"], 39),
    # The netstack case: a private `K: i32` beside a `pub K: u8`.
    "private_const_beside_a_pub_const_of_another_type": (
        {"ma": MA,
         "mb": "pub const K: u8 = 6\n\npub fn fb() -> i32\n    K as i32\n",
         "t": "import ma\nimport mb\n\nfn main() -> i32\n"
              "    fa() * 10 + (K as i32)\n"},
        ["ma", "mb", "t"], 36),
    # A generic's body is its file's code wherever it is instantiated
    # (LANGUAGE_SPEC §15.2): `ma`'s instance emitted in t's object reads ma's
    # private K, not mb's `pub` K of the same name.
    "a_generic_body_reads_its_own_files_private_const": (
        {"ma": "const K: i32 = 3\n\n"
               "pub fn fa<T>(x: T) -> i32\n    K\n",
         "mb": "pub const K: i32 = 4\n\npub fn fb() -> i32\n    K\n",
         "t": "import ma\nimport mb\n\nfn main() -> i32\n"
              "    fa<i32>(1) * 10 + fb() + K\n"},
        ["ma", "mb", "t"], 38),
    # mb imports mc; both have a private K, and so does ma.  fa = 3,
    # fb = fc * 10 + 2 = 12.
    "nested_private_beside_its_importers_private": (
        {"ma": MA,
         "mc": _k_module("fc", 1),
         "mb": "import mc\n\nconst K: i32 = 2\n\n"
               "pub fn fb() -> i32\n    fc() * 10 + K\n",
         "t": MAIN_AB},
        ["ma", "mc", "mb", "t"], 42),
    **{f"private_f64_beside_a_pub_f32_{order}": (
        {"trig": TRIG, "angle": ANGLE, "t": imports + PI_READER},
        ["trig", "angle", "t"], 0) for order, imports in PI_IMPORTS.items()},
    **{f"private_{kind}_const_beside_a_pub_one_{order}": _clash(kind, hid_first)
       for kind in sorted(CLASHES)
       for order, hid_first in (("private_first", True), ("pub_first", False))},
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_each_module_reads_its_own_k(compiler, tmp_path):
    _run_table(compiler, tmp_path, PROGRAMS)
