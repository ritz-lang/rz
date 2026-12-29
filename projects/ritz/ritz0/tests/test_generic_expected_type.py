"""AGAST #6657: a generic call's type args the arguments leave unbound come
from the expected type, on all three compilers.

LANGUAGE_SPEC section 4.4, after argument binding: where the call fills a
slot whose type is known without looking further (a `let x: T =`
annotation, a parameter of a non-generic or already-bound callee, a
`return` or tail, a struct field, a trailing child block's line), the
callee's return type is matched against that slot and binds what the
arguments did not.  A method chain passes its slot back to its receiver
only through methods that take `self` and return `Self<M>` at the impl's
own params.  The arguments win: the slot is read only for a T they leave
unbound, and a T they bind differently from the slot is #1982's error.
"""

import pytest

from test_generic_call_infer import _msg
from test_borrow_conflict_all_compilers import _refusal
from test_ritz1_for_iterable import compile_with, run_with  # noqa: F401  (fixtures)

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

pytestmark = pytest.mark.integration

# Iris's builder shape: a node generic over its message type, built by
# generic fns that bind M only through their return type.
FNS = """\
struct Node<M>
    tag: i32

impl<M> Node<M>
    fn gap(self: Node<M>, g: i32) -> Node<M>
        var n: Node<M> = self
        n.tag = n.tag + g
        n

    # A child adds its tags to its parent's: the sum shows every child ran.
    fn add_child(self: @&Node<M>, child: Node<M>)
        self.tag = self.tag + child.tag

    fn total(self: @Node<M>) -> i32
        self.tag

struct Pair<A, B>
    a: A
    b: B

struct Holder
    n: Node<u8>

struct Ptrs<T>
    prim: *u8
    node: *Node<u8>
    own: *T

struct Bare
    n: i32

struct Deep<T>
    prim: **u8
    node: **Node<u8>
    own: **T

fn nothing<T>() -> *T
    null

fn nowhere<T>() -> **T
    null

fn count_deep<T>(prim: **u8, node: **Node<u8>, own: **T) -> i32
    var n: i32 = 0
    if prim == null
        n = n + 1
    if node == null
        n = n + 1
    if own == null
        n = n + 1
    n

fn same<T>(a: T, b: T) -> T
    a

fn first<T>(p: *T) -> T
    *p

fn leaf<T>(p: **T) -> T
    **p

fn leaf_ref<T>(p: @**T) -> T
    ***p

fn count_null<T>(prim: *u8, node: *Node<u8>, own: *T) -> i32
    var n: i32 = 0
    if prim == null
        n = n + 1
    if node == null
        n = n + 1
    if own == null
        n = n + 1
    n

fn column<M>() -> Node<M>
    Node<M> { tag: 1 }

fn text<M>(s: i32) -> Node<M>
    Node<M> { tag: s }

fn zero<T>() -> T
    0 as T

fn wrap<A, B>(a: A) -> Pair<A, B>
    var p: Pair<A, B> = Pair<A, B> {}
    p.a = a
    p

fn take(n: Node<u8>) -> i32
    n.tag

"""
L = FNS.count("\n") + 2  # the first line of main's body


