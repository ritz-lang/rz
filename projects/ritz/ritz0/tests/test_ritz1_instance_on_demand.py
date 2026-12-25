"""ritz1 lowers a generic's instance only in an object whose code reaches it.

Each object that uses an instance has its own copy, so nothing outside the
object needs it to define one.  ritz1 still lowered every instance
monomorphisation made: a trait impl is specialised whole for every instance
of its type, and a type named only in an imported signature is an instance
too.  Across one OS image build 67% of the function definitions ritz1 wrote
were ones nothing in their object called; in the kernel, 89% (AGAST #7089).

Now the functions an object defines for others are lowered first, then the
instances their IR names, then the ones those name.  What nothing reaches is
never lowered, so its callees are not linked either.

The `E.from` generated for an enum with an integer type (§10.4) is the same
kind of function, a copy in each object: ritz1 wrote one for
every such enum of the closure, 6,401 of them and 11% of that build's IR, and
it too is lowered only where the object's code calls it.

The run rows hold ritz0 too: the three compilers must agree on what the
program does.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import fast_link
import test_ir

from ritz0_inproc import run_ritz0

pytestmark = pytest.mark.integration

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"

RITZ1S = ["ritz1_bootstrap", "ritz1"]
COMPILERS = ["ritz0"] + RITZ1S

# `weigh` names Box<u8> in a signature and nothing more.
LIB = """\
pub var drops: i32 = 0

pub struct Box<T>
    v: T

impl<T> Drop for Box<T>
    fn drop(self: @&Box<T>)
        drops += 1

pub fn make(v: i32) -> Box<i32>
    Box<i32> { v: v }

pub fn weigh(b: @Box<u8>) -> i32
    b.v as i32

pub fn first<T>(a: T, b: T) -> T
    a
"""

# Drops one Box<i32> and calls one of Sq<i32>'s two trait methods: 4 + 10 + 3.
MAIN = """\
import lib { Box, make, drops, first }

trait Shape
    fn area(self: @Self) -> i32
    fn sides(self: @Self) -> i32

struct Sq<T>
    side: T

impl<T> Shape for Sq<T>
    fn area(self: @Sq<T>) -> i32
        first<i32>(3, 5)

    fn sides(self: @Sq<T>) -> i32
        first<i64>(4, 6) as i32

fn held() -> i32
    let b: Box<i32> = make(4)
    b.v

pub fn main() -> i32
    let s: Sq<i32> = Sq<i32> { side: 2 }
    held() + drops * 10 + s.area()
"""
MAIN_EXIT = 17
MAIN_INSTANCES = {"Box$i32_drop", "Sq$i32_area", "first$i32"}

# The only call of Box<i64>'s drop is the one the compiler writes for
# Holder's field: 7 + 10.
FIELD = """\
import lib { Box, drops }

struct Holder
    b: Box<i64>

fn hold() -> i32
    let h: Holder = Holder { b: Box<i64> { v: 7 } }
    h.b.v as i32

pub fn main() -> i32
    hold() + drops * 10
"""
FIELD_EXIT = 17

# Two enums with an integer type, so each has a generated `from`.
HUES = """\
import ritzlib.option { Option }

pub enum Hue: u8
    Red = 1
    Blue = 2

pub enum Tone: u8
    Low = 1
    High = 2

pub fn hue_of(n: u8) -> i32
    match Hue.from(n)
        Some(h) => 1
        None => 0
"""

# Converts a Tone and never a Hue: 2 + 1.
TONES = """\
import ritzlib.option { Option }
import hues { Hue, Tone, hue_of }

pub fn main() -> i32
    let high: i32 = match Tone.from(2)
        Some(t) => 2
        None => 0
    high + hue_of(1)
"""
TONES_EXIT = 3

DEFINED = re.compile(r"^define [^@\n]*@([\w$]+)\(", re.M)


def _write(tmp_path, files):
    for name, text in files.items():
        (tmp_path / f"{name}.ritz").write_text(text)


def _compile(compiler, tmp_path, name):
    src = tmp_path / f"{name}.ritz"
    ll = tmp_path / f"{name}_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{tmp_path}",
               RITZ_CACHE_DIR=str(tmp_path / "cache"))
    args = [str(src), "-o", str(ll)]
    if compiler == "ritz0":
        proc = run_ritz0(args + ["--no-runtime"], cwd=tmp_path, env=env, timeout=300)
    else:
        binary = RITZ1_BUILD / compiler
        # Never skip: the gate builds both ritz1 binaries before pytest.
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary)] + args, cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0 and ll.exists(), (
        f"{compiler} rejected {name}:\n{proc.stderr}{proc.stdout}")
    return ll


def _run(compiler, tmp_path, names):
    """Each file compiled to its own object, linked and run: the exit code."""
    objs = [str(RITZ_START)] + [str(_compile(compiler, tmp_path, n)) for n in names]
    exe = tmp_path / f"t_{compiler}"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                           "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler}: link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


def _instances(ll):
    """The generic instances `ll` defines: the functions with `$` in their name."""
    return {name for name in DEFINED.findall(test_ir.plain_instances(ll.read_text())) if "$" in name}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_program_with_unreached_instances_runs_the_same(compiler, tmp_path):
    _write(tmp_path, {"lib": LIB, "main": MAIN})
    assert _run(compiler, tmp_path, ["lib", "main"]) == MAIN_EXIT


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_drop_only_a_field_reaches_still_runs(compiler, tmp_path):
    _write(tmp_path, {"lib": LIB, "main": FIELD})
    assert _run(compiler, tmp_path, ["lib", "main"]) == FIELD_EXIT


@pytest.mark.parametrize("compiler", RITZ1S)
def test_ritz1_defines_only_the_instances_its_code_reaches(compiler, tmp_path):
    """Not Box<u8>'s drop (a type an imported signature names), not the trait
    method nothing calls, and not the instance only that method calls."""
    _write(tmp_path, {"lib": LIB, "main": MAIN})
    assert _instances(_compile(compiler, tmp_path, "main")) == MAIN_INSTANCES


@pytest.mark.parametrize("compiler", RITZ1S)
def test_ritz1_defines_the_drop_a_field_reaches(compiler, tmp_path):
    _write(tmp_path, {"lib": LIB, "main": FIELD})
    assert _instances(_compile(compiler, tmp_path, "main")) == {"Box$i64_drop"}


@pytest.mark.parametrize("compiler", RITZ1S)
def test_the_owner_of_a_generic_defines_no_instance_it_does_not_use(compiler, tmp_path):
    """lib names Box<i32> and Box<u8> and drops neither."""
    _write(tmp_path, {"lib": LIB})
    assert _instances(_compile(compiler, tmp_path, "lib")) == set()


def _conversions(ll):
    """The generated `E.from` functions `ll` defines."""
    return {name for name in DEFINED.findall(test_ir.plain_instances(ll.read_text())) if name.endswith("__from")}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_enum_converts_from_its_integer_across_an_import(compiler, tmp_path):
    _write(tmp_path, {"hues": HUES, "main": TONES})
    assert _run(compiler, tmp_path, ["hues", "main"]) == TONES_EXIT


@pytest.mark.parametrize("compiler", RITZ1S)
def test_ritz1_defines_an_enums_from_only_where_it_is_called(compiler, tmp_path):
    _write(tmp_path, {"hues": HUES, "main": TONES})
    assert _conversions(_compile(compiler, tmp_path, "main")) == {"Tone__from"}
    assert _conversions(_compile(compiler, tmp_path, "hues")) == {"Hue__from"}
