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


TICK = "fn tick() -> Option<i32>\n    Some(1)\n\n"

# An async arm that awaits runs in several states.  `{m}` is the scrutinee.
# name -> (program, exit code)
ASYNC_ARMS = {
    "scalar_and_struct_payloads_read_after_each_write": (_main(TICK + """\
async fn go(d: @&E) -> i64
    match {m}
        One(n) =>
            *d = E.Two(P { a: 8, b: 8 })
            let _ = await tick()
            let first: i64 = n
            *d = E.Zero
            let _ = await tick()
            first * 10 + n
        Two(p) =>
            *d = E.Zero
            let _ = await tick()
            let first: i64 = p.a * 10 + p.b
            *d = E.One(6)
            let second: i64 = p.a * 10 + p.b
            let _ = await tick()
            first + second + p.b
        Zero => 9
""", """\
    var v: E = E.One(3)
    if (await go(@&v)) != 33
        return 1
    if (await go(@&v)) != 9
        return 2
    v = E.Two(P { a: 2, b: 5 })
    if (await go(@&v)) != 55
        return 3
    (await go(@&v)) as i32
"""), 66),
    "address_of_a_payload_is_in_the_enum_until_the_arm_writes_it": (_main(TICK + """\
fn within(at: u64, start: u64) -> bool
    at > start and at < start + sizeof(E) as u64

async fn go(d: @&E, start: u64) -> i64
    match {m}
        One(n) =>
            let _ = await tick()
            if not within(@n as u64, start)
                return 100
            *d = E.Zero
            let _ = await tick()
            if within(@n as u64, start)
                return 101
            read(@n)
        Two(p) =>
            let _ = await tick()
            if not within(@p.b as u64, start)
                return 102
            *d = E.One(6)
            let _ = await tick()
            if within(@p.b as u64, start)
                return 103
            sum(@p) + read(@p.b)
        Zero => 9
""", """\
    var v: E = E.One(3)
    let start: u64 = @v as u64
    if (await go(@&v, start)) != 3
        return 1
    v = E.Two(P { a: 2, b: 5 })
    (await go(@&v, start)) as i32
"""), 30),
    "catch_all_name_is_a_copy_of_the_enum": (_main(TICK + """\
async fn go(d: @&E) -> i64
    match {m}
        Zero => 9
        rest =>
            let _ = await tick()
            *d = E.Zero
            let _ = await tick()
            match rest
                One(n) => n
                _ => 8
""", """\
    var v: E = E.One(3)
    let first: i64 = await go(@&v)
    (first * 10 + (await go(@&v))) as i32
"""), 39),
    "reference_into_a_payload_s_payload_is_in_the_enum": (_main(TICK + """\
enum Outer
    Has(E)
    Bare

async fn inner_of(d: @&Outer) -> Option<@P>
    match {m}
        Has(slot) =>
            let _ = await tick()
            match slot
                Two(p) => Some(@p)
                _ => None
        Bare => None
""", """\
    var v: Outer = Outer.Has(E.Two(P { a: 2, b: 5 }))
    let start: u64 = @v as u64
    match await inner_of(@&v)
        Some(p) =>
            if p as u64 <= start or p as u64 >= start + sizeof(Outer) as u64
                return 1
            sum(p) as i32
        None => 2
"""), 25),
    "payloads_of_an_enum_that_can_own": (_main(TICK + """\
enum Mixed
    Own(D)
    Num(i64)

async fn go(d: @&Mixed, start: u64) -> i64
    match {m}
        Own(x) =>
            let _ = await tick()
            let id: i64 = x.id
            *d = Mixed.Num(3)
            let _ = await tick()
            let at: u64 = @x as u64
            if at > start and at < start + sizeof(Mixed) as u64 then id else 50
        Num(n) =>
            let _ = await tick()
            *d = Mixed.Own(D { id: 7 })
            let _ = await tick()
            n

fn run() -> i64
    var v: Mixed = Mixed.Own(D { id: 4 })
    let start: u64 = @v as u64
    let first: i64 = await go(@&v, start)
    let second: i64 = await go(@&v, start)
    first * 10 + second
""", """\
    let got: i64 = run()
    (got * 2 + g_log) as i32
"""), 133),
    "payload_read_after_a_call_writes_the_enum": (_main(TICK + """\
fn clear(d: @&E)
    *d = E.One(1)

async fn go(d: @&E) -> i64
    match {m}
        Two(p) =>
            clear(d)
            let _ = await tick()
            p.a * 10 + p.b
        _ => 9
""", """\
    var v: E = E.Two(P { a: 2, b: 5 })
    (await go(@&v)) as i32
"""), 25),
    "payload_of_a_payload_read_after_the_outer_enum_is_written": (_main(TICK + """\
enum Outer
    Has(E)
    Bare

async fn go(d: @&Outer) -> i64
    match {m}
        Has(e) =>
            let _ = await tick()
            match @e
                Two(p) =>
                    let _ = await tick()
                    let first: i64 = sum(@p)
                    *d = Outer.Has(E.Two(P { a: 8, b: 8 }))
                    let _ = await tick()
                    first + sum(@p) + p.b
                _ => 1
        Bare => 9
""", """\
    var v: Outer = Outer.Has(E.Two(P { a: 2, b: 5 }))
    (await go(@&v)) as i32
"""), 55),
    "one_of_two_payloads_lent": (_main(TICK + """\
enum Pair
    Both(i64, P)
    Other(i64, P)
    Neither

async fn go(d: @&Pair) -> i64
    match {m}
        Both(n, p) =>
            let _ = await tick()
            let first: i64 = sum(@p)
            *d = Pair.Neither
            let _ = await tick()
            first + n
        Other(n, p) =>
            let _ = await tick()
            sum(@p) - n
        Neither => 9
""", """\
    var v: Pair = Pair.Both(7, P { a: 2, b: 5 })
    if (await go(@&v)) != 32
        return 1
    v = Pair.Other(7, P { a: 2, b: 5 })
    (await go(@&v)) as i32
"""), 18),
    "unit_variant_s_arm_builds_that_variant": (_main(TICK + """\
fn id_of(h: Held) -> i64
    match h
        Full(x) => x.id
        Empty => 8

async fn go(d: @&Held) -> i64
    match {m}
        Full(x) =>
            let _ = await tick()
            x.id
        Empty =>
            let _ = await tick()
            *d = Held.Full(D { id: 4 })
            id_of(Empty)
""", """\
    var v: Held = Held.Empty
    (await go(@&v)) as i32
"""), 8),
    "enum_that_owns_in_an_enum": (_main(TICK + """\
enum Outer
    Has(Held)
    Bare

async fn go(d: @&Outer) -> i64
    match {m}
        Has(h) =>
            let _ = await tick()
            match h
                Full(x) => x.id
                Empty => 1
        Bare => 9

fn run() -> i64
    var v: Outer = Outer.Has(Held.Full(D { id: 4 }))
    await go(@&v)
""", """\
    let got: i64 = run()
    (got * 10 + g_log) as i32
"""), 44),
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
ROWS |= {f"{name}_in_an_async_arm_of_{spelled}": (program.replace("{m}", scrutinee), code)
         for name, (program, code) in ASYNC_ARMS.items()
         for spelled, scrutinee in {"match_d": "d", "match_at_deref_d": "@*d"}.items()}
ROWS["payloads_that_refer_to_an_enum"] = (REFERENCE_PAYLOADS, 0)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_match_reads_the_enum_a_reference_refers_to(compiler, tmp_path):
    assert_runs(compiler, tmp_path, ROWS)
