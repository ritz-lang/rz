"""A local bound from a `match` types a generic call's argument, in ritz1.

`var host = match Host.new()` / `Ok(h) => h` / `Err(e) => return e`, then
`run(@&host)` for `fn run<M: Monitor>(m: @&M)`: ritz1's section 4.4 pass
(generic_infer.ritz) typed a let from its initialiser and had no rule for a
`match`, so `host` was untyped, `@&host` bound nothing and ritz1 refused the
call with "can't infer `M` for `run`".  ritz0 types the match from its typing
pass: the first arm that yields a type and doesn't leave decides, and a
variant pattern's payload binding is the variant's payload in the scrutinee's
enum instance.

Each program's exit code is checked on all three compilers (ritz0 the oracle).
"""

import pytest

import test_ritz1_for_header as for_header

# AGAST #2806: each test's rows share one compile per compiler (batching.py).
pytestmark = pytest.mark.batched

compile_with = for_header.compile_with
run_with = for_header.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

HOST = """\
import ritzlib.option { Option }
import ritzlib.result { Result }

pub trait Monitor
    fn tick(self: @&Self) -> i64

struct Host
    n: i64

impl Host
    pub fn new() -> Result<Host, i32>
        Ok(Host { n: 4 })

impl Monitor for Host
    fn tick(self: @&Host) -> i64
        self.n += 1
        self.n

fn run<M: Monitor>(m: @&M) -> i64
    m.tick()

fn make(n: i64) -> Result<Host, i32>
    if n < 0
        return Err(3)
    Ok(Host { n: n })

fn find(n: i64) -> Option<Host>
    if n < 0
        return None
    Some(Host { n: n })

fn host_of(n: i64) -> Host
    Host { n: n }

"""

PROGRAMS = {
    # The report's program: a static method's Result, the Err arm leaving.
    "static_method_result": (
        HOST
        + """pub fn main() -> i32
    var host = match Host.new()
        Ok(h) => h
        Err(e) => return e
    run(@&host) as i32
""",
        5,
    ),
    # A free fn's Result.
    "free_fn_result": (
        HOST
        + """pub fn main() -> i32
    var host = match make(6)
        Ok(h) => h
        Err(e) => return e
    run(@&host) as i32
""",
        7,
    ),
    # An Option: the None arm leaves.
    "option_some": (
        HOST
        + """pub fn main() -> i32
    var host = match find(8)
        Some(x) => x
        None => return 1
    run(@&host) as i32
""",
        9,
    ),
    # The arm that leaves comes first: the second arm types the match.
    "leaving_arm_first": (
        HOST
        + """pub fn main() -> i32
    var host = match make(10)
        Err(e) => return e
        Ok(h) => h
    run(@&host) as i32
""",
        11,
    ),
    # A block arm that leaves, before the arm that has the value.
    "leaving_block_arm_first": (
        HOST
        + """pub fn main() -> i32
    var host = match make(12)
        Err(e) =>
            let code: i32 = e + 1
            return code
        Ok(h) => h
    run(@&host) as i32
""",
        13,
    ),
    # Struct literals of a known type in every arm.
    "struct_literal_arms": (
        HOST
        + """pub fn main() -> i32
    let k: i64 = 2
    var host = match k
        1 => Host { n: 20 }
        _ => Host { n: 14 }
    run(@&host) as i32
""",
        15,
    ),
    # Calls of a known type in every arm.
    "call_arms": (
        HOST
        + """pub fn main() -> i32
    let k: i64 = 1
    var host = match k
        1 => host_of(16)
        _ => host_of(30)
    run(@&host) as i32
""",
        17,
    ),
    # The payload binding itself is a generic call's argument, in its arm.
    "binding_in_arm": (
        HOST
        + """pub fn main() -> i32
    match make(18)
        Ok(h) =>
            var host = h
            run(@&host) as i32
        Err(e) => e
""",
        19,
    ),
    # A block arm's own let is its value.
    "block_arm_let": (
        HOST
        + """pub fn main() -> i32
    var host = match make(20)
        Ok(h) =>
            let g = host_of(h.n)
            g
        Err(e) => return e
    run(@&host) as i32
""",
        21,
    ),
    # A reference from the first arm, then a block arm that leaves: the
    # arm that leaves says nothing of the match's type, wherever it is.
    "reference_then_leaving_block_arm": (
        HOST
        + """fn pick(h: @Host, ok: bool) -> Option<@Host>
    if not ok
        return None
    Some(h)

pub fn main() -> i32
    let base: Host = host_of(22)
    let chosen: @Host = match pick(@base, true)
        Some(found) => found
        None =>
            let code: i32 = 2
            return code
    chosen.n as i32 + 1
""",
        23,
    ),
    # The Err arm reached: the match leaves main with its code.
    "err_leaves": (
        HOST
        + """pub fn main() -> i32
    var host = match make(-1)
        Ok(h) => h
        Err(e) => return e
    run(@&host) as i32 + 100
""",
        3,
    ),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_match_let_types_a_generic_call(run_with, name, compiler):
    program, expected = PROGRAMS[name]
    assert run_with(compiler, name, program) == expected
