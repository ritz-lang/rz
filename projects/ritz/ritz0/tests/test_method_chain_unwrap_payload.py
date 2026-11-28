"""AGAST #5033: a method chain through `.unwrap()` types each next receiver.

`r.err().unwrap().code()`: `r.err()` is an `Option<E>`, its `.unwrap()` an
`E`, and `.code()` is E's method.  ritz1 named the payload only when it was
a struct, so with E a user enum (ritzlib's `Errno` is one) the last link was
"Cannot call method 'code' on unknown type", and a test had to bind the
payload to a typed `let` first.  ritz0 typed the chain whole.

Each row is one chain of three or more calls, through Result.err(),
Result.ok() or Option.unwrap(), or a user generic's method returning its T,
to a method of the payload; an enum payload and a struct payload each.
"""

from __future__ import annotations

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_runs

_PRELUDE = """\
import ritzlib.result
import ritzlib.option

enum Kind
    A
    B(i32)

impl Kind
    fn code(self: Kind) -> i32
        match self
            Kind.A => 1
            Kind.B(n) => n

    fn bump(self: Kind) -> Kind
        Kind.B(self.code() + 1)

struct Pt
    x: i32

impl Pt
    fn code(self: Pt) -> i32
        self.x

    fn bump(self: Pt) -> Pt
        Pt { x: self.x + 1 }

struct Wrap<T>
    v: T

impl<T> Wrap<T>
    fn get(self: @Wrap<T>) -> T
        self.v

fn err_kind() -> Result<i32, Kind>
    Err(Kind.B(7))

fn ok_kind() -> Result<Kind, i32>
    Ok(Kind.B(3))

fn err_pt() -> Result<i32, Pt>
    Err(Pt { x: 9 })

"""


def _main(expr: str) -> str:
    return _PRELUDE + f"pub fn main() -> i32\n    {expr}\n"


# name -> (program, exit code)
RUNS = {
    # The ticket's chain: on a local, and on a call.
    "err_unwrap_enum_local": (_main("let r: Result<i32, Kind> = err_kind()\n    r.err().unwrap().code()"), 7),
    "err_unwrap_enum_call": (_main("err_kind().err().unwrap().code()"), 7),
    # A unit variant payload, and a method returning the enum mid-chain.
    "err_unwrap_unit_variant": (_main("let r: Result<i32, Kind> = Err(Kind.A)\n    r.err().unwrap().bump().code()"), 2),
    "ok_unwrap_enum": (_main("ok_kind().ok().unwrap().bump().code()"), 4),
    "option_unwrap_enum": (_main("let o: Option<Kind> = Some(Kind.B(11))\n    o.unwrap().bump().code()"), 12),
    # A user generic's method returning its T.
    "user_generic_enum": (_main("let w = Wrap<Kind> { v: Kind.B(5) }\n    w.get().bump().code()"), 6),
    # A struct payload, which already typed: kept so.
    "err_unwrap_struct": (_main("err_pt().err().unwrap().bump().code()"), 10),
    "user_generic_struct": (_main("let w = Wrap<Pt> { v: Pt { x: 20 } }\n    w.get().bump().code()"), 21),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_chain_through_unwrap_types_the_payload(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUNS)
