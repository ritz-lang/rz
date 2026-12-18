"""`@v` of a `Vec<T1>` fits a `Span<T2>` / `[T2]` slot only when T1 is T2
(AGAST #6001; LANGUAGE_SPEC §13, LARB ruling R5).

The Span the emitter builds is `{ v.data, v.len }`, which would view the Vec's
buffer at T2's stride.  ritz1_bootstrap and ritz1 skipped the Span for any
other element and passed the Vec's address where the `%Span$T2` goes, exiting
0 on IR clang refused; ritz0 refused the argument and `let` forms in two
wordings and a `var` only in llvmlite's.  All three now refuse every slot a
Span is built in, at the Vec expression, in array_rules' words, and the same
programs with the element agreeing build and run: ritz1 built the Span from
`p: @Vec<T>` (or `@*p`) only for an argument, and handed clang the pointer in
a `let`, an assignment, a struct field or a return.
"""

import pytest

import test_table_rows as table_rows
from array_rules import VEC_ELEMENT_MISMATCH
from test_ritz1_for_header import batch_compile
from test_table_rows import ALL, Whole

pytestmark = pytest.mark.integration

# `{T}` is the Vec's element: `i32` refuses, `u8` runs.  Every form's `go()`
# views a three-element Vec as a `[u8]` and answers its length.
HEAD = """\
import ritzlib.gvec { Vec, vec_new }

struct H
    b: [u8]

struct W
    v: Vec<{T}>

impl W
    pub fn rec(self: @W, a: [u8]) -> i64
        a.len as i64

    pub fn stat(a: [u8]) -> i64
        a.len as i64

fn take(a: [u8]) -> i64
    a.len as i64

fn three() -> Vec<{T}>
    var v: Vec<{T}> = vec_new<{T}>()
    v.push(1)
    v.push(2)
    v.push(3)
    v
"""

# name -> the fns under test, `^` where the refusal lands.
FORMS = {
    "let": """\
fn go() -> i64
    let v: Vec<{T}> = three()
    let s: [u8] = ^@v
    s.len as i64
""",
    "let_addr_mut": """\
fn go() -> i64
    var v: Vec<{T}> = three()
    v.push(4)
    let s: [u8] = ^@&v
    (s.len - 1) as i64
""",
    "var": """\
fn go() -> i64
    let v: Vec<{T}> = three()
    var s: [u8] = ^@v
    s = s
    s.len as i64
""",
    "assign": """\
fn go() -> i64
    let v: Vec<{T}> = three()
    let w: Vec<u8> = vec_new<u8>()
    var s: [u8] = @w
    s = ^@v
    s.len as i64
""",
    "struct_literal": """\
fn go() -> i64
    let v: Vec<{T}> = three()
    let h = H { b: ^@v }
    h.b.len as i64
""",
    "argument": """\
fn go() -> i64
    let v: Vec<{T}> = three()
    take(^@v)
""",
    "method_argument": """\
fn go() -> i64
    let v: Vec<{T}> = three()
    let w = W { v: three() }
    w.rec(^@v)
""",
    "static_method_argument": """\
fn go() -> i64
    let v: Vec<{T}> = three()
    W.stat(^@v)
""",
    "field_argument": """\
fn go() -> i64
    let w = W { v: three() }
    take(^@w.v)
""",
    "call_temporary_argument": """\
fn go() -> i64
    take(^@three())
""",
    "ref_argument": """\
fn via(p: @Vec<{T}>) -> i64
    take(^p)

fn go() -> i64
    let v: Vec<{T}> = three()
    via(@v)
""",
    "deref_argument": """\
fn via(p: @Vec<{T}>) -> i64
    take(^@*p)

fn go() -> i64
    let v: Vec<{T}> = three()
    via(@v)
""",
    "ref_let": """\
fn via(p: @Vec<{T}>) -> i64
    let s: [u8] = ^p
    s.len as i64

fn go() -> i64
    let v: Vec<{T}> = three()
    via(@v)
""",
    "deref_let": """\
fn via(p: @Vec<{T}>) -> i64
    let s: [u8] = ^@*p
    s.len as i64

fn go() -> i64
    let v: Vec<{T}> = three()
    via(@v)
""",
    "ref_assign": """\
fn via(p: @Vec<{T}>) -> i64
    let w: Vec<u8> = vec_new<u8>()
    var s: [u8] = @w
    s = ^p
    s.len as i64

fn go() -> i64
    let v: Vec<{T}> = three()
    via(@v)
""",
    "ref_struct_literal": """\
fn via(p: @Vec<{T}>) -> i64
    let h = H { b: ^p }
    h.b.len as i64

fn go() -> i64
    let v: Vec<{T}> = three()
    via(@v)
""",
    "deref_tail": """\
fn view(p: @Vec<{T}>) -> [u8]
    ^@*p

fn go() -> i64
    let v: Vec<{T}> = three()
    view(@v).len as i64
""",
    "tail": """\
fn view(p: @Vec<{T}>) -> [u8]
    ^p

fn go() -> i64
    let v: Vec<{T}> = three()
    view(@v).len as i64
""",
    "return": """\
fn view(p: @Vec<{T}>) -> [u8]
    return ^p

fn go() -> i64
    let v: Vec<{T}> = three()
    view(@v).len as i64
""",
}


def _program(form: str, elem: str) -> str:
    text = HEAD + "\n" + FORMS[form] + "\npub fn main() -> i32\n    go() as i32\n"
    return text.replace("{T}", elem)


REFUSED = {f"{form}": (_program(form, "i32"), Whole(VEC_ELEMENT_MISMATCH)) for form in FORMS}
RUNS = {f"{form}_same_element": (_program(form, "u8").replace("^", ""), 3) for form in FORMS}


@pytest.mark.parametrize("compiler", ALL)
def test_other_element_refused_at_the_vec(ritz1_bin, tmp_path, compiler):
    table_rows.assert_refusals(compiler, tmp_path, REFUSED,
                               build=table_rows.ritzlib_build(ritz1_bin),
                               compile=batch_compile(ritz1_bin))


@pytest.mark.parametrize("compiler", ALL)
def test_same_element_runs(ritz1_bin, tmp_path, compiler):
    table_rows.assert_runs(compiler, tmp_path, RUNS,
                           build=table_rows.ritzlib_build(ritz1_bin),
                           compile=batch_compile(ritz1_bin))
