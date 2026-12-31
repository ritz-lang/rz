"""`x[lo..hi]` is bounds-checked (LANGUAGE_SPEC §3.4).

A slice needs `0 <= lo <= hi <= len`; `x[lo..=hi]` needs it of `hi + 1`,
computed without overflow.  Out of bounds the program stops as on integer
overflow, with `<file>:<line>:<col>: slice <lo>..<hi> out of bounds of length
<len>`, exit status 1; freestanding, through `ritz_platform_fatal`.

Before, a view (`let t: Span<i32> = v[0..n]`, any Span's slice) was `{ ptr +
lo, hi - lo }` unchecked, so an empty Vec sliced `[0..n]` was a null pointer
with length n, and a copy clamped silently in `Vec.slice` /
`String.slice`.  The methods still clamp; the syntax checks.

A colon slice (`v[:2]`, `v[3:]`, `v[:]`) of a Vec or String in a Span slot is
refused by ritz0 and, for `v[:]`, by ritz1: no view rows for it here.

The table's rows pick the code paths, not the cross product: every range on
each (box, form) as a local, and one row in and one out of bounds through a
field and a pointer.  An in-bounds row exits 40 + the slice's length; an
out-of-bounds one stops, status 1, where an unchecked slice ran on to 40 + n.
"""

import re
import subprocess

import pytest
import test_integer_overflow_traps as traps
import test_ritz1_for_header as for_header
import test_table_rows as table_rows
from emitter.slices import slice_place
from test_table_rows import Row, Run

HEADER = """\
import ritzlib.gvec
import ritzlib.span
import ritzlib.string

var CALLS: i64 = 0

fn next() -> i64
    CALLS += 1
    CALLS

"""

# How `v` is built (10, 20, 30, 40), its type, and an empty one.
BOXES = {
    "Vec": ("Vec<i32>",
            ("    var v: Vec<i32> = vec_new<i32>()\n"
            "    v.push(10)\n    v.push(20)\n    v.push(30)\n    v.push(40)\n"),
            "    var v: Vec<i32> = vec_new<i32>()\n"),
    "Span": ("Span<i32>",
             ("    var a: [4]i32 = [10, 20, 30, 40]\n"
             "    var v: Span<i32> = span_from_ptr<i32>(@a[0], 4)\n"),
             "    var v: Span<i32> = Span.empty()\n"),
    "String": ("String",
               "    var v: String = string_from(\"abcd\")\n",
               "    var v: String = string_new()\n"),
}

# (box, form): how `t` is bound, and its length.  A Vec or String slice is a
# copy, or a view in a Span slot; a Span's is a view either way.
FORMS = {
    ("Vec", "copy"): ("let t", "t.len"),
    ("Vec", "view"): ("let t: Span<i32>", "t.len"),
    ("Span", "view"): ("let t", "t.len"),
    ("String", "copy"): ("let t", "t.data.len"),
    ("String", "view"): ("let t: Span<u8>", "t.len"),
}

# An out-of-bounds row: it stops, status 1.
TRAP = None
STOPPED = 1

# Over a value of length 4: the range, and the slice's length or TRAP.
RANGES = {
    "inside": ("1..3", 2),
    "to_the_end": ("1..4", 3),
    "empty_at_the_end": ("4..4", 0),
    "empty_at_the_start": ("0..0", 0),
    "inclusive_to_the_end": ("0..=3", 4),
    "inclusive_empty": ("2..=1", 0),
    "open_start": (":2", 2),
    "open_end": ("3:", 1),
    "open_end_at_the_length": ("4:", 0),
    "whole": (":", 4),
    "lo_below_zero": ("-1..2", TRAP),
    "hi_past_the_length": ("1..5", TRAP),
    "lo_past_hi": ("3..2", TRAP),
    "inclusive_past_the_length": ("1..=4", TRAP),
    "inclusive_at_the_i64_maximum": ("0..=9223372036854775807", TRAP),
    "open_end_past_the_length": ("5:", TRAP),
    "open_start_past_the_length": (":5", TRAP),
}

# Where `v` is sliced from: `v` itself, a field holding it, a pointer to it.
ACCESS = ("local", "field", "pointer")


