"""AGAST #2331, LARB R9: `*p` is a place, so `(*p)[i]` is element i, and means `p[i]`.

    fn f(p: *[3]i32) -> i32
        return (*p)[1]      # ritz0 "Cannot index type: [3 x i32]"

in every position: read, store, `+=`, `@`, `@&`, `.f`.  Writes through `@[N]T` are
§3.2's located error, as for `p[i]`.  It's also the only spelling one pointer level
further out, where `q[1]` is a raw buffer (`**`) or a located error (`@*`, #2440):

    fn f(q: @*[3]i32) -> i32
        return (*q)[1]      # ritz1 and selfhosted 0, SILENT

and the same over a Vec, `q: @*Vec<i32>` or `**Vec<i32>` (ritz0 failed at clang,
ritz1 and selfhosted read the wrong word).  One row per base kind and position:
each can go wrong on its own path.  `(*p)[i]` through one level of Vec, Span and
String is #2440's, in test_index_through_reference.py.

#3074: a `p:& *[3]T` borrow is a row kind here.  An array of pointers one level
out, `p: @*[3]*U`, recorded no U on ritz1: `*(*p)[i]` read a byte and `(*p)[i].f`
failed to emit.  A `**[N]*S` `let` local named none either (#3104).

#3103: on that borrow `p` reads as the caller's `*[3]T` (§13.4), so `p[i]` is
element i too, as on a `p: *[3]T` param.  ritz1 refused it: "a reference is one
value, not a buffer".

The cases are rows of one table (test_table_rows.py, AGAST #3889), not a
parametrised matrix.  Each row keeps the id its parametrised test had, less
`test_` and the compiler: `test_a_deref_index_is_element_i[pointer-read-ritz1]`
is `a_deref_index_is_element_i[pointer-read]` on ritz1.  `test_every_row`
checks a chunk of rows per compiler, linked with gvec's allocator as
`run_with` did, and names each row that fails.
"""

import pytest

import ref_rules
import test_ritz1_for_header as for_header
import test_table_rows as table_rows
from test_table_rows import ALL, Refused, Row, Run, Whole
from test_ritz1_struct_array_ptr_copy import not_a_struct
from zero_init import zero

pytestmark = pytest.mark.integration

# The parameter's type around `[3]T`, how main passes `a`, and whether a write
# reaches the array.  The `*`-out kinds hold `q: *[3]T = @a` and pass that.
KINDS = {
    "pointer": (": *", "@a", True),
    "reference": (": @", "@a", False),
    "mut_reference": (": @&", "@&a", True),
    "ptr_ptr": (": **", "@q", True),
    "ref_ptr": (": @*", "@q", True),
    "mut_ref_ptr": (": @&*", "@&q", True),
    # A `:& *[3]T` borrow param, given `q` bare: `p` is the caller's pointer.
    "borrow_ptr": (":& *", "q", True),
}

S = "struct S\n    x: i32\n    y: i32\n\n"

# Each position's body for `f`, what `f` returns, then what main returns of `a`.
# `a` is [10, 20, 30] (as `.y` for the struct rows); 20 back means the element.
POSITIONS = {
    "read": ("i32", "    return (*p)[1]\n", "f(ARG)"),
    "read_var": ("i32", "    return (*p)[i]\n", "f(ARG)"),
    "store": ("i32", "    (*p)[1] = 7\n    return 0\n", "f(ARG) + a[1] + 13"),
    "store_var": ("i32", "    (*p)[i] = 7\n    return 0\n", "f(ARG) + a[1] + 13"),
    "compound": ("i32", "    (*p)[1] += 7\n    return 0\n", "f(ARG) + a[1] - 7"),
    "address": ("i32", "    let e: *i32 = @(*p)[1]\n    return *e\n", "f(ARG)"),
    "mut_address": ("i32", "    let e: @&i32 = @&(*p)[1]\n    *e = 7\n    return 0\n", "f(ARG) + a[1] + 13"),
    "field": ("S", "    return (*p)[1].y\n", "f(ARG)"),
    "field_store": ("S", "    (*p)[1].y = 7\n    return 0\n", "f(ARG) + a[1].y + 13"),
    "field_address": ("S", "    let e: *i32 = @(*p)[1].y\n    return *e\n", "f(ARG)"),
}
WRITES = ("store", "store_var", "compound", "mut_address", "field_store")


def _program(kind: str, position: str) -> str:
    around, arg, _ = KINDS[kind]
    elem, body, ret = POSITIONS[position]
    if elem == "S":
        fill = "    var a: [3]S = [S {}; 3]\n    a[0].y = 10\n    a[1].y = 20\n    a[2].y = 30\n"
    else:
        fill = "    var a: [3]i32 = [10, 20, 30]\n"
    if arg.endswith("q"):
        fill += f"    var q: *[3]{elem} = @a\n"
    return (S + f"fn f(p{around}[3]{elem}, i: i32) -> i32\n{body}\n"
            + f"pub fn main() -> i32\n{fill}    return {ret.replace('ARG', arg + ', 1')}\n")


