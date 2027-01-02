#!/usr/bin/env python3
"""`+`, `-`, `*` and unary `-` on a struct, through `Add`, `Sub`, `Mul` and `Neg`
(LANGUAGE_SPEC §7.13, LARB ruling R85).

`a + b` with `a` a struct is the call `a.add(@b)`: the left operand picks the impl,
both operands are lent, and the result is owned. `a += b` is `a = a + b` with `a`'s
place evaluated once. Each row runs on ritz0, ritz1_bootstrap and ritz1, and a
refusal reports the same `line:col: message` on all three.
"""

import pytest

import test_ritz1_for_header as for_header
import test_table_rows as table_rows
from operator_rules import (impl_on_other, impl_result, impl_shape, left_picks, struct_operand,
                            takes_left, takes_right)
from ref_rules import ADDR_OF_VALUE
from test_ref_into_value import COMPILERS
from test_table_rows import Row, Run, assert_refusals, ritzlib_build

pytestmark = pytest.mark.integration


VEC3 = """\
struct Vec3
    x: f32
    y: f32
    z: f32

fn v3(x: f32, y: f32, z: f32) -> Vec3
    Vec3 { x: x, y: y, z: z }

impl Add for Vec3
    fn add(self: @Vec3, other: @Vec3) -> Vec3
        v3(self.x + other.x, self.y + other.y, self.z + other.z)

impl Sub for Vec3
    fn sub(self: @Vec3, other: @Vec3) -> Vec3
        v3(self.x - other.x, self.y - other.y, self.z - other.z)

impl Mul for Vec3
    fn mul(self: @Vec3, k: f32) -> Vec3
        v3(self.x * k, self.y * k, self.z * k)

impl Neg for Vec3
    fn neg(self: @Vec3) -> Vec3
        v3(-self.x, -self.y, -self.z)

fn is_at(v: @Vec3, x: f32, y: f32, z: f32) -> bool
    v.x == x and v.y == y and v.z == z

"""

# `m * v`: a right operand and a result of another type.
MAT2 = """\
struct Vec2
    x: f64
    y: f64

struct Mat2
    a: f64
    b: f64
    c: f64
    d: f64

impl Mul for Mat2
    fn mul(self: @Mat2, v: @Vec2) -> Vec2
        Vec2 { x: self.a * v.x + self.b * v.y, y: self.c * v.x + self.d * v.y }

impl Add for Vec2
    fn add(self: @Vec2, other: @Vec2) -> Vec2
        Vec2 { x: self.x + other.x, y: self.y + other.y }

"""

# A move-only number. LIVE counts what has been made and not dropped.
BIG = """\
var LIVE: i32 = 0
var CALLS: i32 = 0

struct Big
    n: i64

fn big(n: i64) -> Big
    LIVE += 1
    Big { n: n }

impl Drop for Big
    fn drop(self: @&Big)
        LIVE -= 1

impl Add for Big
    fn add(self: @Big, other: @Big) -> Big
        big(self.n + other.n)

impl Mul for Big
    fn mul(self: @Big, other: @Big) -> Big
        big(self.n * other.n)

impl Neg for Big
    fn neg(self: @Big) -> Big
        big(-self.n)

fn at(i: i64) -> i64
    CALLS += 1
    i

"""

PAIR = """\
struct Pair<T>
    a: T
    b: T

impl<T> Add for Pair<T>
    fn add(self: @Pair<T>, other: @Pair<T>) -> Pair<T>
        Pair<T> { a: self.a + other.a, b: self.b + other.b }

impl<T> Mul for Pair<T>
    fn mul(self: @Pair<T>, k: T) -> Pair<T>
        Pair<T> { a: self.a * k, b: self.b * k }

"""


def _program(prelude, body):
    return f"{prelude}pub fn main() -> i32\n{body}"


