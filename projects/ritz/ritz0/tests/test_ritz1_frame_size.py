"""Large struct values are built where they are wanted, under ritz1 as under ritz0.

A struct of 256 bytes or more is returned through a pointer the caller passes.
A slot of its own for every such call, constructor and `match`, copied into the
local, field or return slot that wants the value, puts each large value in the
frame two or three times (3888 bytes for `blake3` in Harland's kernel). So the
consumer offers its storage and the producer builds straight into it
(ritz1/src/emitter_dest.ritz).

Frames are read from rllvm's kernel-model objects, the code the kernel runs:

- SHAPES: one function per construct that builds or passes a large value, each
  held to ritz0's frame plus 10%, or to a ceiling of its own.
- KERNEL: a few kernel functions, each with a ceiling per compiler. Lower a
  ceiling when a frame shrinks; raising one spends a 64 KiB kernel stack.
- The run tests are the other half: storage handed over too early shows up as
  a value overwritten while it is still being read, or dropped twice.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest
import test_ir
from ritz0_inproc import run_ritz0

import fast_link
from test_ownership_free_count import PRELUDE
from test_ritz1_builtin_struct_shadow import RITZ1_BIN, RITZ_ROOT, RITZ_START

PROJECTS = RITZ_ROOT.parent
if str(RITZ_ROOT) not in sys.path:
    sys.path.insert(0, str(RITZ_ROOT))

import producers

# Spawns rllvm (producers.tool builds it when missing).
pytestmark = pytest.mark.integration

COMPILERS = ("ritz0", "ritz1")
KERNEL_FLAGS = ["--target=x86_64-none-elf", "-mcmodel=kernel", "-mno-red-zone"]
SLACK = 1.10
# Scalar spills differ by a few words between the compilers, which is over 10%
# of a frame that holds no large value.
SPILLS = 32


def over_reference(frame: int, reference: int) -> bool:
    return frame > max(reference * SLACK, reference + SPILLS)


def _ll(compiler: str, src: Path, tmp_path: Path) -> Path:
    ll = tmp_path / f"{src.stem}_{compiler}.ll"
    env = {"RITZ_PATH": f"{RITZ_ROOT}:{PROJECTS / 'cryptosec'}:{PROJECTS}"}
    if compiler == "ritz0":
        r = run_ritz0([src, "-o", ll], cwd=tmp_path, env=env)
    else:
        r = subprocess.run(
            [str(RITZ1_BIN), str(src), "-o", str(ll)],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
        )
    assert r.returncode == 0 and ll.exists(), f"{compiler}: {r.stdout[-2000:]}{r.stderr[-2000:]}"
    return ll


def _object(ll: Path, tool: str, flags: list) -> Path:
    obj = ll.with_name(f"{ll.stem}_{Path(tool).name}.o")
    r = subprocess.run([tool, "-c", *flags, str(ll), "-o", str(obj)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, f"{tool} on {ll.name}: {r.stderr[-2000:]}"
    return obj


def _frames(compiler: str, src: Path, tmp_path: Path) -> dict:
    """Each function's frame: its prologue's `sub $N,%rsp`, else 0."""
    ll = _ll(compiler, src, tmp_path)
    obj = _object(ll, str(producers.tool("rllvm")), ["-O1", *KERNEL_FLAGS])
    dis = subprocess.run(["objdump", "-d", "--no-show-raw-insn", str(obj)],
                         capture_output=True, text=True, check=True).stdout
    frames = {}
    for body in dis.split("\n\n"):
        name = re.search(r"^[0-9a-f]+ <(.+)>:$", body, re.M)
        if name:
            prologue = "\n".join(body[name.end():].splitlines()[:14])
            sub = re.search(r"sub\s+\$0x([0-9a-f]+),%rsp", prologue)
            frames[test_ir.strip(name.group(1))] = int(sub.group(1), 16) if sub else 0
    return frames


BIG = """\
import ritzlib.option { Option }

struct Big
    a: [40]i64
    n: i64

struct Wrap
    k: i64
    b: Big

struct Row
    r: [40]i64

fn mk(n: i64) -> Big
    Big { a: [n; 40], n: n }

fn opt(n: i64) -> Option<Big>
    if n > 100
        return None
    Some(mk(n))

fn row(n: i64) -> [40]i64
    var r: [40]i64
    for i in 0..40
        r[i] = n + i
    r

fn take(b: Big) -> i64
    b.n + b.a[39]

fn take2(b: Big, k: i64) -> i64
    b.n + k

