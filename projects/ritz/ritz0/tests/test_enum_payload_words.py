"""An enum's payload is typed by its most-aligned member, its layout unchanged.

Both compilers lay an enum with a payload out as a packed struct

    <{ i8 tag, [P x i8] pad, [N/W x iW] payload }>

W is the payload's word: the largest power of two dividing both the payload
size N and its strictest alignment, so the words cover N exactly and add no
padding.  `Option<i64>` is `<{ i8, [7 x i8], [1 x i64] }>`, `Option<Pair>`
(an 8-byte, 4-aligned struct) is `<{ i8, [3 x i8], [2 x i32] }>`, and an enum
whose 5-byte payload is 4-aligned keeps `[5 x i8]`.  Packing keeps the enum
1-aligned, so sizeof, the payload offset and every struct, array or nested
enum holding one are laid out exactly as before; the typed payload lets -O2
store a returned `Option<i64>` as one 8-byte word the caller's load forwards
from, instead of eight byte stores it cannot.

Every program returns a code naming the first check it failed.
"""

import re
import subprocess

import pytest

import fast_link

from test_enum_discriminants import COMPILERS, RITZ_START, _ir, _run

pytestmark = pytest.mark.integration

TYPES = """\
import ritzlib.option { Option }
import ritzlib.result { Result }

pub struct Pair
    a: u8
    b: u32

pub enum Mixed
    Small(u8)
    Wide(i64, u8)
    Odd(u8, u8, u8)

pub enum Ragged
    Word(i32)
    Bytes([5]u8)

pub enum Bare
    A
    B
"""

# --- size, payload offset and alignment: what they were before typing -------

LAYOUT = TYPES + """\
struct Holder
    flag: u8
    opt: Option<i64>
    after: u8

struct HoldsMixed
    flag: u8
    m: Mixed

fn main() -> i32
    if sizeof(Option<i64>) != 16
        return 1
    if sizeof(Option<i32>) != 8
        return 2
    if sizeof(Option<u8>) != 2
        return 3
    if sizeof(Option<Pair>) != 12
        return 4
    if sizeof(Result<i64, i32>) != 16
        return 5
    if sizeof(Option<[3]u32>) != 16
        return 6
    if sizeof(Mixed) != 24
        return 7
    if sizeof(Ragged) != 9
        return 8
    if sizeof(Option<Option<i64>>) != 17
        return 9
    if sizeof(Result<Option<i64>, i32>) != 20
        return 10
    if sizeof(Result<(), i32>) != 8
        return 11
    if sizeof(Bare) != 1
        return 12
    if sizeof(Holder) != 18
        return 13
    if sizeof(HoldsMixed) != 25
        return 14
    if sizeof([3]Ragged) != 27
        return 15
    if sizeof([3]Option<i32>) != 24
        return 16

    # An enum is 1-aligned: a struct places it right after a byte.
    var h: Holder = Holder { flag: 1, opt: None, after: 2 }
    if (@h.opt as u64) - (@h as u64) != 1
        return 20
    if (@h.after as u64) - (@h as u64) != 17
        return 21
    var hm: HoldsMixed = HoldsMixed { flag: 1, m: Mixed.Small(2) }
    if (@hm.m as u64) - (@hm as u64) != 1
        return 22

    # The payload sits after the pad, little-endian, as before.
    var o: Option<i64> = Some(0x0807060504030201)
    let ob: *u8 = @o as *u8
    if ob[0] != 1 or ob[8] != 1 or ob[15] != 8
        return 30
    var r: Ragged = Ragged.Bytes([9, 8, 7, 6, 5])
    let rb: *u8 = @r as *u8
    if rb[0] != 1 or rb[4] != 9 or rb[8] != 5
        return 31
    var w: Mixed = Mixed.Wide(-2, 77)
    let wb: *u8 = @w as *u8
    if wb[0] != 1 or wb[8] != 0xFE or wb[15] != 0xFF or wb[16] != 77
        return 32
    42
"""


def _layout_is_unchanged(compiler, tmp_path):
    assert _run(compiler, tmp_path, LAYOUT) == 42


