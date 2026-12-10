"""Regression tests for AGAST #1518: ritz1 never declared an impl method
defined in an imported module.

THE DEFECT

The method-call emitter (emitter_expr_call.ritz) registered the
`Type_method` extern only when it could NOT find the method's FnDef
(`if mfn == null add_method_extern`). It assumed a found method is defined
in this .ll. But since #194 an imported impl method is in the module's impl
table with is_local == 0 and its body is emitted by the file that owns it,
so the call site referenced a symbol that was neither defined nor declared:
clang "use of undefined value '@Sq_area'".

It hit every imported impl: a user module's `impl Sq`, ritzlib's
`impl HashMapI64`, `impl Socket` (examples/tier5_async/50_http).

THE TESTS

Each program is built as a package (build.py compiles and links every
imported module) under ritz0 and ritz1; ritz0 is the oracle. The imported
methods cover each return shape the call site spells differently: i64, i32,
bool, void, a struct returned by value, a >256-byte struct returned via sret
and passed byval, a struct inside a Result (Socket.accept's shape), plus
`@` / `@&` reference receivers (HashMapI64) and i32 params.  50_http itself
is built and run under every compiler by the regression matrix.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from test_ritz1_builtin_struct_shadow import RITZ_ROOT

# The ticket's two-file repro.
SHAPE_SQ = """\
pub struct Sq
    a: i64

impl Sq
    pub fn area(self: *Sq) -> i64
        return 9
"""

MAIN_SQ = """\
import sq

pub fn main() -> i32
    var s: Sq = Sq { a: 3 }
    return s.area() as i32
"""

# One imported impl with every return shape.
SHAPE_ALL = """\
pub struct Pt
    x: i64
    y: i64

pub struct Big
    a: i64
    b: i64
    c: i64
    d: i64
    e: i64

# Over ritz1's SRET_MIN_BYTES (256): returned through `ptr sret(%Huge)`.
pub struct Huge
    pad: [40]i64
    tag: i64

pub enum Why
    Far

impl Pt
    pub fn sum(self: *Pt) -> i64
        return self.x + self.y

    pub fn narrow(self: *Pt, k: i32) -> i32
        return self.x as i32 * k

    pub fn is_origin(self: *Pt) -> bool
        return self.x == 0 and self.y == 0

    pub fn bump(self: *Pt, by: i64)
        self.x = self.x + by

    pub fn swapped(self: *Pt) -> Pt
        return Pt { x: self.y, y: self.x }

    pub fn big(self: *Pt) -> Big
        return Big { a: self.x, b: self.y, c: 1, d: 2, e: 3 }

    pub fn huge(self: *Pt) -> Huge
        var h: Huge
        h.pad[39] = self.y
        h.tag = 4
        return h

    pub fn weigh(self: *Pt, h: Huge) -> i64
        return h.tag + h.pad[39] + self.x

    pub fn moved(self: *Pt, by: i64) -> Result<Pt, Why>
        if by > 100
            return Err(Why.Far)
        Ok(Pt { x: self.x + by, y: self.y })
"""

MAIN_ALL = """\
import shape

pub fn main() -> i32
    var p: Pt = Pt { x: 2, y: 5 }
    p.bump(1)
    let q: Pt = p.swapped()
    let g: Big = p.big()
    let h: Huge = p.huge()
    var r: i64 = p.sum() + q.x * 10 + g.e * 100 + h.tag * 7 + h.pad[39] * 11
    r = r + (p.narrow(3) as i64) * 1000
    r = r + p.weigh(h) * 13
    match p.moved(4)
        Ok(m) => r = r + m.x * 17
        Err(_) => r = 1
    if p.is_origin()
        r = 0
    return (r % 251) as i32
"""

# The ticket's ritzlib addendum: the HashMapI64 method form.
MAIN_HASHMAP = """\
import ritzlib.hashmap

pub fn main() -> i32
    var m: HashMapI64 = hashmap_i64_new()
    m.insert(1000, 1)
    m.insert(1000, 2)
    m.insert(7, 3)
    var r: i64 = m.get(1000).unwrap_or(0)
    r = r + m.contains(1000) as i64 * 10
    r = r + m.remove(7) as i64 * 20
    r = r + m.len() * 40
    r = r + m.is_empty() as i64 * 80
    return (r + m.cap()) as i32
