#!/usr/bin/env python3
"""`==`/`!=` on a payload-less enum must compare tags and emit valid IR.

docs/STYLE.md:1131 documents this as THE idiom, in prose contrasting it with
`match`:

    match arms name the variant bare (`Ident =>`), while an equality test
    must qualify it (`token.kind == TokenKind.Ident`)

It has never worked. Two successive wrongs:

  main @ f336bae   accepted it and emitted

                       icmp eq %"enum.mod.TokenKind" %a, %b

                   `icmp` takes integers/pointers only, so this is invalid
                   IR. `make check-doc-examples` compiles to .ll and never
                   links, so the doc block passed; any real build died at
                   clang with "icmp requires integer operands" pointing at
                   generated IR.

  c5cc145 (#1321)  added `_reject_aggregate_compare` to stop `StrView ==
                   StrView` producing that same red herring. Enums are
                   struct-typed too, so the guard caught them as collateral
                   and turned the doc block into a hard build failure —
                   bootstrap/"Documentation examples compile" red on main.

The rejection was the right instinct aimed one notch too wide. An enum's
layout is `{ i8 tag, [pad], [payload] }`, so for an enum whose variants ALL
carry no payload the tag alone is the whole value and comparing it is exact.

A payload-carrying enum must STAY rejected: tag-only equality would make
`Some(1) == Some(2)` true, which is a wrong answer rather than a refusal.
"""

import subprocess
import sys

import pytest

import fast_link

from ritz0_inproc import run_ritz0
from test_table_rows import assert_refusals, assert_runs

pytestmark = pytest.mark.integration


def _compile(tmp_path, source):
    src = tmp_path / "unit.ritz"
    src.write_text(source)
    return run_ritz0(
        [str(src),
         "-o", str(tmp_path / "unit.ll"), "--no-runtime"],
    )


def _verify_ir(tmp_path):
    """Parse the emitted IR. This is what the .ll-only doc gate never did."""
    return subprocess.run(
        [sys.executable, "-c",
         "import sys; import llvmlite.binding as llvm; "
         "llvm.parse_assembly(open(sys.argv[1]).read())",
         str(tmp_path / "unit.ll")],
        capture_output=True, text=True)


# Verbatim shape of the docs/STYLE.md:1131 block that took bootstrap red.
FIELDLESS_ENUM_EQ = """\
enum TokenKind
    Ident
    Number


struct Token
    kind: TokenKind


fn handle_ident(t: Token) -> i32
    1

fn unexpected_token() -> i32
    -1


fn dispatch_chained(token: Token) -> i32
    if token.kind == TokenKind.Ident
        return handle_ident(token)
    else
        return unexpected_token()
"""


def test_fieldless_enum_equality_emits_valid_ir(tmp_path):
    result = _compile(tmp_path, FIELDLESS_ENUM_EQ)
    assert result.returncode == 0, (
        "the documented `token.kind == TokenKind.Ident` idiom was rejected:\n"
        + result.stderr
    )
    verify = _verify_ir(tmp_path)
    assert verify.returncode == 0, (
        "enum `==` emitted IR that does not parse — the f336bae `icmp` on a "
        f"struct operand is back:\n{verify.stderr}"
    )


FIELDLESS_ENUM_NE = """\
enum Colour
    Red
    Green
    Blue


fn differs(a: Colour, b: Colour) -> i32
    if a != b
        return 1
    return 0
"""


def test_fieldless_enum_inequality_emits_valid_ir(tmp_path):
    result = _compile(tmp_path, FIELDLESS_ENUM_NE)
    assert result.returncode == 0, f"enum `!=` rejected:\n{result.stderr}"
    verify = _verify_ir(tmp_path)
    assert verify.returncode == 0, f"invalid IR for enum `!=`: {verify.stderr}"


# The comparison must be a real tag test, not a constant. A guard that always
# answered "equal" would satisfy the two tests above.
DISCRIMINATING_EQ = """\
enum Colour
    Red
    Green
    Blue


fn main() -> i32
    let a: Colour = Colour.Red
    let b: Colour = Colour.Blue
    var score: i32 = 0
    if a == a
        score += 1
    if a == b
        score += 10
    if a != b
        score += 100
    return score
"""


