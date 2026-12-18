"""AGAST #2451: a slice of a Vec, Span or String local is a Vec, Span or String.

ritz1 lowered `v[lo..hi]` to a bare address held in an `i64`, so the slice lost
its type and its length:

    var v: Vec<i32> = ...10, 20, 30
    let t = v[1..3]
    t[1]                # ritz1 0, want 30: the untyped address indexed by bytes
    t.len               # ritz1 "unhandled EXPR_MEMBER", unlocated

and ritz0 refused the Vec case unless the program happened to instantiate
`vec_slice<T>` itself.  ritz1 had no `v[lo..=hi]` at all.

It's ritz0's lowering on all three compilers: a Vec slice is `vec_slice<T>`, a
copy; a String slice is `string_slice`, a copy; a Span slice is a view into the
same elements.  So a write through `t` lands in `v` for a Span only.  `lo..=hi`
is `lo..hi + 1`.  A String has no `len` field (`t.data.len` is its length), so
`t.len` is a located refusal, the same on all three.

Through a pointer or reference it's #2448.

AGAST #3889: one table (test_table_rows.py), as in test_slice_through_reference.py.
Each row has the id its parametrised test had, less the compiler.  The fixtures
and tables other files import (`run_with`, `compile_with`, `_string_objects`,
BOXES, RANGES, WRITES_THROUGH) stay as they were.
"""

import subprocess

import pytest

import batching

import test_ritz1_for_header as for_header
import test_table_rows as table_rows
from test_table_rows import Refused, Run, case
from test_index_through_reference import HEADER
from deref_rules import no_field

compile_with = for_header.compile_with

RITZ1S = ("ritz1_bootstrap", "ritz1")

# A String slice calls string_slice, which neither compiler emits into main.ll:
# it's linked from ritzlib/string, as a program would, with what string needs.
STRING_UNITS = ("string", "strview", "hash", "siphash")


def _string_objects(compiler, ritz1_bin) -> tuple:
    return for_header.library_objects(compiler, ritz1_bin, STRING_UNITS)


@pytest.fixture
def run_with(ritz1_bin, compile_with):
    def strings(compiler):
        return _string_objects(compiler, ritz1_bin)

    def go(compiler, name, program):
        got = batching.run(compiler, program, for_header.batch_build(ritz1_bin, strings),
                           compile=for_header.batch_compile(ritz1_bin))
        if got is not None:
            return got
        comp, ll, work = compile_with(compiler, name, program)
        assert comp.returncode == 0 and ll.exists(), (
            f"{compiler} failed on {name}:\n{comp.stdout[-2000:]}\n{comp.stderr[-2000:]}")
        link, exe = for_header._link(compiler, ritz1_bin, ll, work, strings(compiler))
        assert link.returncode == 0, f"{name} would not link:\n{link.stderr[-2000:]}"
        return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
    return go

# `v` holds 10, 20, 30, 40.  `back` reads v's element 1 without `[]`, and `length`
# is t's element count spelled for the box.
BOXES = {
    "Vec": ("    var v: Vec<i32> = vec_new<i32>()\n"
            "    v.push(10)\n    v.push(20)\n    v.push(30)\n    v.push(40)\n",
            "*(v.data + 1)", "t.len"),
    "Span": ("    var a: [4]i32 = [10, 20, 30, 40]\n"
             "    var v: Span<i32> = span_from_ptr<i32>(@a[0], 4)\n",
             "a[1]", "t.len"),
    "String": ("    var v: String = string_new()\n    v.data = vec_new<u8>()\n"
               "    v.data.push(10)\n    v.data.push(20)\n    v.data.push(30)\n    v.data.push(40)\n",
               "*(v.data.data + 1) as i32", "t.data.len"),
}

# Both spellings of elements 1 and 2, and 1..3 of the same: an off-by-one in `..=`
# changes the length and the last element.
RANGES = {"exclusive": ("1..3", 2, 30), "inclusive": ("1..=2", 2, 30),
          "inclusive_to_the_end": ("1..=3", 3, 40), "exclusive_to_the_end": ("1..4", 3, 40)}

# A view writes through to `v`; a copy doesn't.
WRITES_THROUGH = {"Vec": False, "Span": True, "String": False}


def _main(setup: str, rng: str, body: str) -> str:
    return f"{HEADER}pub fn main() -> i32\n{setup}    let t = v[{rng}]\n{body}"


