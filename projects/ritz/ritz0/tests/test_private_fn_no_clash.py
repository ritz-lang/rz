"""A private fn is visible only in its own module (AGAST #1858, LARB review/4
infra.md M7; LANGUAGE_SPEC §15.2, §15.3).

Two modules may each define a private `fn be16` without a clash: neither is
visible outside its own file, so neither lands in the importer's namespace.
Before this, both compilers rejected the pair with "Conflicting function
definition" (#2148), and packages renamed their helpers with a prefix to dodge
it (eight copies of byte-order helpers across the infra packages).

Still rejected, by test_import_fn_conflict.py: two `pub` fns of one name, and a
fn beside a `pub` one its file can see (the importer's own `println` beside
ritzlib.io's). Calling another module's private fn is still the located
§15.2 error, even when two imports each have one of that name.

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

CONFLICT = "Conflicting function definition"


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


def _be16_module(fn, hi, lo):
    """A module whose `pub fn {fn}` reads through its own private `be16`.

    The two modules' `be16`s differ, so a call bound to the wrong one shows
    in the exit code."""
    return (f"fn be16(p: *u8) -> i32\n"
            f"    ((*p as i32) << 8) | (*(p + 1) as i32)\n\n"
            f"pub fn {fn}() -> i32\n"
            f"    var b: [2]u8 = [{hi}, {lo}]\n"
            f"    be16(@b[0])\n")


MA = _be16_module("fa", 0, 3)          # be16 -> 3
MB = ("fn be16(p: *u8) -> i32\n"       # a little-endian `be16` -> 4
      "    ((*(p + 1) as i32) << 8) | (*p as i32)\n\n"
      "pub fn fb() -> i32\n"
      "    var b: [2]u8 = [4, 0]\n"
      "    be16(@b[0])\n")
MAIN_AB = "import ma\nimport mb\n\nfn main() -> i32\n    fa() * 10 + fb()\n"


@pytest.mark.parametrize("compiler", COMPILERS)
def test_two_imports_each_with_a_private_be16(compiler, tmp_path):
    """The acceptance case: each module's calls reach its own be16."""
    _write(tmp_path, {"ma": MA, "mb": MB, "t": MAIN_AB})
    assert _run(compiler, tmp_path, ["ma", "mb", "t"]) == 34


@pytest.mark.parametrize("compiler", COMPILERS)
def test_generic_instance_calls_its_own_modules_private_fn(compiler, tmp_path):
    """AGAST #4356: `m`'s generic calls `m`'s private helper, but the instance
    is emitted in t's object, so the symbol (not an internal, un-mangled one)
    must resolve across objects."""
    _write(tmp_path, {
        "m": "fn helper() -> i32\n    7\n\n"
             "pub fn f<T>(v: i32) -> i32\n    helper() + v\n",
        "t": "import m\n\nfn main() -> i32\n    f<i32>(1)\n"})
    assert _run(compiler, tmp_path, ["m", "t"]) == 8


@pytest.mark.parametrize("compiler", COMPILERS)
def test_importer_private_beside_an_imports_private(compiler, tmp_path):
    """The compiled file's own private be16 is the one its body calls."""
    _write(tmp_path, {
        "ma": MA,
        "t": "import ma\n\nfn be16(p: *u8) -> i32\n    5\n\n"
             "fn main() -> i32\n    var b: [2]u8 = [0, 0]\n"
             "    fa() * 10 + be16(@b[0])\n"})
    assert _run(compiler, tmp_path, ["ma", "t"]) == 35


@pytest.mark.parametrize("compiler", COMPILERS)
def test_nested_private_beside_its_importers_private(compiler, tmp_path):
    """mb imports mc; both have a private be16, and so does ma."""
    _write(tmp_path, {
        "ma": MA,
        "mc": _be16_module("fc", 0, 1),
        "mb": "import mc\n\nfn be16(p: *u8) -> i32\n    2\n\n"
              "pub fn fb() -> i32\n    var b: [2]u8 = [9, 9]\n"
              "    fc() * 10 + be16(@b[0])\n",
        "t": MAIN_AB})
    # fa = 3, fb = fc * 10 + 2 = 12
    assert _run(compiler, tmp_path, ["ma", "mc", "mb", "t"]) == 42


@pytest.mark.parametrize("compiler", COMPILERS)
def test_private_beside_an_unseen_pub(compiler, tmp_path):
    """ma's private be16 and mb's `pub` one: t sees only mb's, ma only its own."""
    _write(tmp_path, {
        "ma": MA,
        "mb": MB.replace("fn be16", "pub fn be16"),
        "t": "import ma\nimport mb\n\nfn main() -> i32\n"
             "    var b: [2]u8 = [6, 0]\n    fa() * 10 + be16(@b[0])\n"})
    assert _run(compiler, tmp_path, ["ma", "mb", "t"]) == 36


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_private_fn_does_not_capture_an_imported_generics_call(compiler, tmp_path):
    """AGAST #5627: session's private `start` beside transport's `pub` one.

    The compiled file has a private `start`; an imported module has a generic
    whose body calls another module's `pub start` by that name.  A merged
    module has one flat namespace, so the private fn is renamed there, not
    allowed to take the name: ritz0 bound the imported body's call to
    session's `start`, whose signature does not fit.  (`make` is never
    instantiated here; ritz1 checks only a body it emits, ritz0 checks the
    imported one too.)"""
    _write(tmp_path, {
        "transport": "pub fn start(rng: i64, policy: i64) -> i64\n"
                     "    rng + policy\n",
        "client": "import transport { start }\n\n"
                  "pub fn make<T>(seed: T) -> i64\n"
                  "    start(1, 2)\n",
        "session": "import client { make }\n\n"
                   "fn start(a: i64, b: i64) -> bool\n"
                   "    a < b\n\n"
                   "struct S\n"
                   "    n: i64\n\n"
                   "impl S\n"
                   "    fn bumped(self: @S) -> bool\n"
                   "        start(self.n, 2)\n\n"
                   "pub fn main() -> i32\n"
                   "    let s: S = S { n: 1 }\n"
                   "    let b: bool = s.bumped()\n"
                   "    let c: bool = start(1, 2)\n"
                   "    if b and c\n"
                   "        return 0\n"
                   "    1\n"})
    assert _run(compiler, tmp_path, ["transport", "client", "session"]) == 0


