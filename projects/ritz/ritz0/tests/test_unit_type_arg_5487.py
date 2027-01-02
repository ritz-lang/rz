"""A generic instantiated with `T = ()` takes, returns and stores the unit
value (AGAST #5487).

ritz0 lowers `()` to the zero-byte `{}`.  ritz1 had no value form for it: a
`T = ()` instance named `%unit`, declared by the unknown-name fallback as
`{ i8 }`, while the `()` literal stayed the integer 0 it parses to:

    %.2 = call %unit @id$unit(%unit %.1)     ; %.1 is an i64

which clang refuses.  `fn f(v: ())` lowered its param to `void`, and
`let u = ()` held an i64.  ritz1 now declares `%unit = type {}`, makes `()` a
`%unit` value, types a `()` param and a `let u = ()` local as `unit`, binds
an `Ok(v)` over `Result<(), E>` at `%unit`, selects `%unit` for
`unwrap_or(())`, and sizes `unit` at 0 bytes, 1-aligned, as ritz0 lays it
out.

Each row exits with a value that only the right lowering produces.  The
corpus program is examples/tier1_basics/95_unit_generic.
"""

import os
import subprocess
from pathlib import Path

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_runs

RITZ_ROOT = Path(__file__).resolve().parents[2]

ID = "fn id<T>(v: T) -> T\n    let held: T = v\n    held\n\n"