@case(box=sorted(BOXES), rng=sorted(RANGES))
def the_first_element_of_a_slice(box, rng):
    setup, _, _ = BOXES[box]
    spelled, _, _ = RANGES[rng]
    return Run(_main(setup, spelled, "    return t[0] as i32\n"), 20)


@case(box=sorted(BOXES), rng=sorted(RANGES))
def the_last_element_of_a_slice(box, rng):
    setup, _, _ = BOXES[box]
    spelled, length, last = RANGES[rng]
    return Run(_main(setup, spelled, f"    return t[{length - 1}] as i32\n"), last)


@case(box=sorted(BOXES), rng=sorted(RANGES))
def the_sum_of_a_slice(box, rng):
    setup, _, _ = BOXES[box]
    spelled, length, last = RANGES[rng]
    terms = " + ".join(f"t[{i}]" for i in range(length))
    return Run(_main(setup, spelled, f"    return ({terms}) as i32\n"), sum(range(20, last + 1, 10)))


@case(box=sorted(BOXES), rng=sorted(RANGES))
def the_length_of_a_slice(box, rng):
    setup, _, length_of = BOXES[box]
    spelled, length, _ = RANGES[rng]
    return Run(_main(setup, spelled, f"    return {length_of} as i32\n"), length)


# A String's length is `t.data.len`: `t.len` names no field, on all three.
@case(rng=sorted(RANGES))
def the_len_field_of_a_string_slice_is_refused(rng):
    setup, _, _ = BOXES["String"]
    spelled, _, _ = RANGES[rng]
    return Refused(_main(setup, spelled, "    return t.len as i32\n"),
                   no_field("String", "len"))  # §7.7 rule 5(a)


# `t[0] = 7` lands in t; in v too for a Span, a view, and not for a Vec or a String,
# copies.  The `let` holds the header: the elements are behind its pointer.
@case(box=sorted(BOXES), rng=sorted(RANGES))
def a_write_through_a_slice(box, rng):
    setup, back, _ = BOXES[box]
    spelled, _, _ = RANGES[rng]
    body = f"    t[0] = 7\n    return (t[0] as i32) * 100 + {back}\n"
    want = 707 if WRITES_THROUGH[box] else 720
    return Run(_main(setup, spelled, body), want % 256)


# The slice leaves its neighbours alone: a write to t[1] doesn't reach v[1] or
# v[3], or t[0].
@case(box=sorted(BOXES))
def a_write_to_a_slice_keeps_its_neighbours(box):
    setup, back, _ = BOXES[box]
    last = back.replace("1", "3")
    body = f"    t[1] = 7\n    return (t[0] as i32) + {back} + {last}\n"
    # t[1] is v[2] in a view: v[1] and v[3] are untouched either way.
    return Run(_main(setup, "1..3", body), 20 + 20 + 40)


# A slice is a Vec, Span or String local like any other, so it slices again:
# v[1..4] is 20, 30, 40 and its [1..=2] is 30, 40.
@case(box=sorted(BOXES))
def a_slice_of_a_slice(box):
    setup, _, length_of = BOXES[box]
    body = f"    let u = t[1..=2]\n    return (u[1] as i32) + {length_of.replace('t.', 'u.')} as i32\n"
    return Run(_main(setup, "1..4", body), 42)


# The local doesn't have to be declared with its type: a Span a plain function
# returned, or a by-value Span parameter, slices the same way.
SHAPES = {
    "returned_by_a_call": ("fn ms(a: *i32) -> Span<i32>\n    return span_from_ptr<i32>(a, 4)\n\n",
                           "    var a: [4]i32 = [10, 20, 30, 40]\n    var v = ms(@a[0])\n"
                           "    let t = v[1..=2]\n    return (t[1] + t.len) as i32\n"),
    "a_parameter": ("fn tail(v: Span<i32>) -> i32\n    let t = v[1..3]\n    return (t[1] + t.len) as i32\n\n",
                    "    var a: [4]i32 = [10, 20, 30, 40]\n"
                    "    return tail(span_from_ptr<i32>(@a[0], 4))\n"),
}


@case(shape=sorted(SHAPES))
def a_span_slices_however_it_was_bound(shape):
    before, body = SHAPES[shape]
    return Run(f"{HEADER}{before}pub fn main() -> i32\n{body}", 32)


