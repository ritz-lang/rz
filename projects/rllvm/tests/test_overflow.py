"""Witnesses for opt_overflow: checked add and subtract without a call.

ritz checks every `+` and `-` with llvm.{s,u}{add,sub}.with.overflow. At -O1
and above rllvm rewrites each one whose result is read field by field into
the plain operation and a compare (DESIGN.md "Optimization bar"). The sums
and flags on edge values must be clang's, at each width and with a constant
on either side, and a checked loop must cost no more stack traffic than the
same loop unchecked.
"""

from __future__ import annotations

import pytest

from test_opt import objdump, optimize
from test_regs import build, stack_operands

PRINT2 = """
@fmt2 = private constant [11 x i8] c"%lld %lld\\0A\\00"
declare i32 @printf(ptr, ...)
"""

OPS = ("sadd", "uadd", "ssub", "usub", "smul", "umul")


def edges(bits: int) -> list[int]:
    top = 1 << (bits - 1)
    return [0, 1, -1, 2, -top, top - 1, -top + 1, top - 2]


def checked(name: str, op: str, bits: int, a: str, b: str, params: str) -> str:
    """`name(params)` prints `a op b` sign-extended and its flag."""
    t = f"i{bits}"
    widen = f"sext {t} %s to i64" if bits < 64 else "add i64 %s, 0"
    return f"""
define void @{name}({params}) {{
entry:
  %r = call {{{t}, i1}} @llvm.{op}.with.overflow.{t}({t} {a}, {t} {b})
  %s = extractvalue {{{t}, i1}} %r, 0
  %o = extractvalue {{{t}, i1}} %r, 1
  %s64 = {widen}
  %o64 = zext i1 %o to i64
  %p = call i32 (ptr, ...) @printf(ptr @fmt2, i64 %s64, i64 %o64)
  ret void
}}
"""


def module(bits: int) -> str:
    """Every op on every pair of edge values; each edge as a constant on
    the right of a signed add or subtract and of either multiply, and on
    the left of an add."""
    t = f"i{bits}"
    vals = edges(bits)
    text = PRINT2
    calls = []
    for op in OPS:
        text += f"declare {{{t}, i1}} @llvm.{op}.with.overflow.{t}({t}, {t})\n"
        text += checked(f"{op}_vv", op, bits, "%a", "%b", f"{t} %a, {t} %b")
        calls += [f"call void @{op}_vv({t} {x}, {t} {y})" for x in vals for y in vals]
    for op in ("sadd", "ssub", "smul", "umul"):
        for i, c in enumerate(vals):
            text += checked(f"{op}_vc{i}", op, bits, "%a", str(c), f"{t} %a")
            calls += [f"call void @{op}_vc{i}({t} {x})" for x in vals]
    for i, c in enumerate(vals):
        text += checked(f"sadd_cv{i}", "sadd", bits, str(c), "%b", f"{t} %b")
        calls += [f"call void @sadd_cv{i}({t} {y})" for y in vals]
    body = "\n  ".join(calls)
    return text + f"""
define i32 @main() {{
entry:
  {body}
  ret i32 0
}}
"""


@pytest.mark.parametrize("bits", [8, 32, 64])
def test_checked_sums_and_flags_match_clang(rllvm_bin, tmp_path, bits):
    out = optimize(rllvm_bin, tmp_path, f"checked{bits}", module(bits))
    assert "llvm." not in objdump(out["o2"]["obj"])


# A counted loop summing `i`, its two adds `{add}`: either the checked
# calls ritz writes, each trapping on overflow, or plain adds.
LOOP = """
declare {{i64, i1}} @llvm.sadd.with.overflow.i64(i64, i64)
declare void @llvm.trap()
@fmt = private constant [6 x i8] c"%lld\\0A\\00"
declare i32 @printf(ptr, ...)
define i64 @work(i64 %n) {{
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %next ]
  %s = phi i64 [ 0, %entry ], [ %s1, %next ]
{add}
done:
  ret i64 %s1
}}
define i32 @main() {{
entry:
  %r = call i64 @work(i64 100000)
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}}
"""

CHECKED = """
  %r = call {i64, i1} @llvm.sadd.with.overflow.i64(i64 %s, i64 %i)
  %s1 = extractvalue {i64, i1} %r, 0
  %o = extractvalue {i64, i1} %r, 1
  br i1 %o, label %trap, label %count
trap:
  call void @llvm.trap()
  unreachable
count:
  %q = call {i64, i1} @llvm.sadd.with.overflow.i64(i64 %i, i64 1)
  %i1 = extractvalue {i64, i1} %q, 0
  %oq = extractvalue {i64, i1} %q, 1
  br i1 %oq, label %trap2, label %next
trap2:
  call void @llvm.trap()
  unreachable
next:
  %more = icmp slt i64 %i1, %n
  br i1 %more, label %loop, label %done
"""

