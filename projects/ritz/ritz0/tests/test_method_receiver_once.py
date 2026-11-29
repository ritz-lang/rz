"""A method call evaluates its receiver exactly once (AGAST #2261).

`_emit_method_call` emitted a non-identifier receiver once to learn its type
and again to pass it, so `make(1).peek()` ran `make` twice and a chain doubled
at every link. Each program counts its side effects in `MADE`, and the exit
status is `MADE * 10 + DROPS`. Every route a receiver can take has a case:
each kind of `self`, generics, traits, the built-in methods that bypass
the impl table, places whose operands have side effects, and receivers inside
argument positions.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import fast_link
import test_ir

from const_eval import evaluate_array_sizes

from emitter_llvmlite import LLVMEmitter
from lexer import tokenize
from parser import Parser
from ritz0_inproc import run_ritz0


RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"
COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1_selfhosted"]

PRELUDE = """\
trait Drop
    fn drop(self: @&Self)

trait Speak
    fn say(self: @Self) -> i32

var MADE: i32 = 0
var DROPS: i32 = 0
var LAST: i32 = 0

struct T
    id: i32

impl Drop for T
    fn drop(self: @&T)
        DROPS = DROPS + 1
        LAST = self.id

impl T
    fn peek(self: @T) -> i32
        return self.id

    fn bump(self: @&T) -> i32
        self.id = self.id + 5
        return self.id

    fn burn(self: T) -> i32
        return self.id

    fn again(self: @T) -> T
        MADE = MADE + 1
        return T { id: self.id }

struct P
    x: i32

impl Speak for P
    fn say(self: @P) -> i32
        return self.x

impl P
    fn get(self: @P) -> i32
        return self.x

    fn val(self: P) -> i32
        return self.x

    fn bump(self: @&P) -> i32
        self.x = self.x + 1
        return self.x

    fn borrow_mut(self:& P) -> i32
        return self.x

    fn next(self: @P) -> P
        return P { x: self.x + 1 }

    fn other(self: @P, q: @P) -> i32
        return q.x

struct W
    p: P

struct G<X>
    v: X

impl<X> G<X>
    fn get(self: @G<X>) -> X
        return self.v

# Its own `abs`, so the float intrinsics have to let it through.
struct A
    v: i32

impl A
    fn abs(self: @A) -> i32
        return self.v

fn make(id: i32) -> T
    MADE = MADE + 1
    return T { id: id }

fn mp() -> P
    MADE = MADE + 1
    return P { x: 1 }

fn mw() -> W
    MADE = MADE + 1
    return W { p: P { x: 1 } }

fn mg() -> G<i32>
    MADE = MADE + 1
    return G<i32> { v: 1 }

fn ma() -> A
    MADE = MADE + 1
    return A { v: 1 }

fn mi() -> u32
    MADE = MADE + 1
    return 8

fn mf() -> f64
    MADE = MADE + 1
    return 1.5

fn idx() -> i64
    MADE = MADE + 1
    return 0

# A by-value array result, alone and as a field (AGAST #3234).
struct V
    a: [2]P

fn mka() -> [2]P
    MADE = MADE + 1
    return [P { x: 1 }, P { x: 2 }]

fn mv() -> V
    MADE = MADE + 1
    return V { a: [P { x: 1 }, P { x: 2 }] }

# The same of a Drop type: a temporary, dropped per element (AGAST #3258).
fn mkt() -> [2]T
    MADE = MADE + 1
    return [T { id: 1 }, T { id: 2 }]

# Large enough (520 bytes) to come back through an sret slot (AGAST #3181).
struct TB
    id: i32
    pad: [64]i32

impl Drop for TB
    fn drop(self: @&TB)
        DROPS = DROPS + 1

impl TB
    fn peek(self: @TB) -> i32
        return self.id

fn mkb() -> [2]TB
    MADE = MADE + 1
    return [TB { id: 1, pad: [0; 64] }, TB { id: 2, pad: [0; 64] }]

fn lk(a: @[2]T) -> i32
    return a[0].id

# The index 1, counted: MADE goes up by 10 per evaluation.
fn one() -> i64
    MADE = MADE + 10
    return 1

