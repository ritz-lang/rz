"""A match whose value nobody reads joins no phi, down through its arms' blocks.

In a procedure, a match arm whose block ends in an if/else is discarded.
One branch calling a procedure yields the dummy i32, the other a
`print(...)` yields `Result<(), Errno>`; merged, the phi was an
i32 fed a Result and clang refused the IR ("instruction forward referenced
with type 'i32'").

Each row can fail on its own: the procedure's tail match and the statement
match reach the arm on different paths; the branch order and the nested if
each pick a different merge.  (An arm block ending in a match, not an if,
already merged nothing: its match tolerates arms of mixed types.)
"""

import os
import subprocess
from pathlib import Path

import pytest

import fast_link

from ritz0_inproc import run_ritz0
from test_ritz1_for_header import library_objects

RITZ_ROOT = Path(__file__).resolve().parents[2]

PRELUDE = """\
import ritzlib.io
import ritzlib.result { Result }

fn pick(n: i64) -> Result<i64, i64>
    if n > 0 then Ok(n) else Err(n)

fn report(e: i64)
    print("r {e}\\n")

"""

MAIN = """
pub fn main() -> i32
    f(1)
    f(-1)
    f(-9)
    0
"""

PROGRAMS = {
    # The procedure's tail is the match: unit call first, print second.
    "tail_match_call_then_print": ("""\
fn f(n: i64)
    match pick(n)
        Ok(_) => print("ok\\n")
        Err(e) =>
            if n < -5
                report(e)
            else
                print("err {e}\\n")
""", "ok\nerr -1\nr -9\n"),
    # The other branch order.
    "tail_match_print_then_call": ("""\
fn f(n: i64)
    match pick(n)
        Ok(_) => print("ok\\n")
        Err(e) =>
            if n >= -5
                print("err {e}\\n")
            else
                report(e)
""", "ok\nerr -1\nr -9\n"),
    # A statement match, not the tail: its arm's block is still unread.
    "statement_match": ("""\
fn f(n: i64)
    match pick(n)
        Ok(_) => print("ok\\n")
        Err(e) =>
            if n < -5
                report(e)
            else
                print("err {e}\\n")
    print(".\\n")
""", "ok\n.\nerr -1\n.\nr -9\n.\n"),
    # An else-if chain: the inner if is unread too.
    "nested_if": ("""\
fn f(n: i64)
    match pick(n)
        Ok(_) => report(n)
        Err(e) =>
            if n < -5
                report(e)
            else if n < 0
                print("err {e}\\n")
            else
                report(0)
""", "r 1\nerr -1\nr -9\n"),
}


def _run(tmp_path: Path, name: str, program: str) -> str:
    """Compile `program` with ritz0, link it, run it, return its stdout."""
    src = tmp_path / f"{name}.ritz"
    src.write_text(PRELUDE + program + MAIN)
    ll = tmp_path / f"{name}.ll"
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    comp = run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    assert comp.returncode == 0 and ll.exists(), (
        f"ritz0 failed to compile {name}:\n{comp.stdout[-2000:]}\n{comp.stderr[-2000:]}"
    )
    exe = tmp_path / name
    # ritzlib.io's print reports through ritzlib.errno, a separate unit,
    # with what errno itself calls.
    errno = library_objects("ritz0", None, ("errno", "sys", "fmt/digits", "ascii", "stdout_buffer",
                                              "strview", "str"))
    link = fast_link.clang(["clang", str(ll), *errno, "-o", str(exe), "-nostdlib"],
                           cwd=tmp_path, capture_output=True, text=True)
    assert link.returncode == 0, (
        f"ritz0 emitted IR that would not link ({name}):\n{link.stderr[-2000:]}"
    )
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0
    return run.stdout


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_unread_arm_tail_merges_nothing(tmp_path, name):
    program, expected = PROGRAMS[name]
    assert _run(tmp_path, name, program) == expected