def test_enum_equality_discriminates(tmp_path):
    """Red == Red, Red != Blue. Expect 1 + 100; 10 would mean always-equal."""
    src = tmp_path / "disc.ritz"
    src.write_text(DISCRIMINATING_EQ)
    compiled = run_ritz0([str(src), "-o", str(tmp_path / "disc.ll")])
    assert compiled.returncode == 0, compiled.stderr

    exe = tmp_path / "disc"
    # -nostdlib matches build.py: ritz0 emits its own `_start` and makes raw
    # syscalls, so linking against crt1.o would double-define the entry point.
    link = fast_link.clang(
        ["clang", str(tmp_path / "disc.ll"), "-o", str(exe), "-nostdlib"],
        capture_output=True, text=True)
    assert link.returncode == 0, (
        f"enum `==` produced IR clang rejects:\n{link.stderr}")

    run = subprocess.run([str(exe)], capture_output=True)
    assert run.returncode == 101, (
        f"expected 101 (1 self-equal + 100 differs), got {run.returncode}; "
        "10 would mean the comparison always reports equal"
    )


# A payload-carrying enum must stay rejected: comparing tags alone would make
# Some(1) == Some(2) true. Refusing is correct; answering wrongly is not.
PAYLOAD_ENUM_EQ = """\
enum Shape
    A(i64)
    B(i64)


fn same(x: Shape, y: Shape) -> i32
    if x == y
        return 1
    return 0
"""


def test_payload_enum_equality_is_rejected(tmp_path):
    result = _compile(tmp_path, PAYLOAD_ENUM_EQ)
    assert result.returncode != 0, (
        "`==` on a payload-carrying enum compiled — tag-only equality would "
        "report Some(1) == Some(2) as true.\nstdout:\n" + result.stdout
    )


STRVIEW_EQ = """\
fn main() -> i32
    let a: StrView = "x"
    let b: StrView = "y"
    if a == b
        return 1
    return 0
"""


def test_strview_equality_still_rejected(tmp_path):
    """The guard #1321 added must survive this narrowing."""
    result = _compile(tmp_path, STRVIEW_EQ)
    assert result.returncode != 0, (
        "`StrView == StrView` compiled again — narrowing the aggregate-compare "
        "guard to exempt enums must not exempt every struct."
    )
    assert "a.eq(b)" in (result.stdout + result.stderr), (
        "the StrView rejection lost its remediation hint"
    )


# ---- an operand that is `x?`, an `if`, an `unwrap()` or `*(x?)` -------------

_OPERANDS = """\
enum E
    A
    B
    C

enum F: u32
    X = 70000
    Y = 4464

enum Load
    Full(i32)
    Empty

fn f(k: i32) -> Result<E, i32>
    if k == 0
        return Err(1)
    Ok(if k == 1 then E.B else E.C)

fn o(k: i32) -> Option<E>
    match f(k)
        Ok(e) => Some(e)
        Err(n) => None

fn wide(k: i32) -> Result<F, i32>
    if k == 0
        return Err(1)
    Ok(if k == 1 then F.X else F.Y)

fn lent(x: @E, k: i32) -> Result<@E, i32>
    if k == 0
        return Err(1)
    Ok(x)

fn load(k: i32) -> Result<Load, i32>
    Ok(Load.Full(k))

fn held(k: i32) -> Result<Option<i32>, i32>
    Ok(Some(k))

fn text(k: i32) -> Result<StrView, i32>
    Ok("a")

async fn later(k: i32) -> Result<E, i32>
    f(k)

"""


def _tells(*lines, equal=True, future=False, decls="") -> tuple:
    """`g(k)` ends with `lines`, a compare true at k == 1 alone (or, not
    `equal`, false there alone), and gives its `?`'s Err at k == 0."""
    sig, call = ("async fn g", "(await g(k))") if future else ("fn g", "g(k)")
    return (_OPERANDS + decls + f"{sig}(k: i32) -> Result<bool, i32>\n    " + "\n    ".join(lines) + f"""

fn digit(k: i32) -> i32
    match {call}
        Ok(v) => if v then 1 else 2
        Err(e) => 3

fn main() -> i32
    digit(0) * 25 + digit(1) * 5 + digit(2)
""", 82 if equal else 86)


