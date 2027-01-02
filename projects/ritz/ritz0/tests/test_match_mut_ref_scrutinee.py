"""`match d` on a `d: @&E` matches the enum it refers to (LANGUAGE_SPEC §8.2).

As for a `d: @E`, a payload binds a copy, taken when the arm starts, and
`@a` of one is the payload in the caller's enum until the arm writes that
enum.  Through an `@&E` the arm can write it, which an `@E` never allows.

The other way round, a payload that is itself a reference or pointer to an
enum (`Option<@E>`, `H(@E)`) binds as one: `*r` is the enum.
"""

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_runs

pytestmark = pytest.mark.integration

PRELUDE = """\
var g_log: i64 = 0

struct P
    a: i64
    b: i64

enum E
    One(i64)
    Two(P)
    Zero

enum Light
    Red
    Green

struct D
    id: i64

impl Drop for D
    fn drop(self: @&D)
        g_log = g_log * 10 + self.id

enum Held
    Full(D)
    Empty

fn note(n: i64)
    g_log = g_log * 10 + n

fn read(n: @i64) -> i64
    *n

fn sum(p: @P) -> i64
    p.a * 10 + p.b

"""

# How `d`, an `@&E` to `v`, comes to be: (the fn's param, its first lines, the argument).
SHAPES = {
    "param": ("d: @&E", "", "@&v"),
    "typed_let": ("v: E", "    var w: E = v\n    let d: @&E = @&w\n", "v"),
    "untyped_let": ("v: E", "    var w: E = v\n    let d = @&w\n", "v"),
    "let_from_a_pointer": ("q: *E", "    let d: @&E = @&*q\n", "@&v as *E"),
}


def _shape(param: str, before: str, arg: str) -> str:
    """Each shape as a statement and as a value, over each variant's payload."""
    return (PRELUDE
            + f"fn said({param})\n{before}    match d\n        One(n) => note(n)\n        Two(p) => note(p.a + p.b)\n"
            "        Zero => note(9)\n    note(1)\n\n"
            f"fn value({param}) -> i64\n{before}    let got: i64 = match d\n        One(n) => n\n"
            "        Two(p) => p.a * 10 + p.b\n        Zero => 9\n    got\n\n"
            f"fn part({param}) -> P\n{before}    match d\n        One(n) => P {{ a: n, b: n }}\n        Two(p) => p\n"
            "        Zero => P { a: 0, b: 0 }\n\n"
            "fn code(start: E) -> i32\n    var v: E = start\n    g_log = 0\n"
            f"    said({arg})\n    let whole: P = part({arg})\n"
            f"    (g_log * 10000 + value({arg}) * 100 + whole.a * 10 + whole.b) as i32\n\n"
            "pub fn main() -> i32\n"
            "    if code(E.One(3)) != 310333\n        return 1\n"
            "    if code(E.Two(P { a: 2, b: 5 })) != 712525\n        return 2\n"
            "    if code(E.Zero) != 910900\n        return 3\n    0\n")


def _main(fns: str, body: str) -> str:
    return PRELUDE + fns + "\npub fn main() -> i32\n" + body


