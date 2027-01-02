"""AGAST #7238: async methods, async trait methods and generic async fns in ritz1.

ritz1 lowers `async fn` after monomorphisation, so the fn it lowers is always
concrete: a free async fn, an async method of an impl (`Counter_bump`), an
instance of a generic async fn (`drain$Canned`) or of a generic impl's async
method (`Wrap$Canned_pull`).  Each gets `<fn>$Future` and `<fn>$poll` on its
flattened name, as a free async fn always has.

The rows are the ticket's acceptance programs (PRELUDE + row, or a whole
program, verbatim but for the import noted at D01) and rows of this file's own
for each rule and each error.  ritz0 does not have the feature in this tree, so a row states its exit
code, stdout or message itself instead of asking ritz0.
"""

import atexit
import os
import re
import shutil
import subprocess
import tempfile
from functools import partial
from pathlib import Path

import pytest

import fast_link
import test_table_rows as table_rows
from test_ritz1_async_fn import _compile

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"


def _build(tmp_path: Path, name: str, program: str):
    """Compile `program` with ritz1 and link it; the executable and the IR."""
    src = tmp_path / f"{name}.ritz"
    src.write_text(program)
    ll = tmp_path / f"{name}.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    comp = subprocess.run([str(RITZ1_BIN), str(src), "-o", str(ll)], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=300, check=False)
    assert comp.returncode == 0 and ll.exists(), f"{name}:\n{comp.stdout[-2000:]}\n{comp.stderr[-3000:]}"
    assert "warning" not in comp.stderr, comp.stderr
    exe = tmp_path / name
    link = fast_link.clang(["clang", str(ll), str(RITZ_START), "-o", str(exe), "-nostdlib"],
                           cwd=tmp_path, capture_output=True, text=True, check=False)
    assert link.returncode == 0, f"{name} would not link:\n{link.stderr[-2000:]}"
    return exe, ll


def _exit_code(tmp_path: Path, name: str, program: str) -> int:
    exe, _ = _build(tmp_path, name, program)
    return subprocess.run([str(exe)], capture_output=True, timeout=60, check=False).returncode


_IMPORT = re.compile(r"^import\s+([A-Za-z_][A-Za-z_0-9.]*)", re.M)


def _closure(src: Path, roots: list, seen: dict):
    """`src` and every module it imports, transitively: path -> order met."""
    if src in seen:
        return
    seen[src] = len(seen)
    for mod in _IMPORT.findall(src.read_text()):
        rel = Path(*mod.split(".")).with_suffix(".ritz")
        hits = [root / rel for root in roots if (root / rel).exists()]
        assert hits, f"{src}: no module {mod}"
        _closure(hits[0], roots, seen)


def _pkg(tmp_path: Path, name: str, files: dict) -> Path:
    pkg = tmp_path / name
    pkg.mkdir(parents=True, exist_ok=True)
    for fname, text in files.items():
        (pkg / fname).parent.mkdir(parents=True, exist_ok=True)
        (pkg / fname).write_text(text)
    return pkg


def _module_ll(pkg: Path, src: Path, ll: Path, env: dict) -> None:
    """Compile one module of `pkg`'s closure with ritz1, as a package build does."""
    comp = subprocess.run([str(RITZ1_BIN), str(src), "-o", str(ll), "-I", str(pkg), "-I", str(RITZ_ROOT)],
                          cwd=pkg, env=env, capture_output=True, text=True, timeout=300, check=False)
    assert comp.returncode == 0 and ll.exists(), f"{src}:\n{comp.stdout[-2000:]}\n{comp.stderr[-3000:]}"
    assert "warning" not in comp.stderr, comp.stderr


# ritzlib module -> its object, built once per process: its compile is the same
# whatever package imports it, so the rows share it rather than each building it.
_RITZLIB_OBJECTS: dict = {}
_RITZLIB_WORK: list = []


def _ritzlib_object(pkg: Path, src: Path, env: dict) -> str:
    if src not in _RITZLIB_OBJECTS:
        if not _RITZLIB_WORK:
            _RITZLIB_WORK.append(Path(tempfile.mkdtemp(prefix="async_methods_ritzlib_")))
            atexit.register(shutil.rmtree, _RITZLIB_WORK[0], True)
        stem = _RITZLIB_WORK[0] / str(src.relative_to(RITZ_ROOT)).replace("/", "__")
        ll, obj = stem.with_suffix(".ll"), stem.with_suffix(".o")
        _module_ll(pkg, src, ll, env)
        fast_link.clang(["clang", "-w", "-c", str(ll), "-o", str(obj)], check=True)
        _RITZLIB_OBJECTS[src] = str(obj)
    return _RITZLIB_OBJECTS[src]


def _pkg_run(pkg: Path, cache: Path = None):
    """Compile `pkg`/main.ritz and every module it imports with ritz1, each to
    its own object as a package build does, link them and run: (exit code,
    stdout).  Not through build.py, whose import scan is ritz0's parser.
    `cache` is the compiler's own cache directory, to build from a warm one;
    without one, a ritzlib module's object is the process's shared one."""
    seen = {}
    _closure(pkg / "main.ritz", [pkg, RITZ_ROOT], seen)
    env = dict(os.environ, RITZ_PATH=f"{pkg}:{RITZ_ROOT}")
    if cache is not None:
        env["RITZ_CACHE_DIR"] = str(cache)
    shared = cache is None and not (pkg / "ritzlib").exists()
    out = pkg / "out"
    out.mkdir(exist_ok=True)
    inputs = []
    for src in seen:
        if shared and RITZ_ROOT / "ritzlib" in src.parents:
            inputs.append(_ritzlib_object(pkg, src, env))
            continue
        ll = out / (str(src.relative_to(pkg if pkg in src.parents else RITZ_ROOT)).replace("/", "__") + ".ll")
        _module_ll(pkg, src, ll, env)
        inputs.append(str(ll))
    exe = out / "main"
    link = fast_link.clang(["clang", *inputs, str(RITZ_START), "-o", str(exe), "-nostdlib"],
                           cwd=pkg, capture_output=True, text=True, check=False)
    assert link.returncode == 0, f"{pkg.name} would not link:\n{link.stderr[-3000:]}"
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60, check=False)
    return run.returncode, run.stdout


def _refused(tmp_path: Path, program: str, message: str, at=None):
    """ritz1 refuses `program` with one error holding `message`, at (line, col) when given."""
    res = _compile("ritz1_bootstrap", tmp_path, program)
    assert res.returncode != 0, (res.stdout, res.stderr)
    errors = [ln for ln in res.stderr.splitlines() if ": error: " in ln]
    assert len(errors) == 1, res.stderr
    assert message in errors[0], res.stderr
    if at is not None:
        assert re.search(rf":{at[0]}:{at[1]}: error: ", errors[0]), res.stderr


def _line_of(program: str, text: str) -> int:
    """The 1-based line of the only line of `program` holding `text`."""
    hits = [i for i, ln in enumerate(program.splitlines(), 1) if text in ln]
    assert len(hits) == 1, (text, hits)
    return hits[0]


def _check_each(tmp_path: Path, table: dict, check):
    """`check(work, name)` for every row of `table`, each in a directory of its
    own: one test, whose failure names every row that failed."""
    def row(name):
        work = tmp_path / name
        work.mkdir()
        try:
            check(work, name)
        except subprocess.TimeoutExpired as e:
            raise AssertionError(str(e)) from e

    table_rows.assert_checks("ritz1", {name: partial(row, name) for name in sorted(table)})


# ---------------------------------------------------------------------------
# The acceptance programs
# ---------------------------------------------------------------------------

PRELUDE = r"""# Prepended to every row below except the x01 package, which has its own.
# A poll source: Pending twice, then Ready with the call count (3, 6, 9, ..).
var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 3 != 0
        return None
    Some(g_n)

struct Counter
    base: i32

impl Counter
    pub async fn bump(self: @&Counter, by: i32) -> i32
        let t: i32 = await tick()
        self.base += by
        self.base + t

    pub async fn twice(self: @&Counter, by: i32) -> i32
        let a: i32 = await self.bump(by)
        let b: i32 = await self.bump(by)
        a + b

    # A reading receiver, and no await in the body.
    pub async fn peek(self: @Counter) -> i32
        self.base

trait Source
    async fn next(self: @&Self) -> Option<i32>

struct Canned
    left: i32

impl Source for Canned
    async fn next(self: @&Canned) -> Option<i32>
        let t: i32 = await tick()
        if self.left == 0
            return None
        self.left -= 1
        Some(t)

struct Fixed
    value: i32
    given: bool

impl Source for Fixed
    async fn next(self: @&Fixed) -> Option<i32>
        if self.given
            return None
        self.given = true
        Some(self.value)

async fn drain<S: Source>(s: @&S) -> i32
    var total: i32 = 0
    var more: bool = true
    while more
        match await s.next()
            Some(v) =>
                total += v
            None =>
                more = false
    total

struct Wrap<S: Source>
    inner: S
    seen: i32

fn wrap<S: Source>(inner: S) -> Wrap<S>
    Wrap { inner: inner, seen: 0 }

impl<S: Source> Wrap<S>
    # Awaits an async trait method through a field of the receiver.
    pub async fn pull(self: @&Wrap<S>) -> i32
        let got: Option<i32> = await self.inner.next()
        match got
            Some(v) =>
                self.seen += 1
                return v
            None => pass
        0 - 1

async fn both<S: Source>(w: @&Wrap<S>) -> i32
    let a: i32 = await w.pull()
    let b: i32 = await w.pull()
    a + b

"""

M01_INHERENT = r"""# expect: exit 0
# An async method awaited from an async fn, and one async method awaiting another on `self`.
async fn run() -> i32
    var c: Counter = Counter { base: 1 }
    let v: i32 = await c.twice(2)
    let seen: i32 = await c.peek()
    v + seen

pub fn main() -> i32
    (await run()) - 22
"""

M02_IN_PLACE = r"""# expect: exit 0
# Outside an async fn, `await recv.m(..)` drives the method's future in place.
pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    let v: i32 = await c.bump(4)
    v - 8
"""

M03_BARE_CALL = r"""# expect-error: the same refusal a bare call to an async fn gets (LANGUAGE_SPEC 16.2), naming `bump`
pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    c.bump(4)
    0
"""

M04_KEPT_FUTURE = r"""# expect: exit 0
# `var p = recv.m(..)` keeps the method's future; an executor polls it; `await p` reads it.
pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    var p = c.bump(4)
    var pending: i32 = 0
    while not future_poll(@&p)
        pending += 1
    let v: i32 = await p
    v - 8 + pending - 2
"""

M05_TRY = r"""# expect: exit 0
# `?` on what an awaited method gives, and an awaited method as a match scrutinee and a condition.
struct Gate
    limit: i32

impl Gate
    pub async fn admit(self: @Gate, n: i32) -> Result<i32, i32>
        let t: i32 = await tick()
        if n > self.limit
            return Err(n - self.limit)
        Ok(n + t)

async fn through(g: @Gate, n: i32) -> Result<i32, i32>
    let a: i32 = (await g.admit(n))?
    if (await g.admit(a)).is_err()
        return Err(0 - 1)
    Ok(a)

pub fn main() -> i32
    let g: Gate = Gate { limit: 10 }
    var total: i32 = 0
    match await through(@g, 2)
        Ok(v) =>
            total += v
        Err(_) =>
            total += 1000
    match await through(@g, 12)
        Ok(_) =>
            total += 1000
        Err(over) =>
            total += over
    total - 7
"""

T01_TRAIT = r"""# expect: exit 0
# An `async fn` in a trait, awaited through a bound `S: Source`; type argument explicit and inferred.
pub fn main() -> i32
    var c: Canned = Canned { left: 2 }
    let a: i32 = await drain<Canned>(@&c)
    var d: Canned = Canned { left: 1 }
    let b: i32 = await drain(@&d)
    a + b - 21
"""

T02_TWO_IMPLS = r"""# expect: exit 0
# One generic async fn instantiated for two implementers: two futures, each awaiting its own impl.
async fn run() -> i32
    var c: Canned = Canned { left: 1 }
    var f: Fixed = Fixed { value: 40, given: false }
    let a: i32 = await drain(@&c)
    let b: i32 = await drain(@&f)
    a + b

pub fn main() -> i32
    (await run()) - 43
"""

T03_IMPL_NOT_ASYNC = r"""# expect-error: is an `async fn` in trait `Source`
struct Dry
    n: i32

impl Source for Dry
    fn next(self: @&Dry) -> Option<i32>
        None

pub fn main() -> i32
    0
"""

T04_IMPL_ASYNC_TRAIT_NOT = r"""# expect-error: is not an `async fn` in trait `Plain`
trait Plain
    fn get(self: @Self) -> i32

struct One
    n: i32

impl Plain for One
    async fn get(self: @One) -> i32
        self.n

pub fn main() -> i32
    0
"""

G01_GENERIC_IMPL = r"""# expect: exit 0
# An async method of a generic impl, awaiting an async trait method through `self.inner`.
pub fn main() -> i32
    var w: Wrap<Canned> = wrap<Canned>(Canned { left: 1 })
    let v: i32 = await both<Canned>(@&w)
    var x: Wrap<Fixed> = wrap<Fixed>(Fixed { value: 5, given: false })
    let y: i32 = await x.pull()
    v - 2 + w.seen - 1 + y - 5
"""

L01_ARRAY_LOCAL = r"""# expect: exit 0
# An array local that lives across an await (ritz1 refused it).
async fn f() -> i32
    var buf: [16]u8
    buf[3] = 5
    let t: i32 = await tick()
    let view: [u8] = @buf
    t + (buf[3] as i32) + (view.len as i32)

pub fn main() -> i32
    (await f()) - 24
"""

L02_REF_LOCAL = r"""# expect: exit 0
# A reference local that lives across an await (ritz1 refused it).
async fn f(c: @&Counter) -> i32
    let again: @&Counter = c
    let t: i32 = await tick()
    again.base = t
    again.base + c.base

pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    (await f(@&c)) - 6
"""

L03_FN_LOCAL = r"""# expect: exit 0
# A fn-typed local that lives across an await (ritz1 refused it).
fn add_one(x: i32) -> i32
    x + 1

async fn f() -> i32
    let op: fn(i32) -> i32 = add_one
    let t: i32 = await tick()
    op(t)

pub fn main() -> i32
    (await f()) - 4
"""

R01_SELF_AWAIT = r"""# expect-error: awaits itself
# Located at the `await`. ritz0 crashed (RecursionError); ritz1 reported `f$Future` at 0:0.
async fn f(n: i32) -> i32
    if n == 0
        return 0
    let t: i32 = await f(n - 1)
    t + 1

pub fn main() -> i32
    (await f(3)) - 3
"""

R02_MUTUAL_AWAIT = r"""# expect-error: awaits itself
# Through another async fn and through an async method.
struct Node
    depth: i32

impl Node
    pub async fn down(self: @Node, n: i32) -> i32
        if n == 0
            return self.depth
        await climb(self, n - 1)

async fn climb(node: @Node, n: i32) -> i32
    await node.down(n)

pub fn main() -> i32
    let node: Node = Node { depth: 2 }
    (await climb(@node, 3)) - 2
"""

P01_GENERIC_POLL_SOURCE = r"""# expect: exit 0
# A poll source that is a plain method of a generic type, awaited through a reference to an
# instance. ritz0 accepts it; ritz1 says "`await`: the poll source's type is unknown" at the await.
struct Slot<T>
    held: Option<T>
    asked: i32

fn slot<T>(item: T) -> Slot<T>
    Slot { held: Some(item), asked: 0 }

impl<T> Slot<T>
    # Pending twice, then Ready with what is held (None-inside when it was already taken).
    pub fn given(self: @&Slot<T>) -> Option<Option<T>>
        self.asked += 1
        if self.asked % 3 != 0
            return None
        let item: Option<T> = self.held
        self.held = None
        Some(item)

async fn take_twice(s: @&Slot<i32>) -> i32
    var total: i32 = 0
    match await s.given()
        Some(v) =>
            total += v
        None =>
            total += 1000
    match await s.given()
        Some(_) =>
            total += 1000
        None =>
            total += 1
    total

pub fn main() -> i32
    var s: Slot<i32> = slot<i32>(41)
    (await take_twice(@&s)) - 42
"""

P02_REF_RECEIVER_POLL_SOURCE = r"""# expect: exit 0
# A poll source that is a plain method of a NON-generic type, awaited through a reference
# parameter (`c: @&Counter`), once with Option<i32> and once with Option<Result<i32, E>>.
# ritz0 accepts it; ritz1 says "`await`: the poll source's type is unknown" at each await.
import ritzlib.option { Option }
import ritzlib.result { Result }

pub enum Ended
    Eof

struct Counter
    polls: i32

impl Counter
    # Ready on its first poll.
    fn ticked(self: @&Counter) -> Option<i32>
        self.polls += 1
        Some(self.polls)

    # Ready on its first poll, with a Result.
    fn tried(self: @&Counter) -> Option<Result<i32, Ended>>
        self.polls += 1
        Some(Ok(self.polls))

async fn by_ref(c: @&Counter) -> i32
    let n: i32 = await c.ticked()
    n

async fn by_ref_result(c: @&Counter) -> i32
    match await c.tried()
        Ok(n) => n
        Err(_) => -1

pub fn main() -> i32
    var c: Counter = Counter { polls: 0 }
    let a: i32 = await by_ref(@&c)
    let b: i32 = await by_ref_result(@&c)
    if a == 1 and b == 2 then 0 else 1
"""

P03_FIELD_PATH_POLL_SOURCE = r"""# expect: exit 0
# A poll source that is a method of a field, reached by a field path from a reference parameter:
# `await outer.inner.counter.ticked()` (non-generic) and `await outer.inner.slot.given()` (generic),
# as a `let` initialiser, as a `match` scrutinee and as a call argument.
import ritzlib.option { Option }

struct Counter
    polls: i32

impl Counter
    # Pending once, then Ready with how often it was asked.
    fn ticked(self: @&Counter) -> Option<i32>
        self.polls += 1
        if self.polls % 2 != 0
            return None
        Some(self.polls)

struct Slot<T>
    held: Option<T>
    asked: i32

impl<T> Slot<T>
    # Pending once, then Ready with what is held.
    pub fn given(self: @&Slot<T>) -> Option<Option<T>>
        self.asked += 1
        if self.asked % 2 != 0
            return None
        let item: Option<T> = self.held
        self.held = None
        Some(item)

struct Inner
    counter: Counter
    slot: Slot<i32>

struct Outer
    inner: Inner

fn or_zero(v: Option<i32>) -> i32
    v.unwrap_or(0)

async fn through_fields(o: @&Outer) -> i32
    let ticks: i32 = await o.inner.counter.ticked()
    var total: i32 = ticks
    match await o.inner.slot.given()
        Some(v) =>
            total += v
        None =>
            total += 1000
    total += or_zero(await o.inner.slot.given())
    total

pub fn main() -> i32
    var o: Outer = Outer { inner: Inner { counter: Counter { polls: 0 }, slot: Slot { held: Some(40), asked: 0 } } }
    (await through_fields(@&o)) - 42
"""

V01_MOVE_ONLY_VALUES = r"""# expect: exit 0
# p4: which async forms lose or refuse a move-only value (a String).
import ritzlib.option { Option }
import ritzlib.string { String, string_from, string_new }

struct Counter
    polls: i32

# Pending once, then Ready with a name.
fn named(c: @&Counter) -> Option<Option<String>>
    c.polls += 1
    if c.polls % 2 != 0
        return None
    Some(Some(string_from("one")))

fn text_of(v: Option<String>) -> String
    match v
        Some(s) => s
        None => string_new()

struct Seen
    a: String
    b: String
    c: String
    d: String

# a: the await's value bound to a let, then moved into a call.
async fn bound_then_moved(seen: @&Seen, c: @&Counter) -> i32
    let got: Option<String> = await named(c)
    let text: String = text_of(got)
    seen.a = text
    0

# b: the await nested in a call argument, bound to a let.
async fn nested_in_let(seen: @&Seen, c: @&Counter) -> i32
    let text: String = text_of(await named(c))
    seen.b = text
    0

# c: the await nested in a call argument, assigned straight to a field.
async fn nested_in_assignment(seen: @&Seen, c: @&Counter) -> i32
    seen.c = text_of(await named(c))
    0

# d: a String local that lives across an await, then moved out.
async fn moved_after_await(seen: @&Seen, c: @&Counter) -> i32
    var text: String = string_from("o")
    let got: Option<String> = await named(c)
    text.push_str("ne")
    seen.d = text
    if got.is_some() then 0 else 1

pub fn main() -> i32
    var c: Counter = Counter { polls: 0 }
    var seen: Seen = Seen { a: string_new(), b: string_new(), c: string_new(), d: string_new() }
    var bad: i32 = 0
    bad += await bound_then_moved(@&seen, @&c)
    bad += await nested_in_let(@&seen, @&c)
    bad += await nested_in_assignment(@&seen, @&c)
    bad += await moved_after_await(@&seen, @&c)
    if not seen.a.as_view().eq("one")
        bad += 10
    if not seen.b.as_view().eq("one")
        bad += 20
    if not seen.c.as_view().eq("one")
        bad += 40
    if not seen.d.as_view().eq("one")
        bad += 80
    bad
"""

V02_TWO_NESTED_AWAITS = r"""# expect: exit 0
# p4: two awaits in one async fn, each nested in a call argument and each yielding a move-only
# value (a String).
import ritzlib.option { Option }
import ritzlib.string { String, string_from, string_new }

struct Counter
    polls: i32

# Pending once, then Ready with a name that counts the asks.
fn named(c: @&Counter) -> Option<Option<String>>
    c.polls += 1
    if c.polls % 2 != 0
        return None
    if c.polls == 2
        return Some(Some(string_from("one")))
    Some(Some(string_from("two")))

fn text_of(v: Option<String>) -> String
    match v
        Some(s) => s
        None => string_new()

struct Seen
    first: String
    second: String

async fn fills(seen: @&Seen, c: @&Counter) -> i32
    seen.first = text_of(await named(c))
    let second: String = text_of(await named(c))
    seen.second = second
    0

pub fn main() -> i32
    var c: Counter = Counter { polls: 0 }
    var seen: Seen = Seen { first: string_new(), second: string_new() }
    var bad: i32 = await fills(@&seen, @&c)
    if not seen.first.as_view().eq("one")
        bad += 1
    if not seen.second.as_view().eq("two")
        bad += 2
    bad
"""

V03_POLL_RESULT_OWNED_ONCE = r"""# expect: exit 0
# A move-only value handed over by a poll source is owned once: by the async fn that awaited it,
# then by whatever that fn moves it into. It is dropped once, when its last owner goes, never
# while the future or the new owner still holds it.
import ritzlib.gvec { Vec, vec_new }
import ritzlib.option { Option }

var g_drops: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        g_drops += 1

struct Source
    polls: i32

# Pending once, then Ready with a new Tracked.
fn handed(s: @&Source) -> Option<Option<Tracked>>
    s.polls += 1
    if s.polls % 2 != 0
        return None
    Some(Some(Tracked { id: s.polls }))

# Take two from `s` into `kept`: how many drops had run by the time both were kept.
async fn keeps_two(s: @&Source, kept: @&Vec<Tracked>) -> i32
    var taken: i32 = 0
    while taken < 2
        match await handed(s)
            Some(item) =>
                kept.push(item)
                taken += 1
            None =>
                taken = 2
    g_drops

fn run() -> i32
    var s: Source = Source { polls: 0 }
    var kept: Vec<Tracked> = vec_new<Tracked>()
    let early: i32 = await keeps_two(@&s, @&kept)
    var bad: i32 = 0
    if early != 0
        bad += 1
    if g_drops != 0
        bad += 2
    if kept.len() != 2
        bad += 4
    bad

pub fn main() -> i32
    let bad: i32 = run()
    if g_drops != 2
        return bad + 8
    bad
"""

D01_DROP = r"""# expect: exit 0, and stdout exactly what the same program prints with every `await tick()` replaced by `7`
# Drop of locals that live in a future. On d0c4423e4 ritz0 runs no drop at all for them, and
# ritz1 drops a loop body's local once instead of once per iteration.
import ritzlib.io { prints }

struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        print("drop {self.id as i64}\n")

async fn hold(n: i32) -> i32
    let a: Loud = Loud { id: n }
    let t: i32 = await tick()
    let b: Loud = Loud { id: n + 100 }
    t + a.id + b.id

async fn early(n: i32) -> Result<i32, i32>
    let a: Loud = Loud { id: n }
    let t: i32 = await tick()
    if t > 0
        return Err(n)
    let u: i32 = await tick()
    Ok(u + a.id)

async fn looped(n: i32) -> i32
    var total: i32 = 0
    for i in 0..n
        let x: Loud = Loud { id: 1000 + i }
        let t: i32 = await tick()
        total += t + x.id
    total

async fn moved_out(n: i32) -> Loud
    let a: Loud = Loud { id: n }
    let t: i32 = await tick()
    let b: Loud = Loud { id: n + t }
    a

pub fn main() -> i32
    let v: i32 = await hold(1)
    print("hold done\n")
    match await early(2)
        Ok(_) => prints("ok\n")
        Err(_) => prints("early err\n")
    let w: i32 = await looped(2)
    print("looped done\n")
    let kept: Loud = await moved_out(50)
    print("moved done {kept.id as i64}\n")
    0
"""

X01_MAIN = r"""# expect: exit 0 (a two-module package: src/main.ritz imports src/feed.ritz)
# The importer awaits an imported async method, instantiates the imported generic async fn for
# the imported implementer and for one of its own.
import ritzlib.option { Option }
import feed { Source, Canned, canned, drain }

struct Fixed
    value: i32
    given: bool

impl Source for Fixed
    async fn next(self: @&Fixed) -> Option<i32>
        if self.given
            return None
        self.given = true
        Some(self.value)

async fn run() -> i32
    var c: Canned = canned(3)
    let skipped: i32 = await c.skip()
    let a: i32 = await drain(@&c)
    var f: Fixed = Fixed { value: 40, given: false }
    let b: i32 = await drain(@&f)
    skipped + a + b

pub fn main() -> i32
    (await run()) - 58
"""

