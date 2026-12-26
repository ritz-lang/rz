"""A `var` with no initialiser is written before it's read (LANGUAGE_SPEC
§13.6).

`var x: T` is written by its parts: T's fields, followed down through structs
and tuples. Reading a place needs every part it covers written on every path,
or it's an error located at the binding's name. An array is one part, which
storing an element doesn't write. A place handed over to be written (`@&x`, a
`:&` argument, an `@x` that lands in a raw pointer or a span) counts as written
from there; one lent to an `@T` parameter is read. So is an `asm` block's `in`
or `inout` operand; its `out` one is written.

Parts with drop glue are test_unwritten_drop_parts.py's. One table per
compiler; a refused row marks the binding's name in the reading place with `^`.
"""

import pytest

from init_parts import Part, read_before_write
from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

pytestmark = pytest.mark.integration

PRELUDE = """\
struct Point
    x: i32
    y: i32

struct Line
    a: Point
    b: Point
    name: *u8

struct Table
    rows: [4]i32
    n: i64

fn total(p: @Point) -> i32
    p.x + p.y

fn fill(p: @&Point)
    p.x = 3
    p.y = 4

fn set(n:& i32)
    n = 7

fn fill_raw(p: *i32, n: i32)
    for i in 0..n
        *(p + i) = i

fn fill_all(xs: [i32])
    for i in 0..xs.len
        xs[i] = 2

fn known(n: i32) -> bool
    n > 0

"""

# Each: (body of `fn f(n: i32) -> i32`, binding, part, whether it's an array).
REFUSED = {
    "scalar": ("    var x: i32\n    ^x\n", "x", "", False),
    "pointer": ("    var p: *i32\n    *^p\n", "p", "", False),
    # The third pattern: a table filled at some indexes and returned.
    "array_filled_by_element": (
        "    var a: [4]i32\n    a[0] = 1\n    a[1] = 2\n    ^a[0]\n", "a", "", True),
    "array_filled_in_a_loop": (
        "    var a: [4]i32\n    for i in 0..4\n        a[i] = 1\n    let b = ^a\n    b[2]\n", "a", "", True),
    "array_element_added_to": ("    var a: [4]i32\n    ^a[n] += 1\n    0\n", "a", "", True),
    "array_field": (
        "    var t: Table\n    t.n = 1\n    t.rows[0] = 5\n    ^t.rows[0]\n", "t", "rows", True),
    "field": ("    var p: Point\n    p.x = 1\n    ^p.y\n", "p", "y", False),
    # The whole names the first part not written.
    "whole_struct": ("    var p: Point\n    p.x = 1\n    let q = ^p\n    q.x\n", "p", "y", False),
    "nested_field": (
        "    var l: Line\n    l.a = Point { x: 1, y: 2 }\n    l.b.x = 3\n    total(@^l.b)\n",
        "l", "b.y", False),
    "tuple_element": ("    var t: (i32, i32)\n    t.0 = 1\n    ^t.1\n", "t", "1", False),
    "lent_to_read": ("    var p: Point\n    total(@^p)\n", "p", "x", False),
    "written_on_one_branch": (
        "    var x: i32\n    if known(n)\n        x = 1\n    ^x\n", "x", "", False),
    "written_on_one_arm": (
        "    var x: i32\n    match n\n        0 => x = 1\n        _ => pass\n    ^x\n", "x", "", False),
    # A `while` may not run its body, nor a `for`.
    "written_in_a_while": (
        "    var x: i32\n    var i = n\n    while i > 0\n        x = i\n        i -= 1\n    ^x\n", "x", "", False),
    "written_in_a_for": (
        "    var x: i32\n    for i in 0..n\n        x = i\n    ^x\n", "x", "", False),
    "written_after_a_break": (
        "    var x: i32\n    loop\n        if known(n)\n            break\n        x = 1\n        break\n    ^x\n",
        "x", "", False),
    # Declared in the body: each pass starts unwritten again.
    "declared_in_a_loop": (
        "    var sum: i32 = 0\n    for i in 0..n\n        var x: i32\n        if i > 0\n            sum += ^x\n"
        "        x = i\n    sum\n", "x", "", False),
    "in_a_loop_before_its_write": (
        "    var x: i32\n    var sum: i32 = 0\n    for i in 0..n\n        sum += ^x\n        x = i\n    sum\n",
        "x", "", False),
    "store_through_a_pointer_part": (
        "    var l: Line\n    *^l.name = 1\n    0\n", "l", "name", False),
    "in_an_unsafe_block": ("    var x: i32\n    unsafe\n        return ^x\n", "x", "", False),
    "asm_input": (
        "    var x: i64\n    var y: i64 = 0\n    asm x86_64 (in ^x, out y):\n        movq {x}, {y}\n    y as i32\n",
        "x", "", False),
    "asm_text_input": ("    var x: i64\n    asm x86_64:\n        nopl ({^x})\n    0\n", "x", "", False),
    "asm_inout": (
        "    var x: i64\n    asm x86_64 (inout ^x):\n        addq $1, {x}\n    x as i32\n", "x", "", False),
}