# name: (helper fns, main's body); each returns 0 when it ran as inferred.
RUNS = {
    "let_annotated": ("", "    let x: i32 = zero()\n    let n: Node<u8> = text(7)\n"
                          "    return x + n.tag - 7\n"),
    "param_slot": ("", "    return take(text(5)) - 5\n"),
    "return_slot": ("fn made() -> Node<u8>\n    return text(4)\n\n",
                    "    return made().tag - 4\n"),
    "tail_slot": ("fn made() -> Node<u8>\n    text(6)\n\n", "    return made().tag - 6\n"),
    "field_init": ("", "    let h: Holder = Holder { n: column() }\n    return h.n.tag - 1\n"),
    # Pointer slots: to a primitive, to a struct, to the written T.
    "ptr_params": ("", "    return count_null<i16>(nothing(), nothing(), nothing()) - 3\n"),
    "ptr_fields": ("", "    let h: Ptrs<i16> = Ptrs<i16> { prim: nothing(), node: nothing(), own: nothing() }\n"
                       "    return count_null<i16>(h.prim, h.node, h.own) - 3\n"),
    # A slot's pointee may itself be a pointer: `*T` at `**u8` is T = `*u8`.
    "deep_let": ("", "    let a: **u8 = nothing()\n    let b: **Node<u8> = nothing()\n"
                     "    let c: ***u8 = nothing()\n    let d: **u8 = nowhere()\n"
                     "    let e: ***Node<u8> = nowhere()\n"
                     "    if a == null and b == null and c == null and d == null and e == null\n"
                     "        return 0\n    return 1\n"),
    "deep_params": ("", "    return count_deep<i16>(nothing(), nothing(), nothing()) - 3\n"),
    "deep_fields": ("", "    let h: Deep<i16> = Deep<i16> { prim: nothing(), node: nothing(), own: nothing() }\n"
                        "    return count_deep<i16>(h.prim, h.node, h.own) - 3\n"),
    "deep_return_and_tail": ("fn ret_prim() -> **u8\n    return nothing()\n\n"
                             "fn tail_node() -> **Node<u8>\n    nothing()\n\n"
                             "fn tail_own<T>() -> **T\n    nothing()\n\n",
                             "    return count_deep<i16>(ret_prim(), tail_node(), tail_own<i16>()) - 3\n"),
    # An argument of type `**u8` binds a T, a `*T`'s and a `**T`'s.
    "deep_argument": ("", "    var v: u8 = 7\n    var p: *u8 = @&v\n    let pp: **u8 = @&p\n"
                          "    let q: **u8 = same(pp, pp)\n    let r: *u8 = first(pp)\n"
                          "    let s: u8 = leaf(pp)\n"
                          "    return (**q as i32) + (*r as i32) + (s as i32) - 21\n"),
    # The slot is deeper still, a `***T` return's included.
    "deeper_return": ("fn prim() -> ***u8\n    nothing()\n\nfn bare() -> ***Bare\n    nowhere()\n\n"
                      "fn own<T>() -> ***T\n    nothing()\n\n",
                      "    let p: ***u8 = null\n    let q: ***Bare = null\n"
                      "    let a: ***u8 = same(same(p, prim()), own<u8>())\n"
                      "    let b: ***Bare = same(q, bare())\n"
                      "    if a == null and b == null\n        return 0\n    return 1\n"),
    # `@pp`, `@p` and a field at its instance's args are pointers to pointers.
    "deep_places": ("", "    var v: u8 = 7\n    var p: *u8 = @&v\n    var pp: **u8 = @&p\n"
                        "    let d: Deep<u8> = Deep<u8> { prim: pp, node: nothing(), own: pp }\n"
                        "    let q: *u8 = first(d.own)\n    let r: *u8 = same(pp[0], *d.prim)\n"
                        "    return (leaf_ref(@pp) as i32) + (*q as i32) + (*r as i32) - 21\n"),
    "modifier_chain": ("", "    let c: Node<u8> = column().gap(1).gap(2)\n    return c.tag - 4\n"),
    "child_block": ("fn view() -> Node<u8>\n    column().gap(10)\n        text(2)\n"
                    "        column()\n            text(3)\n\n",
                    "    return view().total() - 17\n"),
    # The argument binds A; the slot binds only B.
    "partly_from_slot": ("", "    let a: i16 = 3\n    let p: Pair<i16, u8> = wrap(a)\n"
                             "    return (p.a as i32) - 3\n"),
    # Written type args win: the slot is never read.
    "explicit_args": ("", "    let n: Node<u8> = text<u8>(2)\n    return n.tag - 2\n"),
}

