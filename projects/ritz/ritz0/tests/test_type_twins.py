"""A type or trait belongs to the file that declares it (LANGUAGE_SPEC §15.3).

Two structs, enums, type aliases or traits of one name are two, however alike
their text, and conflict only in the namespace of a file that has both: one
that declares one and imports the other, or imports both, directly or by `pub
import`. A type reached only through another module's plain (private) import
is not in the importer's namespace, nor is one an import's list leaves out,
nor a non-`pub` one. Bare-variant ambiguity is judged over the enums the file
sees.

    # ta.ritz                  # ea.ritz                 # t.ritz
    pub enum Tag               import ta { Tag }         import ea { fa }
        A                      pub fn fa() -> i32        pub enum Tag
        B                          ... Tag.B ...             X

Found wiring tempest to lexis (#4012): lexis/lib/event.ritz imports its own
`Tag` privately, and tempest's own `pub enum Tag` was refused.

Both `Tag`s are in one program, so what is emitted from them must not
collide: a generic's instance over each (`pick$Box`) is its own object's copy
(internal), and a generated `E.from` carries its enum's file in its symbol.
A method's symbol carries its defining file too (`T_m__<hash>`), so two
`Box`es that both define `get` keep two symbols and coexist.

Every case runs ritz0 and both ritz1 binaries, compiles each file to its own
object as build.py does, links and runs.
"""

import hashlib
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


def _run(compiler, tmp_path, files):
    """Write, compile each file to its own object, link, run: the exit code."""
    _write(tmp_path, files)
    objs = [str(RITZ_START)]
    for name in files:
        proc, ll = _compile(compiler, tmp_path, name)
        out = proc.stderr + proc.stdout
        assert proc.returncode == 0 and ll.exists(), f"{compiler} rejected {name}:\n{out}"
        objs.append(str(ll))
    exe = tmp_path / f"t_{compiler}"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                           "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler}: link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


def _refused(compiler, tmp_path, files, main, text):
    """`main` is refused, with `text` in the diagnostic."""
    _write(tmp_path, files)
    proc, _ = _compile(compiler, tmp_path, main)
    out = proc.stderr + proc.stdout
    assert proc.returncode != 0, f"{compiler} accepted {main}:\n{out}"
    assert text in out, out


# The cases are rows of one table, checked in one test per compiler (the suite cap;
# test_table_rows.py's reasoning): each row is a function
# of (compiler, its own directory), every row runs, and a failure names it.
ROWS = {}


def _row(fn):
    ROWS[fn.__name__] = fn
    return fn


@pytest.mark.parametrize("compiler", COMPILERS)
def test_every_row(compiler, tmp_path):
    failed = []
    for name, check in ROWS.items():
        row_dir = tmp_path / name
        row_dir.mkdir()
        try:
            check(compiler, row_dir)
        except Exception as e:  # a timeout too: name it, run the rest
            failed.append(f"{name}: {e}")
    assert not failed, f"{len(failed)}/{len(ROWS)} rows failed on {compiler}:\n" + "\n\n".join(failed)


# lexis's side: a `Tag` and a `Box`, imported privately by `ea`, which `t`
# imports for `fa` alone.
TA = """\
pub enum Tag
    A
    B
    Comment

pub struct Box
    v: i32

impl Box
    pub fn get(self: @Box) -> i32
        self.v + 100
"""

EA = """\
import ta { Tag, Box }

pub fn fa() -> i32
    let b = Box { v: 2 }
    match Tag.B
        Tag.A => 1
        Tag.B => b.get() - 100
        Tag.Comment => 3
"""

# tempest's side: its own `Tag` and `Box`, of other layouts.
T_OWN = """\
import ea { fa }

pub enum Tag
    X
    Y
    Z

pub struct Box
    w: i64
    v: i32

impl Box
    pub fn val(self: @Box) -> i32
        (self.w as i32) * 10 + self.v

fn main() -> i32
    let b = Box { w: 4, v: 5 }
    match Tag.Z
        Tag.Z => b.val() + fa()
        _ => 0
"""


@_row
def a_privately_imported_type_conflicts_with_nothing(compiler, tmp_path):
    """The acceptance case: t's own Tag and Box beside ta's, reached only
    through ea's plain import. Each file's code reaches its own."""
    assert _run(compiler, tmp_path, {"ta": TA, "ea": EA, "t": T_OWN}) == 47
    # The SAME name imported twice from the SAME module stays
    # allowed (one definition, seen through two selective imports of it) --
    # unlike importing a name of one definition from two different modules
    # (a_file_that_declares_one_and_imports_the_other_is_refused).
    same_twice_dir = tmp_path / "same_twice"
    same_twice_dir.mkdir()
    assert _run(compiler, same_twice_dir, {
        "sa": "pub enum Command\n    Quit\n    Goto(i64)\n",
        "st": ("import sa { Command }\nimport sa { Command }\n\n"
               "fn main() -> i32\n"
               "    match Command.Quit\n"
               "        Command.Quit => 0\n"
               "        Command.Goto(_) => 1\n")}) == 0


@_row
def a_generic_instance_over_each_twin_is_its_own(compiler, tmp_path):
    """`pick$Box` is emitted in ea's object for ta's Box and in t's for t's.
    Merged by the linker as one ODR symbol, one object calls the other's,
    which has the other's layout."""
    pick = ("pub fn pick<T>(a: T, b: T, second: bool) -> T\n"
            "    if second\n        return b\n    a\n")
    ea = ("import ta { Box }\nimport w { pick }\n\n"
          "pub fn fa() -> i32\n"
          "    pick<Box>(Box { v: 1 }, Box { v: 2 }, true).get() - 100\n")
    t = ("import ea { fa }\nimport w { pick }\n\n"
         "pub struct Box\n    w: i64\n    v: i32\n\n"
         "fn main() -> i32\n"
         "    let b = pick<Box>(Box { w: 7, v: 3 }, Box { w: 9, v: 4 }, true)\n"
         "    (b.w as i32) * 10 + b.v + fa()\n")
    assert _run(compiler, tmp_path, {"ta": TA, "w": pick, "ea": ea, "t": t}) == 96


@_row
def a_renamed_twin_is_named_alike_wherever_the_tree_is(compiler, tmp_path):
    """A renamed twin carries the hash of its file's symbol key, as a private
    fn's symbol does, not of its absolute path: the same tree built at two
    paths (a guest's /src/rz and the host's copy of it) emits the same
    names, `Box__` and the first 8 hex digits of sha256("ta.ritz"), the key
    of ta.ritz below its search-path entry."""
    files = {"ta": TA, "ea": EA, "t": T_OWN}
    names = []
    for where in ("here", "a/longer/way/there"):
        tree = tmp_path / where
        tree.mkdir(parents=True)
        _write(tree, files)
        proc, ll = _compile(compiler, tree, "t")
        assert proc.returncode == 0, f"{compiler} rejected t:\n{proc.stderr + proc.stdout}"
        names.append(sorted(set(re.findall(r"\b(?:Tag|Box)__\w+", ll.read_text()))))
    tag = hashlib.sha256(b"ta.ritz").hexdigest()[:8]
    assert names[0] == [f"Box__{tag}", f"Tag__{tag}"], names
    assert names[1] == names[0], names


