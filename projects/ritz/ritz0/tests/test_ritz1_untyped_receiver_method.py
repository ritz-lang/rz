"""AGAST #5339: an untyped receiver must not instantiate a method everywhere.

`var b = make_buf(@&s)` with a generic `fn make_buf<S>(s: @&S) -> Buf` left
`b` untracked, because the local tracker learned a call's return type only
from a non-generic callee. `b.insert(..)` was then "the receiver's type is
unknown", so monomorph wanted `insert` at every instance of the generic impl
that defines it: every `Vec<T>` in the module. That emitted dead
`Vec$<X>_insert` / `_ensure_cap` / `_grow` functions (and `ptr_read$<X>`), as
`projects/buddhafinger/test/test_save.ritz` did for Change, Line, String,
i64, u8, *u8, ... -- IR bloat and compile time, exposing codegen bugs in
functions nothing calls.

`make_buf`'s return type names none of its type parameters, so it is the
local's type whatever `S` turns out to be. Tracking it types the receiver and
only the called instance is generated.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap"

# A concrete `Buf.insert` called through a local whose type comes from a
# generic callee's concrete return, in a module that also has a Vec instance.
PROGRAM = """\
import ritzlib.gvec

struct Buf
    n: i64

impl Buf
    fn insert(self: @&Buf, x: i64) -> i64
        self.n + x

fn make_buf<S>(s: @&S) -> Buf
    Buf { n: 1 }

pub fn main() -> i32
    var v = vec_new<i64>()
    v.push(1)
    var s: i64 = 2
    var b = make_buf(@&s)
    let r = b.insert(3)
    let n = v.len()
    return (r + n) as i32
"""


def _compile(tmp_path: Path, name: str, program: str):
    src = tmp_path / f"{name}.ritz"
    src.write_text(program)
    ll = tmp_path / f"{name}.ll"
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    proc = subprocess.run(
        [str(RITZ1_BIN), str(src), "-o", str(ll)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    return proc, ll


@pytest.mark.integration
def test_untyped_receiver_does_not_instantiate_a_method_on_every_instance(
        ritz1_bin, tmp_path):
    proc, ll = _compile(tmp_path, "buf_insert", PROGRAM)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    ir = ll.read_text()

    emitted = sorted(set(re.findall(r"@Vec\$\w+_insert\b", ir)))
    assert not emitted, f"dead Vec instance methods emitted: {emitted}"
    assert "@Buf_insert" in ir, "the Buffer call itself must still resolve"


# A callee whose return type DOES name its type parameter: the local is not
# that mangled template name, which no instance defines.
PARAM_DEPENDENT = """\
struct Box<T>
    v: T

impl<T> Box<T>
    fn get(self: @Box<T>) -> T
        self.v

fn make<T>(x: T) -> Box<T>
    Box { v: x }

pub fn main() -> i32
    var b = make(5)
    return b.get() as i32
"""


@pytest.mark.integration
def test_a_param_dependent_return_is_not_taken_as_concrete(ritz1_bin, tmp_path):
    proc, ll = _compile(tmp_path, "box_get", PARAM_DEPENDENT)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    ir = ll.read_text()
    assert "@Box$i64_get" in ir
    assert "Box$T_get" not in ir, "the template name was tracked as a type"
