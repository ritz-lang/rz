"""%xmm0 keeps a 16-byte result for the next instruction that reads it.

A frame slot is shared by values that are not live together, and a vector is
often copied into its slot through the integer registers. So what %xmm0 holds
is a value, never "the slot it was stored to last".
"""

from __future__ import annotations

import re

import pytest

from test_opt import objdump
from test_regs import HEAD, PRINTF, same_as_clang

LEVELS = ["-O0", "-O1", "-O2"]

MAIN = """
@a = global [4 x i32] [i32 1, i32 2, i32 3, i32 4], align 16
@b = global [4 x i32] [i32 50, i32 60, i32 70, i32 80], align 16
@c = global [4 x i32] [i32 900, i32 800, i32 700, i32 600], align 16
define void @show(ptr %p) noinline {
entry:
  %h = getelementptr i64, ptr %p, i64 1
  %lo = load i64, ptr %p
  %hi = load i64, ptr %h
  %p0 = call i32 (ptr, ...) @printf(ptr @fmt, i64 %lo)
  %p1 = call i32 (ptr, ...) @printf(ptr @fmt, i64 %hi)
  ret void
}
define i32 @main() {
entry:
  call void @work(ptr @a, ptr @b, ptr @c)
  call void @show(ptr @a)
  call void @show(ptr @b)
  call void @show(ptr @c)
  ret i32 0
}
"""


# `%sum` takes the first slot, which `%x` has left, and dies at its store. `%y`,
# copied in through the integer registers, takes that slot next. `{op}` is what
# loads `%y` into %xmm0.
REUSED = """
define void @work(ptr %a, ptr %b, ptr %c) noinline {{
entry:
  %x = load <4 x i32>, ptr %a, align 1
  %k = load <4 x i32>, ptr %b, align 1
  %n = add <4 x i32> %x, %k
  %sum = add <4 x i32> %n, %n
  store <4 x i32> %sum, ptr %a, align 1
  %y = load {ty}, ptr %c, align 1
  %z = load {ty}, ptr %a, align 1
  {op}
  ret void
}}
"""
STORE = "\n  store <4 x i32> %out, ptr %b, align 1"
READERS = {
    "xor": ("<4 x i32>", "%out = xor <4 x i32> %y, %z" + STORE),
    "sub": ("<4 x i32>", "%out = sub <4 x i32> %y, %z" + STORE),
    "mul": ("<4 x i32>", "%out = mul <4 x i32> %y, %z" + STORE),
    "psadbw": (
        "<16 x i8>",
        "%out = call <2 x i64> @llvm.x86.sse2.psad.bw(<16 x i8> %y, <16 x i8> %z)\n"
        "  store <2 x i64> %out, ptr %b, align 1",
    ),
}
PSADBW = "declare <2 x i64> @llvm.x86.sse2.psad.bw(<16 x i8>, <16 x i8>)\n"


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("reader", READERS)
def test_a_value_that_reuses_a_slot_is_loaded(rllvm_bin, tmp_path, reader, level):
    ty, op = READERS[reader]
    same_as_clang(rllvm_bin, tmp_path, reader, HEAD + PRINTF + PSADBW + REUSED.format(ty=ty, op=op) + MAIN, level)


CHAIN = """
define void @work(ptr %a, ptr %b, ptr %c) noinline {
entry:
  %x = load <4 x i32>, ptr %a, align 1
  %k = load <4 x i32>, ptr %b, align 1
  %sum = add <4 x i32> %x, %k
  %mix = xor <4 x i32> %sum, %k
  %out = sub <4 x i32> %mix, %x
  store <4 x i32> %out, ptr %c, align 1
  ret void
}
"""


def test_a_chain_of_vector_ops_stays_in_xmm0(rllvm_bin, tmp_path):
    work = objdump(same_as_clang(rllvm_bin, tmp_path, "chain", HEAD + PRINTF + CHAIN + MAIN), "work")
    assert len(re.findall(r"movdqu\s+-?0x\w+\(%rbp\),%xmm0", work)) == 1, work


# `%sum` is read twice: the first reader overwrites %xmm0.
TWICE = """
define void @work(ptr %a, ptr %b, ptr %c) noinline {
entry:
  %x = load <4 x i32>, ptr %a, align 1
  %k = load <4 x i32>, ptr %b, align 1
  %sum = add <4 x i32> %x, %k
  %mix = xor <4 x i32> %sum, %k
  %out = sub <4 x i32> %sum, %mix
  store <4 x i32> %mix, ptr %b, align 1
  store <4 x i32> %out, ptr %c, align 1
  ret void
}
"""


@pytest.mark.parametrize("level", LEVELS)
def test_the_op_that_reads_xmm0_overwrites_it(rllvm_bin, tmp_path, level):
    same_as_clang(rllvm_bin, tmp_path, "twice", HEAD + PRINTF + TWICE + MAIN, level)


# `%sum` is in %xmm0 when `{between}` writes that register, and is read after.
CLOBBERED = """
@one = global double 1.5
define void @other() noinline {{
entry:
  %v = load <4 x i32>, ptr @c, align 1
  %w = add <4 x i32> %v, %v
  store <4 x i32> %w, ptr @c, align 1
  ret void
}}
define void @work(ptr %a, ptr %b, ptr %c) noinline {{
entry:
  %x = load <4 x i32>, ptr %a, align 1
  %k = load <4 x i32>, ptr %b, align 1
  %sum = add <4 x i32> %x, %k
  {between}
  %out = xor <4 x i32> %sum, %k
  store <4 x i32> %out, ptr %a, align 1
  ret void
}}
"""
BETWEEN = {
    "call": "call void @other()",
    "float": "%d = load double, ptr @one\n  %e = fadd double %d, %d\n  store double %e, ptr @one",
    "vector": "%n = sub <4 x i32> %k, %x\n  store <4 x i32> %n, ptr %c, align 1",
    # %read follows %entry in the text, and %later runs in between.
    "block": """br label %later
read:
  %out0 = sub <4 x i32> %sum, %k
  store <4 x i32> %out0, ptr %b, align 1
  br label %last
later:
  %n = sub <4 x i32> %k, %x
  store <4 x i32> %n, ptr %c, align 1
  br label %read
last:""",
}


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("between", BETWEEN)
def test_a_value_is_reloaded_after_xmm0_is_written(rllvm_bin, tmp_path, between, level):
    text = HEAD + PRINTF + CLOBBERED.format(between=BETWEEN[between]) + MAIN
    same_as_clang(rllvm_bin, tmp_path, between, text, level)
