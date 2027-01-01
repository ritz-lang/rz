#!/usr/bin/env python3
"""`.is_none()` and its family on an element of a `Vec<Option<_>>` (AGAST #7701).

ritz1 said "Cannot call method 'is_none' on unknown type" of `h.held[i].is_none()`:
the element's type was looked for among structs and user enums, and an `Option`
or a `Result` is neither.  It hit every way to an element of a Vec or a Span.
An element reached through a call's result or a reference to an array is read
through a view, which only struct elements had: there an enum's own methods, a
read, a store and a borrow failed too.

The rows are the way to the element, each asking all of an Option's methods and
all of a Result's; then the payloads, where the call stands, and what runs how
often.  Each exits with what its program means, so no compiler is the oracle.
"""

import pytest

import test_ritz1_for_header as for_header
import test_table_rows as table_rows
from ref_rules import REF_TO_OTHER_TYPE
from test_index_through_reference import _string_objects
from test_table_rows import ALL, Row, Run

TYPES = """\
import ritzlib.gvec
import ritzlib.span
import ritzlib.string

enum Why
    Late
    Lost

impl Why
    fn code(self: @Why) -> i32
        match *self
            Why.Late => 1
            Why.Lost => 2

struct Box
    n: i32

struct H
    held: Vec<Option<i32>>
    won: Vec<Result<i32, Why>>
    boxes: Vec<Option<Box>>
    names: Vec<Option<String>>
    wide: Vec<Option<i64>>
    whys: Vec<Why>
    calls: i32

impl H
    fn all(self: @H) -> @Vec<Option<i32>>
        @self.held
    fn results(self: @H) -> @Vec<Result<i32, Why>>
        @self.won
    fn reasons(self: @H) -> @Vec<Why>
        @self.whys
    fn next(self: @&H) -> i64
        self.calls += 1
        self.calls as i64 - 1

struct Outer
    h: H

# [None, Some(5)]
fn options() -> Vec<Option<i32>>
    var v = vec_new<Option<i32>>()
    v.push(None)
    v.push(Some(5))
    v

# [Err(Lost), Ok(6)]
fn results() -> Vec<Result<i32, Why>>
    var v = vec_new<Result<i32, Why>>()
    v.push(Err(Why.Lost))
    v.push(Ok(6))
    v

fn mk() -> H
    var h = H { held: options(), won: results(), boxes: vec_new<Option<Box>>(),
        names: vec_new<Option<String>>(), wide: vec_new<Option<i64>>(),
        whys: vec_new<Why>(), calls: 0 }
    h.boxes.push(None)
    h.boxes.push(Some(Box { n: 7 }))
    h.names.push(Some(string_from("abc")))
    h.names.push(None)
    h.wide.push(Some(1 << 40))
    h.whys.push(Why.Late)
    h.whys.push(Why.Lost)
    h

fn bit(b: bool, place: i32) -> i32
    if b then place else 0

"""

# Element 0 is None, element 1 Some(5): 1 + 2 + 4 + 8 + 9 + 5.
OPTION = ("    bit({v}[0].is_none(), 1) + bit({v}[1].is_some(), 2) + bit(not {v}[0].is_some(), 4)"
          " + bit(not {v}[1].is_none(), 8) + {v}[0].unwrap_or(9) + {v}[1].unwrap_or(9)\n")
# Element 0 is Err, element 1 Ok(6).
RESULT = ("    bit({v}[0].is_err(), 1) + bit({v}[1].is_ok(), 2) + bit(not {v}[0].is_ok(), 4)"
          " + bit(not {v}[1].is_err(), 8) + {v}[0].unwrap_or(9) + {v}[1].unwrap_or(9)\n")


def _row(name, body, want, fns="", setup="    var h = mk()\n"):
    return Row(name, ALL, Run(TYPES + fns + "pub fn main() -> i32\n" + setup + body, want))


def _ways(name, option, result, **how):
    """The same way to an element of a Vec of Options and of Results."""
    bind_option, v = option
    bind_result, w = result
    return [_row(f"{name}_option", bind_option + OPTION.format(v=v), 29, **how),
            _row(f"{name}_result", bind_result + RESULT.format(v=w), 30, **how)]


def _param(name, option, result, lend):
    """An element of a parameter declared `option` / `result`."""
    return [_row(f"{name}_option", f"    f({lend}h.held)\n", 29,
                 f"fn f(v: {option}) -> i32\n" + OPTION.format(v="v") + "\n"),
            _row(f"{name}_result", f"    f({lend}h.won)\n", 30,
                 f"fn f(v: {result}) -> i32\n" + RESULT.format(v="v") + "\n")]


MOVED = "cannot move out of a reference"


def _refused(name, body, fns="", message=MOVED):
    """`body` with a `^` where `message`, the whole diagnostic, is reported."""
    return Row(name, ALL, table_rows._refusal(
        TYPES + fns + "pub fn main() -> i32\n    var h = mk()\n" + body, message))


