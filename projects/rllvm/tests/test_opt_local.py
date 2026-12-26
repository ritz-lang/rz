"""Witnesses for the folds picked out of the ritz1, Prism and netd profiles.

Each one compiles with rllvm -O0, rllvm -O2 and clang -O2. -O0 still has
the pattern. -O2 performs the rewrite. stdout and the exit status agree
with clang. A pattern that must stay (an unguarded overflow test, a
loop-carried aggregate, a byte gather split by a store) is asserted too.
"""

from __future__ import annotations

import pytest

from test_opt import PRINTF, objdump, optimize, printed
from test_opt_more import fn_text, ir_text

PAIR = "%Pair = type { i64, i64 }\n"


def text_of(rllvm_ir_bin, src, level, name):
    return fn_text(ir_text(rllvm_ir_bin, src, level), name)


def gather(name, shifts):
    """Four i8 loads, the trunc/zext chain endian_read_u32 still has, then or."""
    lines = [f"define i32 @{name}(ptr %p) noinline {{", "entry:"]
    parts = []
    for i, sh in enumerate(shifts):
        if i == 0:
            ptr = "%p"
        else:
            lines.append(f"  %p{i} = getelementptr i8, ptr %p, i64 {i}")
            ptr = f"%p{i}"
        lines.append(f"  %b{i} = load i8, ptr {ptr}")
        lines.append(f"  %z{i} = zext i8 %b{i} to i64")
        lines.append(f"  %t{i} = trunc i64 %z{i} to i32")
        lines.append(f"  %e{i} = zext i32 %t{i} to i64")
        if sh == 0:
            parts.append(f"%e{i}")
        else:
            lines.append(f"  %s{i} = shl i64 %e{i}, {sh}")
            parts.append(f"%s{i}")
    acc = parts[0]
    for n, part in enumerate(parts[1:], 1):
        lines.append(f"  %o{n} = or i64 {acc}, {part}")
        acc = f"%o{n}"
    lines.append(f"  %r = trunc i64 {acc} to i32")
    lines.append("  ret i32 %r")
    lines.append("}")
    return "\n".join(lines) + "\n"


def test_whole_aggregate_copy_forwards(rllvm_bin, rllvm_ir_bin, tmp_path):
    # lexer_reset stores a by-value StrView and loads it back in the block.
    body = PRINTF + PAIR + """
define i64 @field0(%Pair %p) noinline {
entry:
  %s = alloca %Pair
  store %Pair %p, ptr %s
  %q = load %Pair, ptr %s
  %x = extractvalue %Pair %q, 0
  ret i64 %x
}
define i32 @main() {
entry:
  %p0 = insertvalue %Pair zeroinitializer, i64 42, 0
  %p1 = insertvalue %Pair %p0, i64 7, 1
  %r = call i64 @field0(%Pair %p1)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "aggcopy", body)
    assert got["o2"]["stdout"] == printed(42)
    src = tmp_path / "aggcopy.ll"
    assert "alloca %Pair" in text_of(rllvm_ir_bin, src, "-O0", "field0")
    folded = text_of(rllvm_ir_bin, src, "-O2", "field0")
    assert "alloca " not in folded
    assert "load %Pair" not in folded


def test_field_stores_rebuild_across_a_branch(rllvm_bin, rllvm_ir_bin, tmp_path):
    # lexer_cook_escape stores zeroinitializer, then the fields, then loads
    # the aggregate in the successor block.
    body = PRINTF + PAIR + """
define i64 @sum(i64 %a, i64 %b) noinline {
entry:
  %s = alloca %Pair
  store %Pair zeroinitializer, ptr %s
  %f0 = getelementptr %Pair, ptr %s, i32 0, i32 0
  store i64 %a, ptr %f0
  %f1 = getelementptr %Pair, ptr %s, i32 0, i32 1
  store i64 %b, ptr %f1
  br label %use
use:
  %p = load %Pair, ptr %s
  %x = extractvalue %Pair %p, 0
  %y = extractvalue %Pair %p, 1
  %r = add i64 %x, %y
  ret i64 %r
}
define i32 @main() {
entry:
  %r = call i64 @sum(i64 20, i64 22)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "aggfield", body)
    assert got["o2"]["stdout"] == printed(42)
    src = tmp_path / "aggfield.ll"
    assert "alloca %Pair" in text_of(rllvm_ir_bin, src, "-O0", "sum")
    folded = text_of(rllvm_ir_bin, src, "-O2", "sum")
    assert "alloca " not in folded
    assert "load %Pair" not in folded
    assert "alloca " not in text_of(rllvm_ir_bin, src, "-O1", "sum")


def test_loop_carried_aggregate_is_its_fields(rllvm_bin, rllvm_ir_bin, tmp_path):
    # The load is in the cycle. The stored counter must keep counting.
    body = PRINTF + PAIR + """
define i64 @carry() noinline {
entry:
  %s = alloca %Pair
  store %Pair zeroinitializer, ptr %s
  br label %loop
loop:
  %p = load %Pair, ptr %s
  %a = extractvalue %Pair %p, 0
  %z = add i64 %a, 0
  %c = icmp slt i64 %z, 3
  br i1 %c, label %body, label %done
body:
  %n = add i64 %a, 1
  %q = insertvalue %Pair %p, i64 %n, 0
  store %Pair %q, ptr %s
  br label %loop
done:
  ret i64 %a
}
define i32 @main() {
entry:
  %r = call i64 @carry()
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "aggloop", body)
    assert got["o2"]["stdout"] == printed(3)
    src = tmp_path / "aggloop.ll"
    text = text_of(rllvm_ir_bin, src, "-O2", "carry")
    assert "alloca" not in text and "phi i64" in text, text


def test_aggregate_whose_address_is_stored_stays_in_memory(rllvm_bin, rllvm_ir_bin, tmp_path):
    # The address escapes as a stored value, and the callee writes through it.
    body = PRINTF + PAIR + """
