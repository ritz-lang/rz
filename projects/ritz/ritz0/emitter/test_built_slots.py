"""When a large value built in a slot of its own may move to its consumer's.

_BuiltSlot / _retarget_slot (emitter_llvmlite.py): every instruction naming the
slot is rewritten, and a value something has read stays where it is.
"""

import sys
from pathlib import Path

import pytest
from llvmlite import ir

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from emitter_llvmlite import LLVMEmitter, _SretAwareBuilder  # noqa: E402

I32 = ir.IntType(32)
I64 = ir.IntType(64)
ZERO = ir.Constant(I32, 0)
SEVEN = ir.Constant(I64, 7)


@pytest.fixture
def em():
    """An emitter in the entry block of an empty function."""
    em = LLVMEmitter()
    em.module = ir.Module(context=ir.Context())
    em.current_fn = ir.Function(em.module, ir.FunctionType(ir.VoidType(), []), "f")
    em.builder = _SretAwareBuilder(em.current_fn.append_basic_block("entry"), em)
    return em


def _struct(em, name, *elements, packed=False):
    ty = em.module.context.get_identified_type(f"struct.{name}")
    ty.packed = packed
    ty.set_body(*elements)
    return ty


def _built(em, ty, slot_name="tmp"):
    """A %ty whose first i64 is 7: (its slot, its value)."""
    slot = em.builder.built_slot(ty, slot_name)
    em.builder.store(SEVEN, em.builder.gep(slot, [ZERO, ZERO, ZERO], inbounds=True))
    return slot, em.builder.built_value(slot)


def _body(em):
    return str(em.current_fn)


def test_an_unread_value_moves_whole(em):
    big = _struct(em, "Big", ir.ArrayType(I64, 40))
    dest = em.builder.alloca(big, name="dest")
    _, value = _built(em, big)
    assert em._retarget_slot(value, dest)
    assert '%"tmp"' not in _body(em)
    assert 'getelementptr inbounds %"struct.Big", %"struct.Big"* %"dest"' in _body(em)
    assert "load" not in _body(em)


def test_a_value_something_read_stays(em):
    big = _struct(em, "Big", ir.ArrayType(I64, 40), I64)
    dest = em.builder.alloca(big, name="dest")
    _, value = _built(em, big)
    em.builder.extract_value(value, 1)
    before = _body(em)
    assert not em._retarget_slot(value, dest)
    assert _body(em) == before


def test_a_value_moves_once(em):
    big = _struct(em, "Big", ir.ArrayType(I64, 40))
    first, second = (em.builder.alloca(big, name=n) for n in ("first", "second"))
    _, value = _built(em, big)
    assert em._retarget_slot(value, first)
    assert not em._retarget_slot(value, second)


def test_a_value_moved_into_a_built_slot_moves_on_with_it(em):
    big = _struct(em, "Big", ir.ArrayType(I64, 40))
    dest = em.builder.alloca(big, name="dest")
    outer = em.builder.built_slot(big, "outer")
    _, value = _built(em, big)
    assert em._retarget_slot(value, outer)
    assert em._retarget_slot(em.builder.built_value(outer), dest)
    assert '%"tmp"' not in _body(em) and '%"outer"' not in _body(em)


def test_a_value_is_not_moved_into_a_packed_struct(em):
    big = _struct(em, "Big", ir.ArrayType(I64, 40))
    tight = _struct(em, "Tight", ir.IntType(8), big, packed=True)
    dest = em.builder.alloca(tight, name="dest")
    field = em.builder.gep(dest, [ZERO, ir.Constant(I32, 1)])
    _, value = _built(em, big)
    assert not em._retarget_slot(value, field)