PLAIN = """
  %s1 = add i64 %s, %i
  %i1 = add i64 %i, 1
  br label %next
next:
  %more = icmp slt i64 %i1, %n
  br i1 %more, label %loop, label %done
"""


def test_checked_loop_costs_no_stack_traffic(rllvm_bin, tmp_path):
    head = 'target triple = "x86_64-unknown-linux-gnu"\n'
    checked_obj, status, out = build(rllvm_bin, tmp_path, "checked", head + LOOP.format(add=CHECKED), ["-c", "-O2"])
    plain_obj, plain_status, plain_out = build(rllvm_bin, tmp_path, "plain", head + LOOP.format(add=PLAIN), ["-c", "-O2"])
    assert (status, out) == (plain_status, plain_out) == (0, b"4999950000\n")
    assert stack_operands(checked_obj, "work") <= stack_operands(plain_obj, "work"), (
        objdump(checked_obj, "work"))


# `work` sums i*k for i < n: the multiply either checked, trapping on
# overflow, or plain. `k`, `n`, `i` and the sum are live across it.
MUL_LOOP = """
declare {{i64, i1}} @llvm.umul.with.overflow.i64(i64, i64)
declare void @llvm.trap()
@fmt = private constant [6 x i8] c"%lld\\0A\\00"
declare i32 @printf(ptr, ...)
define i64 @work(i64 %n, i64 %k) {{
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %next ]
  %s = phi i64 [ 0, %entry ], [ %s1, %next ]
{mul}
next:
  %s1 = add i64 %s, %p
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, %n
  br i1 %more, label %loop, label %done
done:
  ret i64 %s1
}}
define i32 @main() {{
entry:
  %r = call i64 @work(i64 100000, i64 7)
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}}
"""

CHECKED_MUL = """
  %r = call {i64, i1} @llvm.umul.with.overflow.i64(i64 %i, i64 %k)
  %p = extractvalue {i64, i1} %r, 0
  %o = extractvalue {i64, i1} %r, 1
  br i1 %o, label %trap, label %next
trap:
  call void @llvm.trap()
  unreachable
"""

PLAIN_MUL = """
  %p = mul i64 %i, %k
  br label %next
"""


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_values_keep_registers_across_a_checked_multiply(rllvm_bin, tmp_path, level):
    """The multiply's row writes only %rax, %rdx and %rcx: the loop's values
    take other registers across it, and its own result is the only extra
    stack traffic (stored as a pair, read field by field)."""
    head = 'target triple = "x86_64-unknown-linux-gnu"\n'
    checked_obj, status, out = build(rllvm_bin, tmp_path, "mul", head + MUL_LOOP.format(mul=CHECKED_MUL), ["-c", level])
    plain_obj, plain_status, plain_out = build(rllvm_bin, tmp_path, "plainmul", head + MUL_LOOP.format(mul=PLAIN_MUL), ["-c", level])
    assert (status, out) == (plain_status, plain_out) == (0, b"34999650000\n")
    assert stack_operands(checked_obj, "work") <= stack_operands(plain_obj, "work") + 4, (
        objdump(checked_obj, "work"))