LEGAL = {
    "written_by_asm": ("    var x: i64\n    asm x86_64 (out x):\n        movq $5, {x}\n    x as i32\n", 5),
    "declared_only": ("    var x: i32\n    var a: [4]i32\n    0\n", 0),
    "written_then_read": ("    var x: i32\n    x = 4\n    x\n", 4),
    "written_on_every_branch": (
        "    var x: i32\n    if n > 5\n        x = 1\n    else if n > 2\n        x = 2\n    else\n        x = 3\n"
        "    x\n", 2),
    "written_on_every_arm": (
        "    var x: i32\n    match n\n        0 => x = 1\n        _ => x = 9\n    x\n", 9),
    # A path that leaves joins nothing.
    "written_or_left": (
        "    var x: i32\n    if n > 5\n        return 1\n    else\n        x = 6\n    x\n", 6),
    "written_or_unreachable": (
        "    var x: i32\n    if n > 0\n        x = 5\n    else\n        unreachable(\"n\")\n    x\n", 5),
    # Only a `break` leaves a `loop`, or a `while true`.
    "written_before_the_break": (
        "    var x: i32\n    var i = 0\n    loop\n        i += 1\n        if i > n\n            x = 8\n"
        "            break\n    x\n", 8),
    "written_before_the_break_of_while_true": (
        "    var x: i32\n    while true\n        x = 8\n        break\n    x\n", 8),
    "built_by_field": (
        "    var l: Line\n    l.a.x = 1\n    l.a.y = 2\n    l.b = l.a\n    l.name = null\n    let m = l\n"
        "    total(@m.b)\n", 3),
    "tuple_by_element": ("    var t: (i32, i32)\n    t.0 = 1\n    t.1 = 2\n    t.0 + t.1\n", 3),
    "a_written_field_beside_an_unwritten_one": ("    var p: Point\n    p.x = 1\n    p.x\n", 1),
    "array_written_whole": ("    var a: [4]i32\n    a = [1, 2, 3, 4]\n    a[1] = 7\n    a[1] + a[2]\n", 10),
    "array_with_an_initialiser": ("    var a: [4]i32 = [0; 4]\n    a[1] = 7\n    a[1] + a[2]\n", 7),
    "array_length": ("    var a: [4]i32\n    a.len as i32\n", 4),
    "sizeof_a_binding": ("    var a: [4]i32\n    sizeof([4]i32) as i32\n", 16),
    "lent_to_write": ("    var p: Point\n    fill(@&p)\n    p.x + p.y\n", 7),
    "lent_to_a_mutable_param": ("    var x: i32\n    set(@&x)\n    x\n", 7),
    "lent_as_a_raw_pointer": ("    var a: [4]i32\n    fill_raw(@a[0], 4)\n    a[3]\n", 3),
    "lent_as_a_span": ("    var a: [4]i32\n    fill_all(@a)\n    a[3]\n", 2),
    "pointer_kept_in_a_local": (
        "    var x: i32\n    let p: *i32 = @x\n    *p = 5\n    x\n", 5),
}


