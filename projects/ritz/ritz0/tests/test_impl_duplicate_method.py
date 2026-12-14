"""A type has one method of each name (AGAST #6426, LANGUAGE_SPEC §12.2).

Every method of `T` is emitted as `T_<name>`, whichever impl block (inherent
or trait) defines it, so a second `eq` on `P` is a second definition of one
symbol.  ritz1 emitted both and the link failed far from the source ("a
symbol is defined twice", prism's Rect.eq); ritz0 kept one in silence.  All
three compilers refuse it at the second method:

    main.ritz:6:5: `P.eq` is already defined at main.ritz:4

Two impls of one trait for different instantiations of a built-in target
(`Span<u8>`, `Span<i32>`) are different types, and a method gated to one
target beside its twin gated to another is one method per compile: both stay
legal.
"""

import os
import re
import subprocess

import pytest

from ritz0_inproc import run_ritz0
from test_ref_into_value import (
    COMPILERS,
    RITZ1_BUILD,
    RITZ_ROOT,
    _link,
    _located,
)

pytestmark = pytest.mark.integration

# a.ritz declares a type with an inherent `say`; main.ritz's trait adds another.
A = """\
pub struct Foo
    x: i32

impl Foo
    pub fn say(self: @Foo) -> i32
        self.x
"""


def again(name, at):
    return f"`{name}` is already defined at {at}"


def _emit(compiler, work):
    """Compile work/main.ritz (which may import work/a.ritz)."""
    env = dict(os.environ, RITZ_PATH=f"{work}:{RITZ_ROOT}")
    cmd = ["main.ritz", "-o", "main.ll"]
    if compiler == "ritz0":
        return run_ritz0(cmd, cwd=work, env=env, timeout=300)
    return subprocess.run([str(RITZ1_BUILD / compiler), *cmd], cwd=work,
                          env=env, capture_output=True, text=True, timeout=300)


def _workdir(tmp_path, name, compiler, src):
    work = tmp_path / f"{name}_{compiler}"
    work.mkdir()
    (work / "a.ritz").write_text(A)
    (work / "main.ritz").write_text(src)
    return work


# name -> (program with `^` at the error, message)
REFUSED = {
    # The ticket's repro: twice in one impl.
    "one_impl": ("""\
struct P
    x: i32
impl P
    pub fn eq(self, o: P) -> bool
        self.x == o.x
    ^pub fn eq(self, o: P) -> bool
        self.x == o.x
pub fn main() -> i32
    0
""", again("P.eq", "main.ritz:4")),
    # Once in each of two inherent impls (prism's Rect.eq).
    "two_impls": ("""\
struct P
    x: i32
impl P
    pub fn eq(self, o: P) -> bool
        self.x == o.x
impl P
    ^fn eq(self, o: P) -> bool
        self.x == o.x
pub fn main() -> i32
    0
""", again("P.eq", "main.ritz:4")),
    # An inherent method and a trait's: both are `P_eq`.
    "trait_beside_inherent": ("""\
trait Same
    fn eq(self: @Self, o: @Self) -> bool
struct P
    x: i32
impl P
    pub fn eq(self: @P, o: @P) -> bool
        self.x == o.x
impl Same for P
    ^fn eq(self: @P, o: @P) -> bool
        self.x != o.x
pub fn main() -> i32
    0
""", again("P.eq", "main.ritz:6")),
    # Two traits that name the same method.
    "two_traits": ("""\
trait A
    fn tag(self: @Self) -> i32
trait B
    fn tag(self: @Self) -> i32
struct P
    x: i32
impl A for P
    fn tag(self: @P) -> i32
        1
impl B for P
    ^fn tag(self: @P) -> i32
        2
pub fn main() -> i32
    0
""", again("P.tag", "main.ritz:8")),
    # A trait impl in the trait's file, beside the type's own method in
    # another file: the first definition is named by its file.
    "across_files": ("""\
import a { Foo }

trait Speak
    fn say(self: @Self) -> i32

impl Speak for Foo
    ^fn say(self: @Foo) -> i32
        self.x + 1

pub fn main() -> i32
    0
""", again("Foo.say", "a.ritz:5")),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("row", sorted(REFUSED))
def test_duplicate_method_refused(request, tmp_path, compiler, row):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    marked, message = REFUSED[row]
    src, where = _located(marked)
    work = _workdir(tmp_path, row, compiler, src)
    proc = _emit(compiler, work)
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, f"{compiler} accepted {row}:\n{src}"
    assert not (work / "main.ll").exists()
    found = re.findall(r"main\.ritz:(\d+:\d+): (?:error: )?(.*)", out)
    assert (where, message) in found, (
        f"{compiler}: {row}, wanted {where}: {message}\n{src}\n{out[-2000:]}")


# One trait, two instantiations of a built-in target: `Span$u8_size` and
# `Span$i32_size` are different symbols.
SPAN_INSTANCES = """\
struct Span<T>
    ptr: *T
    len: i64

trait Size
    fn size(self: @Self) -> i32

impl Size for Span<u8>
    fn size(self: @Span<u8>) -> i32
        self.len as i32

impl Size for Span<i32>
    fn size(self: @Span<i32>) -> i32
        2

pub fn main() -> i32
    var a: [3]u8 = [1, 2, 3]
    let s: Span<u8> = Span { ptr: @a[0], len: 3 }
    s.size() * 14
"""

# One body per target: the compile sees only Linux's.
GATED_TWINS = """\
struct P
    x: i32

impl P
    [[target_os = "linux"]]
    pub fn tag(self: @P) -> i32
        self.x + 1
    [[target_os = "harland"]]
    pub fn tag(self: @P) -> i32
        self.x + 2

pub fn main() -> i32
    let p = P { x: 41 }
    p.tag()
"""

LEGAL = {
    "span_instances": (SPAN_INSTANCES, 42),
    "gated_twins": (GATED_TWINS, 42),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("row", sorted(LEGAL))
def test_distinct_methods_compile_and_run(request, tmp_path, compiler, row):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    src, code = LEGAL[row]
    work = _workdir(tmp_path, row, compiler, src)
    proc = _emit(compiler, work)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, f"{compiler} refused {row}:\n{out[-2000:]}"
    ll = work / "main.ll"
    link, exe = _link(compiler, ll, work)
    assert link.returncode == 0, f"{compiler}: {row} would not link:\n{link.stderr[-2000:]}"
    got = subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
    assert got == code, f"{compiler}: {row} returned {got}, wanted {code}"