# name -> (program, exit code)
ARMS = {
    "payload_read_after_the_arm_writes_the_enum": (_main(
        "fn take(d: @&E) -> i64\n    match d\n        One(n) =>\n            *d = E.Zero\n            n\n"
        "        Two(p) =>\n            *d = E.One(1)\n            p.a * 10 + p.b\n        Zero => 9\n",
        "    var v: E = E.Two(P { a: 2, b: 5 })\n"
        "    if take(@&v) != 25\n        return 1\n    if take(@&v) != 1\n        return 2\n"
        "    take(@&v) as i32\n"), 9),
    "address_of_a_payload_is_in_the_enum": (_main(
        "fn first(d: @&E) -> Option<@i64>\n    match d\n        One(n) => Some(@n)\n        _ => None\n\n"
        "fn second(d: @&E) -> Option<@P>\n    match d\n        Two(p) => Some(@p)\n        _ => None\n",
        "    var v: E = E.One(3)\n    let start: u64 = @v as u64\n    match first(@&v)\n        Some(n) =>\n"
        "            if *n != 3 or n as u64 <= start or n as u64 >= start + sizeof(E) as u64\n"
        "                return 1\n        None => return 2\n"
        "    var w: E = E.Two(P { a: 2, b: 5 })\n    let from: u64 = @w as u64\n    match second(@&w)\n        Some(p) =>\n"
        "            if p.b != 5 or p as u64 <= from or p as u64 >= from + sizeof(E) as u64\n"
        "                return 3\n        None => return 4\n    0\n"), 0),
    "address_of_a_payload_after_the_arm_writes_the_enum": (_main(
        "fn take(d: @&E) -> i64\n    match d\n        One(n) =>\n            *d = E.One(8)\n            read(@n)\n"
        "        Two(p) =>\n            *d = E.Two(P { a: 8, b: 8 })\n            sum(@p)\n        Zero => 9\n",
        "    var v: E = E.One(3)\n    if take(@&v) != 3\n        return 1\n"
        "    v = E.Two(P { a: 2, b: 5 })\n    take(@&v) as i32\n"), 25),
    "catch_all_name_is_a_copy_of_the_enum": (_main(
        "fn other(d: @&E) -> i64\n    match d\n        Zero => 9\n        rest =>\n            *d = E.Zero\n"
        "            match rest\n                One(n) => n\n                _ => 8\n",
        "    var v: E = E.One(3)\n    other(@&v) as i32 * 10 + other(@&v) as i32\n"), 39),
    "unit_enum": (_main(
        "fn flip(l: @&Light) -> i32\n    match l\n        Red =>\n            *l = Light.Green\n            1\n"
        "        Green => 2\n",
        "    var l: Light = Light.Red\n    flip(@&l) * 10 + flip(@&l)\n"), 12),
    "option_and_result": (_main(
        "fn held(o: @&Option<P>) -> i64\n    match o\n        Some(p) => sum(@p)\n        None => 9\n\n"
        "fn worked(r: @&Result<i32, P>) -> i64\n    match r\n        Ok(n) => n as i64\n        Err(e) => sum(@e)\n",
        "    var o: Option<P> = Some(P { a: 2, b: 5 })\n    var r: Result<i32, P> = Err(P { a: 1, b: 2 })\n"
        "    (held(@&o) + worked(@&r)) as i32\n"), 37),
    "move_only_payload_stays_in_the_enum": (_main(
        "fn peek(h: @&Held) -> i64\n    match h\n        Full(x) => x.id\n        Empty => 9\n\n"
        "fn run() -> i64\n    var h: Held = Held.Full(D { id: 4 })\n    let got: i64 = peek(@&h)\n    got + g_log\n",
        "    let got: i64 = run()\n    (got * 10 + g_log) as i32\n"), 44),
    "in_an_async_fn": (_main(
        "fn tick() -> Option<i32>\n    Some(1)\n\n"
        "async fn go(d: @&E) -> i64\n    let _ = await tick()\n    let got: i64 = match d\n        One(n) => n\n"
        "        Two(p) =>\n            *d = E.One(3)\n            p.a * 10 + p.b\n        Zero => 9\n"
        "    let _ = await tick()\n    got\n\n"
        "async fn both(d: @&E) -> i64\n    let a: i64 = await go(d)\n    let b: i64 = await go(d)\n    a * 2 + b\n",
        "    var v: E = E.Two(P { a: 2, b: 5 })\n    (await both(@&v)) as i32\n"), 53),
    "in_an_async_arm_that_awaits": (_main(
        "fn tick() -> Option<i32>\n    Some(1)\n\n"
        "async fn go(d: @&E) -> i64\n    match d\n        One(n) =>\n            let _ = await tick()\n"
        "            n\n"
        "        Two(p) =>\n            let _ = await tick()\n            let got: i64 = p.a * 10 + p.b\n"
        "            let _ = await tick()\n            got + p.b\n        Zero => 9\n",
        "    var v: E = E.Two(P { a: 2, b: 5 })\n    if (await go(@&v)) != 30\n        return 1\n"
        "    v = E.One(3)\n    if (await go(@&v)) != 3\n        return 2\n"
        "    v = E.Zero\n    (await go(@&v)) as i32\n"), 9),
}

# Each payload read back through `*r`: a reference, a pointer, an `@&` and a
# user enum's variant.
REFERENCE_PAYLOADS = """\
enum P
    X(i64)
    Y

fn from_ref(o: Option<@P>) -> Option<P>
    match o
        Some(r) => Some(*r)
        None => None

fn from_ptr(o: Option<*P>) -> Option<P>
    match o
        Some(r) => Some(*r)
        None => None

fn from_refmut(o: Option<@&P>) -> Option<P>
    match o
        Some(r) => Some(*r)
        None => None

enum Holder
    H(@P)
    N

fn from_user(h: Holder) -> Option<P>
    match h
        H(r) => Some(*r)
        N => None

fn value(o: Option<P>) -> i32
    match o
        Some(v) => match v
            X(n) => n as i32
            Y => 0
        None => 1

pub fn main() -> i32
    var p: P = P.X(7)
    if value(from_ref(Some(@p))) != 7
        return 1
    if value(from_ptr(Some(@p))) != 7
        return 2
    if value(from_refmut(Some(@&p))) != 7
        return 3
    if value(from_user(Holder.H(@p))) != 7
        return 4
    0
"""

ROWS = {f"matched_through_a_{name}": (_shape(*row), 0) for name, row in SHAPES.items()} | ARMS
ROWS["payloads_that_refer_to_an_enum"] = (REFERENCE_PAYLOADS, 0)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_match_reads_the_enum_a_reference_refers_to(compiler, tmp_path):
    assert_runs(compiler, tmp_path, ROWS)
