"""ritz0 builds a large enum, match value or returned value where it is wanted.

test_ritz1_frame_size.py holds ritz1 to ritz0's frames; this is the other
direction, over the shapes ritz0 gave a stack slot at every step: an enum
constructor, the arms of a `match` used as a value, and a value returned past
pending drops.

The run tests are the other half: storage handed over too early shows up as a
value overwritten while it is still being read, or dropped twice.
"""

import re
import subprocess

import pytest

import fast_link
import test_ir
from test_large_enum_abi import MEM_C
from test_ownership_free_count import PRELUDE
from test_ritz1_frame_size import BIG as ROW_BIG
from test_ritz1_frame_size import (
    COMPILERS,
    UNDERALIGNED,
    _frames,
    _ll,
    _object,
    over_reference,
    producers,
)

# Spawns rllvm (producers.tool builds it when missing).
pytestmark = pytest.mark.integration

BIG = """\
import ritzlib.result { Result }

struct Big
    a: [260]i64
    n: i64

struct Why
    code: i64

struct Guard
    p: *i64

impl Drop for Guard
    fn drop(self:& Guard)
        *self.p = *self.p + 1

fn mk(n: i64) -> Big
    Big { a: [n; 260], n: n }

fn why(w: Why) -> Why
    Why { code: w.code + 1 }

fn probe(n: i64) -> Result<Big, Why>
    if n > 100
        return Err(Why { code: n })
    Ok(mk(n))

fn finish(b: @Big, n: i64) -> Result<Big, Why>
    if n > 50
        return Err(Why { code: b.n })
    Ok(mk(n + b.n))

"""

# One function per shape: name, source.
SHAPES = {
    "tail_literal": "pub fn tail_literal(n: i64) -> Big\n    Big { a: [n; 260], n: n }",
    "ok_literal": (
        "pub fn ok_literal(n: i64) -> Result<Big, Why>\n    Ok(Big { a: [n; 260], n: n })"
    ),
    "ok_call": "pub fn ok_call(n: i64) -> Result<Big, Why>\n    Ok(mk(n))",
    "return_ok": (
        "pub fn return_ok(n: i64) -> Result<Big, Why>\n    return Ok(Big { a: [n; 260], n: n })"
    ),
    "let_ok": (
        "pub fn let_ok(n: i64) -> i64\n"
        "    let r: Result<Big, Why> = Ok(Big { a: [n; 260], n: n })\n"
        "    match r\n        Ok(b) => b.n\n        Err(w) => w.code"
    ),
    "tail_match": (
        "pub fn tail_match(n: i64) -> Result<Big, Why>\n    match probe(n)\n"
        "        Ok(m) => Ok(m)\n        Err(w) => Err(why(w))"
    ),
    "let_rematch": (
        "pub fn let_rematch(n: i64) -> Result<Big, Why>\n    let m: Big = match probe(n)\n"
        "        Ok(m) => m\n        Err(w) => return Err(why(w))\n    match finish(@m, n)\n"
        "        Ok(b) => Ok(b)\n        Err(w) => Err(why(w))"
    ),
    "return_past_drop": (
        "pub fn return_past_drop(n: i64, p: *i64) -> Result<Big, Why>\n"
        "    let g: Guard = Guard { p: p }\n    if n > 3\n        return probe(n)\n"
        "    if n > 2\n        return probe(n + 1)\n    return probe(n + 2)"
    ),
    "local_past_drop": (
        "pub fn local_past_drop(n: i64, p: *i64) -> Big\n"
        "    let g: Guard = Guard { p: p }\n    var b: Big = mk(n)\n    b.n = n + 1\n    b"
    ),
    "assign_over_drop": (
        "struct Held\n    b: Big\n    g: Guard\n\n"
        "fn held(n: i64, p: *i64) -> Held\n    Held { b: mk(n), g: Guard { p: p } }\n\n"
        "pub fn assign_over_drop(n: i64, p: *i64) -> i64\n"
        "    var h: Held = held(n, p)\n    h = held(n + 1, p)\n    h.b.n"
    ),
}

# Built in the caller's return slot, whole: no Big in the frame.
IN_RETURN_SLOT = ("tail_literal", "ok_literal", "ok_call", "return_ok", "return_past_drop")
BIG_BYTES = 261 * 8


def test_ritz0_builds_large_values_in_no_more_stack_than_ritz1(ritz1_bin, tmp_path):
    src = tmp_path / "shapes.ritz"
    src.write_text(BIG + "\n\n".join(SHAPES.values()) + "\n\npub fn main() -> i32\n    0\n")
    ritz0, ritz1 = (_frames(c, src, tmp_path) for c in COMPILERS)
    held = {n: ritz0[n] for n in IN_RETURN_SLOT if ritz0[n] >= BIG_BYTES}
    assert not held, f"frames holding a Big that belongs in the return slot: {held}"
    over = {n: (ritz0[n], ritz1[n]) for n in SHAPES if over_reference(ritz0[n], ritz1[n])}
    assert not over, f"frames over ritz1's, as (ritz0, ritz1): {over}"