"""

# One function per way to build or pass a large value: name, source.
SHAPES = {
    "let_call": "pub fn let_call() -> i64\n    let b: Big = mk(3)\n    b.a[2]",
    "tail_call": "pub fn tail_call(n: i64) -> Big\n    mk(n)",
    "return_call": "pub fn return_call(n: i64) -> Big\n    return mk(n)",
    "tail_literal": "pub fn tail_literal(n: i64) -> Big\n    Big { a: [0; 40], n: n }",
    "tail_if": "pub fn tail_if(n: i64) -> Big\n    if n > 3\n        mk(n)\n    else\n        mk(n + 1)",
    "tail_match": (
        "pub fn tail_match(n: i64) -> Big\n    match n\n        1 => mk(7)\n        _ => mk(n)"
    ),
    "let_match": (
        "pub fn let_match(n: i64) -> i64\n    let b: Big = match n\n        1 => mk(7)\n"
        "        _ => mk(n)\n    b.n"
    ),
    "payload": "pub fn payload(n: i64) -> Option<Big>\n    Some(mk(n))",
    "field": "pub fn field(n: i64) -> Wrap\n    Wrap { k: 1, b: mk(n) }",
    "array_let": "pub fn array_let(n: i64) -> i64\n    let a: [40]i64 = row(n)\n    a[2]",
    "arg_call": "pub fn arg_call() -> i64\n    take(mk(3))",
    "arg_local": "pub fn arg_local() -> i64\n    let b: Big = mk(3)\n    take2(b, 4)",
    "scrutinee": (
        "pub fn scrutinee(n: i64) -> i64\n    match opt(n)\n        Some(b) => b.n\n        None => 0"
    ),
}


# The shapes whose value is all built in the caller's return slot.
IN_RETURN_SLOT = (
    "tail_call", "return_call", "tail_literal", "tail_if", "tail_match", "payload", "field",
)
BIG_BYTES = 41 * 8
# ritz1 copies a matched payload to a slot of its own, which ritz0 reads in the
# scrutinee: a ceiling in bytes, to lower when ritz1 stops.
RITZ1_CEILING = {"scrutinee": 720}


def test_ritz1_builds_large_values_in_no_more_stack_than_ritz0(ritz1_bin, tmp_path):
    src = tmp_path / "shapes.ritz"
    src.write_text(BIG + "\n\n".join(SHAPES.values()) + "\n\npub fn main() -> i32\n    0\n")
    ritz0, ritz1 = (_frames(c, src, tmp_path) for c in COMPILERS)
    held = {n: ritz1[n] for n in IN_RETURN_SLOT if ritz1[n] >= BIG_BYTES}
    assert not held, f"frames holding a Big that belongs in the return slot: {held}"
    over = {n: (ritz0[n], ritz1[n]) for n in SHAPES
            if (ritz1[n] > RITZ1_CEILING[n] if n in RITZ1_CEILING
                else over_reference(ritz1[n], ritz0[n]))}
    assert not over, f"frames over ritz0's, as (ritz0, ritz1): {over}"


# Module, function -> ceiling in bytes for (ritz0, ritz1).
KERNEL = {
    "cryptosec/lib/blake3.ritz": {
        "blake3": (1968, 1952),
        "Blake3_new": (144, 224),
        "Blake3_update": (464, 592),
    },
    "cryptosec/lib/fde_header.ritz": {
        "header_parse": (144, 1872),
        "pool_header_parse": (144, 1872),
        "record_body": (1184, 2032),
        "headers_attach": (9376, 6848),
        "newer_header": (112, 112),
    },
}


@pytest.mark.parametrize("module", KERNEL)
def test_kernel_function_frames_stay_under_their_ceilings(ritz1_bin, tmp_path, module):
    got = [_frames(c, PROJECTS / module, tmp_path) for c in COMPILERS]
    grown = {
        f"{compiler} {fn}": (ceiling[i], got[i][fn])
        for fn, ceiling in KERNEL[module].items()
        for i, compiler in enumerate(COMPILERS)
        if got[i][fn] > ceiling[i]
    }
    assert not grown, f"kernel frames grew, as (ceiling, frame): {grown}"


def test_blake3_frame_is_within_ten_percent_of_ritz0(ritz1_bin, tmp_path):
    src = PROJECTS / "cryptosec/lib/blake3.ritz"
    ritz0, ritz1 = (_frames(c, src, tmp_path)["blake3"] for c in COMPILERS)
    assert ritz1 <= ritz0 * SLACK, f"blake3's frame: ritz0 {ritz0}, ritz1 {ritz1}"


# Places less aligned than the value: a callee may use aligned moves on its
# return slot, so the value needs a slot of its own.
UNDERALIGNED = {
    "packed_field": """
[[packed]]
struct Tight
    tag: u8
    b: Big

pub fn f(n: i64) -> Tight
    Tight { tag: 1, b: mk(n) }
""",
    "wide_payload": """
struct Wide
    v: v4i64
    a: [40]i64

extern fn wide(n: i64) -> Wide

pub fn f(n: i64) -> Option<Wide>
    Some(wide(n))
""",
}


@pytest.mark.parametrize("name", UNDERALIGNED)
def test_a_value_is_not_built_in_an_underaligned_place(ritz1_bin, tmp_path, name):
    src = tmp_path / f"{name}.ritz"
    src.write_text(BIG + UNDERALIGNED[name])
    f = test_ir.define_text(_ll("ritz1", src, tmp_path).read_text(), "f")
    slot = re.search(r"call void @[^(]*\(ptr sret\([^)]*\)[^%]*(%\.\d+),? ", f)
    assert slot, f
    assert re.search(rf"{re.escape(slot.group(1))} = alloca ", f), f"{slot.group(0)} in\n{f}"


# Each check returns its own number when the value was overwritten early.
ALIASING = BIG + """\
struct Holder
    rows: [2]Big