_V = "let v: E = f(k)?"
TRY_OPERANDS = {
    "try_eq": _tells("Ok(f(k)? == E.B)"),
    "try_ne": _tells("Ok(f(k)? != E.B)", equal=False),
    "eq_try": _tells("Ok(E.B == f(k)?)"),
    "ne_try": _tells("Ok(E.B != f(k)?)", equal=False),
    "both_eq": _tells("Ok(f(k)? == f(1)?)"),
    "both_ne": _tells("Ok(f(k)? != f(1)?)", equal=False),
    "if_try_eq": _tells("if f(k)? == E.B", "    return Ok(true)", "Ok(false)"),
    "if_try_ne": _tells("if f(k)? != E.B", "    return Ok(true)", "Ok(false)", equal=False),
    "option": _tells("let b: Option<bool> = same(k)", "if b.is_none()", "    return Err(1)", "Ok(b.unwrap())",
                     decls="fn same(k: i32) -> Option<bool>\n    Some(o(k)? == E.B)\n\n"),
    "wide_tag": _tells("Ok(wide(k)? == F.X)"),
    "a_local": _tells("let r = f(k)", "Ok(r? == E.B)"),
    "awaited": _tells("Ok((await later(k))? == E.B)", future=True),
    "both_around_an_await": _tells("Ok(f(1)? == (await later(k))?)", future=True),
    "an_if": _tells(_V, "Ok((if k < 9 then v else E.A) == E.B)"),
    "an_if_of_variants": _tells(_V, "Ok((if k == 1 then E.B else E.A) == v)"),
    "an_if_of_tries": _tells("Ok((if k < 9 then f(k)? else E.A) != E.B)", equal=False),
    "unwrapped": _tells(_V, "Ok(E.B == f(k).unwrap())"),
    "deref_of_try": _tells(_V, "Ok(*(lent(@v, k)?) == E.B)"),
    "deref_of_unwrap": _tells(_V, "Ok(*(lent(@v, k).unwrap()) == E.B)"),
    "deref_of_try_into_a_let": _tells(_V, "let w: E = *(lent(@v, k)?)", "Ok(w == E.B)"),
}

_PAYLOAD = (" — a variant carries a payload, so `==` would compare tags only; "
            "use `match` to test the variant")


def _refused(compare: str, said: str) -> tuple:
    return (_tells(f"Ok({compare})")[0], said)


TRY_REFUSED = {
    "payload_enum": _refused("^load(k)? == load(1)?", "'==' is not supported for struct type 'Load'" + _PAYLOAD),
    "an_if_of_payload_enums": _refused(
        "(^if k < 9 then load(k)? else load(1)?) == (if k < 9 then load(1)? else load(k)?)",
        "'==' is not supported for struct type 'Load'" + _PAYLOAD),
    "option": _refused("^held(k)? != held(1)?", "'!=' is not supported for struct type 'Option$i32'" + _PAYLOAD),
    "text": _refused("^text(k)? == text(1)?",
                     "'==' is not supported for struct type 'StrView' — use a.eq(b) from ritzlib.strview"),
}


# ---- an enum is no number, and equals only one of its own --------------------

def _in_fn(line: str) -> str:
    """`line` in a fn of an enum `e`, its references, and others' values."""
    return f"""\
enum E
    A
    B

enum W: i64
    X = 3
    Y = 9

enum Load
    Full(i32)
    Empty

struct H
    e: E

fn f(k: i32) -> Result<E, i32>
    Ok(E.B)

fn lent(e: @E) -> Result<@E, i32>
    Ok(e)

fn back(e: @E) -> @E
    e

fn g(e: E, w: W, l: Load, h: H, r: @E, m: @&E, q: *E, a: [2]E, rw: @W) -> Result<i32, i32>
    var n: i32 = 1
    var v: E = e
    let z = back(r)
    {line}
    Ok(0)

fn main() -> i32
    0
"""


def _no_number(op: str, line: str, enum: str = "E") -> tuple:
    return (_in_fn(line), f"`{op}` on enum `{enum}`: an enum is not an integer (convert it with `as`)")