TABLE = [
    *_ways("field", ("", "h.held"), ("", "h.won")),
    *_ways("nested_field", ("", "o.h.held"), ("", "o.h.won"), setup="    let o = Outer { h: mk() }\n"),
    *_ways("ref_local", ("    let v: @Vec<Option<i32>> = @h.held\n", "v"),
           ("    let v: @Vec<Result<i32, Why>> = @h.won\n", "v")),
    *_ways("deref_local", ("    let v: @Vec<Option<i32>> = @h.held\n", "(*v)"),
           ("    let v: @Vec<Result<i32, Why>> = @h.won\n", "(*v)")),
    *_ways("value_local", ("    let v = options()\n", "v"), ("    let v = results()\n", "v")),
    *_ways("call_result", ("", "h.all()"), ("", "h.results()")),
    *_param("ref_param", "@Vec<Option<i32>>", "@Vec<Result<i32, Why>>", "@"),
    *_param("mut_param", "@&Vec<Option<i32>>", "@&Vec<Result<i32, Why>>", "@&"),
    *_param("span_param", "Span<Option<i32>>", "Span<Result<i32, Why>>", "@"),
    _row("array_ref_param_option", "    let a: [2]Option<i32> = [None, Some(5)]\n    f(@a)\n", 29,
         "fn f(v: @[2]Option<i32>) -> i32\n" + OPTION.format(v="v") + "\n"),
    _row("array_ref_param_result", "    let a: [2]Result<i32, Why> = [Err(Why.Lost), Ok(6)]\n    f(@a)\n", 30,
         "fn f(v: @[2]Result<i32, Why>) -> i32\n" + RESULT.format(v="v") + "\n"),
    # An enum element read through a view: its own method, a copy, a match, a
    # borrow and a store.
    _row("call_result_enum", "    let w = h.reasons()[0]\n    let r: @Why = @h.reasons()[1]\n"
         "    h.reasons()[1].code() * 100 + w.code() * 10 + r.code() - 200\n", 12),
    _row("call_result_match", "    match h.all()[1]\n        Some(n) => n\n        None => 0\n", 5),
    _row("array_ref_store", "    var a: [2]Option<i32> = [None, None]\n    f(@&a)\n    a[1].unwrap_or(0)\n", 4,
         "fn f(v: @&[2]Option<i32>)\n    v[1] = Some(4)\n\n"),
    _row("array_ref_borrow", "    let a: [2]Option<i32> = [None, Some(5)]\n    f(@a)\n", 5,
         "fn f(v: @[2]Option<i32>) -> i32\n    let o: @Option<i32> = @v[1]\n    o.unwrap_or(0)\n\n"),
    _refused("array_ref_borrow_of_another_type", "    0\n",
             "fn f(v: @[2]Option<i32>)\n    let q = v\n    let o: @Option<u8> = ^@q[1]\n\n", REF_TO_OTHER_TYPE),
    # The payload is a struct, one with a Drop, and one wider than an i32.
    _row("struct_payload", "    bit(h.boxes[0].is_none(), 1) + h.boxes[1].unwrap_or(Box { n: 2 }).n"
         " + h.boxes[0].unwrap_or(Box { n: 30 }).n\n", 38),
    _row("owned_payload", "    bit(h.names[0].is_some(), 1) + bit(h.names[1].is_none(), 2)\n", 3),
    _row("wide_payload", "    (h.wide[0].unwrap_or(0) >> 38) as i32\n", 4),
    # An owned payload can't leave an element that is only borrowed.
    _refused("owned_unwrap", "    let v: @Vec<Option<String>> = @h.names\n    let s = ^v[0].unwrap()\n    0\n"),
    _refused("owned_unwrap_or",
             "    let v: @Vec<Option<String>> = @h.names\n    let s = ^v[0].unwrap_or(string_new())\n    0\n"),
    # Where the answer goes.
    _row("condition", "    if h.held[0].is_none() and not h.held[1].is_none()\n        return 3\n    0\n", 3),
    _row("loop_condition", "    var i: i64 = 1\n    while h.held[i].is_some()\n        i -= 1\n    i as i32 + 4\n", 4),
    _row("inferred_let", "    let none = h.held[0].is_none()\n    let n = h.held[1].unwrap_or(0)\n"
         "    bit(none, 1) + n as i32\n", 6),
    _row("typed_let", "    let n: i32 = h.won[1].unwrap_or(0)\n    n\n", 6),
    # The index runs once, and the element is left as it was.
    _row("index_runs_once", "    let i: @&H = @&h\n    let v = options()\n"
         "    let some = v[i.next() + 1].is_some()\n    bit(some, 10) + h.calls\n", 11),
    _row("element_kept", "    let a = h.held[1].unwrap_or(0)\n    let b = h.held[1].unwrap_or(0)\n"
         "    (a + b) as i32 + bit(h.held[1].is_some(), 1)\n", 11),
]


@pytest.mark.integration
@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(TABLE),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(TABLE)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    def strings(compiler):
        return _string_objects(compiler, ritz1_bin)

    table_rows.assert_rows(compiler, table_rows.chunk(TABLE, compiler, chunk),
                           build=for_header.batch_build(ritz1_bin, strings),
                           compile=for_header.batch_compile(ritz1_bin), work=tmp_path)