@g = global ptr null
define void @clobber() noinline {
entry:
  %p = load ptr, ptr @g
  %f = getelementptr %Pair, ptr %p, i32 0, i32 0
  store i64 99, ptr %f
  ret void
}
define i64 @escaped(%Pair %v) noinline {
entry:
  %s = alloca %Pair
  store %Pair %v, ptr %s
  store ptr %s, ptr @g
  call void @clobber()
  %q = load %Pair, ptr %s
  %x = extractvalue %Pair %q, 0
  ret i64 %x
}
define i32 @main() {
entry:
  %p0 = insertvalue %Pair zeroinitializer, i64 42, 0
  %r = call i64 @escaped(%Pair %p0)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "aggescape", body, rewrites=False)
    assert got["o2"]["stdout"] == printed(99)
    src = tmp_path / "aggescape.ll"
    assert "alloca %Pair" in text_of(rllvm_ir_bin, src, "-O2", "escaped")


def test_field_gep_of_another_struct_type_stays_in_memory(rllvm_bin, rllvm_ir_bin, tmp_path):
    # Field 1 of %B is byte 2 of %A, inside its i16: %A's field 1 stays 0.
    body = PRINTF + """
%A = type { i8, i8, i16 }
%B = type { i16, i8, i8 }
define i64 @retyped() noinline {
entry:
  %s = alloca %A
  store %A zeroinitializer, ptr %s
  %f = getelementptr %B, ptr %s, i32 0, i32 1
  store i8 5, ptr %f
  %q = load %A, ptr %s
  %x = extractvalue %A %q, 1
  %w = zext i8 %x to i64
  ret i64 %w
}
define i32 @main() {
entry:
  %r = call i64 @retyped()
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "aggretype", body, rewrites=False)
    assert got["o2"]["stdout"] == printed(0)
    src = tmp_path / "aggretype.ll"
    assert "alloca %A" in text_of(rllvm_ir_bin, src, "-O2", "retyped")


def test_field_load_feeding_a_later_field_store_is_renamed(rllvm_bin, rllvm_ir_bin, tmp_path):
    # rld's `segments` copies one field of a struct into another and then
    # loads the whole struct: the copy's load is rewritten before the chain
    # that stores it.
    body = PRINTF + PAIR + """
define i64 @copied(%Pair %v, i64 %k) noinline {
entry:
  %s = alloca %Pair
  store %Pair %v, ptr %s
  %f1 = getelementptr %Pair, ptr %s, i32 0, i32 1
  store i64 %k, ptr %f1
  %a = load i64, ptr %f1
  %f0 = getelementptr %Pair, ptr %s, i32 0, i32 0
  store i64 %a, ptr %f0
  %q = load %Pair, ptr %s
  %x = extractvalue %Pair %q, 0
  %y = extractvalue %Pair %q, 1
  %r = add i64 %x, %y
  ret i64 %r
}
define i32 @main() {
entry:
  %r = call i64 @copied(%Pair zeroinitializer, i64 21)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "aggcopyfield", body)
    assert got["o2"]["stdout"] == printed(42)
    folded = text_of(rllvm_ir_bin, tmp_path / "aggcopyfield.ll", "-O2", "copied")
    assert "alloca " not in folded


def test_reloaded_whole_value_stored_back_is_renamed_through(rllvm_bin, rllvm_ir_bin, tmp_path):
    # %y is the stored %x, which is the stored %v: two links to follow.
    body = PRINTF + PAIR + """
define i64 @restored(%Pair %v) noinline {
entry:
  %s = alloca %Pair
  store %Pair %v, ptr %s
  %x = load %Pair, ptr %s
  store %Pair %x, ptr %s
  %y = load %Pair, ptr %s
  %r = extractvalue %Pair %y, 1
  ret i64 %r
}
define i32 @main() {
entry:
  %p = insertvalue %Pair zeroinitializer, i64 42, 1
  %r = call i64 @restored(%Pair %p)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "aggrestore", body)
    assert got["o2"]["stdout"] == printed(42)
    folded = text_of(rllvm_ir_bin, tmp_path / "aggrestore.ll", "-O2", "restored")
    assert "alloca " not in folded


def test_sdiv_by_a_power_of_two_becomes_shifts(rllvm_bin, rllvm_ir_bin, tmp_path):
    # Filter_unfilter divides a zext i8 by 2. A negative dividend still
    # rounds toward zero, and the remainder keeps its sign.
    body = PRINTF + """
define i64 @half(i8 %x) noinline {
entry:
  %w = zext i8 %x to i64
  %q = sdiv i64 %w, 2
  ret i64 %q
}
define i64 @q(i64 %x) noinline {
entry:
  %d = sdiv i64 %x, 4
  ret i64 %d
}
define i64 @r(i64 %x) noinline {
entry:
  %m = srem i64 %x, 4
  ret i64 %m
}
define i32 @main() {
entry:
  %a = call i64 @half(i8 7)
  %b = call i64 @q(i64 -5)
  %c = call i64 @q(i64 9)
  %d = call i64 @r(i64 -5)
  %e = call i64 @r(i64 9)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %c)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %d)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %e)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "sdivpow", body)
    assert got["o2"]["stdout"] == b"3\n-1\n2\n-1\n1\n"
    src = tmp_path / "sdivpow.ll"
    assert "sdiv " in text_of(rllvm_ir_bin, src, "-O0", "half")
    for level in ("-O1", "-O2"):
        assert "sdiv " not in text_of(rllvm_ir_bin, src, level, "half")
        assert "lshr " in text_of(rllvm_ir_bin, src, level, "half")
        assert "sdiv " not in text_of(rllvm_ir_bin, src, level, "q")
        assert "srem " not in text_of(rllvm_ir_bin, src, level, "r")


