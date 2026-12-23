"""Witnesses for opt_inline's reach.

ritz0 and ritz1 give most functions external linkage, and the helpers a hot
loop calls read and write memory: a slice's element, a field. A call keeps
every value the loop carries in memory around it, so such a helper is
spliced in whatever its linkage, unless the linker may replace it (weak).
"""

from __future__ import annotations

import re
from pathlib import Path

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


def test_a_short_function_that_returns_twice_is_inlined(rllvm_bin, tmp_path):
    """Without `alwaysinline`, `@fill` is short and makes no call: its early
    return and its last one meet in a phi in `work`."""
    out = optimize(rllvm_bin, tmp_path, "multi_plain", PRINTF + MULTI.format(attrs="", hint=""))
    assert out["o2"]["stdout"] == b"17\n"
    assert "call" not in objdump(out["o2"]["obj"], "work"), objdump(out["o2"]["obj"], "work")


# `@pick` returns once, after its branches have met: a short body of
# several blocks with one `ret`.
ONE_RETURN = """
define i64 @pick(i64 %n, i64 %limit) {
entry:
  %big = icmp sgt i64 %n, %limit
  br i1 %big, label %cap, label %join
cap:
  %c = sub i64 %limit, 1
  br label %join
join:
  %r = phi i64 [ %c, %cap ], [ %n, %entry ]
  ret i64 %r
}
define i64 @work(i64 %rounds) {
entry:
  br label %loop
loop:
  %k = phi i64 [ 0, %entry ], [ %k1, %loop ]
  %t = phi i64 [ 0, %entry ], [ %t1, %loop ]
  %got = call i64 @pick(i64 %k, i64 7)
  %t1 = add i64 %t, %got
  %k1 = add i64 %k, 1
  %again = icmp slt i64 %k1, %rounds
  br i1 %again, label %loop, label %end
end:
  ret i64 %t1
}
define i32 @main() {
entry:
  %a = call i64 @work(i64 10)
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  ret i32 0
}
"""


def test_a_short_function_of_many_blocks_with_one_return_is_inlined(rllvm_bin, tmp_path):
    """0 + 1 + ... + 7, then 6 twice: a body of branches and a phi with no
    call, inlined without `alwaysinline`."""
    out = optimize(rllvm_bin, tmp_path, "one_return", PRINTF + ONE_RETURN)
    assert out["o2"]["stdout"] == b"40\n"
    assert "call" not in objdump(out["o2"]["obj"], "work"), objdump(out["o2"]["obj"], "work")


def test_a_short_function_that_calls_stays_a_call(rllvm_bin, tmp_path):
    """Without `alwaysinline`, a body of several blocks that calls is not
    copied."""
    calling = ONE_RETURN.replace("  %c = sub i64 %limit, 1\n", "  %c = call i64 @less(i64 %limit)\n", 1)
    calling += "define i64 @less(i64 %x) noinline {\nentry:\n  %y = sub i64 %x, 1\n  ret i64 %y\n}\n"
    text = 'target triple = "x86_64-unknown-linux-gnu"\n' + PRINTF + calling
    obj, status, out = build(rllvm_bin, tmp_path, "calls", text, ["-c", "-O2"])
    assert (status, out) == (0, b"40\n")
    assert "call" in objdump(obj, "work")


# ritz's `x >> n`: a check whose failure prints and exits, then the shift.
CHECKED = """
define void @stop(i64 %code) noinline {
entry:
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %code)
  %f = call i32 @fflush(ptr null)
  call void @_exit(i32 3)
  unreachable
}
declare i32 @fflush(ptr)
declare void @_exit(i32)
define i64 @shifted(i64 %x, i64 %n) {
entry:
  %bad = icmp uge i64 %n, 64
  br i1 %bad, label %fail, label %go
fail:
  call void @stop(i64 %n)
  unreachable
go:
  %r = lshr i64 %x, %n
  ret i64 %r
}
define i64 @work(i64 %x, i64 %rounds) noinline {
entry:
  br label %loop
loop:
  %k = phi i64 [ 0, %entry ], [ %k1, %loop ]
  %t = phi i64 [ 0, %entry ], [ %t1, %loop ]
  %got = call i64 @shifted(i64 %x, i64 %k)
  %t1 = add i64 %t, %got
  %k1 = add i64 %k, 1
  %again = icmp slt i64 %k1, %rounds
  br i1 %again, label %loop, label %end
end:
  ret i64 %t1
}
define i32 @main() {
entry:
  %a = call i64 @work(i64 40, i64 ROUNDS)
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  ret i32 0
}
"""