@_row
def a_renamed_twins_method_keeps_its_symbol(compiler, tmp_path):
    """ea's generic calls ta's `Box.get`; its instance is emitted in t's
    object, where ta's Box is renamed. The call is to `Box_get`, which ta's
    object defines."""
    ea = EA + ("\npub fn fg<T>(x: T) -> i32\n"
               "    let b = Box { v: 5 }\n    b.get() - 100\n")
    t = T_OWN.replace("import ea { fa }", "import ea { fa, fg }").replace(
        "b.val() + fa()", "b.val() + fa() + fg<i32>(0)")
    assert _run(compiler, tmp_path, {"ta": TA, "ea": ea, "t": t}) == 52


@_row
def each_twins_generated_from_is_its_own(compiler, tmp_path):
    """Two `enum Tag: u8`s each get a generated `Tag.from` (§10.4). One
    symbol for both would hand one file's discriminants to the other."""
    ta = ("import ritzlib.option\n\npub enum Tag: u8\n    A = 1\n    B = 2\n")
    ea = ("import ritzlib.option\nimport ta { Tag }\n\n"
          "fn code(t: Tag) -> i32\n"
          "    match t\n        Tag.A => 50\n        Tag.B => 1\n\n"
          "pub fn fa() -> i32\n"
          "    match Tag.from(2)\n"
          "        Some(t) => code(t)\n"
          "        None => 60\n")
    t = ("import ritzlib.option\nimport ea { fa }\n\n"
         "pub enum Tag: u8\n    X = 2\n    Y = 5\n\n"
         "fn code(t: Tag) -> i32\n"
         "    match t\n        Tag.X => 90\n        Tag.Y => 10\n\n"
         "fn main() -> i32\n"
         "    match Tag.from(5)\n"
         "        Some(t) => code(t) + fa()\n"
         "        None => 70\n")
    assert _run(compiler, tmp_path, {"ta": ta, "ea": ea, "t": t}) == 11


@_row
def a_hidden_enums_variant_leaves_a_bare_variant_unambiguous(compiler, tmp_path):
    """t's bare `Comment` is its own Ev's: ta's Tag declares a `Comment`
    too, but t doesn't see Tag (#4012's ParseEvent / State).  Likewise its
    bare unit `Ok` is Ev's, ta's hidden Dma declaring one too; but `Ok(())`
    takes a payload no unit variant does, so it is Result's constructor, not
    `Ev.Ok(())` (AGAST #4945: harland's kfs saw goliath's ErrorCode.Ok while
    the kernel's VtdDma.Ok was hidden from it)."""
    ta = TA + "\npub enum Dma\n    Ok\n    Off\n"
    t = ("import ea { fa }\n\n"
         "enum Ev\n    Other\n    Comment\n    Ok\n\n"
         "fn pick() -> Ev\n    Comment\n\n"
         "fn pick_ok() -> Ev\n    Ok\n\n"
         "fn probe() -> Result<(), Ev>\n    Ok(())\n\n"
         "fn main() -> i32\n"
         "    let r: i32 = match probe()\n"
         "        Ok(_) => 100\n"
         "        Err(_) => 0\n"
         "    let k: i32 = match pick_ok()\n"
         "        Ev.Ok => 50\n"
         "        _ => 0\n"
         "    match pick()\n"
         "        Ev.Comment => r + k + 20 + fa()\n"
         "        _ => 0\n")
    assert _run(compiler, tmp_path, {"ta": ta, "ea": EA, "t": t}) == 172


@_row
def a_payload_of_another_type_is_refused_at_its_argument(compiler, tmp_path):
    """A constructor's payload must have its slot's type: `Err(e)` with `e`
    an `i64` doesn't fit `Result<i32, Errno>`'s Errno. `match Ok(())` gives
    its unwritten E the default i64 (#2419), so its `Err(e)` binds one;
    passing it on was stored as an Errno, an llc failure on ritz1 and an
    llvmlite crash on ritz0. A user enum's payload is held to its type too.
    Through a typed `let`, the same program runs."""
    fits = "`Err`'s payload is `Errno` but this argument has type `i64`"
    cases = {
        "slotless_ok": ("fn pick(n: i32) -> Result<i32, Errno>\n"
                        "    match Ok(())\n"
                        "        Ok(_) => Ok(n)\n"
                        "        Err(e) => Err(e)\n", fits),
        "i64_local": ("fn pick(n: i32) -> Result<i32, Errno>\n"
                      "    let x: i64 = 5\n"
                      "    Err(x)\n", fits),
        "user_enum": ("enum Box\n    A(Errno)\n    B\n\n"
                      "fn mk() -> Box\n    let x: i64 = 5\n    Box.A(x)\n\n"
                      "fn pick(n: i32) -> Result<i32, Errno>\n"
                      "    match mk()\n"
                      "        Box.A(e) => Err(e)\n"
                      "        Box.B => Ok(n)\n",
                      "`A`'s payload is `Errno` but this argument has type `i64`"),
    }
    main = ("\nfn main() -> i32\n"
            "    match pick(7)\n"
            "        Ok(v) => v - 7\n"
            "        Err(_) => 1\n")
    for name, (body, text) in cases.items():
        case_dir = tmp_path / name
        case_dir.mkdir()
        _refused(compiler, case_dir, {"t": "import ritzlib.errno\n\n" + body + main}, "t", text)
    typed = ("import ritzlib.errno\n\n"
             "fn pick(n: i32) -> Result<i32, Errno>\n"
             "    let r: Result<(), Errno> = Ok(())\n"
             "    match r\n"
             "        Ok(_) => Ok(n)\n"
             "        Err(e) => Err(e)\n" + main)
    typed_dir = tmp_path / "typed"
    typed_dir.mkdir()
    assert _run(compiler, typed_dir, {"t": typed}) == 0