# Hand back what they were given, as a side effect in a place's root.
fn mq(p: *P) -> *P
    MADE = MADE + 1
    return p

fn pw(w: *W) -> *W
    MADE = MADE + 1
    return w

fn take(n: i32) -> i32
    return n

fn look(p: @P) -> i32
    return p.x

"""

# Only the span cases carry this, so a gap in it can't fail every program.
SPAN = """\
fn ms() -> Span<u8>
    MADE = MADE + 1
    return Span.empty()

"""

ARRAY = "var arr: [2]P = [P { x: 1 }, P { x: 2 }]\n    "
NESTED = "var arr: [2]W = [W { p: P { x: 1 } }, W { p: P { x: 2 } }]\n    "

# name -> (body of `g`, expected MADE, expected DROPS, {compiler: gap ticket})
CASES = {
    # The ticket's program, and each kind of `self` on a Drop type.
    # A `self: @&T` / `self:& T` method on a by-value result is a lost store,
    # refused since AGAST #2518 (test_call_temporary_place.py `mut_self_*`).
    "lent_self": ("make(1).peek()", 1, 1, {}),
    "value_self": ("make(1).burn()", 1, 1, {}),
    # The same on a type that copies.
    "copy_lent_self": ("mp().get()", 1, 0, {}),
    "copy_value_self": ("mp().val()", 1, 0, {}),
    "generic": ("mg().get()", 1, 0, {}),
    "trait_impl": ("mp().say()", 1, 0, {}),
    "grouped": ("(mp()).get()", 1, 0, {}),
    # A chain doubled at every link: 2, then 6 calls for two links.
    "chain": ("make(1).again().peek()", 2, 2, {}),
    "chain_long": ("make(1).again().again().again().peek()", 4, 4, {}),
    # A by-value struct a call returns names the next link's impl (#2295),
    # and the field read off the chain's end.
    "chain_copy": ("mp().next().next().next().get()", 1, 0, {}),
    "chain_copy_field": ("take(mp().next().next().x)", 1, 0, {}),
    # Built-ins that never reach the impl table.
    "bitops": ("mi().clz()", 1, 0, {}),
    "float": ("mf().abs()", 1, 0, {}),
    "user_abs_past_float": ("ma().abs()", 1, 0, {}),
    "span_len": ("ms().len()", 1, 0, {}),
    "span_ptr": ("ms().ptr()", 1, 0, {}),
    "span_is_empty": ("ms().is_empty()", 1, 0, {}),
    "span_slice": ("ms().slice(0, 0)", 1, 0, {}),
    # A place is emitted for its type and again for its address.
    "index_lent": (ARRAY + "arr[idx()].get()", 1, 0, {}),
    "index_mut": (ARRAY + "arr[idx()].bump()", 1, 0, {}),
    "index_value": (ARRAY + "arr[idx()].val()", 1, 0, {}),
    "index_then_field_lent": (NESTED + "arr[idx()].p.get()", 1, 0, {}),
    "index_then_field_value": (NESTED + "arr[idx()].p.val()", 1, 0, {}),
    # The same with the side effect at the root of the place.
    "index_of_call": ("var p = P { x: 1 }\n    mq(@p)[0].get()", 1, 0, {}),
    # AGAST #2526: `(*f()).p` names the struct `*f()` loads.
    "field_through_deref": ("var w = W { p: P { x: 1 } }\n    (*pw(@w)).p.get()", 1, 0, {}),
    # `a[lo..hi]` is a slice, not a place, and its range is not a value.
    # A call as the start is read for both the view's ptr and len: once
    # (AGAST #3126), and so through `.ptr()` and `.is_empty()`.
    "span_range_index": ("var s = ms()\n    s[idx()..0].len()", 2, 0, {}),
    "span_range_index_grouped": ("var s = ms()\n    s[(idx())..0].len()", 2, 0, {}),
    "span_range_index_ptr": ("var s = ms()\n    s[idx()..0].ptr()", 2, 0, {}),
    "span_range_index_is_empty": ("var s = ms()\n    s[idx()..0].is_empty()", 2, 0, {}),
    "span_range_end": ("var s = ms()\n    s[0..idx()].len()", 2, 0, {}),
    # A field of an rvalue isn't a place: the rvalue is spilled and the
    # field lent from the spill (AGAST #2294).
    "field_of_rvalue": ("mw().p.get()", 1, 0, {}),
    # So is an element of an array rvalue, alone or a field's (AGAST #3234):
    # it's read from a spill, the call made once and the index taken once.
    # A wrong element sets MADE to 50.
    "elem_of_rvalue_field": ("if mka()[1].x != 2\n        MADE = 50", 1, 0, {}),
    "elem_of_rvalue_lent": ("if mka()[1].get() != 2\n        MADE = 50", 1, 0, {}),
    "elem_of_rvalue_value": ("if mka()[1].val() != 2\n        MADE = 50", 1, 0, {}),
    "elem_of_rvalue_index_once": ("if mka()[one()].get() != 2\n        MADE = 50", 11, 0, {}),
    "elem_of_rvalue_field_array": ("if mv().a[1].get() != 2\n        MADE = 50", 1, 0, {}),
    "elem_of_rvalue_field_array_index_once": (
        "if mv().a[one()].get() != 2\n        MADE = 50", 11, 0, {}),
    # A `[N]T` result of a Drop T nobody takes drops each element, as a
    # statement and as the spill its element is read from (AGAST #3258).
    "array_rvalue_drops_each": ("mkt()", 1, 2, {}),
    "elem_of_rvalue_drops_each": ("if mkt()[1].peek() != 2\n        MADE = 50", 1, 2, {}),
    "array_rvalue_lent_drops_each": ("if lk(@mkt()) != 1\n        MADE = 50", 1, 2, {}),
    "array_rvalue_sret_drops_each": ("mkb()", 1, 2, {}),
    "elem_of_rvalue_sret_drops_each": ("if mkb()[1].peek() != 2\n        MADE = 50", 1, 2, {}),
    # So does one a `for` walks, after the loop, however it's left (AGAST
    # #3284). `x` is a copy of its element and drops nothing, as over a local.
    "array_rvalue_iterated": ("for x in mkt()\n        x.peek()", 1, 2, {}),
    "array_rvalue_iterated_break": (
        "for x in mkt()\n        if x.peek() == 1\n            break", 1, 2, {}),
    # And an array literal it walks, the same way (AGAST #3297). One of a
    # type with no drop drops nothing.
    "array_lit_iterated": (
        "for x in [T { id: 1 }, T { id: 2 }]\n        x.peek()", 0, 2, {}),
    "array_lit_iterated_break": (
        "for x in [T { id: 1 }, T { id: 2 }]\n        if x.peek() == 1\n            break", 0, 2, {}),
    "array_lit_iterated_no_drop": (
        "for x in [P { x: 1 }, P { x: 2 }]\n        x.get()", 0, 0, {}),
    # Inside an argument.
    "in_argument": ("take(mp().get())", 1, 0, {}),
    "in_a_borrowed_local": ("let t = mp().next()\n    look(@t)", 1, 0, {}),
    "in_a_method_argument_local": ("var s = P { x: 1 }\n    let t = mp().next()\n    s.other(@t)", 1, 0, {}),
    "in_condition": ("if mp().get() == 1\n        return 0", 1, 0, {}),
}

TEMPLATE = """\
fn g() -> i32
    {body}
    return 0

