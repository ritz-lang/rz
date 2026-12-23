#!/usr/bin/env python3
"""A diagnostic names a type, fn or method as the source writes it.

Each compiler links a generic instance under a name of its own
(`Result$i64_E`, `Result$i64$E`), a method under its type's (`Box$i32_m`), and
ritz0 a method also under its declaration's hash.  None of those is a name the
program contains, so a message prints `Result<i64, E>` and `m`, and the three
compilers say one thing.  The spellers are monomorph_core.source_type_name and
main_abi.fn_source_name in ritz0, source_name.ritz and diag.ritz's
fn_display_name in ritz1.

A row per path through the spellers; the messages' own tests cover the rest.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0

pytestmark = pytest.mark.integration

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

_MAIN = "fn main() -> i32\n    0\n"
_TYPES = ("import ritzlib.option { Option }\nimport ritzlib.result { Result }\n"
          "enum E\n    Bad\nenum My_T\n    A\n"
          "enum Slot<T>\n    Full(T)\n    Empty\n"
          "struct Pair<A, B>\n    a: A\n    b: B\n")


def _as_int(type_args, shown=None):
    """`Result<type_args>` returned where an i64 is wanted."""
    shown = shown or type_args
    return (f"{_TYPES}fn mk() -> Result<{type_args}>\n    Err(E.Bad)\n"
            "fn f() -> i64\n    return mk()\n" + _MAIN,
            "16:12", f"expected i64, found enum 'Result<{shown}>'; convert with `as`")


def _mem(param, got):
    return (f"{_TYPES}fn f(p: {param})\n    volatile_load(p)\n" + _MAIN,
            "14:5", f"volatile_load needs a pointer to an integer type (i8..u64), got a {got}")


_TAIL = "function '{}' declares a return type but can reach its end without producing a value"

# name -> (source, line:col, message)
ROWS = {
    # source_type_name / type_source_name, by the shape of the argument.
    "two_args": _as_int("i64, E"),
    "nested": _as_int("Pair<Slot<u8>, Option<i32>>, E"),
    "pointer": _as_int("Option<**u8>, E"),
    "reference": _as_int("Slot<@i32>, E"),
    "mutable_reference": _as_int("Slot<@&i32>, E"),
    "array": _as_int("[2]i32, E"),
    "unit": _as_int("(), E"),
    "tuple": _as_int("(i64, bool), E"),
    "span": _as_int("Span<StrView>, E"),
    "fn_type": _as_int("fn(i32, *u8) -> bool, E"),
    "fn_type_no_return": _as_int("fn(My_T), E"),
    "fn_type_of_generics": _as_int("fn(Slot<u8>) -> Option<Slot<u8>>, E"),
    # The same speller behind `?` and a missing field.
    "try_option": (
        _TYPES + "fn o() -> Option<i32>\n    Some(1)\n"
        "fn f() -> Result<Slot<u8>, E>\n    let x = o()?\n    Err(E.Bad)\n" + _MAIN,
        "16:13", "Try operator on an Option used in a function that does not return an "
                 "Option (got Result<Slot<u8>, E>)"),
    "try_result": (
        _TYPES + "fn r() -> Result<i32, E>\n    Ok(1)\n"
        "fn f() -> Option<Slot<u8>>\n    let x = r()?\n    None\n" + _MAIN,
        "16:13", "Try operator used in function not returning Result type "
                 "(got Option<Slot<u8>>)"),
    "no_such_field": (
        _TYPES + "fn f(p: Pair<*u8, Slot<i32>>) -> i64\n    p.zork\n" + _MAIN,
        "14:7", "`Pair<*u8, Slot<i32>>` has no field `zork`"),
    # The program's own non-generic `Span` beside a `Span<StrView>`.
    "no_such_struct": (
        "struct Span\n    n: i32\nfn f(rows: Span<StrView>) -> i64\n    rows.len\n" + _MAIN,
        "4:5", "`rows` is a `Span<StrView>`, which names no declared struct: it has no "
               "field `len` (is an import missing?)"),
    # fn_source_name / fn_display_name.
    "generic_fn": (
        "fn g<T>(x: T, c: bool) -> i64\n    if c\n        1\n"
        "fn main() -> i32\n    g<i32>(1, true) as i32\n",
        "2:5", _TAIL.format("g")),
    "method": (
        "struct B\n    v: i32\nimpl B\n    fn m(self: @B, c: bool) -> i64\n"
        "        if c\n            1\n" + _MAIN,
        "5:9", _TAIL.format("m")),
    "generic_method": (
        "struct B<T>\n    v: T\nimpl<T> B<T>\n    fn m(self: @B<T>, c: bool) -> i64\n"
        "        if c\n            1\nfn main() -> i32\n    let b = B<i32> { v: 1 }\n"
        "    b.m(true) as i32\n",
        "5:9", _TAIL.format("m")),
    "void_arm_generic_fn": (
        "fn say<T>(x: T)\n    pass\nfn main() -> i32\n    let c = 1\n"
        "    let v: i64 = if c == 1 then say<i64>(3) else 4\n    0\n",
        "5:33", "this arm calls `say`, which returns nothing, so it has no value; the "
                "`match`/`if` it belongs to is used as a value here"),
    "void_arm_static_method": (
        "struct B<T>\n    v: T\nimpl<T> B<T>\n    fn m(b: @B<T>)\n        pass\n"
        "fn main() -> i32\n    let c = 1\n    let b = B<i32> { v: 1 }\n"
        "    let v: i64 = if c == 1 then B.m(@b) else 4\n    0\n",
        "9:33", "this arm calls `m`, which returns nothing, so it has no value; the "
                "`match`/`if` it belongs to is used as a value here"),
    # A memory builtin's operand: its pointee, or its own type.
    "mem_struct_pointee": _mem("*Pair<i32, *u8>", "Pair<i32, *u8>"),
    "mem_enum_pointee": _mem("@E", "E"),
    "mem_bool_pointee": _mem("*bool", "bool"),
    "mem_pointer_pointee": _mem("***u8", "**u8"),
    "mem_no_pointer": _mem("u32", "u32"),
    "mem_bool": _mem("bool", "bool"),
    "mem_struct": _mem("StrView", "StrView"),
    "method_type_params": (
        "struct B\n    v: i32\nimpl B\n    fn m<T, U>(self: @B, x: T, y: U) -> T\n        x\n"
        + _MAIN,
        "4", "method 'm' of 'B' has its own type parameters <T, U>; generic methods are "
             "not supported -- use a free generic fn"),
}


@pytest.fixture
def compile_with(request, tmp_path):
    def run(compiler, source):
        (tmp_path / "t.ritz").write_text(source)
        args = ["t.ritz", "-o", "t.ll"]
        env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
        if compiler == "ritz0":
            return run_ritz0(args, cwd=tmp_path, env=env, timeout=300)
        request.getfixturevalue("ritz1_bin")
        return subprocess.run([str(RITZ1_BUILD / compiler), *args], cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=300)
    return run


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("row", list(ROWS))
def test_the_message_uses_the_source_name(compile_with, compiler, row):
    source, where, message = ROWS[row]
    proc = compile_with(compiler, source)
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, f"{compiler} accepted {row}:\n{out}"
    said = [m for m in out.splitlines()
            if re.search(rf"\bt\.ritz:{where}\b(:\d+)?: (error: )?{re.escape(message)}$", m)]
    assert len(said) == 1, f"{compiler}, {row}: want one `{where}: {message}`:\n{out}"