@_row
def an_integer_local_is_refused_in_an_enum_slot(compiler, tmp_path):
    """No integer converts to an enum: an `i64` local given to an `Errno`
    `let`, an `Option<i32>` one, an assignment, or a free, method or static
    call's `Errno` parameter is refused at the value, as a payload is. ritz1
    stored the i64 as the enum, IR llc rejects. An enum local in the same
    slots runs."""
    head = ("import ritzlib.errno\n\n"
            "struct K\n    n: i32\n\n"
            "impl K\n"
            "    fn put(self: @K, e: Errno) -> i32\n        0\n"
            "    fn mk(e: Errno) -> i32\n        0\n\n"
            "fn take(e: Errno) -> i32\n    0\n\n"
            "fn main() -> i32\n"
            "    let k: K = K { n: 1 }\n")
    cases = {
        "let": ("    let x: i64 = 5\n    let y: Errno = x\n    0\n",
                "`y` is declared `Errno` but its initialiser has type `i64`"),
        "let_generic": ("    let x: i32 = 5\n    let o: Option<i32> = x\n    0\n",
                        "but its initialiser has type `i32`"),
        "assign": ("    let x: u8 = 5\n    var y: Errno = Errno.Inval\n    y = x\n    0\n",
                   "cannot assign to `y`: cannot store "),
        "call": ("    let x: i64 = 5\n    take(x)\n",
                 "argument 1 of `take` has the wrong type"),
        "method": ("    let x: i64 = 5\n    k.put(x)\n",
                   "argument 2 of `put` has the wrong type"),
        "static": ("    let x: i64 = 5\n    K.mk(x)\n",
                   "argument 1 of `mk` has the wrong type"),
    }
    for name, (body, text) in cases.items():
        case_dir = tmp_path / name
        case_dir.mkdir()
        _refused(compiler, case_dir, {"t": head + body}, "t", text)
    fits = ("    let x: Errno = Errno.Inval\n"
            "    let y: Errno = x\n"
            "    var z: Errno = Errno.Io\n"
            "    z = y\n"
            "    take(x) + k.put(y) + K.mk(z)\n")
    fits_dir = tmp_path / "fits"
    fits_dir.mkdir()
    assert _run(compiler, fits_dir, {"t": head + fits}) == 0


@_row
def a_carrier_slot_takes_none_beside_a_hidden_twin(compiler, tmp_path):
    """t's own DbKind and a FileKind t doesn't see both declare `None` and
    `Some(i64)`: t's bare `None` / `Some(7)` are DbKind's where no slot
    decides, and Option's in every Option slot, a fn tail, a `return`, a let,
    an assignment, a field and an argument (LANGUAGE_SPEC §10; rllvm's
    `enum DbKind` beside ritzlib.harland.abi's FileKind)."""
    hk = "pub enum FileKind\n    None\n    Some(i64)\n    Dir\n"
    hb = ("import hk { FileKind }\n\n"
          "pub fn hb() -> i64\n"
          "    match FileKind.Dir\n"
          "        FileKind.Dir => 1\n"
          "        _ => 0\n")
    t = ("import hb { hb }\n\n"
         "enum DbKind\n    None\n    Some(i64)\n    File\n\n"
         "struct Slot\n    o: Option<i64>\n\n"
         "fn tail_none(x: i64) -> Option<i64>\n"
         "    if x > 0\n        return Some(x)\n    None\n\n"
         "fn early_none(x: i64) -> Option<i64>\n"
         "    if x > 0\n        return None\n    Some(x)\n\n"
         "fn kind_none() -> DbKind\n    None\n\n"
         "fn or_zero(o: Option<i64>) -> i64\n"
         "    match o\n        Some(v) => v\n        None => 0\n\n"
         "fn none_ten(o: Option<i64>) -> i64\n"
         "    match o\n        Some(_) => 0\n        None => 10\n\n"
         "fn main() -> i32\n"
         "    let a: Option<i64> = None\n"
         "    var b: Option<i64> = Some(4)\n"
         "    b = None\n"
         "    let s: Slot = Slot { o: None }\n"
         "    var total: i64 = hb()\n"
         "    total += none_ten(tail_none(0))\n"
         "    total += or_zero(tail_none(5))\n"
         "    total += none_ten(early_none(1))\n"
         "    total += none_ten(a)\n"
         "    total += none_ten(b)\n"
         "    total += none_ten(s.o)\n"
         "    total += none_ten(None)\n"
         "    total += or_zero(Some(7))\n"
         "    let k: i64 = match kind_none()\n"
         "        DbKind.None => 100\n"
         "        _ => 0\n"
         "    (total + k) as i32\n")
    assert _run(compiler, tmp_path, {"hk": hk, "hb": hb, "t": t}) == 173


@_row
def a_generic_fns_nested_none_takes_its_payload_slot(compiler, tmp_path):
    """`Ok(None)` / `Ok(Some(n))` in a generic fn's `Result<Option<i64>,
    i64>` return, where ritzlib.sys's FileKind and gk's GameKey both declare
    `None`: the payload's slot is the Option, so it is Option's, never
    ambiguous (prism's virtio_gpu_display_changed beside doom's GameKey).
    Once with the compiler's own Option and Result, once with ritzlib's."""
    gk = ("pub enum GameKey\n    None\n    Fire\n\n"
          "pub fn fire() -> i64\n"
          "    match GameKey.Fire\n"
          "        GameKey.Fire => 1\n"
          "        GameKey.None => 0\n")
    g = ("import ritzlib.sys\n\n"
         "pub trait Dev\n    fn ready(self: @Self) -> bool\n\n"
         "pub struct Fake\n    up: bool\n\n"
         "impl Dev for Fake\n"
         "    fn ready(self: @Fake) -> bool\n        self.up\n\n"
         "pub fn changed<T: Dev>(dev: @T, n: i64) -> Result<Option<i64>, i64>\n"
         "    if not dev.ready()\n        return Ok(None)\n"
         "    Ok(Some(n))\n")
    t = ("import gk { fire }\n"
         "import g { Fake, changed }\n\n"
         "fn score(r: Result<Option<i64>, i64>) -> i64\n"
         "    match r\n"
         "        Ok(o) =>\n"
         "            match o\n"
         "                Some(v) => v\n"
         "                None => 10\n"
         "        Err(_) => 0\n\n"
         "fn main() -> i32\n"
         "    let down: Fake = Fake { up: false }\n"
         "    let up: Fake = Fake { up: true }\n"
         "    (fire() + score(changed(@down, 3)) + score(changed(@up, 30))) as i32\n")
    carriers = "import ritzlib.option { Option }\nimport ritzlib.result { Result }\n"
    for shape, header in (("builtin", ""), ("ritzlib", carriers)):
        shape_dir = tmp_path / shape
        shape_dir.mkdir()
        files = {"gk": gk, "g": header + g, "t": header + t}
        assert _run(compiler, shape_dir, files) == 41, shape


@_row
def an_array_of_none_takes_its_option_slot(compiler, tmp_path):
    """`[None, None, None]` beside ritzlib.sys's FileKind, which declares
    `None` too: in an `[N]Option<T>` slot, a field, a let or an argument,
    each element is Option's, so the array is `[N]Option<T>`, never
    `[N]FileKind` (valet's `Streams { slots: [None, ...] }`)."""
    t = ("import ritzlib.option { Option }\n"
         "import ritzlib.sys\n\n"
         "struct Conn\n    fd: i64\n\n"
         "struct Streams\n    slots: [3]Option<Conn>\n\n"
         "fn empty(slots: [3]Option<Conn>) -> i32\n"
         "    var n: i32 = 0\n"
         "    for o in slots\n"
         "        let add: i32 = match o\n"
         "            Some(_) => 0\n"
         "            None => 1\n"
         "        n += add\n"
         "    n\n\n"
         "fn main() -> i32\n"
         "    let s: Streams = Streams { slots: [None, None, None] }\n"
         "    let listed: [3]Option<Conn> = [None, None, None]\n"
         "    empty(s.slots) + empty(listed) + empty([None, None, None]) + 30\n")
    assert _run(compiler, tmp_path, {"t": t}) == 39