# A Vec slice into a Span slot is a view of the Vec, not
# vec_slice's copy (ritz0's _emit_vec_span_slice, LANGUAGE_SPEC §3.4):
# `Span$T { ptr: v.data + lo, len: hi - lo }`.  ritz1 refused it, located
# ("this slice ... isn't lowered by ritz1").
VEC_SETUP = BOXES["Vec"][0]
COUNTER = "var g_calls: i32 = 0\n\nfn idx() -> i64\n    g_calls += 1\n    return 1\n\n"


def _into_span(rng: str, body: str, before: str = "") -> str:
    return (f"{HEADER}{before}pub fn main() -> i32\n{VEC_SETUP}"
            f"    let t: Span<i32> = v[{rng}]\n{body}")


@case()
def a_vec_slice_into_a_span_reads_the_vec():
    return Run(_into_span("1..3", "    return (t[1] + t.len) as i32\n"), 32)


# A view, so a write through `t` lands in `v` (a copy's wouldn't: 720).
@case()
def a_write_through_a_vec_slice_into_a_span_lands_in_the_vec():
    body = "    t[0] = 7\n    return (t[0] as i32) * 100 + *(v.data + 1)\n"
    return Run(_into_span("1..3", body), 707 % 256)


# The Vec can be a by-value field: `b.data[1..3]` is the same view.
@case()
def a_vec_field_slice_into_a_span_reads_the_vec():
    return Run(f"{HEADER}struct B\n    data: Vec<i32>\n\npub fn main() -> i32\n{VEC_SETUP}"
               "    let b = B { data: v }\n    let t: Span<i32> = b.data[1..3]\n"
               "    return (t[1] + t.len) as i32\n", 32)


# `lo` appears in both fields, and is evaluated once: idx() runs one time.
@case()
def a_call_in_the_low_bound_of_a_vec_view_runs_once():
    body = "    return (t[0] + t.len * 10) as i32 + g_calls * 100\n"  # 20 + 2 * 10 + 1 * 100
    return Run(_into_span("idx()..3", body, COUNTER), (20 + 20 + 100) % 256)


# A call inside the bound isn't the bound itself, so it can't be shared: ritz1
# refuses rather than run it twice.  ritz0 emits the bound once and takes it.
@case(compilers=RITZ1S)
def a_call_inside_the_low_bound_of_a_vec_view_is_refused_on_ritz1():
    return Refused(_into_span("idx() + 0..3", "    return t.len as i32\n", COUNTER),
                   "this slice of a Vec, Span or String isn't lowered by ritz1")


# The same view wherever a Span is expected, not only an annotated
# let: a return (`-> Span<T>`, `-> [T]`, or the tail), an argument, and a
# variant payload (`Some(..)` into `-> Option<[T]>`, `Ok(..)`).  ritz1 made a
# vec_slice copy there (a Vec in a Span slot) or, for a field through a `&B`,
# refused it.  Each program reads back through the view, then writes through
# it: a copy would leave `v` at 20 (score 20 * 100 + 2 -> 210 mod 256).
INTO_SPAN_SITES = {
    "return": ("fn view(v:& Vec<i32>, lo: i64) -> Span<i32>\n    return v[lo..3]\n\n",
               "    var t = view(@&v, 1)\n"),
    "bracket_return": ("fn view(v:& Vec<i32>, lo: i64) -> [i32]\n    return v[lo..3]\n\n",
                       "    var t = view(@&v, 1)\n"),
    "tail": ("fn view(v:& Vec<i32>, lo: i64) -> Span<i32>\n    v[lo..3]\n\n",
             "    var t = view(@&v, 1)\n"),
    "argument": ("fn through(s: Span<i32>) -> Span<i32>\n    s\n\n",
                 "    var t = through(v[1..3])\n"),
    "some_field_through_ref": ("struct B\n    data: Vec<i32>\n\n"
                               "fn head(b:& B) -> Option<[i32]>\n    Some(b.data[1..3])\n\n",
                               "    var b = B { data: v }\n"
                               "    var t = match head(@&b)\n        Some(s) => s\n"
                               "        None => span_empty<i32>()\n"),
    "ok_return": ("fn view(v:& Vec<i32>) -> Result<Span<i32>, i32>\n    return Ok(v[1..3])\n\n",
                  "    var t = match view(@&v)\n        Ok(s) => s\n"
                  "        Err(_) => span_empty<i32>()\n"),
    "struct_field": ("struct H\n    s: Span<i32>\n\n",
                     "    var h = H { s: v[1..3] }\n    var t = h.s\n"),
}


