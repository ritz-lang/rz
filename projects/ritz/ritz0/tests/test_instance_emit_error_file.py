#!/usr/bin/env python3
"""An error in an imported generic's instance names the generic's file (AGAST #5999).

`bad<i32>(3)` in main.ritz instantiates `bad` from dup.ritz, and ritz1 checks
and emits the instance in main.ritz's object. Its errors must name dup.ritz,
whose line and column they give: under main.ritz's name they send the reader
to the file that made the instance (in a package's tests, the test-support
file) instead of the lib module with the error.

One row per way ritz1 locates an error: `emit_nd_error_sv` (`slice`),
Sema's `sema_error_at` (`index`), `emit_ir_error_begin` (`member`) and the
byval refusal, made before the instance's body is emitted (`byval`). ritz0's
spans carry their file, so it is the reference; its words differ for
`member`, so a row pins the location, not the message.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
from ritz0_inproc import run_ritz0
from test_ref_into_value import COMPILERS, RITZ1_BUILD, RITZ_ROOT

pytestmark = pytest.mark.integration

_HUGE = ("pub struct Huge\n    a: [2147483647]u8\n    b: [2147483647]u8\n"
         "    c: [2147483647]u8\n\n")

# name: (dup.ritz, main's call, the error's line and column in dup.ritz).
CASES = {
    "slice": ("pub fn bad<T>(t: T) -> i32\n    let x: [4]u8 = [0; 4]\n    let y = x[1..2]\n    0\n",
              "bad<i32>(3)", 3, 13),
    "index": ("pub fn bad<T>(t: T) -> i32\n    let a: i32 = 3\n    let b = a[0]\n    0\n",
              "bad<i32>(3)", 3, 14),
    "member": ("pub fn bad<T>(t: T) -> i32\n    let n = dup.thing\n    0\n", "bad<i32>(3)", 2, 13),
    # Refused before the body is emitted: main's own frame error names main.ritz.
    "byval": (_HUGE + "pub fn bad<T>(t: T, h: Huge) -> i32\n    0\n",
              "let p: *Huge = null\n    bad<i32>(3, *p)", 6, 21),
}

_MAIN = "import dup\npub fn main() -> i32\n    {call}\n"


def _compile(tmp_path: Path, compiler: str, module: str, call: str):
    (tmp_path / "dup.ritz").write_text(module)
    main = tmp_path / "main.ritz"
    main.write_text(_MAIN.format(call=call))
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{tmp_path}")
    args = [str(main), "-o", str(tmp_path / "main.ll")]
    if compiler == "ritz0":
        proc = run_ritz0(args, cwd=tmp_path, env=env, timeout=300)
    else:
        binary = RITZ1_BUILD / compiler
        # Never skip (#1327): the gate builds both ritz1 binaries before pytest.
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary), *args], check=False, cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=300)
    return proc.returncode, proc.stdout + proc.stderr


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(CASES))
def test_error_names_the_generics_file(request, tmp_path, compiler, name):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    module, call, line, col = CASES[name]
    rc, out = _compile(tmp_path, compiler, module, call)
    assert rc != 0, out
    # The error is the line at dup.ritz's line and column, and no error at
    # that place names another file.
    at = [ln for ln in out.splitlines() if f":{line}:{col}: " in ln and ": note: " not in ln]
    assert at, out
    assert all(re.search(rf"(^|[\s/])dup\.ritz:{line}:{col}: ", ln) for ln in at), out
