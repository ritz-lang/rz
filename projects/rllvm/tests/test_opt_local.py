"""Witnesses for the folds picked out of the ritz1, Prism and netd profiles.

Each one compiles with rllvm -O0, rllvm -O2 and clang -O2. -O0 still has
the pattern. -O2 performs the rewrite. stdout and the exit status agree
with clang. A pattern that must stay (an unguarded overflow test, a
loop-carried aggregate, a byte gather split by a store) is asserted too.
"""

from __future__ import annotations

from test_opt import PRINTF, optimize, printed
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


def test_loop_carried_aggregate_stays_in_memory(rllvm_bin, rllvm_ir_bin, tmp_path):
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
    assert "alloca %Pair" in text_of(rllvm_ir_bin, src, "-O2", "carry")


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