X01_FEED = r"""# feed: an async trait, an implementer and a generic async fn, for an importer to use.
import ritzlib.option { Option }

var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 3 != 0
        return None
    Some(g_n)

pub trait Source
    async fn next(self: @&Self) -> Option<i32>

pub struct Canned
    left: i32

pub fn canned(left: i32) -> Canned
    Canned { left: left }

impl Source for Canned
    async fn next(self: @&Canned) -> Option<i32>
        let t: i32 = await tick()
        if self.left == 0
            return None
        self.left -= 1
        Some(t)

impl Canned
    pub async fn skip(self: @&Canned) -> i32
        let t: i32 = await tick()
        self.left -= 1
        t

pub async fn drain<S: Source>(s: @&S) -> i32
    var total: i32 = 0
    var more: bool = true
    while more
        match await s.next()
            Some(v) =>
                total += v
            None =>
                more = false
    total
"""

# The rows that run: name -> row.  Each is PRELUDE + row and exits 0.
ACCEPT_RUNS = {
    "m01_inherent": M01_INHERENT,
    "m02_in_place": M02_IN_PLACE,
    "m04_kept_future": M04_KEPT_FUTURE,
    "m05_try": M05_TRY,
    "t01_trait": T01_TRAIT,
    "t02_two_impls": T02_TWO_IMPLS,
    "g01_generic_impl": G01_GENERIC_IMPL,
    "l01_array_local": L01_ARRAY_LOCAL,
    "l02_ref_local": L02_REF_LOCAL,
    "l03_fn_local": L03_FN_LOCAL,
    "p01_generic_poll_source": P01_GENERIC_POLL_SOURCE,
}