# name -> (prelude, main's body). Each exits 0 when the rule holds; a non-zero
# exit says which check failed.
RUNS = {
    "each_operator": (VEC3, """\
    let a: Vec3 = v3(1.0, 2.0, 3.0)
    let b: Vec3 = v3(10.0, 20.0, 30.0)
    let sum: Vec3 = a + b
    if not is_at(@sum, 11.0, 22.0, 33.0)
        return 1
    let diff: Vec3 = b - a
    if not is_at(@diff, 9.0, 18.0, 27.0)
        return 2
    let twice: Vec3 = a * 2.0
    if not is_at(@twice, 2.0, 4.0, 6.0)
        return 3
    let less: Vec3 = -a
    if not is_at(@less, -1.0, -2.0, -3.0)
        return 4
    0
"""),
    # `*` binds tighter than `+`, and a chain groups to the left.
    "chained": (VEC3, """\
    let a: Vec3 = v3(1.0, 2.0, 3.0)
    let b: Vec3 = v3(4.0, 5.0, 6.0)
    let k: f32 = 2.0
    let lit = a + b * k - -a * 3.0
    if not is_at(@lit, 12.0, 18.0, 24.0)
        return 1
    let left = a - b - a
    if not is_at(@left, -4.0, -5.0, -6.0)
        return 2
    let grouped = a - (b - a)
    if not is_at(@grouped, -2.0, -1.0, 0.0)
        return 3
    if (a + b).y != 7.0
        return 4
    0
"""),
    # A result in every kind of slot, and a place of every kind as an operand.
    "slots_and_places": (VEC3 + """\
struct Ray
    at: Vec3
    way: Vec3

fn along(r: @Ray, k: f32) -> Vec3
    r.at + r.way * k

fn doubled(v: @Vec3) -> Vec3
    return *v + *v

fn last(v: Vec3) -> f32
    v.z

""", """\
    let r: Ray = Ray { at: v3(1.0, 1.0, 1.0), way: v3(0.0, 1.0, 2.0) }
    let p: Vec3 = along(@r, 3.0)
    if not is_at(@p, 1.0, 4.0, 7.0)
        return 1
    let d: Vec3 = doubled(@p)
    if not is_at(@d, 2.0, 8.0, 14.0)
        return 2
    var vs: [2]Vec3 = [p, p * 2.0]
    vs[0] = vs[0] + vs[1]
    if last(vs[0] - p) != 14.0
        return 3
    let s: Ray = Ray { at: p + d, way: -p }
    if s.at.x != 3.0 or s.way.y != -4.0
        return 4
    let chosen: Vec3 = if p.x == 1.0 then p + d else p - d
    if chosen.x != 3.0
        return 5
    let pair: (Vec3, i32) = (p + d, 1)
    if pair.0.x != 3.0
        return 6
    if is_at(@(p + d), 3.0, 12.0, 21.0)
        return 0
    7
"""),
    "right_operand_of_another_type": (MAT2 + "fn same<T>(x: T) -> T\n    x\n\n", """\
    let m: Mat2 = Mat2 { a: 0.0, b: 2.0, c: 1.0, d: 0.0 }
    let v: Vec2 = Vec2 { x: 3.0, y: 5.0 }
    let once = m * v
    if once.x != 10.0 or once.y != 3.0
        return 1
    let twice = m * (m * v) + v
    if twice.x != 9.0 or twice.y != 15.0
        return 2
    let inferred = same(m * v)      # T is `mul`'s result, not Mat2
    if inferred.x != 10.0 or inferred.y != 3.0
        return 3
    0
"""),
    "matrices_chained": ("""\
struct Mat4
    m: [16]f32

fn scaling(k: f32) -> Mat4
    var out: Mat4 = Mat4 { m: [0.0; 16] }
    for i in 0..4
        out.m[i * 5] = k
    out

impl Mul for Mat4
    fn mul(self: @Mat4, other: @Mat4) -> Mat4
        var out: Mat4 = Mat4 { m: [0.0; 16] }
        for i in 0..16
            for k in 0..4
                out.m[i] += self.m[i / 4 * 4 + k] * other.m[k * 4 + i % 4]
        out

impl Add for Mat4
    fn add(self: @Mat4, other: @Mat4) -> Mat4
        var out: Mat4 = *self
        for i in 0..16
            out.m[i] += other.m[i]
        out

""", """\
    let one: Mat4 = scaling(1.0)
    var shift: Mat4 = one
    shift.m[3] = 5.0
    let mvp: Mat4 = scaling(2.0) * shift * scaling(3.0) + one
    if mvp.m[0] != 7.0 or mvp.m[3] != 30.0 or mvp.m[4] != 0.0
        return 1
    shift *= shift
    if shift.m[3] != 10.0
        return 2
    0
"""),
    # In a generic body the operator is the instance's: a struct's, or a number's.
    "generic_body": (VEC3 + MAT2.split("impl Add")[0] + """\
fn sum3<T>(a: @T, b: @T, c: @T) -> T
    *a + *b + *c

fn bounded<T: Add + Neg>(a: @T, b: @T) -> T
    var total: T = *a + *b
    total += *a
    -total

fn same<T>(x: T) -> T
    x

fn applied<M: Mul>(m: @M, v: @Vec2) -> f64
    let r: Vec2 = same<Vec2>(*m * *v)
    (*m * *v).x + r.y

""", """\
    let a: Vec3 = v3(1.0, 2.0, 3.0)
    let s: Vec3 = sum3(@a, @a, @a)
    if not is_at(@s, 3.0, 6.0, 9.0)
        return 1
    let one: i32 = 1
    if sum3(@one, @one, @one) != 3
        return 2
    let n: Vec3 = bounded(@a, @a)
    if not is_at(@n, -3.0, -6.0, -9.0)
        return 3
    let m: Mat2 = Mat2 { a: 0.0, b: 2.0, c: 1.0, d: 0.0 }
    if applied(@m, @Vec2 { x: 3.0, y: 5.0 }) != 13.0
        return 4
    0
"""),
    "generic_struct": (PAIR + """\
fn total<T>(a: @Pair<T>, b: @Pair<T>, k: T) -> Pair<T>
    *a + *b * k

""", """\
    let a: Pair<i32> = Pair<i32> { a: 1, b: 2 }
    let b: Pair<i32> = Pair<i32> { a: 10, b: 20 }
    let c = (a + b) * 2
    if c.a != 22 or c.b != 44
        return 1
    let f: Pair<f64> = Pair<f64> { a: 0.5, b: 1.5 }
    let g: Pair<f64> = f * 2.0 + f
    if g.a != 1.5 or g.b != 4.5
        return 2
    let t: Pair<i32> = total(@a, @b, 3)
    if t.a != 31 or t.b != 62
        return 3
    0
"""),
    # Neither operand moves, and every temporary drops once.
    "move_only": (BIG + """\
fn check() -> i32
    let a: Big = big(2)
    let b: Big = big(3)
    let c: Big = a + b * a + -b
    if c.n != 5 or LIVE != 3
        return 1
    let n: i64 = (a + b).n
    if n != 5 or LIVE != 3
        return 2
    let again: Big = a + a
    if again.n != 4 or a.n != 2
        return 3
    0

""", """\
    let failed: i32 = check()
    if failed != 0
        return failed
    if LIVE != 0
        return 4
    0
"""),
    "compound": (VEC3 + """\
struct Body
    at: Vec3

fn push(b: @&Body, by: @Vec3)
    b.at += *by

fn shift(v:& Vec3)
    v -= v3(1.0, 1.0, 1.0)

""", """\
    var v: Vec3 = v3(1.0, 2.0, 3.0)
    v += v
    v *= 2.0
    v -= v3(1.0, 1.0, 1.0)
    if not is_at(@v, 3.0, 7.0, 11.0)
        return 1
    var b: Body = Body { at: v }
    push(@&b, @v)
    b.at *= 0.5
    if not is_at(@b.at, 3.0, 7.0, 11.0)
        return 2
    shift(v)
    if v.x != 2.0
        return 3
    0
"""),
    # `a op= b` evaluates a's place once, and drops the value it replaces.
    "compound_move_only": (BIG + """\
struct Held
    b: Big

fn lend(h: @&Held) -> @&Held
    CALLS += 1
    h

fn check() -> i32
    var a: Big = big(1)
    a += big(4)
    a *= a
    if a.n != 25 or LIVE != 1
        return 1
    var row: [2]Big = [big(1), big(2)]
    row[at(1)] += a
    if row[1].n != 27 or CALLS != 1 or LIVE != 3
        return 2
    row[at(0)] += row[1]
    if row[0].n != 28 or CALLS != 2 or LIVE != 3
        return 3
    var h: Held = Held { b: big(5) }
    lend(@&h).b *= a
    if h.b.n != 125 or CALLS != 3 or LIVE != 4
        return 4
    let p: @&Big = @&h.b
    *p += a
    if p.n != 150 or LIVE != 4
        return 5
    0

""", """\
    let failed: i32 = check()
    if failed != 0
        return failed
    if LIVE != 0
        return 6
    0
"""),
    # `m[k] += b` calls `index_mut` once, and `s.f += b` `deref_mut` once.
    "compound_through_traits": (BIG + """\
struct Shelf
    bigs: [2]Big

impl Index for Shelf
    fn index(self: @Shelf, key: i64) -> @Big
        CALLS += 100
        @self.bigs[key]

impl IndexMut for Shelf
    fn index_mut(self: @&Shelf, key: i64) -> @&Big
        CALLS += 1
        @&self.bigs[key]

struct Inner
    b: Big

struct Outer
    inner: Inner

impl Deref for Outer
    fn deref(self: @Outer) -> @Inner
        CALLS += 100
        @self.inner

impl DerefMut for Outer
    fn deref_mut(self: @&Outer) -> @&Inner
        CALLS += 1
        @&self.inner

fn check() -> i32
    let two: Big = big(2)
    var s: Shelf = Shelf { bigs: [big(1), big(10)] }
    s[1] += two
    if s.bigs[1].n != 12 or CALLS != 1 or LIVE != 3
        return 1
    var o: Outer = Outer { inner: Inner { b: big(7) } }
    o.b *= two
    if o.inner.b.n != 14 or CALLS != 2 or LIVE != 4
        return 2
    let sum: Big = s[1] + o.b
    if sum.n != 26 or CALLS != 202
        return 3
    0

""", """\
    let failed: i32 = check()
    if failed != 0
        return failed
    if LIVE != 0
        return 4
    0
"""),
    # The left operand is evaluated first.
    "order": (BIG + """\
var ORDER: i32 = 0

fn step(n: i64) -> Big
    ORDER = ORDER * 10 + (n as i32)
    big(n)

""", """\
    let r: Big = step(1) + step(2) * step(3)
    if r.n != 7
        return 1
    if ORDER != 123
        return 2
    0
"""),
    "in_a_match_arm": (VEC3 + """\
enum Move
    Stay
    By(Vec3)

fn moved(v: @Vec3, m: Move) -> Vec3
    match m
        Stay => *v
        By(d) => *v + d * 2.0

""", """\
    let v: Vec3 = v3(1.0, 1.0, 1.0)
    let w: Vec3 = moved(@v, Move.By(v))
    if not is_at(@w, 3.0, 3.0, 3.0)
        return 1
    let after = match Move.By(w)
        Stay => v
        By(d) => d * 2.0
    let x = after + v
    if x.x != 7.0
        return 2
    0
"""),
    # A temporary that owns memory is an operand: what it lends ends at the call,
    # and the result, which holds a pointer of its own, outlives it.
    "owning_buffer": ("""\
import ritzlib.gvec

struct Digits
    ds: Vec<i64>

fn digits(n: i64) -> Digits
    var ds: Vec<i64> = vec_new()
    ds.push(n)
    ds.push(n + 1)
    Digits { ds: ds }

fn zipped(a: @Digits, b: @Digits, times: bool) -> Digits
    var ds: Vec<i64> = vec_new()
    for i in 0..a.ds.len()
        ds.push(if times then a.ds[i] * b.ds[i] else a.ds[i] + b.ds[i])
    Digits { ds: ds }

impl Add for Digits
    fn add(self: @Digits, other: @Digits) -> Digits
        zipped(self, other, false)

impl Mul for Digits
    fn mul(self: @Digits, other: @Digits) -> Digits
        zipped(self, other, true)

""", """\
    let a: Digits = digits(1)
    let b: Digits = digits(2)
    let c: Digits = digits(3)
    var sum: Digits = a + b * c
    if sum.ds[0] != 7 or sum.ds[1] != 14
        return 1
    sum += digits(10) * digits(1)
    sum *= sum + a
    if sum.ds[0] != 17 * 18 or sum.ds[1] != 36 * 38
        return 2
    0
"""),
    # What a `for` binds is an operand, whatever it walks (§6.3).
    "for_binding": ("""\
import ritzlib.gvec

struct Step
    by: Meters

struct Meters
    n: i64

impl Sub for Meters
    fn sub(self: @Meters, other: @Meters) -> Meters
        Meters { n: self.n - other.n }

fn over_vec(steps: @Vec<Step>, less: Meters) -> i64
    var total: i64 = 0
    for step in steps
        total += (step.by - less).n
    total

fn over_span(all: [Meters], less: Meters) -> i64
    var total: i64 = 0
    for m in all
        total += (m - less).n
    total

fn over_any<T>(all: @Vec<T>, less: T) -> i64
    var total: i64 = 0
    for m in all
        total += (m - less).n
    total

""", """\
    let less: Meters = Meters { n: 1 }
    let array: [2]Meters = [Meters { n: 5 }, Meters { n: 8 }]
    var steps: Vec<Step> = vec_new()
    var all: Vec<Meters> = vec_new()
    var total: i64 = 0
    for m in @array
        steps.push(Step { by: m })
        all.push(m)
        total += (m - less).n
    if total != 11
        return 1
    if over_vec(@steps, less) != 11
        return 2
    if over_span(@array, less) != 11
        return 3
    if over_any<Meters>(@all, less) != 11
        return 4
    0
"""),
    "in_a_placeholder": ("import ritzlib.io\n\n" + PAIR, """\
    let a: Pair<i32> = Pair<i32> { a: 1, b: 2 }
    print("{(a + a).b}\\n")
    0
"""),
    "in_an_async_fn": (MAT2 + """\
async fn nothing() -> i32
    0

async fn mapped(m: Mat2, v: Vec2) -> i32
    let moved = m * v
    let n: i32 = await nothing()
    var sum = moved + v
    sum += v
    sum.x as i32 + n

""", """\
    let m: Mat2 = Mat2 { a: 0.0, b: 2.0, c: 1.0, d: 0.0 }
    if await mapped(m, Vec2 { x: 3.0, y: 5.0 }) != 16
        return 1
    0
"""),
}