@pytest.mark.parametrize("compiler", COMPILERS)
def test_calling_one_of_two_private_be16s_is_a_located_error(compiler, tmp_path):
    """§15.2's error is still at the call when two imports each have one."""
    _write(tmp_path, {
        "ma": MA, "mb": MB,
        "t": "import ma\nimport mb\n\nfn main() -> i32\n"
             "    var b: [2]u8 = [0, 0]\n    be16(@b[0])\n"})
    proc, _ = _compile(compiler, tmp_path, "t")
    out = proc.stderr + proc.stdout
    assert proc.returncode != 0, f"{compiler} accepted a private call:\n{out}"
    assert "`be16` is private to m" in out, out
    assert f"{tmp_path / 't.ritz'}:6:" in out or "t.ritz:6:" in out, out
    assert CONFLICT not in out, out


# m's generic calls m's private `helper`, and is instanced in t's object,
# where another file's `helper` holds the name: the instance still reaches
# m's (grab's `pub fn exchange` beside dns resolver's private one).
M_GENERIC = ("fn helper() -> i32\n    7\n\n"
             "pub fn f<T>(v: i32) -> i32\n    helper() + v\n")


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_imported_generic_reaches_its_private_beside_a_pub(compiler, tmp_path):
    _write(tmp_path, {
        "m": M_GENERIC,
        "p": "pub fn helper() -> i32\n    20\n",
        "t": "import m\nimport p\n\nfn main() -> i32\n    f<i32>(1) + helper()\n"})
    assert _run(compiler, tmp_path, ["m", "p", "t"]) == 28


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_imported_generic_reaches_its_private_beside_the_importers(compiler, tmp_path):
    _write(tmp_path, {
        "m": M_GENERIC,
        "t": "import m\n\nfn helper() -> i32\n    30\n\n"
             "fn main() -> i32\n    f<i32>(1) + helper()\n"})
    assert _run(compiler, tmp_path, ["m", "t"]) == 38


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_imported_generic_reaches_its_private_beside_both(compiler, tmp_path):
    """t's own private `helper` and p's `pub` one (t doesn't import p)."""
    _write(tmp_path, {
        "m": M_GENERIC,
        "p": "pub fn helper() -> i32\n    20\n\npub fn g() -> i32\n    helper()\n",
        "q": "import p\n\npub fn h() -> i32\n    g()\n",
        "t": "import m\nimport q\n\nfn helper() -> i32\n    30\n\n"
             "fn main() -> i32\n    f<i32>(1) + helper() + h()\n"})
    assert _run(compiler, tmp_path, ["m", "p", "q", "t"]) == 58


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_imported_generic_method_reaches_its_private_past_a_local(compiler, tmp_path):
    """A generic impl method's call moves with m's `helper` too, and t's own
    moved `helper` leaves a param of that name the param's."""
    _write(tmp_path, {
        "m": "fn helper() -> i32\n    7\n\n"
             "pub struct Box<T>\n    v: T\n\n"
             "impl<T> Box<T>\n"
             "    pub fn get(self: @Box<T>) -> i32\n        helper()\n\n"
             "pub fn boxed<T>(v: T) -> Box<T>\n    Box<T> { v: v }\n",
        "p": "pub fn helper() -> i32\n    20\n\npub fn g() -> i32\n    helper()\n",
        "q": "import p\n\npub fn h() -> i32\n    g()\n",
        "t": "import m\nimport q\n\nfn helper() -> i32\n    30\n\n"
             "fn twice(helper: i32) -> i32\n    helper * 2\n\n"
             "fn main() -> i32\n    let b: Box<i32> = boxed<i32>(1)\n"
             "    b.get() + twice(helper()) + h() - 60\n"})
    assert _run(compiler, tmp_path, ["m", "p", "q", "t"]) == 27


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_imported_generic_names_its_private_as_a_value(compiler, tmp_path):
    """A generic's body that passes `helper` instead of calling it reaches
    m's too: a method of a generic impl, as a view hands over a handler."""
    _write(tmp_path, {
        "m": "fn helper(n: i32) -> i32\n    n + 7\n\n"
             "fn apply(f: fn(i32) -> i32, n: i32) -> i32\n    f(n)\n\n"
             "pub struct Box<T>\n    v: T\n\n"
             "impl<T> Box<T>\n"
             "    pub fn get(self: @Box<T>) -> i32\n        apply(helper, 1)\n\n"
             "pub fn boxed<T>(v: T) -> Box<T>\n    Box<T> { v: v }\n",
        "t": "import m\n\nfn helper(n: i32) -> i32\n    n + 30\n\n"
             "fn main() -> i32\n    let b: Box<i32> = boxed<i32>(1)\n"
             "    b.get() + helper(2)\n"})
    assert _run(compiler, tmp_path, ["m", "t"]) == 40
