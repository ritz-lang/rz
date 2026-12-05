"""Witnesses for opt_inline's reach.

ritz0 and ritz1 give most functions external linkage, and the helpers a hot
loop calls read and write memory: a slice's element, a field. A call keeps
every value the loop carries in memory around it, so such a helper is
spliced in whatever its linkage, unless the linker may replace it (weak).
"""

from __future__ import annotations

import pytest

from test_opt import objdump, optimize
from test_regs import build

PRINTF = """
@fmt = private constant [6 x i8] c"%lld\\0A\\00"
declare i32 @printf(ptr, ...)
"""

# `{linkage} @pick` reads p[i] and writes it doubled back; `work` calls it
# for each element and sums what it returns.
MODULE = """
define {linkage} i64 @pick(ptr %p, i64 %i) {{
entry:
  %at = getelementptr i64, ptr %p, i64 %i
  %v = load i64, ptr %at
  %d = shl i64 %v, 1
  store i64 %d, ptr %at
  ret i64 %v
}}
define i64 @work(ptr %p, i64 %n) {{
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
  %s = phi i64 [ 0, %entry ], [ %s1, %loop ]
  %v = call i64 @pick(ptr %p, i64 %i)
  %s1 = add i64 %s, %v
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, %n
  br i1 %more, label %loop, label %done
done:
  ret i64 %s1
}}
@buf = global [4 x i64] [i64 1, i64 2, i64 3, i64 4]
define i32 @main() {{
entry:
  %a = call i64 @work(ptr @buf, i64 4)
  %b = call i64 @work(ptr @buf, i64 4)
  %c = add i64 %a, %b
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %c)
  ret i32 0
}}
"""


@pytest.mark.parametrize("linkage", ["", "internal", "linkonce_odr"])
def test_a_helper_that_reads_and_writes_memory_is_inlined(rllvm_bin, tmp_path, linkage):
    out = optimize(rllvm_bin, tmp_path, f"inline_{linkage or 'external'}",
                   PRINTF + MODULE.format(linkage=linkage))
    assert out["o2"]["stdout"] == b"30\n"
    assert "call" not in objdump(out["o2"]["obj"], "work"), objdump(out["o2"]["obj"], "work")


def test_a_weak_helper_stays_a_call(rllvm_bin, tmp_path):
    """The linker may put another definition in its place."""
    text = 'target triple = "x86_64-unknown-linux-gnu"\n' + PRINTF + MODULE.format(linkage="weak")
    obj, status, out = build(rllvm_bin, tmp_path, "inline_weak", text, ["-c", "-O2"])
    assert (status, out) == (0, b"30\n")
    assert "call" in objdump(obj, "work")


# `@fill` is ritz's [[always_inline]] shape: a loop, an early return and a
# second one. `work` calls it from inside its own loop, whose phis then
# arrive from the block after the inlined body.
MULTI = """
define {attrs} i64 @fill(ptr %p, i64 %n, i64 %limit) {hint}{{
entry:
  %small = icmp slt i64 %n, 1
  br i1 %small, label %none, label %loop
none:
  ret i64 0
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
  %s = phi i64 [ 0, %entry ], [ %s1, %loop ]
  %at = getelementptr i64, ptr %p, i64 %i
  %v = load i64, ptr %at
  %s1 = add i64 %s, %v
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, %n
  br i1 %more, label %loop, label %done
done:
  %big = icmp sgt i64 %s1, %limit
  %r = select i1 %big, i64 %limit, i64 %s1
  ret i64 %r
}}
define i64 @work(ptr %p, i64 %rounds) {{
entry:
  br label %outer
outer:
  %k = phi i64 [ 0, %entry ], [ %k1, %outer ]
  %t = phi i64 [ 0, %entry ], [ %t1, %outer ]
  %got = call i64 @fill(ptr %p, i64 %k, i64 7)
  %t1 = add i64 %t, %got
  %k1 = add i64 %k, 1
  %again = icmp slt i64 %k1, %rounds
  br i1 %again, label %outer, label %end
end:
  ret i64 %t1
}}
@buf = global [4 x i64] [i64 1, i64 2, i64 3, i64 4]
define i32 @main() {{
entry:
  %a = call i64 @work(ptr @buf, i64 5)
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  ret i32 0
}}
"""


@pytest.mark.parametrize("attrs", ["", "internal"])
def test_an_always_inline_function_of_many_blocks_is_inlined(rllvm_bin, tmp_path, attrs):
    """0 + 1 + 3 + 6 + 7 (capped): the early return, the loop and the cap
    each reach the caller's next block with their own value."""
    name = f"multi_{attrs or 'external'}"
    out = optimize(rllvm_bin, tmp_path, name, PRINTF + MULTI.format(attrs=attrs, hint="alwaysinline "))
    assert out["o2"]["stdout"] == b"17\n"
    assert "call" not in objdump(out["o2"]["obj"], "work"), objdump(out["o2"]["obj"], "work")


def test_a_function_of_many_blocks_without_always_inline_stays_a_call(rllvm_bin, tmp_path):
    text = 'target triple = "x86_64-unknown-linux-gnu"\n' + PRINTF + MULTI.format(attrs="", hint="")
    obj, status, out = build(rllvm_bin, tmp_path, "multi_plain", text, ["-c", "-O2"])
    assert (status, out) == (0, b"17\n")
    assert "call" in objdump(obj, "work")