def test_mul_by_a_small_constant_becomes_shifts(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i64 %x) noinline {
entry:
  %p = mul i64 %x, 10
  ret i64 %p
}
define i32 @main() {
entry:
  %a = call i64 @f(i64 6)
  %b = call i64 @f(i64 -3)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "mulc", body)
    assert got["o2"]["stdout"] == b"60\n-30\n"
    src = tmp_path / "mulc.ll"
    assert "mul " in text_of(rllvm_ir_bin, src, "-O0", "f")
    assert "mul " not in text_of(rllvm_ir_bin, src, "-O2", "f")


def test_shift_pair_becomes_a_mask(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i64 %x) noinline {
entry:
  %s = shl i64 %x, 3
  %t = lshr i64 %s, 3
  ret i64 %t
}
define i32 @main() {
entry:
  %a = call i64 @f(i64 15)
  %b = call i64 @f(i64 -1)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "shpair", body)
    assert got["o2"]["stdout"] == b"15\n2305843009213693951\n"
    src = tmp_path / "shpair.ll"
    assert "shl " in text_of(rllvm_ir_bin, src, "-O0", "f")
    folded = text_of(rllvm_ir_bin, src, "-O2", "f")
    assert "shl " not in folded
    assert "lshr " not in folded


def test_add_and_sub_of_the_same_value_cancel(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i64 %x, i64 %y) noinline {
entry:
  %s = sub i64 %x, %y
  %a = add i64 %s, %y
  ret i64 %a
}
define i64 @g(i64 %x, i64 %y) noinline {
entry:
  %s = add i64 %x, %y
  %d = sub i64 %s, %y
  ret i64 %d
}
define i32 @main() {
entry:
  %a = call i64 @f(i64 40, i64 7)
  %b = call i64 @g(i64 40, i64 7)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "cancel", body)
    assert got["o2"]["stdout"] == b"40\n40\n"
    src = tmp_path / "cancel.ll"
    assert "sub " in text_of(rllvm_ir_bin, src, "-O0", "f")
    assert "sub " not in text_of(rllvm_ir_bin, src, "-O2", "f")
    assert "sub " not in text_of(rllvm_ir_bin, src, "-O2", "g")


def test_trunc_of_a_widen_to_a_third_width_collapses(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i8 %x) noinline {
entry:
  %a = zext i8 %x to i64
  %b = trunc i64 %a to i32
  %c = zext i32 %b to i64
  ret i64 %c
}
define i32 @main() {
entry:
  %r = call i64 @f(i8 -56)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "truncext", body)
    assert got["o2"]["stdout"] == printed(200)
    src = tmp_path / "truncext.ll"
    assert "trunc " in text_of(rllvm_ir_bin, src, "-O0", "f")
    assert "trunc " not in text_of(rllvm_ir_bin, src, "-O2", "f")


def test_zext_of_trunc_of_narrow_bitwise_is_the_bitwise(rllvm_bin, rllvm_ir_bin, tmp_path):
    # sha1_ubc_check widens i32 words, combines them, truncates, and widens
    # again. The second widen is the combine. A wide not is that not masked
    # to 32 bits: xor with -1 would print -1.
    body = PRINTF + """
define i64 @band(i32 %x, i32 %y) noinline {
entry:
  %a = zext i32 %x to i64
  %b = zext i32 %y to i64
  %c = and i64 %a, %b
  %d = trunc i64 %c to i32
  %e = zext i32 %d to i64
  ret i64 %e
}
define i64 @bor(i32 %x, i32 %y) noinline {
entry:
  %a = zext i32 %x to i64
  %b = zext i32 %y to i64
  %c = or i64 %a, %b
  %d = trunc i64 %c to i32
  %e = zext i32 %d to i64
  ret i64 %e
}
define i64 @bxor(i32 %x, i32 %y) noinline {
entry:
  %a = zext i32 %x to i64
  %b = zext i32 %y to i64
  %c = xor i64 %a, %b
  %d = trunc i64 %c to i32
  %e = zext i32 %d to i64
  ret i64 %e
}
define i64 @bnot(i32 %x) noinline {
entry:
  %a = zext i32 %x to i64
  %c = xor i64 %a, -1
  %d = trunc i64 %c to i32
  %e = zext i32 %d to i64
  ret i64 %e
}
define i64 @bor1(i32 %x) noinline {
entry:
  %a = zext i32 %x to i64
  %c = or i64 %a, -1
  %d = trunc i64 %c to i32
  %e = zext i32 %d to i64
  ret i64 %e
}
define i32 @main() {
entry:
  %a = call i64 @band(i32 65280, i32 4080)
  %o = call i64 @bor(i32 65280, i32 4080)
  %x = call i64 @bxor(i32 65280, i32 4080)
  %n = call i64 @bnot(i32 1)
  %w = call i64 @bor1(i32 6)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %o)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %x)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %n)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "narrowbit", body)
    assert got["o2"]["stdout"] == b"3840\n65520\n61680\n4294967294\n4294967295\n"
    src = tmp_path / "narrowbit.ll"
    for name in ("band", "bor", "bxor", "bnot", "bor1"):
        assert "trunc " in text_of(rllvm_ir_bin, src, "-O0", name)
        folded = text_of(rllvm_ir_bin, src, "-O2", name)
        assert "trunc " not in folded, name
    # The wide not is `xor` with -1 at i32. Zero-extending that is the
    # 32-bit mask, not an i64 -1.
    bnot = text_of(rllvm_ir_bin, src, "-O2", "bnot")
    assert "xor i32" in bnot
    assert "-1" in bnot


def test_trunc_of_a_wide_op_is_the_narrow_op(rllvm_bin, rllvm_ir_bin, tmp_path):
    # The low 32 bits of a wrapping op are that op at 32 bits. A logical
    # shift of a value with bits above 32 is not: those bits move into the
    # half the trunc keeps. The wide sum of -1 and 1 is 4294967296; the
    # wide rotate of the high bit is 4294967297.
    body = PRINTF + """