pub fn main() -> i32
    g()
    return MADE * 10 + DROPS
"""

# name -> (whole program after the prelude, expected exit status, gaps)
PROGRAMS = {
    # `make(1).bump()` and `t.again().bump()` wrote a temporary, and its drop
    # saw the write (AGAST #2262).  Both are refused since AGAST #2518: the
    # write is lost.  What a lent temporary's drop sees is
    # test_ownership_free_count.py's `lent_temp_mut_arg`.

    # The receiver is evaluated before the arguments, and each once.
    # A loop body is emitted once: each pass evaluates the receiver once.
    "in_a_loop": ("""\
fn g() -> i32
    var i = 0
    while i < 3
        make(1).peek()
        i = i + 1
    return 0

pub fn main() -> i32
    g()
    return MADE * 10 + DROPS
""", 33, {}),

    # One body, emitted per instantiation: what the first emission evaluated
    # doesn't carry over to the second.
    "generic_body_twice": ("""\
fn both<X>(x: X) -> i32
    return mp().get()

pub fn main() -> i32
    both<i32>(1)
    both<i64>(2)
    return MADE
""", 2, {}),

    # `mq(..)[i]` is a place (AGAST #2299): element 1 sits one P past what
    # the call returns, and a mutating method writes it there, not a copy.
    "index_of_call_writes_in_place": ("""\