fn succ(b: @Big) -> Big
    Big { a: [b.a[0] + 1; 40], n: b.n + 1 }

fn grow(b: @&Big) -> i64
    b.n = b.n + 1
    b.n

fn spoil(b: Big) -> i64
    var mine: Big = b
    mine.n = 99
    mine.n

fn swapped(b: Big) -> Big
    Big { a: [b.n; 40], n: b.a[0] }

fn pick(n: i64) -> Option<i64>
    let b: Big = opt(n)?
    Some(b.n)

fn local_in_arm(n: i64) -> Big
    if n > 3
        var t: Big = mk(n)
        t.n = t.n + 1
        t
    else
        let u: Big = mk(1)
        Big { a: u.a, n: u.n + n }

fn early(n: i64) -> Option<Wrap>
    Some(Wrap { k: 1, b: opt(n)? })

pub fn main() -> i32
    var b: Big = mk(3)
    b = succ(@b)
    if b.n != 4 or b.a[39] != 4
        return 1
    b = Big { a: [b.n + 5; 40], n: b.a[0] }
    if b.n != 4 or b.a[0] != 9
        return 2
    b = swapped(b)
    if b.n != 9 or b.a[7] != 4
        return 3
    if take2(b, grow(@&b)) != 19 or b.n != 10
        return 4
    if spoil(b) != 99 or b.n != 10
        return 5
    b = match b.n
        10 => Big { a: [b.a[0]; 40], n: b.n + b.a[1] }
        _ => mk(0)
    if b.n != 14 or b.a[3] != 4
        return 6
    b = if b.n > 3 then succ(@b) else mk(0)
    if b.n != 15 or b.a[3] != 5
        return 7
    if pick(6).unwrap_or(0) != 6 or pick(101).unwrap_or(0) != 0
        return 8
    if local_in_arm(5).n != 6 or local_in_arm(2).n != 3
        return 9
    var h: Holder = Holder { rows: [mk(1), mk(2)] }
    h.rows = [h.rows[1], h.rows[0]]
    if h.rows[0].n != 2 or h.rows[1].n != 1
        return 10
    var r: [40]i64 = row(1)
    r = row(r[2])
    if r[0] != 3 or r[39] != 42
        return 11
    match early(5)
        Some(w) =>
            if w.b.n != 5 or w.k != 1
                return 12
        None => return 13
    match early(101)
        Some(_) => return 14
        None => pass
    var sum: i64 = 0
    var last: Big = mk(0)
    for i in 0..4
        let each: Big = mk(i)
        sum += take(each) + last.n
        last = each
    if sum != 15 or last.n != 3
        return 15
    42
"""

# Big owns a Tracked, whose drop counts: each value made is dropped once.
DROPS = PRELUDE + """\
import ritzlib.option { Option }

struct Big
    t: Tracked
    pad: [512]u8
    n: i32

struct Wrap
    b: Big
    k: i32

fn big(id: i32) -> Big
    Big { t: make(id), pad: [0; 512], n: id }

fn opt(id: i32) -> Option<Big>
    if id > 100
        return None
    Some(big(id))

fn either(id: i32) -> Big
    if id > 3
        big(id)
    else
        let b: Big = big(id)
        b

fn wrap(id: i32) -> Option<Wrap>
    Some(Wrap { b: opt(id)?, k: 1 })

fn eat(b: Big) -> i32
    b.n

fn all() -> i32
    let a: Big = either(1)
    let b: Big = match a.n
        1 => big(2)
        _ => either(9)
    let c: Big = either(4)
    var d: Big = big(5)
    d = big(6)
    var n: i32 = eat(c) + eat(big(7))
    match wrap(8)
        Some(w) =>
            n += w.b.n
        None =>
            n += 1000
    match wrap(101)
        Some(_) =>
            n += 1000
        None => pass
    n + a.n + b.n + d.n

# made: 1 2 4 5 6 7 8
pub fn main() -> i32
    let n: i32 = all()
    if n != 28
        return 1
    if DROPS != 7
        return 100 + DROPS
    42
"""


@pytest.mark.parametrize("backend", ("rllvm", "clang"))
@pytest.mark.parametrize("program", ("ALIASING", "DROPS"))
def test_a_value_built_in_place_is_not_overwritten_or_dropped_early(
    ritz1_bin, tmp_path, program, backend
):
    src = tmp_path / f"{program.lower()}.ritz"
    src.write_text(globals()[program])
    tool, opt = (str(producers.tool("rllvm")), "-O1") if backend == "rllvm" else ("clang", "-O2")
    obj = _object(_ll("ritz1", src, tmp_path), tool, [opt, "--target=x86_64-unknown-linux-gnu"])
    exe = tmp_path / "run"
    link = fast_link.clang(["clang", "-nostdlib", "-o", str(exe), str(RITZ_START), str(obj)],
                           capture_output=True, text=True, timeout=120)
    assert link.returncode == 0, link.stderr[-2000:]
    assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode == 42
