"""AGAST #5341: a match binding over `Option<@Enum>` is that enum, not an i64.

`Option<@T>` / `Option<*T>` spell their payload's argument `ref_T` / `ptr_T`,
and the emitter binds the match arm's name as a pointer local so `*r` loads
`%T`.  It accepted the payload's T only when `T` named a struct
(`is_concrete_payload_type(.., 0)`), so for an enum the arm fell back to the
scalar `i64` binding: `*r` loaded an i64, and the next use of the value —
`Some(*r)` for the ticket's `Arena<Node>.get`+`match` — stored an i64 into a
`%Node` slot, which clang rejects:

    store %Node %.18, ptr %.21
      error: '%.18' defined with type 'i64' but expected '%Node = ...'

The same shape on a struct was correct, which is what hid it.  The program
that reads each such payload back on the three compilers is a row of
test_match_mut_ref_scrutinee.py.
"""

import pytest

import test_ritz1_for_header as for_header

compile_with = for_header.compile_with

# The deref itself must load the enum, so a regression names the wrong LLVM
# type here rather than only at the next store.
IR_PROGRAM = """\
import ritzlib.option { Option }

enum P
    X(i64)
    Y

fn copy(o: Option<@P>) -> Option<P>
    match o
        Some(r) => Some(*r)
        None => None

pub fn main() -> i32
    var p: P = P.X(7)
    match copy(Some(@p))
        Some(_) => 0
        None => 1
"""


@pytest.mark.integration
def test_deref_of_enum_ref_payload_loads_the_enum(compile_with, tmp_path):
    comp, ll, _ = compile_with("ritz1_bootstrap", "enum_ref_ir", IR_PROGRAM)
    assert comp.returncode == 0, comp.stdout[-2000:] + comp.stderr[-2000:]
    ir = ll.read_text()
    start = ir.find("define %Option$P @copy")
    assert start >= 0, ir
    body = ir[start : ir.find("\n}\n", start)]
    assert "load %P, ptr" in body, body
