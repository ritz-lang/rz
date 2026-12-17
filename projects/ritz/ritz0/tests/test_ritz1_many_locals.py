"""A fn's locals have no count past which a compiler stops judging them.

ritz1's emitter keeps a per-fn table of every `let` / `var` and match binding
with the integer type it was written with (narrowing.ritz), read mid-lowering
by `sizeof` and a match scrutinee's narrowing.  A fixed table that fills up
answers "unknown" for every name after it: `sizeof(n)` of a match arm's `n`
over a `u16` read the i64 slot ritz1 keeps every integer in and said 8.

Each program declares FILLER locals first, more than any small fixed table,
so the names that matter come after them.
"""

import pytest

from test_ref_into_value import COMPILERS, _compile, _run

pytestmark = pytest.mark.integration

FILLER = 300


def _main(body):
    """`fn main` with FILLER locals, then `body` (lines, 4-space indented)."""
    filler = "".join(f"    let f{i}: i64 = {i}\n" for i in range(FILLER))
    return "fn main() -> i32\n" + filler + body


# A match arm's binding has the scrutinee's type, a u16.
SIZEOF_BINDING = _main("    let a: u16 = 3\n    match a\n        n =>\n"
                       "            sizeof(n) as i32 * 10 + n as i32\n")


@pytest.mark.parametrize("compiler", COMPILERS)
def test_sizeof_reads_a_binding_after_many_locals(request, tmp_path, compiler):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    assert _run(compiler, tmp_path, "many_locals_sizeof", SIZEOF_BINDING) == 23


# An implicit narrowing is refused wherever the local is declared.
NARROWING = _main("    let w: i64 = 300\n    let n: u8 = w\n    n as i32\n")


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_narrowing_after_many_locals_is_refused(request, tmp_path, compiler):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    comp, ll, _ = _compile(compiler, tmp_path, "many_locals_narrowing", NARROWING)
    out = comp.stdout + comp.stderr
    assert comp.returncode != 0 and not ll.exists(), f"{compiler} accepted it:\n{out[-2000:]}"
    assert f":{FILLER + 3}:" in out and "u8" in out, f"{compiler}:\n{out[-2000:]}"