@pytest.mark.parametrize("rounds, status, want", [(4, 0, b"75\n"), (66, 3, b"64\n")])
def test_a_function_whose_only_call_is_a_failed_checks_is_inlined(rllvm_bin, tmp_path, rounds, status, want):
    """The failure's call comes along, and still ends the program."""
    text = 'target triple = "x86_64-unknown-linux-gnu"\n' + PRINTF + CHECKED.replace("ROUNDS", str(rounds))
    _, got, out = build(rllvm_bin, tmp_path, "checked", text, ["-c", "-O2"])
    assert (got, out) == (status, want)
    linked = tmp_path / f"checked-{Path(rllvm_bin).name}"
    calls = re.findall(r"call\s+\S+ <(\w+)>", objdump(linked, "work"))
    assert calls == ["stop"], calls


# One block, two calls. `alwaysinline` copies it; the calls it makes stay.
ONE_BLOCK_CALLS = """
define void @side(ptr %p) noinline {
entry:
  %v = load i64, ptr %p
  %d = add i64 %v, 1
  store i64 %d, ptr %p
  ret void
}
define void @bump(ptr %p) alwaysinline {
entry:
  call void @side(ptr %p)
  call void @side(ptr %p)
  ret void
}
define i64 @work(ptr %p) {
entry:
  call void @bump(ptr %p)
  %v = load i64, ptr %p
  ret i64 %v
}
@buf = global i64 1
define i32 @main() {
entry:
  %a = call i64 @work(ptr @buf)
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  ret i32 0
}
"""


def test_an_alwaysinline_block_that_calls_is_inlined(rllvm_bin, tmp_path):
    """1 + 1 + 1. The two calls of `@side` stay; `@bump` does not."""
    out = optimize(rllvm_bin, tmp_path, "bump", PRINTF + ONE_BLOCK_CALLS)
    assert out["o2"]["stdout"] == b"3\n"
    body = objdump(out["o2"]["obj"], "work").split("<work>:", 1)[-1]
    assert "bump" not in body, body
    assert body.count("\tcall") == 2, body


def test_eighty_alwaysinline_calls_are_all_inlined(rllvm_bin, tmp_path):
    """Eighty adds. A cap of 64 would leave the tail as calls."""
    body = ["define i64 @inc(i64 %x) alwaysinline {\nentry:\n  %y = add i64 %x, 1\n  ret i64 %y\n}"]
    body.append("define i64 @work() {\nentry:")
    prev = "0"
    for i in range(80):
        body.append(f"  %v{i} = call i64 @inc(i64 {prev})")
        prev = f"%v{i}"
    body.append(f"  ret i64 {prev}\n}}")
    body.append("define i32 @main() {\nentry:\n  %a = call i64 @work()\n"
                "  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)\n  ret i32 0\n}")
    out = optimize(rllvm_bin, tmp_path, "eighty", PRINTF + "\n".join(body) + "\n")
    assert out["o2"]["stdout"] == b"80\n"
    dumped = objdump(out["o2"]["obj"], "work").split("<work>:", 1)[-1]
    assert "\tcall" not in dumped, dumped
    assert "$0x50" in dumped, dumped


# More alwaysinline copies than the heuristic cap of 128. A constant rotate
# count then folds, shift-range check and all. A straight line of several
# hundred is the same fold; it only spends longer in the compiler.
ROTATES = 160


def _rotr32(x: int, n: int) -> int:
    return ((x >> n) | ((x << (32 - n)) & 0xFFFFFFFF)) & 0xFFFFFFFF