define i64 @badd(i32 %x, i32 %y) noinline {
entry:
  %a = zext i32 %x to i64
  %b = zext i32 %y to i64
  %c = add i64 %a, %b
  %d = trunc i64 %c to i32
  %e = zext i32 %d to i64
  ret i64 %e
}
define i64 @bmul(i32 %x, i32 %y) noinline {
entry:
  %a = zext i32 %x to i64
  %b = zext i32 %y to i64
  %c = mul i64 %a, %b
  %d = trunc i64 %c to i32
  %e = zext i32 %d to i64
  ret i64 %e
}
define i64 @bshl(i32 %x) noinline {
entry:
  %a = zext i32 %x to i64
  %c = shl i64 %a, 5
  %d = trunc i64 %c to i32
  %e = zext i32 %d to i64
  ret i64 %e
}
define i64 @rotl(i32 %x) noinline {
entry:
  %a = zext i32 %x to i64
  %s = shl i64 %a, 1
  %r = lshr i64 %a, 31
  %o = or i64 %s, %r
  %t = trunc i64 %o to i32
  %z = zext i32 %t to i64
  ret i64 %z
}
define i64 @wideshr(i64 %x) noinline {
entry:
  %c = lshr i64 %x, 1
  %d = trunc i64 %c to i32
  %e = zext i32 %d to i64
  ret i64 %e
}
define i32 @main() {
entry:
  %a = call i64 @badd(i32 -1, i32 1)
  %b = call i64 @badd(i32 20, i32 22)
  %m = call i64 @bmul(i32 65536, i32 65536)
  %s = call i64 @bshl(i32 268435456)
  %t = call i64 @bshl(i32 1)
  %r = call i64 @rotl(i32 -2147483648)
  %w = call i64 @wideshr(i64 4294967296)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %m)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %s)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %t)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "narrowwrap", body)
    assert got["o2"]["stdout"] == b"0\n42\n0\n0\n32\n1\n2147483648\n"
    src = tmp_path / "narrowwrap.ll"
    for name in ("badd", "bmul", "bshl", "rotl"):
        folded = text_of(rllvm_ir_bin, src, "-O2", name)
        assert "trunc " not in folded, name
    assert "add i32" in text_of(rllvm_ir_bin, src, "-O2", "badd")
    assert "shl i32" in text_of(rllvm_ir_bin, src, "-O2", "rotl")
    assert "trunc " in text_of(rllvm_ir_bin, src, "-O2", "wideshr")


def test_select_of_one_and_zero_is_a_zext(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i64 %x, i64 %y) noinline {
entry:
  %z = add i64 %x, 0
  %c = icmp slt i64 %z, %y
  %s = select i1 %c, i64 1, i64 0
  ret i64 %s
}
define i32 @main() {
entry:
  %a = call i64 @f(i64 1, i64 2)
  %b = call i64 @f(i64 3, i64 3)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "selbit", body)
    assert got["o2"]["stdout"] == b"1\n0\n"
    src = tmp_path / "selbit.ll"
    assert "select " in text_of(rllvm_ir_bin, src, "-O0", "f")
    folded = text_of(rllvm_ir_bin, src, "-O2", "f")
    assert "select " not in folded
    assert "zext " in folded


def test_compare_past_the_signed_maximum_is_false(rllvm_bin, rllvm_ir_bin, tmp_path):
    # cover_picture: icmp sgt i64 %x, i64 max, and the same on a sext i32.
    body = PRINTF + """
define i64 @f(i64 %x) noinline {
entry:
  %c = icmp sgt i64 %x, 9223372036854775807
  br i1 %c, label %yes, label %no
yes:
  ret i64 1
no:
  ret i64 2
}
define i64 @g(i32 %x) noinline {
entry:
  %w = sext i32 %x to i64
  %c = icmp sgt i64 %w, 9223372036854775806
  br i1 %c, label %yes, label %no
yes:
  ret i64 1
no:
  ret i64 2
}
define i32 @main() {
entry:
  %a = call i64 @f(i64 0)
  %b = call i64 @f(i64 9223372036854775807)
  %c = call i64 @g(i32 2147483647)
  %d = call i64 @g(i32 -1)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %c)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %d)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "range", body)
    assert got["o2"]["stdout"] == b"2\n2\n2\n2\n"
    src = tmp_path / "range.ll"
    assert "9223372036854775807" in text_of(rllvm_ir_bin, src, "-O0", "f")
    assert "9223372036854775807" not in text_of(rllvm_ir_bin, src, "-O2", "f")
    assert "9223372036854775806" not in text_of(rllvm_ir_bin, src, "-O2", "g")


def test_unguarded_increment_check_stays(rllvm_bin, rllvm_ir_bin, tmp_path):
    # Vec$i8_push has no dominating slt. i64 max must still take the other arm.
    body = PRINTF + """