# A rising phi (`for i in start..end`) makes `i - k` and `i * k` overflow
# tests constant when the trip stays inside the type. A phi that starts next
# to the signed minimum still subtracts into the overflow, so its test stays.
RISING = r"""
declare {i64, i1} @llvm.ssub.with.overflow.i64(i64, i64)
declare {i64, i1} @llvm.smul.with.overflow.i64(i64, i64)
declare {i64, i1} @llvm.sadd.with.overflow.i64(i64, i64)
declare i32 @printf(ptr, ...)
@fmt = private constant [6 x i8] c"%lld\0A\00"

define i64 @safe() {
entry:
  br label %header
header:
  %i = phi i64 [ 16, %entry ], [ %i2, %latch ]
  %acc = phi i64 [ 0, %entry ], [ %acc1, %latch ]
  %c = icmp slt i64 %i, 80
  br i1 %c, label %body, label %exit
body:
  %p = call {i64, i1} @llvm.ssub.with.overflow.i64(i64 %i, i64 3)
  %d = extractvalue {i64, i1} %p, 0
  %f = extractvalue {i64, i1} %p, 1
  br i1 %f, label %trap, label %ok
trap:
  ret i64 -1
ok:
  %acc1 = add i64 %acc, %d
  br label %latch
latch:
  %i2 = add i64 %i, 1
  br label %header
exit:
  ret i64 %acc
}

define i64 @open(i64 %n) {
entry:
  br label %header
header:
  %i = phi i64 [ 0, %entry ], [ %i2, %latch ]
  %acc = phi i64 [ 0, %entry ], [ %acc1, %latch ]
  %c = icmp slt i64 %i, %n
  br i1 %c, label %body, label %exit
body:
  %p = call {i64, i1} @llvm.ssub.with.overflow.i64(i64 %i, i64 3)
  %d = extractvalue {i64, i1} %p, 0
  %f = extractvalue {i64, i1} %p, 1
  br i1 %f, label %trap, label %ok
trap:
  ret i64 -1
ok:
  %acc1 = add i64 %acc, %d
  br label %latch
latch:
  %i2 = add i64 %i, 1
  br label %header
exit:
  ret i64 %acc
}

define i64 @mul4() {
entry:
  br label %header
header:
  %i = phi i64 [ 0, %entry ], [ %i2, %latch ]
  %acc = phi i64 [ 0, %entry ], [ %acc1, %latch ]
  %c = icmp slt i64 %i, 16
  br i1 %c, label %body, label %exit
body:
  %p = call {i64, i1} @llvm.smul.with.overflow.i64(i64 %i, i64 4)
  %d = extractvalue {i64, i1} %p, 0
  %f = extractvalue {i64, i1} %p, 1
  br i1 %f, label %trap, label %ok
trap:
  ret i64 -1
ok:
  %acc1 = add i64 %acc, %d
  br label %latch
latch:
  %i2 = add i64 %i, 1
  br label %header
exit:
  ret i64 %acc
}

define i64 @idx() {
entry:
  br label %header
header:
  %i = phi i64 [ 0, %entry ], [ %i2, %latch ]
  %acc = phi i64 [ 0, %entry ], [ %acc1, %latch ]
  %c = icmp slt i64 %i, 16
  br i1 %c, label %body, label %exit
body:
  %p = call {i64, i1} @llvm.smul.with.overflow.i64(i64 %i, i64 4)
  %d = extractvalue {i64, i1} %p, 0
  %f = extractvalue {i64, i1} %p, 1
  br i1 %f, label %trap, label %scaled
trap:
  ret i64 -1
scaled:
  %q = call {i64, i1} @llvm.sadd.with.overflow.i64(i64 %d, i64 1)
  %e = extractvalue {i64, i1} %q, 0
  %g = extractvalue {i64, i1} %q, 1
  br i1 %g, label %trap, label %ok
ok:
  %acc1 = add i64 %acc, %e
  br label %latch
latch:
  %i2 = add i64 %i, 1
  br label %header
exit:
  ret i64 %acc
}

define i64 @near_min() {
entry:
  br label %header
header:
  %i = phi i64 [ -9223372036854775807, %entry ], [ %i2, %latch ]
  %c = icmp slt i64 %i, 4
  br i1 %c, label %body, label %exit
body:
  %p = call {i64, i1} @llvm.ssub.with.overflow.i64(i64 %i, i64 3)
  %d = extractvalue {i64, i1} %p, 0
  %f = extractvalue {i64, i1} %p, 1
  br i1 %f, label %trap, label %ok
trap:
  ret i64 -1
ok:
  %d2 = add i64 %d, 0
  br label %latch
latch:
  %i2 = add i64 %i, 1
  br label %header
exit:
  ret i64 0
}

define i32 @main() {
entry:
  %a = call i64 @safe()
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  %b = call i64 @open(i64 10)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  %c = call i64 @mul4()
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %c)
  %d = call i64 @idx()
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %d)
  ret i32 0
}
"""

# i64::MIN + 3. `i - 3` overflows only below this, so a phi that starts at
# MIN+1 must keep the test and one that starts at 0 must not.
MIN_PLUS_3 = "-9223372036854775805"
# (2^63-1)/4 - (i64::MIN)/4, the bound of a signed multiply by 4.
MUL4_LIMIT = "4611686018427387903"
# i64::MAX - 1. `x + 1` overflows only above this.
MAX_MINUS_1 = "9223372036854775806"


def test_a_rising_index_drops_checks_it_cannot_fail(rllvm_bin, rllvm_ir_bin, tmp_path):
    from test_opt_more import fn_text, ir_text

    got = optimize(rllvm_bin, tmp_path, "rising", RISING)
    assert got["o2"]["stdout"] == b"2848\n15\n480\n496\n"
    src = tmp_path / "rising.ll"
    cold = ir_text(rllvm_ir_bin, src, "-O0")
    hot = ir_text(rllvm_ir_bin, src, "-O2")
    assert "llvm.ssub" in fn_text(cold, "safe")
    assert "llvm.smul" in fn_text(cold, "mul4")
    assert MIN_PLUS_3 not in fn_text(hot, "safe")
    assert MIN_PLUS_3 not in fn_text(hot, "open")
    assert "llvm.smul" not in fn_text(hot, "mul4")
    assert MUL4_LIMIT not in fn_text(hot, "mul4")
    assert "llvm.sadd" in fn_text(cold, "idx")
    assert MAX_MINUS_1 not in fn_text(hot, "idx")
    assert MIN_PLUS_3 in fn_text(hot, "near_min")