pub fn main() -> i32
    var arr: [2]P = [P { x: 1 }, P { x: 2 }]
    mq(@arr[0])[1].bump()
    return MADE * 10 + arr[1].x
""", 13, {}),

    # So is `q[i]` with `q` a `*P` param, local or global (AGAST #3143): the
    # read sees element 1, and `bump` writes element 1 in place, not element
    # 0 or a copy.  2 * 100 + 3 * 10 + 1.
    "index_of_ptr_param": ("""\
fn f(q: *P) -> i32
    let r = q[1].get()
    q[1].bump()
    return r

pub fn main() -> i32
    var arr: [2]P = [P { x: 1 }, P { x: 2 }]
    let r = f(@arr[0])
    return r * 100 + arr[1].x * 10 + arr[0].x
""", 231, {}),
    "index_of_ptr_local": ("""\
pub fn main() -> i32
    var arr: [2]P = [P { x: 1 }, P { x: 2 }]
    let q: *P = @arr[0]
    let r = q[1].get()
    q[1].bump()
    return r * 100 + arr[1].x * 10 + arr[0].x
""", 231, {}),
    "index_of_ptr_global": ("""\
var GQ: *P = null

pub fn main() -> i32
    var arr: [2]P = [P { x: 1 }, P { x: 2 }]
    GQ = @arr[0]
    let r = GQ[1].get()
    GQ[1].bump()
    return r * 100 + arr[1].x * 10 + arr[0].x
""", 231, {}),

    # So is `a[i][j]` with `a: [N]*P`, a local or a global array: it is
    # `*(a[i] + j)` (#2377), so the reads see element 1 past what a[1] points
    # at, and `bump` writes it in place (AGAST #3199).  (2 + 2) * 50 + 3 * 10
    # + 1.
    "index_of_array_ptr_elem_local": ("""\
pub fn main() -> i32
    var arr: [2]P = [P { x: 1 }, P { x: 2 }]
    var a: [2]*P
    a[0] = null
    a[1] = @arr[0]
    let r = a[1][1].val() + a[1][1].get()
    a[1][1].bump()
    return r * 50 + arr[1].x * 10 + arr[0].x
""", 231, {}),
    "index_of_array_ptr_elem_global": ("""\
var GA: [2]*P

pub fn main() -> i32
    var arr: [2]P = [P { x: 1 }, P { x: 2 }]
    GA[1] = @arr[0]
    let r = GA[1][1].val() + GA[1][1].get()
    GA[1][1].bump()
    return r * 50 + arr[1].x * 10 + arr[0].x
""", 231, {}),

    # Span's built-in methods on a param, with no ritzlib.span: `{ ptr, len }`
    # struct operations, at u8 and at an 8-byte T (AGAST #3125).  slice(1, 3)
    # of `[1, 2, 3, 4]` is `[2, 3]`, so 2 * 10 + 2 + 0, after 100 * (0 + 1).
    "span_param_no_import": ("""\
fn c8(s: Span<u8>) -> i32
    return s.ptr() as i32 + s.is_empty() as i32

fn c64(s: Span<i64>) -> i64
    let t: Span<i64> = s.slice(1, 3)
    return *t.ptr() * 10 + t.len + s.is_empty() as i64

pub fn main() -> i32
    var a: [4]i64 = [1, 2, 3, 4]
    return c8(Span.empty()) * 100 + c64(@a) as i32
""", 122, {}),

    # A built-in slice's result is the receiver's own Span<T> where no slot
    # names it (AGAST #3161): chained, a slice of a slice, and through an
    # untyped let.  slice(1, 3) of `[1, 2, 3, 4]` is `[2, 3]` and slice(2, 3)
    # of all four `[3]`: (2 + 3 * 1) * 40, then 2 * 10 + 2.
    "span_slice_untyped": ("""\
