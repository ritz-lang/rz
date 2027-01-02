"""`[[export]]` keeps a fn's or `var`'s bare name as its link symbol
(LANGUAGE_SPEC §17.9).

A private fn's symbol carries its file (`helper__5e0ed276`), and so does a
private `var`'s on ritz1, so `asm`, a linker script or another file's
`extern fn` can't name it.  An exported one is reached by the name as
written, `pub` or not, and that name is one per program: two definitions of
it are an error where one compile sees both, and a duplicate symbol at link.
Private stays private: exporting a fn does not let another file call it.
"""

import os
import re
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
every_compiler = pytest.mark.parametrize("compiler", COMPILERS)


def _write(tmp_path, files):
    for name, text in files.items():
        (tmp_path / f"{name}.ritz").write_text(text)


def _compile(compiler, tmp_path, name, *flags):
    ll = tmp_path / f"{name}_{compiler}.ll"
    args = [str(tmp_path / f"{name}.ritz"), "-o", str(ll), *flags]
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{tmp_path}")
    if compiler == "ritz0":
        return run_ritz0(args + ["--no-runtime"], cwd=tmp_path, env=env, timeout=300), ll
    binary = RITZ1_BUILD / compiler
    # Never skip: the gate builds both ritz1 binaries before pytest.
    assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
    return subprocess.run([str(binary)] + args, cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=300), ll


def _ir(compiler, tmp_path, name):
    proc, ll = _compile(compiler, tmp_path, name)
    assert proc.returncode == 0, f"{compiler} {name}:\n{proc.stdout}{proc.stderr}"
    return ll


def _link(compiler, tmp_path, names):
    exe = tmp_path / f"prog_{compiler}"
    objects = [str(_ir(compiler, tmp_path, name)) for name in names]
    link = fast_link.clang(
        ["clang", "--target=x86_64-unknown-linux-gnu", "-O0", str(RITZ_START), *objects,
         "-o", str(exe), "-nostdlib", "-no-pie"], capture_output=True, text=True)
    return link, exe


def _run(compiler, tmp_path, files):
    _write(tmp_path, files)
    link, exe = _link(compiler, tmp_path, list(files))
    assert link.returncode == 0, f"{compiler} did not link:\n{link.stderr}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


def _refused(compiler, tmp_path, files, main, at, message):
    _write(tmp_path, files)
    proc, _ = _compile(compiler, tmp_path, main)
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, f"{compiler} accepted it:\n{out}"
    assert re.search(rf"{re.escape(at)}\b", out), f"{compiler}: not located at {at}:\n{out}"
    assert message in out, f"{compiler}: {message!r} not in:\n{out}"


def _every_row(compiler, tmp_path, rows, check):
    """`check` each row in a directory of its own; report every row that fails."""
    failures = []
    for name, row in rows.items():
        row_dir = tmp_path / name
        row_dir.mkdir()
        try:
            check(compiler, row_dir, *row)
        except AssertionError as error:
            failures.append(f"{name}: {error}")
    assert not failures, "\n\n".join(failures)


# --- the bare name is the symbol ---------------------------------------------

# A private exported fn and var, reached from another object by `extern`, and
# the fn from its own file's asm too.
PROVIDER = """\
[[export]]
var counter: i64 = 30

[[export]]
fn bump(by: i64) -> i64
    counter += by
    counter

[[naked]]
fn bump_by_asm(by: i64) -> i64
    asm x86_64:
        jmp bump

pub fn bump_twice(by: i64) -> i64
    bump(by)
    bump_by_asm(by)
"""

CONSUMER = """\
extern fn bump(by: i64) -> i64
extern var counter: i64

fn main() -> i32
    bump(12)
    counter as i32
"""

# `pub` decides who may call it, `[[export]]` its symbol: the two combine.
PUB_PROVIDER = PROVIDER.replace("]]\nfn bump", "]]\npub fn bump").replace("]]\nvar", "]]\npub var")

# `= extern` is the same header without its body, so it names the same symbol.
DECL_CONSUMER = CONSUMER.replace("extern fn bump(by: i64) -> i64",
                                 "[[export]]\nfn bump(by: i64) -> i64 = extern")

# One file's exported private `step` beside two other files' private ones, the
# importer's among them: each file, and a generic of it instantiated in the
# importer, runs its own.
STEP_LIB = """\
[[export]]
fn step() -> i32
    40

pub fn lib_step() -> i32
    step()

pub fn generic_step<T>(x: T) -> i32
    step()
"""