ROWS = [(k, p) for k in KINDS for p in POSITIONS if KINDS[k][2] or p not in WRITES]

# `p[i]`, no `*`, where `p` reads as a `*[3]T`: a plain pointer param (the
# control) and the `:& *[3]T` borrow.  One level further out `p[i]` is a raw buffer.
BARE_KINDS = ("pointer", "borrow_ptr")
BARE_ROWS = [(k, p) for k in BARE_KINDS for p in POSITIONS]


# §3.2: an `@[3]T` is read-only, at the place, whichever spelling reaches it.
# Said somewhere in the output, as before: no location is asked of it.
def _shared_write(position):
    want = ref_rules.BORROW_THROUGH_SHARED if position == "mut_address" else ref_rules.WRITE_THROUGH_SHARED
    return Refused(_program("reference", position), want, located=False)


# One level out over a Vec: `*q` is the Vec, `(*q).data` its buffer.
VEC_KINDS = {"ptr_ptr": ("**", "@p"), "ref_ptr": ("@*", "@p"), "mut_ref_ptr": ("@&*", "@&p")}
VEC_POSITIONS = {
    "read": ("    return (*q)[1]\n", "f(ARG)"),
    "store": ("    (*q)[1] = 7\n    return 0\n", "f(ARG) + *(v.data + 1) + 13"),
    "compound": ("    (*q)[1] += 7\n    return 0\n", "f(ARG) + *(v.data + 1) - 7"),
    "address": ("    let e: *i32 = @(*q)[1]\n    return *e\n", "f(ARG)"),
    # By hand: `(*q).data` is a `*i32`, so `+ 1` steps one i32 (ritz1 stepped a byte).
    "by_hand": ("    return *((*q).data + 1)\n", "f(ARG)"),
}


def _vec_program(kind: str, position: str) -> str:
    around, arg = VEC_KINDS[kind]
    body, ret = VEC_POSITIONS[position]
    return (f"import ritzlib.gvec\n\nfn f(q: {around}Vec<i32>) -> i32\n{body}\n"
            "pub fn main() -> i32\n    var v: Vec<i32> = vec_new<i32>()\n"
            "    v.push(10)\n    v.push(20)\n    v.push(30)\n    var p: *Vec<i32> = @v\n"
            f"    return {ret.replace('ARG', arg)}\n")


# An array of pointers one level out, `p: @*[3]*U`.  `(*p)[i]` is a `*U`, so
# `*(*p)[i]` and `(*p)[i].f` read at U's width.  U is an i64 and a struct whose
# i64 sits after a u8: element 1 holds (5 << 32) + 15, and the high and low words
# sum to 20, so a read at the array's or the pointer's width comes back wrong.
PTR_ELEM_KINDS = {"ptr_ptr": ("**", "@q"), "ref_ptr": ("@*", "@q"), "mut_ref_ptr": ("@&*", "@&q")}
W = "struct W\n    b: u8\n    v: i64\n\n"
SPLIT = "    return ((x >> 32) + (x & 4294967295)) as i32\n"
PTR_ELEM_POSITIONS = {
    "deref": ("i64", "    let x: i64 = *(*p)[i]\n" + SPLIT, "f(ARG)"),
    "field": ("W", "    let x: i64 = (*p)[i].v\n" + SPLIT, "f(ARG)"),
    "deref_store": ("i64", "    *(*p)[i] = 7\n    return 0\n", "f(ARG) + (b1 as i32) + 13"),
    "field_store": ("W", "    (*p)[i].v = 7\n    return 0\n", "f(ARG) + (b1.v as i32) + 13"),
}


def _ptr_elem_program(kind: str, position: str) -> str:
    around, arg = PTR_ELEM_KINDS[kind]
    elem, body, ret = PTR_ELEM_POSITIONS[position]
    if elem == "W":
        fill = "".join(f"    var b{k}: W\n    b{k}.b = 9\n    b{k}.v = {v}\n"
                       for k, v in enumerate((1, 21474836495, 3)))
    else:
        fill = "".join(f"    var b{k}: i64 = {v}\n" for k, v in enumerate((1, 21474836495, 3)))
    fill += f"    var a: [3]*{elem} = [@b0, @b1, @b2]\n    var q: *[3]*{elem} = @a\n"
    return (W + f"fn f(p: {around}[3]*{elem}, i: i32) -> i32\n{body}\n"
            + f"pub fn main() -> i32\n{fill}    return {ret.replace('ARG', arg + ', 1')}\n")


# `p[i]` on a `p:& *[3]*U` borrow (and a `*[3]*U` param, the control).
BARE_PTR_ELEM_KINDS = {"pointer": ": *", "borrow_ptr": ":& *"}


def _bare_ptr_elem_program(kind: str, position: str) -> str:
    arg = "@a" if kind == "pointer" else "q"
    return (_ptr_elem_program("ptr_ptr", position).replace("(*p)[", "p[")
            .replace("p: **[3]", f"p{BARE_PTR_ELEM_KINDS[kind]}[3]").replace("f(@q, 1)", f"f({arg}, 1)"))


