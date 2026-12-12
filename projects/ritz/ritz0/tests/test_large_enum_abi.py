"""Large enums return via sret and pass byval; large values never move first-class.

THE DEFECT

#1730/#1736 return named structs of at least SRET_MIN_BYTES (256) through an
sret pointer and #1739 passes them `ptr byval(%T)`.  Enums were left out: an
`Option<Big>`, a `Result<Big, E>` or a user enum with a `Big` payload was a
first-class `{ i8, [P x i8], [N x i8] }` at every return, call and param, and
both compilers built and zeroed one with a first-class `load` / `store`.
clang -O2 splits a first-class `[3000 x i8]` into one scalar per byte, so
each costs seconds of InstCombine, SLP, DSE and instruction selection.

A large value moved out of a `match` was first-class too: the merge's slot
load sat above the scrutinee's drops (calls), and a binding stored after a
drop-flag store, so neither store could become a pointer copy.

prism's test_term_app.ritz (37 tests over a ~3 KB `Option<TermApp>`) took
~130 s of clang -O2 under ritz1 and ~140 s under ritz0.

THE FIX (an ABI change both compilers make together)

* The sret / byval predicate measures every named aggregate, enums included,
  by its padded LLVM alloc size: an enum of at least 256 bytes is returned
  `define void @f(ptr sret(%E) %ret.sret, ...)` and passed
  `ptr byval(%E) align 8`.  Smaller enums keep their first-class ABI.
* ritz1 builds a large enum in its slot (zeroed by @__ritz_sret_zero) and
  copies it with @__ritz_sret_copy; a match drops its scrutinee before it
  reads its slot.  ritz0 copies a large load stored after a possible write
  from a snapshot taken at the load, as its `ret` does.

Every clang -O2 run is bounded (_clang_bounded).  LLVM's inliner copies a
byval argument with llvm.memcpy, which a real build resolves against
ritzlib.str's `memcpy`; MEM_C stands in for it at link time.
"""

import re
from pathlib import Path

import pytest
import test_ir

from test_large_struct_param import _c_object, _ll, _ritz_obj
from test_ritz1_large_struct_ret import _link_run, _o2_object

COMPILERS = ("ritz0", "ritz1_bootstrap")

BIG = """\
struct Big
    cells: [375]i64
    tag: i64

enum Slot
    Empty
    Full(Big)

fn big(n: i64) -> Big
    var b: Big = Big { cells: [0; 375], tag: n }
    b.cells[374] = n * 2
    b
"""

# Each enum flavour as a return, `?` forwarding one, a param, and a match
# binding moved out of a returned enum.
ENUMS = (
    BIG
    + """
fn make(n: i64) -> Option<Big>
    if n < 0
        return None
    Some(big(n))

fn make_res(n: i64) -> Result<Big, i32>
    if n < 0
        return Err(7)
    Ok(big(n))

fn forward(n: i64) -> Result<Big, i32>
    let b: Big = make_res(n)?
    Ok(b)

fn slot(n: i64) -> Slot
    if n < 0
        return Slot.Empty
    Slot.Full(big(n))

fn weigh(o: Option<Big>) -> i64
    match o
        Some(b) => b.tag + b.cells[374]
        None => -1

fn small(n: i64) -> Option<i64>
    if n < 0
        return None
    Some(n)

pub fn main() -> i32
    var got: Big = match make(5)
        Some(b) => b
        None => return 1
    if got.tag != 5 or got.cells[374] != 10
        return 2
    if make(-1).is_some()
        return 3
    if weigh(make(4)) != 12 or weigh(None) != -1
        return 4
    match forward(3)
        Ok(b) =>
            if b.tag != 3
                return 5
        Err(_) => return 6
    match forward(-3)
        Ok(_) => return 7
        Err(e) =>
            if e != 7
                return 8
    match slot(9)
        Slot.Full(b) =>
            if b.cells[374] != 18
                return 9
        Slot.Empty => return 10
    if small(2).unwrap_or(0) != 2
        return 11
    0
"""
)

