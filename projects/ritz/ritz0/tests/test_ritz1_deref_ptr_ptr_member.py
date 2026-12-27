"""AGAST #2805: `(*(qq + i)).f` on a `**S` reads S's field f.

ritz1 refused `(*(qq + 1)).b` with `qq: **S` (annotated, or inferred from
`v.as_ptr()` / a `-> **S` fn since #2791) as an unlocated
"unhandled EXPR_MEMBER": emit_member_ptr had no receiver arm for a
parenthesised deref of `**S` pointer arithmetic, though ptr_levels_of /
deref_ptr_ptr_struct_name already name S for it.  ritz0 compiled it and is
the oracle.

Each program reads `.b` of the element at index 1 (b = 7), so it returns 7
only when the receiver resolved to the right `*S` and field.
"""

import pytest

import test_ritz1_for_header as for_header

compile_with = for_header.compile_with
run_with = for_header.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

PRELUDE = (
    for_header.GVEC
    + "struct S\n    a: i64\n    b: i32\n\n"
    + "fn ident(p: **S) -> **S\n    return p\n\n"
    + "fn via_param(pp: **S) -> i32\n    return (*(pp + 1)).b\n\n"
)

# How the `**S` holding [&s0, &s1] is reached; `{x}` is then read as `(*({x} + 1)).b`.
SHAPES = {
    "annotated": "    let qq: **S = w.as_ptr()\n",
    "inferred_vec": "    let qq = w.as_ptr()\n",
    "inferred_fn": "    let qq = ident(w.as_ptr())\n",
    "bare_call": "",
}


def _program(shape: str, read: str) -> str:
    return (
        PRELUDE
        + "pub fn main() -> i32\n"
        + "    var s0: S\n    s0.a = 1\n    s0.b = 3\n"
        + "    var s1: S\n    s1.a = 2\n    s1.b = 7\n"
        + "    var w: Vec<*S> = vec_new<*S>()\n"
        + "    w.push(@s0)\n    w.push(@s1)\n"
        + SHAPES[shape]
        + f"    return {read}\n"
    )


def _read(shape: str) -> str:
    x = "w.as_ptr()" if shape == "bare_call" else "qq"
    return f"(*({x} + 1)).b"


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_member_of_deref_ptr_ptr_arith(run_with, compiler, shape):
    assert run_with(compiler, shape, _program(shape, _read(shape))) == 7


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_annotation_survives_generic_type_arg(run_with, compiler):
    """`let p: *i32 = pick<*u8>(..)`: the `<*u8>` overwrote the annotation's
    pointee in the parser, so `p + 2` strode one byte, not four."""
    prog = (
        "fn pick<T>(a: *i32, b: T) -> *i32\n    return a\n\n"
        "pub fn main() -> i32\n"
        "    var a: [3]i32\n    a[0] = 1\n    a[1] = 2\n    a[2] = 7\n"
        "    let p: *i32 = pick<*u8>(@a[0], c\"x\")\n"
        "    return *(p + 2)\n"
    )
    assert run_with(compiler, "pointee", prog) == 7


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_member_of_deref_ptr_ptr_param(run_with, compiler):
    """A `**S` param, and `(*qq).b` (no arithmetic) on the same local: 7 + 3 * 10."""
    prog = _program("annotated", "via_param(qq) + (*qq).b * 10")
    assert run_with(compiler, "param", prog) == 37


# A field `r: @*U` / `@&*U` is a `**U` at runtime: `*h.r` is the pointer,
# `**h.r` its U.  ritz1 read `*h.r` as a byte and loaded through it.
REF_TO_PTR_FIELDS = {
    "shared_to_a_scalar": ("struct H\n    r: @*i32\n\n",
                           "    let h: H = H { r: @p }\n    return **h.r + 4\n"),
    "mutable_to_a_scalar": ("struct H\n    r: @&*i32\n\n",
                            "    var y: i32 = 7\n    let h: H = H { r: @&p }\n    *h.r = @&y\n    return *p\n"),
    # A byte beside another: a wider load than the pointee's shows.
    "shared_to_a_byte": ("struct H\n    r: @*u8\n\n",
                         "    let bs: [2]u8 = [7, 9]\n    let q: *u8 = @bs[0]\n    let h: H = H { r: @q }\n"
                         "    return (**h.r) as i32\n"),
    "shared_to_a_struct": ("struct H\n    r: @*S\n\n",
                           "    var s: S\n    s.b = 7\n    var q: *S = @&s\n    let h: H = H { r: @q }\n"
                           "    return (**h.r).b\n"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("shape", sorted(REF_TO_PTR_FIELDS))
def test_deref_of_a_reference_to_a_pointer_field(run_with, compiler, shape):
    holder, body = REF_TO_PTR_FIELDS[shape]
    prog = (PRELUDE + holder
            + "pub fn main() -> i32\n    var x: i32 = 3\n    var p: *i32 = @&x\n" + body)
    assert run_with(compiler, shape, prog) == 7
