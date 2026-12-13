"""A struct literal's field value builds the field's enum, not the enclosing
expression's (AGAST #6421).

    Some(F { a: x, b: if n > 1 then Some(y) else None })

ritz0 built the inner `Some(y)` as the outer `Option<F>`: an `if`
expression's branches take the expected enum in force, and a struct-literal
field only set its own enum when the value was a bare constructor, so the
outer `Some`'s slot leaked into the field. It refused valid code with
"`Some`'s payload is `F` but this argument has type `StrView`"
(projects/prism/src/broker/registry.ritz, `split_fields`). ritz1 accepted it.

Each row runs under all three compilers, so the value is the one checked.
"""

import os
import subprocess
from pathlib import Path

import pytest

import fast_link
from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"
COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

pytestmark = pytest.mark.integration

_STRUCT = ("struct F\n"
           "    a: i64\n"
           "    b: Option<i64>\n")

_READ = ("fn read(o: Option<F>) -> i32\n"
         "    match o\n"
         "        Some(f) =>\n"
         "            match f.b\n"
         "                Some(v) => (f.a + v) as i32\n"
         "                None => f.a as i32\n"
         "        None => 99\n")

# name -> (source, exit code)
PROGRAMS = {
    # The prism shape: the literal is itself a variant payload.
    "if_in_a_field_of_a_some_payload": (
        _STRUCT + _READ
        + "fn make(n: i64) -> Option<F>\n"
        "    Some(F { a: 3, b: if n > 1 then Some(n) else None })\n"
        "fn main() -> i32\n"
        "    read(make(4)) + read(make(0))\n", 10),
    # A StrView payload, as in registry.ritz: a type the outer slot can't hold.
    "strview_field_of_a_some_payload": (
        "struct G\n"
        "    b: Option<StrView>\n"
        "fn make(n: i64) -> Option<G>\n"
        "    Some(G { b: if n > 1 then Some(\"xy\") else None })\n"
        "fn main() -> i32\n"
        "    match make(2)\n"
        "        Some(g) =>\n"
        "            match g.b\n"
        "                Some(v) => v.len as i32\n"
        "                None => 50\n"
        "        None => 60\n", 2),
    # An `Ok` payload: the leak was any enclosing enum, not just Option.
    "if_in_a_field_of_an_ok_payload": (
        _STRUCT
        + "fn make(n: i64) -> Result<F, i32>\n"
        "    Ok(F { a: 1, b: if n == 0 then None else Some(n) })\n"
        "fn main() -> i32\n"
        "    match make(5)\n"
        "        Ok(f) =>\n"
        "            match f.b\n"
        "                Some(v) => (f.a + v) as i32\n"
        "                None => 40\n"
        "        Err(e) => e\n", 6),
}


def _run(compiler, tmp_path, src):
    path = tmp_path / "t.ritz"
    path.write_text(src)
    ll = tmp_path / f"t_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{tmp_path}")
    if compiler == "ritz0":
        proc = run_ritz0([str(path), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
        objs = [str(ll)]
    else:
        binary = RITZ1_BUILD / compiler
        # Never skip: the gate builds both ritz1 binaries before pytest.
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary), str(path), "-o", str(ll)], cwd=tmp_path,
                              env=env, capture_output=True, text=True, timeout=300)
        objs = [str(RITZ_START), str(ll)]
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0 and ll.exists(), f"{compiler} rejected:\n{src}\n{out}"
    exe = tmp_path / f"t_{compiler}"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                            "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler}: link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_a_struct_field_value_builds_the_fields_enum(tmp_path, compiler, name):
    src, want = PROGRAMS[name]
    assert _run(compiler, tmp_path, src) == want