# A 64-bit product of two operands widened from 32 bits cannot overflow:
# u32 * u32 < 2^64, and i32 * i32 lies within +-2^62. ritz writes
# `(a as u64) * (b as u64)` as a checked 64-bit multiply of two zexts. The
# check is then constant, the call goes, and a helper made of nothing else
# is inlined into its caller's loop instead of called once per product.
WIDENED = r"""
declare {i64, i1} @llvm.umul.with.overflow.i64(i64, i64)
declare {i64, i1} @llvm.smul.with.overflow.i64(i64, i64)
declare void @llvm.trap()
declare i32 @printf(ptr, ...)
@fmt = private constant [11 x i8] c"%lld %lld\0A\00"

define i64 @wide(i32 %a, i32 %b) {
entry:
  %x = zext i32 %a to i64
  %y = zext i32 %b to i64
  %r = call {i64, i1} @llvm.umul.with.overflow.i64(i64 %x, i64 %y)
  %p = extractvalue {i64, i1} %r, 0
  %o = extractvalue {i64, i1} %r, 1
  br i1 %o, label %trap, label %ok
trap:
  call void @llvm.trap()
  unreachable
ok:
  ret i64 %p
}

define i64 @swide(i32 %a, i32 %b) {
entry:
  %x = sext i32 %a to i64
  %y = sext i32 %b to i64
  %r = call {i64, i1} @llvm.smul.with.overflow.i64(i64 %x, i64 %y)
  %p = extractvalue {i64, i1} %r, 0
  %o = extractvalue {i64, i1} %r, 1
  br i1 %o, label %trap, label %ok
trap:
  call void @llvm.trap()
  unreachable
ok:
  ret i64 %p
}

; 33 bits by 32 can leave 64: this check stays.
define i64 @too_wide(i64 %a, i32 %b) {
entry:
  %n = and i64 %a, 8589934591
  %y = zext i32 %b to i64
  %r = call {i64, i1} @llvm.umul.with.overflow.i64(i64 %n, i64 %y)
  %p = extractvalue {i64, i1} %r, 0
  %o = extractvalue {i64, i1} %r, 1
  %o64 = zext i1 %o to i64
  %s = add i64 %p, %o64
  ret i64 %s
}

; Sums wide(i, k) for i < n: the loop a Poly1305 block is.
define i64 @sum(i32 %n, i32 %k) {
entry:
  br label %loop
loop:
  %i = phi i32 [ 0, %entry ], [ %i1, %loop ]
  %s = phi i64 [ 0, %entry ], [ %s1, %loop ]
  %p = call i64 @wide(i32 %i, i32 %k)
  %s1 = add i64 %s, %p
  %i1 = add i32 %i, 1
  %more = icmp ult i32 %i1, %n
  br i1 %more, label %loop, label %done
done:
  ret i64 %s1
}

define void @show(i64 %a, i64 %b) {
entry:
  %c = call i32 (ptr, ...) @printf(ptr @fmt, i64 %a, i64 %b)
  ret void
}

define i32 @main() {
entry:
  %u1 = call i64 @wide(i32 -1, i32 -1)
  %u2 = call i64 @wide(i32 0, i32 -1)
  call void @show(i64 %u1, i64 %u2)
  %s1 = call i64 @swide(i32 -2147483648, i32 -2147483648)
  %s2 = call i64 @swide(i32 -2147483648, i32 2147483647)
  call void @show(i64 %s1, i64 %s2)
  %t1 = call i64 @too_wide(i64 8589934591, i32 -1)
  %t2 = call i64 @too_wide(i64 4294967295, i32 -1)
  call void @show(i64 %t1, i64 %t2)
  %m = call i64 @sum(i32 1000, i32 -1)
  call void @show(i64 %m, i64 0)
  ret i32 0
}
"""


def test_a_product_of_widened_halves_needs_no_check(rllvm_bin, rllvm_ir_bin, tmp_path):
    from test_opt_more import fn_text, ir_text

    got = optimize(rllvm_bin, tmp_path, "widened", WIDENED)
    assert got["o2"]["stdout"] == got["clang"]["stdout"] == (
        b"-8589934591 0\n"
        b"4611686018427387904 -4611686016279904256\n"
        b"-12884901886 -8589934591\n"
        b"2145336163852500 0\n"
    )
    hot = ir_text(rllvm_ir_bin, tmp_path / "widened.ll", "-O2")
    assert "llvm.umul" not in fn_text(hot, "wide")
    assert "llvm.smul" not in fn_text(hot, "swide")
    assert "llvm.umul" in fn_text(hot, "too_wide")
    assert "@wide(" not in fn_text(hot, "sum")