# The same through an `@*[3]*U` or `@&*[3]*U` local, named through its type.
# And a `let r: **[3]*U`, which named no U on ritz1: "unhandled EXPR_MEMBER".
PTR_ELEM_LOCALS = [("@*", "@q"), ("@&*", "@&q"), ("**", "@q")]


def _ptr_elem_local(around: str, addr: str, body: str) -> str:
    fill = "".join(f"    var b{k}: W\n    b{k}.v = {v}\n" for k, v in enumerate((1, 21474836495, 3)))
    return (W + "pub fn main() -> i32\n" + fill
            + "    var a: [3]*W = [@b0, @b1, @b2]\n    var q: *[3]*W = @a\n"
            + f"    let r: {around}[3]*W = {addr}\n" + body)


# A store through the `**[3]*W` local reaches b1, not b0 or the slot.
PTR_ELEM_LOCAL_STORE = _ptr_elem_local("**", "@q", "    (*r)[1].v = 7\n    return (b1.v + b0.v + b2.v) as i32 + 9\n")


# `*q` is the array, not its first element: `(*q).v` is refused, on a param
# and on a local, whether the array holds W or `*W`.  ritz1 read element 0's v
# through an `@*[3]W` local, and naming `*W` above would have done it for `[3]*W`.
# The words name the array `*q` is: a `q:& *[3]T` borrow reads as its `*[3]T`.
def _array_field(where: str, elem: str) -> Refused:
    if where in ("param", "borrow"):
        # The `q:& *[3]T` borrow, bound as a `*[3]T` local, names no S either.
        around = "q: @*" if where == "param" else "q:& *"
        program = W + f"fn f({around}[3]{elem}) -> i64\n    return (*q).v\n\npub fn main() -> i32\n    return 0\n"
    else:
        # A `**[3]*W` local names W off its type_name, as `@*` does.
        around = "**" if where == "ptr_ptr_local" else "@*"
        program = (W + f"pub fn main() -> i32\n    var a: [3]{elem} = {zero(f'[3]{elem}')}\n    var q: *[3]{elem} = @a\n"
                   + f"    let r: {around}[3]{elem} = @q\n    return (*r).v as i32\n")
    array = f"[3]{elem}" if where == "borrow" else f"*[3]{elem}"
    return Refused(program, Whole(not_a_struct("this", array, "v")))


# ---- the rows: each id is its old test's, less `test_` and the compiler -------

# Rows that import gvec chunk apart from those that import nothing, as
# table_rows.chunks does every table's: a row whose imports
# differ from its batch's is compiled alone as well.
PLAIN = [
    *(Row(f"a_bare_index_is_element_i[{kind}-{position}]", ALL,
          Run(_program(kind, position).replace("(*p)[", "p["), 20)) for kind, position in BARE_ROWS),
    *(Row(f"a_deref_index_is_element_i[{kind}-{position}]", ALL, Run(_program(kind, position), 20))
      for kind, position in ROWS),
    *(Row(f"a_write_through_a_shared_array_is_refused[{position}]", ALL, _shared_write(position))
      for position in WRITES),
    *(Row(f"a_pointer_element_one_level_out_reads_at_its_width[{kind}-{position}]", ALL,
          Run(_ptr_elem_program(kind, position), 20))
      for kind in sorted(PTR_ELEM_KINDS) for position in sorted(PTR_ELEM_POSITIONS)),
    *(Row(f"a_bare_pointer_element_reads_at_its_width[{kind}-{position}]", ALL,
          Run(_bare_ptr_elem_program(kind, position), 20))
      for kind in sorted(BARE_PTR_ELEM_KINDS) for position in sorted(PTR_ELEM_POSITIONS)),
    *(Row(f"a_pointer_element_through_a_ref_ptr_local[{around}-{addr}]", ALL,
          Run(_ptr_elem_local(around, addr, "    let x: i64 = (*r)[1].v\n" + SPLIT), 20))
      for around, addr in PTR_ELEM_LOCALS),
    Row("a_pointer_element_store_through_a_ptr_ptr_local", ALL, Run(PTR_ELEM_LOCAL_STORE, 20)),
    *(Row(f"a_field_of_the_array_itself_is_refused[{where}-{elem}]", ALL, _array_field(where, elem))
      for where in ("param", "local", "borrow", "ptr_ptr_local") for elem in ("W", "*W")),
]
OVER_A_VEC = [Row(f"a_deref_index_one_level_out_over_a_vec[{kind}-{position}]", ALL,
                  Run(_vec_program(kind, position), 20))
              for kind in sorted(VEC_KINDS) for position in sorted(VEC_POSITIONS)]
TABLE = [*PLAIN, *OVER_A_VEC]


@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(TABLE),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(TABLE)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    table_rows.assert_rows(compiler, table_rows.chunk(TABLE, compiler, chunk),
                           build=for_header.batch_build(ritz1_bin),
                           compile=for_header.batch_compile(ritz1_bin), work=tmp_path)
