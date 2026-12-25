"""Two objects that use one generic instance link one copy of it.

ritz1 gives an instance a symbol that carries a digest of its code, and
one-definition linkage in a COMDAT group (instance_share): objects whose copies
are the same code share the symbol and the linker keeps one.  Copies that
differ, as those for two files' own types `Box` do, have two symbols and both
stay.  A trap in a generic's body names the generic's file from every object,
or its copies would differ in that alone.

The run rows hold ritz0 too: the three compilers must agree on what the
program does.
"""

import re
import subprocess

import pytest

from test_ritz1_instance_on_demand import (
    COMPILERS, RITZ1S, RITZ_START, _compile, _write)

import fast_link

pytestmark = pytest.mark.integration

LIB = """\
pub struct Pair<T>
    a: T
    b: T

impl<T> Pair<T>
    pub fn first(self: @Pair<T>) -> T
        self.a

fn hidden<T>(a: T, n: i32) -> T
    if n < 0
        unreachable("negative")
    a

pub fn twice<T>(a: T) -> T
    hidden<T>(hidden<T>(a, 1), 2)

pub fn lib_sum() -> i32
    let p: Pair<i32> = Pair<i32> { a: twice<i32>(3), b: 4 }
    p.first()
"""

MAIN = """\
import lib { Pair, twice, lib_sum }

pub fn main() -> i32
    let p: Pair<i32> = Pair<i32> { a: twice<i32>(10), b: 4 }
    p.first() + lib_sum()
"""
MAIN_EXIT = 13
SHARED = {"Pair$i32_first", "hidden$i32", "twice$i32"}

PICK = """\
pub fn pick<T>(a: *T, n: i64) -> *T
    a + n
"""

# Two files' private `Box`: 4 bytes and 16.  `pick` steps by the size.
NARROW = """\
import pick { pick }

struct Box
    v: i32

pub fn narrow() -> i32
    var all: [2]Box = [Box { v: 1 }, Box { v: 2 }]
    let at: *Box = pick<Box>(@&all[0], 1)
    (*at).v
"""
WIDE = """\
import pick { pick }
import narrow { narrow }

struct Box
    pad: i64
    v: i64

pub fn main() -> i32
    var all: [2]Box = [Box { pad: 0, v: 10 }, Box { pad: 0, v: 20 }]
    let at: *Box = pick<Box>(@&all[0], 1)
    (*at).v as i32 + narrow()
"""
WIDE_EXIT = 22

# `weigh` has no arm for 9; each file calls it on a byte that is one.
TRAPS = """\
pub enum Kind: u8
    A = 1
    B = 2

pub fn weigh<T>(a: T, k: *Kind) -> i32
    match *k
        Kind.A => 1
        Kind.B => 2

pub fn weigh_here() -> i32
    var b: u8 = 9
    weigh<i32>(1, (@&b) as *Kind)
"""
CALLS_TRAP = """\
import traps { Kind, weigh, weigh_here }

pub fn main(args: Span<StrView>) -> i32
    if args.len > 1
        return weigh_here()
    var b: u8 = 9
    weigh<i32>(1, (@&b) as *Kind)
"""

DIGEST = re.compile(r"__[0-9a-f]{16}$")


def _link(compiler, tmp_path, names):
    objs = [str(RITZ_START)] + [str(_compile(compiler, tmp_path, n)) for n in names]
    exe = tmp_path / f"t_{compiler}"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                            "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler}: link failed:\n{link.stderr[-3000:]}"
    return exe


def _run(exe, *args):
    return subprocess.run([str(exe), *args], capture_output=True, text=True, timeout=60)


def _instances(exe):
    """The written name of each instance symbol in `exe`, once per copy."""
    table = subprocess.run(["readelf", "-sW", str(exe)], capture_output=True, text=True, check=True)
    names = [line.split()[7] for line in table.stdout.splitlines()
             if len(line.split()) >= 8 and line.split()[3] == "FUNC"]
    return sorted(DIGEST.sub("", n) for n in names if "$" in n)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_program_whose_objects_share_instances_runs_the_same(compiler, tmp_path):
    _write(tmp_path, {"lib": LIB, "main": MAIN})
    assert _run(_link(compiler, tmp_path, ["lib", "main"])).returncode == MAIN_EXIT


@pytest.mark.parametrize("compiler", RITZ1S)
def test_two_objects_link_one_copy_of_an_instance(compiler, tmp_path):
    """A method's, a free fn's, and that of a private generic only `twice` calls."""
    _write(tmp_path, {"lib": LIB, "main": MAIN})
    assert _instances(_link(compiler, tmp_path, ["lib", "main"])) == sorted(SHARED)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_two_files_types_of_one_name_keep_their_own_instances(compiler, tmp_path):
    _write(tmp_path, {"pick": PICK, "narrow": NARROW, "main": WIDE})
    exe = _link(compiler, tmp_path, ["pick", "narrow", "main"])
    assert _run(exe).returncode == WIDE_EXIT
    if compiler in RITZ1S:
        assert _instances(exe) == ["pick$Box", "pick$Box"]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_match_trap_in_a_generic_names_its_file_from_either_object(compiler, tmp_path):
    _write(tmp_path, {"traps": TRAPS, "main": CALLS_TRAP})
    exe = _link(compiler, tmp_path, ["traps", "main"])
    said = [_run(exe).stderr, _run(exe, "there").stderr]
    assert said == ["traps.ritz:6:5: match on Kind: value 9 names no variant\n"] * 2


@pytest.mark.parametrize("compiler", RITZ1S)
def test_an_instance_that_traps_is_shared(compiler, tmp_path):
    _write(tmp_path, {"traps": TRAPS, "main": CALLS_TRAP})
    assert _instances(_link(compiler, tmp_path, ["traps", "main"])) == ["weigh$i32"]