fn c(s: Span<i64>) -> i64
    return s.slice(1, 3).len() + s.slice(0, 4).slice(2, 3).len() * 3

fn d(s: Span<i64>) -> i64
    let t = s.slice(1, 3)
    return *t.ptr() * 10 + t.len

pub fn main() -> i32
    var a: [4]i64 = [1, 2, 3, 4]
    return (c(@a) * 40 + d(@a)) as i32
""", 222, {}),

    # With ritzlib.span imported, its own `is_empty` and `slice` are called
    # (and the built-in `ptr`, which it doesn't define): 2 * 10, then 1 + 1.
    "span_param_ritzlib": ("""\
import ritzlib.span

fn c(s: Span<u8>) -> i32
    let t: Span<u8> = s.slice(1, 3)
    return t.len as i32 * 10 + s.is_empty() as i32 + (s.ptr() == null) as i32

pub fn main() -> i32
    var a: [4]u8 = [1, 2, 3, 4]
    return c(Span<u8> { ptr: @a[0], len: 4 }) + c(Span.empty())
""", 22, {}),

    # A module that declares its own Span and methods gets them, not the
    # built-ins: each counts, so 1 + 10, after 100 * (0 + 0).
    "span_own_methods": ("""\
struct Span<T>
    ptr: *T
    len: i64

impl<T> Span<T>
    fn is_empty(self: *Span<T>) -> bool
        MADE = MADE + 1
        return false

    fn ptr(self: *Span<T>) -> *T
        MADE = MADE + 10
        return self.ptr

fn c(s: Span<u8>) -> i32
    return s.is_empty() as i32 + (s.ptr() == null) as i32

pub fn main() -> i32
    var a: [2]u8 = [1, 2]
    return c(Span<u8> { ptr: @a[0], len: 0 }) * 100 + MADE
""", 11, {}),

    # A field lent from a spilled rvalue (AGAST #2294): the rvalue still drops
    # once, whether the field is what drops or the root is. 100 * MADE +
    # 10 * DROPS + LAST.
    "field_of_rvalue_drops": ("""\
struct H
    t: T

fn mh() -> H
    MADE = MADE + 1
    return H { t: T { id: 3 } }

pub fn main() -> i32
    let r = mh().t.peek()
    return MADE * 100 + DROPS * 10 + LAST
""", 113, {}),
    "field_of_rvalue_root_drops": ("""\
struct D
    p: P

impl Drop for D
    fn drop(self: @&D)
        DROPS = DROPS + 1
        LAST = 7

fn md() -> D
    MADE = MADE + 1
    return D { p: P { x: 1 } }

pub fn main() -> i32
    let r = md().p.get()
    return MADE * 100 + DROPS * 10 + LAST
""", 117, {}),
    # Through a pointer the root returns, the field is a place: the store lands.
    "field_through_returned_pointer": ("""\
pub fn main() -> i32
    var w = W { p: P { x: 4 } }
    pw(@w).p.bump()
    return MADE * 10 + w.p.x
""", 15, {}),

    # A pointer field of an rvalue points at a place: `@&self` writes there.
    "field_pointer_of_rvalue_mut": ("""\
struct WP
    pp: *P

fn mwp(p: *P) -> WP
    MADE = MADE + 1
    return WP { pp: p }

pub fn main() -> i32
    var held = P { x: 4 }
    mwp(@held).pp.bump()
    return MADE * 10 + held.x
""", 15, {}),

    # The value the method returns is the receiver's, not another evaluation's.
    "reads_the_value_it_evaluated": ("""\
fn counted() -> P
    MADE = MADE + 1
    return P { x: MADE }

pub fn main() -> i32
    return counted().get() * 10 + MADE