def test_alwaysinline_copies_pass_the_heuristic_cap(rllvm_bin, tmp_path):
    """160 constant rotates. The shift-range checks fold; none stay calls."""
    body = ["""
define i32 @rotr(i32 %x, i32 %n) alwaysinline {
entry:
  %wide = icmp uge i32 %n, 32
  br i1 %wide, label %trap, label %shr
trap:
  call void @ovf()
  unreachable
shr:
  %hi = lshr i32 %x, %n
  %gap = sub i32 32, %n
  %back = icmp uge i32 %gap, 32
  br i1 %back, label %trap, label %shl
shl:
  %lo = shl i32 %x, %gap
  %out = or i32 %hi, %lo
  ret i32 %out
}
define void @ovf() {
entry:
  ret void
}
define i32 @work() {
entry:"""]
    prev = "1"
    expect = 1
    for i in range(ROTATES):
        body.append(f"  %v{i} = call i32 @rotr(i32 {prev}, i32 7)")
        prev = f"%v{i}"
        expect = _rotr32(expect, 7)
    body.append(f"  ret i32 {prev}\n}}")
    body.append("define i32 @main() {\nentry:\n  %a = call i32 @work()\n"
                "  %w = zext i32 %a to i64\n"
                "  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)\n  ret i32 0\n}")
    out = optimize(rllvm_bin, tmp_path, "rotates", PRINTF + "\n".join(body) + "\n")
    assert out["o2"]["stdout"] == f"{expect}\n".encode()
    dumped = objdump(out["o2"]["obj"], "work").split("<work>:", 1)[-1]
    assert "\tcall" not in dumped, dumped
    assert "ud2" not in dumped, dumped


# prism's `amount(c, i, default)`: the default when `i` is out of range or
# the parameter is below 1, else the parameter. Called with a literal `i`,
# the copy's first branch folds, and its block then merges with the next.
AMOUNT = """
%Csi = type {i8, i8, [16 x i64], i64}
define i64 @amount(ptr %c, i64 %i, i64 %default) {
entry:
  %neg = icmp slt i64 %i, 0
  br i1 %neg, label %out, label %count
count:
  %np = getelementptr %Csi, ptr %c, i32 0, i32 3
  %n = load i64, ptr %np
  %past = icmp sge i64 %i, %n
  br label %out
out:
  %bad = phi i1 [ true, %entry ], [ %past, %count ]
  br i1 %bad, label %none, label %some
none:
  ret i64 %default
some:
  %ps = getelementptr %Csi, ptr %c, i32 0, i32 2
  %pp = getelementptr [16 x i64], ptr %ps, i64 0, i64 %i
  %p = load i64, ptr %pp
  %low = icmp slt i64 %p, 1
  br i1 %low, label %low_join, label %high
high:
  br label %low_join
low_join:
  %r = phi i64 [ %default, %some ], [ %p, %high ]
  ret i64 %r
}
define i64 @left(ptr %c) {
entry:
  %a = call i64 @amount(ptr %c, i64 0, i64 1)
  ret i64 %a
}
define i32 @main() {
entry:
  %c = alloca %Csi
  %pp = getelementptr %Csi, ptr %c, i32 0, i32 2, i64 0
  store i64 2, ptr %pp
  %np = getelementptr %Csi, ptr %c, i32 0, i32 3
  store i64 1, ptr %np
  %two = call i64 @left(ptr %c)
  store i64 0, ptr %np
  %one = call i64 @left(ptr %c)
  %tens = mul i64 %two, 10
  %both = add i64 %tens, %one
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %both)
  ret i32 0
}
"""


def test_an_inlined_early_return_keeps_the_value_after_it(rllvm_bin, tmp_path):
    """`ESC [ 2 D` moves two columns: with one parameter, 2; with none, the
    default 1."""
    out = optimize(rllvm_bin, tmp_path, "amount", PRINTF + AMOUNT)
    assert out["o2"]["stdout"] == b"21\n"
    assert "call" not in objdump(out["o2"]["obj"], "left"), objdump(out["o2"]["obj"], "left")