# test_term_app's shapes: a payload that owns something (so the scrutinee
# has drops), moved out of a match into a local, changed, and re-wrapped.
MATCH_MOVES = """\
var DROPS: i64 = 0

struct Guard
    id: i64

impl Drop for Guard
    fn drop(self: @&Guard)
        DROPS += self.id

struct Held
    cells: [375]i64
    guard: Guard

fn held(n: i64) -> Option<Held>
    if n < 0
        return None
    var h: Held = Held { cells: [0; 375], guard: Guard { id: n } }
    h.cells[374] = n * 2
    Some(h)

fn grown(n: i64) -> Option<Held>
    match held(n)
        Some(a) =>
            var h: Held = a
            h.cells[0] = 1
            Some(h)
        None => None

fn take_held(n: i64) -> i64
    var h: Held = match grown(n)
        Some(x) => x
        None => return -1
    h.cells[0] + h.cells[374] + h.guard.id

pub fn main() -> i32
    if take_held(4) != 13
        return 1
    if DROPS != 4
        return 2
    if take_held(-1) != -1
        return 3
    0
"""

# A struct field holding a fn that returns or takes a large value: the field's
# type is the fn's sret / byval pointer type, or a named fn doesn't fit it.
# Struct bodies are defined before enum bodies, and in source order, so the
# field is lowered while `Slot` and the later `Held` are still opaque (deckard's
# `Connector<GitConn>.dial: fn(@Endpoint) -> Result<GitConn, ConnectError>`).
FN_FIELDS = (
    BIG
    + """
struct Maker
    make: fn(i64) -> Slot
    weigh: fn(Slot) -> i64
    hold: fn(i64) -> Held
    held: fn(Held) -> i64

struct Held
    cells: [300]i64
    tag: i64

fn slot(n: i64) -> Slot
    Slot.Full(big(n))

fn weigh_slot(s: Slot) -> i64
    match s
        Full(b) => b.tag + b.cells[374]
        Empty => -1

fn hold(n: i64) -> Held
    var h: Held = Held { cells: [0; 300], tag: n }
    h.cells[299] = n
    h

fn held_tag(h: Held) -> i64
    h.tag + h.cells[299]

pub fn main() -> i32
    let m = Maker { make: slot, weigh: weigh_slot, hold: hold, held: held_tag }
    if (m.weigh)((m.make)(4)) != 12 or (m.held)((m.hold)(5)) != 10
        return 1
    0
"""
)

PROGRAMS = {"enums": ENUMS, "match_moves": MATCH_MOVES, "fn_fields": FN_FIELDS}

# Every aggregate here of at least 256 bytes.  ritz1 writes `%Big`; ritz0
# (llvmlite) writes `%"struct.ritz_module_1.Big"`.
LARGE_T = r'%"?(?:(?:struct|enum)\.[\w.]*\.)?(?:Big|Held|Slot|Option\$Big|Result\$Big_i32|Option\$Held)"?'
FIRST_CLASS_STORE = re.compile(rf"^\s*store {LARGE_T} ", re.MULTILINE)

# The freestanding stand-in for ritzlib.str's memcpy / memset.
MEM_C = """\
typedef unsigned long size_t;
void *memcpy(void *d, const void *s, size_t n) {
    char *dp = d; const char *sp = s;
    while (n--) *dp++ = *sp++;
    return d;
}
void *memset(void *d, int c, size_t n) {
    char *dp = d;
    while (n--) *dp++ = (char)c;
    return d;
}
"""

LARGE_RETURNS = ("make", "make_res", "forward", "slot")


def _define(text: str, fn: str) -> str:
    pat = re.compile(rf"^define\b.*{test_ir.symbol(fn)}\(")
    for line in text.splitlines():
        if pat.search(line):
            return line
    raise AssertionError(f"no define for @{fn}:\n{text[-3000:]}")


_LL: dict = {}


def _program_ll(compiler: str, program: str, tmp_path_factory) -> Path:
    """`program` compiled by `compiler`, once per session."""
    if (compiler, program) not in _LL:
        tmp = tmp_path_factory.mktemp(f"{program}_{compiler}")
        _LL[compiler, program] = _ll(compiler, tmp, program, PROGRAMS[program])
    return _LL[compiler, program]


@pytest.fixture(params=[(c, p) for c in COMPILERS for p in PROGRAMS],
                ids=lambda cp: f"{cp[0]}-{cp[1]}")
def program_ll(request, ritz1_bin, tmp_path_factory) -> tuple:
    compiler, program = request.param
    return compiler, _program_ll(compiler, program, tmp_path_factory)


@pytest.fixture(params=COMPILERS)
def enums_ll(request, ritz1_bin, tmp_path_factory) -> Path:
    return _program_ll(request.param, "enums", tmp_path_factory)


