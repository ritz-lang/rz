"""AGAST #2525: a whole struct `*(q + 1)`, `q: *S`, where a number goes.

    struct S
        x: i32
        y: i64
    fn f(q: *S) -> i64
        return *(q + 1) + 1         # also `*(q + 1) as i64`, `return *(q + 1)`

ritz1 wrote the `%S` load where an i64 goes and clang refused the .ll, unlocated.
ritz0 refused the cast, the `return`, `==` and the annotated `let` located, but an
arithmetic or ordering operator (`+`, `-`, `<`, ...) on any struct crashed in
llvmlite ("Operands must be the same type"), unlocated.  The rule: a type error,
located at the expression, on all three compilers.

ritz1 refuses it in each integer position, with ritz0's message there: the cast
and `return` (#3008's refusals, which now name a deref's struct), an operator
(ritz0's new one), and an annotated `let` (#2993's, one message for a `[N]S`
element and a deref).  Not at the deref itself: `match *p`, `(*p).m()` and a
struct-valued arm or tail are legal and aren't copies into a struct slot.  The
copies (`let s: S = *(q + 1)`, `g(*(q + 1))`, `return *(q + 1)` from `-> S`, a
field read) stay legal.
"""

import re
from pathlib import Path

import pytest

from test_borrow_param_ref_field import _compile, _run

# Each test's rows share one compile per compiler (batching.py, AGAST #2806).
pytestmark = pytest.mark.batched

RITZ_ROOT = Path(__file__).resolve().parents[2]
SELFHOSTED_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1_selfhosted"
COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1_selfhosted"]
RITZ1S = ["ritz1_bootstrap", "ritz1_selfhosted"]
# What each position says, on every compiler that refuses it with a message of
# its own (ritz0, and ritz1 since #2525).  `compared` is #2510's.
MESSAGES = {
    "added": "`+` on struct `S`: a struct is not an integer",
    "added_on_the_right": "`+` on struct `S`: a struct is not an integer",
    "subtracted": "`-` on struct `S`: a struct is not an integer",
    "ordered": "`<` on struct `S`: a struct is not an integer",
    "cast": "cannot cast struct `S` to `i64`: a struct is not an integer",
    "plain": "cannot cast struct `S` to `i64`: a struct is not an integer",
    "returned": "the fn returns `i64`, but this is struct `S`: a struct is not an integer",
    "compared": "'==' is not supported for struct type",
    # AGAST #4653: a `let` is judged on Sema now, in ritz0's words.
    "let_integer": "`n` is declared `i64` but its initialiser has type `",
}
LOCATED = re.compile(r"main\.ritz:\d+:\d+:")


@pytest.fixture
def compile_with(ritz1_bin, tmp_path):
    """_compile, by name.  The gate builds ritz1_selfhosted before pytest."""
    bins = {"ritz1_bootstrap": ritz1_bin, "ritz1_selfhosted": SELFHOSTED_BIN}

    def go(compiler, name, program):
        if compiler == "ritz0":
            return _compile("ritz0", None, tmp_path, name, program)
        return _compile("ritz1_bootstrap", bins[compiler], tmp_path, name, program)
    return go


@pytest.fixture
def run_with(ritz1_bin, tmp_path):
    """_run, by name."""
    bins = {"ritz1_bootstrap": ritz1_bin, "ritz1_selfhosted": SELFHOSTED_BIN}

    def go(compiler, name, program):
        if compiler == "ritz0":
            return _run("ritz0", None, tmp_path, name, program)
        return _run("ritz1_bootstrap", bins[compiler], tmp_path, name, program)
    return go


_S = "struct S\n    x: i32\n    y: i64\n\n"
# q points at a[0], so *(q + 1) is a[1]: x = 5, y = 6.
_MAIN = ("\n\npub fn main() -> i32\n    var a: [3]S\n    a[1].x = 5\n    a[1].y = 6\n"
         "    return f(@a[0]) as i32\n")


def _f(body: str) -> str:
    return _S + "fn f(q: *S) -> i64\n" + body + _MAIN


# The ticket's three, then the other integer positions.  `plain` is `*q` itself.
WHOLE_STRUCT_DEREF = {
    "added": _f("    return *(q + 1) + 1"),
    "cast": _f("    return *(q + 1) as i64"),
    "returned": _f("    return *(q + 1)"),
    "added_on_the_right": _f("    return 1 + *(q + 1)"),
    "subtracted": _f("    let n: i64 = *(q + 1) - 1\n    return n"),
    "ordered": _f("    if *(q + 1) < 5\n        return 1\n    return 0"),
    "compared": _f("    if *(q + 1) == 5\n        return 1\n    return 0"),
    "let_integer": _f("    let n: i64 = *(q + 1)\n    return n"),
    "plain": _f("    return *q as i64"),
}


