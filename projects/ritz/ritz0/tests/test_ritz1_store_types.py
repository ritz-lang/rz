"""AGAST #5381: every store ritz1 emits has its value type equal to its
pointee's — no `store %T` ever reaches clang.

A store through a `*T` field of a monomorphised instance must be typed from
the substituted field, never from the generic template.  The template's `T`
is not a type, so `store %T %v` is invalid IR, and typing the store from the
value is how one got there: `ptr_read<T>(..)` returned the parameter, not what
the instance returns.

The corpus lives in ritz1/tests/corpus/store_types and runs on all three
compilers.  The IR check is independent of the fix: it reads what ritz1
emitted and fails on a store whose type is undefined, or on a scalar store
into a slot the module declares as a named struct.
"""

import re
from pathlib import Path

import pytest

import test_ritz1_for_header as for_header

compile_with = for_header.compile_with
run_with = for_header.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1_selfhosted"]
RITZ1S = ["ritz1_bootstrap", "ritz1_selfhosted"]

CORPUS = (
    Path(__file__).resolve().parents[2]
    / "ritz1" / "tests" / "corpus" / "store_types"
)


def programs() -> dict[str, str]:
    return {p.stem: p.read_text() for p in sorted(CORPUS.glob("*.ritz"))}


def _split_fields(text: str) -> list[str]:
    """The top-level comma-separated members of an LLVM struct body."""
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch in "[{(":
            depth += 1
        elif ch in "]})":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


class _Module:
    """The named types and the type a GEP or alloca selects in one .ll file."""

    def __init__(self, ir: str):
        self.types: dict[str, list[str]] = {}
        for line in ir.splitlines():
            m = re.match(r"^(%[\w.$]+) = type \{(.*)\}$", line.strip())
            if m:
                body = m.group(2)
                self.types[m.group(1)] = _split_fields(body) if body.strip() else []

    def select(self, ty: str, index: int):
        while ty in self.types:
            ty = "{%s}" % ",".join(self.types[ty])
        m = re.match(r"\[(\d+) x (.*)\]$", ty)
        if m:
            return m.group(2)
        if ty.startswith("{") and ty.endswith("}"):
            fields = _split_fields(ty[1:-1])
            if index < len(fields):
                return fields[index]
        return ty


def typed_store_offenders(ir: str) -> list[str]:
    """Every store in `ir` whose type does not match the slot it writes.

    Flags a `store %X` whose `%X = type` the module never declares (the
    template's `T`), and any store of one type into a slot the module
    declares as a named struct of another — `store i64` over a `%struct`.
    """
    module = _Module(ir)
    bad: list[str] = []
    slots: dict[str, str] = {}
    for lineno, line in enumerate(ir.splitlines(), 1):
        s = line.strip()
        if s.startswith("define"):
            slots = {}
            continue
        m = re.match(r"(%\.\d+) = alloca (%\S+?)(?:,.*)?$", s)
        if m:
            slots[m.group(1)] = m.group(2)
            continue
        m = re.match(
            r"(%\.\d+) = getelementptr (?:inbounds )?(%\S+), ptr (%\S+)"
            r"((?:, (?:i32|i64) -?\d+)*)(?:,.*)?$",
            s,
        )
        if m:
            ty = m.group(2)
            for index in re.findall(r"(?:i32|i64) (-?\d+)", m.group(4))[1:]:
                ty = module.select(ty, int(index))
            slots[m.group(1)] = ty
            continue
        m = re.match(r"store (\S+) ([^,]+), ptr (%\.\d+)$", s)
        if not m:
            continue
        store_ty, slot_ty = m.group(1), slots.get(m.group(3))
        if store_ty.startswith("%") and store_ty not in module.types:
            bad.append(f"line {lineno}: store of undefined type {store_ty}: {s}")
        if slot_ty is not None and slot_ty.startswith("%") and store_ty != slot_ty:
            bad.append(
                f"line {lineno}: {store_ty} into {slot_ty} slot: {s}"
            )
    return bad


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(programs()))
def test_the_corpus_runs_on_every_compiler(run_with, compiler, name):
    assert run_with(compiler, name, programs()[name]) == 0


@pytest.mark.integration
@pytest.mark.parametrize("compiler", RITZ1S)
@pytest.mark.parametrize("name", sorted(programs()))
def test_ritz1_ir_has_no_mistyped_store(compile_with, compiler, name):
    comp, ll, _ = compile_with(compiler, name, programs()[name])
    assert comp.returncode == 0, comp.stdout[-2000:] + comp.stderr[-2000:]
    offenders = typed_store_offenders(ll.read_text())
    assert not offenders, "\n".join(offenders)


def test_the_check_rejects_the_store_this_ticket_removed():
    # `store %T`: the template's type parameter, which the module never
    # declares.  A scalar store over a `%struct` slot is the other half.
    bad = """\
%S = type {%Other}
%Other = type {i64}
define i64 @f(i64 %.2) {
entry:
  %.1 = alloca %S
  %.3 = getelementptr %S, ptr %.1, i32 0, i32 0
  store i64 %.2, ptr %.3
  store %T %.2, ptr %.1
  ret i64 %.2
}
"""
    offenders = typed_store_offenders(bad)
    assert any("undefined type %T" in o for o in offenders), offenders
    assert any("%Other" in o for o in offenders), offenders


def test_every_corpus_program_is_exercised():
    assert programs(), f"no corpus programs in {CORPUS}"