# --- the payload's LLVM type ------------------------------------------------

SIGNATURES = TYPES + """\
pub fn take_i64(o: Option<i64>) -> i64
    0
pub fn take_i32(o: Option<i32>) -> i64
    0
pub fn take_u8(o: Option<u8>) -> i64
    0
pub fn take_u16(o: Option<u16>) -> i64
    0
pub fn take_pair(o: Option<Pair>) -> i64
    0
pub fn take_mixed(m: Mixed) -> i64
    0
pub fn take_ragged(r: Ragged) -> i64
    0
pub fn take_nested(o: Option<Option<i64>>) -> i64
    0
pub fn take_array(o: Option<[3]u32>) -> i64
    0
pub fn take_bare(b: Bare) -> i64
    0
"""

# (type name in ritz0's spelling, its body with spaces and empty pads removed)
PAYLOAD_TYPES = [
    ("Option$i64", "<{i8,[7xi8],[1xi64]}>"),
    ("Option$i32", "<{i8,[3xi8],[1xi32]}>"),
    ("Option$u8", "<{i8,[1xi8]}>"),
    ("Option$u16", "<{i8,[1xi8],[1xi16]}>"),
    ("Option$Pair", "<{i8,[3xi8],[2xi32]}>"),
    ("Mixed", "<{i8,[7xi8],[2xi64]}>"),
    ("Ragged", "<{i8,[3xi8],[5xi8]}>"),
    ("Option$Option_i64", "<{i8,[16xi8]}>"),
    ("Option$arr3_u32", "<{i8,[3xi8],[3xi32]}>"),
    ("Bare", "{i8}"),
]


def _type_bodies(ll_text):
    """Each named type's body, by its Ritz name, spaces and `[0 x i8]` pads gone."""
    bodies = {}
    for m in re.finditer(r'^%"?(?:enum\.[^".]+\.)?([^"\s]+)"? = type (.*)$', ll_text, re.M):
        body = m.group(2).replace(" ", "").replace("[0xi8],", "")
        bodies[m.group(1)] = body
    return bodies


def _payload_is_typed_by_its_most_aligned_member(compiler, tmp_path):
    extra = ("--no-runtime",) if compiler == "ritz0" else ()
    bodies = _type_bodies(_ir(compiler, tmp_path, SIGNATURES, "sigs", extra).read_text())
    found = {name: bodies.get(name) for name, _ in PAYLOAD_TYPES}
    assert found == dict(PAYLOAD_TYPES)


# --- -O2: a returned Option<i64> payload is one 8-byte store ----------------

RETURNS = """\
import ritzlib.option { Option }

pub fn opt_ret(x: u64) -> Option<i64>
    if x > 0x8000
        return None
    Some((x / 16) as i64)
"""

_STORE = re.compile(r"^\s*(mov[bwlq]?|set\w+)\s+(?:\S+,\s*)?(-?\d*)\((%\w+)\)\s*$")


def _payload_stores(asm, fn):
    """The instructions of `fn` storing into bytes 8..15 of a memory operand."""
    body = asm.split(f"\n{fn}:", 1)[1].split(".Lfunc_end", 1)[0]
    stores = []
    for line in body.splitlines():
        m = _STORE.match(line)
        if m and 8 <= int(m.group(2) or "0") < 16:
            stores.append(line.strip())
    return stores


def _returned_option_i64_payload_is_one_word_store(compiler, tmp_path):
    extra = ("--no-runtime",) if compiler == "ritz0" else ()
    ll = _ir(compiler, tmp_path, RETURNS, "ret", extra)
    asm = subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", "-O2", "-S", "-w",
                          str(ll), "-o", "-"], capture_output=True, text=True, check=True).stdout
    stores = _payload_stores(asm, "opt_ret")
    assert len(stores) <= 1 and all(s.startswith("movq") for s in stores), stores


# --- values round-trip through calls the optimiser can't see into ----------