def _program(box, form, rng, access="local", empty=False):
    ty, setup, empty_setup = BOXES[box]
    bind, length = FORMS[(box, form)]
    body = f"    {bind} = {{base}}[{rng}]\n    return ({length} + 40) as i32\n"
    setup = empty_setup if empty else setup
    if access == "local":
        return f"{HEADER}pub fn main() -> i32\n{setup}" + body.format(base="v")
    if access == "field":
        return (f"{HEADER}struct H\n    v: {ty}\n\npub fn main() -> i32\n{setup}"
                "    var h: H = H { v: v }\n" + body.format(base="h.v"))
    return (f"{HEADER}fn f(p: @{ty}) -> i32\n" + body.format(base="p")
            + f"\npub fn main() -> i32\n{setup}    return f(@v)\n")


def _want(length):
    return STOPPED if length is TRAP else 40 + length


def _rows():
    rows = []
    for (box, form), (bind, length_of) in FORMS.items():
        for name, (rng, length) in RANGES.items():
            if form == "view" and box != "Span" and ":" in rng:
                continue    # a colon slice of a Vec or String is no view yet
            rows.append(Row(f"a_range[{box}-{form}-{name}]", table_rows.ALL,
                            Run(_program(box, form, rng), _want(length))))
        for access in ACCESS[1:]:
            for name in ("inside", "hi_past_the_length"):
                rng, length = RANGES[name]
                rows.append(Row(f"through_a_{access}[{box}-{form}-{name}]", table_rows.ALL,
                                Run(_program(box, form, rng, access), _want(length))))
        # An empty value has a null buffer: `[0..n]` of it was a null view of n.
        rows.append(Row(f"an_empty_value[{box}-{form}-0..3]", table_rows.ALL,
                        Run(_program(box, form, "0..3", empty=True), STOPPED)))
        rows.append(Row(f"an_empty_value[{box}-{form}-0..0]", table_rows.ALL,
                        Run(_program(box, form, "0..0", empty=True), 40)))
        # Each bound is evaluated once, lo first: lo 1, hi 2 + 1.
        _, setup, _ = BOXES[box]
        rows.append(Row(f"each_bound_once[{box}-{form}]", table_rows.ALL, Run(
            f"{HEADER}pub fn main() -> i32\n{setup}    {bind} = v[next()..next() + 1]\n"
            f"    return (CALLS * 10 + {length_of}) as i32\n", 22)))
    return rows


# Without ritzlib.span a Span's `.slice(lo, hi)` is the compiler's, and clamps
# as ritzlib's method does: 3, 0 and 2 elements of a 4.
CLAMPED = """\
fn f(s: Span<u8>) -> i64
    s.slice(1, 9).len * 100 + s.slice(3, 1).len * 10 + s.slice(0 - 2, 2).len

pub fn main() -> i32
    var a: [4]u8 = [1, 2, 3, 4]
    (f(@a) - 100) as i32
"""

TABLE = _rows()


@pytest.mark.integration
@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(TABLE),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(TABLE)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    table_rows.assert_ritzlib_rows(compiler, table_rows.chunk(TABLE, compiler, chunk),
                                   ritz1_bin, tmp_path)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", table_rows.ALL)
def test_the_slice_method_clamps(ritz1_bin, tmp_path, compiler):
    # Alone: in a batch, a row importing ritzlib.span lends this one its method.
    src = tmp_path / "main.ritz"
    src.write_text(CLAMPED)
    ok, out, exe = table_rows.ritzlib_build(ritz1_bin)(compiler, src, tmp_path)
    assert ok, out
    assert subprocess.run([str(exe)], timeout=60, check=False).returncode == 202


# ---- the message: located at the slice, with its bounds and the length ------

MESSAGES = f"""{HEADER}fn copy(v: @Vec<i32>, hi: i64) -> i64
    let t = v[1..hi]
    t.len

fn view(v: @Vec<i32>, lo: i64) -> i64
    let t: Span<i32> = v[lo..2]
    t.len

fn inclusive(s: Span<i32>, hi: i64) -> i64
    let t = s[0..=hi]
    t.len

fn text(s: @String, lo: i64) -> i64
    let t = s[lo:]
    t.data.len

fn wide_inclusive(v: @Vec<i32>, hi: u64) -> i64
    let t: Span<i32> = v[0..=hi]
    t.len

fn wide_low(v: @Vec<i32>, lo: u64) -> i64
    let t = v[lo..2]
    t.len

pub fn main(args: Span<StrView>) -> i32
    var v: Vec<i32> = vec_new<i32>()
    v.push(10)
    v.push(20)
    var s: String = string_from("abc")
    let which: i64 = args.len
    if which == 1
        return copy(@v, 7) as i32
    if which == 2
        return view(@v, 0 - 5) as i32
    if which == 3
        return inclusive(span_from_ptr<i32>(v.data, 2), 9223372036854775807) as i32
    if which == 4
        return text(@s, 4) as i32
    if which == 5
        return wide_inclusive(@v, 18446744073709551615) as i32
    wide_low(@v, 9223372036854775808) as i32
"""