""", 11, {}),
}


def _params(table):
    out = []
    for name in sorted(table):
        gaps = table[name][-1]
        for compiler in COMPILERS:
            marks = []
            if compiler in gaps:
                marks.append(pytest.mark.xfail(
                    strict=True,
                    reason=f"AGAST #{gaps[compiler]}: {compiler} can't run this "
                           f"program correctly yet"))
            out.append(pytest.param(compiler, name, marks=marks,
                                    id=f"{compiler}-{name}"))
    return out


def _run(request, tmp_path, compiler, program):
    src = tmp_path / "main.ritz"
    # An `import` stays at the top of the module, ahead of the prelude.
    lines = program.split("\n")
    imports = "".join(ln + "\n" for ln in lines if ln.startswith("import "))
    rest = "\n".join(ln for ln in lines if not ln.startswith("import "))
    src.write_text(imports + PRELUDE + rest)
    ll = tmp_path / "main.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        comp = run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    else:
        request.getfixturevalue("ritz1_bin")
        comp = subprocess.run([str(RITZ1_BUILD / compiler), str(src), "-o", str(ll)],
                              cwd=tmp_path, env=env, capture_output=True, text=True,
                              timeout=300)
    assert comp.returncode == 0 and ll.exists(), (
        f"{compiler} failed to compile:\n{comp.stdout[-2000:]}\n{comp.stderr[-2000:]}")
    exe = tmp_path / "main"
    link_cmd = ["clang", str(ll), "-o", str(exe), "-nostdlib"]
    if compiler != "ritz0":
        link_cmd.insert(2, str(RITZ_START))
    link = fast_link.clang(link_cmd, cwd=tmp_path, capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler}: link failed:\n{link.stderr[-2000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


@pytest.mark.integration
@pytest.mark.parametrize("compiler,name", _params(CASES))
def test_receiver_evaluated_once(request, tmp_path, compiler, name):
    body, made, drops, _ = CASES[name]
    prefix = SPAN if name.startswith("span_") else ""
    rc = _run(request, tmp_path, compiler, prefix + TEMPLATE.format(body=body))
    assert rc == made * 10 + drops, (
        f"{compiler} {name}: exit {rc}, expected MADE={made} DROPS={drops}")


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["ritz1_bootstrap", "ritz1_selfhosted"])
def test_array_temporary_spilled_once(request, tmp_path, compiler):
    """ritz1's `mkt()[1].peek()` reads the element from the slot its drop is
    queued on, as a struct temporary's receiver is (AGAST #3258): one
    `[2 x %T]` in `g`, not a second copy to read from."""
    body = "if mkt()[1].peek() != 2\n        MADE = 50"
    assert _run(request, tmp_path, compiler, TEMPLATE.format(body=body)) == 12
    ir = (tmp_path / "main.ll").read_text()
    g = test_ir.define_text(ir, "g")
    assert len(re.findall(r"= alloca \[2 x %T\]", g)) == 1, g


@pytest.mark.integration
@pytest.mark.parametrize("compiler,name", _params(PROGRAMS))
def test_receiver_program(request, tmp_path, compiler, name):
    program, expected, _ = PROGRAMS[name]
    rc = _run(request, tmp_path, compiler, program)
    assert rc == expected, f"{compiler} {name}: exit {rc}, expected {expected}"
    if name == "span_param_ritzlib":
        # Its `is_empty` and `slice` mean what the built-ins do, so the exit
        # status can't tell them apart: the calls in the IR can.
        ir = (tmp_path / "main.ll").read_text()
        # #4445 moved these into `impl<T> Span<T>`, so the specialised
        # methods are `Span$u8_is_empty` / `Span$u8_slice`.
        for fn in ("Span$u8_is_empty", "Span$u8_slice"):
            assert re.search(rf'call [^\n]*@"?{re.escape(fn)}"?\(', ir), (
                f"{compiler}: ritzlib.span's {fn} isn't called")


def test_nothing_outlives_the_call():
    """What a call evaluated is keyed by id(expr), and a node built during
    desugaring can be freed and its id reused: a stale entry would hand a later
    expression another's value, in a block that may not even dominate it."""
    source = """\
struct P
    x: i32

impl P
    fn get(self: @P) -> i32
        return self.x

fn mp() -> P
    return P { x: 1 }

pub fn main() -> i32
    var arr: [1]P = [P { x: 1 }]
    return mp().get() + arr[0].get()
"""
    module = Parser(tokenize(source)).parse_module()
    assert evaluate_array_sizes(module) == []  # as ritz0.py does before emitting
    emitter = LLVMEmitter()
    emitter.emit_module(module)
    assert emitter._evaluated_once == {}