@case(site=sorted(INTO_SPAN_SITES))
def a_vec_slice_where_a_span_is_expected_is_a_view(site):
    before, setup = INTO_SPAN_SITES[site]
    # `some_field_through_ref` moves `v` into `b`: `b.data` is the Vec,
    # so its bytes are `b.data.data`; every other site still holds `v`.
    back = "b.data" if site == "some_field_through_ref" else "v"
    body = ("    t[0] = 7\n"
            f"    let back: i32 = *({back}.data + 1)\n"
            "    return (t[1] - 30 + t.len as i32 + back * 100 - 700) as i32\n")
    # t = [20, 30]: t[1] - 30 = 0, t.len = 2, back = 7 through a view.
    return Run(f"{HEADER}{before}pub fn main() -> i32\n{VEC_SETUP}{setup}{body}", 2)


# A view copies nothing, so it takes a Vec of a move-only element (one that
# owns a Vec): from a local and through a `@&Vec<P>`. ritz0 instantiated the
# copying Vec<P>.slice for every range index and refused the view with
# "cannot move out of a reference" (imaging's jpeg_decode).
MOVE_ONLY_VIEW = """\
struct P
    bytes: Vec<u8>

fn count(ps: [P]) -> i64
    ps.len

fn through_ref(v: @&Vec<P>, n: i64) -> i64
    count(v[0..n])

pub fn main() -> i32
    var v: Vec<P> = vec_new<P>()
    v.push(P { bytes: vec_new<u8>() })
    v.push(P { bytes: vec_new<u8>() })
    (count(v[0..1]) + through_ref(@&v, 2) * 10) as i32
"""


@case()
def a_view_of_a_vec_of_move_only_elements_takes_no_copy():
    return Run(HEADER + MOVE_ONLY_VIEW, 21)


# Every other Span slot takes the view too: a tail or `return` of a `-> [P]`
# fn (a field of `self` among them), a typed let, an assignment, a struct
# field, a payload, an if arm, and a generic method's instance at a move-only T.
# richtext's Document lent its Vec<Block> one block at a time for want of the
# method's tail. Each row's program adds up to 1.
MOVE_ONLY_SLOT_DECLS = """\
struct P
    bytes: Vec<u8>

struct Bag
    items: Vec<P>

struct View
    ps: [P]

struct Box<T>
    items: Vec<T>

impl Bag
    pub fn as_span(self: @Bag) -> [P]
        self.items[0..self.items.len]

impl<T> Box<T>
    pub fn as_span(self: @Box<T>) -> [T]
        self.items[0..self.items.len]

fn tail(v: @Vec<P>) -> [P]
    v[0..v.len]

fn early(v: @Vec<P>) -> [P]
    return v[0..v.len]

fn pick(v: @Vec<P>, all: bool) -> [P]
    if all then v[0..v.len] else v[0..0]

fn some(v: @Vec<P>) -> Option<[P]>
    Some(v[0..v.len])

"""
MOVE_ONLY_SLOT_SETUP = ("    var v: Vec<P> = vec_new<P>()\n"
                        "    v.push(P { bytes: vec_new<u8>() })\n")
MOVE_ONLY_SLOTS = {
    "fn_tail": "    tail(@v).len as i32\n",
    "return": "    early(@v).len as i32\n",
    "method_tail_of_a_self_field": ("    let b = Bag { items: v }\n"
                                    "    b.as_span().len as i32\n"),
    "typed_let": "    let s: [P] = v[0..1]\n    s.len as i32\n",
    "assignment": "    var s: [P] = v[0..0]\n    s = v[0..1]\n    s.len as i32\n",
    "struct_field": "    let w = View { ps: v[0..1] }\n    w.ps.len as i32\n",
    "payload": ("    match some(@v)\n        Some(s) => s.len as i32\n"
                "        None => 9\n"),
    "if_arm": "    pick(@v, true).len as i32\n",
    "generic_method": ("    let b = Box<P> { items: v }\n"
                       "    b.as_span().len as i32\n"),
}