# `Value` and `Kind` are types and, in two enums, variants: z8's
# `PropertyRead.Value(Value)` beside `NativeResult.Value(ValueHandle)`.
VALS = """\
pub struct Value
    n: i32

impl Value
    pub fn from_bool(b: bool) -> Value
        if b then Value { n: 1 } else Value { n: 0 }

pub enum Kind
    Num
    Text
"""

PROPS = """\
import vals { Value, Kind }

pub enum PropertyRead
    Value(Value)
    Kind(Kind)
"""

NATIVES = """\
import vals { Value, Kind }

pub enum NativeResult
    Value(Value)
    Kind(Kind)

pub fn native_kind() -> i32
    match NativeResult.Kind(Kind.Num)
        NativeResult.Kind(_) => 3
        NativeResult.Value(_) => 0
"""


@_row
def a_bare_receiver_names_the_type_beside_a_shared_variant(compiler, tmp_path):
    """reader sees one `Value` variant (PropertyRead's) of the two t's
    program holds, so its bare uses of the variant are written
    `PropertyRead.Value` (#4609).  A bare receiver, `Value.from_bool()` or
    `Kind.Text`, still names the type (#3618): ritz0 wrote it
    `PropertyRead.Value.from_bool()` too, and the generic `same`'s argument,
    never typed, failed to infer `T` (z8's lib/vm.ritz, #6022).  A bare arm
    pattern resolves against its scrutinee."""
    reader = ("import vals { Value, Kind }\n"
              "import props { PropertyRead }\n\n"
              "fn same<T>(a: T, b: T) -> bool\n    true\n\n"
              "fn read(r: PropertyRead) -> i32\n"
              "    match r\n"
              "        Value(v) => v.n\n"
              "        Kind(k) =>\n"
              "            match k\n"
              "                Kind.Num => 10\n"
              "                Kind.Text => 20\n\n"
              "pub fn read_both<T>(a: T, b: T) -> i32\n"
              "    let v: Value = Value.from_bool(same(a, b))\n"
              "    read(PropertyRead.Value(v)) + read(PropertyRead.Kind(Kind.Text))\n")
    t = ("import reader { read_both }\n"
         "import natives { native_kind }\n\n"
         "fn main() -> i32\n"
         "    read_both(4, 4) + native_kind()\n")
    files = {"vals": VALS, "props": PROPS, "natives": NATIVES, "reader": reader, "t": t}
    assert _run(compiler, tmp_path, files) == 24


@_row
def a_file_that_declares_one_and_imports_the_other_is_refused(compiler, tmp_path):
    t = T_OWN.replace("import ea { fa }", "import ea { fa }\nimport ta { Tag }")
    _refused(compiler, tmp_path, {"ta": TA, "ea": EA, "t": t}, "t",
             "Conflicting enum definition for 'Tag'")
    # Two modules each selectively import a name of theirs that
    # names a DIFFERENT KIND -- m/a's `pub enum Command` beside m/b's `pub
    # struct Command`.  Each kind lives in its own
    # namespace (structs, enums), so unless one is compared against the other
    # the second selective import silently wins wherever the two meet
    # (buddhafinger's core.commands Command enum and core.normal's Command
    # struct): the wording of the error this
    # must be is a guess, so only "Conflicting" and both files are checked.
    kinds_dir = tmp_path / "dup_kinds"
    kinds_dir.mkdir()
    files = {
        "ka": "pub enum Command\n    Quit\n    Goto(i64)\n",
        "kb": "pub struct Command\n    count: i64\n    extra: i64\n",
        "kt": ("import ka { Command }\nimport kb { Command }\n\n"
               "fn main() -> i32\n"
               "    let c = Command { count: 1, extra: 2 }\n"
               "    (c.extra - 2) as i32\n"),
    }
    _refused(compiler, kinds_dir, files, "kt", "Conflicting")


@_row
def a_file_that_imports_both_through_a_pub_import_is_refused(compiler, tmp_path):
    """m re-exports ta; t imports m and tb: t sees both Tags."""
    _refused(compiler, tmp_path, {
        "ta": TA,
        "m": "pub import ta\n",
        "tb": "pub enum Tag\n    X\n",
        "t": "import m\nimport tb\n\nfn main() -> i32\n    0\n"},
        "t", "Conflicting enum definition for 'Tag'")


# A trait's name and a type's are two names, so a file may see a renamed twin
# of one kind beside a definition of the other kind: each spelling resolves
# to its own.  `lib` sees its own `trait Hash` (renamed: `t` keeps its own,
# whose method differs) and `hs`'s `struct Hash`, in a bound, an impl and a
# literal; `lib_sum` is generic, so `t`'s compile checks its body.
HASH_STRUCT_HS = """\
pub struct Hash
    v: i64
"""

HASH_TRAIT_LIB = """\
import hs { Hash }

pub trait Hash
    fn mix(self: @Self) -> i64

pub trait Named
    fn named(self: @Self) -> bool

pub struct Key
    k: i64

impl Hash for Key
    fn mix(self: @Key) -> i64
        self.k * 3

impl Named for Key
    fn named(self: @Key) -> bool
        true

fn digest<T: Named + Hash>(x: @T) -> i64
    x.mix()

pub fn lib_sum<T>(extra: Option<T>) -> i64
    let h: Hash = Hash { v: 5 }
    let key: Key = Key { k: 4 }
    match extra
        Some(_) => h.v + digest(@key)
        None => 0
"""

HASH_TRAIT_T = """\
import lib { lib_sum }

trait Hash
    fn hash(self: @Self) -> i64

struct Item
    n: i64

impl Hash for Item
    fn hash(self: @Item) -> i64
        self.n + 1

fn main() -> i32
    let it: Item = Item { n: 20 }
    (it.hash() + lib_sum<i64>(Some(1))) as i32
"""


@_row
def a_renamed_trait_beside_a_type_of_its_name_resolves_each(compiler, tmp_path):
    files = {"hs": HASH_STRUCT_HS, "lib": HASH_TRAIT_LIB, "t": HASH_TRAIT_T}
    assert _run(compiler, tmp_path, files) == 38


# The reverse: `lib`'s private `struct Hash` is renamed (`t` keeps its own)
# and `tr`'s `trait Hash` is not; `impl Hash for Hash` spells both.
HASH_TRAIT_TR = """\
pub trait Hash
    fn hash(self: @Self) -> i64
"""

HASH_TYPE_LIB = """\
import tr { Hash }

struct Hash
    v: i64

impl Hash for Hash
    fn hash(self: @Hash) -> i64
        self.v * 3

fn digest<T: Hash>(x: @T) -> i64
    x.hash()

pub fn lib_sum() -> i64
    let h: Hash = Hash { v: 4 }
    digest(@h)
"""

HASH_TYPE_T = """\
import lib { lib_sum }

struct Hash
    a: i64
    b: i64

fn main() -> i32
    let h: Hash = Hash { a: 20, b: 1 }
    (h.a + h.b + lib_sum()) as i32
"""