define i64 @f(i64 %x) noinline {
entry:
  %z = add i64 %x, 0
  %c = icmp sgt i64 %z, 9223372036854775806
  br i1 %c, label %yes, label %no
yes:
  ret i64 1
no:
  ret i64 2
}
define i32 @main() {
entry:
  %a = call i64 @f(i64 0)
  %b = call i64 @f(i64 9223372036854775807)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "unguarded", body)
    assert got["o2"]["stdout"] == b"2\n1\n"
    src = tmp_path / "unguarded.ll"
    assert "9223372036854775806" in text_of(rllvm_ir_bin, src, "-O2", "f")


def test_guarded_increment_check_is_false(rllvm_bin, rllvm_ir_bin, tmp_path):
    # The body of `slt %x, %n` cannot hold x == i64 max, so sgt x, max-1 is false.
    body = PRINTF + """
define i64 @f(i64 %x, i64 %n) noinline {
entry:
  %c = icmp slt i64 %x, %n
  br i1 %c, label %body, label %out
body:
  %g = icmp sgt i64 %x, 9223372036854775806
  br i1 %g, label %trap, label %ok
trap:
  ret i64 9
ok:
  ret i64 3
out:
  ret i64 4
}
define i32 @main() {
entry:
  %a = call i64 @f(i64 3, i64 10)
  %b = call i64 @f(i64 3, i64 3)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "guarded", body)
    assert got["o2"]["stdout"] == b"3\n4\n"
    src = tmp_path / "guarded.ll"
    assert "9223372036854775806" in text_of(rllvm_ir_bin, src, "-O0", "f")
    assert "9223372036854775806" not in text_of(rllvm_ir_bin, src, "-O2", "f")


def test_phi_that_copies_one_value_is_that_value(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i64 %k) noinline {
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %n, %loop ]
  %p = phi i64 [ %k, %entry ], [ %p, %loop ]
  %q = mul i64 %p, %p
  %n = add i64 %i, 1
  %c = icmp slt i64 %i, 3
  br i1 %c, label %loop, label %done
done:
  ret i64 %q
}
define i32 @main() {
entry:
  %r = call i64 @f(i64 5)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "phicopy", body)
    assert got["o2"]["stdout"] == printed(25)
    src = tmp_path / "phicopy.ll"
    assert text_of(rllvm_ir_bin, src, "-O0", "f").count("phi ") == 2
    assert text_of(rllvm_ir_bin, src, "-O2", "f").count("phi ") == 1


def test_icmp_of_an_add_compares_the_value(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i64 %x) noinline {
entry:
  %a = add i64 %x, 5
  %c = icmp eq i64 %a, 12
  br i1 %c, label %yes, label %no
yes:
  ret i64 1
no:
  ret i64 0
}
define i32 @main() {
entry:
  %a = call i64 @f(i64 7)
  %b = call i64 @f(i64 8)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "icmpadd", body)
    assert got["o2"]["stdout"] == b"1\n0\n"
    src = tmp_path / "icmpadd.ll"
    assert "add " in text_of(rllvm_ir_bin, src, "-O0", "f")
    assert "add " not in text_of(rllvm_ir_bin, src, "-O2", "f")


def test_in_range_sext_compare_narrows(rllvm_bin, rllvm_ir_bin, tmp_path):
    # lexer_cook_escape: sext i32, then icmp eq i64 _, 110.
    body = PRINTF + """
define i64 @f(i32 %x) noinline {
entry:
  %w = sext i32 %x to i64
  %c = icmp eq i64 %w, 110
  br i1 %c, label %yes, label %no
yes:
  ret i64 1
no:
  ret i64 0
}
define i32 @main() {
entry:
  %a = call i64 @f(i32 110)
  %b = call i64 @f(i32 111)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "narrow", body)
    assert got["o2"]["stdout"] == b"1\n0\n"
    src = tmp_path / "narrow.ll"
    assert "icmp eq i64" in text_of(rllvm_ir_bin, src, "-O0", "f")
    assert "icmp eq i32" in text_of(rllvm_ir_bin, src, "-O2", "f")


def test_unsigned_compare_of_a_sext_stays_wide(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i32 %x) noinline {
entry:
  %z = add i32 %x, 0
  %w = sext i32 %z to i64
  %c = icmp ult i64 %w, 10
  br i1 %c, label %yes, label %no
yes:
  ret i64 1
no:
  ret i64 0
}
define i32 @main() {
entry:
  %a = call i64 @f(i32 3)
  %b = call i64 @f(i32 -1)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "sextult", body)
    assert got["o2"]["stdout"] == b"1\n0\n"
    src = tmp_path / "sextult.ll"
    assert "icmp ult i64" in text_of(rllvm_ir_bin, src, "-O2", "f")


def test_little_endian_byte_loads_become_one_load(rllvm_bin, rllvm_ir_bin, tmp_path):
    # endian_read_u32_le. Memory of i32 16909060 is bytes 04 03 02 01.
    body = PRINTF + gather("le", [0, 8, 16, 24]) + """
define i32 @main() {
entry:
  %slot = alloca i32
  store i32 16909060, ptr %slot
  %r = call i32 @le(ptr %slot)
  %w = sext i32 %r to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "leload", body)
    assert got["o2"]["stdout"] == printed(16909060)
    src = tmp_path / "leload.ll"
    assert text_of(rllvm_ir_bin, src, "-O0", "le").count("load i8") == 4
    folded = text_of(rllvm_ir_bin, src, "-O2", "le")
    assert "load i32" in folded
    assert "load i8" not in folded


def test_little_endian_byte_loads_from_a_scaled_index(rllvm_bin, rllvm_ir_bin, tmp_path):
    # A hot loop's address is `base + i*4`, then four constant byte steps.
    body = PRINTF + """