RUN_TABLE = [Row(f"struct_operators_run[{name}]", tuple(COMPILERS), Run(_program(prelude, body), 0))
             for name, (prelude, body) in sorted(RUNS.items())]


@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(RUN_TABLE),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(RUN_TABLE)])
def test_every_run(ritz1_bin, tmp_path, compiler, chunk):
    table_rows.assert_rows(compiler, table_rows.chunk(RUN_TABLE, compiler, chunk),
                           build=ritzlib_build(ritz1_bin),
                           compile=for_header.batch_compile(ritz1_bin), work=tmp_path)


PLAIN = "struct Plain\n    n: i32\n\n"
S = "struct S\n    x: i32\n    y: i64\n\n"
LOCAL = "    var s: S = S {}\n"
VECS = "    let v: Vec3 = v3(1.0, 2.0, 3.0)\n    let n: i32 = 2\n    let k: f32 = 2.0\n"

REFUSALS = {
    # Without the trait, as before, and the error says which one.
    "no_add": (PLAIN, "    let p: Plain = Plain { n: 1 }\n    let q = ^p + p\n    0\n",
               struct_operand("+", "Plain")),
    "no_neg": (PLAIN, "    let p: Plain = Plain { n: 1 }\n    let q = -^p\n    0\n",
               struct_operand("-", "Plain", unary=True)),
    # Whatever the operator, and whatever spells the operand.
    "plain_local": (S, LOCAL + "    let n: i64 = ^s + 1\n    0\n", struct_operand("+", "S")),
    "plain_on_the_right": (S, LOCAL + "    let n: i64 = 1 + ^s\n    0\n", struct_operand("+", "S")),
    "plain_both": (S, LOCAL + "    let n: i64 = ^s - s\n    0\n", struct_operand("-", "S")),
    "plain_shifted": (S, LOCAL + "    let n: i64 = ^s << 1\n    0\n", struct_operand("<<", "S")),
    "plain_ordered": (S, LOCAL + "    let b: bool = ^s < 1\n    0\n", struct_operand("<", "S")),
    "plain_negated": (S, LOCAL + "    let n: i64 = -^s\n    0\n", struct_operand("-", "S", unary=True)),
    "plain_complemented": (S, LOCAL + "    let n: i64 = ~^s\n    0\n", struct_operand("~", "S", unary=True)),
    "plain_element": (S, "    var a: [3]S = [S {}; 3]\n    let n: i64 = ^a[1] * 2\n    0\n",
                      struct_operand("*", "S")),
    "plain_param": (S + "fn g(s: S) -> i64\n    return ^s * 2\n\n", LOCAL + "    return g(s) as i32\n",
                    struct_operand("*", "S")),
    "plain_deref": (S + "fn f(q: *S) -> i64\n    return ^*(q + 1) + 1\n\n",
                    "    var a: [3]S = [S {}; 3]\n    return f(@a[0]) as i32\n", struct_operand("+", "S")),
    # An inherent `add` is no `impl Add`.
    "inherent_add": (PLAIN + "impl Plain\n    fn add(self: @Plain, o: @Plain) -> Plain\n        *o\n\n",
                     "    let p: Plain = Plain { n: 1 }\n    let q = ^p + p\n    0\n",
                     struct_operand("+", "Plain")),
    "divide": (VEC3, VECS + "    let q = ^v / k\n    0\n", struct_operand("/", "Vec3")),
    "wrapping": (VEC3, VECS + "    let q = ^v +% v\n    0\n", "`+%` wraps an integer, and `Vec3` isn't one"),
    "discarded": (VEC3, VECS + "    ^v + v\n    0\n",
                  "statement has no effect: the value of `v + v` is discarded"),
    # The left operand picks the impl.
    "number_on_the_left": (VEC3, VECS + "    let q = ^k * v\n    0\n", left_picks("Vec3", "k", "v")),
    "literal_on_the_left": (VEC3, VECS + "    let q = ^2.5 * v\n    0\n", left_picks("Vec3", "2.5", "v")),
    "number_plus_struct": (VEC3, VECS + "    let q = ^k + v\n    0\n",
                           takes_left("+", "Vec3")),
    "reference_on_the_left": (VEC3, VECS + "    let r: @Vec3 = @v\n    let q = ^r + v\n    0\n",
                              takes_left("+", "Vec3")),
    # Nothing converts.
    "add_a_number": (VEC3, VECS + "    let q = v + ^k\n    0\n", takes_right("+", "Vec3", "Vec3", "f32")),
    "mul_a_struct": (VEC3, VECS + "    let q = v * ^v\n    0\n", takes_right("*", "Vec3", "f32", "Vec3")),
    "add_a_reference": (VEC3, VECS + "    let r: @Vec3 = @v\n    let q = v + ^r\n    0\n",
                        takes_right("+", "Vec3", "Vec3", "@Vec3")),
    "compound_mismatch": (VEC3, "    var v: Vec3 = v3(1.0, 2.0, 3.0)\n    v += ^1\n    0\n",
                          takes_right("+", "Vec3", "Vec3", "i64")),
    # An `if` has no place to lend, on either side.
    "if_on_the_left": (VEC3, VECS + "    let q = (^if n == 2 then v else v) + v\n    0\n", ADDR_OF_VALUE),
    "if_on_the_right": (VEC3, VECS + "    let q = v + (^if n == 2 then v else v)\n    0\n", ADDR_OF_VALUE),
    "if_negated": (VEC3, VECS + "    let q = -(^if n == 2 then v else v)\n    0\n", ADDR_OF_VALUE),
    "in_an_instance": (PLAIN + "fn twice<T>(a: @T) -> T\n    ^*a + *a\n\n",
                       "    let p: Plain = Plain { n: 1 }\n    let q: Plain = twice(@p)\n    0\n",
                       struct_operand("+", "Plain")),
    # What an impl may say.
    "add_of_two_types": (
        PLAIN + "impl ^Add for Plain\n    fn add(self: @Plain, o: i32) -> Plain\n        Plain { n: self.n + o }\n\n",
        "    0\n", impl_shape("Add", "Plain")),
    "add_by_value": (
        PLAIN + "impl ^Add for Plain\n    fn add(self: Plain, o: Plain) -> Plain\n        self\n\n",
        "    0\n", impl_shape("Add", "Plain")),
    "neg_to_another_type": (
        PLAIN + "impl ^Neg for Plain\n    fn neg(self: @Plain) -> i32\n        self.n\n\n",
        "    0\n", impl_shape("Neg", "Plain")),
    "mul_of_a_struct_by_value": (
        PLAIN + "impl ^Mul for Plain\n    fn mul(self: @Plain, o: Plain) -> Plain\n        o\n\n",
        "    0\n", impl_shape("Mul", "Plain")),
    "misnamed_method": (
        PLAIN + "impl ^Sub for Plain\n    fn minus(self: @Plain, o: @Plain) -> Plain\n        *o\n\n",
        "    0\n", impl_shape("Sub", "Plain")),
    "generic_shape": (
        "struct Box2<T>\n    v: T\n\nimpl<T> ^Neg for Box2<T>\n    fn neg(self: @Box2<T>) -> T\n        self.v\n\n",
        "    0\n", impl_shape("Neg", "Box2<T>")),
    "reference_result": (
        PLAIN + "impl ^Mul for Plain\n    fn mul(self: @Plain, o: @Plain) -> @Plain\n        o\n\n",
        "    0\n", impl_result("Mul")),
    "view_result": (
        PLAIN + "impl ^Mul for Plain\n    fn mul(self: @Plain, n: i64) -> StrView\n        \"x\"\n\n",
        "    0\n", impl_result("Mul")),
    "view_holder_result": (
        "struct Name\n    text: StrView\n\n"
        "impl ^Neg for Name\n    fn neg(self: @Name) -> Name\n        *self\n\n",
        "    0\n", impl_result("Neg")),
    "option_result": (
        PLAIN + "impl ^Mul for Plain\n    fn mul(self: @Plain, n: i64) -> Option<Plain>\n        None\n\n",
        "    0\n", impl_result("Mul")),
    "impl_on_an_enum": (
        "enum Color\n    Red\n    Blue\n\n"
        "impl ^Add for Color\n    fn add(self: @Color, o: @Color) -> Color\n        *o\n\n",
        "    0\n", impl_on_other("Add", "Color")),
    "impl_on_a_built_in": (
        "struct String\n    n: i32\n\n"
        "impl ^Add for String\n    fn add(self: @String, o: @String) -> String\n        String { n: self.n + o.n }\n\n",
        "    0\n", impl_on_other("Add", "String")),
}


def _refusal_batches():
    """The rows by prelude. Rows that share one batch share their impls: a batch
    renames a method two rows define differently, and an `impl Add` whose `add` is
    renamed implements nothing."""
    batches = {}
    for name, (prelude, body, message) in sorted(REFUSALS.items()):
        rows = batches.setdefault(prelude.replace("^", ""), {})
        rows[f"struct_operator_refusals[{name}]"] = (_program(prelude, body), message)
    return list(batches.values())


@pytest.mark.parametrize("compiler", COMPILERS)
def test_every_refusal(ritz1_bin, tmp_path, compiler):
    for i, rows in enumerate(_refusal_batches()):
        assert_refusals(compiler, tmp_path / str(i), rows)