@pytest.mark.parametrize("name", UNDERALIGNED)
def test_ritz0_does_not_build_a_value_in_an_underaligned_place(tmp_path, name):
    src = tmp_path / f"{name}.ritz"
    src.write_text(ROW_BIG + UNDERALIGNED[name])
    f = test_ir.define_text(_ll("ritz0", src, tmp_path).read_text(), "f")
    slot = re.search(r"call void @[^(]*\([^)]* sret\([^)]*\) (%\"[^\"]+\"), ", f)
    assert slot, f
    assert f"{slot.group(1)} = alloca " in f, f"{slot.group(0)} in\n{f}"


# Each check returns its own number when the value was overwritten early.
ALIASING = BIG + """\
fn swap(r: Result<Big, Why>) -> Result<Big, Why>
    match r
        Ok(b) => Ok(Big { a: [b.n; 260], n: b.a[0] })
        Err(w) => Ok(mk(w.code))

fn nested(n: i64) -> Result<Big, Why>
    Ok(Big { a: [n; 260], n: probe(n * 10)?.n })

fn code(r: Result<Big, Why>) -> i64
    match r
        Ok(b) => b.n + b.a[259]
        Err(w) => 0 - w.code

fn read_while_dropping(n: i64, p: *i64) -> Result<Big, Why>
    let g: Guard = Guard { p: p }
    let b: Big = mk(n + *p)
    if n > 3
        return Ok(b)
    return probe(b.n)

struct Both
    l: Big
    r: Big

fn twice(n: i64) -> Both
    match mk(n)
        b => Both { l: b, r: b }

pub fn main() -> i32
    var r: Result<Big, Why> = Ok(Big { a: [3; 260], n: 4 })
    if code(r) != 7
        return 1
    r = match r
        Ok(b) => Ok(Big { a: [b.n; 260], n: b.a[0] })
        Err(w) => Err(w)
    if code(r) != 7
        return 2
    r = swap(r)
    match r
        Ok(b) =>
            if b.n != 4 or b.a[259] != 3
                return 3
        Err(_) => return 4
    if code(nested(5)) != 55 or code(nested(11)) != -110
        return 5
    var kept: Result<Big, Why> = probe(1)
    var sum: i64 = 0
    for i in 0..4
        let each: Result<Big, Why> = match i
            2 => Err(Why { code: 9 })
            _ => probe(i)
        sum += code(each) + code(kept)
        kept = each
    if sum != -6 or code(kept) != 6
        return 6
    var drops: i64 = 0
    if code(read_while_dropping(5, @&drops)) != 10 or drops != 1
        return 7
    if code(read_while_dropping(2, @&drops)) != 6 or drops != 2
        return 8
    let both: Both = twice(6)
    if both.l.n + both.l.a[259] + both.r.n + both.r.a[0] != 24
        return 9
    42
"""

# Big owns a Tracked, whose drop counts: each value made is dropped once.
DROPS = PRELUDE + """\
import ritzlib.result { Result }

struct Big
    t: Tracked
    pad: [512]u8
    n: i32

fn big(id: i32) -> Big
    Big { t: make(id), pad: [0; 512], n: id }

fn probe(id: i32) -> Result<Big, i32>
    if id > 100
        return Err(id)
    Ok(big(id))

fn pass_on(id: i32) -> Result<Big, i32>
    match probe(id)
        Ok(b) => Ok(b)
        Err(e) => Err(e + 1)

fn past_local(id: i32) -> Result<Big, i32>
    let held: Big = big(id)
    if held.n > 5
        return probe(id + 1)
    return Ok(held)

fn value(r: Result<Big, i32>) -> i32
    match r
        Ok(b) => b.n
        Err(e) => 0 - e

# made: 1; 3; 7, 8
fn all() -> i32
    let a: i32 = value(pass_on(1)) + value(pass_on(101))
    a + value(past_local(3)) + value(past_local(7))

pub fn main() -> i32
    let n: i32 = all()
    if n != 1 - 102 + 3 + 8
        return 1
    if DROPS != 4
        return 100 + DROPS
    42
"""


@pytest.mark.parametrize("backend", ("rllvm", "clang"))
@pytest.mark.parametrize("program", ("ALIASING", "DROPS"))
def test_a_value_built_in_place_is_not_overwritten_or_dropped_early(tmp_path, program, backend):
    src = tmp_path / f"{program.lower()}.ritz"
    src.write_text(globals()[program])
    tool, opt = (str(producers.tool("rllvm")), "-O1") if backend == "rllvm" else ("clang", "-O2")
    obj = _object(_ll("ritz0", src, tmp_path), tool, [opt, "--target=x86_64-unknown-linux-gnu"])
    mem = tmp_path / "mem.c"
    mem.write_text(MEM_C)
    exe = tmp_path / "run"
    link = fast_link.clang(["clang", "-nostdlib", "-ffreestanding", "-fno-builtin",
                            "-o", str(exe), str(obj), str(mem)],
                           capture_output=True, text=True, timeout=120)
    assert link.returncode == 0, link.stderr[-2000:]
    assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode == 42