define i32 @le(ptr %base, i64 %i) noinline {
entry:
  %off = shl i64 %i, 2
  %p = getelementptr i8, ptr %base, i64 %off
  %b0 = load i8, ptr %p
  %z0 = zext i8 %b0 to i64
  %p1 = getelementptr i8, ptr %p, i64 1
  %b1 = load i8, ptr %p1
  %z1 = zext i8 %b1 to i64
  %s1 = shl i64 %z1, 8
  %p2 = getelementptr i8, ptr %p, i64 2
  %b2 = load i8, ptr %p2
  %z2 = zext i8 %b2 to i64
  %s2 = shl i64 %z2, 16
  %p3 = getelementptr i8, ptr %p, i64 3
  %b3 = load i8, ptr %p3
  %z3 = zext i8 %b3 to i64
  %s3 = shl i64 %z3, 24
  %o1 = or i64 %z0, %s1
  %o2 = or i64 %o1, %s2
  %o3 = or i64 %o2, %s3
  %r = trunc i64 %o3 to i32
  ret i32 %r
}
define i32 @main() {
entry:
  %slot = alloca i32
  store i32 16909060, ptr %slot
  %r = call i32 @le(ptr %slot, i64 0)
  %w = sext i32 %r to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "lescale", body)
    assert got["o2"]["stdout"] == printed(16909060)
    src = tmp_path / "lescale.ll"
    folded = text_of(rllvm_ir_bin, src, "-O2", "le")
    assert "load i32" in folded
    assert "load i8" not in folded


def test_big_endian_byte_loads_stay_separate(rllvm_bin, rllvm_ir_bin, tmp_path):
    # endian_read_u32_be. The same memory reads as 67305985. Combining the
    # bytes needs a swap, and that swap is not faster than the four loads.
    body = PRINTF + gather("be", [24, 16, 8, 0]) + """
define i32 @main() {
entry:
  %slot = alloca i32
  store i32 16909060, ptr %slot
  %r = call i32 @be(ptr %slot)
  %w = sext i32 %r to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "beload", body)
    assert got["o2"]["stdout"] == printed(67305985)
    src = tmp_path / "beload.ll"
    assert text_of(rllvm_ir_bin, src, "-O0", "be").count("load i8") == 4
    folded = text_of(rllvm_ir_bin, src, "-O2", "be")
    assert "load i32" not in folded
    assert folded.count("load i8") == 4


def test_shl_with_a_constant_on_the_left_stays_four_loads(rllvm_bin, rllvm_ir_bin, tmp_path):
    # `shl i64 8, %byte` is `8 << %byte`. Bytes 4, 1, 2, 3 are 212, not one i32.
    body = PRINTF + """
define i64 @shl_left(ptr %p) noinline {
entry:
  %b0 = load i8, ptr %p
  %z0 = zext i8 %b0 to i64
  %p1 = getelementptr i8, ptr %p, i64 1
  %b1 = load i8, ptr %p1
  %z1 = zext i8 %b1 to i64
  %s1 = shl i64 8, %z1
  %p2 = getelementptr i8, ptr %p, i64 2
  %b2 = load i8, ptr %p2
  %z2 = zext i8 %b2 to i64
  %s2 = shl i64 16, %z2
  %p3 = getelementptr i8, ptr %p, i64 3
  %b3 = load i8, ptr %p3
  %z3 = zext i8 %b3 to i64
  %s3 = shl i64 24, %z3
  %o1 = or i64 %z0, %s1
  %o2 = or i64 %o1, %s2
  %o3 = or i64 %o2, %s3
  %z = add i64 %o3, 0
  ret i64 %z
}
define i32 @main() {
entry:
  %buf = alloca [4 x i8]
  store i8 4, ptr %buf
  %p1 = getelementptr i8, ptr %buf, i64 1
  store i8 1, ptr %p1
  %p2 = getelementptr i8, ptr %buf, i64 2
  store i8 2, ptr %p2
  %p3 = getelementptr i8, ptr %buf, i64 3
  store i8 3, ptr %p3
  %a = call i64 @shl_left(ptr %buf)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "shlleft", body)
    assert got["o2"]["stdout"] == printed(212)
    src = tmp_path / "shlleft.ll"
    assert text_of(rllvm_ir_bin, src, "-O0", "shl_left").count("load i8") == 4
    folded = text_of(rllvm_ir_bin, src, "-O2", "shl_left")
    assert folded.count("load i8") == 4
    assert "load i32" not in folded