ROWS = {
    # The `()` literal as a generic's argument, and the instance's return.
    "generic_arg_and_return": (ID + (
        "fn main() -> i32\n"
        "    let u: () = id<()>(())\n"
        "    7\n"), 7),
    # An untyped `let` of `()` holds the unit value.
    "let_unit": (ID + (
        "fn main() -> i32\n"
        "    let u = ()\n"
        "    let w = id<()>(u)\n"
        "    5\n"), 5),
    # A non-generic `()` param takes it too.
    "unit_param": (
        "fn takes(v: ()) -> i32\n"
        "    9\n\n"
        "fn main() -> i32\n"
        "    let u = ()\n"
        "    takes(u) + takes(())\n", 18),
    # `Ok(v)` over `Result<(), E>` binds v as the unit value, passed on.
    "ok_payload_bind": (ID + (
        "enum Fault\n    Refused\n\n"
        "fn step(refuse: bool) -> Result<(), Fault>\n"
        "    if refuse\n"
        "        return Err(Fault.Refused)\n"
        "    Ok(())\n\n"
        "fn lift<T>(r: Result<T, Fault>) -> Result<T, i32>\n"
        "    match r\n"
        "        Ok(v) => Ok(id<T>(v))\n"
        "        Err(_) => Err(4)\n\n"
        "fn main() -> i32\n"
        "    var t: i32 = 0\n"
        "    match lift<()>(step(false))\n"
        "        Ok(_) => t = t + 10\n"
        "        Err(e) => t = t + 100\n"
        "    match lift<()>(step(true))\n"
        "        Ok(_) => t = t + 100\n"
        "        Err(e) => t = t + e\n"
        "    t\n"), 14),
    # `T` inferred as `()` from the argument, and `?` through the instance:
    # the `Ok(v)` bind is the only place this module names `%unit`.
    "inferred_from_result": ((
        "enum Fault\n    Refused\n\n"
        "fn step(refuse: bool) -> Result<(), Fault>\n"
        "    if refuse\n"
        "        return Err(Fault.Refused)\n"
        "    Ok(())\n\n"
        "fn lift<T>(r: Result<T, Fault>) -> Result<T, i32>\n"
        "    match r\n"
        "        Ok(v) => Ok(v)\n"
        "        Err(_) => Err(3)\n\n"
        "fn run() -> Result<(), i32>\n"
        "    lift(step(false))?\n"
        "    lift(step(true))\n\n"
        "fn main() -> i32\n"
        "    match run()\n"
        "        Ok(_) => 1\n"
        "        Err(e) => e\n"), 3),
    # `V` inferred as `()`, the payload re-wrapped by `Ok(v) => Ok(v)` into
    # a Result whose error is an enum carrying the inner one.
    # The explicit import is part of the case: without it the `Ok(v)` bind
    # lowers by another path.
    "rewrap_into_enum_error": ((
        "import ritzlib.result { Result }\n\n"
        "enum Inner\n    A\n\n"
        "enum Outer\n    Wrapped(Inner)\n\n"
        "fn wrap<V>(r: Result<V, Inner>) -> Result<V, Outer>\n"
        "    match r\n"
        "        Ok(v) => Ok(v)\n"
        "        Err(e) => Err(Outer.Wrapped(e))\n\n"
        "fn unit_ok() -> Result<(), Inner>\n"
        "    Ok(())\n\n"
        "fn unit_err() -> Result<(), Inner>\n"
        "    Err(Inner.A)\n\n"
        "fn main() -> i32\n"
        "    var t: i32 = 0\n"
        "    match wrap(unit_ok())\n"
        "        Ok(_) => t = t + 2\n"
        "        Err(_) => t = t + 100\n"
        "    match wrap(unit_err())\n"
        "        Ok(_) => t = t + 100\n"
        "        Err(_) => t = t + 9\n"
        "    t\n"), 11),
    # `unwrap_or(())` over a `()` payload selects between two unit values,
    # and `Err(())` carries one.
    "unwrap_or_unit": ((
        "enum Fault\n    Refused\n\n"
        "fn step(refuse: bool) -> Result<(), Fault>\n"
        "    if refuse\n"
        "        return Err(Fault.Refused)\n"
        "    Ok(())\n\n"
        "fn check(n: i32) -> Result<i32, ()>\n"
        "    if n < 0\n"
        "        return Err(())\n"
        "    Ok(n)\n\n"
        "fn main() -> i32\n"
        "    step(false).unwrap_or(())\n"
        "    step(true).unwrap_or(())\n"
        "    let none: Option<()> = None\n"
        "    none.unwrap_or(())\n"
        "    check(8).unwrap_or(1) + check(0 - 1).unwrap_or(2)\n"), 10),
    # `Tagged<()>` is one byte, as ritz0 lays out `{i8, {}}`: 1 * 10 + tag.
    "layout": (
        "struct Tagged<T>\n    tag: u8\n    value: T\n\n"
        "fn tagged<T>(v: T) -> Tagged<T>\n"
        "    Tagged<T> { tag: 3, value: v }\n\n"
        "fn main() -> i32\n"
        "    let t: Tagged<()> = tagged<()>(())\n"
        "    (sizeof(Tagged<()>) * 10) as i32 + t.tag as i32\n", 13),
    # `sizeof(T)` at `T = ()` is 0.
    "sizeof_unit": (
        "fn size_of<T>() -> i64\n    sizeof(T)\n\n"
        "fn main() -> i32\n"
        "    (size_of<()>() + 6) as i32\n", 6),
    # `-> ()` and `-> void` declare no result, as leaving the arrow out does:
    # the body needs no value, and may `return`, end in one or call another.
    "procedure": (
        "trait Run\n    fn run(self: @Self) -> ()\n\n"
        "struct A\n    n: i32\n\n"
        "impl Run for A\n    fn run(self: @A) -> ()\n        g_n += self.n\n\n"
        "var g_n: i32 = 0\n\n"
        "fn nothing() -> ()\n    pass\n\n"
        "fn void_one() -> void\n    pass\n\n"
        "fn stops(n: i32) -> ()\n    if n > 0\n        return\n    g_n += 100\n\n"
        "fn tail() -> ()\n    return nothing()\n\n"
        "fn takes(f: fn() -> ())\n    f()\n\n"
        "async fn later() -> ()\n    g_n += 2\n\n"
        "async fn later_void() -> void\n    await later()\n\n"
        "fn main() -> i32\n    nothing()\n    void_one()\n    stops(1)\n    tail()\n    takes(nothing)\n"
        "    let a = A { n: 4 }\n    a.run()\n    await later_void()\n    g_n\n", 6),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_unit_instance_runs(compiler, tmp_path):
    assert_runs(compiler, tmp_path, ROWS)


# The layout clang sees, which no exit code above can: `Tagged<()>` measured
# by ritz1 is one byte either way, but a `{ i8 }` unit makes the LLVM type
# two, and an object built by ritz0 disagrees with it.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["ritz1_bootstrap", "ritz1"])
def test_ritz1_declares_unit_zero_bytes(compiler, tmp_path):
    src = tmp_path / "main.ritz"
    src.write_text(ROWS["layout"][0])
    ll = tmp_path / "main.ll"
    binary = RITZ_ROOT / "ritz1" / "build" / compiler
    comp = subprocess.run(
        [str(binary), str(src), "-o", str(ll), "-I", str(RITZ_ROOT)],
        cwd=tmp_path, env=dict(os.environ, RITZ_PATH=str(RITZ_ROOT)),
        capture_output=True, text=True, timeout=300)
    assert comp.returncode == 0, comp.stderr[-2000:]
    decls = [line for line in ll.read_text().splitlines() if line.startswith("%unit =")]
    assert decls == ["%unit = type {}"]
