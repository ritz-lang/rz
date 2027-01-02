"""A store in an async fn drops the old value, as in a plain fn (AGAST #7346).

`self.reply = None` in an async method dropped nothing, in ritz0 and ritz1:
steven kept every connection it opened, until Harland had no stream left to
give it.  Each row is one body, run as a plain fn and as an `async fn`: both
must leave the same log of drops, the one the row names.  The rows of
OPERANDS are the locals and `defer`s of an arm that is an operand.
"""

from __future__ import annotations

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_runs

pytestmark = pytest.mark.integration

PRELUDE = """\
var g_log: i64 = 0
var g_n: i32 = 0

struct D
    id: i64

impl Drop for D
    fn drop(self: @&D)
        g_log = g_log * 10 + self.id

struct Pair
    d: D
    e: D

struct H
    a: D
    n: Pair
    xs: [2]D

struct Both
    held: Option<D>
    e: D

struct Nest
    b: Both
    e: D

struct Shut
    a: D

impl Drop for Shut
    fn drop(self: @&Shut)
        g_log = g_log * 10 + 9

struct Holds
    s: Shut
    e: D

struct Lends
    r: @&H

struct Points
    r: *H

struct Maybe
    held: Option<D>

fn d(id: i64) -> D
    D { id: id }

fn h() -> H
    H { a: d(1), n: Pair { d: d(2), e: d(3) }, xs: [d(4), d(5)] }

fn both() -> Both
    Both { held: Some(d(1)), e: d(2) }

struct Makes
    n: i64

impl Makes
    fn both(self: @Makes) -> Both
        Both { held: Some(d(self.n)), e: d(2) }

fn nest() -> Nest
    Nest { b: both(), e: d(3) }

fn maybe_both(ok: bool) -> Option<Both>
    if ok then Some(both()) else None

fn tried(ok: bool) -> Option<D>
    match maybe_both(ok)?.held
        Some(x) => Some(x)
        None => None

fn named_one() -> D
    match both().held
        Some(x) => x
        None => d(7)

fn holds() -> Holds
    Holds { s: Shut { a: d(1) }, e: d(2) }

fn pairs(ok: bool) -> Option<Pair>
    if ok then Some(Pair { d: d(1), e: d(2) }) else None

fn first(ok: bool) -> Option<D>
    Some(pairs(ok)?.d)

fn peek(ok: bool) -> Option<i64>
    Some(pairs(ok)?.d.id)

fn last() -> D
    h().n.e

fn join(x: D, y: D)
    note(x.id)

fn joined(ok: bool) -> Option<i32>
    join(h().a, pairs(ok)?.e)
    Some(1)

fn eat(x: D)
    note(x.id)

fn note(id: i64)
    if id == 99
        g_log = 0

fn tock() -> i32
    1

# A poll source, Pending every other call.
fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(1)

"""

_H = "    var x: H = h()\n"
_END = "    note(x.a.id)\n"
_T = "    let _ = await tick()\n"
_REF = ("h: @&H", _H, "@&x")
_LOCAL = ("", "", "")

