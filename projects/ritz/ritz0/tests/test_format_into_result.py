"""AGAST #6539: format_into does not drop a Result-returning sink's failure.

THE GAP

`format_into(sink, "...")` appended each piece through
`sink.push_bytes(data)` and discarded what it returned, so a Writer that ran
out of room lost the error and every piece after it was still pushed.

THE RULE (LANGUAGE_SPEC §2.6)

When the sink's `push_bytes` returns `Result<(), E>`, each push is checked
as it is made: the first `Err` stops the call (nothing after it is
appended) and is the call's value, else `Ok(())`. `?` takes it like any
Result. A sink whose `push_bytes` returns nothing or a bool (String,
Vec<u8>, GrowBuf) keeps the statement form: no value.

ORACLE

One package per compiler; `main` returns how many checks failed and names
each on stderr.
"""

import subprocess

import pytest

from test_format_into import _build

pytestmark = [pytest.mark.integration]

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

PROGRAM = """\
import ritzlib.errno
import ritzlib.fmt
import ritzlib.string

fn fill(w: @&Writer, n: i64) -> Result<(), FmtError>
    format_into(w, "abc{n}d")?
    Ok(())

# The errno a fill failed with, 0 for Ok, -1 for BadSpec.
fn code_of(r: Result<(), FmtError>) -> i32
    match r
        Ok(_) => 0
        Err(e) => match e
            Io(errno) => errno.code()
            BadSpec => -1

fn fail(what: StrView) -> i32
    eprintln("FAIL {what}")
    1

pub fn main() -> i32
    var bad: i32 = 0

    var room: [16]u8
    var big: Writer = span_writer(Span<u8> { ptr: @room[0] as *u8, len: 16 })
    if code_of(fill(@&big, 7)) != 0
        bad += fail("ok: not Ok")
    if not big.view().eq("abc7d")
        bad += fail("ok: wrong text")

    # "abc" fits, "77" is NoSpc, and "d" after it, which would fit, is
    # never pushed.
    var four: [4]u8
    var w: Writer = span_writer(Span<u8> { ptr: @four[0] as *u8, len: 4 })
    if code_of(fill(@&w, 77)) != 28
        bad += fail("full: not NoSpc")
    if w.len() != 3
        bad += fail("full: pushed past the failure")

    # The value without `?`: the call itself is the Result.
    var one: [1]u8
    var w1: Writer = span_writer(Span<u8> { ptr: @one[0] as *u8, len: 1 })
    let r: Result<(), FmtError> = format_into(@&w1, "xy")
    if code_of(r) != 28
        bad += fail("value: not NoSpc")

    # A String sink keeps the statement form.
    var s: String = string_new()
    format_into(@&s, "n={7}")
    if not s.as_view().eq("n=7")
        bad += fail("string sink")
    bad
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_format_into_propagates_a_result_sink(tmp_path, compiler):
    proc, exe = _build(compiler, tmp_path, "format_into_result", PROGRAM)
    assert proc.returncode == 0 and exe.exists(), (
        f"{compiler} failed to build:\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")
    run = subprocess.run([str(exe)], capture_output=True, timeout=60, check=False)
    assert run.returncode == 0, f"{compiler}: {run.stderr!r}"