@_row
def a_renamed_type_beside_a_trait_of_its_name_resolves_each(compiler, tmp_path):
    files = {"tr": HASH_TRAIT_TR, "lib": HASH_TYPE_LIB, "t": HASH_TYPE_T}
    assert _run(compiler, tmp_path, files) == 33


@_row
def a_pub_trait_leaves_a_private_type_of_its_name_private(compiler, tmp_path):
    """Whether a file sees a type is asked of types alone, and a trait of
    traits alone: `lib`'s `pub trait Hash` puts no `struct Hash` of `lib`'s
    in `t`'s namespace, nor `lib2`'s `pub struct Mark` a `trait Mark` in
    `t2`'s, so each private one is a twin renamed in its own file."""
    lib = HASH_TYPE_LIB.replace("import tr { Hash }\n", HASH_TRAIT_TR)
    assert _run(compiler, tmp_path, {"lib": lib, "t": HASH_TYPE_T}) == 33
    marks = tmp_path / "marks"
    marks.mkdir()
    lib2 = ("pub struct Mark\n    v: i64\n\n"
            "trait Mark\n    fn mark(self: @Self) -> i64\n\n"
            "impl Mark for Mark\n    fn mark(self: @Mark) -> i64\n        self.v * 3\n\n"
            "pub fn lib2_sum() -> i64\n    let m: Mark = Mark { v: 4 }\n    m.mark()\n")
    t2 = ("import lib2\n\n"
          "trait Mark\n    fn tag(self: @Self) -> i64\n\n"
          "struct Item\n    n: i64\n\n"
          "impl Mark for Item\n    fn tag(self: @Item) -> i64\n        self.n + 1\n\n"
          "fn main() -> i32\n"
          "    let m: Mark = Mark { v: 8 }\n"
          "    let it: Item = Item { n: 20 }\n"
          "    (it.tag() + m.v + lib2_sum()) as i32\n")
    assert _run(compiler, marks, {"lib2": lib2, "t2": t2}) == 41


@_row
def twins_with_a_method_of_one_name_coexist(compiler, tmp_path):
    """Both Boxes define `get`: two symbols, one per defining file."""
    t = T_OWN.replace("pub fn val(", "pub fn get(").replace("b.val()", "b.get()")
    assert _run(compiler, tmp_path, {"ta": TA, "ea": EA, "t": t}) == 47


# (LANGUAGE_SPEC §15.3, option b): a non-`pub` struct, enum or
# type alias is private to its file, as a non-`pub` fn is (§15.2): it is in no
# importer's namespace, so it never conflicts with an importer's own type of
# its name, nor with another import's private one.  E.g.
# buddhafinger core/picker.ritz's private `struct Hit` beside core/editor.ritz's,
# which imports picker for `Picker` alone.
PA = """\
struct Hit
    n: i64

enum Mode
    Off
    On(i64)

type Count = i64

pub fn make() -> i64
    let h = Hit { n: 3 }
    let c: Count = 2
    match Mode.On(h.n)
        Mode.On(k) => k * c
        Mode.Off => 0
"""

PB = """\
struct Hit
    a: i32
    b: i32

pub fn make_b() -> i32
    let h = Hit { a: 20, b: 30 }
    h.a + h.b
"""


@_row
def a_private_type_conflicts_with_nothing_in_an_importer(compiler, tmp_path):
    """main declares its own Hit, Mode and Count and imports pa and pb, each
    with private types of those names: three of each kind's twins in one
    program, each file's code reaching its own."""
    main = ("import pa { make }\nimport pb { make_b }\n\n"
            "struct Hit\n    at: i64\n\n"
            "enum Mode\n    Fast\n    Slow\n\n"
            "type Count = i32\n\n"
            "fn main() -> i32\n"
            "    let h = Hit { at: 4 }\n"
            "    let c: Count = 1\n"
            "    let m: i32 = match Mode.Slow\n"
            "        Mode.Fast => 0\n"
            "        Mode.Slow => 10\n"
            "    (make() + h.at) as i32 + make_b() + m + c\n")
    assert _run(compiler, tmp_path, {"pa": PA, "pb": PB, "main": main}) == 71


# Field for field the same as another file's `Area` and `Mode`, and still its
# own file's types: imaging gif_decode.ritz's private `struct Area` beside
# prism apphost/surface.ritz's `pub struct Area`.
GA = """\
struct Area
    x: i64
    y: i64

impl Area
    fn sum(self: Area) -> i64
        self.x + self.y

enum Mode
    Off
    On(i64)

impl Mode
    fn get(self: Mode) -> i64
        match self
            Mode.On(k) => k
            Mode.Off => 0

pub fn ga() -> i64
    let a = Area { x: 1, y: 2 }
    a.sum() + Mode.On(4).get()
"""

GB = """\
pub struct Area
    x: i64
    y: i64

pub enum Mode
    Off
    On(i64)

impl Area
    pub fn sum(self: Area) -> i64
        self.x - self.y
"""


@_row
def an_identical_private_type_keeps_its_own_impl(compiler, tmp_path):
    """ga and gc each declare a private Area and Mode with an impl, and gb
    a pub Area and Mode of the same fields and variants, which main uses.
    Each file's methods run on its own type: 3 + 4, 2 * 5 + 3 * 10, 9 - 4,
    and main's 1."""
    gc = (GA.replace("self.x + self.y", "self.x * self.y")
          .replace("Mode.On(k) => k\n", "Mode.On(k) => k * 10\n")
          .replace("pub fn ga()", "pub fn gc()")
          .replace("Area { x: 1, y: 2 }", "Area { x: 2, y: 5 }")
          .replace("Mode.On(4)", "Mode.On(3)"))
    main = ("import ga { ga }\nimport gb { Area, Mode }\nimport gc { gc }\n\n"
            "fn main() -> i32\n"
            "    let a = Area { x: 9, y: 4 }\n"
            "    let m: i64 = match Mode.On(1)\n"
            "        Mode.On(k) => k\n"
            "        Mode.Off => 0\n"
            "    (ga() + gc() + a.sum() + m) as i32\n")
    files = {"ga": GA, "gb": GB, "gc": gc, "main": main}
    assert _run(compiler, tmp_path, files) == 7 + 40 + 5 + 1


def _sum_symbol(compiler, tmp_path, name):
    """The symbol `name`.ritz's object defines for its `Area.sum`."""
    proc, ll = _compile(compiler, tmp_path, name)
    assert proc.returncode == 0, f"{compiler} rejected {name}:\n{proc.stderr}{proc.stdout}"
    found = re.findall(r'^define [^@]*@"?(Area_sum__[0-9a-f]+)', ll.read_text(), re.M)
    assert len(found) == 1, f"{compiler}: {name} defines {found}"
    return found[0]


