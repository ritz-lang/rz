"""AGAST #3320: `pass` is an ordinary identifier on every compiler.

THE DEFECT

    fn pass(x: i32) -> i32
        x + 1
    pub fn main() -> i32
        return pass(2)

ritz0: exit 3.  ritz1_bootstrap and ritz1: `1:4: unexpected 'pass'`.
docs/LANGUAGE_SPEC.md says `self` and `pass` are not keywords, just ordinary
identifiers, but ritz1's lexer made `pass` a PASS token, so no name position
(fn, param, local, field, member, call) accepted it.

THE FIX

ritz1 lexes `pass` as an IDENT.  A bare `pass` is the no-op (a statement, and
a valueless match arm) as before, unless a call, member or index follows it
(`pass(2)`, `s.pass`), or the enclosing fn binds `pass` as a param or local,
when it reads that binding: ritz0's order (locals and params first, then the
no-op).

Each program returns 0, or the number of the first check that failed, on all
three compilers.  ritz0 is the oracle: every program passes there too.
"""

import pytest

import test_ritz1_for_header as for_header

compile_with = for_header.compile_with
run_with = for_header.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

PROGRAMS = {
    # The ticket's program: a fn named `pass`, called.
    "fn_name": """\
fn pass(x: i32) -> i32
    x + 1

pub fn main() -> i32
    if pass(2) != 3
        return 1
    return 0
""",
    # Params, locals (let, typed and inferred; var, reassigned) and a for
    # variable named `pass`, each read back bare.
    "bindings": """\
fn param(pass: i32) -> i32
    return pass * 2

fn let_typed() -> i32
    let pass: i32 = 5
    return pass

fn let_inferred() -> i64
    let pass = 7
    pass + 1

fn var_assigned() -> i32
    var pass: i32 = 1
    pass = pass + 10
    pass += 1
    return pass

fn loop_var() -> i32
    var sum: i32 = 0
    for pass in 0..4
        sum += pass as i32
    return sum

pub fn main() -> i32
    if param(4) != 8
        return 1
    if let_typed() != 5
        return 2
    if let_inferred() != 8
        return 3
    if var_assigned() != 12
        return 4
    if loop_var() != 6
        return 5
    return 0
""",
    # A struct field named `pass`: declared, initialised, read and written.
    "field": """\
struct Gate
    pass: i32
    fail: i32

fn bump(g: *Gate)
    g.pass = g.pass + 1

pub fn main() -> i32
    var g: Gate = Gate { pass: 4, fail: 1 }
    bump(@g)
    if g.pass != 5
        return 1
    if g.fail != 1
        return 2
    return 0
""",
    # `pass` is still the no-op: a statement, an `if` branch and a valueless
    # match arm, including in a fn after one that bound `pass` (the binding
    # does not leak).  It has no value: `let z: i32 = pass` is refused
    # (test_match_pass_arm_value.py).
    "still_the_noop": """\
fn binds(pass: i32) -> i32
    return pass

fn arms(n: i32) -> i32
    var r: i32 = 7
    match n
        0 => pass
        _ => r = 9
    if n == 0
        pass
    else
        r += 1
    return r

pub fn main() -> i32
    pass
    if binds(3) != 3
        return 1
    if arms(0) != 7
        return 2
    if arms(1) != 10
        return 3
    return 0
""",
    # A bound `pass` is a value where a fn's own value comes from: its last
    # line, a branch or an arm there, and in a generic fn.
    "tail_value": """\
struct Pair
    a: i64
    b: i64

fn local() -> Pair
    var pass = Pair { a: 1, b: 2 }
    match pass.b
        2 => pass.a = 5
        _ => pass
    pass

fn param(pass: i64) -> i64
    pass

fn branch(n: i64, pass: i64) -> i64
    if n > 0 then pass else 3

fn arm(n: i64, pass: i64) -> i64
    match n
        0 => pass
        _ => 1

fn generic<T>(pass: T) -> T
    pass

pub fn main() -> i32
    if local().a != 5
        return 1
    if param(4) != 4
        return 2
    if branch(1, 9) != 9
        return 3
    if arm(0, 7) != 7
        return 4
    if generic<i64>(6) != 6
        return 5
    return 0
""",
    # ...and as an arm of a match whose value is used: not the no-op's 0.
    "used_arm": """\
enum Side
    Left
    Right

fn by_number(n: i64, pass: i64) -> i64
    let r: i64 = match n
        0 => pass
        _ => 1
    r

fn by_variant(side: Side, pass: i64) -> i64
    let r: i64 = match side
        Left => pass
        Right => 1
    r

pub fn main() -> i32
    if by_number(0, 7) != 7
        return 1
    if by_variant(Side.Left, 8) != 8
        return 2
    return 0
""",
    # An async fn, whose lowering spells its locals again.
    "async_fn": """\
async fn g(x: i32) -> i32
    x + 1

async fn f(pass: i32) -> i32
    let a: i32 = await g(pass)
    let r: i32 = match a
        7 => pass
        _ => 0
    if r != 6
        return 50
    pass

async fn no_await(x: i32) -> i32
    let pass: i32 = x + 1
    pass

pub async fn main() -> i32
    let pass: i32 = await f(6)
    if pass != 6
        return 1
    let n: i32 = await no_await(3)
    if n != 4
        return 3
    let z: i32 = await g(1)
    if z + pass != 8
        return 2
    return 0
""",
}


# The no-op is still no value at a fn's end, in a fn that bound `pass` in a
# block that has closed too.
VALUELESS = {
    "unbound": """\
fn f() -> i64
    pass

pub fn main() -> i32
    f() as i32
""",
    "unbound_struct_branch": """\
struct Pair
    a: i64
    b: i64

fn f(n: i64) -> Pair
    if n > 0 then Pair { a: 1, b: 2 } else pass

pub fn main() -> i32
    f(1).a as i32
""",
    "bound_in_a_closed_block": """\
fn f(n: i64) -> i64
    if n > 0
        let pass: i64 = 1
        if pass > n
            return 2
    pass

pub fn main() -> i32
    f(1) as i32
""",
}


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(VALUELESS))
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_unbound_pass_is_no_tail_value(compile_with, compiler, name):
    comp, _, _ = compile_with(compiler, name, VALUELESS[name])
    assert comp.returncode != 0, f"{compiler} compiled a fn that ends in the no-op"
    # ritz1 reads `pass` after the closed block as the name out of scope.
    said = comp.stdout + comp.stderr
    assert ("can reach its end without producing a value" in said
            or "Unknown identifier: pass" in said), said


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(PROGRAMS))
@pytest.mark.parametrize("compiler", COMPILERS)
def test_pass_as_identifier_runs(run_with, compiler, name):
    assert run_with(compiler, name, PROGRAMS[name]) == 0
