"""AGAST #5022: `?` inside an `async fn` (LANGUAGE_SPEC §14.2, §16).

An async fn's body becomes its poll fn, which returns `bool` (LARB R78), so
`?` there was refused on every compiler: "Try operator used in function not
returning Result type (got bool)".  Async code spelled out a `match` per
fallible call instead.

Now each `e?` in an async fn lowers, before the state machine is built, to
the match §14.2 defines (`Ok(v) => v`, `Err(e) => return Err(e)`; or
`Some` / `None` for an async fn returning an Option), and the `return` is the
state machine's own: the Err completes the future, its active defers run.
The carrier check is still `?`'s, against the async fn's declared type.

RUNS: each row separates one path.  The futures wait on `tick`, a poll source
that is Pending on every other poll, so an `await` really suspends and
resumes in a later poll.  `drive` is a minimal block_on (ritzlib's needs
io_uring; ritzlib/tests/test_async_server.ritz drives one through it).
REFUSALS: a carrier mismatch is refused at the operand, in `?`'s own words.
"""

from __future__ import annotations

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import Prefix, assert_refusals, assert_runs

_PRELUDE = """\
import ritzlib.result
import ritzlib.option

var TICKS: i32 = 0
var STEPS: i32 = 0
var DEFERS: i32 = 0

# Pending on every other poll: an await of it suspends once, then resumes.
fn tick() -> Option<i32>
    TICKS += 1
    if TICKS % 2 == 1
        return None
    Some(0)

# Err(x) for a negative x, else Ok(2x), once an await has suspended.
async fn step(x: i32) -> Result<i32, i32>
    let t: i32 = await tick()
    STEPS += 1
    if x < 0
        return Err(0 - x)
    Ok(x * 2 + t)

fn step_now(x: i32) -> Result<i32, i32>
    STEPS += 1
    if x < 0
        return Err(0 - x)
    Ok(x * 2)

"""

# `drive(a, b)`: poll `two(a, b)` until Ready, then exit with its Ok value or
# 100 + its Err, so a row's exit names the arm and the value.
def _drive(body: str, call: str = "two(a, b)", carrier: str = "Result<i32, i32>") -> str:
    ok, err = (("Ok(v) => v", "Err(e) => 100 + e") if carrier.startswith("Result")
               else ("Some(v) => v", "None => 100"))
    return (_PRELUDE + body
            + f"fn drive(a: i32, b: i32) -> i32\n    var f = {call}\n"
            + "    while !future_poll(@&f)\n        pass\n"
            + f"    let r: {carrier} = await f\n    match r\n        {ok}\n        {err}\n\n")

_TWO = ("async fn two(a: i32, b: i32) -> Result<i32, i32>\n"
        "    let x: i32 = (await step(a))?\n"
        "    let y: i32 = (await step(b))?\n"
        "    Ok(x + y)\n\n")


def _main(expr: str) -> str:
    return f"pub fn main() -> i32\n    {expr}\n"