@_row
def a_private_types_method_symbol_carries_its_file(compiler, tmp_path):
    """A private type's method symbol keys its text and its file: two files'
    `Area_sum` are two symbols, and ritz0 and ritz1 spell each alike, as a
    generic instance in one compiler's object calls into the other's."""
    _write(tmp_path, {"ga": GA, "gc": GA.replace("pub fn ga()", "pub fn gc()")})
    ga, gc = (_sum_symbol(compiler, tmp_path, n) for n in ("ga", "gc"))
    assert ga != gc, f"{compiler}: ga's and gc's Area.sum are both {ga}"
    if compiler != "ritz0":
        assert ga == _sum_symbol("ritz0", tmp_path, "ga")


@_row
def two_imported_pub_twins_are_refused(compiler, tmp_path):
    """Made `pub`, pa's and pb's Hits are both in main's namespace."""
    pa = PA.replace("struct Hit", "pub struct Hit")
    pb = PB.replace("struct Hit", "pub struct Hit")
    main = ("import pa\nimport pb { make_b, Hit }\n\n"
            "fn main() -> i32\n    make() as i32 + make_b()\n")
    _refused(compiler, tmp_path, {"pa": pa, "pb": pb, "main": main}, "main",
             "Conflicting struct definition for 'Hit'")