"""

def _build(compiler: str, tmp_path: Path, name: str, files: dict[str, str]):
    """Build a package whose src/ holds `files`; return (exe, build output)."""
    pkg = tmp_path / f"{name}_{compiler}"
    (pkg / "src").mkdir(parents=True)
    for fname, text in files.items():
        (pkg / "src" / fname).write_text(text)
    (pkg / "ritz.toml").write_text(
        f'[package]\nname = "{name}"\nversion = "0.1.0"\n'
    )
    # AGAST #2793: cached build; ritzlib objects come from the session's
    # content-addressed store, the per-project index stays in the package.
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT),
               RITZ_BUILD_CACHE_DIR=str(pkg / ".build-cache"))
    proc = subprocess.run(
        [
            "python3",
            str(RITZ_ROOT / "build.py"),
            "build",
            str(pkg),
            "--compiler",
            compiler,
        ],
        cwd=RITZ_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    exe = pkg / "build" / "debug" / name
    built = proc.returncode == 0 and exe.exists()
    return (exe if built else None), f"{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"


def _build_and_run(
    compiler: str, tmp_path: Path, name: str, files: dict[str, str]
) -> int:
    """Build a package whose src/ holds `files`, run it, return its exit code."""
    exe, out = _build(compiler, tmp_path, name, files)
    assert exe is not None, f"{compiler} failed to build {name}:\n{out}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


# AGAST #4914: `self.st.text()` -- a method call through a field, where the
# field's struct (Store) and its method's impl are in another file.  ritz1's
# monomorphizer's `var t = ...` tracking handled a Method call's receiver
# only when it was a plain local ident (track_method_init_local): a receiver
# that is itself a field access, `self.st`, left `t` untracked, so
# `t.push_view(..)` wanted `push_view` at every Vec instance this file had
# collected through Store's own fields, Vec<Item>'s included (Item.bytes is
# the struct's *other* Vec field) -- "cannot move out of a reference" in
# gvec.ritz, the same family as #4778 items 2-3 and #4838.  The same
# program with Store in main.ritz's own file built on every compiler, so
# this needs the two-file split.
#
# AGAST #4942: the same, with the receiver a method's result rather than a
# field, `self.store().text()` (`store` returning `@Store`, as buddhafinger's
# `Editor.buf()`): that receiver was untracked too.
STORE_WITH_FIELD_METHOD = """\
import ritzlib.gvec
import ritzlib.strview
struct Item
    bytes: Vec<u8>
pub struct Store
    items: Vec<Item>
pub fn store_new() -> Store
    Store { items: vec_new<Item>() }
impl Store
    pub fn text(self: @Store) -> Vec<u8>
        var out: Vec<u8> = vec_new<u8>()
        out.push_view("ab")
        out
"""

MAIN_FIELD_METHOD = """\
import store { Store, store_new }
struct Ed
    st: Store
impl Ed
    fn grab(self: @&Ed) -> i64
        var t = self.st.text()
        t.push_view("c")
        t.len()
    fn store(self: @Ed) -> @Store
        @self.st
    fn grab_through(self: @&Ed) -> i64
        var t = self.store().text()
        t.push_view("cd")
        t.len()
fn main() -> i32
    var e = Ed { st: store_new() }
    (e.grab() + e.grab_through()) as i32
"""

# AGAST #5997: `@f()?` lent to a call, in a generic instantiated from
# another module.  ritz0 passed the payload where `width` wants its address
# (clang: `%Chunk* != %Chunk`); ritz1 said "cannot take address".
FMT_TRY_LENT = """\
pub trait Src
    fn size(self: @Self) -> i64

pub struct Chunk
    at: i64

pub enum Fail
    Short

fn chunk_of<S: Src>(s: @&S) -> Result<Chunk, Fail>
    if s.size() < 1
        return Err(Fail.Short)
    Ok(Chunk { at: s.size() })

fn width(c: @Chunk) -> Result<i64, Fail>
    Ok(c.at * 10)

pub fn read<S: Src>(s: @&S, wide: bool) -> Result<i64, Fail>
    let w: i64 = if wide then width(@chunk_of(s)?)? else width(@chunk_of(s)?)? + 1
    Ok(w)
"""

MAIN_TRY_LENT = """\
import fmt

struct Mem
    n: i64

impl Src for Mem
    fn size(self: @Mem) -> i64
        self.n

pub fn main() -> i32
    var m = Mem { n: 4 }
    match read(@&m, false)
        Ok(n) => n as i32
        Err(_) => 99