def _unlike(left: str, right: str, line: str) -> tuple:
    return (_in_fn(line), f"cannot compare {left} with {right}")


ENUM_REFUSED = {
    **{f"number_{op}": _no_number(op, f"let b: bool = ^e {op} E.B") for op in ("<", "<=", ">", ">=")},
    **{f"number_{op}": _no_number(op, f"let b: i64 = ^e {op} 1")
       for op in ("+", "-", "*", "/", "%", "&", "|", "^", "<<", ">>")},   # the first `^` is the mark
    "number_neg": _no_number("-", "let b: i64 = -^e"),
    "number_inv": _no_number("~", "let b: i64 = ~^e"),
    "number_compound": _no_number("+", "^v += 1"),
    "number_on_the_right": _no_number("+", "let b: i64 = 1 + ^e"),
    "number_variants": _no_number("<", "let b: bool = ^E.A < E.B"),
    "number_repr": _no_number("<", "let b: bool = ^w < W.Y", "W"),
    "number_payload": _no_number("+", "let b: i64 = ^l + 1", "Load"),
    "number_field": _no_number("<", "let b: bool = ^h.e < E.B"),
    "number_element": _no_number("+", "let b: i64 = ^a[1] + 1"),
    "number_try": _no_number("<", "let b: bool = ^f(1)? < E.B"),
    "number_unwrap": _no_number("+", "let b: i64 = ^f(1).unwrap() + 1"),
    "number_deref": _no_number("<", "let b: bool = ^*q < E.B"),
    "number_if": _no_number("<", "let b: bool = (^if n == 1 then e else v) < E.B"),
    "number_beside_a_reference": _no_number("<", "let b: bool = r < ^E.B"),
    "unlike_ref": _unlike("@E", "E", "let b: bool = ^r == E.B"),
    "unlike_ref_ne": _unlike("@E", "E", "let b: bool = ^r != E.B"),
    "unlike_address": _unlike("@E", "E", "let b: bool = ^@e == E.B"),
    "unlike_mut_ref": _unlike("@&E", "E", "let b: bool = ^m == E.B"),
    "unlike_pointer": _unlike("*E", "E", "let b: bool = ^q == E.B"),
    "unlike_repr": _unlike("@W", "W", "let b: bool = ^rw == W.Y"),
    "unlike_payload_ref": _unlike("@Load", "Load", "let b: bool = ^@l == l"),
    "unlike_try": _unlike("@E", "E", "let b: bool = ^lent(r)? == E.B"),
    # ritz1 compared the address with the tag.
    "unlike_untyped_let": _unlike("@E", "E", "let b: bool = ^z == E.B"),
    "unlike_ref_on_the_right": _unlike("E", "@E", "let b: bool = ^E.B == r"),
    # ritz1 compared the tag with the number, or with the other enum's.
    "unlike_literal": _unlike("E", "i64", "let b: bool = ^e == 1"),
    "unlike_int": _unlike("E", "i32", "let b: bool = ^e != n"),
    "unlike_int_on_the_left": _unlike("i32", "E", "let b: bool = ^n == e"),
    "unlike_enum": _unlike("E", "W", "let b: bool = ^e == W.X"),
    "unlike_struct": _unlike("E", "H", "let b: bool = ^e == h"),
    "unlike_text": _unlike("E", "StrView", 'let b: bool = ^e == "B"'),
}

# What the checks allow.
ENUM_KEPT = {
    "cast": (_in_fn("let b: bool = (e as i32) < (E.B as i32)"), 0),
    "derefs": (_in_fn("let b: bool = *r == *q and *m == e and z == r"), 0),
}


def test_an_enum_is_compared_whatever_gives_it(tmp_path):
    for compiler in ("ritz0", "ritz1_bootstrap"):
        runs, refused = tmp_path / f"{compiler}_runs", tmp_path / f"{compiler}_refused"
        runs.mkdir()
        refused.mkdir()
        assert_runs(compiler, runs, TRY_OPERANDS | ENUM_KEPT)
        assert_refusals(compiler, refused, TRY_REFUSED | ENUM_REFUSED)