# ritz0's message varies with the position ("cannot cast struct", "the fn returns",
# "'==' is not supported"); each is located, and none is a crash.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(WHOLE_STRUCT_DEREF))
def test_a_whole_struct_deref_is_not_a_number(compile_with, name, compiler):
    comp, _, _ = compile_with(compiler, name, WHOLE_STRUCT_DEREF[name])
    assert comp.returncode != 0
    assert LOCATED.search(comp.stderr + comp.stdout), comp.stderr[-2000:]
    assert "Traceback" not in comp.stderr
    assert "Operands must be the same type" not in comp.stderr
    if name in MESSAGES:
        assert MESSAGES[name] in comp.stderr
    elif compiler != "ritz0":
        assert "a whole struct is not a value here in ritz1" in comp.stderr


# ritz0's arithmetic refusal is any struct's, not only a deref's: a local and a
# `[N]S` element crashed the same way.
STRUCT_ARITHMETIC = {
    "local": _S + "pub fn main() -> i32\n    var s: S\n    let n: i64 = s + 1\n    return n as i32\n",
    "element": _S + "pub fn main() -> i32\n    var a: [3]S\n    let n: i64 = a[1] * 2\n    return n as i32\n",
    "deref": _f("    return *(q + 1) + 1"),
}


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(STRUCT_ARITHMETIC))
def test_ritz0_refuses_arithmetic_on_a_struct(compile_with, name):
    comp, _, _ = compile_with("ritz0", name, STRUCT_ARITHMETIC[name])
    assert comp.returncode != 0
    assert "a struct is not an integer" in comp.stderr
    line = 6 if name == "deref" else 7
    assert re.search(rf"main\.ritz:{line}:\d+:", comp.stderr), comp.stderr[-2000:]


# What stays legal: each a copy into a struct slot, or a field read.  All return 6,
# a[1].y.
STRUCT_DEREF_COPIES = {
    "let_annotated": _f("    let s: S = *(q + 1)\n    return s.y"),
    "let_inferred": _f("    let s = *(q + 1)\n    return s.y"),
    "argument": _S + "fn g(s: S) -> i64\n    return s.y\n\nfn f(q: *S) -> i64\n    return g(*(q + 1))" + _MAIN,
    "returned_as_struct": _S + "fn h(q: *S) -> S\n    return *(q + 1)\n\nfn f(q: *S) -> i64\n    let s = h(q)\n"
    + "    return s.y" + _MAIN,
    "field": _f("    return (*(q + 1)).y"),
    "stored": _f("    var s: S\n    s = *(q + 1)\n    return s.y"),
    "stored_through": _f("    *q = *(q + 1)\n    return q[0].y"),
    "if_arm": _f("    let s: S = if q[1].x == 5 then *(q + 1) else *q\n    return s.y"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(STRUCT_DEREF_COPIES))
def test_a_whole_struct_deref_copies(run_with, name, compiler):
    assert run_with(compiler, name, STRUCT_DEREF_COPIES[name]) == 6


# AGAST #3198: a struct local, param or call result is no integer either.  With
# `let n: i32 = l` (or `= mk()`, `= l.dup()`) ritz1 loaded the `%S` into the i32
# and clang refused the IR, unlocated; `let n: i64 = l` was worse, a silent copy
# of the struct into `n`.  Each compiler refuses each at the `let`, for every
# integer width (#3188 did `*q`, `p[i]` and `a[i][j]`), in ritz0's words since
# AGAST #4653 (slot_kind.ritz; ritz1 said "a whole struct is not a value here"
# at the init).
_VALUE_LET = (_S + "impl S\n    fn dup(self: @S) -> S\n        return *self\n\n"
              "fn mk() -> S\n    var s: S\n    s.y = 6\n    return s\n\n"
              "pub fn main() -> i32\n    var l: S\n    l.y = 6\n")
_VALUE_LET_LINE = _VALUE_LET.count("\n") + 1
STRUCT_VALUE_FORMS = {"local": "l", "call": "mk()", "method": "l.dup()"}
INT_WIDTHS = ["i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64"]


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("form", sorted(STRUCT_VALUE_FORMS))
@pytest.mark.parametrize("width", INT_WIDTHS)
def test_a_struct_value_is_not_an_integer_let(compile_with, width, form, compiler):
    program = _VALUE_LET + f"    let n: {width} = {STRUCT_VALUE_FORMS[form]}\n    return 0\n"
    comp, _, _ = compile_with(compiler, f"value_let_{form}_{width}", program)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0, f"{compiler} took `let n: {width} = {STRUCT_VALUE_FORMS[form]}`"
    assert "Traceback" not in out and "expected 'i" not in out, out[-1500:]
    assert f"main.ritz:{_VALUE_LET_LINE}:5:" in out, out[-1500:]
    assert f"`n` is declared `{width}` but its initialiser has type `" in out, out[-1500:]


# ... and the copies stay legal: into a struct slot, annotated or not.
STRUCT_VALUE_COPIES = {
    "local_annotated": "    let c: S = l\n", "local_inferred": "    let c = l\n",
    "call_annotated": "    let c: S = mk()\n", "call_inferred": "    let c = mk()\n",
    "method_inferred": "    let c = l.dup()\n",
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(STRUCT_VALUE_COPIES))
def test_a_struct_value_copies_into_a_struct_let(run_with, name, compiler):
    program = _VALUE_LET + STRUCT_VALUE_COPIES[name] + "    return c.y as i32\n"
    assert run_with(compiler, f"value_copy_{name}", program) == 6
