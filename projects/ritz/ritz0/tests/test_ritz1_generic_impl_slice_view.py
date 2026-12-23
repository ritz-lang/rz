"""ritz1 lowers `v[lo..hi]` into a `[T]` slot inside a generic impl as a view.

THE DEFECT (AGAST #6319)

A Vec slice that lands in a Span slot (a return, an argument, a Span let) is
a view of the Vec, `Span$T { v.data + lo, hi - lo }` (LANGUAGE_SPEC §3.4,
AGAST #2877). ritz1's monomorphiser walked a generic's specialisation with no
return slot, so the tail of `fn all(self: @Holder<L>) -> [i32]` fell back to
`self.v.slice(lo, hi)`, the owned copy: a `%Vec$i32` returned as `%Span$i32`
(invalid IR) for Copy elements, and "cannot move out of a reference" in
Vec.slice for move-only ones. The same body in a non-generic impl was a view.

Into a plain fn's `[i32]` parameter the slice was already a view; that
case guards it. Each program writes through or counts the slice it got back, so a copy, or
anything that is not a view of the Vec, gives a different exit code.

Oracle: ritz0 builds and runs every program with the same exit code.
"""

import pytest

from test_ritz1_builtin_struct_shadow import _run_pkg

TAIL_RETURN_IS_A_VIEW = """
import ritzlib.gvec { Vec, vec_new }

struct Holder<L>
    tag: L
    v: Vec<i32>

impl<L> Holder<L>
    fn all(self: @Holder<L>) -> [i32]
        self.v[0..self.v.len]

pub fn main(args: Span<StrView>) -> i32
    var h: Holder<i32> = Holder { tag: 1, v: vec_new<i32>() }
    h.v.push(4)
    h.v.push(5)
    let s: [i32] = h.all()
    s[0] = 9
    h.v[0] + s.len as i32
"""

MOVE_ONLY_ELEMENTS = """
import ritzlib.gvec { Vec, vec_new }

struct Pic
    bytes: Vec<u8>

struct Album<L>
    tag: L
    pictures: Vec<Pic>

impl<L> Album<L>
    fn tail(self: @Album<L>) -> [Pic]
        if self.pictures.len() > 1
            return self.pictures[1..self.pictures.len()]
        self.pictures[0..self.pictures.len()]

pub fn main(args: Span<StrView>) -> i32
    var a: Album<u8> = Album { tag: 0, pictures: vec_new<Pic>() }
    var p: Vec<u8> = vec_new<u8>()
    p.push(1)
    a.pictures.push(Pic { bytes: vec_new<u8>() })
    a.pictures.push(Pic { bytes: p })
    let t: [Pic] = a.tail()
    (t.len + t[0].bytes.len() * 10) as i32
"""

INTO_A_SPAN_PARAM = """
import ritzlib.gvec { Vec, vec_new }

struct Holder<L>
    tag: L
    v: Vec<i32>

fn zero(xs: [i32])
    for i in 0..xs.len
        xs[i] = 0

impl<L> Holder<L>
    fn clear_head(self: @Holder<L>, n: i64)
        zero(self.v[0..n])

pub fn main(args: Span<StrView>) -> i32
    var h: Holder<i32> = Holder { tag: 1, v: vec_new<i32>() }
    h.v.push(4)
    h.v.push(5)
    h.v.push(6)
    h.clear_head(2)
    h.v[0] + h.v[1] + h.v[2]
"""

SOME_SLICE_INTO_OPTION_SPAN = """
import ritzlib.gvec { Vec, vec_new }

struct Holder<L>
    tag: L
    v: Vec<i32>

impl<L> Holder<L>
    fn head(self: @Holder<L>, n: i64) -> Option<[i32]>
        if n > self.v.len()
            return None
        Some(self.v[0..n])

pub fn main(args: Span<StrView>) -> i32
    var h: Holder<i32> = Holder { tag: 1, v: vec_new<i32>() }
    h.v.push(4)
    h.v.push(5)
    match h.head(1)
        Some(s) =>
            s[0] = 7
            h.v[0] + s.len as i32
        None => 99
"""

# `self.g`'s type, `Groups<D, A>` at Volume's own arguments, comes from the
# template: nothing else spells this instance of Volume, whose first argument
# is itself generic. The parameters swap places between the two structs.
TWO_PARAMETER_FIELD_RECEIVER = """
import ritzlib.gvec { Vec, vec_new }

struct Dev<T>
    t: T

struct Groups<A, D>
    a: A
    d: D

impl<A, D> Groups<A, D>
    fn first(self: @&Groups<A, D>, key: [u8]) -> i64
        key[0] = 9
        key.len

struct Volume<D, A>
    g: Groups<A, D>

impl<D, A> Volume<D, A>
    fn sum(self: @&Volume<D, A>) -> i64
        var from: Vec<u8> = vec_new<u8>()
        from.push(7)
        from.push(8)
        self.g.first(from[0..2]) + from[0] as i64

fn below<D, A>(v: @&Volume<D, A>) -> i64
    v.sum()

fn run<T>(t: T) -> i64
    var v: Volume<Dev<T>, i32> = Volume { g: Groups { a: 1, d: Dev { t: t } } }
    below(@&v)

pub fn main(args: Span<StrView>) -> i32
    run<i64>(3) as i32
"""

CASES = {
    "two_parameter_field_receiver": (TWO_PARAMETER_FIELD_RECEIVER, 11),
    "some_slice_into_option_span": (SOME_SLICE_INTO_OPTION_SPAN, 8),
    "into_a_span_param": (INTO_A_SPAN_PARAM, 6),
    "move_only_elements": (MOVE_ONLY_ELEMENTS, 11),
    "tail_return_is_a_view": (TAIL_RETURN_IS_A_VIEW, 11),
}


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(CASES))
def test_ritz0_oracle(tmp_path, name):
    """The reference answer. If this changes, the oracle moved, not ritz1."""
    program, want = CASES[name]
    assert _run_pkg("ritz0", tmp_path, name, program) == want


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(CASES))
def test_ritz1_generic_impl_slice_view(ritz1_bin, tmp_path, name):
    """ritz1 copied a Vec slice in a generic impl into its `[T]` slot."""
    program, want = CASES[name]
    assert _run_pkg("ritz1_bootstrap", tmp_path, name, program) == want