@pytest.mark.integration
def test_acceptance_row_exits_zero(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        assert _exit_code(tmp_path, name, PRELUDE + ACCEPT_RUNS[name]) == 0

    _check_each(tmp_path, ACCEPT_RUNS, check)


# The rows that are whole programs with imports of their own: name -> program.
N01_LOCAL_NAMED_AS_ASYNC_FN = r"""# expect: exit 0
# n01: a parameter (or local) may have the name of the async fn the body
# awaits: `await pause(pause)` calls the fn `pause` with the parameter
# `pause`, as a call always names a fn before a value. ritz0 accepts it, and
# ritz1 did before the async rewrite; the rewritten ritz1 refuses it at the
# await: "`await`: the poll source's type is unknown; a poll source is a call
# of a fn or method declared to return `Option<T>`".
# Expect: builds on all three compilers, exits 0.

async fn pause(ms: i64) -> i64
    ms + 1

async fn twice(pause: i64) -> i64
    let once: i64 = await pause(pause)
    await pause(once)

fn main() -> i32
    let v: i64 = await twice(5)
    (v - 7) as i32
"""

ACCEPT_PROGRAMS = {
    "n01_local_named_as_async_fn": N01_LOCAL_NAMED_AS_ASYNC_FN,
    "p02_ref_receiver_poll_source": P02_REF_RECEIVER_POLL_SOURCE,
    "p03_field_path_poll_source": P03_FIELD_PATH_POLL_SOURCE,
    "v01_move_only_values": V01_MOVE_ONLY_VALUES,
    "v02_two_nested_awaits": V02_TWO_NESTED_AWAITS,
    "v03_poll_result_owned_once": V03_POLL_RESULT_OWNED_ONCE,
}


@pytest.mark.integration
def test_acceptance_program_exits_zero(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        pkg = _pkg(tmp_path, name, {"main.ritz": ACCEPT_PROGRAMS[name]})
        assert _pkg_run(pkg) == (0, "")

    _check_each(tmp_path, ACCEPT_PROGRAMS, check)


# name -> (row, the message, the text of the line it is reported at, its column)
ACCEPT_REFUSALS = {
    "m03_bare_call": (
        M03_BARE_CALL,
        "calling async fn `bump` without `await` builds its future and drops it; "
        "its body never runs: write `await c.bump(...)`",
        "    c.bump(4)", 5),
    "t03_impl_not_async": (
        T03_IMPL_NOT_ASYNC,
        "`next` is an `async fn` in trait `Source`, so `Dry`'s must be too",
        "    fn next(self: @&Dry) -> Option<i32>", 5),
    "t04_impl_async_trait_not": (
        T04_IMPL_ASYNC_TRAIT_NOT,
        "`get` is not an `async fn` in trait `Plain`, so `One`'s can't be",
        "    async fn get(self: @One) -> i32", 5),
    "r01_self_await": (
        R01_SELF_AWAIT,
        "async fn `f` awaits itself, so its future would contain itself",
        "    let t: i32 = await f(n - 1)", 18),
    "r02_mutual_await": (
        R02_MUTUAL_AWAIT,
        "async fn `climb` awaits itself through `down`, so its future would contain itself",
        "    await node.down(n)", 5),
}


@pytest.mark.integration
def test_acceptance_row_is_refused(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        row, message, line_text, col = ACCEPT_REFUSALS[name]
        program = PRELUDE + row
        _refused(tmp_path, program, message, (_line_of(program, line_text), col))

    _check_each(tmp_path, ACCEPT_REFUSALS, check)


# D01 as given, but for its `import`, which moves above the prelude it is
# appended to (an import comes before a file's items).  The stdout is what the
# same program prints with each `await tick()` replaced by a sync fn answering
# the same count, which the test builds and runs too.
D01_IMPORT = "import ritzlib.io { prints }\n"
D01_EXPECTED = """\
drop 101
drop 1
hold done
drop 2
early err
drop 1000
drop 1001
looped done
drop 65
moved done 50
drop 50
"""

# The prelude's `tick` as the sync fn a poll loop over it amounts to.
TOCK = """\
fn tock() -> i32
    g_n = g_n + 3
    g_n

"""


def _sync_twin(program: str) -> str:
    """`program` with no awaits: each `await tick()` the count it would answer,
    every other `await` and every `async` dropped."""
    assert "await tick()" in program
    twin = program.replace("await tick()", "tock()").replace("await ", "").replace("async fn", "fn")
    return twin.replace("fn tick() -> Option<i32>", TOCK + "fn tick() -> Option<i32>")


@pytest.mark.integration
def test_acceptance_d01_drops_as_the_same_code_without_awaits(ritz1_bin, tmp_path):
    assert D01_DROP.count(D01_IMPORT) == 1
    program = D01_IMPORT + PRELUDE + D01_DROP.replace(D01_IMPORT, "")
    code, out = _pkg_run(_pkg(tmp_path, "d01_drop", {"main.ritz": program}))
    assert (code, out) == (0, D01_EXPECTED)
    twin_code, twin_out = _pkg_run(_pkg(tmp_path, "d01_twin", {"main.ritz": _sync_twin(program)}))
    assert (twin_code, twin_out) == (0, D01_EXPECTED)


@pytest.mark.integration
def test_acceptance_x01_package(ritz1_bin, tmp_path):
    pkg = _pkg(tmp_path, "x01_pkg", {"main.ritz": X01_MAIN, "feed.ritz": X01_FEED})
    cache = tmp_path / "cache"
    assert _pkg_run(pkg, cache) == (0, "")
    # Again, from the cache the first build left.
    assert _pkg_run(pkg, cache) == (0, "")


# ---------------------------------------------------------------------------
# Rule 1: async methods
# ---------------------------------------------------------------------------

OWN = """\
var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 3 != 0
        return None
    Some(g_n)

struct Acc
    n: i32

impl Acc
    pub async fn add(self: @&Acc, by: i32) -> i32
        let t: i32 = await tick()
        self.n += by
        self.n

    pub async fn get(self: @Acc) -> i32
        self.n

    pub async fn into_n(self: Acc) -> i32
        let t: i32 = await tick()
        self.n

    pub async fn make(n: i32) -> Acc
        let t: i32 = await tick()
        Acc { n: n }

    pub async fn maybe(self: @&Acc) -> Option<i32>
        let t: i32 = await tick()
        if self.n > 100
            return None
        Some(self.n)

    # A plain method, so a poll source: Pending until `n` is even.
    pub fn ready(self: @&Acc) -> Option<i32>
        self.n += 1
        if self.n % 2 != 0
            return None
        Some(self.n)

fn mk(n: i32) -> Acc
    Acc { n: n }

fn take(x: i32) -> i32
    x

"""

_PATHS = """\
struct Outer
    acc: Acc

struct Deep
    outer: Outer

impl Outer
    pub async fn through(self: @&Outer, by: i32) -> i32
        await self.acc.add(by)

async fn deep(d: @&Deep) -> i32
    let a: i32 = await d.outer.acc.add(1)
    let b: i32 = await d.outer.through(2)
    a + b

pub fn main() -> i32
    var d: Deep = Deep { outer: Outer { acc: Acc { n: 0 } } }
    let in_place: i32 = await d.outer.acc.add(0)
    (await deep(@&d)) - 4 + in_place
"""

# name -> (program after OWN, exit code)
METHOD_RUNS = {
    # A value local as the receiver, driven in place.
    "recv_value_local": ("pub fn main() -> i32\n    var a: Acc = Acc { n: 1 }\n"
                         "    let v: i32 = await a.add(2)\n    let w: i32 = await a.get()\n"
                         "    v + w - 6\n", 0),
    "recv_ref_param": ("async fn go(a: @&Acc) -> i32\n    let v: i32 = await a.add(2)\n"
                       "    v + (await a.get())\n\n"
                       "pub fn main() -> i32\n    var a: Acc = Acc { n: 1 }\n    (await go(@&a)) - 6\n", 0),
    # A reference local, which the future holds across the await.
    "recv_ref_local": ("async fn go() -> i32\n    var a: Acc = Acc { n: 1 }\n    let r: @&Acc = @&a\n"
                       "    let v: i32 = await r.add(2)\n    v + r.n\n\n"
                       "pub fn main() -> i32\n    (await go()) - 6\n", 0),
    # `self.acc`, `d.outer.acc` and a method reached through a path.
    "recv_field_paths": (_PATHS, 0),
    # A by-value receiver is copied into the future, as a by-value parameter is.
    "recv_by_value": ("async fn go(a: Acc) -> i32\n    await a.into_n()\n\n"
                      "pub fn main() -> i32\n    let a: Acc = Acc { n: 5 }\n"
                      "    (await a.into_n()) + (await go(a)) - 10\n", 0),
    # No receiver: `await Type.f(..)`.
    "no_receiver": ("async fn go() -> i32\n    let a: Acc = await Acc.make(4)\n    a.n\n\n"
                    "pub fn main() -> i32\n    let b: Acc = await Acc.make(3)\n"
                    "    (await go()) + b.n - 7\n", 0),
    # A plain method returning `Option<T>` is still a poll source: the await is its T.
    "plain_method_is_a_poll_source": ("async fn go(a: @&Acc) -> i32\n    let v: i32 = await a.ready()\n"
                                      "    v\n\n"
                                      "pub fn main() -> i32\n    var a: Acc = Acc { n: 2 }\n"
                                      "    (await go(@&a)) - 4\n", 0),
    # An async method returning `Option<T>` is awaited as a future: the await is the Option.
    "async_method_returning_option": ("async fn go(a: @&Acc) -> i32\n    match await a.maybe()\n"
                                      "        Some(v) => v\n        None => 0 - 1\n\n"
                                      "pub fn main() -> i32\n    var a: Acc = Acc { n: 9 }\n"
                                      "    let got: Option<i32> = await a.maybe()\n"
                                      "    (await go(@&a)) - 9 + (got.unwrap_or(0) - 9)\n", 0),
    # A method's future kept in an async fn's own future, across an await.
    "kept_future_in_async_fn": ("async fn go(a: @&Acc) -> i32\n    var p = a.add(3)\n"
                                "    let t: i32 = await tick()\n    let v: i32 = await p\n    v\n\n"
                                "pub fn main() -> i32\n    var a: Acc = Acc { n: 1 }\n"
                                "    (await go(@&a)) - 4\n", 0),
    # The receiver is a call's result, whose type its declaration tells.
    "recv_call_result": ("pub fn main() -> i32\n    (await mk(6).into_n()) - 6\n", 0),
}


@pytest.mark.integration
def test_async_method_row(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        program, want = METHOD_RUNS[name]
        assert _exit_code(tmp_path, name, OWN + program) == want

    _check_each(tmp_path, METHOD_RUNS, check)


_MAIN_A = "pub fn main() -> i32\n    var a: Acc = Acc { n: 1 }\n"
_BARE = ("calling async fn `add` without `await` builds its future and drops it; "
         "its body never runs: write `await {recv}.add(...)`")

# name -> (program after OWN, the message, the text of the line it is at, its column)
METHOD_REFUSALS = {
    "bare_statement": (_MAIN_A + "    a.add(2)\n    0\n", _BARE.format(recv="a"), "    a.add(2)", 5),
    "bare_statement_in_a_method": (
        "impl Acc\n    pub fn poke(self: @&Acc)\n        self.add(1)\n\n" + _MAIN_A + "    0\n",
        _BARE.format(recv="self"), "        self.add(1)", 9),
    "bare_statement_through_a_path": (
        "struct Outer\n    acc: Acc\n\npub fn main() -> i32\n"
        "    var o: Outer = Outer { acc: Acc { n: 1 } }\n    o.acc.add(2)\n    0\n",
        _BARE.format(recv="o.acc"), "    o.acc.add(2)", 5),
    "bare_no_receiver": (
        "pub fn main() -> i32\n    Acc.make(2)\n    0\n",
        "calling async fn `make` without `await` builds its future and drops it; "
        "its body never runs: write `await Acc.make(...)`", "    Acc.make(2)", 5),
    "typed_let": (
        _MAIN_A + "    let v: i32 = a.add(2)\n    v\n",
        "`v` is declared `i32` but `a.add(...)` is an async fn call, which without `await` "
        "is its future: write `await a.add(...)`", "    let v: i32 = a.add(2)", 5),
    # Where the receiver's type is not told, the await is refused, never read as a poll source.
    "untyped_receiver": (
        "pub fn main() -> i32\n    var accs: [2]Acc\n    accs[0] = Acc { n: 1 }\n"
        "    let v: i32 = await accs[0].add(2)\n    v\n",
        "`await` of `.add(..)`: the receiver's type is not known here; bind the receiver to a typed "
        "local (`let r: T = ..`) and write `await r.add(..)`", "    let v: i32 = await accs[0].add(2)", 18),
    # A sync fn can't suspend, so a poll source can't be awaited in it: a method's neither.
    "poll_source_method_in_sync_fn": (
        _MAIN_A + "    let v: i32 = await a.ready()\n    v\n",
        "`await` of a poll source outside an async fn", "    let v: i32 = await a.ready()", 18),
}


@pytest.mark.integration
def test_async_method_refusal(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        row, message, line_text, col = METHOD_REFUSALS[name]
        program = OWN + row
        _refused(tmp_path, program, message, (_line_of(program, line_text), col))

    _check_each(tmp_path, METHOD_REFUSALS, check)


# A value use of a method's future is refused as a value use of an async fn's is:
# name -> (the method form, the async fn form).
VALUE_USES = {
    "argument": ("    take(a.add(2))\n", "    take(free(2))\n"),
    "operand": ("    a.add(2) + 1\n", "    free(2) + 1\n"),
    "returned": ("    return a.add(2)\n", "    return free(2)\n"),
}


@pytest.mark.integration
def test_method_future_value_use_refused_as_an_async_fns(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        method_form, fn_form = VALUE_USES[name]
        free = "async fn free(by: i32) -> i32\n    by\n\n"
        said = []
        for form, fut in ((method_form, "Acc_add$Future"), (fn_form, "free$Future")):
            res = _compile("ritz1_bootstrap", tmp_path, OWN + free + _MAIN_A + form)
            assert res.returncode != 0, (form, res.stdout, res.stderr)
            errors = [ln.split(": error: ", 1)[1] for ln in res.stderr.splitlines() if ": error: " in ln]
            assert errors, res.stderr
            said.append([e.replace(fut, "<future>") for e in errors])
        assert said[0] == said[1]

    _check_each(tmp_path, VALUE_USES, check)


@pytest.mark.integration
def test_generated_names_are_on_the_flattened_fn_name(ritz1_bin, tmp_path):
    """Rule 8: `Acc_add$Future` and `Acc_add$poll`, and an instance's on its own name."""
    program = OWN + ("async fn pass<T>(x: T) -> T\n    let t: i32 = await tick()\n    x\n\n"
                     + _MAIN_A + "    let v: i32 = await a.add(2)\n    (await pass<i32>(v)) - 3\n")
    exe, ll = _build(tmp_path, "names", program)
    ir = ll.read_text()
    assert re.search(r'^%"?Acc_add\$Future"? = type', ir, re.M), ir[:2000]
    assert re.search(r'^define .*@"?Acc_add(__[0-9a-f]{16})?\$poll"?\(', ir, re.M)
    assert re.search(r'^%"?pass\$i32\$Future"? = type', ir, re.M)
    assert re.search(r'^define .*@"?pass\$i32\$poll(__[0-9a-f]{16})?"?\(', ir, re.M)
    assert subprocess.run([str(exe)], check=False).returncode == 0


# ---------------------------------------------------------------------------
# Rule 2: async trait methods.  Rule 3: generic async fns and impls.
# ---------------------------------------------------------------------------

STEP = """\
trait Step
    async fn step(self: @&Self, by: i32) -> i32
    fn at(self: @Self) -> i32

struct Up
    n: i32

struct Down
    n: i32

impl Step for Up
    async fn step(self: @&Up, by: i32) -> i32
        let t: i32 = await tick()
        self.n += by
        self.n

    fn at(self: @Up) -> i32
        self.n

impl Step for Down
    async fn step(self: @&Down, by: i32) -> i32
        self.n -= by
        self.n

    fn at(self: @Down) -> i32
        self.n

async fn twice<S: Step>(s: @&S, by: i32) -> i32
    let a: i32 = await s.step(by)
    let b: i32 = await s.step(by)
    a + b + s.at()

"""

_CELL = """\
struct Cell<T>
    v: T

impl<T> Cell<T>
    pub async fn swap(self: @&Cell<T>, v: T) -> T
        let t: i32 = await tick()
        let old: T = self.v
        self.v = v
        old

async fn both(a: @&Cell<i32>, b: @&Cell<i64>) -> i32
    let x: i32 = await a.swap(2)
    let y: i64 = await b.swap(20)
    x + (y as i32)

pub fn main() -> i32
    var a: Cell<i32> = Cell { v: 1 }
    var b: Cell<i64> = Cell { v: 10 }
    let got: i32 = await both(@&a, @&b)
    let z: i32 = await a.swap(3)
    got + z + a.v + (b.v as i32) - 36
"""

_PASS = """\
struct Pair
    a: i32
    b: i32

async fn pass<T>(x: T) -> T
    let t: i32 = await tick()
    x

async fn sum() -> i32
    let i: i32 = await pass<i32>(4)
    let p: Pair = await pass(Pair { a: 1, b: 2 })
    i + p.a + p.b

pub fn main() -> i32
    let l: i64 = await pass<i64>(9)
    (await sum()) + (l as i32) - 16
"""

# An instance awaits another instance of the same generic fn, through an
# implementer: `spin<A>` -> `A.turn` -> `spin<B>` -> `B.turn` is no cycle.
_SPIN = """\
trait Turn
    async fn turn(self: @&Self) -> i32

struct B
    n: i32

struct A
    b: B

async fn spin<T: Turn>(t: @&T) -> i32
    await t.turn()

impl Turn for A
    async fn turn(self: @&A) -> i32
        await spin<B>(@&self.b)

impl Turn for B
    async fn turn(self: @&B) -> i32
        let t: i32 = await tick()
        self.n

pub fn main() -> i32
    var a: A = A { b: B { n: 7 } }
    (await spin<A>(@&a)) - 7
"""

GENERIC_RUNS = {
    # One generic async fn, two implementers of an async trait method: the type
    # argument inferred and explicit, the trait's plain method beside its async one.
    "trait_static_dispatch": (OWN + STEP + "pub fn main() -> i32\n    var u: Up = Up { n: 0 }\n"
                              "    var d: Down = Down { n: 0 }\n    let x: i32 = await twice(@&u, 2)\n"
                              "    let y: i32 = await twice<Down>(@&d, 2)\n    x + y\n", 0),
    "generic_impl_two_instances": (OWN + _CELL, 0),
    "generic_fn_by_value": (OWN + _PASS, 0),
    "cycle_judged_per_instance": (OWN + _SPIN, 0),
}


@pytest.mark.integration
def test_generic_async_row(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        program, want = GENERIC_RUNS[name]
        assert _exit_code(tmp_path, name, program) == want

    _check_each(tmp_path, GENERIC_RUNS, check)


_MIXED = ("trait Mixed\n    async fn one(self: @Self) -> i32\n    fn two(self: @Self) -> i32\n\n"
          "struct M\n    n: i32\n\n")

GENERIC_REFUSALS = {
    # A generic body nothing instantiates is checked knowing `step` is async.
    "bare_call_in_uninstantiated_generic": (
        OWN + STEP + "fn poke<S: Step>(s: @&S)\n    s.step(1)\n\npub fn main() -> i32\n    0\n",
        "calling async fn `step` without `await` builds its future and drops it; "
        "its body never runs: write `await s.step(...)`", "    s.step(1)", 5),
    "impl_drops_async": (
        OWN + _MIXED + "impl Mixed for M\n    fn one(self: @M) -> i32\n        self.n\n\n"
        "    fn two(self: @M) -> i32\n        self.n\n\npub fn main() -> i32\n    0\n",
        "`one` is an `async fn` in trait `Mixed`, so `M`'s must be too", "    fn one(self: @M) -> i32", 5),
    "impl_adds_async": (
        OWN + _MIXED + "impl Mixed for M\n    async fn one(self: @M) -> i32\n        self.n\n\n"
        "    pub async fn two(self: @M) -> i32\n        self.n\n\npub fn main() -> i32\n    0\n",
        "`two` is not an `async fn` in trait `Mixed`, so `M`'s can't be",
        "    pub async fn two(self: @M) -> i32", 5),
    # A cycle through a generic's instance.
    "cycle_through_an_instance": (
        OWN + STEP + "struct Loop\n    n: i32\n\nimpl Step for Loop\n"
        "    async fn step(self: @&Loop, by: i32) -> i32\n        await twice(self, by)\n\n"
        "    fn at(self: @Loop) -> i32\n        self.n\n\n"
        "pub fn main() -> i32\n    var l: Loop = Loop { n: 0 }\n    await twice(@&l, 1)\n",
        "awaits itself through", None, None),
}


@pytest.mark.integration
def test_generic_async_refusal(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        program, message, line_text, col = GENERIC_REFUSALS[name]
        at = None if line_text is None else (_line_of(program, line_text), col)
        _refused(tmp_path, program, message, at)

    _check_each(tmp_path, GENERIC_REFUSALS, check)


# ---------------------------------------------------------------------------
# Rule 4: array, reference and fn-typed locals across an await
# ---------------------------------------------------------------------------

_HELD = """\
struct P
    x: i32

fn dbl(x: i32) -> i32
    x * 2

async fn apply(op: fn(i32) -> i32, x: i32) -> i32
    let t: i32 = await tick()
    op(x)

async fn f(grid: @&[4]i32) -> i32
    var ps: [3]P
    ps[0] = P { x: 1 }
    ps[2] = P { x: 5 }
    let first: @P = @ps[0]
    var rows: [2][2]i32
    rows[1][0] = 7
    let seven: @i32 = @rows[1][0]
    let t: i32 = await tick()
    grid[1] = 3
    let r: i32 = await apply(dbl, first.x + ps[2].x)
    r + *seven + grid[1]

pub fn main() -> i32
    var grid: [4]i32
    (await f(@&grid)) - 22 + grid[1] - 3
"""


@pytest.mark.integration
def test_array_reference_and_fn_locals_live_across_an_await(ritz1_bin, tmp_path):
    assert _exit_code(tmp_path, "held_kinds", OWN + _HELD) == 0


# ---------------------------------------------------------------------------
# Rule 4b: every type an ordinary fn's local, param, result or arm binding
# holds, a future holds too
# ---------------------------------------------------------------------------
#
# Each row's `go()` answers `value` and leaves `log` in g_log, as the same
# text with no awaits (`_sync_twin`) does.

_P = "struct P\n    x: i32\n\nfn dbl(x: i32) -> i32\n    x * 2\n\n"

# name -> (the scenario, what `go()` answers, the log)
HELD_ROWS = {
    # A result the future keeps in `__result`, with an await before it and with none.
    "result_array": (
        "async fn three(n: i32) -> [3]i32\n    let t: i32 = await tick()\n    [n, n + t, n + 2]\n\n"
        "async fn go() -> i32\n    let xs: [3]i32 = await three(1)\n    xs[0] + xs[1] + xs[2]\n", 8, 0),
    "result_array_of_structs": (
        "async fn two(n: i32) -> [2]P\n    let t: i32 = await tick()\n    [P { x: n }, P { x: t }]\n\n"
        "async fn go() -> i32\n    let ps: [2]P = await two(4)\n    ps[0].x + ps[1].x\n", 7, 0),
    "result_reference": (
        "async fn pick(a: @P, b: @P) -> @P\n    let t: i32 = await tick()\n    if t > 0 then b else a\n\n"
        "async fn go() -> i32\n    let a: P = P { x: 1 }\n    let b: P = P { x: 6 }\n"
        "    let r: @P = await pick(@a, @b)\n    r.x\n", 6, 0),
    "result_reference_no_await": (
        "async fn pick(a: @P) -> @P\n    a\n\n"
        "async fn go() -> i32\n    let a: P = P { x: 5 }\n    let t: i32 = await tick()\n"
        "    let r: @P = await pick(@a)\n    r.x + t\n", 8, 0),
    "result_mut_reference_to_a_scalar": (
        "async fn cell(n: @&i32) -> @&i32\n    let t: i32 = await tick()\n    n\n\n"
        "async fn go() -> i32\n    var n: i32 = 1\n    let r: @&i32 = await cell(@&n)\n    *r = 4\n    n\n", 4, 0),
    "result_fn": (
        "async fn choose() -> fn(i32) -> i32\n    let t: i32 = await tick()\n    dbl\n\n"
        "async fn go() -> i32\n    let f: fn(i32) -> i32 = await choose()\n    f(3)\n", 6, 0),
    "result_pointer_to_an_array": (
        "async fn at(xs: *[3]i32) -> *[3]i32\n    let t: i32 = await tick()\n    xs\n\n"
        "async fn go() -> i32\n    var xs: [3]i32 = [1, 2, 3]\n    let p: *[3]i32 = await at(@&xs)\n"
        "    p[2] = 5\n    xs[0] + xs[2]\n", 6, 0),
    "result_pointer_to_a_pointer": (
        "async fn at(pp: **i32) -> **i32\n    let t: i32 = await tick()\n    pp\n\n"
        "async fn go() -> i32\n    var x: i32 = 3\n    var p: *i32 = @&x\n    let pp: **i32 = await at(@&p)\n"
        "    **pp + 1\n", 4, 0),
    # A reference to a pointer, as a param and as a local.
    "param_reference_to_a_pointer": (
        "async fn read(r: @&*i32) -> i32\n    let t: i32 = await tick()\n    **r + t\n\n"
        "async fn go() -> i32\n    var x: i32 = 4\n    var p: *i32 = @&x\n    await read(@&p)\n", 7, 0),
    "param_reference_to_a_pointer_no_await": (
        "async fn read(r: @*i32) -> i32\n    **r\n\n"
        "async fn go() -> i32\n    var x: i32 = 4\n    var p: *i32 = @&x\n"
        "    let t: i32 = await tick()\n    await read(@p) + t\n", 7, 0),
    "param_reference_to_a_struct_pointer": (
        "async fn read(r: @*P) -> i32\n    let t: i32 = await tick()\n    (*r).x + t\n\n"
        "async fn go() -> i32\n    var a: P = P { x: 2 }\n    var p: *P = @&a\n    await read(@p)\n", 5, 0),
    "local_reference_to_a_pointer": (
        "async fn go() -> i32\n    var x: i32 = 4\n    var p: *i32 = @&x\n    let r: @*i32 = @p\n"
        "    let t: i32 = await tick()\n    **r + t\n", 7, 0),
    "local_pointer_to_an_array": (
        "async fn go() -> i32\n    var xs: [3]i32 = [1, 2, 3]\n    let p: *[3]i32 = @&xs\n"
        "    let t: i32 = await tick()\n    p[1] = t\n    p[0] + xs[1] + p[2]\n", 7, 0),
    # A reference to a fn and to a pointer to a pointer: a local, a param, a result.
    "local_reference_to_a_fn": (
        "async fn go() -> i32\n    let f: fn(i32) -> i32 = dbl\n    let r: @fn(i32) -> i32 = @f\n"
        "    let t: i32 = await tick()\n    (*r)(t)\n", 6, 0),
    "param_reference_to_a_fn": (
        "async fn call(r: @fn(i32) -> i32) -> i32\n    let t: i32 = await tick()\n    (*r)(t)\n\n"
        "async fn go() -> i32\n    let f: fn(i32) -> i32 = dbl\n    await call(@f)\n", 6, 0),
    "result_reference_to_a_fn": (
        "async fn keep(r: @fn(i32) -> i32) -> @fn(i32) -> i32\n    let t: i32 = await tick()\n    r\n\n"
        "async fn go() -> i32\n    let f: fn(i32) -> i32 = dbl\n    let r: @fn(i32) -> i32 = await keep(@f)\n"
        "    (*r)(2)\n", 4, 0),
    "param_reference_to_a_pointer_to_a_pointer": (
        "async fn read(r: @&**i32) -> i32\n    let t: i32 = await tick()\n    ***r = ***r + t\n    ***r\n\n"
        "async fn go() -> i32\n    var x: i32 = 3\n    var p: *i32 = @&x\n    var pp: **i32 = @&p\n"
        "    let got: i32 = await read(@&pp)\n    got + x\n", 12, 0),
    "param_reference_to_a_struct_pointer_pointer": (
        "async fn read(r: @**P) -> i32\n    let t: i32 = await tick()\n    (**r).x + t\n\n"
        "async fn go() -> i32\n    var a: P = P { x: 2 }\n    var p: *P = @&a\n    var pp: **P = @&p\n"
        "    await read(@pp)\n", 5, 0),
    "generic_result_pointer_to_a_pointer": (
        "async fn at<T>(pp: **T) -> **T\n    let t: i32 = await tick()\n    pp\n\n"
        "async fn go() -> i32\n    var a: P = P { x: 2 }\n    var p: *P = @&a\n"
        "    let pp: **P = await at<P>(@&p)\n    (**pp).x + 1\n", 3, 0),
    "generic_result_pointer_to_a_pointer_at_a_pointer": (
        "async fn at<T>(pp: **T) -> **T\n    let t: i32 = await tick()\n    pp\n\n"
        "async fn go() -> i32\n    var x: i32 = 3\n    var p: *i32 = @&x\n    var pp: **i32 = @&p\n"
        "    let q: ***i32 = await at<*i32>(@&pp)\n    ***q = 5\n"
        "    var a: P = P { x: 4 }\n    var ap: *P = @&a\n    var app: **P = @&ap\n"
        "    let aq: ***P = await at<*P>(@&app)\n    ***q + x + (***aq).x\n", 14, 0),
    # A reference to a pointer to an array: a local, a param written through, a result.
    "local_reference_to_a_pointer_to_an_array": (
        "async fn go() -> i32\n    var xs: [3]i32 = [1, 2, 3]\n    var p: *[3]i32 = @&xs\n    let r: @*[3]i32 = @p\n"
        "    let t: i32 = await tick()\n    (*r)[2] + t\n", 6, 0),
    "param_reference_to_a_pointer_to_an_array": (
        "async fn bump(r: @&*[3]i32) -> i32\n    let t: i32 = await tick()\n    (*r)[1] = t\n    (*r)[0] + t\n\n"
        "async fn go() -> i32\n    var xs: [3]i32 = [1, 2, 3]\n    var p: *[3]i32 = @&xs\n"
        "    let got: i32 = await bump(@&p)\n    got + xs[1]\n", 7, 0),
    "result_reference_to_a_pointer_to_an_array": (
        "async fn keep(r: @&*[3]i32) -> @&*[3]i32\n    let t: i32 = await tick()\n    r\n\n"
        "async fn go() -> i32\n    var xs: [3]i32 = [1, 2, 3]\n    var p: *[3]i32 = @&xs\n"
        "    let r: @&*[3]i32 = await keep(@&p)\n    (*r)[2]\n", 3, 0),
    # ... and to a pointer to a pointer to an array, or to a pointer to an N-D array.
    "local_reference_to_a_pointer_to_a_pointer_to_an_array": (
        "async fn go() -> i32\n    var xs: [3]i32 = [1, 2, 3]\n    var p: *[3]i32 = @&xs\n    var pp: **[3]i32 = @&p\n"
        "    let r: @&**[3]i32 = @&pp\n    let t: i32 = await tick()\n    (***r)[2] + t\n", 6, 0),
    "param_reference_to_a_pointer_to_a_pointer_to_an_array": (
        "async fn bump(r: @&**[3]i32) -> i32\n    let t: i32 = await tick()\n    (***r)[1] = t\n    (***r)[0] + t\n\n"
        "async fn go() -> i32\n    var xs: [3]i32 = [1, 2, 3]\n    var p: *[3]i32 = @&xs\n    var pp: **[3]i32 = @&p\n"
        "    let got: i32 = await bump(@&pp)\n    got + xs[1]\n", 7, 0),
    "result_reference_to_a_pointer_to_a_pointer_to_an_array": (
        "async fn keep(r: @&**[3]i32) -> @&**[3]i32\n    let t: i32 = await tick()\n    r\n\n"
        "async fn go() -> i32\n    var xs: [3]i32 = [1, 2, 3]\n    var p: *[3]i32 = @&xs\n    var pp: **[3]i32 = @&p\n"
        "    let r: @&**[3]i32 = await keep(@&pp)\n    (***r)[2]\n", 3, 0),
    "references_to_a_pointer_to_a_pointer_to_an_nd_array": (
        "enum Got\n    At(**[2][3]i32, i32)\n    Nothing\n\n"
        "async fn keep(r: @&**[2][3]i32) -> @&**[2][3]i32\n    let t: i32 = await tick()\n    (***r)[0][0] = t + 1\n    r\n\n"
        "async fn go() -> i32\n    var g: [2][3]i32 = [ [1, 2, 3], [4, 5, 6] ]\n    var p: *[2][3]i32 = @&g\n"
        "    var pp: **[2][3]i32 = @&p\n    let r: @&**[2][3]i32 = @&pp\n    let s = await keep(r)\n"
        "    (***r)[1][1] = 50\n    var h: Got = Got.At(@&p, 100)\n"
        "    match @&h\n        At(q, n) =>\n            let t: i32 = await tick()\n"
        "            (***q)[1][0] = (***s)[0][0]\n            g[1][0] + (***q)[1][1] + (***r)[1][2] + t + *n\n"
        "        Nothing => 0\n", 166, 0),
    "references_to_a_pointer_to_a_pointer_to_a_fn": (
        "enum Got\n    At(**fn(i32) -> i32, i32)\n    Nothing\n\n"
        "async fn keep(r: @&**fn(i32) -> i32) -> @&**fn(i32) -> i32\n    let t: i32 = await tick()\n    r\n\n"
        "async fn go() -> i32\n    var f: fn(i32) -> i32 = dbl\n    var p: *fn(i32) -> i32 = @&f\n"
        "    var pp: **fn(i32) -> i32 = @&p\n    let s = await keep(@&pp)\n    var h: Got = Got.At(@&p, 3)\n"
        "    match @&h\n        At(q, n) =>\n            let t: i32 = await tick()\n"
        "            (***q)(*n) + (***s)(10) + t\n        Nothing => 0\n", 32, 0),
    "local_reference_to_a_pointer_to_an_nd_array": (
        "async fn go() -> i32\n    var g: [2][3]i32 = [ [1, 2, 3], [4, 5, 6] ]\n    var p: *[2][3]i32 = @&g\n"
        "    let r: @*[2][3]i32 = @p\n    let t: i32 = await tick()\n    (*r)[1][2] + t\n", 9, 0),
    "local_array_of_pointers_to_nd_arrays": (
        "async fn go() -> i32\n    var g: [2][3]i32 = [ [1, 2, 3], [4, 5, 6] ]\n"
        "    let ps: [2]*[2][3]i32 = [@&g, @&g]\n    let t: i32 = await tick()\n"
        "    ps[1][0][1] = t\n    ps[0][1][2] + g[0][1]\n", 9, 0),
    "arm_binds_an_nd_array": (
        "enum Got\n    Grid([2][3]i32, i32)\n    Nothing\n\n"
        "async fn go() -> i32\n    let g: Got = Got.Grid([ [1, 2, 3], [4, 5, 6] ], 2)\n"
        "    match g\n        Grid(xs, n) =>\n            let t: i32 = await tick()\n            xs[1][2] + t + n\n"
        "        Nothing => 0\n", 11, 0),
    "mut_lending_arm_binds_an_nd_array": (
        "enum Got\n    Grid([2][3]i32, i32)\n    Nothing\n\n"
        "async fn go() -> i32\n    var g: Got = Got.Grid([ [1, 2, 3], [4, 5, 6] ], 2)\n"
        "    match @&g\n        Grid(xs, n) =>\n            let t: i32 = await tick()\n            (*xs)[1][2] + t + *n\n"
        "        Nothing => 0\n", 11, 0),
    "param_reference_to_a_pointer_to_an_nd_array": (
        "async fn bump(r: @&*[2][3]i32) -> i32\n    let t: i32 = await tick()\n    (*r)[0][1] = t\n    (*r)[1][0] + t\n\n"
        "async fn go() -> i32\n    var g: [2][3]i32 = [ [1, 2, 3], [4, 5, 6] ]\n    var p: *[2][3]i32 = @&g\n"
        "    let got: i32 = await bump(@&p)\n    got + g[0][1]\n", 10, 0),
    "result_reference_to_a_pointer_to_an_nd_array": (
        "async fn keep(r: @&*[2][3]i32) -> @&*[2][3]i32\n    let t: i32 = await tick()\n    r\n\n"
        "async fn go() -> i32\n    var g: [2][3]i32 = [ [1, 2, 3], [4, 5, 6] ]\n    var p: *[2][3]i32 = @&g\n"
        "    let r: @&*[2][3]i32 = await keep(@&p)\n    (*r)[1][2]\n", 6, 0),
    # The same results awaited in place, by an ordinary fn: its `$held` answers them.
    "result_reference_to_a_fn_in_place": (
        "async fn keep(r: @fn(i32) -> i32) -> @fn(i32) -> i32\n    let t: i32 = await tick()\n    r\n\n"
        "fn inner() -> i32\n    let f: fn(i32) -> i32 = dbl\n    let r: @fn(i32) -> i32 = await keep(@f)\n"
        "    (*r)(5)\n\nasync fn go() -> i32\n    inner()\n", 10, 0),
    "result_array_in_place": (
        "async fn three(n: i32) -> [3]i32\n    let t: i32 = await tick()\n    [n, n + t, n + 2]\n\n"
        "fn inner() -> i32\n    let xs: [3]i32 = await three(1)\n    xs[0] + xs[1] + xs[2]\n\n"
        "async fn go() -> i32\n    inner()\n", 8, 0),
    # What the arm of a split match binds out of a value it owns, or lends.
    "arm_binds_an_array": (
        "enum Got\n    Many([3]i32, Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    let g: Got = Got.Many([1, 2, 3], Loud { id: 4 })\n    match g\n"
        "        Many(xs, l) =>\n            let t: i32 = await tick()\n            note(8)\n"
        "            xs[0] + xs[2] + l.id - t\n        Nothing => 0\n", 5, 84),
    "arm_binds_a_fn": (
        "enum Got\n    Call(fn(i32) -> i32, Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    let g: Got = Got.Call(dbl, Loud { id: 2 })\n    match g\n"
        "        Call(f, l) =>\n            let t: i32 = await tick()\n            note(8)\n"
        "            f(l.id) + t\n        Nothing => 0\n", 7, 82),
    "arm_binds_a_pointer_to_a_pointer": (
        "enum Got\n    Deep(**i32, Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    var x: i32 = 3\n    var p: *i32 = @&x\n"
        "    let g: Got = Got.Deep(@&p, Loud { id: 1 })\n    match g\n"
        "        Deep(pp, l) =>\n            let t: i32 = await tick()\n            note(8)\n"
        "            **pp + l.id\n        Nothing => 0\n", 4, 81),
    "lending_arm_binds_an_array": (
        "enum Got\n    Many([3]i32, Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    let g: Got = Got.Many([1, 2, 3], Loud { id: 4 })\n    match @g\n"
        "        Many(xs, l) =>\n            let t: i32 = await tick()\n            note(8)\n"
        "            xs[1] + l.id\n        Nothing => 0\n", 6, 84),
    # `match @` binds a copy of an array, pointer or fn payload, taken as the arm starts (§8.2).
    "lending_arm_binds_a_pointer_a_fn_and_a_pointer_to_a_pointer": (
        "enum Got\n    At(*i32, fn(i32) -> i32, **i32, Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    var x: i32 = 3\n    var p: *i32 = @&x\n"
        "    let g: Got = Got.At(@&x, dbl, @&p, Loud { id: 2 })\n    match @g\n"
        "        At(q, f, pp, l) =>\n            let t: i32 = await tick()\n            note(8)\n"
        "            *q + f(l.id) + **pp\n        Nothing => 0\n", 10, 82),
    # `match @&` lends a pointer payload as an `@&*U` and an array one as an
    # `@&[N]T` into the place: a write through one after the await reaches it.
    "mut_lending_arm_binds_pointers": (
        "enum Got\n    At(*i32, *P, Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    var x: i32 = 3\n    var a: P = P { x: 1 }\n"
        "    var g: Got = Got.At(@&x, @&a, Loud { id: 2 })\n    match @&g\n"
        "        At(p, q, l) =>\n            let t: i32 = await tick()\n            note(8)\n"
        "            **p = **p + 1\n            (**q).x += l.id\n        Nothing => pass\n"
        "    x + a.x\n", 7, 82),
    "mut_lending_arm_binds_an_array": (
        "enum Got\n    Many([3]i32, Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    var g: Got = Got.Many([1, 2, 3], Loud { id: 4 })\n    match @&g\n"
        "        Many(xs, l) =>\n            let t: i32 = await tick()\n            note(8)\n"
        "            xs[1] = xs[0] + l.id\n        Nothing => pass\n"
        "    match @g\n        Many(ys, _) => ys[1] + ys[2]\n        Nothing => 0\n", 8, 84),
    # ... a pointer to an array as an `@&*[N]T`: `**q` writes the array, `*q` the payload.
    "mut_lending_arm_binds_a_pointer_to_an_array": (
        "enum Got\n    At(*[3]i32, Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    var xs: [3]i32 = [1, 2, 3]\n    var ys: [3]i32 = [7, 8, 9]\n"
        "    var g: Got = Got.At(@&xs, Loud { id: 2 })\n    match @&g\n"
        "        At(q, l) =>\n            let t: i32 = await tick()\n            note(8)\n"
        "            (**q)[0] = l.id + t\n            *q = @&ys\n        Nothing => pass\n"
        "    match @&g\n        At(r, _) => xs[0] + (**r)[2]\n        Nothing => 0\n", 14, 82),
    # ... a fn payload as an `@&fn(..)`, a `**U` one as an `@&**U`.
    "mut_lending_arm_binds_a_fn": (
        "enum Got\n    Call(fn(i32) -> i32, Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    var g: Got = Got.Call(dbl, Loud { id: 2 })\n    match @&g\n"
        "        Call(f, l) =>\n            let t: i32 = await tick()\n            note(8)\n"
        "            (*f)(l.id) + t\n        Nothing => 0\n", 7, 82),
    # ... a `**[N]T` payload as an `@&**[N]T`, a `*[N][M]T` one as an
    # `@&*[N][M]T`, a `[N]fn(..)` one as an `@&[N]fn(..)`.
    "mut_lending_arm_binds_a_pointer_to_a_pointer_to_an_array": (
        "enum Got\n    At(**[3]i32, i32)\n    Nothing\n\n"
        "async fn go() -> i32\n    var xs: [3]i32 = [1, 2, 3]\n    var p: *[3]i32 = @&xs\n    var g: Got = Got.At(@&p, 2)\n"
        "    match @&g\n        At(q, n) =>\n            let t: i32 = await tick()\n            (***q)[1] + t + *n\n"
        "        Nothing => 0\n", 7, 0),
    "mut_lending_arm_binds_a_pointer_to_an_nd_array": (
        "enum Got\n    At(*[2][3]i32, i32)\n    Nothing\n\n"
        "async fn go() -> i32\n    var g: [2][3]i32 = [ [1, 2, 3], [4, 5, 6] ]\n    var gg: Got = Got.At(@&g, 2)\n"
        "    match @&gg\n        At(q, n) =>\n            let t: i32 = await tick()\n            (**q)[1][2] + t + *n\n"
        "        Nothing => 0\n", 11, 0),
    "mut_lending_arm_binds_an_array_of_fns": (
        "enum Got\n    Fs([2]fn(i32) -> i32, i32)\n    Nothing\n\n"
        "async fn go() -> i32\n    var g: Got = Got.Fs([dbl, dbl], 2)\n"
        "    match @&g\n        Fs(fs, n) =>\n            let t: i32 = await tick()\n            (*fs)[1](*n) + t\n"
        "        Nothing => 0\n", 7, 0),
    "mut_lending_arm_binds_a_pointer_to_a_pointer": (
        "enum Got\n    Deep(**i32, Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    var x: i32 = 3\n    var p: *i32 = @&x\n"
        "    var g: Got = Got.Deep(@&p, Loud { id: 1 })\n    match @&g\n"
        "        Deep(pp, l) =>\n            let t: i32 = await tick()\n            note(8)\n"
        "            ***pp = ***pp + l.id + t\n        Nothing => pass\n    x\n", 7, 81),
}


@pytest.mark.integration
def test_future_holds_every_type_the_same_code_without_awaits_does(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        scenario, value, log = HELD_ROWS[name]
        program = _drop_program(_P + scenario, f"    if await go() != {value}\n        return 2\n", log)
        assert _exit_code(tmp_path, name + "_twin", _sync_twin(program)) == 0, "the stated value or log is wrong"
        assert _exit_code(tmp_path, name, program) == 0

    _check_each(tmp_path, HELD_ROWS, check)


# ---------------------------------------------------------------------------
# Rule 6: imports
# ---------------------------------------------------------------------------

LIB = """\
import ritzlib.option { Option }

var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 3 != 0
        return None
    Some(g_n)

pub trait Step
    async fn step(self: @&Self, by: i32) -> i32

pub struct Up
    n: i32

pub fn up(n: i32) -> Up
    Up { n: n }

impl Step for Up
    async fn step(self: @&Up, by: i32) -> i32
        let t: i32 = await tick()
        self.n += by
        self.n

impl Up
    pub async fn reset(self: @&Up) -> i32
        let was: i32 = self.n
        let t: i32 = await tick()
        self.n = 0
        was

pub struct Cell<T>
    v: T

impl<T> Cell<T>
    pub async fn swap(self: @&Cell<T>, v: T) -> T
        let t: i32 = await tick()
        let old: T = self.v
        self.v = v
        old

pub async fn twice<S: Step>(s: @&S, by: i32) -> i32
    let a: i32 = await s.step(by)
    let b: i32 = await s.step(by)
    a + b
"""

LIB_MAIN = """\
import ritzlib.option { Option }
import lib { Step, Up, up, Cell, twice }

struct Mine
    n: i32

impl Step for Mine
    async fn step(self: @&Mine, by: i32) -> i32
        self.n += by * 10
        self.n

async fn run() -> i32
    var u: Up = up(1)
    let a: i32 = await twice(@&u, 2)
    let was: i32 = await u.reset()
    var m: Mine = Mine { n: 0 }
    let b: i32 = await twice(@&m, 1)
    var c: Cell<i32> = Cell { v: 4 }
    let old: i32 = await c.swap(9)
    a + was + b + old + c.v

pub fn main() -> i32
    var u: Up = up(0)
    let direct: i32 = await u.step(3)
    (await run()) + direct - 59
"""


@pytest.mark.integration
def test_imported_async_method_trait_and_generic(ritz1_bin, tmp_path):
    """An imported async method, async trait and generic async fn (and impl)
    behave as local ones: a = 3 + 5, was = 5, b = 10 + 20, old = 4, c.v = 9,
    direct = 3.  Then the imported method's future grows, and a build from the
    warm cache lays the importer's copy out again."""
    pkg = _pkg(tmp_path, "imp_async_methods", {"main.ritz": LIB_MAIN, "lib.ritz": LIB})
    cache = tmp_path / "cache"
    assert _pkg_run(pkg, cache) == (0, "")
    assert _pkg_run(pkg, cache) == (0, "")
    grown = LIB.replace("        let was: i32 = self.n\n",
                        "        let was: i32 = self.n\n        var pad: [64]i32 = [0; 64]\n        pad[63] = was\n")
    grown = grown.replace("        self.n = 0\n        was\n", "        self.n = 0\n        pad[63]\n")
    assert grown != LIB
    (pkg / "lib.ritz").write_text(grown)
    assert _pkg_run(pkg, cache) == (0, "")


I01_IN_PLACE_IMPORT = r"""# i01: an ordinary fn awaits an imported async fn in place. It imports what
# it names (`pause`, `duration_ms`) and nothing else: the callee's parameter
# type `Duration` is the callee's to know, as it is for any other call.
# Today ritz1 refuses it: "`Duration` is undefined: `ritzlib.time` declares
# it; add it to the file's `import ritzlib.time { … }`". ritz0 accepts it.
# Expect: builds on all three compilers, exits 0.
import ritzlib.async.runtime { pause }
import ritzlib.time { duration_ms }

fn rest()
    await pause(duration_ms(1))

fn main() -> i32
    rest()
    0
"""


@pytest.mark.integration
def test_acceptance_i01_in_place_import(ritz1_bin, tmp_path):
    """The row as written.  It awaits ritzlib.async.runtime's `pause`, which a
    tree without that fn cannot build; `test_in_place_await_names_no_type_of_
    the_callee` below is the same row over a module of its own."""
    if "async fn pause(" not in (RITZ_ROOT / "ritzlib" / "async" / "runtime.ritz").read_text():
        pytest.skip("ritzlib.async.runtime declares no `pause` in this tree")
    pkg = _pkg(tmp_path, "i01", {"main.ritz": I01_IN_PLACE_IMPORT})
    assert _pkg_run(pkg) == (0, "")


GAP = """\
import ritzlib.option { Option }

var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(g_n)

pub struct Wait
    ms: i64

pub fn wait_ms(n: i64) -> Wait
    Wait { ms: n }

pub async fn pause(w: Wait)
    let t: i32 = await tick()

pub async fn paused(w: Wait) -> i64
    let t: i32 = await tick()
    w.ms

pub struct Timer
    total: i64

pub fn timer() -> Timer
    Timer { total: 0 }

impl Timer
    pub async fn pause(self: @&Timer, w: Wait) -> i64
        let t: i32 = await tick()
        self.total += w.ms
        self.total

pub struct Holder
    t: Timer

pub fn holder() -> Holder
    Holder { t: Timer { total: 0 } }
"""

GAP_MAIN = """\
import gap { pause, paused, wait_ms, timer, Holder, holder }

fn rest() -> i64
    await pause(wait_ms(1))
    var t = timer()
    let a: i64 = await t.pause(wait_ms(2))
    let b: i64 = await paused(wait_ms(4))
    var h: Holder = holder()
    let c: i64 = await h.t.pause(wait_ms(8))
    var p = h.t.pause(wait_ms(16))
    let d: i64 = await p
    a + b + c + d

async fn run() -> i64
    await pause(wait_ms(1))
    var h: Holder = holder()
    let c: i64 = await h.t.pause(wait_ms(8))
    var p = h.t.pause(wait_ms(16))
    let d: i64 = await p
    let b: i64 = await paused(wait_ms(4))
    b + c + d

fn main() -> i32
    let r: i64 = await run()
    (rest() - 38 + r - 36) as i32
"""


@pytest.mark.integration
def test_in_place_await_names_no_type_of_the_callee(ritz1_bin, tmp_path):
    """A file imports the fns it names and nothing else: awaiting them, in an
    ordinary fn or an async one, needs no import of a parameter's type
    (`Wait`), nor of a receiver's (`Timer`, reached through `timer()` and
    through `Holder`'s field).  rest: 2 + 4 + 8 + (8 + 16); run: 4 + 8 + 24."""
    pkg = _pkg(tmp_path, "in_place_import", {"main.ritz": GAP_MAIN, "gap.ritz": GAP})
    assert _pkg_run(pkg) == (0, "")


# ---------------------------------------------------------------------------
# Rule 7: drop
# ---------------------------------------------------------------------------
#
# Each scenario appends its drops' ids to `g_log`, and `main` answers 0 when
# the log is the one stated.  The same text with no awaits (`_sync_twin`) must
# answer 0 too: the stated log is what the sync code does.

DROPS = """\
var g_n: i32 = 0
var g_log: i64 = 0

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 3 != 0
        return None
    Some(g_n)

fn note(id: i32)
    g_log = g_log * 10 + (id as i64)

struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        note(self.id)

fn eat(l: Loud) -> i32
    l.id

"""

_CHECK = "fn check(n: i32) -> Result<i32, i32>\n    if n == 0\n        return Err(3)\n    Ok(n)\n\n"
_FAILS = "fn fails(t: i32) -> Result<i32, i32>\n    if t > 0\n        return Err(t)\n    Ok(t)\n\n"
_SERVE = ("async fn serve() -> i32\n    for i in 0..3\n        let r: Result<i32, i32> = await step()\n"
          "        note(7)\n    0\n")
_OUTER = "async fn outer(n: i32) -> i32\n    let r: Result<i32, i32> = await go(n)\n    note(6)\n    0\n"

# name -> (the scenario, main's body, the log)
DROP_ROWS = {
    # A block's locals at its end, in reverse; then the fn's.
    "nested_block": (
        "async fn go() -> i32\n    let a: Loud = Loud { id: 1 }\n    if g_n >= 0\n"
        "        let b: Loud = Loud { id: 2 }\n        let t: i32 = await tick()\n"
        "        let c: Loud = Loud { id: 3 }\n    let d: Loud = Loud { id: 4 }\n"
        "    let u: i32 = await tick()\n    0\n",
        "    let r: i32 = await go()\n", 3241),
    # Each pass of a loop drops its own; `continue` and `break` drop what the pass declared so far.
    "loop_break_continue": (
        "async fn go() -> i32\n    var i: i32 = 0\n    while i < 4\n        i += 1\n"
        "        let x: Loud = Loud { id: i }\n        let t: i32 = await tick()\n"
        "        if i == 2\n            continue\n        let y: Loud = Loud { id: i + 4 }\n"
        "        if i == 3\n            break\n    9\n",
        "    let r: i32 = await go()\n", 51273),
    # An early return drops every live local, innermost block first.
    "early_return": (
        "async fn go(n: i32) -> i32\n    let a: Loud = Loud { id: 1 }\n    for i in 0..n\n"
        "        let b: Loud = Loud { id: 2 + i }\n        let t: i32 = await tick()\n"
        "        if i == 1\n            let c: Loud = Loud { id: 7 }\n            return 5\n    0\n",
        "    let r: i32 = await go(4)\n", 2731),
    # Moved into a callee: the callee drops it, the future does not.
    "moved_to_callee": (
        "async fn go() -> i32\n    let a: Loud = Loud { id: 1 }\n    let b: Loud = Loud { id: 2 }\n"
        "    let t: i32 = await tick()\n    let r: i32 = eat(a)\n    note(8)\n"
        "    let c: Loud = Loud { id: 3 }\n    let u: i32 = await tick()\n    r\n",
        "    let r: i32 = await go()\n", 1832),
    # Moved on one path only.
    "moved_on_one_path": (
        "async fn go(flag: bool) -> i32\n    let a: Loud = Loud { id: 1 }\n"
        "    let t: i32 = await tick()\n    if flag\n        let r: i32 = eat(a)\n    note(8)\n"
        "    let u: i32 = await tick()\n    0\n",
        "    let r: i32 = await go(true)\n    let q: i32 = await go(false)\n", 1881),
    # A by-value parameter is the future's, dropped after the locals.
    "by_value_param": (
        "async fn go(l: Loud, n: i32) -> i32\n    let t: i32 = await tick()\n"
        "    let m: Loud = Loud { id: 2 }\n    n\n",
        "    let r: i32 = await go(Loud { id: 1 }, 0)\n", 21),
    # A result that is moved out, and bound by an awaiting async fn.
    "returned_and_bound": (
        "async fn makes(n: i32) -> Loud\n    let a: Loud = Loud { id: n }\n"
        "    let t: i32 = await tick()\n    let b: Loud = Loud { id: n + 1 }\n    a\n\n"
        "async fn go() -> i32\n    let k: Loud = await makes(5)\n    let t: i32 = await tick()\n"
        "    let j: Loud = Loud { id: 7 }\n    k.id\n",
        "    let r: i32 = await go()\n", 675),
    # Assigning over a live local drops the value it held.
    "reassigned": (
        "async fn go() -> i32\n    var a: Loud = Loud { id: 1 }\n    let t: i32 = await tick()\n"
        "    a = Loud { id: 2 }\n    note(8)\n    let u: i32 = await tick()\n    0\n",
        "    let r: i32 = await go()\n", 182),
    # Given a new value made from its old one, pass after pass: `grow` drops what it is handed.
    "rebuilt_in_a_loop": (
        "fn grow(l: Loud) -> Loud\n    Loud { id: l.id + 1 }\n\n"
        "async fn go() -> i32\n    var a: Loud = Loud { id: 1 }\n    for i in 0..2\n"
        "        let t: i32 = await tick()\n        a = grow(a)\n    a.id\n",
        "    let r: i32 = await go()\n", 123),
    # Moved into a struct and an Option, which then own it, and out through a by-value `self`.
    "moved_into_values": (
        "struct Pair\n    l: Loud\n    n: i32\n\nimpl Loud\n    fn spend(self: Loud) -> i32\n        self.id\n\n"
        "async fn go() -> i32\n    let a: Loud = Loud { id: 1 }\n    let b: Loud = Loud { id: 2 }\n"
        "    let c: Loud = Loud { id: 3 }\n    let t: i32 = await tick()\n"
        "    let p: Pair = Pair { l: a, n: 0 }\n    let o: Option<Loud> = Some(b)\n"
        "    let n: i32 = c.spend()\n    note(8)\n    let u: i32 = await tick()\n    n\n",
        "    let r: i32 = await go()\n", 3821),
    # A match owns the local it matches, and its arm the payload it binds.
    "matched": (
        "async fn go() -> i32\n    let o: Option<Loud> = Some(Loud { id: 1 })\n"
        "    let t: i32 = await tick()\n    var r: i32 = 0\n    match o\n        Some(l) =>\n"
        "            r = eat(l)\n        None =>\n            r = 9\n    note(8)\n"
        "    let u: i32 = await tick()\n    r\n",
        "    let r: i32 = await go()\n", 18),
    # `.unwrap()` takes its carrier whole.
    "unwrapped": (
        "async fn go() -> i32\n    let o: Option<Loud> = Some(Loud { id: 1 })\n"
        "    let t: i32 = await tick()\n    let l: Loud = o.unwrap()\n    note(8)\n"
        "    let u: i32 = await tick()\n    l.id\n",
        "    let r: i32 = await go()\n", 81),
    # An awaited result nobody binds is dropped where it is awaited.
    "result_discarded": (
        "async fn makes(n: i32) -> Loud\n    let t: i32 = await tick()\n    Loud { id: n }\n\n"
        "async fn go() -> i32\n    await makes(1)\n    note(8)\n    let t: i32 = await tick()\n    0\n",
        "    let r: i32 = await go()\n", 18),
    # Returned out of a loop: the pass's own local is dropped, the returned one is the caller's.
    "returned_from_a_loop": (
        "async fn pick(n: i32) -> Loud\n    let a: Loud = Loud { id: 1 }\n    for i in 0..n\n"
        "        let b: Loud = Loud { id: 2 }\n        let t: i32 = await tick()\n"
        "        if i == 1\n            return a\n    a\n",
        "    let k: Loud = await pick(3)\n    note(8)\n", 228),
    # A match whose arm awaits owns what it matches: the arm's binding is moved on, here to `eat`.
    "split_match_moves_its_binding": (
        "async fn makes(n: i32) -> Option<Loud>\n    let t: i32 = await tick()\n    Some(Loud { id: n })\n\n"
        "async fn go() -> i32\n    var r: i32 = 0\n    match await makes(1)\n        Some(l) =>\n"
        "            let t: i32 = await tick()\n            note(8)\n            r = eat(l)\n"
        "        None =>\n            r = 9\n    note(7)\n    r\n",
        "    let r: i32 = await go()\n", 817),
    # A binding the arm keeps is dropped where the arm ends.
    "split_match_keeps_its_binding": (
        "async fn go() -> i32\n    let o: Option<Loud> = Some(Loud { id: 1 })\n    let t: i32 = await tick()\n"
        "    match o\n        Some(l) =>\n            let u: i32 = await tick()\n            note(8)\n"
        "        None =>\n            note(9)\n    note(7)\n    0\n",
        "    let r: i32 = await go()\n", 817),
    # A payload no arm names lives as long as the match.
    "split_match_unnamed_payload": (
        "async fn go() -> i32\n    let o: Option<Loud> = Some(Loud { id: 1 })\n    let t: i32 = await tick()\n"
        "    match o\n        Some(_) =>\n            let u: i32 = await tick()\n            note(8)\n"
        "        None =>\n            note(9)\n    note(7)\n    0\n",
        "    let r: i32 = await go()\n", 817),
    # An arm that returns: the value arm's binding becomes the local, the other drops what is live.
    "split_match_returns": (
        "fn maybe(n: i32) -> Option<Loud>\n    if n == 0\n        return None\n    Some(Loud { id: n })\n\n"
        "async fn go(n: i32) -> i32\n    let a: Loud = Loud { id: 1 }\n    let t: i32 = await tick()\n"
        "    let l: Loud = match maybe(n)\n        Some(x) => x\n        None => return 5\n"
        "    note(8)\n    l.id\n",
        "    let r: i32 = await go(2)\n    let q: i32 = await go(0)\n", 8211),
    # `?` on an awaited move-only result.
    "split_match_of_a_try": (
        "async fn risky(n: i32) -> Result<Loud, i32>\n    let t: i32 = await tick()\n    if n == 0\n"
        "        return Err(3)\n    Ok(Loud { id: n })\n\n"
        "async fn go(n: i32) -> Result<i32, i32>\n    let a: Loud = Loud { id: 1 }\n"
        "    let l: Loud = (await risky(n))?\n    note(8)\n    Ok(l.id)\n",
        "    let r: Result<i32, i32> = await go(2)\n    let q: Result<i32, i32> = await go(0)\n", 8211),
    # Two payloads bound, both kept.
    "split_match_two_bindings": (
        "enum Two\n    Both(Loud, Loud)\n    Neither\n\n"
        "async fn go() -> i32\n    let w: Two = Both(Loud { id: 1 }, Loud { id: 2 })\n    let t: i32 = await tick()\n"
        "    match w\n        Both(a, b) =>\n            let u: i32 = await tick()\n            note(8)\n"
        "        Neither =>\n            note(9)\n    note(7)\n    0\n",
        "    let r: i32 = await go()\n", 8217),
    # `_` over the whole value: it lives as long as the match.
    "split_match_catch_all": (
        "enum Two\n    Both(Loud, Loud)\n    Neither\n\n"
        "async fn go() -> i32\n    let w: Two = Both(Loud { id: 1 }, Loud { id: 2 })\n    let t: i32 = await tick()\n"
        "    match w\n        Neither =>\n            note(9)\n        _ =>\n"
        "            let u: i32 = await tick()\n            note(8)\n    note(7)\n    0\n",
        "    let r: i32 = await go()\n", 8127),
    # A temporary held for an awaited call while a later operand may leave: dropped once either way.
    "operand_held_for_an_awaited_call": (
        "fn make(n: i32) -> Loud\n    Loud { id: n }\n\n"
        "fn check(n: i32) -> Result<i32, i32>\n    if n == 0\n        return Err(3)\n    Ok(n)\n\n"
        "async fn f(l: Loud, n: i32) -> i32\n    let t: i32 = await tick()\n    l.id + n\n\n"
        "async fn go(n: i32) -> Result<i32, i32>\n    let v: i32 = await f(make(1), check(n)?)\n"
        "    note(8)\n    Ok(v)\n",
        "    let r: Result<i32, i32> = await go(2)\n    let q: Result<i32, i32> = await go(0)\n", 181),
    # The same beside a local the future keeps, where the `?` is its own states.
    "operand_held_beside_a_slot": (
        "fn make(n: i32) -> Loud\n    Loud { id: n }\n\n"
        "fn check(n: i32) -> Result<i32, i32>\n    if n == 0\n        return Err(3)\n    Ok(n)\n\n"
        "async fn f(l: Loud, n: i32) -> i32\n    let t: i32 = await tick()\n    l.id + n\n\n"
        "async fn go(n: i32) -> Result<i32, i32>\n    let a: Loud = Loud { id: 5 }\n"
        "    let v: i32 = await f(make(1), check(n)?)\n    note(8)\n    Ok(v)\n",
        "    let r: Result<i32, i32> = await go(2)\n    let q: Result<i32, i32> = await go(0)\n", 18515),
    # Moved on the path a `break` leaves by: it is moved after the loop.
    "moved_then_break": (
        "async fn go() -> i32\n    let a: Loud = Loud { id: 1 }\n    var r: i32 = 0\n    var i: i32 = 0\n"
        "    loop\n        let t: i32 = await tick()\n        i += 1\n        if i == 2\n"
        "            r = eat(a)\n            break\n    note(8)\n    r\n",
        "    let r: i32 = await go()\n", 18),
    # Moved on a path that returns: the path that goes on still has it.
    "moved_then_returned": (
        "async fn go(flag: bool) -> i32\n    let a: Loud = Loud { id: 1 }\n    let t: i32 = await tick()\n"
        "    if flag\n        let r: i32 = eat(a)\n        return r\n    note(8)\n    a.id\n",
        "    let r: i32 = await go(true)\n    let q: i32 = await go(false)\n", 181),
    # A `?` in a statement with no await, in a fn awaited pass after pass: each pass's local is
    # dropped where the `?` returns, before the awaiting fn goes on.
    "try_return_in_a_served_step": (
        _FAILS
        + "async fn step() -> Result<i32, i32>\n    let g: Loud = Loud { id: 1 }\n"
        "    let t: i32 = await tick()\n    let v: i32 = fails(t)?\n    Ok(v + g.id)\n\n" + _SERVE,
        "    let r: i32 = await serve()\n", 171717),
    # A `defer` runs on that path too, before the locals declared ahead of it.
    "try_return_runs_a_defer": (
        _FAILS
        + "async fn step() -> Result<i32, i32>\n    let g: Loud = Loud { id: 1 }\n    defer note(4)\n"
        "    let t: i32 = await tick()\n    let v: i32 = fails(t)?\n    Ok(v + g.id)\n\n" + _SERVE,
        "    let r: i32 = await serve()\n", 417417417),
    "try_return_runs_a_defer_alone": (
        _FAILS
        + "async fn step() -> Result<i32, i32>\n    defer note(4)\n"
        "    let t: i32 = await tick()\n    let v: i32 = fails(t)?\n    Ok(v)\n\n" + _SERVE,
        "    let r: i32 = await serve()\n", 474747),
    # The `?` in an arm of an `if` and of a `match` that are values.
    "try_in_an_if_arm": (
        _FAILS
        + "async fn step(n: i32) -> Result<i32, i32>\n    let g: Loud = Loud { id: 1 }\n"
        "    let t: i32 = await tick()\n    let v: i32 = if n > 0 then fails(t)? else 0\n"
        "    note(8)\n    Ok(v + g.id)\n\n" + _SERVE.replace("step()", "step(i as i32)"),
        "    let r: i32 = await serve()\n", 8171717),
    "try_in_a_match_arm": (
        _FAILS
        + "async fn step(n: i32) -> Result<i32, i32>\n    let g: Loud = Loud { id: 1 }\n"
        "    let t: i32 = await tick()\n    let v: i32 = match n\n        0 => 0\n        _ => fails(t)?\n"
        "    note(8)\n    Ok(v + g.id)\n\n" + _SERVE.replace("step()", "step(i as i32)"),
        "    let r: i32 = await serve()\n", 8171717),
    # A `?` in a statement that does not await leaves through the future's locals, before the
    # awaiting fn goes on.
    "try_in_a_let_beside_a_slot": (
        _CHECK
        + "async fn go(n: i32) -> Result<i32, i32>\n    let a: Loud = Loud { id: 1 }\n"
        "    let t: i32 = await tick()\n    let v: i32 = check(n)?\n    note(8)\n    Ok(v)\n\n" + _OUTER,
        "    let r: i32 = await outer(2)\n    let q: i32 = await outer(0)\n", 81616),
    "try_in_a_return_beside_a_slot": (
        _CHECK
        + "async fn go(n: i32) -> Result<i32, i32>\n    let a: Loud = Loud { id: 1 }\n"
        "    let t: i32 = await tick()\n    return Ok(check(n)? + 1)\n\n" + _OUTER,
        "    let r: i32 = await outer(2)\n    let q: i32 = await outer(0)\n", 1616),
    "try_in_an_operand_beside_a_slot": (
        _CHECK + "fn add(l: Loud, n: i32) -> i32\n    l.id + n\n\n"
        "async fn go(n: i32) -> Result<i32, i32>\n    let a: Loud = Loud { id: 1 }\n"
        "    let t: i32 = await tick()\n    var v: i32 = 0\n    v = add(Loud { id: 2 }, check(n)?)\n"
        "    note(8)\n    Ok(v)\n\n" + _OUTER,
        "    let r: i32 = await outer(2)\n    let q: i32 = await outer(0)\n", 2816216),
    # What an arm binds is the arm's, whatever local of the fn shares its name.
    "arm_binding_named_as_a_local": (
        "async fn go() -> i32\n    if g_n >= 0\n        let v: Loud = Loud { id: 1 }\n"
        "        let t: i32 = await tick()\n    let o: Option<Loud> = Some(Loud { id: 2 })\n"
        "    var r: i32 = 0\n    match o\n        Some(v) =>\n            r = eat(v)\n"
        "        None =>\n            r = 9\n    note(8)\n    r\n",
        "    let r: i32 = await go()\n", 128),
    # A `for`'s variable is the loop's, whatever local shares its name.
    "for_var_named_as_a_local": (
        "async fn go() -> i32\n    if g_n >= 0\n        let i: Loud = Loud { id: 1 }\n"
        "        let t: i32 = await tick()\n    var r: i64 = 0\n    for i in 0..3\n        r += i\n"
        "    note(8)\n    r as i32\n",
        "    let r: i32 = await go()\n", 18),
    # Moved into an awaited call on a path that returns: the path that goes on still has it.
    "moved_into_an_await_then_returned": (
        "async fn spend(g: Loud) -> i32\n    g.id\n\n"
        "async fn go(lim: i32) -> i32\n    let g: Loud = Loud { id: 1 }\n    let t: i32 = await tick()\n"
        "    if t > lim\n        let n: i32 = await spend(g)\n        return n\n    note(8)\n    g.id\n",
        "    let r: i32 = await go(0)\n    let q: i32 = await go(100)\n", 181),
    # The future of a generic type's async method is no instance of the type: the type's
    # `Drop` is not run for it.
    "future_of_a_generic_types_method": (
        "struct Crate<T>\n    v: T\n\nimpl<T> Drop for Crate<T>\n    fn drop(self: @&Crate<T>)\n        note(4)\n\n"
        "impl<T> Crate<T>\n    async fn get(self: @Crate<T>) -> i32\n        let t: i32 = await tick()\n        5\n\n"
        "async fn go() -> i32\n    let b: Crate<i32> = Crate<i32> { v: 1 }\n    let r: i32 = await b.get()\n"
        "    note(8)\n    r\n",
        "    let r: i32 = await go()\n", 84),
    # A held future gives its result up to the one await of it.
    "held_future_awaited_once": (
        "async fn makes(n: i32) -> Loud\n    let t: i32 = await tick()\n    Loud { id: n }\n\n"
        "async fn go() -> i32\n    var p = makes(1)\n    let b: Loud = Loud { id: 2 }\n"
        "    let a: Loud = await p\n    note(8)\n    a.id\n",
        "    let r: i32 = await go()\n", 812),
    # An array of move-only elements is a slot: dropped where its block ends, in index order.
    "array_slot_dropped_where_its_block_ends": (
        "async fn go() -> i32\n    if g_n >= 0\n        let xs: [2]Loud = [Loud { id: 1 }, Loud { id: 2 }]\n"
        "        let t: i32 = await tick()\n        note(8)\n    note(7)\n    0\n",
        "    let r: i32 = await go()\n", 8127),
    "array_slot_moved_whole": (
        "fn eat2(xs: [2]Loud) -> i32\n    note(5)\n    xs[0].id + xs[1].id\n\n"
        "async fn go() -> i32\n    let xs: [2]Loud = [Loud { id: 1 }, Loud { id: 2 }]\n"
        "    let t: i32 = await tick()\n    note(8)\n    let r: i32 = eat2(xs)\n    note(7)\n    r\n",
        "    let r: i32 = await go()\n", 85127),
    "array_slot_stored_over": (
        "async fn go() -> i32\n    var xs: [2]Loud = [Loud { id: 1 }, Loud { id: 2 }]\n"
        "    let t: i32 = await tick()\n    xs = [Loud { id: 3 }, Loud { id: 4 }]\n    note(8)\n    xs[1].id\n",
        "    let r: i32 = await go()\n", 12834),
    "arm_keeps_an_array_of_move_only_elements": (
        "enum Got\n    Many([2]Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    let g: Got = Got.Many([Loud { id: 1 }, Loud { id: 2 }])\n    match g\n"
        "        Many(xs) =>\n            let t: i32 = await tick()\n            note(8)\n        Nothing => pass\n"
        "    note(7)\n    0\n",
        "    let r: i32 = await go()\n", 8127),
    "result_array_of_move_only_elements": (
        "async fn two() -> [2]Loud\n    let t: i32 = await tick()\n    [Loud { id: 1 }, Loud { id: 2 }]\n\n"
        "async fn go() -> i32\n    let xs: [2]Loud = await two()\n    note(8)\n    xs[0].id\n",
        "    let r: i32 = await go()\n", 812),
    "arm_moves_an_array_of_move_only_elements_on": (
        "fn eat2(xs: [2]Loud) -> i32\n    note(5)\n    xs[0].id + xs[1].id\n\n"
        "enum Got\n    Many([2]Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    let g: Got = Got.Many([Loud { id: 1 }, Loud { id: 2 }])\n    var r: i32 = 0\n"
        "    match g\n        Many(xs) =>\n            let t: i32 = await tick()\n            r = eat2(xs)\n"
        "            note(8)\n        Nothing => pass\n    note(7)\n    r\n",
        "    let r: i32 = await go()\n", 51287),
    "param_array_of_move_only_elements": (
        "async fn keep(xs: [2]Loud) -> i32\n    let t: i32 = await tick()\n    note(8)\n    xs[1].id\n\n"
        "async fn go() -> i32\n    let r: i32 = await keep([Loud { id: 1 }, Loud { id: 2 }])\n    note(7)\n    r\n",
        "    let r: i32 = await go()\n", 8127),
    "param_array_of_move_only_elements_no_await": (
        "async fn keep(xs: [2]Loud) -> i32\n    note(8)\n    xs[1].id\n\n"
        "async fn go() -> i32\n    let t: i32 = await tick()\n"
        "    let r: i32 = await keep([Loud { id: 1 }, Loud { id: 2 }])\n    note(7)\n    r\n",
        "    let r: i32 = await go()\n", 8127),
}


def _drop_program(scenario: str, body: str, log: int) -> str:
    return (DROPS + scenario + "\npub fn main() -> i32\n" + body
            + f"    if g_log != {log}\n        return 1\n    0\n")


@pytest.mark.integration
def test_future_local_drops_as_the_same_code_without_awaits(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        scenario, body, log = DROP_ROWS[name]
        program = _drop_program(scenario, body, log)
        assert _exit_code(tmp_path, name + "_twin", _sync_twin(program)) == 0, "the stated log is wrong"
        assert _exit_code(tmp_path, name, program) == 0

    _check_each(tmp_path, DROP_ROWS, check)


ONE_NAMED = (
    "enum Two\n    Both(Loud, Loud)\n    Neither\n\n"
    "async fn go() -> i32\n    let w: Two = Both(Loud { id: 1 }, Loud { id: 2 })\n    var r: i32 = 0\n"
    "    match w\n        Both(a, _) =>\n            let u: i32 = await tick()\n            r = eat(a)\n"
    "            note(8)\n        Neither =>\n            note(9)\n    note(7)\n    r\n")


@pytest.mark.integration
def test_split_match_drops_the_payload_its_pattern_leaves_unnamed(ritz1_bin, tmp_path):
    """`Both(a, _)` with `a` moved on: the unnamed payload is dropped where the
    match ends.  No twin: the same code without awaits logs 1827 when ritz0
    compiles it, and 187 when ritz1 does, which never drops that payload in an
    ordinary fn."""
    program = _drop_program(ONE_NAMED, "    let r: i32 = await go()\n", 1827)
    assert _exit_code(tmp_path, "one_named", program) == 0


# name -> (the scenario, the refusal, the text it is located at)
MOVE_REFUSALS = {
    # Sema cannot see a future's slot behind the poll's pointer: the lowering refuses the use.
    "use_after_move": (
        "async fn go() -> i32\n    let a: Loud = Loud { id: 1 }\n    let t: i32 = await tick()\n"
        "    let r: i32 = eat(a)\n    a.id\n",
        "use of moved value: `a` (moved at ", "a.id"),
    "moved_on_one_path_then_used": (
        "async fn go(flag: bool) -> i32\n    let a: Loud = Loud { id: 1 }\n    let t: i32 = await tick()\n"
        "    if flag\n        let r: i32 = eat(a)\n    a.id\n",
        "use of moved value: `a` (moved at ", "a.id"),
    # A loop's next pass meets it moved: the move itself is the use, as in an ordinary fn.
    "moved_in_a_loop": (
        "async fn go() -> i32\n    let a: Loud = Loud { id: 1 }\n    var r: i32 = 0\n    for i in 0..2\n"
        "        let t: i32 = await tick()\n        r = eat(a)\n    r\n",
        "use of moved value: `a` (moved at ", "a)"),
    "moved_into_an_await_then_continue": (
        "async fn spend(g: Loud) -> i32\n    g.id\n\n"
        "async fn go() -> i32\n    var g: Loud = Loud { id: 1 }\n    var i: i32 = 0\n    while i < 2\n"
        "        i += 1\n        let k: i32 = await spend(g)\n        if k > 0\n            continue\n"
        "        g = Loud { id: 2 }\n    0\n",
        "use of moved value: `g` (moved at ", "g)"),
    "moved_into_an_await_then_break": (
        "async fn spend(g: Loud) -> i32\n    g.id\n\n"
        "async fn go() -> i32\n    var g: Loud = Loud { id: 1 }\n    loop\n"
        "        let k: i32 = await spend(g)\n        if k > 0\n            break\n"
        "        g = Loud { id: 2 }\n    eat(g) + 0\n",
        "use of moved value: `g` (moved at ", "g) + 0"),
    # A match takes the local it matches, and its arm owns what it binds, across the arm's states too.
    "matched_then_used": (
        "fn count(o: Option<Loud>) -> i32\n    0\n\n"
        "async fn go() -> i32\n    let opt: Option<Loud> = Some(Loud { id: 1 })\n    match opt\n"
        "        Some(l) =>\n            let t: i32 = await tick()\n        None =>\n            note(9)\n"
        "    count(opt)\n",
        "use of moved value: `opt` (moved at ", "opt)"),
    "arm_binding_moved_then_used": (
        "async fn go() -> i32\n    let opt: Option<Loud> = Some(Loud { id: 1 })\n    match opt\n"
        "        Some(got) =>\n            let t: i32 = await tick()\n            let r: i32 = eat(got)\n"
        "            got.id\n        None => 0\n",
        "use of moved value: `got` (moved at ", "got.id"),
    "moved_under_a_defer": (
        "async fn go() -> i32\n    let a: Loud = Loud { id: 1 }\n    defer note(a.id)\n"
        "    let t: i32 = await tick()\n    eat(a)\n",
        "`a` may be moved before the deferred statement runs", "a)"),
    # A loop may not run: what was moved before it is moved after it.
    "moved_before_a_loop_that_refills": (
        "async fn go() -> i32\n    var a: Loud = Loud { id: 1 }\n    var r: i32 = eat(a)\n"
        "    while r < 0\n        a = Loud { id: 2 }\n        let t: i32 = await tick()\n        r += 1\n"
        "    r + a.id\n",
        "use of moved value: `a` (moved at ", "a.id"),
    # `continue` goes round again with it gone.
    "moved_then_continue": (
        "async fn go() -> i32\n    var a: Loud = Loud { id: 1 }\n    var r: i32 = 0\n    while r < 3\n"
        "        r += 1\n        if r == 1\n            r += eat(a)\n            continue\n"
        "        a = Loud { id: 2 }\n        let t: i32 = await tick()\n    r\n",
        "use of moved value: `a` (moved at ", "a)"),
    # Moved where a `break` leaves the loop: gone after it.
    "moved_then_break_then_used": (
        "async fn go() -> i32\n    var a: Loud = Loud { id: 1 }\n    var r: i32 = 0\n    loop\n"
        "        let t: i32 = await tick()\n        if t > 0\n            r = eat(a)\n            break\n"
        "        a = Loud { id: 2 }\n    r + a.id\n",
        "use of moved value: `a` (moved at ", "a.id"),
    # Declared with no value: it holds none until the whole of it is assigned.
    "used_before_a_value": (
        "async fn go() -> i32\n    var a: Loud\n    let t: i32 = await tick()\n    eat(a)\n",
        "`a` is used before it is given a value", "a)"),
    "field_stored_before_a_value": (
        "async fn go() -> i32\n    var a: Loud\n    let t: i32 = await tick()\n    a.id = 4\n    0\n",
        "`a` is used before it is given a value", "a.id = 4"),
    # A poll source is called again at each poll: nothing is moved into it.
    "moved_into_a_poll_source": (
        "fn src(l: Loud) -> Option<i32>\n    g_n = g_n + 1\n    if g_n % 3 != 0\n        return None\n"
        "    Some(g_n)\n\n"
        "async fn go() -> i32\n    let a: Loud = Loud { id: 1 }\n    let t: i32 = await tick()\n"
        "    await src(a)\n",
        "`a` is moved into a poll source, which is called again at each poll", "a)"),
    # An arm's binding of an array of move-only elements owns them: moved once.
    "arm_binding_array_moved_twice": (
        "fn eat2(xs: [2]Loud) -> i32\n    xs[0].id\n\n"
        "enum Got\n    Many([2]Loud)\n    Nothing\n\n"
        "async fn go() -> i32\n    let t: i32 = await tick()\n    let g: Got = Got.Many([Loud { id: 1 }, Loud { id: 2 }])\n"
        "    match g\n        Many(xs) =>\n            let a: i32 = eat2(xs)\n            eat2(xs) + a\n"
        "        Nothing => 0\n",
        "use of moved value: `xs` (moved at ", "xs) + a"),
    "option_array_binding_moved_twice": (
        "import ritzlib.option { Option }\n\n"
        "fn eat2(xs: [2]Loud) -> i32\n    xs[0].id\n\n"
        "fn some2() -> Option<[2]Loud>\n    Some([Loud { id: 1 }, Loud { id: 2 }])\n\n"
        "async fn go() -> i32\n    let t: i32 = await tick()\n"
        "    match some2()\n        Some(xs) =>\n            let a: i32 = eat2(xs)\n            eat2(xs) + a\n"
        "        None => 0\n",
        "use of moved value: `xs` (moved at ", "xs) + a"),
    # The same unimported: `Option$arr2_Loud` is move-only through its argument's spelling.
    "option_array_binding_moved_twice_unimported": (
        "fn eat2(xs: [2]Loud) -> i32\n    xs[0].id\n\n"
        "fn some2() -> Option<[2]Loud>\n    Some([Loud { id: 1 }, Loud { id: 2 }])\n\n"
        "async fn go() -> i32\n    let t: i32 = await tick()\n"
        "    match some2()\n        Some(xs) =>\n            let a: i32 = eat2(xs)\n            eat2(xs) + a\n"
        "        None => 0\n",
        "use of moved value: `xs` (moved at ", "xs) + a"),
    # A held future's result is moved out by the await of it.
    "held_future_awaited_twice": (
        "async fn makes(n: i32) -> Loud\n    let t: i32 = await tick()\n    Loud { id: n }\n\n"
        "async fn go() -> i32\n    var fut = makes(1)\n    let a: Loud = await fut\n"
        "    a.id + eat(await fut)\n",
        "use of moved value: `fut` (moved at ", "fut)"),
}


@pytest.mark.integration
def test_use_of_a_moved_future_local_is_refused(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        scenario, message, at = MOVE_REFUSALS[name]
        program = _drop_program(scenario, "    let r: i32 = await go(" + ("true" if "flag" in scenario else "") + ")\n", 0)
        line = _line_of(program, at)
        col = program.splitlines()[line - 1].index(at) + 1
        _refused(tmp_path, program, message, (line, col))

    _check_each(tmp_path, MOVE_REFUSALS, check)


_FRESH = ("struct Counter\n    base: i32\n\nimpl Counter\n    pub async fn peek(self: @Counter) -> i32\n"
          "        let t: i32 = await tick()\n        self.base + t\n\n"
          "fn fresh() -> Counter\n    Counter { base: 40 }\n\n")


def _await_on_a_calls_result_is_refused_in_an_async_fn(tmp_path):
    """LANGUAGE_SPEC 16.4: the future would keep a reference to a temporary of
    one poll.  An ordinary fn drives the future inside the statement, where
    the temporary still lives."""
    program = DROPS + _FRESH + ("async fn go() -> i32\n    await fresh().peek()\n\n"
                                "pub fn main() -> i32\n    (await go()) - 43\n")
    line = _line_of(program, "await fresh().peek()")
    _refused(tmp_path, program,
             "`await` of `.peek(..)`: the receiver's type is not known here; bind the receiver to a typed "
             "local (`let r: T = ..`) and write `await r.peek(..)`", (line, 5))
    in_place = DROPS + _FRESH + "pub fn main() -> i32\n    (await fresh().peek()) - 43\n"
    assert _exit_code(tmp_path, "in_place", in_place) == 0


def _held_future_awaited_twice_in_place_is_refused(tmp_path):
    """An ordinary fn's `await p` of a future whose result is move-only moves
    the future into the drive, so a second await of it is a use after a move."""
    scenario = ("async fn makes(n: i32) -> Loud\n    let t: i32 = await tick()\n    Loud { id: n }\n\n"
                "fn go() -> i32\n    var fut = makes(1)\n    let a: Loud = await fut\n"
                "    a.id + eat(await fut)\n")
    program = _drop_program(scenario, "    let r: i32 = go()\n", 0)
    line = _line_of(program, "fut)")
    _refused(tmp_path, program, "use of moved value", (line, program.splitlines()[line - 1].index("fut)") + 1))


# A lending match (`match @&place`) whose arm awaits: the future keeps each
# binding, a reference into the place, and moves and drops nothing.
LEND = """\
import ritzlib.errno { Errno }
import ritzlib.result { Result }

trait Stream
    async fn read(self: @&Self, n: i64) -> Result<i64, Errno>

struct A
    k: i64

impl Stream for A
    async fn read(self: @&A, n: i64) -> Result<i64, Errno>
        self.k += 1
        Ok(n + self.k)

struct B
    k: i64

impl Stream for B
    async fn read(self: @&B, n: i64) -> Result<i64, Errno>
        if n < 0
            return Err(Errno.Inval)
        self.k += 10
        Ok(n + self.k)

enum Conn
    Plain(A)
    Other(B)
    Closed

"""

LENDING_MATCH_AWAIT = r"""# expect: exit 0
# An async method of an enum cannot hand an `await` to the payload it is.
#
# `match @&place` lends each payload to its arm (LANGUAGE_SPEC 8, "Lending a
# Payload"), and a `match` arm may await (16.2). Together they are refused:
# the arm binds a name, so the scrutinee is kept in the future, and ritz0
# cannot type `@&*self`:
#
#   lending_match_await.ritz:47:15: cannot infer the type of the `match`'s
#   scrutinee, which `read`'s future holds across an `await`: match a typed
#   local (`let v: T = ...`)
#
# The remedy the message and 16.2 give does not exist for a lending match.
# `let conn: @&Conn = self` and `match conn` matches through the reference,
# which binds each payload as a copy: `let plain: @&A = a` is then "a value
# doesn't fit a reference slot", and `@&a` is "cannot borrow match binding".
# `match @&*conn` on that typed local is refused as `@&*self` is.
#
# What does compile: the same match in an ordinary fn, awaiting in place
# (`read_in_place` below), or one accessor per variant returning
# `Option<@&T>`, matched as a typed local. Neither is the code to write.
#
# Met in deckard's `impl Stream for GitConn` (lib/transport/connect.ritz) and
# `impl Stream for HarlandConn` (lib/transport/harland_connect.ritz).
#
# ritz0: python3 projects/ritz/ritz0/ritz0.py lending_match_await.ritz -o x.ll

import ritzlib.errno { Errno }
import ritzlib.result { Result }

trait Stream
    async fn read(self: @&Self, n: i64) -> Result<i64, Errno>

struct A
    k: i64

impl Stream for A
    async fn read(self: @&A, n: i64) -> Result<i64, Errno>
        self.k += 1
        Ok(n + self.k)

enum Conn
    Plain(A)
    Closed

impl Stream for Conn
    async fn read(self: @&Conn, n: i64) -> Result<i64, Errno>
        match @&*self
            Plain(a) =>
                let plain: @&A = a
                await plain.read(n)
            Closed => Err(Errno.Inval)

# The same match where it is accepted: an ordinary fn.
fn read_in_place(conn: @&Conn, n: i64) -> Result<i64, Errno>
    match @&*conn
        Plain(a) => await a.read(n)
        Closed => Err(Errno.Inval)

fn main() -> i32
    var c: Conn = Conn.Plain(A { k: 0 })
    let first: i64 = read_in_place(@&c, 1).unwrap_or(0)
    let second: i64 = (await c.read(1)).unwrap_or(0)
    (first + second - 5) as i32
"""

LEND_ROWS = {
    # The row as it was met, a binding lent to one arm, the match the fn's value.
    "as_met": LENDING_MATCH_AWAIT,
    # Two variants, each arm awaiting through its own binding; the place is changed through the borrow.
    "two_variants": LEND + """\
impl Stream for Conn
    async fn read(self: @&Conn, n: i64) -> Result<i64, Errno>
        match @&*self
            Plain(a) => await a.read(n)
            Other(b) => await b.read(n)
            Closed => Err(Errno.Inval)

fn main() -> i32
    var c: Conn = Conn.Plain(A { k: 0 })
    var d: Conn = Conn.Other(B { k: 0 })
    let x: i64 = (await c.read(1)).unwrap_or(0)
    let y: i64 = (await c.read(1)).unwrap_or(0)
    let z: i64 = (await d.read(1)).unwrap_or(0)
    (x + y + z - 16) as i32
""",
    "wildcard_arm": LEND + """\
impl Stream for Conn
    async fn read(self: @&Conn, n: i64) -> Result<i64, Errno>
        match @&*self
            Plain(a) => await a.read(n)
            _ => Err(Errno.Inval)

fn main() -> i32
    var c: Conn = Conn.Plain(A { k: 0 })
    var d: Conn = Conn.Other(B { k: 0 })
    let x: i64 = (await c.read(1)).unwrap_or(0)
    let y: i64 = (await d.read(1)).unwrap_or(0)
    (x + y - 2) as i32
""",
    "try_on_the_awaited_result": LEND + """\
impl Stream for Conn
    async fn read(self: @&Conn, n: i64) -> Result<i64, Errno>
        match @&*self
            Plain(a) =>
                let got: i64 = (await a.read(n))?
                Ok(got + 100)
            Other(b) =>
                let got: i64 = (await b.read(n))?
                Ok(got)
            Closed => Err(Errno.Inval)

fn main() -> i32
    var c: Conn = Conn.Plain(A { k: 0 })
    var d: Conn = Conn.Other(B { k: 0 })
    let x: i64 = (await c.read(1)).unwrap_or(0)
    let y: i64 = (await d.read(0 - 1)).unwrap_or(7)
    (x + y - 109) as i32
""",
    # The match as a statement, its arm awaiting twice through the binding.
    "statement": LEND + """\
async fn total(c: @&Conn, n: i64) -> i64
    var sum: i64 = 0
    match @&*c
        Plain(a) =>
            sum += (await a.read(n)).unwrap_or(0)
            sum += (await a.read(n)).unwrap_or(0)
        Other(b) =>
            sum += (await b.read(n)).unwrap_or(0)
        Closed =>
            sum = 0 - 1
    sum

fn main() -> i32
    var c: Conn = Conn.Plain(A { k: 0 })
    let got: i64 = await total(@&c, 1)
    (got - 5) as i32
""",
    # `match @place`: the bindings are shared references.
    "shared": LEND + """\
async fn bump(n: i64) -> i64
    n + 1

async fn look(c: @Conn) -> i64
    match @*c
        Plain(a) =>
            let m: i64 = await bump(a.k)
            m + a.k
        Other(b) => b.k
        Closed => 0

fn main() -> i32
    var c: Conn = Conn.Plain(A { k: 4 })
    let got: i64 = await look(@c)
    (got - 9) as i32
""",
}


@pytest.mark.integration
def test_lending_match_whose_arm_awaits(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        assert _exit_code(tmp_path, name, LEND_ROWS[name]) == 0

    _check_each(tmp_path, LEND_ROWS, check)


# A `match` whose arm returns early and awaits nothing, in an async fn whose
# result is move-only: nothing the match binds lives across an await, so its
# scrutinee needs no place in the future and no type told.
RETURN_ARM_AS_MET = r"""# expect: exit 0
# ritz1 refuses a `match` on a call whose arm returns early, in an async fn
# whose result holds a type with a `Drop`.
#
# No arm of the match awaits, and nothing it binds lives across the fn's one
# await, so LANGUAGE_SPEC 16.2 does not keep its scrutinee in the future.
# ritz0 compiles and runs this (exit 0). ritz1:
#
#   match_return_in_async_fn_with_drop_result_ritz1.ritz:40:26: error: cannot
#   infer the type of the `match`'s scrutinee, which `held`'s future holds
#   across an `await`: match a typed local (`let v: T = ...`)
#
# With `Result<i32, Errno>` for `held`'s result, or without `impl Drop for
# Held`, ritz1 accepts the same fn.
#
# Met in http/lib/tcp.ritz, `dial`: `match Ipv4Addr.parse(host)` in an async
# fn returning Result<TcpStream, StreamError>.

import ritzlib.drop
import ritzlib.errno { Errno }
import ritzlib.result { Result }

struct Num
    n: i32

impl Num
    fn parse(n: i32) -> Result<Num, Errno>
        if n < 0 then Err(Errno.Inval) else Ok(Num { n: n })

struct Held
    n: i32

impl Drop for Held
    fn drop(self: @&Held)
        self.n = 0

async fn dbl(x: i32) -> i32
    x * 2

async fn held(x: i32) -> Result<Held, Errno>
    let num: Num = match Num.parse(x)
        Ok(found) => found
        Err(e) => return Err(e)
    let d: i32 = await dbl(num.n)
    Ok(Held { n: d })

fn main() -> i32
    match await held(3)
        Ok(h) => h.n - 6
        Err(_) => 1
"""

RET = """\
import ritzlib.drop
import ritzlib.errno { Errno }
import ritzlib.result { Result }

var g_drops: i32 = 0

struct Num
    n: i32

impl Num
    fn parse(n: i32) -> Result<Num, Errno>
        if n < 0 then Err(Errno.Inval) else Ok(Num { n: n })

    fn check(self: @Num) -> Result<Num, Errno>
        if self.n < 0 then Err(Errno.Inval) else Ok(Num { n: self.n })

fn parse_num(n: i32) -> Result<Num, Errno>
    Num.parse(n)

fn small(n: i32) -> Result<i32, Errno>
    if n > 100 then Err(Errno.Inval) else Ok(n)

struct Held
    n: i32

impl Drop for Held
    fn drop(self: @&Held)
        g_drops += 1

async fn dbl(x: i32) -> i32
    x * 2

"""

# `held(3)` is Ok(6) and `held(-1)` the early Err; `drops` is how many `Held`
# are dropped by the two calls together.
RET_MAIN = """\

fn first() -> i32
    match await held(0 - 1)
        Ok(h) => 1
        Err(_) => 0

fn second() -> i32
    match await held(3)
        Ok(h) => h.n - 6
        Err(_) => 1

fn main() -> i32
    if first() != 0
        return 1
    if g_drops != EARLY
        return 2
    if second() != 0
        return 3
    if g_drops != BOTH
        return 4
    0
"""


def _ret(body: str, early: int, both: int) -> str:
    return RET + body + RET_MAIN.replace("EARLY", str(early)).replace("BOTH", str(both))


RETURN_ARM_ROWS = {
    "as_met": RETURN_ARM_AS_MET,
    "method_call_scrutinee": _ret(
        "async fn held(x: i32) -> Result<Held, Errno>\n    let given: Num = Num { n: x }\n"
        "    let num: Num = match given.check()\n        Ok(found) => found\n        Err(e) => return Err(e)\n"
        "    let d: i32 = await dbl(num.n)\n    Ok(Held { n: d })\n", 0, 1),
    "free_call_scrutinee": _ret(
        "async fn held(x: i32) -> Result<Held, Errno>\n"
        "    let num: Num = match parse_num(x)\n        Ok(found) => found\n        Err(e) => return Err(e)\n"
        "    let d: i32 = await dbl(num.n)\n    Ok(Held { n: d })\n", 0, 1),
    "try_beside_it": _ret(
        "async fn held(x: i32) -> Result<Held, Errno>\n"
        "    let num: Num = match Num.parse(x)\n        Ok(found) => found\n        Err(e) => return Err(e)\n"
        "    let k: i32 = small(num.n)?\n    let d: i32 = await dbl(k)\n    Ok(Held { n: d })\n", 0, 1),
    # A local the future keeps is live where the arm returns: dropped there, once.
    "with_a_slot_live": _ret(
        "async fn held(x: i32) -> Result<Held, Errno>\n    let g: Held = Held { n: 0 }\n"
        "    let t: i32 = await dbl(1)\n"
        "    let num: Num = match Num.parse(x)\n        Ok(found) => found\n        Err(e) => return Err(e)\n"
        "    let d: i32 = await dbl(num.n)\n    Ok(Held { n: d + g.n })\n", 1, 3),
    # The match as a statement, its arm returning.
    "statement": _ret(
        "async fn held(x: i32) -> Result<Held, Errno>\n    let g: Held = Held { n: 0 }\n"
        "    var got: i32 = 0\n"
        "    match Num.parse(x)\n        Ok(found) =>\n            got = found.n\n        Err(e) =>\n            return Err(e)\n"
        "    let d: i32 = await dbl(got)\n    Ok(Held { n: d + g.n })\n", 1, 3),
}


@pytest.mark.integration
def test_match_whose_arm_returns_needs_no_kept_scrutinee(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        assert _exit_code(tmp_path, name, RETURN_ARM_ROWS[name]) == 0

    _check_each(tmp_path, RETURN_ARM_ROWS, check)


# A local of a loop body that a later state of the same pass reads, when
# every mention of it is in an awaited call's operand: the future keeps it.
# As met, but for its sum: three passes of 7 + 7 are 42, where the program
# as met subtracts 28 (ritz0 and ritz1 both leave it 14).
LOOP_LOCAL_AS_MET = r"""# expect: exit 0
# ritz1 loses a span local of a loop body after the body's first await.
#
# `all_record` is declared in the loop body of an async fn and used by two
# awaited calls there. A local that lives across an await is kept in the
# future (LANGUAGE_SPEC 16.2), a loop body's included. ritz0 compiles and
# runs this (exit 0). ritz1 refuses the second use:
#
#   loop_local_span_after_await_ritz1.ritz:34:21: error: Unknown
#   identifier: all_record
#
# The same four lines outside a loop compile on ritz1.
#
# Met in cryptosec/lib/tls13_stream.ritz, `handshake`.

import ritzlib.errno { Errno }
import ritzlib.result { Result }
import ritzlib.span { Span }

async fn fill(buf: [u8]) -> Result<(), Errno>
    for i in 0..buf.len
        buf[i] = 7
    Ok(())

async fn sum(rounds: i32) -> Result<i64, Errno>
    var total: i64 = 0
    var round: i32 = 0
    loop
        round += 1
        if round > rounds
            return Ok(total)
        var record: [8]u8
        let all_record: [u8] = @record
        (await fill(all_record[0..4]))?
        (await fill(all_record[4..8]))?
        total += record[0] as i64 + record[7] as i64

fn main() -> i32
    match await sum(3)
        Ok(v) => (v - 42) as i32
        Err(_) => 1
"""

SPAN = """\
import ritzlib.errno { Errno }
import ritzlib.result { Result }
import ritzlib.span { Span }

struct Pair
    a: i64
    b: i64

async fn fill(buf: [u8]) -> Result<(), Errno>
    for i in 0..buf.len
        buf[i] = 7
    Ok(())

async fn bump(p: @&Pair) -> Result<(), Errno>
    p.a += 1
    p.b += 2
    Ok(())

"""


def _span(head: str, body: str, each: int) -> str:
    """`sum(3)`: three passes of `body` under the loop `head` opens, each adding `each`."""
    lines = "".join("        " + ln + "\n" for ln in body.splitlines())
    return (SPAN + "async fn sum(rounds: i32) -> Result<i64, Errno>\n    var total: i64 = 0\n" + head + lines
            + "    Ok(total)\n\nfn main() -> i32\n    match await sum(3)\n"
            + f"        Ok(v) => (v - {3 * each}) as i32\n        Err(_) => 1\n")


_LOOP = "    var round: i32 = 0\n    loop\n        round += 1\n        if round > rounds\n            break\n"
_WHILE = "    var round: i32 = 0\n    while round < rounds\n        round += 1\n"
_FOR = "    for round in 0..rounds\n"
_DECL = "var record: [8]u8\nlet all_record: [u8] = @record\n"
_TWO = _DECL + "(await fill(all_record[0..4]))?\n(await fill(all_record[4..8]))?\ntotal += (record[0] as i64) + (record[7] as i64)"

LOOP_LOCAL_ROWS = {
    "as_met": LOOP_LOCAL_AS_MET,
    "after_one_await": _span(_LOOP, _DECL + "(await fill(all_record[0..8]))?\n"
                             "total += (all_record[0] as i64) + (all_record[7] as i64)", 14),
    "after_two_awaits": _span(_LOOP, _TWO, 14),
    "after_three_awaits": _span(_LOOP, _DECL + "(await fill(all_record[0..2]))?\n(await fill(all_record[2..4]))?\n"
                                "(await fill(all_record[4..8]))?\ntotal += (record[1] as i64) + (record[3] as i64)", 14),
    "while_body": _span(_WHILE, _TWO, 14),
    "for_body": _span(_FOR, _TWO, 14),
    "struct_local": _span(_LOOP, "var p: Pair = Pair { a: 0, b: 0 }\n(await bump(@&p))?\n(await bump(@&p))?\n"
                          "total += p.a + p.b", 6),
}


@pytest.mark.integration
def test_loop_body_local_read_only_by_awaited_calls_is_kept(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        assert _exit_code(tmp_path, name, LOOP_LOCAL_ROWS[name]) == 0

    _check_each(tmp_path, LOOP_LOCAL_ROWS, check)


# A local of a loop body declared after the body's await: where a statement
# after it is lowered into states of its own (it awaits, jumps, or returns
# past a drop), or its own value returns early, the future keeps it.
LATE_LOCAL_AS_MET = r"""# expect: exit 0
# ritz1 (built 12:43) loses a loop-body local declared after the body's await.
#
# `n` is declared after the loop body's one await and read by a `for` and a
# `+=` in the same pass. ritz0 compiles this. ritz1:
#
#   loop_local_after_await_unknown_ritz1.ritz:36:18: error: Unknown
#   identifier: n
#
# With the `for` removed and `n` bound from a `match` whose arm returns
# (`let n: i64 = match step(..)` / `None => return None`) it is refused the
# same way. In the port it shows as "`drain_after$Future` has no field `n`"
# (http/test/test_stream.ritz:137) and "`Client$CannedStream_receive$Future`
# has no field `mode`" (http/lib/client.ritz:98, `let mode: BodyMode =
# resp.framing(..)?` after a `continue`). The ritz1 built at 11:58 compiled
# client.ritz.

import ritzlib.gvec { Vec, vec_zeroed }
import ritzlib.option { Option }
import ritzlib.span { Span, span_from_vec }

async fn dbl(x: i64) -> i64
    x * 2

fn step(buf: [u8]) -> Option<i64>
    if buf.len > 0 then Some(2) else None

async fn sum(want: i64) -> Option<i64>
    var chunk: Vec<u8> = vec_zeroed<u8>(8)
    var total: i64 = 0
    while total < want
        let more: i64 = await dbl(1)
        let n: i64 = 2
        for i in 0..n
            if chunk[i] != 0
                return None
        total += n
    Some(total)

fn main() -> i32
    match await sum(6)
        Some(got) => (got - 6) as i32
        None => 1
"""

LATE = """\
import ritzlib.drop
import ritzlib.errno { Errno }
import ritzlib.option { Option }
import ritzlib.result { Result }

struct Guard
    n: i64

impl Drop for Guard
    fn drop(self: @&Guard)
        pass

async fn dbl(x: i64) -> i64
    x * 2

fn small(n: i64) -> Result<i64, Errno>
    if n > 100 then Err(Errno.Inval) else Ok(n)

fn pick(n: i64) -> Option<i64>
    if n > 100 then None else Some(n)

"""

_LATE_BODIES = {
    "used_after_a_second_await": (
        "let more: i64 = await dbl(1)\nlet n: i64 = more + 1\nlet k: i64 = await dbl(n)\ntotal += n + k", 9),
    "try_after_a_continue": (
        "let more: i64 = await dbl(1)\nif total > 1000\n    continue\nlet m: i64 = small(more)?\ntotal += m", 2),
    "between_two_awaits": (
        "let first: i64 = await dbl(1)\nlet n: i64 = first * 5\nlet second: i64 = await dbl(2)\ntotal += n + second",
        14),
    "before_an_if_that_returns": (
        "let more: i64 = await dbl(1)\nlet n: i64 = more\nif n > 100\n    return Err(Errno.Inval)\ntotal += n", 2),
    "before_a_for_that_returns": (
        "let more: i64 = await dbl(1)\nlet n: i64 = more\nfor i in 0..n\n    if i > 100\n"
        "        return Err(Errno.Inval)\ntotal += n", 2),
    "from_a_match_whose_arm_returns": (
        "let more: i64 = await dbl(1)\nlet n: i64 = match pick(more)\n    Some(v) => v\n"
        "    None => return Err(Errno.Inval)\ntotal += n", 2),
}
_LATE_HEADS = {"loop": _LOOP, "while": _WHILE, "for": _FOR}


def _late(head: str, body: str, each: int) -> str:
    """As `_span`, with a local the future must drop live through the loop."""
    lines = "".join("        " + ln + "\n" for ln in body.splitlines())
    return (LATE + "async fn sum(rounds: i32) -> Result<i64, Errno>\n    let g: Guard = Guard { n: 0 }\n"
            "    var total: i64 = g.n\n" + head + lines
            + "    Ok(total)\n\nfn main() -> i32\n    match await sum(3)\n"
            + f"        Ok(v) => (v - {3 * each}) as i32\n        Err(_) => 1\n")


LATE_LOCAL_ROWS = {"as_met": LATE_LOCAL_AS_MET}
for _body, (_text, _each) in _LATE_BODIES.items():
    for _kind, _head in _LATE_HEADS.items():
        LATE_LOCAL_ROWS[f"{_body}_in_a_{_kind}"] = _late(_head, _text, _each)


@pytest.mark.integration
def test_loop_body_local_declared_after_the_await_is_kept(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        # Built as a package: the program as met holds a `Vec`, whose allocator is ritzlib's.
        pkg = _pkg(tmp_path, name, {"main.ritz": LATE_LOCAL_ROWS[name]})
        assert _pkg_run(pkg)[0] == 0

    _check_each(tmp_path, LATE_LOCAL_ROWS, check)


# A store to a field of a struct the future keeps by value assigns the place
# `self.name.f` in the future, whatever follows it.
STORE = """\
import ritzlib.drop

struct P
    a: i32
    b: i32
    xs: [4]i32

struct Outer
    p: P
    n: i32

struct Loud
    a: i32
    b: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        pass

async fn one() -> i32
    1

fn fresh() -> P
    P { a: 0, b: 0, xs: [0, 0, 0, 0] }

impl Outer
    async fn fill(self: @&Outer) -> i32
        let x: i32 = await one()
        self.p.a = x
        self.p.b = 41
        self.n += self.p.a + self.p.b
        self.n

"""

FIELD_STORE_ROWS = {
    "two_in_a_row": "    var p: P = fresh()\n    let x: i32 = await one()\n    p.a = x\n    p.b = 41\n    p.a + p.b\n",
    "one_before_the_tail": "    var p: P = fresh()\n    let x: i32 = await one()\n    p.a = x + 41\n    p.a\n",
    "before_the_await": "    var p: P = fresh()\n    p.a = 41\n    let x: i32 = await one()\n    p.a + x\n",
    "nested_path": ("    var o: Outer = Outer { p: fresh(), n: 0 }\n    let x: i32 = await one()\n"
                    "    o.p.a = x\n    o.p.b = 41\n    o.p.a + o.p.b\n"),
    "field_of_a_field_of_self": ("    var o: Outer = Outer { p: fresh(), n: 0 }\n    let got: i32 = await o.fill()\n"
                                 "    got + o.n - 42\n"),
    "compound": ("    var p: P = fresh()\n    let x: i32 = await one()\n    p.a += x\n    p.b += 40\n"
                 "    p.a += 1\n    p.a + p.b\n"),
    "indexed": ("    var p: P = fresh()\n    let x: i32 = await one()\n    p.xs[1] = x\n    p.xs[2] = 41\n"
                "    p.xs[1] + p.xs[2]\n"),
    "in_a_loop": ("    var p: P = fresh()\n    for i in 0..3\n        let x: i32 = await one()\n"
                  "        p.a += x\n        p.b = 39\n    p.a + p.b\n"),
    "of_a_local_with_a_drop": ("    var l: Loud = Loud { a: 0, b: 0 }\n    let x: i32 = await one()\n"
                               "    l.a = x\n    l.b = 41\n    l.a + l.b\n"),
}


@pytest.mark.integration
def test_field_store_to_a_struct_the_future_keeps(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        program = (STORE + "async fn run() -> i32\n" + FIELD_STORE_ROWS[name]
                   + "\nfn main() -> i32\n    (await run()) - 42\n")
        assert _exit_code(tmp_path, name, program) == 0

    _check_each(tmp_path, FIELD_STORE_ROWS, check)


# A `{name}` in a print literal of an async fn names the fn's local, wherever
# the future keeps it: the placeholders are parsed before the lowering moves
# the locals, and renamed with every other mention.
INTERP_AS_MET = r"""# ritz1 (built 15:25) refuses `{name}` in an interpolated literal inside an
# `async fn`: a parameter or a local named in `format_into`, `print`, ... is
# an "Unknown identifier", before or after the fn's await. ritz0 compiles this.
#
#   interpolation_in_async_fn_unknown_identifier_ritz1.ritz:16:25: error:
#   Unknown identifier: n
#
# The same with a local (`let m: i32 = n + 1` / "{m}"), with `print("n is
# {n}\n")`, and in an async method. The same fn without `async` compiles.
# In steven it shows first at lib/screen.ritz (Screen.approve's
# `format_into(@&ask, "{name} wants to change {path}, ...")`), and every
# async fn that formats a message has the shape (gate, startup, plugins,
# admin, repl, hooks, headless).

import ritzlib.string { String, string_new }

async fn tick() -> i32
    1

async fn count(n: i32) -> i32
    var said: String = string_new()
    format_into(@&said, "n is {n}")
    let answer: i32 = await tick()
    answer + (said.len() as i32)

fn main() -> i32
    let got: i32 = await count(3)
    if got > 0 then 0 else 1
"""

INTERP_HEAD = """\
import ritzlib.string { String, string_new }

struct Tally
    name: i32
    xs: [3]i32

async fn tick() -> i32
    7

impl Tally
    fn twice(self: @Tally) -> i32
        self.name * 2

    async fn told(self: @&Tally, by: i32) -> i32
        var said: String = string_new()
        format_into(@&said, "{self.name} by {by}")
        let t: i32 = await tick()
        format_into(@&said, ", {self.name}+{t} {self.twice()}")
        if said.eq("12 by 5, 12+7 24") then 42 else said.len() as i32

async fn count(n: i32) -> i32
    var said: String = string_new()
"""

# Each row is the rest of `count`'s body; `count(123)` is 42 when the text is right.
INTERP_ROWS = {
    "param_before_the_await": ('    format_into(@&said, "n is {n}")\n    let t: i32 = await tick()\n'
                               '    if said.eq("n is 123") then 35 + t else 1\n'),
    "param_after_the_await": ('    let t: i32 = await tick()\n    format_into(@&said, "n is {n}, t is {t}")\n'
                              '    if said.eq("n is 123, t is 7") then 42 else 1\n'),
    "local_before_the_await": ('    let m: i32 = n + 1\n    format_into(@&said, "m is {m}")\n    let t: i32 = await tick()\n'
                               '    if said.eq("m is 124") then 35 + t else 1\n'),
    "local_after_the_await": ('    let m: i32 = n + 1\n    let t: i32 = await tick()\n    format_into(@&said, "m is {m}")\n'
                              '    if said.eq("m is 124") then 35 + t else 1\n'),
    "local_only_in_the_literal_after": ('    let m: i32 = n + 1\n    await tick()\n    format_into(@&said, "{m}")\n'
                                        '    if said.eq("124") then 42 else 1\n'),
    "field_path_and_method_call": ('    var y: Tally = Tally { name: n, xs: [1, 2, 3] }\n    let t: i32 = await tick()\n'
                                   '    format_into(@&said, "{y.name} {y.twice()} {y.xs[1]} {said.len()} {n + t}")\n'
                                   '    if said.eq("123 246 2 10 130") then 42 else 1\n'),
    "in_a_loop_body": ('    var i: i32 = 0\n    while i < 3\n        let step: i32 = i * 10\n        let t: i32 = await tick()\n'
                       '        format_into(@&said, "{i}:{step}:{t} ")\n        i += 1\n'
                       '    if said.eq("0:0:7 1:10:7 2:20:7 ") then 42 else 1\n'),
    "loop_local_read_only_by_the_literal": ('    for i in 0..2\n        let step: i32 = (i as i32) + n\n        await tick()\n'
                                            '        format_into(@&said, "{step};")\n'
                                            '    if said.eq("123;124;") then 42 else 1\n'),
    "in_a_match_arm_binding": ('    let got: Option<i32> = Some(n)\n    match got\n        Some(v) =>\n            let t: i32 = await tick()\n'
                               '            format_into(@&said, "{v}/{t}")\n        None => pass\n'
                               '    if said.eq("123/7") then 42 else 1\n'),
    "an_async_method": ('    var y: Tally = Tally { name: 12, xs: [0, 0, 0] }\n    await y.told(5)\n'),
    "a_string_local": ('    format_into(@&said, "n={n}")\n    let t: i32 = await tick()\n    var out: String = string_new()\n'
                       '    format_into(@&out, "<{said.as_view()}> {t}")\n    if out.eq("<n=123> 7") then 42 else 1\n'),
}


@pytest.mark.integration
def test_interpolation_in_an_async_fn_as_met(ritz1_bin, tmp_path):
    assert _pkg_run(_pkg(tmp_path, "as_met", {"main.ritz": INTERP_AS_MET}))[0] == 0


@pytest.mark.integration
def test_interpolation_names_the_async_fns_locals(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        program = INTERP_HEAD + INTERP_ROWS[name] + "\nfn main() -> i32\n    (await count(123)) - 42\n"
        assert _pkg_run(_pkg(tmp_path, name, {"main.ritz": program}))[0] == 0

    _check_each(tmp_path, INTERP_ROWS, check)


# The print builtins take their placeholders the same way; what they wrote is the proof.
INTERP_PRINTS = """\
import ritzlib.io

async fn tick() -> i32
    7

struct Named
    id: i32

impl Named
    async fn say(self: @&Named, why: i32) -> i32
        print("id {self.id} why {why}\\n")
        let t: i32 = await tick()
        println("id {self.id} why {why} t {t}")
        t

async fn count(n: i32) -> i32
    print("n is {n}\\n")
    let m: i32 = n + 1
    let t: i32 = await tick()
    println("m is {m}, t is {t}")
    eprintln("n is {n}, t is {t}")
    eprint("{m}\\n")
    var who: Named = Named { id: m }
    t + await who.say(n)

fn main() -> i32
    (await count(3)) - 14
"""


@pytest.mark.integration
def test_print_builtins_interpolate_in_an_async_fn(ritz1_bin, tmp_path):
    code, out = _pkg_run(_pkg(tmp_path, "prints", {"main.ritz": INTERP_PRINTS}))
    assert code == 0
    assert out == "n is 3\nm is 4, t is 7\nid 4 why 3\nid 4 why 3 t 7\n"


# Two locals of one name in one async fn are two locals: each declaration has
# its own type, its own place (the future or the poll) and its own drop.
TWO_LOCALS_AS_MET = r"""# ritz1 (built 15:25) refuses two locals of one name in separate blocks of an
# `async fn` when the fn awaits between them, though neither lives across the
# await. ritz0 compiles this.
#
#   two_locals_one_name_in_async_fn_ritz1.ritz:28:13: error: ritz1 can't yet
#   keep `msg` across an `await` beside another `msg` declared in a statement
#   with none: name one of them differently
#
# The shape is every async fn that reports two failures the same way
# (`Err(why) =>` / `let msg: String = why.describe()` / `return ..` in two
# arms). In steven: src/main.ritz print_mode, interactive, scripted;
# src/harland.ritz run, one_shot, interactive, scripted, print_mode;
# lib/repl.ritz compact_session, one_turn; lib/https.ritz post_messages,
# dial, open_tls; lib/harland_https.ritz send, open_tls; lib/headless.ritz
# answer_turn; lib/plan.ritz exit_plan; lib/admin.ritz marketplace. Renaming
# one of each pair would compile, and is a change made only for the compiler.

import ritzlib.result { Result }
import ritzlib.string { String, string_from }

async fn tick() -> i32
    1

fn step(n: i32) -> Result<i32, String>
    if n > 0 then Ok(n) else Err(string_from("no"))

async fn run(n: i32) -> i32
    let a: i32 = match step(n)
        Ok(v) => v
        Err(why) =>
            let msg: String = why
            return msg.len() as i32
    let t: i32 = await tick()
    match step(a + t)
        Ok(v) => v
        Err(why) =>
            let msg: String = why
            msg.len() as i32

fn main() -> i32
    let got: i32 = await run(1)
    if got == 2 then 0 else 1
"""

TWO_LOCALS_HEAD = """\
import ritzlib.drop
import ritzlib.result { Result }
import ritzlib.string { String, string_from, string_new }

var g_log: i32 = 0

struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        g_log = g_log * 10 + self.id

struct P
    n: i32

struct Q
    m: i64
    n: i32

async fn tick() -> i32
    1

fn step(n: i32) -> Result<i32, String>
    if n > 0 then Ok(n) else Err(string_from("no"))

"""

# Each row is `async fn run(n: i32) -> i32` and what `run(1)` is to be.
TWO_LOCALS_ROWS = {
    "two_arms_two_types": (
        "    let a: i32 = match step(n)\n        Ok(v) => v\n        Err(why) =>\n            let msg: String = why\n"
        "            return msg.len() as i32\n    let t: i32 = await tick()\n    match step(a + t)\n"
        "        Ok(v) =>\n            let msg: i32 = v * 10\n            msg + 1\n"
        "        Err(why) =>\n            let msg: String = why\n            msg.len() as i32\n", 21),
    "one_alive_across_an_await_and_one_not": (
        "    var r: i32 = 0\n    if n > 0\n        let msg: String = string_from(\"abc\")\n        r += await tick()\n"
        "        r += msg.len() as i32\n    if n > 0\n        let msg: i32 = 10\n        r += msg\n    r\n", 14),
    "both_alive_across_awaits_in_their_own_arms": (
        "    var r: i32 = 0\n    match step(n)\n        Ok(v) =>\n            let msg: String = string_from(\"ab\")\n"
        "            r += await tick()\n            r += msg.len() as i32\n        Err(why) =>\n"
        "            let msg: Q = Q { m: 0, n: 5 }\n            r += await tick()\n            r += msg.n\n"
        "    match step(0 - n)\n        Ok(v) => pass\n        Err(why) =>\n            let msg: P = P { n: 20 }\n"
        "            r += await tick()\n            r += msg.n\n    r\n", 24),
    "an_if_and_its_else": (
        "    var r: i32 = 0\n    for i in 0..2\n        if i == 0\n            let x: P = P { n: 3 }\n"
        "            r += await tick()\n            r += x.n\n        else\n            let x: Q = Q { m: 9, n: 4 }\n"
        "            r += await tick()\n            r += x.n + (x.m as i32)\n    r\n", 18),
    "two_loop_bodies": (
        "    var r: i32 = 0\n    var i: i32 = 0\n    while i < 2\n        let x: i32 = i + n\n        r += await tick()\n"
        "        r += x\n        i += 1\n    for k in 0..2\n        let x: Q = Q { m: 0, n: 10 }\n"
        "        r += await tick()\n        r += x.n\n    r\n", 27),
    "one_block_after_another": (
        "    var r: i32 = 0\n    if n > 0\n        let x: P = P { n: 3 }\n        r += await tick()\n        r += x.n\n"
        "    if n > 0\n        let x: Q = Q { m: 0, n: 4 }\n        r += await tick()\n        r += x.n\n    r\n", 9),
    "stores_and_a_placeholder_follow_the_name": (
        "    var said: String = string_new()\n    if n > 0\n        var x: P = P { n: 2 }\n"
        "        await tick()\n        x.n = 4\n        x.n += 1\n        format_into(@&said, \"{x.n}\")\n"
        "    if n > 0\n        var x: i32 = 1\n        await tick()\n        x = 7\n        x += 1\n"
        "        format_into(@&said, \"{x}\")\n    if said.eq(\"58\") then 1 else 0\n", 1),
    "each_dropped_where_its_scope_ends": (
        "    if n > 0\n        let l: Loud = Loud { id: 1 }\n        await tick()\n    if n > 0\n        let l: Loud = Loud { id: 2 }\n"
        "        await tick()\n        if n > 0\n            let k: Loud = Loud { id: 3 }\n            await tick()\n"
        "    for i in 0..2\n        let l: Loud = Loud { id: 4 }\n        await tick()\n"
        "    if n > 0\n        let l: Loud = Loud { id: 5 }\n    g_log\n", 132445),
    "a_binding_of_the_name_in_another_arm": (
        "    var r: i32 = 0\n    match step(n)\n        Ok(v) =>\n            r += await tick()\n            r += v\n"
        "        Err(why) => pass\n    if n > 0\n        let v: i64 = 7\n        r += await tick()\n        r += v as i32\n"
        "    if n > 0\n        let v: P = P { n: 20 }\n        r += await tick()\n        r += v.n\n    r\n", 31),
}


# A local over a name still in scope stays refused, by the rule every fn has.
def _a_local_over_a_name_in_scope_stays_refused(tmp_path):
    program = (TWO_LOCALS_HEAD + "async fn run(n: i32) -> i32\n    let x: i32 = n\n    await tick()\n"
               "    if n > 0\n        let x: i64 = 2\n        await tick()\n    x\n"
               "\nfn main() -> i32\n    await run(1)\n")
    _refused(tmp_path, program, "a local can't reuse a name bound earlier in its fn: 'x'", (_line_of(program, "let x: i64"), 13))


@pytest.mark.integration
def test_two_locals_of_one_name_as_met(ritz1_bin, tmp_path):
    assert _pkg_run(_pkg(tmp_path, "as_met", {"main.ritz": TWO_LOCALS_AS_MET}))[0] == 0


@pytest.mark.integration
def test_two_locals_of_one_name_are_two_locals(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        body, want = TWO_LOCALS_ROWS[name]
        program = (TWO_LOCALS_HEAD + "async fn run(n: i32) -> i32\n" + body
                   + f"\nfn main() -> i32\n    (await run(1)) - {want}\n")
        assert _pkg_run(_pkg(tmp_path, name, {"main.ritz": program}))[0] == 0

    _check_each(tmp_path, TWO_LOCALS_ROWS, check)


# A `for` over an iterable that holds no await runs whole in its state; a
# `return` or `?` inside it leaves through the loop's scopes, then the fn's
# defers and drops, as from anywhere else.
FOR_ITER_AS_MET = r"""# ritz1 refuses a `?` inside a `for` over an iterable in an async fn, and
# words it as an await (there is none in the loop). ritz0 compiles this.
#
#   error: `await` inside a `for` over an iterable in an async fn is not
#   supported yet (AGAST #4013)
#
# Without the `?` in the loop body the same program compiles on ritz1. In
# steven: lib/mcp.ritz list_tools and list_prompts
# (`for t in list.items()` / `tools.push(tool_of(name, @t, index)?)`).

import ritzlib.gvec { Vec, vec_new }
import ritzlib.result { Result }
import ritzlib.span { Span, span_from_vec }

struct Page
    xs: Vec<i64>

impl Page
    fn items(self: @Page) -> Span<i64>
        span_from_vec<i64>(@self.xs)

async fn page(n: i64) -> Page
    var xs: Vec<i64> = vec_new<i64>()
    xs.push(n)
    xs.push(n + 1)
    Page { xs: xs }

fn small(x: i64) -> Result<i64, i64>
    if x < 100 then Ok(x) else Err(x)

async fn total(pages: i64) -> Result<i64, i64>
    var sum: i64 = 0
    var at: i64 = 0
    while at < pages
        let got: Page = await page(at)
        for x in got.items()
            sum += small(x)?
        at += 1
    Ok(sum)

fn main() -> i32
    match await total(2)
        Ok(got) => if got == 4 then 0 else 1
        Err(_) => 2
"""

FOR_ITER_HEAD = """\
import ritzlib.drop
import ritzlib.gvec { Vec, vec_new }
import ritzlib.result { Result }
import ritzlib.span { Span, span_from_vec }

var g_log: i32 = 0

struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        g_log = g_log * 10 + self.id

struct Page
    xs: Vec<i64>

impl Page
    fn items(self: @Page) -> Span<i64>
        span_from_vec<i64>(@self.xs)

fn page_of(n: i64) -> Page
    var xs: Vec<i64> = vec_new<i64>()
    xs.push(n)
    xs.push(n + 1)
    xs.push(n + 2)
    Page { xs: xs }

async fn tick() -> i64
    1

fn small(x: i64) -> Result<i64, i64>
    if x < 5 then Ok(x) else Err(x)

"""

# Each row: `async fn run(n: i64) -> Result<i64, i64>`'s body, then main's.
# The pages hold n, n+1, n+2; `small` is Err from 5 up.
FOR_ITER_ROWS = {
    "try_all_ok": (
        "    let got: Page = page_of(n)\n    var sum: i64 = await tick()\n    for x in got.items()\n        sum += small(x)?\n    Ok(sum)\n",
        "    match await run(1)\n        Ok(v) => if v == 7 then 0 else 1\n        Err(_) => 2\n"),
    "try_leaves_at_the_err": (
        "    let got: Page = page_of(n)\n    var sum: i64 = await tick()\n    for x in got.items()\n        sum += small(x)?\n"
        "        g_log += 1\n    g_log += 100\n    Ok(sum)\n",
        "    match await run(4)\n        Ok(_) => 1\n        Err(e) => if e == 5 and g_log == 1 then 0 else 2\n"),
    "return_in_the_body": (
        "    let got: Page = page_of(n)\n    await tick()\n    for x in got.items()\n        if x == n + 1\n            return Ok(x * 10)\n"
        "        g_log += 1\n    g_log += 100\n    Err(0)\n",
        "    match await run(1)\n        Ok(v) => if v == 20 and g_log == 1 then 0 else 1\n        Err(_) => 2\n"),
    "a_slot_live_and_a_defer_in_scope": (
        "    let a: Loud = Loud { id: 1 }\n    defer g_log = g_log * 10 + 7\n    let got: Page = page_of(n)\n    await tick()\n"
        "    let b: Loud = Loud { id: 2 }\n    for x in got.items()\n        let c: Loud = Loud { id: 3 }\n        small(x)?\n"
        "        g_log = g_log * 10 + 9\n    g_log = 0\n    Ok(0)\n",
        # 4 is Ok: its `c` drops (3) after the 9; 5 is Err: `c` (3), then `b` (2), the defer (7), `a` (1).
        "    match await run(4)\n        Ok(_) => 1\n        Err(e) => if e == 5 and g_log == 933271 then 0 else 2\n"),
    "the_same_falling_through": (
        "    let a: Loud = Loud { id: 1 }\n    defer g_log = g_log * 10 + 7\n    let got: Page = page_of(n)\n    await tick()\n"
        "    let b: Loud = Loud { id: 2 }\n    var sum: i64 = 0\n    for x in got.items()\n        let c: Loud = Loud { id: 3 }\n"
        "        sum += small(x)?\n    Ok(sum)\n",
        "    match await run(1)\n        Ok(v) => if v == 6 and g_log == 333271 then 0 else 1\n        Err(_) => 2\n"),
    "over_a_span": (
        "    var xs: Vec<i64> = vec_new<i64>()\n    xs.push(n)\n    xs.push(n + 4)\n    var sum: i64 = await tick()\n"
        "    for x in span_from_vec<i64>(@xs)\n        sum += small(x)?\n    Ok(sum)\n",
        "    match await run(1)\n        Ok(_) => 1\n        Err(e) => if e == 5 then 0 else 2\n"),
    "over_a_vec": (
        "    var xs: Vec<i64> = vec_new<i64>()\n    xs.push(n)\n    xs.push(n + 1)\n    var sum: i64 = await tick()\n"
        "    for x in xs\n        sum += small(x)?\n    Ok(sum)\n",
        "    match await run(1)\n        Ok(v) => if v == 4 then 0 else 1\n        Err(_) => 2\n"),
    "nested_in_a_while_that_awaits": (
        "    var sum: i64 = 0\n    var at: i64 = 0\n    while at < n\n        let got: Page = page_of(at)\n        sum += await tick()\n"
        "        for x in got.items()\n            sum += small(x)?\n        at += 1\n    Ok(sum)\n",
        # pages 0,1,2 and 1,2,3 pass (11 with the ticks); 2,3,4 pass (22); 3,4,5 fails at 5.
        "    match await run(4)\n        Ok(_) => 1\n        Err(e) => if e == 5 then 0 else 2\n"),
    "a_while_inside_it": (
        "    let got: Page = page_of(n)\n    let keep: Loud = Loud { id: 1 }\n    await tick()\n    for x in got.items()\n"
        "        var k: i64 = 0\n        while k < 3\n            let c: Loud = Loud { id: 3 }\n            if x + k == 6\n"
        "                return Err(x * 10 + k)\n            k += 1\n        g_log = g_log * 10 + 8\n    g_log = 0\n    Ok(0)\n",
        # x = 3: three turns (333), then 8; x = 4: k 0 and 1 (33); k 2 returns: `c` (3), `keep` (1).
        "    match await run(3)\n        Ok(_) => 1\n        Err(e) => if e == 42 and g_log == 33383331 then 0 else 2\n"),
    "one_inside_another": (
        "    let got: Page = page_of(n)\n    let keep: Loud = Loud { id: 1 }\n    var sum: i64 = await tick()\n"
        "    for x in got.items()\n        for y in got.items()\n            if x * y == 6\n                return Ok(sum * 100 + x * 10 + y)\n"
        "            sum += 1\n    Err(sum)\n",
        # 1*1 .. 1*3, 2*1, 2*2 pass (sum 6), 2*3 returns.
        "    match await run(1)\n        Ok(v) => if v == 623 and g_log == 1 then 0 else 1\n        Err(_) => 2\n"),
    "in_an_arm_run_with_the_loop": (
        "    let got: Page = page_of(n)\n    let keep: Loud = Loud { id: 1 }\n    await tick()\n    match small(n)\n"
        "        Ok(v) =>\n            for x in got.items()\n                if x > v\n                    return Ok(x)\n        Err(e) => return Err(e)\n"
        "    Ok(0)\n",
        "    match await run(1)\n        Ok(v) => if v == 2 and g_log == 1 then 0 else 1\n        Err(_) => 2\n"),
}


@pytest.mark.integration
def test_try_in_a_for_over_an_iterable_as_met(ritz1_bin, tmp_path):
    assert _pkg_run(_pkg(tmp_path, "as_met", {"main.ritz": FOR_ITER_AS_MET}))[0] == 0


@pytest.mark.integration
def test_return_from_a_for_over_an_iterable(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        body, main = FOR_ITER_ROWS[name]
        program = FOR_ITER_HEAD + "async fn run(n: i64) -> Result<i64, i64>\n" + body + "\nfn main() -> i32\n" + main
        assert _pkg_run(_pkg(tmp_path, name, {"main.ritz": program}))[0] == 0

    _check_each(tmp_path, FOR_ITER_ROWS, check)


# An await inside such a loop is still the open refusal.
def _await_in_a_for_over_an_iterable_is_refused(tmp_path):
    program = (FOR_ITER_HEAD + "async fn run(n: i64) -> Result<i64, i64>\n    let got: Page = page_of(n)\n    var sum: i64 = 0\n"
               "    for x in got.items()\n        sum += await tick()\n    Ok(sum)\n"
               "\nfn main() -> i32\n    match await run(1)\n        Ok(_) => 0\n        Err(_) => 1\n")
    _refused(tmp_path, program, "`await` inside a `for` over an iterable in an async fn is not supported yet")


# A `break` / `continue` in an arm of a match that is itself an arm's value
# is the loop's, wherever the outer match's scrutinee awaits.
JUMP_ARM_AS_MET = r"""# ritz0 crashes (AttributeError: '_Undefined' object has no attribute 'type',
# from _emit_assign_to_field) on a `let x: T = match await f()` whose Ok arm
# is an inner match with a `break` arm, in a loop of an async fn.
# In steven: lib/session.ritz receive (line 489), unchanged but for the
# `async`/`await`.
#
# ritz1 on the same file says: "function 'receive' declares a return type but
# can reach its end without producing a value" (12:1), which is wrong too:
# the fn ends in `Ok(sum)`.

import ritzlib.option { Option }
import ritzlib.result { Result }

var g_left: i32 = 3

async fn next_chunk() -> Result<Option<i32>, i32>
    if g_left == 0
        return Ok(None)
    g_left -= 1
    Ok(Some(g_left))

async fn receive() -> Result<i32, i32>
    var sum: i32 = 0
    loop
        let piece: i32 = match await next_chunk()
            Ok(next) =>
                match next
                    Some(p) => p
                    None => break
            Err(e) => return Err(e)
        sum += piece
    Ok(sum)

fn main() -> i32
    match await receive()
        Ok(sum) => sum - 3
        Err(_) => 1
"""

JUMP_ARM_HEAD = """\
import ritzlib.drop
import ritzlib.option { Option }
import ritzlib.result { Result }

var g_left: i32 = 4
var g_log: i32 = 0

struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        g_log = g_log * 10 + self.id

async fn next_chunk() -> Result<Option<i32>, i32>
    if g_left == 0
        return Ok(None)
    g_left -= 1
    Ok(Some(g_left))

async fn next_loud() -> Result<Option<Loud>, i32>
    if g_left == 0
        return Ok(None)
    g_left -= 1
    Ok(Some(Loud { id: g_left + 1 }))

async fn receive() -> Result<i32, i32>
    var sum: i32 = 0
"""

# Each row: the rest of `receive` (chunks 3, 2, 1, 0, then None), and main's Ok arm.
JUMP_ARM_ROWS = {
    "break": (
        "    loop\n        let piece: i32 = match await next_chunk()\n            Ok(next) =>\n                match next\n"
        "                    Some(p) => p\n                    None => break\n            Err(e) => return Err(e)\n"
        "        sum += piece\n    Ok(sum)\n", "Ok(v) => v - 6"),
    "continue": (
        "    while g_left > 0\n        let piece: i32 = match await next_chunk()\n            Ok(next) =>\n                match next\n"
        "                    Some(p) =>\n                        match p\n                            2 => continue\n"
        "                            _ => p\n                    None => continue\n            Err(e) => return Err(e)\n"
        "        sum += piece + 10\n    Ok(sum)\n", "Ok(v) => v - 34"),
    "return": (
        "    while sum >= 0\n        let piece: i32 = match await next_chunk()\n            Ok(next) =>\n                match next\n"
        "                    Some(p) => p\n                    None => return Ok(sum * 2)\n            Err(e) => return Err(e)\n"
        "        sum += piece\n    Ok(0)\n", "Ok(v) => v - 12"),
    "inner_match_a_statement": (
        "    loop\n        match await next_chunk()\n            Ok(next) =>\n                match next\n"
        "                    Some(p) =>\n                        sum += p\n                    None => break\n            Err(e) => return Err(e)\n"
        "        sum += 100\n    Ok(sum)\n", "Ok(v) => v - 406"),
    "owned_scrutinee": (
        "    loop\n        let piece: Loud = match await next_loud()\n            Ok(next) =>\n                match next\n"
        "                    Some(l) => l\n                    None => break\n            Err(e) => return Err(e)\n"
        "        sum += piece.id\n    Ok(sum * 10000 + g_log)\n", "Ok(v) => v - 104321"),
}


@pytest.mark.integration
def test_break_arm_in_a_let_match_as_met(ritz1_bin, tmp_path):
    assert _exit_code(tmp_path, "as_met", JUMP_ARM_AS_MET) == 0


@pytest.mark.integration
def test_jump_in_an_arm_of_an_arms_value(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        body, arm = JUMP_ARM_ROWS[name]
        program = (JUMP_ARM_HEAD + body + "\nfn main() -> i32\n    match await receive()\n        " + arm
                   + "\n        Err(_) => 99\n")
        assert _exit_code(tmp_path, name, program) == 0

    _check_each(tmp_path, JUMP_ARM_ROWS, check)


# Shapes the ported steven met, each reduced from the fn that had it; every
# one compiles under ritz0 and exits 0.
#   - an `if` or `match` that is a match arm's body where no value is wanted
#     stays a statement when the arm is lowered (no `else`, arms of no one type);
#   - `e?` of a `Result<(), E>` as an arm of a statement match;
#   - `match how` on `let how: @E = @place`, the arms awaiting or not;
#   - a move-only field of an owned local moved out after an await (`fired.refusal`,
#     `match submitted.refusal`), the local's other fields used after it;
#   - a fn-typed param with the name of another file's private fn is the param.
PORT_ROWS = {
    "match_and_if_as_arm_bodies_in_statement_position": {
        "main.ritz": r"""import ritzlib.option { Option }
import ritzlib.result { Result }
import ritzlib.string { String, string_from, string_new }

async fn install(n: i32) -> Result<i32, String>
    if n > 0 then Ok(n) else Err(string_from("bad"))

async fn permit(n: i32) -> Option<bool>
    if n == 0
        return None
    Some(n > 1)

async fn admin(verb: StrView, n: i32) -> i32
    var said: String = string_new()
    match verb
        "" => said = string_from("list")
        "install" =>
            match await install(n)
                Ok(p) =>
                    let q: i32 = (await install(p)).unwrap_or(0)
                    format_into(@&said, "installed {p}{q}")
                Err(why) => said = why
        _ => pass
    said.len() as i32

async fn gate(kind: i32, n: i32) -> i32
    var r: i32 = 0
    match kind
        1 =>
            let reply: Option<bool> = await permit(n)
            match reply
                Some(yes) =>
                    if not yes
                        return 50
                None => return 60
        2 => r = 2
        _ => pass
    r + 7

fn main() -> i32
    let a: i32 = await admin("install", 4)
    let b: i32 = await admin("install", 0)
    let c: i32 = await admin("", 0)
    let d: i32 = (await gate(1, 0)) + (await gate(1, 1)) + (await gate(1, 2)) + (await gate(2, 0))
    a * 100 + b * 10 + c + d - (1200 + 30 + 4 + 60 + 50 + 7 + 9)
""",
    },
    "unit_try_as_a_match_arm": {
        "main.ritz": r"""import ritzlib.result { Result }

enum Heard
    Reply(i32)
    Asked(i32)
    Other

var g_posts: i32 = 0

async fn tick() -> i32
    1

fn post(n: i32) -> Result<(), i32>
    if n > 5
        return Err(n)
    g_posts += n
    Ok(())

fn hear(n: i32) -> Heard
    if n == 3
        return Heard.Reply(n)
    if n == 2
        return Heard.Other
    Heard.Asked(n)

async fn listen(from: i32) -> Result<i32, i32>
    var n: i32 = from
    loop
        n += await tick()
        match hear(n)
            Heard.Reply(m) => return Ok(m * 10 + g_posts)
            Heard.Asked(q) => post(q)?
            Heard.Other => pass

fn main() -> i32
    let a: i32 = match await listen(0)
        Ok(v) => v
        Err(_) => 100
    let b: i32 = match await listen(5)
        Ok(_) => 100
        Err(e) => e
    a + b - 37
""",
    },
    "match_on_a_reference_local_arms_await": {
        "main.ritz": r"""import ritzlib.string { String, string_from }

enum Link
    Stdio(String, i32)
    Http(String)

struct Spec
    link: Link
    n: i32

async fn tick() -> i32
    1

async fn connect(spec: @Spec) -> i32
    let how: @Link = @spec.link
    match how
        Link.Stdio(command, n) =>
            let t: i32 = await tick()
            (command.len() as i32) + n + t
        Link.Http(url) =>
            let t: i32 = await tick()
            (url.len() as i32) + t

fn main() -> i32
    let a: Spec = Spec { link: Link.Stdio(string_from("abc"), 5), n: 0 }
    let b: Spec = Spec { link: Link.Http(string_from("ab")), n: 0 }
    let x: i32 = await connect(@a)
    let y: i32 = await connect(@b)
    x * 10 + y - 93
""",
    },
    "match_on_a_reference_local_arms_whole": {
        "main.ritz": r"""import ritzlib.string { String, string_from }

enum Link
    Stdio(String, i32)
    Http(String)

struct Spec
    link: Link
    n: i32

async fn tick() -> i32
    1

async fn connect(spec: @Spec) -> i32
    let how: @Link = @spec.link
    await tick()
    match how
        Link.Stdio(command, n) =>
            (command.len() as i32) + n + 1
        Link.Http(url) =>
            (url.len() as i32) + 1

fn main() -> i32
    let a: Spec = Spec { link: Link.Stdio(string_from("abc"), 5), n: 0 }
    let b: Spec = Spec { link: Link.Http(string_from("ab")), n: 0 }
    let x: i32 = await connect(@a)
    let y: i32 = await connect(@b)
    x * 10 + y - 93
""",
    },
    "field_of_an_owned_local_moved_out": {
        "main.ritz": r"""import ritzlib.option { Option }
import ritzlib.string { String, string_from }

struct Fired
    refusal: Option<String>
    out: String
    code: i32

async fn fire(n: i32) -> Fired
    Fired { refusal: Some(string_from("no")), out: string_from("abc"), code: n }

async fn held(n: i32) -> Option<String>
    let fired: Fired = await fire(n)
    fired.refusal

async fn pasted(n: i32) -> Option<String>
    let done: Fired = match await fire(n)
        f => f
    if done.code != 0 or done.out.is_empty()
        return None
    Some(done.out)

fn main() -> i32
    let a: Option<String> = await held(1)
    let b: Option<String> = await pasted(0)
    let c: Option<String> = await pasted(1)
    var r: i32 = 0
    match a
        Some(s) =>
            r += s.len() as i32
        None =>
            r += 100
    match b
        Some(s) =>
            r += (s.len() as i32) * 10
        None =>
            r += 100
    match c
        Some(_) =>
            r += 1000
        None => pass
    r - 32
""",
    },
    "field_moved_out_the_rest_dropped": {
        "main.ritz": r"""import ritzlib.drop

var g_log: i32 = 0

struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        g_log = g_log * 10 + self.id

struct Pair
    a: Loud
    b: Loud
    n: i32

async fn tick() -> i32
    1

async fn make() -> Pair
    Pair { a: Loud { id: 1 }, b: Loud { id: 2 }, n: 5 }

async fn first(keep: bool) -> Loud
    let other: Loud = Loud { id: 3 }
    let p: Pair = await make()
    let t: i32 = await tick()
    if keep
        return p.a
    await tick()
    p.b

fn main() -> i32
    let x: Loud = await first(true)
    let after_first: i32 = g_log
    let y: Loud = await first(false)
    let after_second: i32 = g_log
    # Each call drops the field it did not move and `other`, never the one returned.
    if x.id == 1 and y.id == 2 and (after_first == 23 or after_first == 32) and (after_second - after_first * 100 == 13 or after_second - after_first * 100 == 31)
        return 0
    1
""",
    },
    "field_moved_out_by_a_match_the_rest_used_after": {
        "main.ritz": r"""import ritzlib.option { Option }
import ritzlib.result { Result }
import ritzlib.string { String, string_from, string_new }

struct Fired
    refusal: Option<String>
    code: i32

async fn fire(n: i32) -> Fired
    if n == 0
        return Fired { refusal: None, code: 0 }
    Fired { refusal: Some(string_from("no")), code: n }

async fn after(n: i32, text: @&String)
    if n > 5
        return
    let fired: Fired = await fire(n)
    match fired.refusal
        Some(why) => format_into(text, "hook: {why.as_view()}")
        None => pass

async fn turn(n: i32) -> Result<String, String>
    let submitted: Fired = await fire(n)
    match submitted.refusal
        Some(why) => return Err(why)
        None => pass
    var prompt: String = string_from("ok")
    await fire(0)
    Ok(prompt)

fn main() -> i32
    var text: String = string_new()
    await after(1, @&text)
    await after(0, @&text)
    let a: i32 = match await turn(1)
        Ok(_) => 100
        Err(why) => why.len() as i32
    let b: i32 = match await turn(0)
        Ok(p) => p.len() as i32
        Err(_) => 100
    (text.len() as i32) + a * 10 + b - 30
""",
    },
    "fn_typed_param_named_as_another_files_private_fn": {
        "main.ritz": r"""import lib.https { fetch }

fn plain(n: i32) -> i32
    n + 100

async fn listen(dial: fn(i32) -> i32, n: i32) -> i32
    let got: i32 = await fetch(n)
    let stream: i32 = match dial(got)
        104 => 1
        _ => 0
    stream + dial(n)

fn main() -> i32
    (await listen(plain, 1)) - 102
""",
        "lib/https.ritz": r"""async fn settle() -> i32
    1

async fn dial(n: i32) -> i32
    n + await settle()

pub async fn fetch(n: i32) -> i32
    (await dial(n)) * 2
""",
    },
}


@pytest.mark.integration
def test_shapes_the_port_met(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        assert _pkg_run(_pkg(tmp_path, name, PORT_ROWS[name]))[0] == 0

    _check_each(tmp_path, PORT_ROWS, check)


# A move-only field moved out of a local the future keeps leaves the rest of
# the local where it is, as in an ordinary fn (LANGUAGE_SPEC §13): its other
# fields are read and moved after it, the whole of it is not, and what is
# left is dropped where the local's scope ends, or with the future.
PART_HEAD = r"""import ritzlib.drop
import ritzlib.io

var g_log: i32 = 0

struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        g_log = g_log * 10 + self.id

struct Pair
    a: Loud
    b: Loud
    n: i32

async fn tick() -> i32
    1

async fn make(k: i32) -> Pair
    Pair { a: Loud { id: k }, b: Loud { id: k + 1 }, n: 5 }

fn eat(l: Loud) -> i32
    l.id

fn whole(p: Pair) -> i32
    p.n

"""

PART_ROWS = {
    "the_rest_read_after_an_await": r"""async fn run() -> i32
    let p: Pair = await make(1)
    let x: i32 = eat(p.a)
    let t: i32 = await tick()
    # The rest of `p` is still there: a field read, a part lent.
    x + t + p.n + p.b.id

fn main() -> i32
    let got: i32 = await run()
    # `a` dropped by eat, `b` where the fn ends.
    if got == 9 and g_log == 12
        return 0
    1
""",
    "either_part_by_the_path": r"""async fn run(first: bool) -> i32
    let p: Pair = await make(1)
    var x: i32 = 0
    if first
        x = eat(p.a)
    else
        x = eat(p.b)
    await tick()
    x * 10 + p.n

fn main() -> i32
    let a: i32 = await run(true)
    let after_a: i32 = g_log
    let b: i32 = await run(false)
    if a == 15 and b == 25 and after_a == 12 and g_log == 1221
        return 0
    1
""",
    "assigned_whole_again": r"""async fn run() -> i32
    var p: Pair = await make(1)
    let x: i32 = eat(p.a)
    await tick()
    p = await make(5)
    await tick()
    x + p.a.id + p.b.id

fn main() -> i32
    let got: i32 = await run()
    # eat drops 1; the assignment drops the 2 that was left; the end drops 5 and 6.
    if got == 12 and g_log == 1256
        return 0
    1
""",
    "declared_in_a_loop": r"""async fn run() -> i32
    var sum: i32 = 0
    var i: i32 = 0
    while i < 3
        let p: Pair = await make(i * 2 + 1)
        if i != 1
            sum += eat(p.a)
        await tick()
        sum += p.n
        i += 1
    sum

fn main() -> i32
    let got: i32 = await run()
    if got == 21 and g_log == 12345656 - 12345656 + 12 * 10000 + 34 * 100 + 56
        return 0
    1
""",
    "assigned_whole_from_its_own_fields": r"""async fn run() -> i32
    var p: Pair = await make(1)
    let x: i32 = eat(p.a)
    await tick()
    p = Pair { a: Loud { id: 5 }, b: Loud { id: 6 }, n: p.n + p.b.id }
    await tick()
    x + p.a.id + p.b.id

fn main() -> i32
    let got: i32 = await run()
    # eat drops 1; the assignment drops the 2 that was left; the end drops 5 and 6.
    if got == 12 and g_log == 1256
        return 0
    1
""",
    "the_future_dropped_at_an_await": r"""async fn slow(k: i32) -> i32
    await tick()
    k

async fn run() -> i32
    let p: Pair = await make(1)
    let x: i32 = eat(p.a)
    let t: i32 = await slow(1)
    x + t + p.n

fn cut()
    var f = run()
    let done: bool = future_poll(@&f)

fn main() -> i32
    cut()
    # eat dropped `a`; the future, dropped at its await, drops the `b` it still holds.
    if g_log == 12
        return 0
    1
""",
}

# name: (program, the line that is refused, its column, the line of the move, its column)
PART_REFUSALS = {
    "the_whole_after_a_part": (r"""async fn run() -> i32
    let p: Pair = await make(1)
    let x: i32 = eat(p.a)
    await tick()
    x + whole(p)

fn main() -> i32
    await run()
""", "x + whole(p)", 15, "let x: i32 = eat(p.a)", 22),
    "the_part_twice": (r"""async fn run() -> i32
    let p: Pair = await make(1)
    let x: i32 = eat(p.a)
    await tick()
    x + eat(p.a)

fn main() -> i32
    await run()
""", "x + eat(p.a)", 13, "let x: i32 = eat(p.a)", 22),
    "in_a_loop_it_is_declared_outside": (r"""async fn run() -> i32
    let p: Pair = await make(1)
    var x: i32 = 0
    var i: i32 = 0
    while i < 2
        x += eat(p.a)
        await tick()
        i += 1
    x

fn main() -> i32
    await run()
""", "x += eat(p.a)", 18, "x += eat(p.a)", 18),
}


@pytest.mark.integration
def test_a_field_moved_out_of_a_kept_local(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        assert _pkg_run(_pkg(tmp_path, name, {"main.ritz": PART_HEAD + PART_ROWS[name]}))[0] == 0

    _check_each(tmp_path, PART_ROWS, check)


@pytest.mark.integration
def test_a_field_moved_out_is_gone(ritz1_bin, tmp_path):
    """The refusal an ordinary fn gets: the part is named, with where it was moved."""
    def check(tmp_path, name):
        body, at, col, moved, moved_col = PART_REFUSALS[name]
        program = PART_HEAD + body
        said = _pkg_refused(_pkg(tmp_path, name, {"main.ritz": program}))
        errors = [ln for ln in said.splitlines() if ": error: " in ln]
        assert len(errors) == 1, said
        line = _line_of(program, at)
        moved_line = line if moved == at else _line_of(program, moved)
        assert re.search(rf":{line}:{col}: error: use of moved value: `p\.a` \(moved at .*:{moved_line}:{moved_col}\)", errors[0]), said

    _check_each(tmp_path, PART_REFUSALS, check)


# A future is built once, where it is kept: a child's in its field of the
# awaiting future, a sync fn's `await f(..)` in that fn's frame.  A poll fn's
# frame holds no future, so a chain of awaits costs the stack the outermost
# future once and a few words a level.
FRAME_CHAIN = r"""async fn tick() -> i32
    1

async fn leaf(n: i32) -> i32
    var buf: [65536]u8 = [0; 65536]
    buf[0] = n as u8
    buf[65535] = 2
    let t: i32 = await tick()
    (buf[0] as i32) + (buf[65535] as i32) + t

async fn mid(n: i32) -> i32
    var buf: [65536]u8 = [0; 65536]
    buf[1] = 3
    let a: i32 = await leaf(n)
    a + (buf[1] as i32)

async fn top(n: i32) -> i32
    var buf: [65536]u8 = [0; 65536]
    buf[2] = 4
    let a: i32 = await mid(n)
    a + (buf[2] as i32)

fn main() -> i32
    let got: i32 = await top(1)
    got - 11
"""


def _fn_bodies(ir: str) -> dict:
    """Each defined fn's IR lines, by its symbol."""
    bodies, name = {}, None
    for line in ir.splitlines():
        if line.startswith("define "):
            name = re.search(r'@"?([^"(]+)"?\(', line).group(1)
            bodies[name] = []
        elif line == "}":
            name = None
        elif name is not None:
            bodies[name].append(line)
    return bodies


def _under_stack(kb: int):
    """A preexec_fn that bounds the child's stack to `kb` KiB."""
    import resource

    def bound():
        resource.setrlimit(resource.RLIMIT_STACK, (kb * 1024, kb * 1024))
    return bound


@pytest.mark.integration
def test_a_poll_fn_keeps_no_future_in_its_frame(ritz1_bin, tmp_path):
    """Three futures deep, each holding a 64 KiB local: 192 KiB of futures, on a 256 KiB stack."""
    exe, ll = _build(tmp_path, "chain", FRAME_CHAIN)
    bodies = _fn_bodies(ll.read_text())
    polls = {name: body for name, body in bodies.items() if name.endswith("$poll")}
    assert len(polls) == 4, sorted(bodies)
    for name, body in polls.items():
        big = [ln for ln in body if " = alloca " in ln and ("$Future" in ln or "[65536 x" in ln)]
        assert not big, (name, big)
    # main keeps the one future it awaits, and builds it there.
    kept = [ln for ln in bodies["main"] if " = alloca %" in ln]
    assert len(kept) == 1 and "top$Future" in kept[0], kept
    assert not any("__ritz_sret_copy" in ln for ln in bodies["main"]), bodies["main"]
    run = subprocess.run([str(exe)], capture_output=True, timeout=60, check=False,
                         preexec_fn=_under_stack(256))
    assert run.returncode == 0, run


# A sync fn's `await` of a call whose result holds a reference: the result is
# moved out of the future the fn drove in its own frame, and points at
# nothing of it.
VIEW_FROM_A_SYNC_AWAIT = r"""import ritzlib.string { String, string_from }

struct Client
    name: String

impl Client
    pub async fn receive(self: @Client) -> StrView
        self.name.as_view()

async fn label(c: @Client) -> StrView
    c.name.as_view()

fn first(c: @Client) -> StrView
    await c.receive()

fn second(c: @Client) -> StrView
    await label(c)

fn main() -> i32
    let c: Client = Client { name: string_from("abc") }
    (first(@c).len() as i32) + (second(@c).len() as i32) - 6
"""


@pytest.mark.integration
def test_a_sync_await_gives_a_view(ritz1_bin, tmp_path):
    assert _pkg_run(_pkg(tmp_path, "view", {"main.ritz": VIEW_FROM_A_SYNC_AWAIT}))[0] == 0


# A `match` on a bare async call would match its future: the bare call's
# refusal (LANGUAGE_SPEC §16.2), at the call.
BARE_MATCH_HEAD = """\
import ritzlib.result { Result }

struct Reply
    n: i32

impl Reply
    pub async fn rest(self: @&Reply) -> Result<i32, i32>
        Ok(self.n)

async fn rest_of(n: i32) -> Result<i32, i32>
    Ok(n)

"""

BARE_MATCH_ROWS = {
    "a_method_in_a_sync_fn": (
        "fn main() -> i32\n    var reply: Reply = Reply { n: 1 }\n    match reply.rest()\n"
        "        Ok(v) => return v - 1\n        Err(_) => return 1\n", "match reply.rest()", "rest", "reply.rest"),
    "a_fn_in_an_async_fn": (
        "async fn go() -> i32\n    match rest_of(1)\n        Ok(v) => return v - 1\n        Err(_) => return 1\n"
        "\nfn main() -> i32\n    await go()\n", "match rest_of(1)", "rest_of", "rest_of"),
    "a_match_that_is_a_value": (
        "fn main() -> i32\n    var reply: Reply = Reply { n: 1 }\n    let got: i32 = 0\n    match reply.rest()\n"
        "        Ok(v) => v - 1\n        Err(_) => got\n", "match reply.rest()", "rest", "reply.rest"),
}


@pytest.mark.integration
def test_a_match_on_a_bare_async_call_is_refused(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        body, at, callee, written = BARE_MATCH_ROWS[name]
        program = BARE_MATCH_HEAD + body
        _refused(tmp_path, program,
                 f"calling async fn `{callee}` without `await` builds its future and drops it; "
                 f"its body never runs: write `await {written}(...)`",
                 at=(_line_of(program, at), 11))

    _check_each(tmp_path, BARE_MATCH_ROWS, check)


# A trait's name and a type's are two names (LANGUAGE_SPEC §15.3): `trait
# Hash` in one module and `struct Hash` or `enum Hash` in another are no
# twins, neither is renamed, and a file may see both.
TRAIT_AND_TYPE_ROWS = {
    "private_trait_and_private_struct": {
        "main.ritz": r"""import ritzlib.option { Option }
import lib.keys

struct Hash
    fields: i32
    seed: i32

fn pick(h: @&Hash, want: bool) -> Option<@&Hash>
    if want
        return Some(h)
    None

fn main() -> i32
    var h: Hash = Hash { fields: 3, seed: 4 }
    let k: Key = Key { n: 2 }
    let got: i32 = match pick(@&h, true)
        Some(found) => found.fields + found.seed
        None => 0
    got + key_hash(@k) - 70
""",
        "lib/keys.ritz": r"""trait Hash
    fn hash(self: @Self, seed: i32) -> i32

pub struct Key
    n: i32

impl Hash for Key
    fn hash(self: @Key, seed: i32) -> i32
        self.n * 31 + seed

pub fn key_hash(k: @Key) -> i32
    k.hash(1)
""",
    },
    "pub_trait_and_a_struct_of_the_importer": {
        "main.ritz": r"""import ritzlib.option { Option }
import lib.keys

struct Hash
    fields: i32
    seed: i32

fn pick(h: @&Hash, want: bool) -> Option<@&Hash>
    if want
        return Some(h)
    None

fn main() -> i32
    var h: Hash = Hash { fields: 3, seed: 4 }
    let k: Key = Key { n: 2 }
    let got: i32 = match pick(@&h, true)
        Some(found) => found.fields + found.seed
        None => 0
    got + key_hash(@k) - 70
""",
        "lib/keys.ritz": r"""pub trait Hash
    fn hash(self: @Self, seed: i32) -> i32

pub struct Key
    n: i32

impl Hash for Key
    fn hash(self: @Key, seed: i32) -> i32
        self.n * 31 + seed

pub fn key_hash(k: @Key) -> i32
    k.hash(1)
""",
    },
    "pub_trait_and_a_pub_struct_of_another_module": {
        "main.ritz": r"""import lib.keys
import lib.own { Hash, Mine }

fn main() -> i32
    let m: Mine = Mine { n: 5 }
    let k: Key = Key { n: 2 }
    m.hash(2) + key_hash(@k) - 70
""",
        "lib/keys.ritz": r"""pub trait Hash
    fn hash(self: @Self, seed: i32) -> i32

pub struct Key
    n: i32

impl Hash for Key
    fn hash(self: @Key, seed: i32) -> i32
        self.n * 31 + seed

pub fn key_hash(k: @Key) -> i32
    k.hash(1)
""",
        "lib/own.ritz": r"""pub struct Hash
    fields: i32

pub struct Mine
    n: i32

impl Mine
    pub fn hash(self: @Mine, seed: i32) -> i32
        self.n + seed
""",
    },
    "trait_and_enum": {
        "main.ritz": r"""import lib.keys

enum Hash
    Empty
    Of(i32)

fn weight(h: @Hash) -> i32
    match h
        Hash.Empty => 0
        Hash.Of(n) => n

fn main() -> i32
    let h: Hash = Hash.Of(7)
    let k: Key = Key { n: 2 }
    weight(@h) + key_hash(@k) - 70
""",
        "lib/keys.ritz": r"""trait Hash
    fn hash(self: @Self, seed: i32) -> i32

pub struct Key
    n: i32

impl Hash for Key
    fn hash(self: @Key, seed: i32) -> i32
        self.n * 31 + seed

pub fn key_hash(k: @Key) -> i32
    k.hash(1)
""",
    },
}


@pytest.mark.integration
def test_a_trait_and_a_type_of_one_name_are_two_names(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        assert _pkg_run(_pkg(tmp_path, name, TRAIT_AND_TYPE_ROWS[name]))[0] == 0

    _check_each(tmp_path, TRAIT_AND_TYPE_ROWS, check)


# A renamed trait twin beside a type of its name in one file: the trait
# and the type are renamed apart, each by its own kind.
TRAIT_TWIN_BESIDE_A_TYPE = {
    "main.ritz": """import lib.keys
import lib.words

fn main() -> i32
    let k: Key = Key { n: 2 }
    key_hash(@k) + word_hash() - 70
""",
    "lib/keys.ritz": TRAIT_AND_TYPE_ROWS["private_trait_and_private_struct"]["lib/keys.ritz"],
    "lib/words.ritz": """trait Hash
    fn hash(self: @Self) -> i32

struct Hash
    fields: i32

impl Hash for Hash
    fn hash(self: @Hash) -> i32
        self.fields

pub fn word_hash() -> i32
    let h: Hash = Hash { fields: 7 }
    h.hash()
""",
}


@pytest.mark.integration
def test_a_renamed_trait_beside_a_type_of_its_name_runs(ritz1_bin, tmp_path):
    assert _pkg_run(_pkg(tmp_path, "beside", TRAIT_TWIN_BESIDE_A_TYPE))[0] == 0


# Two traits of one name in two modules are two traits (LANGUAGE_SPEC §15.3,
# the rule for types): an impl, a bound and the async-ness check each mean
# the trait in the namespace of the file they are written in.  A file with
# both in its namespace is refused, naming both.
TWO_TRAITS_AS_MET = {
    "main.ritz": r"""# Two modules each declare a trait `Write`; one's `write_all` is async.
# Neither module imports the other. A program that imports a type from each
# is refused by both compilers, each checking one impl against the other
# module's trait of the same name:
#
#   ritz1: lib/wire.ritz:9:5: error: `write_all` is not an `async fn` in
#          trait `Write`, so `Socket`'s can't be
#   ritz0: lib/disk.ritz:9:5: `write_all` is an `async fn` in trait `Write`,
#          so `File`'s must be too
#
# Before the port both `Write`s had ordinary methods of one signature, so
# the mix-up could not show.
#
# Met building grab on ritz1: ritzlib/fs/atomic.ritz:163 (`impl Write for
# LockFile`, ritzlib's own `Write`) against cryptosec/lib/tls13_stream.ritz's
# `Write`.
#
# Run from this directory:
#   ritz1 main.ritz -o main.ll -I <projects/ritz> --source-root .
#   RITZ_PATH=<projects/ritz>:. python3 <projects/ritz>/ritz0/ritz0.py main.ritz -o main.ll

import lib.disk { File }
import lib.wire { Socket }

fn main() -> i32
    var f: File = File { total: 0 }
    var s: Socket = Socket { total: 0 }
    let a: i32 = f.write_all(2)
    let b: i32 = await s.write_all(3)
    a + b - 5
""",
    "lib/disk.ritz": r"""# One module's `Write`: an ordinary method.
pub trait Write
    fn write_all(self: @&Self, n: i32) -> i32

pub struct File
    total: i32

impl Write for File
    fn write_all(self: @&File, n: i32) -> i32
        self.total += n
        self.total
""",
    "lib/wire.ritz": r"""# Another module's `Write`: an async method.
pub trait Write
    async fn write_all(self: @&Self, n: i32) -> i32

pub struct Socket
    total: i32

impl Write for Socket
    async fn write_all(self: @&Socket, n: i32) -> i32
        self.total += n
        self.total
""",
}

TT_DISK = """\
pub trait Write
    fn write_all(self: @&Self, n: i32) -> i32

pub struct File
    total: i32

impl Write for File
    fn write_all(self: @&File, n: i32) -> i32
        self.total += n
        self.total

pub fn put<W: Write>(w: @&W, n: i32) -> i32
    w.write_all(n)
"""

TT_WIRE = """\
pub trait Write
    async fn write_all(self: @&Self, n: i32) -> i32

pub struct Socket
    total: i32

impl Write for Socket
    async fn write_all(self: @&Socket, n: i32) -> i32
        self.total += n
        self.total

pub async fn send<W: Write>(w: @&W, n: i32) -> i32
    await w.write_all(n)
"""

TT_MAIN = """\
import disk { File, put }
import wire { Socket, send }

fn main() -> i32
    var f: File = File { total: 0 }
    var s: Socket = Socket { total: 0 }
    let a: i32 = f.write_all(2)
    let b: i32 = await s.write_all(3)
    let c: i32 = put(@&f, 10)
    let d: i32 = await send(@&s, 20)
    a + b + c + d - 40
"""

# Both ordinary, of two signatures.
TT_WIRE_PLAIN = """\
pub trait Write
    fn write_all(self: @&Self, n: i32, times: i32) -> i32

pub struct Socket
    total: i32

impl Write for Socket
    fn write_all(self: @&Socket, n: i32, times: i32) -> i32
        self.total += n * times
        self.total

pub fn send<W: Write>(w: @&W, n: i32) -> i32
    w.write_all(n, 2)
"""

TT_MAIN_PLAIN = """\
import disk { File, put }
import wire { Socket, send }

fn main() -> i32
    var f: File = File { total: 0 }
    var s: Socket = Socket { total: 0 }
    let a: i32 = f.write_all(2)
    let b: i32 = s.write_all(3, 1)
    let c: i32 = put(@&f, 10)
    let d: i32 = send(@&s, 10)
    a + b + c + d - 40
"""

# One type with an impl of each: its `write_all` would be two fns of one name.
TT_BASE = "pub struct T\n    total: i32\n"
TT_MAIN_ONE_TYPE = """\
import base { T }
import disk { put }
import wire { send }

fn main() -> i32
    var t: T = T { total: 0 }
    let c: i32 = put(@&t, 10)
    let d: i32 = await send(@&t, 20)
    c + d - 40
"""

TWO_TRAIT_ROWS = {
    "as_met": TWO_TRAITS_AS_MET,
    "a_bound_in_each_module": {"main.ritz": TT_MAIN, "disk.ritz": TT_DISK, "wire.ritz": TT_WIRE},
    "ordinary_of_two_signatures": {"main.ritz": TT_MAIN_PLAIN, "disk.ritz": TT_DISK, "wire.ritz": TT_WIRE_PLAIN},
}


@pytest.mark.integration
def test_two_traits_of_one_name_in_two_modules(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        assert _pkg_run(_pkg(tmp_path, name, TWO_TRAIT_ROWS[name]))[0] == 0

    _check_each(tmp_path, TWO_TRAIT_ROWS, check)


def _pkg_refused(pkg: Path) -> str:
    """ritz1 refuses `pkg`/main.ritz: what it said."""
    comp = subprocess.run([str(RITZ1_BIN), str(pkg / "main.ritz"), "-o", str(pkg / "main.ll"),
                           "-I", str(pkg), "-I", str(RITZ_ROOT)],
                          cwd=pkg, env=dict(os.environ, RITZ_PATH=f"{pkg}:{RITZ_ROOT}"),
                          capture_output=True, text=True, timeout=300, check=False)
    assert comp.returncode != 0, "accepted"
    return comp.stdout + comp.stderr


@pytest.mark.integration
def test_a_file_with_two_traits_of_one_name_is_refused(ritz1_bin, tmp_path):
    """Both modules imported whole: both `Write`s are in main's namespace."""
    whole = TT_MAIN.replace(" { File, put }", "").replace(" { Socket, send }", "")
    pkg = _pkg(tmp_path, "whole", {"main.ritz": whole, "disk.ritz": TT_DISK, "wire.ritz": TT_WIRE})
    said = _pkg_refused(pkg)
    assert "Conflicting trait definition for 'Write': defined in both" in said, said
    assert "disk.ritz" in said and "wire.ritz" in said and "main.ritz sees both" in said, said


@pytest.mark.integration
def test_a_listed_trait_is_in_the_importers_namespace(ritz1_bin, tmp_path):
    """A selective import brings in what it lists: naming `Write` from each is both."""
    listed = TT_MAIN.replace("{ File, put }", "{ File, put, Write }").replace("{ Socket, send }",
                                                                              "{ Socket, send, Write }")
    pkg = _pkg(tmp_path, "listed", {"main.ritz": listed, "disk.ritz": TT_DISK, "wire.ritz": TT_WIRE})
    said = _pkg_refused(pkg)
    assert "Conflicting trait definition for 'Write': defined in both" in said, said


@pytest.mark.integration
def test_one_type_with_an_impl_of_each_is_refused(ritz1_bin, tmp_path):
    """`T.write_all` twice: refused at one impl's method, naming the other's file."""
    disk = "import base { T }\n\n" + TT_DISK.replace("File", "T").replace("pub struct T\n    total: i32\n\n", "")
    wire = "import base { T }\n\n" + TT_WIRE.replace("Socket", "T").replace("pub struct T\n    total: i32\n\n", "")
    pkg = _pkg(tmp_path, "one_type", {"main.ritz": TT_MAIN_ONE_TYPE, "base.ritz": TT_BASE,
                                      "disk.ritz": disk, "wire.ritz": wire})
    said = _pkg_refused(pkg)
    assert "`T.write_all` is already defined at" in said, said
    assert "disk.ritz" in said and "wire.ritz" in said, said


# A private fn is its own file's (LANGUAGE_SPEC §15.3): an `await` of it in
# an async fn of that file means it in every object that lowers the async
# fn's body, whatever else of that name the program holds.
TWO_FNS_AS_MET = {
    "main.ritz": r"""# Two modules each have a fn `dial`: lib/tcp.ritz's is private and async,
# lib/phone.ritz's is public and ordinary. lib/tcp.ritz does not import
# lib/phone.ritz, so its `await dial(..)` can only mean its own (LANGUAGE_SPEC
# 15.3). ritz1 and ritz0 both resolve it to the other module's:
#   lib/tcp.ritz:3:5: `await dial(..)`: a poll source returns `Option<T>`
#   (`None` while Pending, `Some(v)` when Ready); `dial` does not
#
# Met testing adele on ritz1 (test unit https.ritz):
#   http/lib/tcp.ritz:37:9: error: `await dial(..)`: a poll source returns
#   `Option<T>` (`None` while Pending, `Some(v)` when Ready); `dial` does not
# http/lib/tcp.ritz's private `async fn dial` against ssh/lib/harland/
# client.ritz's `pub fn dial`, or another `dial` of that program.
#
# Run from this directory:
#   ritz1 main.ritz -o main.ll -I <projects/ritz> --source-root .
#   RITZ_PATH=<projects/ritz>:. python3 <projects/ritz>/ritz0/ritz0.py main.ritz -o main.ll

import lib.phone { dial }
import lib.tcp { connect }

fn main() -> i32
    let a: i32 = dial(2)
    let b: i32 = await connect(3)
    a + b - 8
""",
    "lib/phone.ritz": r"""# Another module with a fn `dial`, public and ordinary.
pub fn dial(number: i32) -> i32
    number * 2
""",
    "lib/tcp.ritz": r"""# A module with a private async fn `dial`.
pub async fn connect(port: i32) -> i32
    await dial(port, 1)

async fn dial(port: i32, tries: i32) -> i32
    port + tries
""",
}

TF_TCP = ("pub async fn connect(port: i32) -> i32\n    await dial(port, 1)\n\n"
          "async fn dial(port: i32, tries: i32) -> i32\n    port + tries\n")

TWO_FN_ROWS = {
    "as_met": TWO_FNS_AS_MET,
    # Each file's private `step`, of two signatures and so two futures.
    "two_private_async_fns": {
        "main.ritz": ("import a { run_a }\nimport b { run_b }\n\nfn main() -> i32\n"
                      "    (await run_a(1)) + (await run_b(2)) - 22\n"),
        "a.ritz": ("pub async fn run_a(n: i32) -> i32\n    await step(n)\n\n"
                   "async fn step(n: i32) -> i32\n    n + 1\n"),
        "b.ritz": ("pub async fn run_b(n: i32) -> i32\n    let k: i32 = await step(n, 5)\n    k * 2\n\n"
                   "async fn step(n: i32, k: i32) -> i32\n    n * k\n"),
    },
    "private_async_beside_the_inputs_own": {
        "main.ritz": ("import tcp { connect }\n\nfn dial(n: i32) -> i32\n    n * 2\n\nfn main() -> i32\n"
                      "    dial(2) + (await connect(3)) - 8\n"),
        "tcp.ritz": TF_TCP,
    },
    "private_async_method_caller": {
        "main.ritz": ("import phone { dial }\nimport tcp { Line }\n\nfn main() -> i32\n"
                      "    var l: Line = Line { port: 3 }\n    dial(2) + (await l.connect()) - 8\n"),
        "phone.ritz": "pub fn dial(number: i32) -> i32\n    number * 2\n",
        "tcp.ritz": ("pub struct Line\n    port: i32\n\nimpl Line\n    pub async fn connect(self: @&Line) -> i32\n"
                     "        await dial(self.port, 1)\n\nasync fn dial(port: i32, tries: i32) -> i32\n    port + tries\n"),
    },
    "private_poll_source_beside_a_pub_async_fn": {
        "main.ritz": ("import other { ready }\nimport gate { wait }\n\nfn main() -> i32\n"
                      "    (await ready(2)) + (await wait(3)) - 7\n"),
        "other.ritz": "pub async fn ready(n: i32) -> i32\n    n * 2\n",
        "gate.ritz": ("import ritzlib.option { Option }\n\npub async fn wait(n: i32) -> i32\n    await ready(n)\n\n"
                      "fn ready(n: i32) -> Option<i32>\n    Some(n)\n"),
    },
    # An ordinary private helper an async body calls types its `let`.
    "private_helper_types_a_let": {
        "main.ritz": ("import other { width }\nimport gate { wait }\n\nfn main() -> i32\n"
                      "    (width() as i32) + (await wait(3)) - 12\n"),
        "other.ritz": "pub fn width() -> u8\n    4\n",
        "gate.ritz": ("pub async fn wait(n: i32) -> i32\n    let w = width()\n    let m: i32 = await twice(n)\n"
                      "    w.n + m\n\nstruct Wide\n    n: i32\n\nfn width() -> Wide\n    Wide { n: 2 }\n\n"
                      "async fn twice(n: i32) -> i32\n    n * 2\n"),
    },
}


@pytest.mark.integration
def test_an_async_body_means_its_own_files_private_fn(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        assert _pkg_run(_pkg(tmp_path, name, TWO_FN_ROWS[name]))[0] == 0

    _check_each(tmp_path, TWO_FN_ROWS, check)


# A local, a param or a `let` may share the name of the fn or method the body
# awaits: a call names a fn before a value.
NAME_ROWS = {
    "let_named_as_the_async_fn": (
        "async fn pause(ms: i64) -> i64\n    ms + 1\n\n"
        "async fn go() -> i64\n    let pause: i64 = 5\n    let once: i64 = await pause(pause)\n    once + pause\n\n"
        "pub fn main() -> i32\n    let v: i64 = await go()\n    (v - 11) as i32\n"),
    "in_place": (
        "async fn pause(ms: i64) -> i64\n    ms + 1\n\n"
        "pub fn main() -> i32\n    let pause: i64 = 5\n    let v: i64 = await pause(pause)\n    (v - 6) as i32\n"),
    "local_named_as_the_poll_source": (
        "var g_n: i32 = 0\n\nfn tick() -> Option<i32>\n    g_n = g_n + 1\n    if g_n % 3 != 0\n        return None\n    Some(g_n)\n\n"
        "async fn go(tick: i32) -> i32\n    let t: i32 = await tick()\n    t + tick\n\n"
        "pub fn main() -> i32\n    let v: i32 = await go(4)\n    v - 7\n"),
    "local_named_as_the_method": (
        "struct Acc\n    n: i32\n\nimpl Acc\n    async fn add(self: @&Acc, by: i32) -> i32\n        self.n += by\n        self.n\n\n"
        "async fn go(a: @&Acc) -> i32\n    let add: i32 = 2\n    let once: i32 = await a.add(add)\n    once + add\n\n"
        "pub fn main() -> i32\n    var a: Acc = Acc { n: 1 }\n    let v: i32 = await go(@&a)\n    v - 5\n"),
}


@pytest.mark.integration
def test_an_awaited_call_names_a_fn_before_a_local(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        assert _exit_code(tmp_path, name, NAME_ROWS[name]) == 0

    _check_each(tmp_path, NAME_ROWS, check)


OWNING_LIB = """\
import ritzlib.option { Option }

var g_n: i32 = 0
var g_log: i64 = 0

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 3 != 0
        return None
    Some(g_n)

pub fn note(id: i32)
    g_log = g_log * 10 + (id as i64)

pub fn logged() -> i64
    g_log

pub struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        note(self.id)

pub async fn relay(l: Loud, n: i32) -> Loud
    let m: Loud = Loud { id: n }
    let t: i32 = await tick()
    l
"""

OWNING_MAIN = """\
import lib { Loud, relay, note, logged }

async fn go() -> i32
    let a: Loud = await relay(Loud { id: 1 }, 2)
    note(8)
    a.id

fn cut()
    var p = relay(Loud { id: 3 }, 4)
    let done: bool = future_poll(@&p)

pub fn main() -> i32
    let r: i32 = await go()
    cut()
    if logged() != 28143
        return 1
    0
"""


@pytest.mark.integration
def test_importer_and_definer_agree_on_what_a_future_owns(ritz1_bin, tmp_path):
    """An imported async fn's future, awaited and dropped while suspended by
    the importer: `relay` drops its local (2), the awaiting fn the result (1)
    after its note (8); the future cut at its await drops its local (4) and
    its argument (3).  The same from the warm cache."""
    pkg = _pkg(tmp_path, "owning", {"main.ritz": OWNING_MAIN, "lib.ritz": OWNING_LIB})
    cache = tmp_path / "cache"
    assert _pkg_run(pkg, cache) == (0, "")
    assert _pkg_run(pkg, cache) == (0, "")


_SLOW = ("async fn slow(n: i32) -> i32\n    let a: Loud = Loud { id: n }\n"
         "    let t: i32 = await tick()\n    let b: Loud = Loud { id: n + 1 }\n"
         "    let u: i32 = await tick()\n    t + u\n\n"
         "async fn makes(l: Loud) -> Loud\n    let t: i32 = await tick()\n    l\n\n")

# A future dropped before it finishes: name -> (a fn `cut`, the log it leaves).
DROPPED_FUTURES = {
    # Never polled: its body never ran, so it holds no local.
    "never_polled": ("fn cut()\n    var p = slow(1)\n", 0),
    # Suspended at its first await: `a` is live.
    "at_first_await": ("fn cut()\n    var p = slow(1)\n    let done: bool = future_poll(@&p)\n", 1),
    # At its second: `b` then `a`.
    "at_second_await": ("fn cut()\n    var p = slow(3)\n    for i in 0..3\n"
                        "        let done: bool = future_poll(@&p)\n", 43),
    # Finished: its locals are dropped already, once.
    "finished": ("fn cut()\n    var p = slow(5)\n    while not future_poll(@&p)\n        pass\n", 65),
    # Never polled, holding a by-value argument.
    "holds_an_argument": ("fn cut()\n    var p = makes(Loud { id: 2 })\n", 2),
    # Finished, its result never read.
    "holds_its_result": ("fn cut()\n    var p = makes(Loud { id: 4 })\n"
                         "    while not future_poll(@&p)\n        pass\n", 4),
}


@pytest.mark.integration
def test_dropped_future_drops_what_it_holds(ritz1_bin, tmp_path):
    def check(tmp_path, name):
        cut, log = DROPPED_FUTURES[name]
        program = _drop_program(_SLOW + cut, "    cut()\n", log)
        assert _exit_code(tmp_path, name, program) == 0

    _check_each(tmp_path, DROPPED_FUTURES, check)


# Single-program checks, met one at a time: one test, whose failure names each.
ONE_OFFS = {
    "await_on_a_calls_result_is_refused_in_an_async_fn": _await_on_a_calls_result_is_refused_in_an_async_fn,
    "held_future_awaited_twice_in_place_is_refused": _held_future_awaited_twice_in_place_is_refused,
    "await_in_a_for_over_an_iterable_is_refused": _await_in_a_for_over_an_iterable_is_refused,
    "a_local_over_a_name_in_scope_stays_refused": _a_local_over_a_name_in_scope_stays_refused,
}


@pytest.mark.integration
def test_one_off(ritz1_bin, tmp_path):
    _check_each(tmp_path, ONE_OFFS, lambda work, name: ONE_OFFS[name](work))
