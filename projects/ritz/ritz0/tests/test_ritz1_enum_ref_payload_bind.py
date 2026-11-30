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
reads every payload back through `*r` for a reference, a pointer, a `@&`
reference and a user enum's variant, and returns 0 only when the value 7
arrives each way; a wrong type fails the compile or the link, an i64 load
fails to run.
"""

import pytest

import test_ritz1_for_header as for_header

compile_with = for_header.compile_with
run_with = for_header.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1_selfhosted"]

PROGRAM = """\
import ritzlib.option { Option }

enum P
    X(i64)
    Y

fn from_ref(o: Option<@P>) -> Option<P>
    match o
        Some(r) => Some(*r)
        None => None

fn from_ptr(o: Option<*P>) -> Option<P>
    match o
        Some(r) => Some(*r)
        None => None

fn from_refmut(o: Option<@&P>) -> Option<P>
    match o
        Some(r) => Some(*r)
        None => None

enum Holder
    H(@P)
    N

fn from_user(h: Holder) -> Option<P>
    match h
        H(r) => Some(*r)
        N => None

fn value(o: Option<P>) -> i32
    match o
        Some(v) => match v
            X(n) => n as i32
            Y => 0
        None => 1

pub fn main() -> i32
    var p: P = P.X(7)
    if value(from_ref(Some(@p))) != 7
        return 1
    if value(from_ptr(Some(@p))) != 7
        return 2
    if value(from_refmut(Some(@&p))) != 7
        return 3
    if value(from_user(Holder.H(@p))) != 7
        return 4
    0
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_pointer_enum_payload_binds_as_its_enum(run_with, compiler):
    assert run_with(compiler, "enum_ref_payload", PROGRAM) == 0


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