# name -> ((the fn's params, the caller's locals, its arguments), the body, the drops in order)
STORES = {
    # Through a reference.
    "field": (_REF, _T + "    h.a = d(9)\n" + _T, 192345),
    "nested_field": (_REF, _T + "    h.n.d = d(9)\n" + _T, 219345),
    "struct_field": (_REF, _T + "    h.n = Pair { d: d(8), e: d(9) }\n" + _T, 2318945),
    "element": (_REF, _T + "    h.xs[1] = d(9)\n" + _T, 512349),
    "element_through_an_array_reference": (("xs: @&[2]D", "    var a: [2]D = [d(4), d(5)]\n", "@&a"),
                                           _T + "    xs[1] = d(9)\n" + _T, 549),
    "whole_value": (_REF, _T + "    *h = H { a: d(6), n: Pair { d: d(7), e: d(8) }, xs: [d(9), d(9)] }\n" + _T,
                    1234567899),
    "option_field": (("m: @&Maybe", "    var x: Maybe = Maybe { held: Some(d(1)) }\n", "@&x"),
                     _T + "    m.held = None\n" + _T + "    m.held = Some(d(7))\n" + _T, 17),
    "field_of_a_borrow": (("h:& H", _H, "x"), _T + "    h.a = d(9)\n" + _T, 192345),
    "whole_borrow": (("x:& D", _H, "x.a"), _T + "    x = d(9)\n" + _T, 192345),
    "element_of_a_borrow": (("h:& H", _H, "x"), _T + "    h.xs[0] = d(9)\n" + _T, 412395),
    "through_a_reference_field": (("q: @&Lends", _H + "    var q: Lends = Lends { r: @&x }\n", "@&q"),
                                  _T + "    q.r.a = d(9)\n" + _T, 192345),
    "in_a_loop": (_REF, _T + "    for i in 0..3\n        h.a = d(6 + i)\n" + _T, 16782345),
    "in_a_loop_that_awaits": (_REF, "    for i in 0..3\n        h.a = d(6 + i)\n    " + _T, 16782345),
    "in_a_match_arm": (_REF, "    match await tick()\n        1 => h.a = d(9)\n        _ => h.a = d(8)\n" + _T,
                       192345),
    "in_an_arm_that_awaits": (_REF, _T + "    match h.a.id\n        1 =>\n            h.a = d(9)\n        " + _T
                              + "        _ => pass\n", 192345),
    "of_an_awaited_value": (_REF, "    h.a = d((await tick()) as i64 + 8)\n", 192345),
    # Through a raw pointer: a raw write, which drops nothing.
    "through_a_pointer": (("p: *H", _H, "@&x as *H"), _T + "    p.a = d(9)\n" + _T, 92345),
    "through_a_pointer_a_local_holds": (_LOCAL, _H + "    var p: Points = Points { r: @&x as *H }\n" + _T
                                        + "    p.r.a = d(9)\n" + _T + _END, 92345),
    # Into a local the future holds.
    "local": (_LOCAL, "    var x: D = d(1)\n    x = d(2)\n" + _T + "    x = d(3)\n" + _T + "    note(x.id)\n", 123),
    "local_in_an_arm": (_LOCAL, "    var x: D = d(1)\n    match await tick()\n        1 => x = d(9)\n"
                        "        _ => x = d(8)\n" + _T + "    note(x.id)\n", 19),
    "field_of_a_local_before_an_await": (_LOCAL, _H + "    x.a = d(9)\n" + _T + _END, 192345),
    "field_of_a_local_after_an_await": (_LOCAL, _H + _T + "    x.a = d(9)\n" + _T + _END, 192345),
    "nested_field_of_a_local": (_LOCAL, _H + _T + "    x.n.e = d(9)\n" + _T + _END, 312945),
    "element_of_a_local": (_LOCAL, _H + _T + "    x.xs[1] = d(9)\n" + _T + _END, 512349),
    "field_of_a_local_in_a_loop": (_LOCAL, _H + "    for i in 0..3\n    " + _T + "        x.a = d(6 + i)\n" + _END,
                                   16782345),
    "field_of_a_local_in_an_arm": (_LOCAL, _H + "    match await tick()\n        1 => x.a = d(9)\n"
                                   "        _ => x.a = d(8)\n" + _T + _END, 192345),
    "field_of_an_awaited_value": (_LOCAL, _H + "    x.a = d((await tick()) as i64 + 8)\n" + _T + _END, 192345),
    "field_of_a_param": (("p: H", "", "h()"), "    var x: H = p\n" + _T + "    x.a = d(9)\n" + _T + _END, 192345),
    # Moved out first: nothing is dropped twice.
    "moved_local_assigned_again": (_LOCAL, "    var x: D = d(1)\n    eat(x)\n" + _T + "    x = d(9)\n" + _T
                                   + "    note(x.id)\n", 19),
    "moved_local_assigned_again_in_an_arm": (_LOCAL, "    var x: D = d(1)\n    eat(x)\n    match await tick()\n"
                                             "        1 => x = d(9)\n        _ => x = d(8)\n" + _T
                                             + "    note(x.id)\n", 19),
    "field_after_the_local_was_replaced": (_LOCAL, _H + _T + "    let y: H = x\n    x = h()\n    x.a = d(9)\n" + _T
                                           + _END + "    note(y.a.id)\n", 11234592345),
    "moved_field_assigned_again": (_LOCAL, _H + _T + "    eat(x.a)\n" + _T + "    x.a = d(9)\n" + _T + _END, 192345),
    "field_moved_on_one_path": (_LOCAL, _H + _T + "    if x.a.id == 1\n        eat(x.a)\n    x.a = d(9)\n" + _T + _END,
                                192345),
    "moved_field_not_assigned_again": (_LOCAL, _H + _T + "    eat(x.a)\n" + _T + "    note(x.n.d.id)\n", 12345),
}