ROUND_TRIP = TYPES + """\
struct Holder
    flag: u8
    opt: Option<i64>
    after: u8

var g_bare: Bare = Bare.B

fn opt_of(n: i64) -> Option<i64>
    if n < 0
        return None
    Some(n * 3)

fn mixed_of(n: i64) -> Mixed
    if n == 0
        return Mixed.Small(200)
    if n == 1
        return Mixed.Odd(1, 2, 3)
    Mixed.Wide(n, 9)

fn pair_of(n: i64) -> Option<Pair>
    Some(Pair { a: n as u8, b: 0xDEADBEEF })

fn ragged_of(n: i64) -> Ragged
    if n == 0
        return Ragged.Word(-77)
    Ragged.Bytes([1, 2, 3, 4, n as u8])

fn nested_of(n: i64) -> Option<Option<i64>>
    if n == 0
        return Some(None)
    Some(Some(n))

fn array_of(n: i64) -> Option<[3]u32>
    Some([n as u32, 0xFFFFFFFF, 5])

fn wide_sum(m: Mixed) -> i64
    match m
        Small(b) => b as i64
        Wide(n, t) => n + t as i64
        Odd(a, b, c) => (a as i64) * 100 + (b as i64) * 10 + c as i64

fn half(n: i64) -> Result<i64, i32>
    if n % 2 != 0
        return Err(n as i32)
    Ok(n / 2)

fn half_twice(n: i64) -> Result<Option<i64>, i32>
    let h: i64 = half(n)?
    Ok(Some(half(h)?))

fn main() -> i32
    let g_opt_fn: fn(i64) -> Option<i64> = opt_of
    let g_mixed_fn: fn(i64) -> Mixed = mixed_of
    let g_pair_fn: fn(i64) -> Option<Pair> = pair_of
    let g_ragged_fn: fn(i64) -> Ragged = ragged_of
    let g_nested_fn: fn(i64) -> Option<Option<i64>> = nested_of
    let g_array_fn: fn(i64) -> Option<[3]u32> = array_of
    if g_opt_fn(14).unwrap_or(0) != 42 or g_opt_fn(-1).unwrap_or(5) != 5
        return 1
    if wide_sum(g_mixed_fn(0)) != 200 or wide_sum(g_mixed_fn(1)) != 123
        return 2
    if wide_sum(g_mixed_fn(1000)) != 1009
        return 3
    match g_pair_fn(17)
        Some(p) =>
            if p.a != 17 or p.b != 0xDEADBEEF
                return 4
        None => return 5
    match g_ragged_fn(0)
        Word(v) =>
            if v != -77
                return 6
        Bytes(_) => return 7
    match g_ragged_fn(250)
        Word(_) => return 8
        Bytes(b) =>
            if b[0] != 1 or b[4] != 250
                return 9
    match g_nested_fn(0)
        Some(inner) =>
            if inner.is_some()
                return 10
        None => return 11
    match g_nested_fn(-9)
        Some(inner) =>
            if inner.unwrap_or(0) != -9
                return 12
        None => return 13
    match g_array_fn(6)
        Some(a) =>
            if a[0] != 6 or a[1] != 0xFFFFFFFF or a[2] != 5
                return 14
        None => return 15

    # `?` copies an Err into a Result whose Ok payload is laid out otherwise.
    match half_twice(12)
        Ok(o) =>
            if o.unwrap_or(0) != 3
                return 16
        Err(_) => return 17
    match half_twice(6)
        Ok(_) => return 18
        Err(e) =>
            if e != 3
                return 19

    # An array of enums and an enum at offset 1 of a struct.
    var xs: [3]Ragged = [Ragged.Word(1), Ragged.Bytes([5, 6, 7, 8, 9]), Ragged.Word(3)]
    match xs[1]
        Word(_) => return 20
        Bytes(b) =>
            if b[4] != 9
                return 21
    match xs[2]
        Word(v) =>
            if v != 3
                return 22
        Bytes(_) => return 23
    var h: Holder = Holder { flag: 7, opt: g_opt_fn(100), after: 8 }
    if h.flag != 7 or h.after != 8 or h.opt.unwrap_or(0) != 300
        return 24
    h.opt = g_opt_fn(-5)
    if h.opt.is_some() or h.after != 8
        return 25
    if g_bare != Bare.B
        return 26
    42
"""