# A pointer to an array, `@&p` / `@p` with p a `*[N]E` (or `*[M][N]E`) local,
# param or field, binds a `**T`'s T to the array and a `*T`'s to the pointer;
# a `-> **T` / `-> *T` at an array T is read through, `(*f<[3]i32>(..))[1]`.
ARRAY_FNS = """\
struct Row
    p: *[3]i32

struct Plane
    p: *[2][3]i32

fn hop<T>(q: **T) -> **T
    q

fn put<T>(q: *T) -> *T
    q

fn hop2<A, B>(a: A, q: **B) -> **B
    q

"""
ROW = "    var xs: [3]i32 = [1, 20, 300]\n    var p: *[3]i32 = @&xs\n"
PLANE = "    var g: [2][3]i32 = [ [1, 2, 3], [4, 5, 6] ]\n    var p: *[2][3]i32 = @&g\n"
RUNS.update({
    "array_pointee_local": (ARRAY_FNS, ROW + "    let a: *[3]i32 = *hop(@&p)\n    let b: *[3]i32 = *hop(@p)\n"
                                            "    let c: *[3]i32 = *put(@&p)\n    let d: *[3]i32 = *put(@p)\n"
                                            "    return a[0] + b[1] + c[2] + d[2] - 621\n"),
    "array_pointee_param": (ARRAY_FNS + "fn row(p: *[3]i32) -> i32\n    let a: *[3]i32 = *hop(@p)\n"
                                        "    let b: *[3]i32 = *put(@p)\n    a[1] + b[2]\n\n",
                            ROW + "    return row(p) - 320\n"),
    "array_pointee_field": (ARRAY_FNS, ROW + "    var r: Row = Row { p: p }\n    let a: *[3]i32 = *hop(@&r.p)\n"
                                            "    let b: *[3]i32 = *put(@r.p)\n    return a[1] + b[0] - 21\n"),
    "array_pointee_plane": (ARRAY_FNS + "fn plane(p: *[2][3]i32) -> i32\n    let a: *[2][3]i32 = *hop(@p)\n"
                                        "    a[1][1]\n\n",
                            PLANE + "    let a: *[2][3]i32 = *hop(@&p)\n    var h: Plane = Plane { p: p }\n"
                                    "    let b: *[2][3]i32 = *hop(@&h.p)\n"
                                    "    let c: i32 = (*hop<[2][3]i32>(@&p))[1][0] + (*hop(@&p))[0][1]\n"
                                    "    return a[1][2] + plane(p) + b[0][2] + c - 20\n"),
    "array_result_index": (ARRAY_FNS, ROW + "    let a: i32 = (*hop<[3]i32>(@&p))[1] + (*put<[3]i32>(@&xs))[2]\n"
                                           "    return a + (*hop2<u8, [3]i32>(1, @&p))[0] - 321\n"),
})


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(RUNS))
def test_expected_type_binds_what_arguments_leave(run_with, compiler, name):  # noqa: F811
    helpers, body = RUNS[name]
    program = FNS + helpers + "pub fn main() -> i32\n" + body
    assert run_with(compiler, name, program) == 0


# name: (main's body, line:col of the call, message)
REFUSED = {
    # An untyped let is no slot: nothing binds T.
    "no_expected_type": ("    let x = zero()\n    return 0\n", f"{L}:13", _msg("T", "zero")),
    # A method chain through a method returning something else is no slot.
    "chain_breaks": ("    let t: i32 = column().total()\n    return t\n",
                     f"{L}:18", _msg("M", "column")),
    # The argument binds A to i32, the slot to i16.
    "argument_and_slot_disagree": ("    let a: i32 = 3\n    let p: Pair<i16, u8> = wrap(a)\n"
                                   "    return 0\n", f"{L + 1}:28", _msg("A", "wrap")),
    # `**u8` and `*u8` arguments for one T.
    "deep_arguments_disagree": ("    let p: *u8 = null\n    let pp: **u8 = null\n"
                                "    let q: **u8 = same(pp, p)\n    return 0\n",
                                f"{L + 2}:19", _msg("T", "same")),
    # The argument binds A to `*u8`, the slot to `**u8`.
    "deep_argument_and_slot_disagree": (
        "    let a: *u8 = null\n    let p: Pair<**u8, u8> = wrap(a)\n    return 0\n",
        f"{L + 1}:29", _msg("A", "wrap")),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(REFUSED))
def test_no_or_disagreeing_expected_type_is_refused(compile_with, compiler, name):  # noqa: F811
    body, where, message = REFUSED[name]
    program = FNS + "pub fn main() -> i32\n" + body
    comp, ll, _ = compile_with(compiler, name, program)
    assert comp.returncode == 1, comp.stdout + comp.stderr
    assert _refusal(comp, ll, program) == (where, message)