# An `if` or `match` that is an operand is emitted whole, inside one state: its arm's locals and
# `defer`s go before what the future holds, where the arm ends or returns.
_OPERAND = "    let t: D = d(1)\n    let n: i32 = await tick()\n    let v: i32 = n + match n\n        1 =>\n"
_WHOLE = "        _ => n\n    eat(d(4))\n" + _T
_SEVEN = "            defer g_log = g_log * 10 + 7\n"
_SIX = "            defer g_log = g_log * 10 + 6\n"
_TWO = "            let u: D = d(2)\n"
OPERANDS = {
    "arm_with_a_local": (_LOCAL, _OPERAND + _TWO + "            n\n" + _WHOLE, 241),
    "arm_with_a_local_that_returns": (_LOCAL, _OPERAND + _TWO + "            return\n" + _WHOLE, 21),
    "arm_with_a_defer_that_returns": (_LOCAL, _OPERAND + _SEVEN + "            return\n" + _WHOLE, 71),
    "local_between_two_defers": (_LOCAL, _OPERAND + _SIX + _TWO + _SEVEN + "            n\n" + _WHOLE, 72641),
    "local_between_two_defers_returns": (_LOCAL, _OPERAND + _SIX + _TWO + _SEVEN + "            return\n" + _WHOLE,
                                         7261),
    "return_past_a_defer_after_a_move": (_LOCAL, _OPERAND + _SEVEN + "            eat(t)\n            return\n" + _WHOLE,
                                         17),
    "return_from_an_operand_in_an_operand": (
        _LOCAL, _OPERAND + _SIX + _TWO + "            let w: i32 = n + match n\n                1 =>\n"
        "                    let s: D = d(3)\n                    defer g_log = g_log * 10 + 7\n"
        "                    return\n                _ => n\n            w\n" + _WHOLE, 73261),
    "arm_in_a_loop": (_LOCAL, "    let t: D = d(1)\n    for i in 0..2\n        let n: i32 = await tick()\n"
                      "        let v: i32 = n + match n\n            1 =>\n                let u: D = d(2)\n"
                      "                n\n            _ => n\n        eat(d(4))\n", 24241),
    # One name for a local of the arm and one of the fn's own, which the future holds.
    "name_used_again_outside": (_LOCAL, _OPERAND + _TWO + "            n\n" + _WHOLE + "    let u: D = d(3)\n" + _T
                                + "    note(u.id)\n", 2431),
}

# A future dropped at its first await, after the store: the caller's body and the drops.
SUSPENDED = {
    "suspended_after_a_store_through_a_reference": (
        "async fn go(h: @&H)\n    h.a = d(9)\n" + _T,
        _H + "    var p = go(@&x)\n    let done: bool = future_poll(@&p)\n", 192345),
    "suspended_after_a_store_into_its_local": (
        "async fn go()\n" + _H + "    x.a = d(9)\n" + _T + _END,
        "    var p = go()\n    let done: bool = future_poll(@&p)\n", 192345),
}

# A match on `of`, an Option a temporary holds, whose arm gives the payload away.
def _given(of: str) -> str:
    return f"    let y: D = match {of}\n        Some(x) => x\n        None => d(7)\n" + _T + "    note(y.id)\n"