def test_a_store_between_byte_loads_is_not_combined(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i32 @f(ptr %p) noinline {
entry:
  %b0 = load i8, ptr %p
  %p1 = getelementptr i8, ptr %p, i64 1
  store i8 9, ptr %p1
  %b1 = load i8, ptr %p1
  %p2 = getelementptr i8, ptr %p, i64 2
  %b2 = load i8, ptr %p2
  %p3 = getelementptr i8, ptr %p, i64 3
  %b3 = load i8, ptr %p3
  %z0 = zext i8 %b0 to i64
  %z1 = zext i8 %b1 to i64
  %s1 = shl i64 %z1, 8
  %o1 = or i64 %z0, %s1
  %z2 = zext i8 %b2 to i64
  %s2 = shl i64 %z2, 16
  %o2 = or i64 %o1, %s2
  %z3 = zext i8 %b3 to i64
  %s3 = shl i64 %z3, 24
  %o3 = or i64 %o2, %s3
  %z = add i64 %o3, 0
  %r = trunc i64 %z to i32
  ret i32 %r
}
define i32 @main() {
entry:
  %slot = alloca i32
  store i32 16909060, ptr %slot
  %r = call i32 @f(ptr %slot)
  %w = sext i32 %r to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "splitload", body)
    # bytes 04 09 02 01 -> 0x01020904
    assert got["o2"]["stdout"] == printed(0x01020904)
    src = tmp_path / "splitload.ll"
    assert "load i32" not in text_of(rllvm_ir_bin, src, "-O2", "f")


def movdqu_in(text: str) -> int:
    return sum(1 for line in text.splitlines() if "movdqu" in line)


def test_ritz_aes_state_promotes_and_is_not_reloaded(rllvm_bin, rllvm_ir_bin, tmp_path):
    # ritz1's `var state = aesenc(state, key)`: the call result is stored
    # to the vector alloca and loaded back, and the next key is its own
    # load. -O0 still has that alloca. -O2 names the previous call. The
    # state then stays in %xmm0: two vloads for the first aesenc, one key
    # vload for the second, and one store of the result the extract reads.
    # The three loads from %rk are GPR copies, not movdqu.
    body = PRINTF + """
declare <2 x i64> @llvm.x86.aesni.aesenc(<2 x i64>, <2 x i64>)
define i64 @chain(ptr %rk) noinline "target-features"="+aes" {
entry:
  %state = alloca <2 x i64>
  %k1 = alloca <2 x i64>
  %k2 = alloca <2 x i64>
  %k3 = alloca <2 x i64>
  %p1 = getelementptr i8, ptr %rk, i64 0
  %v1 = load <2 x i64>, ptr %p1
  store <2 x i64> %v1, ptr %k1
  %p2 = getelementptr i8, ptr %rk, i64 16
  %v2 = load <2 x i64>, ptr %p2
  store <2 x i64> %v2, ptr %k2
  %p3 = getelementptr i8, ptr %rk, i64 32
  %v3 = load <2 x i64>, ptr %p3
  store <2 x i64> %v3, ptr %k3
  %s0 = load <2 x i64>, ptr %k1
  store <2 x i64> %s0, ptr %state
  %a = load <2 x i64>, ptr %state
  %b = load <2 x i64>, ptr %k2
  %e1 = call <2 x i64> @llvm.x86.aesni.aesenc(<2 x i64> %a, <2 x i64> %b)
  store <2 x i64> %e1, ptr %state
  %c = load <2 x i64>, ptr %state
  %d = load <2 x i64>, ptr %k3
  %e2 = call <2 x i64> @llvm.x86.aesni.aesenc(<2 x i64> %c, <2 x i64> %d)
  store <2 x i64> %e2, ptr %state
  %e = load <2 x i64>, ptr %state
  %lo = extractelement <2 x i64> %e, i64 0
  ret i64 %lo
}
define i32 @main() {
entry:
  %buf = alloca [3 x <2 x i64>], align 16
  %p0 = getelementptr i8, ptr %buf, i64 0
  store <2 x i64> <i64 1, i64 2>, ptr %p0
  %p1 = getelementptr i8, ptr %buf, i64 16
  store <2 x i64> <i64 3, i64 4>, ptr %p1
  %p2 = getelementptr i8, ptr %buf, i64 32
  store <2 x i64> <i64 5, i64 6>, ptr %p2
  %r = call i64 @chain(ptr %buf)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "vecaes", body)
    src = tmp_path / "vecaes.ll"
    assert "alloca <2 x i64>" in text_of(rllvm_ir_bin, src, "-O0", "chain")
    folded = text_of(rllvm_ir_bin, src, "-O2", "chain")
    assert "alloca " not in folded
    assert "load <2 x i64>" not in folded.split("aesenc", 1)[1].split("aesenc", 1)[0]
    text = objdump(got["o2"]["obj"], "chain")
    assert text.count("aesenc") >= 2, text
    assert movdqu_in(text) <= 4, (movdqu_in(text), text)


def test_vector_paths_meet_in_a_phi(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @join(i64 %which, <2 x i64> %a, <2 x i64> %b) noinline {
entry:
  %s = alloca <2 x i64>
  %c = icmp ne i64 %which, 0
  br i1 %c, label %left, label %right
left:
  store <2 x i64> %a, ptr %s
  br label %meet
right:
  store <2 x i64> %b, ptr %s
  br label %meet
meet:
  %v = load <2 x i64>, ptr %s
  %x = extractelement <2 x i64> %v, i64 0
  ret i64 %x
}
define i32 @main() {
entry:
  %pa = alloca <2 x i64>
  %pb = alloca <2 x i64>
  store <2 x i64> <i64 10, i64 1>, ptr %pa
  store <2 x i64> <i64 32, i64 2>, ptr %pb
  %a = load <2 x i64>, ptr %pa
  %b = load <2 x i64>, ptr %pb
  %r0 = call i64 @join(i64 1, <2 x i64> %a, <2 x i64> %b)
  %r1 = call i64 @join(i64 0, <2 x i64> %a, <2 x i64> %b)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r0)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r1)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "vecphi", body)
    assert got["o2"]["stdout"] == printed(10) + printed(32)
    src = tmp_path / "vecphi.ll"
    folded = text_of(rllvm_ir_bin, src, "-O2", "join")
    assert "alloca " not in folded
    # The phi is what promotion builds. A later fold may turn it into a select.
    assert "phi <2 x i64>" in folded or "select i1 %c, <2 x i64> %a, <2 x i64> %b" in folded


def test_escaped_vector_address_stays_in_memory(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
@g = global ptr null
define void @clobber() noinline {
entry:
  %p = load ptr, ptr @g
  store <2 x i64> <i64 99, i64 98>, ptr %p
  ret void
}
define i64 @escaped() noinline {
entry:
  %s = alloca <2 x i64>
  store <2 x i64> <i64 1, i64 2>, ptr %s
  store ptr %s, ptr @g
  call void @clobber()
  %q = load <2 x i64>, ptr %s
  %x = extractelement <2 x i64> %q, i64 0
  ret i64 %x
}
define i32 @main() {
entry:
  %r = call i64 @escaped()
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "vecesc", body, rewrites=False)
    assert got["o2"]["stdout"] == printed(99)
    src = tmp_path / "vecesc.ll"
    assert "alloca <2 x i64>" in text_of(rllvm_ir_bin, src, "-O2", "escaped")


def test_constant_vector_store_stays_in_memory(rllvm_bin, rllvm_ir_bin, tmp_path):
    # A vector constant is written at the store. Promoting it would hand the
    # add a constant the lowerer does not load into %xmm.
    body = PRINTF + """
define i64 @cst() noinline {
entry:
  %s = alloca <2 x i64>
  store <2 x i64> <i64 10, i64 20>, ptr %s
  %v = load <2 x i64>, ptr %s
  %e = extractelement <2 x i64> %v, i64 0
  ret i64 %e
}
define i32 @main() {
entry:
  %r = call i64 @cst()
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "veccst", body, rewrites=False)
    assert got["o2"]["stdout"] == printed(10)
    src = tmp_path / "veccst.ll"
    assert "alloca <2 x i64>" in text_of(rllvm_ir_bin, src, "-O2", "cst")


def test_vector_loaded_as_another_element_type_stays_in_memory(rllvm_bin, rllvm_ir_bin, tmp_path):
    # `<4 x i64>` and `<4 x i32>` have the same lane count and different
    # element widths. The load reads the low 16 bytes; promoting would hand
    # it the stored `<4 x i64>`.
    body = PRINTF + """
define i64 @retyped() noinline {
entry:
  %s = alloca <4 x i64>
  store <4 x i64> <i64 1, i64 2, i64 3, i64 4>, ptr %s
  %n = load <4 x i32>, ptr %s
  %e = extractelement <4 x i32> %n, i64 0
  %z = zext i32 %e to i64
  ret i64 %z
}
define i32 @main() {
entry:
  %r = call i64 @retyped()
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "vecre", body, rewrites=False)
    assert got["o2"]["stdout"] == printed(1)
    src = tmp_path / "vecre.ll"
    assert "alloca <4 x i64>" in text_of(rllvm_ir_bin, src, "-O2", "retyped")


def scatter(name: str, order=(0, 1, 2, 3), shifts=(0, 8, 16, 24), masked=True, between="") -> str:
    """Store byte `shifts[i]` of an i32 at offset `i`, the offsets in `order`."""
    out = [f"define void @{name}(ptr %p, i32 %v) noinline {{", "entry:", "  %w = zext i32 %v to i64"]
    for n, i in enumerate(order):
        out += [f"  %p{i} = getelementptr i8, ptr %p, i64 {i}", f"  %s{i} = lshr i64 %w, {shifts[i]}"]
        cut = f"%s{i}"
        if masked:
            out.append(f"  %m{i} = and i64 {cut}, 255")
            cut = f"%m{i}"
        out += [f"  %b{i} = trunc i64 {cut} to i8", f"  store i8 %b{i}, ptr %p{i}"]
        if n == 1 and between:
            out.append(between)
    return "\n".join([*out, "  ret void", "}"]) + "\n"


def scattered(rllvm_bin, rllvm_ir_bin, tmp_path, name: str, func: str) -> str:
    """The -O2 IR of @f, once its -O2 code stores what clang's does."""
    body = PRINTF + func + """
define i32 @main() {
entry:
  %slot = alloca [2 x i32]
  store [2 x i32] zeroinitializer, ptr %slot
  %q = getelementptr i8, ptr %slot, i64 1
  call void @f(ptr %q, i32 -2023406815)
  %r = load i64, ptr %slot
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    optimize(rllvm_bin, tmp_path, name, body)
    return text_of(rllvm_ir_bin, tmp_path / f"{name}.ll", "-O2", "f")


@pytest.mark.parametrize("masked", [True, False])
def test_little_endian_byte_stores_become_one_store(rllvm_bin, rllvm_ir_bin, tmp_path, masked):
    folded = scattered(rllvm_bin, rllvm_ir_bin, tmp_path, "lestore", scatter("f", masked=masked))
    assert "store i32 %v" in folded
    assert "store i8" not in folded


@pytest.mark.parametrize("why, func", [
    ("big_endian", scatter("f", shifts=(24, 16, 8, 0))),
    ("same_byte_twice", scatter("f", shifts=(0, 8, 8, 24))),
    ("read_between", scatter("f", between="  %r = load volatile i8, ptr %p0")),
    ("written_between", scatter("f", between="  store i16 7, ptr %p1")),
])
def test_other_byte_stores_stay_separate(rllvm_bin, rllvm_ir_bin, tmp_path, why, func):
    folded = scattered(rllvm_bin, rllvm_ir_bin, tmp_path, why, func)
    assert folded.count("store i8") == 4
    assert "store i32" not in folded