OTHER_LIB = """\
fn step() -> i32
    7

pub fn other_step<T>(x: T) -> i32
    step()
"""

STEP_MAIN = """\
import {first}
import {second}

fn step() -> i32
    1

fn main() -> i32
    if lib_step() != 40 or generic_step(0) != 40
        return 1
    if other_step(0) != 7
        return 2
    step() + 41
"""

STEP_LIBS = {"step_lib": STEP_LIB, "other_lib": OTHER_LIB}

# Each target's variant is exported; one of them is in any one program.
VARIANTS = """\
[[export, target_os = "linux"]]
fn os_code() -> i32
    42

[[export, target_os = "harland"]]
fn os_code() -> i32
    1

fn main() -> i32
    os_code()
"""

RUNS_42 = {
    "private": {"provider": PROVIDER, "main": CONSUMER},
    "pub": {"provider": PUB_PROVIDER, "main": CONSUMER},
    "declaration_only": {"provider": PROVIDER, "main": DECL_CONSUMER},
    "exported_imported_first": {
        **STEP_LIBS, "main": STEP_MAIN.format(first="step_lib", second="other_lib")},
    "exported_imported_second": {
        **STEP_LIBS, "main": STEP_MAIN.format(first="other_lib", second="step_lib")},
    "target_variants": {"main": VARIANTS},
}


def _runs_42(compiler, tmp_path, files):
    assert _run(compiler, tmp_path, files) == 42


@every_compiler
def test_exported_names_are_the_symbols(compiler, tmp_path):
    _every_row(compiler, tmp_path, {name: (files,) for name, files in RUNS_42.items()}, _runs_42)


# --- one definition per program, and still private ---------------------------

def _exports(item):
    return f"[[export]]\n{item}"


TICK_FN = "fn tick() -> i32\n    1\n"
TICK_VAR = "var tick: i32 = 1\n"
MAIN = "fn main() -> i32\n    0\n"
GATED_TICK = '[[target_os = "harland"]]\n' + _exports(TICK_FN)
FN_CONFLICT = "Conflicting function definition for 'tick': defined in both {a} and {b}"
CONFLICT = "Conflicting exported definition for 'tick': defined in both {a} and {b}"

# a.ritz, b.ritz, where in b.ritz, the message.
CONFLICTS = {
    "fn_fn": (_exports(TICK_FN), _exports(TICK_FN), "2:1", FN_CONFLICT),
    "var_var": (_exports(TICK_VAR), _exports(TICK_VAR), "2:1", CONFLICT),
    "var_fn": (_exports(TICK_VAR), _exports(TICK_FN), "2:1", CONFLICT),
    "fn_var": (_exports(TICK_FN), _exports(TICK_VAR), "2:1", CONFLICT),
    # Both have the bare name as their symbol, whoever can see them.
    "hidden_pub_fn": (f"pub {TICK_FN}", _exports(TICK_FN), "2:1", FN_CONFLICT),
    # A name is one per program on every target, whichever is compiled for.
    "gated_to_another_target": (GATED_TICK, GATED_TICK, "3:1", FN_CONFLICT),
}


def _conflicts(compiler, tmp_path, a, b, at, message):
    files = {"a": a, "b": b, "main": f"import a\nimport b\n\n{MAIN}"}
    _refused(compiler, tmp_path, files, "main", f"b.ritz:{at}",
             message.format(a=tmp_path / "a.ritz", b=tmp_path / "b.ritz"))


@every_compiler
def test_two_exported_definitions_in_one_closure(compiler, tmp_path):
    _every_row(compiler, tmp_path, CONFLICTS, _conflicts)


@every_compiler
def test_exported_names_past_one_compile(compiler, tmp_path):
    """No compile sees both definitions: the link refuses them.  And the name
    being global does not let another file call a private fn."""
    _write(tmp_path, {"a": _exports(TICK_FN), "b": _exports(TICK_FN), "main": MAIN})
    link, _ = _link(compiler, tmp_path, ["a", "b", "main"])
    assert link.returncode != 0
    assert "tick" in link.stderr, link.stderr
    files = {"step_lib": STEP_LIB,
             "caller": "import step_lib\n\nfn main() -> i32\n    step()\n"}
    _refused(compiler, tmp_path, files, "caller", "caller.ritz:4:5", "private")