# A field moved out of a temporary: the rest of it is dropped at the end of
# the statement, in a plain fn and an async fn alike.
TEMPORARIES = {
    "field_of_a_temporary_moved_out": (
        _LOCAL, "    let y: D = h().a\n" + _T + "    note(y.id)\n", 23451),
    "part_of_a_part_of_a_temporary_moved_out": (_LOCAL, "    eat(h().n.e)\n" + _T, 31245),
    "whole_part_of_a_temporary_moved_out": (
        _LOCAL, "    let y: Pair = h().n\n" + _T + "    note(y.d.id)\n", 14523),
    "array_of_a_temporary_moved_out": (
        _LOCAL, "    let y: [2]D = h().xs\n" + _T + "    note(y[0].id)\n", 12345),
    "field_of_a_literal_moved_out": (_LOCAL, "    eat(Pair { d: d(1), e: d(2) }.e)\n" + _T, 21),
    "field_of_a_temporary_moved_out_in_a_loop": (
        _LOCAL, "    for i in 0..2\n        eat(Pair { d: d(1 + i), e: d(3 + i) }.e)\n" + _T, 3142),
    "field_of_a_temporary_moved_out_in_an_arm": (
        _LOCAL, "    match await tick()\n        1 => eat(h().a)\n        _ => pass\n", 12345),
    "option_of_a_temporary_matched": (
        _LOCAL, "    match both().held\n        Some(x) => note(x.id)\n        None => pass\n" + _T, 12),
    "field_of_an_unwrapped_temporary_moved_out": (_LOCAL, "    eat(first(true).unwrap())\n" + _T, 21),
    "field_of_an_unwrapped_temporary_read": (_LOCAL, "    let _ = peek(true)\n" + _T, 12),
    "option_of_a_binding_matched_beside": (
        _LOCAL, "    var b: Both = both()\n    match b.held\n        Some(x) => note(x.id)\n        None => pass\n" + _T
        + "    note(b.e.id)\n", 12),
    "option_of_a_temporary_not_bound": (
        _LOCAL, "    match both().held\n        Some(_) => pass\n        None => pass\n" + _T, 12),
    "option_of_a_temporary_given_by_an_arm": (_LOCAL, _given("both().held"), 21),
    "option_of_a_literal_given_by_an_arm": (_LOCAL, _given("Both { held: Some(d(1)), e: d(2) }.held"), 21),
    "option_of_a_method_result_given_by_an_arm": (
        _LOCAL, "    let m: Makes = Makes { n: 1 }\n" + _given("m.both().held"), 21),
    "option_of_an_unwrapped_value_given_by_an_arm": (_LOCAL, _given("maybe_both(true).unwrap().held"), 21),
    "option_of_a_tried_value_returned_by_an_arm": (_LOCAL, "    eat(tried(true).unwrap())\n" + _T, 21),
    "option_of_a_part_of_a_temporary_given_by_an_arm": (_LOCAL, _given("nest().b.held"), 231),
    "option_of_a_temporary_eaten_by_an_arm": (
        _LOCAL, "    match both().held\n        Some(x) => eat(x)\n        None => pass\n" + _T, 12),
    "option_of_a_part_of_a_temporary_eaten_by_an_arm": (
        _LOCAL, "    match nest().b.held\n        Some(x) => eat(x)\n        None => pass\n" + _T, 123),
    "option_of_a_temporary_returned_by_an_arm": (_LOCAL, "    eat(named_one())\n" + _T, 21),
    "field_of_a_temporary_returned": (_LOCAL, "    eat(last())\n" + _T, 12453),
    "field_moved_out_before_an_exit": (_LOCAL, "    let _ = joined(false)\n" + _T, 12345),
    "field_moved_out_before_an_exit_not_taken": (_LOCAL, "    let _ = joined(true)\n" + _T, 2112345),
    "field_beside_a_type_with_its_own_drop": (_LOCAL, "    eat(holds().e)\n" + _T, 291),
    # A type's own `drop` never sees a half-moved value: nothing drops the rest.
    "field_of_a_type_with_its_own_drop": (_LOCAL, "    eat(holds().s.a)\n" + _T, 1),
}

# The same, out of an awaited value: `(await f()).a`.  No plain twin.
AWAITED = {
    "field_of_an_awaited_value_moved_out": (
        "    let y: D = (await ah()).a\n" + _T + "    note(y.id)\n", 23451),
    "option_of_an_awaited_value_given_by_an_arm": (_given("(await aboth()).held"), 21),
    "part_of_an_awaited_value_moved_out": ("    eat((await ah()).n.e)\n" + _T, 31245),
}

def _program(case, body: str, log: int) -> str:
    """0 when the plain fn and the async fn each leave `log`: 1 when the
    plain one doesn't, 2 when the async one doesn't."""
    params, before, args = case
    plain = body.replace("await tick()", "tock()")
    return (PRELUDE + f"fn plain({params})\n{plain}\nasync fn waits({params})\n{body}\n"
            f"fn run_plain()\n{before}    plain({args})\n\nfn run_waits()\n{before}    await waits({args})\n\n"
            f"pub fn main() -> i32\n    run_plain()\n    if g_log != {log}\n        return 1\n    g_log = 0\n"
            f"    run_waits()\n    if g_log != {log}\n        return 2\n    0\n")


def _suspended(fn: str, body: str, log: int) -> str:
    return (PRELUDE + f"{fn}\nfn cut()\n{body}\npub fn main() -> i32\n    cut()\n"
            f"    if g_log != {log}\n        return 1\n    0\n")


def _awaited(body: str, log: int) -> str:
    return (PRELUDE + "async fn ah() -> H\n" + _T + "    h()\n\nasync fn aboth() -> Both\n" + _T + "    both()\n\n"
            + f"async fn go()\n{body}\n"
            f"pub fn main() -> i32\n    await go()\n    if g_log != {log}\n        return 1\n    0\n")


ROWS = {name: (_program(*row), 0) for name, row in STORES.items()}
ROWS |= {name: (_program(*row), 0) for name, row in TEMPORARIES.items()}
ROWS |= {name: (_awaited(*row), 0) for name, row in AWAITED.items()}
ROWS |= {name: (_program(*row), 0) for name, row in OPERANDS.items()}
ROWS |= {name: (_suspended(*row), 0) for name, row in SUSPENDED.items()}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_async_fn_drops_what_the_same_plain_fn_drops(compiler, tmp_path):
    assert_runs(compiler, tmp_path, ROWS)