def _payloads_round_trip(compiler, tmp_path):
    assert _run(compiler, tmp_path, ROUND_TRIP) == 42


# --- a move-only payload field past the first word drops from its own bytes -

DROPS = """\
var g_dropped: i64 = 0

struct Tracker
    id: i64

impl Drop for Tracker
    fn drop(self: @&Tracker)
        g_dropped = self.id

enum Slot
    Empty
    Held(u32, Tracker)

fn make(id: i64) -> Slot
    Slot.Held(7, Tracker { id: id })

fn hold(id: i64) -> i64
    let s: Slot = make(id)
    match s
        Held(n, _) => n as i64
        Empty => 0

fn main() -> i32
    if hold(4242) != 7
        return 1
    if g_dropped != 4242
        return 2
    42
"""


def _move_only_payload_field_drops_at_its_offset(compiler, tmp_path):
    assert _run(compiler, tmp_path, DROPS) == 42


# --- one compiler's object calls the other's --------------------------------

CALLEE = TYPES + """\
pub fn opt_of(n: i64) -> Option<i64>
    if n < 0
        return None
    Some(n * 3)

pub fn mixed_of(n: i64) -> Mixed
    Mixed.Wide(n, 9)

pub fn pair_of(n: i64) -> Option<Pair>
    Some(Pair { a: n as u8, b: 0xDEADBEEF })

pub fn ragged_of(n: i64) -> Ragged
    Ragged.Bytes([1, 2, 3, 4, n as u8])

pub fn u16_of(n: i64) -> Option<u16>
    Some(n as u16)
"""

CALLER = """\
import ritzlib.option { Option }
import callee { Mixed, Pair, Ragged, opt_of, mixed_of, pair_of, ragged_of, u16_of }

fn main() -> i32
    if opt_of(14).unwrap_or(0) != 42 or opt_of(-1).is_some()
        return 1
    match mixed_of(-1000)
        Wide(n, t) =>
            if n != -1000 or t != 9
                return 2
        _ => return 3
    match pair_of(17)
        Some(p) =>
            if p.a != 17 or p.b != 0xDEADBEEF
                return 4
        None => return 5
    match ragged_of(250)
        Bytes(b) =>
            if b[0] != 1 or b[4] != 250
                return 6
        _ => return 7
    if u16_of(0xBEEF).unwrap_or(0) != 0xBEEF
        return 8
    42
"""


def _cross(callee_compiler, caller_compiler, tmp_path):
    callee_extra = ("--no-runtime",) if callee_compiler == "ritz0" else ()
    callee = _ir(callee_compiler, tmp_path, CALLEE, "callee", callee_extra)
    caller = _ir(caller_compiler, tmp_path, CALLER, "caller")
    objs = [str(caller), str(callee)]
    if caller_compiler != "ritz0":
        objs.insert(0, str(RITZ_START))
    exe = tmp_path / "cross"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                            "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode == 42


def test_enums_cross_between_compilers(tmp_path):
    for callee, caller in (("ritz0", "ritz1"), ("ritz1", "ritz0")):
        work = tmp_path / f"{callee}_to_{caller}"
        work.mkdir()
        _cross(callee, caller, work)


# One test per compiler runs every check: a check per test would be a matrix
# row each, paid on every gate (TESTING.md, "What a ritz0 pytest case costs").
CHECKS = [
    _layout_is_unchanged,
    _payload_is_typed_by_its_most_aligned_member,
    _returned_option_i64_payload_is_one_word_store,
    _payloads_round_trip,
    _move_only_payload_field_drops_at_its_offset,
]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_enum_payloads(compiler, tmp_path):
    """Each check in its own directory; every failing check is reported."""
    failed = []
    for check in CHECKS:
        work = tmp_path / check.__name__.lstrip("_")
        work.mkdir()
        try:
            check(compiler, work)
        except AssertionError as e:
            failed.append(f"{check.__name__}: {e}")
    assert not failed, "\n\n".join(failed)