# name -> (program, exit code)
RUNS = {
    # The acceptance row: two `?`s, each on an await that suspends.
    "two_tries_ok": (_drive(_TWO) + _main("drive(1, 2)"), 6),
    # The first Err completes the future: the second step never runs.
    "first_err_wins": (_drive(_TWO) + _main("if STEPS != 0\n        return 1\n    "
                                            "let r: i32 = drive(0 - 3, 0 - 5)\n"
                                            "    if STEPS != 1\n        return 2\n    r"), 103),
    "second_err": (_drive(_TWO) + _main("drive(1, 0 - 5)"), 105),
    # No await in the body: the poll is the body, run once (Ready at once).
    "no_await_body": (_drive("async fn two(a: i32, b: i32) -> Result<i32, i32>\n"
                             "    let x: i32 = step_now(a)?\n    let y: i32 = step_now(b)?\n"
                             "    Ok(x + y)\n\n")
                      + _main("let ok: i32 = drive(1, 2)\n    let err: i32 = drive(0 - 7, 2)\n"
                              "    if ok != 6\n        return 1\n    err"), 107),
    # `?` nested in another's operand.
    "nested": (_drive("fn add_one(x: i32) -> Result<i32, i32>\n    if x > 50\n        return Err(50)\n"
                      "    Ok(x + 1)\n\n"
                      "async fn two(a: i32, b: i32) -> Result<i32, i32>\n"
                      "    let t: i32 = await tick()\n"
                      "    Ok(add_one(step_now(a)?)? + b + t)\n\n")
               + _main("let ok: i32 = drive(3, 1)\n    if ok != 8\n        return 1\n    drive(30, 1)"), 150),
    # `?` as a statement: its value is discarded, its early return is not.
    "as_a_statement": (_drive("async fn two(a: i32, b: i32) -> Result<i32, i32>\n"
                              "    (await step(a))?\n    step_now(b)?\n    Ok(a + b)\n\n")
                       + _main("let ok: i32 = drive(1, 2)\n    if ok != 3\n        return 1\n"
                               "    drive(1, 0 - 4)"), 104),
    # "The same E" is after alias resolution (§14.2): an aliased E agrees.
    "aliased_error_type": (_drive("type Code = i32\n\n"
                                  "async fn two(a: i32, b: i32) -> Result<i32, Code>\n"
                                  "    let x: i32 = (await step(a))?\n    let y: i32 = step_now(b)?\n"
                                  "    Ok(x + y)\n\n")
                           + _main("let ok: i32 = drive(1, 2)\n    if ok != 6\n        return 1\n"
                                   "    drive(1, 0 - 6)"), 106),
    # An untyped `let` of a `?` takes the operand's Ok payload, and lives in
    # the future across the next await.
    "untyped_let": (_drive("async fn two(a: i32, b: i32) -> Result<i32, i32>\n"
                           "    let x = (await step(a))?\n    let y = (await step(b))?\n"
                           "    Ok(x + y)\n\n")
                    + _main("drive(2, 3)"), 10),
    # An Option-returning async fn: `?` on an Option, None returned early.
    "option_carrier": (_drive("fn half(x: i32) -> Option<i32>\n    if x % 2 == 1\n        return None\n"
                              "    Some(x / 2)\n\n"
                              "async fn two(a: i32, b: i32) -> Option<i32>\n"
                              "    let t: i32 = await tick()\n"
                              "    let x: i32 = half(a)?\n    let u: i32 = await tick()\n"
                              "    let y: i32 = half(b)?\n    Some(x + y + t + u)\n\n",
                              carrier="Option<i32>")
                       + _main("let ok: i32 = drive(4, 6)\n    if ok != 5\n        return 1\n    drive(4, 3)"), 100),
    # The Err leaves through every active defer, once.
    "defer_runs_on_err": (_drive("async fn two(a: i32, b: i32) -> Result<i32, i32>\n"
                                 "    defer\n        DEFERS += 1\n"
                                 "    let x: i32 = (await step(a))?\n    let y: i32 = (await step(b))?\n"
                                 "    Ok(x + y)\n\n")
                          + _main("let r: i32 = drive(1, 0 - 4)\n    if DEFERS != 1\n        return 1\n    r"), 104),
    # A `?` in a loop that awaits: the Err leaves the loop and the fn.
    "in_a_loop": (_drive("async fn two(a: i32, b: i32) -> Result<i32, i32>\n"
                         "    var sum: i32 = 0\n    var i: i32 = a\n"
                         "    while i < b\n        sum += (await step(3 - i))?\n        i += 1\n"
                         "    Ok(sum)\n\n")
                  + _main("let ok: i32 = drive(0, 3)\n    if ok != 12\n        return 1\n    drive(0, 9)"), 101),
}

_DIFFERENT_E = ("Try operator on a Result used in a function returning a"
                " Result with a different error type")

# A `?` whose carrier the async fn's declared type doesn't match: refused at
# the operand (the `^`), as in a plain fn.  The `(got ...)` spells an
# instance, which ritz0 and ritz1 spell differently: those rows match the
# message up to it.
REFUSALS = {
    "option_in_result_fn": (_PRELUDE + "fn half(x: i32) -> Option<i32>\n    Some(x / 2)\n\n"
                            "async fn two(a: i32) -> Result<i32, i32>\n"
                            "    let x: i32 = ^half(a)?\n    Ok(x)\n\n" + _main("0"),
                            Prefix("Try operator on an Option used in a function that does not"
                                   " return an Option (got ")),
    "result_in_option_fn": (_PRELUDE + "async fn two(a: i32) -> Option<i32>\n"
                            "    let x: i32 = (^await step(a))?\n    Some(x)\n\n" + _main("0"),
                            Prefix("Try operator used in function not returning Result type (got ")),
    "result_in_i32_fn": (_PRELUDE + "async fn two(a: i32) -> i32\n"
                         "    let x: i32 = ^step_now(a)?\n    x\n\n" + _main("0"),
                         "Try operator used in function not returning Result type (got i32)"),
    # Under a defer the match is split into states and rebuilt around its
    # stored scrutinee: still refused, at the `?`.
    "option_in_result_fn_under_defer": (_PRELUDE + "fn half(x: i32) -> Option<i32>\n    Some(x / 2)\n\n"
                                        "async fn two(a: i32) -> Result<i32, i32>\n"
                                        "    defer\n        DEFERS += 1\n"
                                        "    let t: i32 = await tick()\n"
                                        "    let x: i32 = ^half(a)?\n    Ok(x + t)\n\n" + _main("0"),
                                        Prefix("Try operator on an Option used in a function that does not"
                                               " return an Option (got ")),
    "different_error_type": (_PRELUDE + "async fn two(a: i32) -> Result<i32, i64>\n"
                             "    let x: i32 = (^await step(a))?\n    Ok(x)\n\n" + _main("0"),
                             _DIFFERENT_E),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_try_in_an_async_fn_returns_early_from_the_future(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUNS)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_try_carrier_mismatch_in_an_async_fn_is_refused(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, REFUSALS)