"""


CASES = {
    "two_file_repro": ({"main.ritz": MAIN_SQ, "sq.ritz": SHAPE_SQ}, 9),
    "every_return_shape": ({"main.ritz": MAIN_ALL, "shape.ritz": SHAPE_ALL}, None),
    "ritzlib_hashmap": ({"main.ritz": MAIN_HASHMAP}, None),
    "cross_module_field_method_local": (
        {"main.ritz": MAIN_FIELD_METHOD, "store.ritz": STORE_WITH_FIELD_METHOD}, 7),
    "cross_module_generic_lends_try_payload": (
        {"main.ritz": MAIN_TRY_LENT, "fmt.ritz": FMT_TRY_LENT}, 41),
}


_MAIN_FN = re.compile(r"^(?:pub )?fn main\(\) -> i32$", re.MULTILINE)


def _merged_files() -> dict[str, str]:
    """Every case in one package: each case's main.ritz becomes the module
    `<case>.ritz` with `run_<case>`, and main.ritz runs the case argv names.
    Each module is still compiled on its own, so a case's call sites and
    declares are the ones its own build would emit."""
    files = {}
    for case, (case_files, _) in CASES.items():
        for fname, text in case_files.items():
            if fname == "main.ritz":
                fname, text = f"{case}.ritz", _MAIN_FN.sub(
                    f"pub fn run_{case}() -> i32", text, count=1)
            assert files.setdefault(fname, text) == text, f"two cases define {fname}"
    imports = "".join(f"import {c} {{ run_{c} }}\n" for c in sorted(CASES))
    arms = "".join(f'    if name.eq("{c}")\n        return run_{c}()\n'
                   for c in sorted(CASES))
    files["main.ritz"] = (
        "import ritzlib.span { Span }\n"
        "import ritzlib.strview { StrView }\n"
        f"{imports}\n"
        "pub fn main(args: Span<StrView>) -> i32\n"
        "    if args.len != 2\n"
        "        return 255\n"
        "    let name: StrView = args[1]\n"
        f"{arms}"
        "    255\n"
    )
    return files


@pytest.fixture(scope="module")
def run_case(tmp_path_factory):
    """Run a case under a compiler: from one merged package per compiler
    (18 package builds become 3), else from the case's own package.

    The merged answer only ever passes a case: a merged build that fails, or
    an exit that isn't the one the test wants, is answered again by the
    case's own build, so every failure is the case's own."""
    merged = {}

    def run(compiler: str, case: str, tmp_path: Path, want: int | None = None) -> int:
        if compiler not in merged:
            work = tmp_path_factory.mktemp(f"merged_{compiler}")
            merged[compiler], _ = _build(compiler, work, "cases", _merged_files())
        exe = merged[compiler]
        if exe is not None:
            got = subprocess.run([str(exe), case], capture_output=True,
                                 timeout=60).returncode
            if want is None or got == want:
                return got
        return _build_and_run(compiler, tmp_path, case, CASES[case][0])

    return run


# One worker builds the merged packages once for every case.
@pytest.mark.integration
@pytest.mark.xdist_group("imported_impl_method")
@pytest.mark.parametrize("case", sorted(CASES))
def test_imported_impl_method_matches_ritz0(ritz1_bin, ritz1, run_case, tmp_path, case):
    expected = CASES[case][1]
    want = run_case("ritz0", case, tmp_path, expected)
    if expected is not None:
        assert want == expected, f"ritz0 oracle drifted for {case}: {want}"
    got = run_case("ritz1_bootstrap", case, tmp_path, want)
    assert got == want, f"{case}: ritz1 exit {got}, ritz0 exit {want}"
    # AGAST #4914: ritz1_bootstrap and ritz1 must accept an identical set of
    # programs (projects/ritz/CLAUDE.md); this case was the first the two
    # disagreed on (ritz1 inherited the bug from its own source).
    got_sh = run_case("ritz1", case, tmp_path, want)
    assert got_sh == want, f"{case}: ritz1 exit {got_sh}, ritz0 exit {want}"


def test_merged_package_holds_every_case():
    """The merged package names each case once and runs it by name."""
    files = _merged_files()
    assert sorted(f[:-5] for f in files if f[:-5] in CASES) == sorted(CASES)
    for case in CASES:
        assert f"pub fn run_{case}() -> i32" in files[f"{case}.ritz"]
        assert "fn main()" not in files[f"{case}.ritz"]
        assert f'name.eq("{case}")' in files["main.ritz"]


@pytest.mark.integration
def test_local_impl_method_is_not_also_declared(ritz1_bin, tmp_path):
    """The method defined in THIS file must stay a single `define` with no
    `declare` beside it (LLVM: invalid redefinition)."""
    src = tmp_path / "local.ritz"
    src.write_text(SHAPE_SQ + "\n" + MAIN_SQ.replace("import sq\n", ""))
    ll = tmp_path / "local.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    comp = subprocess.run(
        [str(ritz1_bin), str(src), "-o", str(ll)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert comp.returncode == 0, comp.stderr[-2000:]
    ir = ll.read_text()
    # The method's symbol carries its type declaration's key.
    sym = re.compile(r"@Sq_area__[0-9a-f]{16}\(")
    assert sym.search(ir)
    assert not any(
        line.startswith("declare") and sym.search(line) for line in ir.splitlines()
    ), "local impl method was also declared"


@pytest.mark.integration
def test_imported_method_declare_matches_signature(ritz1_bin, tmp_path):
    """Each imported method gets exactly one `declare`, spelled from its FnDef
    the way a free function's is: sret methods return void, a byval param
    gets the concrete signature (#1739), i32 / struct returns keep their type.
    """
    (tmp_path / "shape.ritz").write_text(SHAPE_ALL)
    src = tmp_path / "main.ritz"
    src.write_text(MAIN_ALL)
    ll = tmp_path / "main.ll"
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{tmp_path}")
    comp = subprocess.run(
        [str(ritz1_bin), str(src), "-o", str(ll)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert comp.returncode == 0, comp.stderr[-2000:]
    declares = {
        re.search(r"@(Pt_[A-Za-z0-9_]+?)__[0-9a-f]{16}\(", line).group(1): line
        for line in ll.read_text().splitlines()
        if line.startswith("declare") and "@Pt_" in line
    }
    assert sorted(declares) == sorted(
        f"Pt_{m}"
        for m in (
            "sum",
            "narrow",
            "is_origin",
            "bump",
            "swapped",
            "big",
            "huge",
            "weigh",
            "moved",
        )
    )
    assert declares["Pt_huge"].startswith("declare void @Pt_huge__")
    assert re.fullmatch(
        r'declare i64 @Pt_weigh__[0-9a-f]{16}\(ptr, ptr byval\(%Huge\) align 8\) "no-builtins"',
        declares["Pt_weigh"])
    assert declares["Pt_narrow"].startswith("declare i32 @Pt_narrow__")
    assert declares["Pt_swapped"].startswith("declare %Pt @Pt_swapped__")
    assert declares["Pt_bump"].startswith("declare void @Pt_bump__")
    assert declares["Pt_moved"].startswith("declare %Result$Pt_Why @Pt_moved__")


# A method's symbol carries its type declaration's key, and a call compiled
# by one compiler links to a definition compiled by another (the matrix links
# ritz0's ritzlib into every ritz1 cell).  The two lexers split some
# punctuation differently: ritz0 has one `@&` token, ritz1 `@` then `&`;
# ritz1 has a `>>` token where ritz0 closes two generics.  The key must not
# see the difference.
SPLIT_TOKENS = """\
## A sink-shaped struct, as ritzlib.fmt's Writer.
pub struct Sink
    put: fn(@&Sink, *u8, i64) -> i64   # the sink's write
    held: Vec<Vec<u8>>
    view: @[4]i64
    n: i64

impl Sink
    pub fn count(self: @Sink) -> i64
        self.n
"""


@pytest.mark.integration
def test_method_symbol_is_the_same_under_every_compiler(ritz1_bin, ritz1, tmp_path):
    from ritz0_inproc import run_ritz0
    src = tmp_path / "sink.ritz"
    src.write_text("import ritzlib.gvec\n\n" + SPLIT_TOKENS)
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    symbols = {}
    for name, cmd in (("ritz0", None), ("ritz1_bootstrap", ritz1_bin), ("ritz1", ritz1)):
        ll = tmp_path / f"sink_{name}.ll"
        args = [str(src), "-o", str(ll)]
        if cmd is None:
            comp = run_ritz0(args + ["--no-runtime"], cwd=tmp_path, env=env, timeout=300)
        else:
            comp = subprocess.run([str(cmd), *args], cwd=tmp_path, env=env, check=False,
                                  capture_output=True, text=True, timeout=300)
        assert comp.returncode == 0, f"{name}:\n{comp.stdout[-2000:]}{comp.stderr[-2000:]}"
        m = re.search(r'^define [^\n]*@"?(Sink_count__[0-9a-f]{16})"?\(',
                      ll.read_text(), re.MULTILINE)
        assert m, f"{name} defines no Sink_count"
        symbols[name] = m.group(1)
    assert len(set(symbols.values())) == 1, symbols
