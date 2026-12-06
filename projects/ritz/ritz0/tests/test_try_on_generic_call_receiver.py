"""A method called on `generic_fn(..)?` types its receiver.

`make<T>(..)?.get()`: the call's type is the instantiated `Result<Box<T>, E>`
(or `Option<..>`), and `?` unwraps it to `Box<T>` before `.get()` is looked
up.  A local bound first (`let b = make<i32>(3)?`) always worked.
"""

from __future__ import annotations

import pytest

import ref_rules
from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

_PRELUDE = """\
import ritzlib.result
import ritzlib.option

struct Box<T>
    v: T

impl<T> Box<T>
    fn get(self: @Box<T>) -> T
        self.v

    fn tag(self: @Box<T>) -> i32
        40

struct Pt
    x: i32

impl Pt
    fn code(self: @Pt) -> i32
        self.x

fn make<T>(v: T) -> Result<Box<T>, i32>
    Ok(Box<T> { v: v })

fn find<T>(v: T) -> Option<Box<T>>
    Some(Box<T> { v: v })

fn pt_of<T>(v: T) -> Result<Pt, i32>
    Ok(Pt { x: 9 })

fn fails<T>(v: T) -> Result<Box<T>, i32>
    Err(5)

fn num<T>(v: T) -> Result<i64, i32>
    Ok(7)

fn plain() -> Result<Box<i32>, i32>
    Ok(Box<i32> { v: 8 })

enum Kind
    A
    B(i32)

impl Kind
    fn code(self: Kind) -> i32
        match self
            Kind.A => 1
            Kind.B(n) => n

fn kind_of<T>(v: T) -> Result<Kind, i32>
    Ok(Kind.B(11))

struct Counter
    n: i32

impl Counter
    fn bump(self: @&Counter) -> i32
        self.n = self.n + 1
        self.n

    fn wrapped(self: @Counter) -> Result<Counter, i32>
        Ok(Counter { n: self.n })

fn counter_of<T>(v: T) -> Result<Counter, i32>
    Ok(Counter { n: 2 })

"""


def _result(body: str) -> str:
    return _PRELUDE + f"fn run() -> Result<i32, i32>\n    {body}\n\npub fn main() -> i32\n    match run()\n        Ok(n) => n\n        Err(e) => 100 + e\n"


def _option(body: str) -> str:
    return _PRELUDE + f"fn run() -> Option<i32>\n    {body}\n\npub fn main() -> i32\n    match run()\n        Some(n) => n\n        None => 100\n"


# name -> (program, exit code)
RUNS = {
    # The ticket's shape: a generic call, `?`, a method of the payload.
    "result_turbofish": (_result("Ok(make<i32>(7)?.get())"), 7),
    "result_inferred": (_result("let n: i32 = make(7 as i32)?.get()\n    Ok(n)"), 7),
    "result_non_generic_method": (_result("Ok(make<i32>(7)?.tag())"), 40),
    "result_concrete_payload": (_result("Ok(pt_of<i32>(1)?.code())"), 9),
    "non_generic_call": (_result("Ok(plain()?.get())"), 8),
    "user_enum_payload": (_result("Ok(kind_of<i32>(1)?.code())"), 11),
    # A method that writes `self` takes the payload once it is bound.
    "mutating_method_on_a_local": (_result("var c = counter_of<i32>(1)?\n    Ok(c.bump())"), 3),
    "scalar_payload": (_result("Ok(num<i32>(1)?.popcnt() as i32)"), 3),
    "option_turbofish": (_option("Some(find<i32>(6)?.get())"), 6),
    # `?` still returns the error before the method runs.
    "result_err_propagates": (_result("Ok(fails<i32>(7)?.get())"), 105),
}


# The payload `?` unwraps is a call's temporary (#5997), so a method that
# writes `self` is refused on it as on `mk().bump()`. The refusal names the
# method's `@&` receiver, so the receiver was typed first.
# name -> (program with `^` at the error, message)
REFUSED = {
    "mutating_method": (_result("Ok(^counter_of<i32>(1)?.bump())"), ref_rules.MUT_SELF_ON_TEMP),
    "method_call_operand": (_result("let c = Counter { n: 4 }\n    Ok(^c.wrapped()?.bump())"),
                            ref_rules.MUT_SELF_ON_TEMP),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_method_on_a_tried_generic_call(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUNS)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_method_that_writes_self_is_refused_on_a_tried_call(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, REFUSED)