WANT = [
    "main.ritz:12:13: slice 1..7 out of bounds of length 2",
    "main.ritz:16:24: slice -5..2 out of bounds of length 2",
    "main.ritz:20:13: slice 0..=9223372036854775807 out of bounds of length 2",
    "main.ritz:24:13: slice 4..3 out of bounds of length 3",
    # A u64 bound reads as a u64: `hi + 1` of the largest u64 is past any
    # length, not 0 (an empty slice), and the message writes it unsigned.
    "main.ritz:28:24: slice 0..=18446744073709551615 out of bounds of length 2",
    "main.ritz:32:13: slice 9223372036854775808..2 out of bounds of length 2",
]


@pytest.mark.integration
@pytest.mark.parametrize("compiler", table_rows.ALL)
def test_an_out_of_bounds_slice_says_where_and_what(ritz1_bin, tmp_path, compiler):
    src = tmp_path / "main.ritz"
    src.write_text(MESSAGES)
    ok, out, exe = table_rows.ritzlib_build(ritz1_bin)(compiler, src, tmp_path)
    assert ok, out
    got = []
    for extra in range(len(WANT)):
        run = subprocess.run([str(exe), *["x"] * extra], capture_output=True, text=True,
                             timeout=60, check=False)
        got.append((run.returncode, run.stderr.strip()))
    assert got == [(1, line) for line in WANT], f"{compiler}: {got}"
    # A site record holds no pointer, so a PIE with checks still loads with
    # no ld.so to relocate it (lx's static copy of rperf,
    # projects/rperf/tools/matrix.py `without_interp`).
    relocs = subprocess.run(["readelf", "-rW", str(exe)], capture_output=True, text=True,
                            check=True).stdout
    assert "R_X86_64" not in relocs, f"{compiler}: dynamic relocations:\n{relocs}"


# ---- the IR: freestanding stops through the hook; `[:]` has no check ---------

FREESTANDING = """\
fn f(s: Span<u8>, n: i64) -> Span<u8>
    s[1..n]

pub fn kmain() -> i32
    var a: [4]u8 = [1, 2, 3, 4]
    let t: Span<u8> = f(@a, 9)
    t.len as i32
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", table_rows.ALL)
def test_a_freestanding_slice_stops_through_the_platform_hook(ritz1_bin, compiler, tmp_path):
    ir = traps._freestanding_ir(compiler, tmp_path, FREESTANDING)
    assert "syscall" not in ir, f"{compiler}: a freestanding slice trap issued a syscall"
    assert "ritz_platform_fatal" in ir, f"{compiler}: the slice trap did not reach the hook"
    # The site is a record of its packed place (line 2, column 5) and the
    # file, from which the trap writes `kernel.ritz:2:5: slice ` at run time.
    place = slice_place(len("kernel.ritz"), 2, 5, False)
    site = rf'\.ritz_slice_site[^\n]*i64 {place}, \[11 x i8\] c"kernel\.ritz"'
    assert re.search(site, ir), f"{compiler}: no site:\n{ir}"
    # One copy in a program: the trap is linkonce_odr, in a comdat of its own.
    assert re.search(r'\$"?__ritz_slice_trap"? = comdat any', ir), f"{compiler}: no comdat:\n{ir}"


WHOLE = HEADER + """\
fn f(v: @Vec<i32>, s: Span<i32>, t: @String) -> i64
    let a = v[:]
    let b = s[:]
    let d = t[:]
    a.len + b.len + d.data.len

pub fn main() -> i32
    0
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", table_rows.ALL)
def test_a_whole_slice_is_not_checked(ritz1_bin, compiler, tmp_path):
    src = tmp_path / "main.ritz"
    src.write_text(WHOLE)
    ll = tmp_path / "main.ll"
    comp = for_header._emit(compiler, ritz1_bin, src, ll)
    assert comp.returncode == 0, comp.stdout + comp.stderr
    assert "__ritz_slice_trap" not in ll.read_text(), f"{compiler}: `[:]` is checked"
