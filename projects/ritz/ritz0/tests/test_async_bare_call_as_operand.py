"""An async fn or method called without `await`, where its value is used.

`match reply.rest()` with `Ok` / `Err` arms, `rest` an async method: the
call builds a future (LANGUAGE_SPEC §16.2) and the arms want the method's
result.  ritz0 refused it, but for what the future is not ("a variant
pattern needs an enum scrutinee", "if condition must be bool, got a struct
or enum", "Try operator requires a Result or an Option"), which does not
say that an `await` is missing.  Where the call's value is used at once (a
`match`'s scrutinee, an `if` or `while` condition, an operand, a receiver,
a field's base, `?`'s operand) the refusal is now the bare call's own, at
the call, as ritz1 gives it.

Where the future meets a declared type instead (a typed `let`, a
parameter, a return type) the refusal already names the future, and is
unchanged; a future held in an untyped `var` and awaited later is accepted.
"""

from __future__ import annotations

import os
import subprocess
from functools import partial

import pytest

import fast_link
from ritz0_inproc import run_ritz0
from test_imported_async_fn import RITZ_ROOT
from test_table_rows import assert_checks

pytestmark = pytest.mark.integration

HEAD = """\
struct Reply
    n: i32

impl Reply
    async fn rest(self: @&Reply) -> Result<i32, i32>
        Ok(self.n)

    async fn flag(self: @&Reply) -> bool
        self.n > 0

async fn free(n: i32) -> Result<i32, i32>
    Ok(n)

async fn truth(n: i32) -> bool
    n > 0

fn take(r: Result<i32, i32>) -> i32
    match r
        Ok(v) => v
        Err(e) => e

"""

REPORTED = """\
import ritzlib.result { Result }
import ritzlib.string { String, string_from }

struct Reply
    n: i32

impl Reply
    pub async fn rest(self: @&Reply) -> Result<String, i32>
        Ok(string_from("slow down"))

fn main() -> i32
    var reply: Reply = Reply { n: 1 }
    match reply.rest()
        Ok(body) =>
            return (body.len() as i32) - 9
        Err(_) =>
            return 1
"""

HELD = HEAD + """\
fn main() -> i32
    var reply: Reply = Reply { n: 1 }
    var running = free(1)
    let a: i32 = take(await running)
    var other = reply.rest()
    let b: i32 = take(await other)
    a + b - 2
"""

# name: (program, the refusal)
REFUSED = {
"a_method_in_a_plain_fn": (HEAD + """\
fn main() -> i32
    var reply: Reply = Reply { n: 1 }
    match reply.rest()
        Ok(v) => v - 1
        Err(_) => 1
""",
    "calling async fn `rest` without `await` builds its future and drops it; its body never runs: write `await reply.rest(...)`"),
"a_fn_in_an_async_fn": (HEAD + """\
async fn outer() -> i32
    match free(1)
        Ok(v) => v - 1
        Err(_) => 1

fn main() -> i32
    await outer()
""",
    "calling async fn `free` without `await` builds its future and drops it; its body never runs: write `await free(...)`"),
"a_match_that_is_a_value": (HEAD + """\
fn main() -> i32
    var reply: Reply = Reply { n: 1 }
    let got: i32 = match reply.rest()
        Ok(v) => v - 1
        Err(_) => 1
    got
""",
    "calling async fn `rest` without `await` builds its future and drops it; its body never runs: write `await reply.rest(...)`"),
"a_fn_in_a_plain_fn": (HEAD + """\
fn main() -> i32
    match free(1)
        Ok(v) => v - 1
        Err(_) => 1
""",
    "calling async fn `free` without `await` builds its future and drops it; its body never runs: write `await free(...)`"),
"an_if_condition_method": (HEAD + """\
fn main() -> i32
    var reply: Reply = Reply { n: 1 }
    if reply.flag()
        return 0
    1
""",
    "calling async fn `flag` without `await` builds its future and drops it; its body never runs: write `await reply.flag(...)`"),
"an_if_condition_fn": (HEAD + """\
fn main() -> i32
    if truth(1)
        return 0
    1
""",
    "calling async fn `truth` without `await` builds its future and drops it; its body never runs: write `await truth(...)`"),
"try_of_a_method": (HEAD + """\
fn inner() -> Result<i32, i32>
    var reply: Reply = Reply { n: 1 }
    let v: i32 = reply.rest()?
    Ok(v)

fn main() -> i32
    take(inner()) - 1
""",
    "calling async fn `rest` without `await` builds its future and drops it; its body never runs: write `await reply.rest(...)`"),
"try_of_a_fn": (HEAD + """\
fn inner() -> Result<i32, i32>
    let v: i32 = free(1)?
    Ok(v)

fn main() -> i32
    take(inner()) - 1
""",
    "calling async fn `free` without `await` builds its future and drops it; its body never runs: write `await free(...)`"),
"an_operand_of_and": (HEAD + """\
fn main() -> i32
    var reply: Reply = Reply { n: 1 }
    if reply.flag() and truth(1)
        return 0
    1
""",
    "calling async fn `truth` without `await` builds its future and drops it; its body never runs: write `await truth(...)`"),
"a_receiver": (HEAD + """\
fn main() -> i32
    var reply: Reply = Reply { n: 1 }
    if reply.rest().is_ok()
        return 0
    1
""",
    "calling async fn `rest` without `await` builds its future and drops it; its body never runs: write `await reply.rest(...)`"),
"a_field_base": (HEAD + """\
struct Pair
    a: i32

async fn pair() -> Pair
    Pair { a: 0 }

fn main() -> i32
    pair().a
""",
    "calling async fn `pair` without `await` builds its future and drops it; its body never runs: write `await pair(...)`"),
"a_typed_let_method": (HEAD + """\
fn main() -> i32
    var reply: Reply = Reply { n: 1 }
    let r: Result<i32, i32> = reply.rest()
    take(r) - 1
""",
    "is an async fn call, which without `await` is its future: write `await reply.rest(...)`"),
"a_typed_let_fn": (HEAD + """\
fn main() -> i32
    let r: Result<i32, i32> = free(1)
    take(r) - 1
""",
    "but its initialiser is a `free$Future`"),
"an_argument_fn": (HEAD + """\
fn main() -> i32
    take(free(1)) - 1
""",
    "but its argument is a `free$Future`"),
"a_return_value": (HEAD + """\
fn sync() -> Result<i32, i32>
    free(1)

fn main() -> i32
    take(sync()) - 1
""",
    "but its return value is a `free$Future`"),
"reported": (REPORTED,
    "calling async fn `rest` without `await` builds its future and drops it; its body never runs: write `await reply.rest(...)`"),
}


def _compile(tmp_path, program):
    (tmp_path / "main.ritz").write_text(program)
    return run_ritz0(["main.ritz", "-o", str(tmp_path / "main.ll")], cwd=tmp_path,
                     env=dict(os.environ, RITZ_PATH=str(RITZ_ROOT)), timeout=300)


def test_a_bare_async_call_used_as_a_value_is_refused(tmp_path):
    def check(name):
        program, refusal = REFUSED[name]
        work = tmp_path / name
        work.mkdir()
        proc = _compile(work, program)
        assert proc.returncode != 0, proc.stdout
        assert refusal in proc.stderr, proc.stderr
        assert not (work / "main.ll").exists()

    assert_checks("ritz0", {name: partial(check, name) for name in sorted(REFUSED)})


def test_a_held_future_awaited_later_is_accepted(tmp_path):
    proc = _compile(tmp_path, HELD)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    exe = tmp_path / "main"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", str(tmp_path / "main.ll"),
                            "-o", str(exe), "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode == 0