@_row
def list_deps_renames_a_twin_without_llvmlite(compiler, tmp_path):
    """The builder image's ritz1 build resolves imports with
    list_deps.py and has no llvmlite (#4959). A twin's rename hashes its
    file (file_digest), which must not import the llvmlite emitter: an
    importer of ritzlib.command that defines its own `Command` (Buddhafinger)
    otherwise fails "No module named 'llvmlite'". list_deps.py is ritz0's
    resolver whichever compiler builds, so the row runs once, on ritz0's leg."""
    if compiler != "ritz0":
        return
    _write(tmp_path, {"ta": TA, "ea": EA, "t": T_OWN})
    block = tmp_path / "block" / "llvmlite"
    block.mkdir(parents=True)
    (block / "__init__.py").write_text("raise ImportError('llvmlite blocked')\n")
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{tmp_path}",
               PYTHONPATH=str(block.parent))
    proc = subprocess.run(
        ["python3", str(RITZ_ROOT / "ritz0" / "list_deps.py"), str(tmp_path / "t.ritz"),
         "--project-root", str(tmp_path)],
        capture_output=True, text=True, env=env, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "ta.ritz" in proc.stdout


@_row
def any_number_of_private_twins_coexist(compiler, tmp_path):
    """Seventeen files each with a private `Box`: seventeen definitions of
    one name, none seen beside another.  Each file's code reaches its own;
    ritz1 holds no fixed number of them."""
    n = 17
    files = {
        f"m{k}": (f"struct Box\n    v: i32\n\npub fn f{k}() -> i32\n"
                  f"    let b = Box {{ v: {k} }}\n    b.v\n")
        for k in range(n)
    }
    imports = "".join(f"import m{k} {{ f{k} }}\n" for k in range(n))
    calls = " + ".join(f"f{k}()" for k in range(n))
    files["main"] = f"{imports}\nfn main() -> i32\n    {calls}\n"
    assert _run(compiler, tmp_path, files) == sum(range(n))


# A struct gated to one target beside an ungated one of its name in another
# file (ritzlib.sys's Linux `Termios`, lx's own): they coexist on that target
# only, so the visibility rule decides there as for two ungated ones.  So for
# a private fn, `h`.
GATED = """\
[[target_os = "linux"]]
pub struct Term
    a: i32

[[target_os = "harland"]]
pub struct Term
    a: i64

[[target_os = "linux"]]
fn h() -> i32
    1

pub fn ga() -> i32
    let t = Term { a: 3 }
    t.a as i32 + h()
"""

UNGATED = """\
pub struct Term
    x: i64
    y: i32

fn h() -> i32
    2

pub fn gb() -> i32
    let t = Term { x: 10, y: 4 }
    t.x as i32 + t.y + h()
"""


@_row
def a_gated_twin_no_file_sees_with_another_coexists(compiler, tmp_path):
    """t reaches ga and gb only through wa's and wb's plain imports, as lx's
    vmrun reaches ritzlib.sys and lib.termios: no file sees both Terms or
    both hs, in either order of import, and each reaches its own.  Importing both into one file is refused on the gate's target."""
    for order in ("wa wb", "wb wa"):
        imports = "".join(f"import {m} {{ {m} }}\n" for m in order.split())
        row_dir = tmp_path / order.replace(" ", "_")
        row_dir.mkdir()
        files = {"ga": GATED, "gb": UNGATED,
                 "wa": "import ga\n\npub fn wa() -> i32\n    ga()\n",
                 "wb": "import gb\n\npub fn wb() -> i32\n    gb()\n",
                 "t": f"{imports}\nfn main() -> i32\n    wa() + wb()\n"}
        assert _run(compiler, row_dir, files) == 20
    # gq's own gated `h` beside gp's `pub` one, which gp's generic calls from
    # its instance emitted in gq's object; gq reaches gp only through gm.
    generic = tmp_path / "generic"
    generic.mkdir()
    files = {"gp": "pub fn h() -> i32\n    100\n\npub fn call<T>(x: T) -> i32\n    h()\n",
             "gm": "import gp { call }\n\npub fn via<T>(x: T) -> i32\n    call<T>(x)\n",
             "gq": ("import gm { via }\n\n[[target_os = \"linux\"]]\nfn h() -> i32\n    1\n\n"
                    "pub fn gq() -> i32\n    h() + via<i32>(0)\n"),
             "t": "import gq { gq }\n\nfn main() -> i32\n    gq()\n"}
    assert _run(compiler, generic, files) == 101
    both = tmp_path / "both"
    both.mkdir()
    main = "import ga { Term }\nimport gb { Term, gb }\n\nfn main() -> i32\n    gb()\n"
    _refused(compiler, both, {"ga": GATED, "gb": UNGATED, "t": main}, "t",
             "Conflicting struct definition for 'Term'")
    # An enum of the name meets the gated struct on every target the
    # struct exists on: refused whatever the target.
    kinds = tmp_path / "kinds"
    kinds.mkdir()
    main = "import ga { Term }\nimport ge { Term }\n\nfn main() -> i32\n    0\n"
    _refused(compiler, kinds, {"ga": GATED, "ge": "pub enum Term\n    On\n", "t": main},
             "t", "Conflicting")


def _same_text(decl, inner_a, make_a, inner_b, make_b, read):
    """Files `a` and `b`, which declare the `pub` type `decl` word for word
    over an `inner` of their own, and `a2` and `b2`, which hide them.  Each
    side's generic `via` makes its S, 40 or 5, and reads it (`read`) in the
    object of the file that calls it."""
    def side(n, inner, make):
        return {n: f"{inner}\n{decl}\npub fn mk{n}() -> S\n    {make}\n",
                f"{n}2": f"import {n}\n\npub fn via{n}<T>(x: T) -> i64\n    let s = mk{n}()\n{read}"}
    return {**side("a", inner_a, make_a), **side("b", inner_b, make_b)}


READ_V = "    s.v\n"
WIDE = "Inner { a: 1, b: 2, c: 3 }"
INNER_A = "struct Inner\n    a: i64\n"
INNER_B = "struct Inner\n    a: i64\n    b: i64\n    c: i64\n"

# What a word in the text of a `pub` type can name: each a file's own.
SAME_TEXT = {
    "private_struct": ("struct", _same_text(
        "pub struct S\n    inner: Inner\n    v: i64\n",
        INNER_A, "S { inner: Inner { a: 1 }, v: 40 }",
        INNER_B, f"S {{ inner: {WIDE}, v: 5 }}", READ_V)),
    "alias": ("struct", _same_text(
        "pub struct S\n    w: W\n    v: i64\n",
        "type W = i64\n", "S { w: 1, v: 40 }",
        "type W = [3]i64\n", "S { w: [1, 2, 3], v: 5 }", READ_V)),
    "const_length": ("struct", _same_text(
        "pub struct S\n    xs: [N]i64\n    v: i64\n",
        "const N: i64 = 1\n", "S { xs: [1], v: 40 }",
        "const N: i64 = 3\n", "S { xs: [1, 2, 3], v: 5 }", READ_V)),
    "enum_payload": ("enum", _same_text(
        "pub enum S\n    Off\n    On(Inner, i64)\n",
        INNER_A, "S.On(Inner { a: 1 }, 40)",
        INNER_B, f"S.On({WIDE}, 5)",
        "    match s\n        S.On(_, v) => v\n        S.Off => 0\n")),
    # `Mid` is the same text too, and `pub`: what differs is a step further.
    "through_a_pub_type": ("struct", _same_text(
        "pub struct S\n    mid: *Mid\n    inner: Mid\n    v: i64\n\n"
        "pub struct Mid\n    up: *S\n    inner: Inner\n",
        INNER_A, "S { mid: null, inner: Mid { up: null, inner: Inner { a: 1 } }, v: 40 }",
        INNER_B, f"S {{ mid: null, inner: Mid {{ up: null, inner: {WIDE} }}, v: 5 }}",
        READ_V)),
}


@_row
def one_text_over_two_private_names_is_two_types(compiler, tmp_path):
    """Two `pub` types of the same text, a word of which is each file's own:
    each keeps its layout where no file sees both, and they conflict in one
    that does."""
    for case, (kind, files) in SAME_TEXT.items():
        hidden = tmp_path / case
        hidden.mkdir()
        main = ("import a2 { viaa }\nimport b2 { viab }\n\n"
                "fn main() -> i32\n    (viaa<i32>(0) * 2 + viab<i32>(0)) as i32\n")
        ran = _run(compiler, hidden, {**files, "main": main})
        assert ran == 85, f"{case}: exit {ran}"
        seen = tmp_path / f"{case}_seen"
        seen.mkdir()
        main = "import a\nimport b\n\nfn main() -> i32\n    0\n"
        _refused(compiler, seen, {**files, "main": main}, "main",
                 f"Conflicting {kind} definition for 'S'")


# One name, `X`, which `a` and `b` each declare `pub` in the same words.  Each
# side's generic `f<n>` uses its own in the object of the file that calls it.
def _x_side(n, kind, value):
    return {
        "struct": (f"pub struct X\n    v: i64\n\n"
                   f"pub fn f{n}<T>(x: T) -> i64\n    let it = X {{ v: {value} }}\n    it.v\n"),
        "enum": (f"pub enum X\n    Off\n    On(i64)\n\n"
                 f"pub fn f{n}<T>(x: T) -> i64\n    match X.On({value})\n"
                 f"        X.On(v) => v\n        X.Off => 0\n"),
        "type alias": (f"pub type X = i64\n\n"
                       f"pub fn f{n}<T>(x: T) -> i64\n    let it: X = {value}\n    it\n"),
        "trait": (f"pub trait X\n    fn go(self: @Self) -> i64\n\n"
                  f"pub struct P{n}\n    v: i64\n\n"
                  f"impl X for P{n}\n    fn go(self: @P{n}) -> i64\n        self.v\n\n"
                  f"fn run{n}<T: X>(it: @T) -> i64\n    it.go()\n\n"
                  f"pub fn f{n}<T>(x: T) -> i64\n    let it = P{n} {{ v: {value} }}\n    run{n}(@it)\n"),
    }[kind]


# What `main` writes to reach fa and fb, and whether it then has both `X`s.
X_IMPORTS = {
    "hidden": ("import a2\nimport b2\n", False),
    "unlisted": ("import a { fa }\nimport b { fb }\n", False),
    "one_listed": ("import a { fa, X }\nimport b { fb }\n", False),
    "one_plain": ("import b { fb }\nimport a\n", False),
    "both_listed": ("import a { fa, X }\nimport b { fb, X }\n", True),
    "both_plain": ("import a\nimport b\n", True),
    "listed_through_pub_import": ("import a { fa, X }\nimport bp { fb, X }\n", True),
    "unlisted_by_the_pub_import": ("import a { fa, X }\nimport bq\n", False),
    "one_by_two_paths": ("import a\nimport ap\nimport b { fb }\n", False),
}


@_row
def one_text_in_two_files_is_two_and_a_list_limits_what_conflicts(compiler, tmp_path):
    """Word for word alike, the two are still two: a file that has both is
    refused, naming both files; one whose imports leave either out builds, and
    each file's code runs its own."""
    for kind in ("struct", "enum", "type alias", "trait"):
        files = {"a": _x_side("a", kind, 40), "b": _x_side("b", kind, 2),
                 "a2": "pub import a { fa }\n", "b2": "pub import b { fb }\n",
                 "ap": "pub import a\n", "bp": "pub import b\n", "bq": "pub import b { fb }\n"}
        for how, (imports, both) in X_IMPORTS.items():
            row = tmp_path / f"{kind}_{how}".replace(" ", "_")
            row.mkdir()
            used = {n: t for n, t in files.items()
                    if n in ("a", "b") or re.search(rf"^import {n}\b", imports, re.M)}
            main = f"{imports}\nfn main() -> i32\n    (fa<i32>(0) + fb<i32>(0)) as i32\n"
            if both:
                _refused(compiler, row, {**used, "main": main}, "main",
                         f"Conflicting {kind} definition for 'X': defined in both ")
                proc, _ = _compile(compiler, row, "main")
                said = proc.stderr + proc.stdout
                assert "a.ritz" in said and "b.ritz" in said, said
            else:
                ran = _run(compiler, row, {**used, "main": main})
                assert ran == 42, f"{kind}, {how}: exit {ran}"
        # main's own `X`, in other words, beside one its import's list
        # leaves out; listed, or brought in whole, the two conflict.
        own = ("\n" + ("trait X\n    fn other(self: @Self)\n" if kind == "trait"
                       else "struct X\n    w: i32\n    v: i32\n")
               + "\nfn main() -> i32\n    fa<i32>(0) as i32\n")
        for how, imports in (("left_out", "import a { fa }"), ("listed", "import a { fa, X }"),
                             ("whole", "import a")):
            row = tmp_path / f"{kind}_own_{how}".replace(" ", "_")
            row.mkdir()
            both = {"a": files["a"], "main": imports + "\n" + own}
            if how == "left_out":
                assert _run(compiler, row, both) == 40, f"{kind}, own"
            else:
                _refused(compiler, row, both, "main", "definition for 'X': defined in both ")


@_row
def an_enum_left_off_a_list_leaves_a_bare_variant_unambiguous(compiler, tmp_path):
    """ta's Tag declares a `Comment` as main's Ev does; main lists only Box."""
    main = ("import ta { Box }\n\nenum Ev\n    Other\n    Comment\n\n"
            "fn pick() -> Ev\n    Comment\n\n"
            "fn main() -> i32\n    let b = Box { v: 1 }\n"
            "    match pick()\n        Ev.Comment => b.get()\n        Ev.Other => 0\n")
    assert _run(compiler, tmp_path, {"ta": TA, "main": main}) == 101


@_row
def a_compilers_trait_spelled_in_two_files_is_still_the_compilers(compiler, tmp_path):
    """`Drop` is the compiler's wherever it is spelled: neither file's is
    renamed, so both values are dropped, and a file may import both."""
    def side(n, by):
        return (f"pub trait Drop\n    fn drop(self: @&Self)\n\n"
                f"pub struct R{n}\n    hits: *i32\n\n"
                f"impl Drop for R{n}\n    fn drop(self: @&R{n})\n"
                f"        *self.hits = *self.hits + {by}\n\n"
                f"pub fn use{n}<T>(x: T, hits: *i32)\n    let r = R{n} {{ hits: hits }}\n    pass\n")
    for imports in ("import a {{ usea }}\nimport b {{ useb }}\n", "import a\nimport b\n"):
        row = tmp_path / ("listed" if "{" in imports else "plain")
        row.mkdir()
        main = (imports.format() + "\nfn main() -> i32\n    var hits: i32 = 0\n"
                "    usea<i32>(0, @&hits)\n    useb<i32>(0, @&hits)\n    hits\n")
        assert _run(compiler, row, {"a": side("a", 3), "b": side("b", 20), "main": main}) == 23


@_row
def one_texts_two_types_keep_their_own_methods(compiler, tmp_path):
    """Both `S`es define `get`, over their own `Inner`: two symbols, spelled
    alike by every compiler, though the text around them is the same."""
    files = dict(SAME_TEXT["private_struct"][1])
    for n, add in (("a", 1), ("b", 2)):
        files[n] += f"\nimpl S\n    pub fn get(self: @S) -> i64\n        self.v + {add}\n"
        files[f"{n}2"] = files[f"{n}2"].replace("    s.v\n", "    s.get()\n")
    files["main"] = ("import a2 { viaa }\nimport b2 { viab }\n\n"
                     "fn main() -> i32\n    (viaa<i32>(0) + viab<i32>(0)) as i32\n")
    assert _run(compiler, tmp_path, files) == 41 + 7
    if compiler != "ritz0":
        spelled = [re.findall(r"@\"?(S_get__[0-9a-f]+)", (tmp_path / f"a_{c}.ll").read_text())
                   for c in (compiler, "ritz0") if _compile(c, tmp_path, "a")]
        assert spelled[0] == spelled[1], spelled


@_row
def two_alike_types_methods_of_one_name_are_refused(compiler, tmp_path):
    """A method's symbol carries its type's text, so a program can't link two
    alike types' `get`s: refused at one of them, not by the linker.
    Methods of two names are no clash."""
    def side(n, method):
        return (f"pub struct S\n    v: i64\n\nimpl S\n    pub fn {method}(self: @S) -> i64\n"
                f"        self.v\n\npub fn f{n}<T>(x: T) -> i64\n"
                f"    let s = S {{ v: 20 }}\n    s.{method}()\n")
    lists = "import a { fa }\nimport b { fb }\n\n"
    both = lists + "fn main() -> i32\n    (fa<i32>(0) + fb<i32>(0)) as i32\n"
    clash = tmp_path / "clash"
    clash.mkdir()
    files = {"a": side("a", "get"), "b": side("b", "get"), "main": both}
    _refused(compiler, clash, files, "main", "'s have one symbol")
    proc, _ = _compile(compiler, clash, "main")
    said = proc.stderr + proc.stdout
    assert re.search(r"a\.ritz:5:5: (error: )?`S\.get` and b\.ritz:5's|"
                     r"b\.ritz:5:5: (error: )?`S\.get` and a\.ritz:5's", said), said
    apart = tmp_path / "apart"
    apart.mkdir()
    assert _run(compiler, apart, {"a": side("a", "get"), "b": side("b", "take"), "main": both}) == 40
    # Both left off a list, the name is neither: the error says where one is.
    unlisted = tmp_path / "unlisted"
    unlisted.mkdir()
    main = lists + "fn main() -> i32\n    let s = S { v: 1 }\n    0\n"
    _refused(compiler, unlisted, {"a": side("a", "get"), "b": side("b", "take"), "main": main},
             "main", "`S` is undefined: `a` declares it; add it to the file's `import a {")


@_row
def types_that_say_different_things_are_two(compiler, tmp_path):
    """What tells two `pub` types apart is all they say: a type argument, a
    discriminant, `[[packed]]`.  Each pair is two types, hidden or seen."""
    c = "pub struct Held<T>\n    x: T\n\npub struct Wide\n    a: i64\n    b: i64\n"
    held = "pub struct S\n    h: Held<{}>\n    v: i64\n"
    flat = "pub struct S\n    h: u8\n    v: i64\n"
    tagged = "pub enum S: u8\n    One = {}\n    Two = {}\n"
    cases = {
        "type_argument": ("struct", held.format("i64"), "S { h: Held<i64> { x: 1 }, v: 40 }",
                          held.format("Wide"),
                          "S { h: Held<Wide> { x: Wide { a: 1, b: 2 } }, v: 5 }", READ_V),
        "packed": ("struct", flat, "S { h: 1, v: 40 }",
                   "[[packed]]\n" + flat, "S { h: 1, v: 5 }", READ_V),
        "discriminant": ("enum", tagged.format(1, 40), "S.Two",
                         tagged.format(5, 6), "S.One", "    (s as u8) as i64\n"),
    }
    for case, (kind, decl_a, make_a, decl_b, make_b, read) in cases.items():
        imports = "import ritzlib.option\nimport c\n\n"
        files = _same_text("", imports + decl_a, make_a, imports + decl_b, make_b, read)
        for where, imported, text in (
                ("hidden", "import a2 { viaa }\nimport b2 { viab }\n", None),
                ("seen", "import a\nimport b\n", f"Conflicting {kind} definition for 'S'")):
            row = tmp_path / f"{case}_{where}"
            row.mkdir()
            body = "(viaa<i32>(0) * 2 + viab<i32>(0)) as i32" if text is None else "0"
            both = {"c": c, **files, "main": f"{imported}\nfn main() -> i32\n    {body}\n"}
            if text is None:
                ran = _run(compiler, row, both)
                assert ran == 85, f"{case}: exit {ran}"
            else:
                _refused(compiler, row, both, "main", text)