@pytest.mark.integration
@pytest.mark.parametrize("fn", LARGE_RETURNS)
def test_large_enum_return_is_sret(enums_ll, fn):
    line = _define(enums_ll.read_text(), fn)
    assert re.match(r"define\b[^(]*\bvoid @", line) and "sret(" in line, line


@pytest.mark.integration
def test_large_enum_param_is_byval(enums_ll):
    line = _define(enums_ll.read_text(), "weigh")
    assert re.search(r"byval\([^)]*Option\$Big\"?\) align 8", line), line


@pytest.mark.integration
def test_small_enum_keeps_its_abi(enums_ll):
    line = _define(enums_ll.read_text(), "small")
    assert "sret(" not in line and re.search(r"define\b[^@]*Option\$i64", line), line


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_fn_field_of_a_large_returner_has_the_sret_byval_type(ritz1_bin, tmp_path_factory, compiler):
    """`Maker`'s fn fields are the sret / byval pointer types of `slot`,
    `weigh_slot`, `hold` and `held_tag`, though each field was lowered before
    the type it names had a body."""
    text = _program_ll(compiler, "fn_fields", tmp_path_factory).read_text()
    body = re.search(r'^%"?(?:struct\.[\w.]*\.)?Maker"? = type \{(.*)\}$', text, re.MULTILINE)
    assert body, text[:3000]
    fields = body.group(1).strip()
    if compiler == "ritz1_bootstrap":   # opaque pointers carry no fn type
        assert fields == "ptr, ptr, ptr, ptr", fields
        return
    slot_t = r'%"?(?:enum\.[\w.]*\.)?Slot"?'
    held_t = r'%"?(?:struct\.[\w.]*\.)?Held"?'
    assert re.fullmatch(
        rf"void \({slot_t}\*, i64\)\*, i64 \({slot_t}\*\)\*, "
        rf"void \({held_t}\*, i64\)\*, i64 \({held_t}\*\)\*", fields), fields


@pytest.mark.integration
def test_no_first_class_store_of_a_large_aggregate(program_ll):
    """Each one is a byte-per-scalar store to clang -O2: build, zero and move
    large values through @__ritz_sret_zero / @__ritz_sret_copy."""
    _compiler, ll = program_ll
    stores = FIRST_CLASS_STORE.findall(ll.read_text())
    assert stores == [], stores


@pytest.mark.integration
def test_large_values_compile_at_O2_within_bound_and_run(program_ll, tmp_path):
    """The first-class form took ~70 s of clang -O2 for ENUMS; the bound is 20 s."""
    compiler, ll = program_ll
    objs = [_o2_object(ll), _c_object(tmp_path, "mem", MEM_C)]
    exe = tmp_path / f"{ll.stem}.exe"
    assert _link_run(objs, exe, with_start=(compiler == "ritz1_bootstrap")) == 0


# --- ABI interop: each compiler's caller against the other's callee ---------

CALLEE = (
    BIG
    + """
pub fn r_make(n: i64) -> Option<Big>
    if n < 0
        return None
    Some(big(n))

pub fn r_weigh(o: Option<Big>) -> i64
    match o
        Some(b) => b.tag + b.cells[374]
        None => -1
"""
)

CALLER = (
    BIG
    + """
extern fn r_make(n: i64) -> Option<Big>
extern fn r_weigh(o: Option<Big>) -> i64

pub fn main() -> i32
    let o: Option<Big> = r_make(7)
    if r_weigh(o) != 21 or r_weigh(r_make(-1)) != -1
        return 1
    match r_make(2)
        Some(b) => (b.tag + b.cells[374]) as i32
        None => 2
"""
)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("caller", "callee"), [("ritz0", "ritz1_bootstrap"), ("ritz1_bootstrap", "ritz0")]
)
def test_ritz0_and_ritz1_link_large_enum_return_and_param(ritz1_bin, tmp_path, caller, callee):
    objs = [
        _ritz_obj(caller, tmp_path, "calls", CALLER),
        _ritz_obj(callee, tmp_path, "defines", CALLEE),
        _c_object(tmp_path, "mem", MEM_C),
    ]
    exe = tmp_path / f"{caller}_calls_{callee}"
    assert _link_run(objs, exe, with_start=(caller == "ritz1_bootstrap")) == 6