@case(row=sorted(MOVE_ONLY_SLOTS))
def every_span_slot_takes_a_view_of_move_only_elements(row):
    return Run(f"{HEADER}{MOVE_ONLY_SLOT_DECLS}pub fn main() -> i32\n"
               f"{MOVE_ONLY_SLOT_SETUP}{MOVE_ONLY_SLOTS[row]}", 1)


# `lo` is in both of the view's fields; a call there runs once, as for a let.
@case()
def a_call_in_the_low_bound_of_a_returned_view_runs_once():
    return Run(f"{HEADER}{COUNTER}fn view(v:& Vec<i32>) -> Span<i32>\n    return v[idx()..3]\n\n"
               f"pub fn main() -> i32\n{VEC_SETUP}    let t = view(@&v)\n"
               "    return (t[0] + t.len * 10) as i32 + g_calls * 100\n", (20 + 20 + 100) % 256)


# A call inside the bound can't be shared: refused, located, not made a copy
# (a Vec in the Span return slot, invalid IR).
@case(compilers=RITZ1S)
def a_call_inside_the_low_bound_of_a_returned_view_is_refused_on_ritz1():
    return Refused(f"{HEADER}{COUNTER}fn view(v:& Vec<i32>) -> Span<i32>\n    return v[idx() + 0..3]\n\n"
                   f"pub fn main() -> i32\n{VEC_SETUP}    return view(@&v).len as i32\n",
                   "this slice of a Vec, Span or String isn't lowered by ritz1")


# A struct that isn't one of the three has no slice.  ritz1 read it as an address.
@case(compilers=RITZ1S)
def a_slice_of_another_struct_is_refused_on_ritz1():
    return Refused(f"{HEADER}pub fn main() -> i32\n    var v = S {{ x: 1, y: 2 }}\n"
                   "    let t = v[0..1]\n    return 0\n",
                   "a struct can't be sliced (only String, Vec and Span can)")


# A Span<u8> needs no import, and then there's no span_slice: ritz1 builds the
# view itself, `Span$u8 { ptr: v.ptr + lo, len: hi - lo }`, as ritz0 does.
# The Span is a parameter: `let v: Span<u8> = @a` is refused on ritz1.
NO_IMPORT = """\
fn idx() -> i64
    return 1

fn f(v: Span<u8>) -> i32
    let lo: i64 = 1
{body}
pub fn main() -> i32
    var a: [4]u8 = [10, 20, 30, 40]
    let r: i32 = f(@a)
    return r * 100 + a[1] as i32
"""
NO_IMPORT_ROWS = {
    "t1": ("    let t = v[1..3]\n    return t[1] as i32\n", 30 * 100 + 20),
    "len": ("    let t = v[1..=3]\n    return t.len as i32\n", 3 * 100 + 20),
    "a_name": ("    let t = v[lo..=2]\n    return (t[1] as i32) + t.len as i32\n", 32 * 100 + 20),
    "write": ("    let t = v[1..3]\n    t[0] = 7\n    return 0\n", 7),
}


@case(row=sorted(NO_IMPORT_ROWS))
def a_span_slice_needs_no_import(row):
    body, want = NO_IMPORT_ROWS[row]
    return Run(NO_IMPORT.format(body=body), want % 256)


# There `lo` is read twice, for the ptr and the len: a call is evaluated once
# (ritz1 refused it).  Read twice, N is 2 and the len 1 or 2.
@case()
def a_call_in_the_bound_is_read_once():
    program = "var N: i64 = 0\n\nfn bump() -> i64\n    N = N + 1\n    return N\n\n" + NO_IMPORT.format(
        body="    let t = v[bump()..3]\n    return (t[0] as i32) + (t.len * 10 + N) as i32\n")
    # t is [20, 30]: 20 + 2 * 10 + 1, and a[1] is 20.
    return Run(program, (41 * 100 + 20) % 256)


TABLE = table_rows.cases(globals())


@pytest.mark.integration
@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(TABLE),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(TABLE)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    # A String slice links ritzlib/string: `strings` is `run_with`'s.
    def strings(compiler):
        return _string_objects(compiler, ritz1_bin)

    table_rows.assert_rows(compiler, table_rows.chunk(TABLE, compiler, chunk),
                           build=for_header.batch_build(ritz1_bin, strings),
                           compile=for_header.batch_compile(ritz1_bin), work=tmp_path)