# An async fn's body, checked as written: before lowering makes its locals
# fields of the future (LANGUAGE_SPEC §13.6, §16.1). Each: (body of `async fn
# f(n: i32) -> i32`, binding, part, whether it's an array).
ASYNC_REFUSED = {
    "no_await": ("    var x: i32\n    ^x\n", "x", "", False),
    "written_by_an_await_on_one_branch": (
        "    var x: i32\n    if known(n)\n        x = await ready(1)\n    ^x\n", "x", "", False),
    "read_after_an_await": (
        "    var x: i32\n    if known(n)\n        x = 1\n    let y: i32 = await later(n)\n    ^x + y\n",
        "x", "", False),
    "read_by_the_awaited_call": ("    var x: i32\n    await later(^x)\n", "x", "", False),
    "field_across_an_await": (
        "    var p: Point\n    p.x = await ready(1)\n    total(@^p)\n", "p", "y", False),
    "array_filled_across_an_await": (
        "    var a: [4]i32\n    a[0] = await later(n)\n    let b = ^a\n    b[0]\n", "a", "", True),
}

# ritz1 checks an async fn after lowering, where a local kept across an
# await is a field of the future: it catches only the fn with none.
RITZ1_ASYNC_GAPS = {name: 7350 for name in ASYNC_REFUSED if name != "no_await"}

ASYNC_LEGAL = {
    "written_by_an_await": ("    var x: i32\n    x = await ready(n)\n    x\n", 3),
    "written_on_every_branch_across_an_await": (
        "    var x: i32\n    if known(n)\n        x = await later(n)\n    else\n        x = 0\n"
        "    let y: i32 = await ready(1)\n    x + y\n", 4),
    "lent_to_write_then_awaited": (
        "    var p: Point\n    fill(@&p)\n    let y: i32 = await later(p.x)\n    p.y + y\n", 7),
}

ASYNC = """\
fn ready(v: i32) -> Option<i32>
    Some(v)

async fn later(v: i32) -> i32
    v

"""


# In a generic fn, `s.see(..)` is the bound's method.
GENERIC = """\
trait Sink
    fn see(self: @&Self, p: @Point)
    fn build(self: @Self, p: @&Point)

struct Sum
    n: i32

impl Sink for Sum
    fn see(self: @&Sum, p: @Point)
        self.n += p.x + p.y

    fn build(self: @Sum, p: @&Point)
        p.x = self.n
        p.y = 1

"""


def _program(body):
    return f"{PRELUDE}fn f(n: i32) -> i32\n{body}\npub fn main() -> i32\n    f(3)\n"


def _async(body):
    return f"{PRELUDE}{ASYNC}async fn f(n: i32) -> i32\n{body}\npub fn main() -> i32\n    await f(3)\n"


def _generic(body):
    return (f"{PRELUDE}{GENERIC}fn show<S: Sink>(s: @&S)\n{body}\n"
            "pub fn main() -> i32\n    var sum = Sum { n: 1 }\n    show(@&sum)\n    sum.n\n")


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_read_before_a_write_is_refused(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, {
        name: (_program(body), read_before_write(binding, Part(part, is_array)))
        for name, (body, binding, part, is_array) in REFUSED.items()} | {
            "lent_through_a_bound": (_generic("    var p: Point\n    p.x = 1\n    s.see(@^p)\n"),
                                     read_before_write("p", Part("y", False)))})


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_read_after_every_path_wrote_runs(compiler, tmp_path):
    assert_runs(compiler, tmp_path, {name: (_program(body), want) for name, (body, want) in LEGAL.items()} | {
        "built_through_a_bound": (_generic("    var p: Point\n    s.build(@&p)\n    s.see(@p)\n"), 3)})


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_async_fn_is_checked_as_written(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, {
        name: (_async(body), read_before_write(binding, Part(part, is_array)))
        for name, (body, binding, part, is_array) in ASYNC_REFUSED.items()},
        gaps=RITZ1_ASYNC_GAPS if compiler != "ritz0" else None)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_async_fn_written_on_every_path_runs(compiler, tmp_path):
    assert_runs(compiler, tmp_path, {name: (_async(body), want) for name, (body, want) in ASYNC_LEGAL.items()})
