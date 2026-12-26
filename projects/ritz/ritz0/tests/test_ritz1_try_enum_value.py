"""`?` whose Ok payload is an enum, as the arms of a `match` or an `if`.

`match which / Some(n) => make(n)? / None => make(0)?` joins two enum
payloads, which must meet as the enum's own type and not as an `i64`. The
programs cover a `match`, both forms of `if`, an enum of unit variants, one
with a declared width, and a payload that is itself an `Option`.

Each program's exit code is checked on all three compilers (ritz0 the oracle).
"""

import pytest

import test_ritz1_for_header as for_header

pytestmark = pytest.mark.batched

compile_with = for_header.compile_with
run_with = for_header.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

KIND = """\
enum Kind
    Plain
    Sized(i64)
fn make(n: i64) -> Result<Kind, i64>
    if n < 0
        return Err(n)
    if n == 0
        return Ok(Kind.Plain)
    Ok(Kind.Sized(n))
fn size(kind: Kind) -> i64
    match kind
        Plain => 0
        Sized(n) => n
"""

# The exit code is the sizes of `pick`'s two answers and five more, so a
# join that kept neither payload shows.
SUM_OF_BOTH = """pub fn main() -> i32
    match pick(Some(7))
        Ok(x) =>
            match pick(None)
                Ok(y) => (size(x) + size(y) + 5) as i32
                Err(_) => 101
        Err(_) => 100
"""

PROGRAMS = {
    # Two enum `?` arms of a `match` join as the enum: 7 + 0 + 5.
    "match_of_tries": (
        KIND
        + """fn pick(which: Option<i64>) -> Result<Kind, i64>
    let kind: Kind = match which
        Some(n) => make(n)?
        None => make(0)?
    Ok(kind)
"""
        + SUM_OF_BOTH,
        12,
    ),
    # The Err of an arm's `make(-3)?` is returned before the join.
    "match_of_tries_err": (
        KIND
        + """fn pick(which: Option<i64>) -> Result<Kind, i64>
    let kind: Kind = match which
        Some(n) => make(n)?
        None => make(0)?
    Ok(kind)
pub fn main() -> i32
    match pick(Some(-3))
        Ok(_) => 100
        Err(e) => (0 - e) as i32
""",
        3,
    ),
    # A `let` with no annotation takes the enum from the arms.
    "untyped_let_of_tries": (
        KIND
        + """fn pick(which: Option<i64>) -> Result<Kind, i64>
    let kind = match which
        Some(n) => make(n)?
        None => make(0)?
    Ok(kind)
"""
        + SUM_OF_BOTH,
        12,
    ),
    # The inline `if`: 4 + 9.
    "if_of_tries": (
        KIND
        + """fn pick(flag: bool) -> Result<Kind, i64>
    let kind: Kind = if flag then make(4)? else make(9)?
    Ok(kind)
pub fn main() -> i32
    match pick(true)
        Ok(x) =>
            match pick(false)
                Ok(y) => (size(x) + size(y)) as i32
                Err(_) => 101
        Err(_) => 100
""",
        13,
    ),
    # The block `if`: 4 + 9.
    "block_if_of_tries": (
        KIND
        + """fn pick(flag: bool) -> Result<Kind, i64>
    let kind: Kind = if flag
        make(4)?
    else
        make(9)?
    Ok(kind)
pub fn main() -> i32
    match pick(true)
        Ok(x) =>
            match pick(false)
                Ok(y) => (size(x) + size(y)) as i32
                Err(_) => 101
        Err(_) => 100
""",
        13,
    ),
    # An enum of unit variants alone: Right, then Left.
    "unit_enum_of_tries": (
        """enum Side
    Left
    Right
fn side(n: i64) -> Result<Side, i64>
    if n < 0
        return Err(n)
    if n == 0
        return Ok(Side.Left)
    Ok(Side.Right)
fn pick(which: Option<i64>) -> Result<Side, i64>
    let found: Side = match which
        Some(n) => side(n)?
        None => side(0)?
    Ok(found)
fn worth(found: Side) -> i32
    match found
        Left => 2
        Right => 30
pub fn main() -> i32
    match pick(Some(1))
        Ok(x) =>
            match pick(None)
                Ok(y) => worth(x) + worth(y)
                Err(_) => 101
        Err(_) => 100
""",
        32,
    ),
    # An enum with a declared width: High, then Low.
    "sized_enum_of_tries": (
        """enum Level: u8
    Low = 1
    High = 2
fn level(n: i64) -> Result<Level, i64>
    if n < 0
        return Err(n)
    if n == 0
        return Ok(Level.Low)
    Ok(Level.High)
fn pick(which: Option<i64>) -> Result<Level, i64>
    let found: Level = match which
        Some(n) => level(n)?
        None => level(0)?
    Ok(found)
fn worth(found: Level) -> i32
    match found
        Low => 4
        High => 50
pub fn main() -> i32
    match pick(Some(1))
        Ok(x) =>
            match pick(None)
                Ok(y) => worth(x) + worth(y)
                Err(_) => 101
        Err(_) => 100
""",
        54,
    ),
    # A payload that is itself an Option: Some(6), then None.
    "option_payload_of_tries": (
        """fn find(n: i64) -> Result<Option<i64>, i64>
    if n < 0
        return Err(n)
    if n == 0
        return Ok(None)
    Ok(Some(n))
fn pick(which: Option<i64>) -> Result<Option<i64>, i64>
    let found: Option<i64> = match which
        Some(n) => find(n)?
        None => find(0)?
    Ok(found)
pub fn main() -> i32
    match pick(Some(6))
        Ok(x) =>
            match pick(None)
                Ok(y) => (x.unwrap_or(40) + y.unwrap_or(70)) as i32
                Err(_) => 101
        Err(_) => 100
""",
        76,
    ),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_try_of_an_enum_payload(run_with, name, compiler):
    program, expected = PROGRAMS[name]
    assert run_with(compiler, name, program) == expected
