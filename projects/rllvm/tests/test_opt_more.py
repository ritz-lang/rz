"""Witnesses for the ten rewrites added after the first optimizing pipeline.

Each one compiles with rllvm -O0, rllvm -O2 and clang -O2, and the -O2
shape is the rewrite. -O0 still has the pattern the rewrite removes.
"""

from __future__ import annotations

import re

from test_opt import PRINTF, immediate, objdump, optimize, printed
from conftest import run


def ir_text(rllvm_ir_bin: str, src, level: str) -> str:
    dumped = run([rllvm_ir_bin, level, str(src)])
    assert dumped.returncode == 0, dumped.stderr
    return dumped.stdout


def fn_text(dump: str, name: str) -> str:
    """The printed body of `@name`, from its define line to the next define."""
    at = dump.find(f"@{name}(")
    assert at >= 0, dump
    # The define that owns this name, not a later mention.
    begin = dump.rfind("define", 0, at)
    assert begin >= 0, dump
    nxt = dump.find("\ndefine ", begin + 1)
    if nxt < 0:
        return dump[begin:]
    return dump[begin:nxt]


def has_div(text: str) -> bool:
    return re.search(r"\b(idiv|div)\b", text) is not None


def test_const_div_becomes_a_multiply_and_a_shift(rllvm_bin, rllvm_ir_bin, tmp_path):
    # 123456789 / 10 is 12345678 rem 9. The signed and unsigned forms agree
    # on this positive input; both must lose their divide.
    body = PRINTF + """
define i64 @f(i64 %x) {
entry:
  %q = sdiv i64 %x, 10
  %r = srem i64 %x, 10
  %u = udiv i64 %x, 10
  %s = add i64 %q, %r
  %t = add i64 %s, %u
  ret i64 %t
}
define i32 @main() {
entry:
  %a = call i64 @f(i64 123456789)
  %b = call i64 @f(i64 10)
  %c = add i64 %a, %b
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %c)
  %z = trunc i64 %c to i32
  ret i32 %z
}
"""
    got = optimize(rllvm_bin, tmp_path, "magicdiv", body)
    assert has_div(objdump(got["o0"]["obj"], "f"))
    assert not has_div(objdump(got["o2"]["obj"], "f"))
    src = tmp_path / "magicdiv.ll"
    assert "sdiv" in ir_text(rllvm_ir_bin, src, "-O0")
    assert "sdiv" not in ir_text(rllvm_ir_bin, src, "-O1")
    assert "udiv" not in ir_text(rllvm_ir_bin, src, "-O2")


def test_cast_chain_back_to_the_source_disappears(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i32 %x) {
entry:
  %w = zext i32 %x to i64
  %n = trunc i64 %w to i32
  %p = bitcast i32 %n to i32
  %z = zext i32 %p to i64
  ret i64 %z
}
define i32 @main() {
entry:
  %r = call i64 @f(i32 42)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "casts", body)
    assert got["o0"]["stdout"] == printed(42)
    src = tmp_path / "casts.ll"
    raw = ir_text(rllvm_ir_bin, src, "-O0")
    assert "trunc " in raw and "bitcast " in raw
    opt = ir_text(rllvm_ir_bin, src, "-O2")
    body_o = fn_text(opt, "f")
    assert "trunc " not in body_o
    assert "bitcast " not in body_o
    assert "zext " in body_o


def test_folding_a_byval_arguments_bitcast_keeps_the_byval(rllvm_bin, rllvm_ir_bin, tmp_path):
    # ritz0 passes a struct held in an enum payload as `bitcast i8* %p to
    # %S*` with `byval(%S)` on the call. The bitcast folds to %p; the call
    # must still pass a copy on the stack, since @g reads its argument there.
    # Losing the attribute passed the pointer in a register instead, and @g
    # read stack garbage: Goliath 2's chunk table under ritz0 at -O1.
    body = PRINTF + """
%S = type {i64, i64, i64}

define internal i64 @g(%S* byval(%S) align 8 %s) noinline {
entry:
  %pa = getelementptr %S, %S* %s, i32 0, i32 0
  %a = load i64, i64* %pa
  %pc = getelementptr %S, %S* %s, i32 0, i32 2
  %c = load i64, i64* %pc
  %r = add i64 %a, %c
  ret i64 %r
}
define i32 @main() {
entry:
  %buf = alloca [32 x i8], align 8
  %raw = getelementptr [32 x i8], [32 x i8]* %buf, i32 0, i32 8
  %s = bitcast i8* %raw to %S*
  %pa = getelementptr %S, %S* %s, i32 0, i32 0
  store i64 40, i64* %pa
  %pc = getelementptr %S, %S* %s, i32 0, i32 2
  store i64 2, i64* %pc
  %r = call i64 @g(%S* byval(%S) align 8 %s)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "byvalcast", body)
    assert got["o2"]["stdout"] == printed(42)
    src = tmp_path / "byvalcast.ll"
    for level in ("-O1", "-O2"):
        call = [line for line in fn_text(ir_text(rllvm_ir_bin, src, level), "main").splitlines()
                if "call i64 @g(" in line]
        assert len(call) == 1 and "byval(" in call[0], call


def test_select_arms_and_i1_identity_fold(rllvm_bin, rllvm_ir_bin, tmp_path):
    # Same arms yield %x. true/false yields %c, false/true yields not %c,
    # and those two i1 results add to 1, so every call returns %x + 1.
    body = PRINTF + """
define i64 @f(i64 %x, i1 %c) {
entry:
  %s = select i1 %c, i64 %x, i64 %x
  %t = select i1 %c, i1 true, i1 false
  %u = select i1 %c, i1 false, i1 true
  %a = zext i1 %t to i64
  %b = zext i1 %u to i64
  %r = add i64 %s, %a
  %q = add i64 %r, %b
  ret i64 %q
}
define i32 @main() {
entry:
  %a = call i64 @f(i64 10, i1 true)
  %b = call i64 @f(i64 10, i1 false)
  %c = add i64 %a, %b
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %c)
  %z = trunc i64 %c to i32
  ret i32 %z
}
"""
    got = optimize(rllvm_bin, tmp_path, "selects", body)
    assert got["o0"]["stdout"] == printed(22)
    src = tmp_path / "selects.ll"
    raw = fn_text(ir_text(rllvm_ir_bin, src, "-O0"), "f")
    assert raw.count("select ") == 3
    folded = fn_text(ir_text(rllvm_ir_bin, src, "-O1"), "f")
    assert "select " not in folded


def test_masked_compare_drops_the_impossible_edge(rllvm_bin, rllvm_ir_bin, tmp_path):
    # `%x & 7` is 0..7, so it is never 8. The 123456 return (0x1e240) is dead.
    body = PRINTF + """
define i64 @f(i64 %x) {
entry:
  %m = and i64 %x, 7
  %c = icmp eq i64 %m, 8
  br i1 %c, label %dead, label %live
live:
  ret i64 %x
dead:
  ret i64 123456
}
define i32 @main() {
entry:
  %r = call i64 @f(i64 4)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "maskcmp", body)
    assert got["o0"]["stdout"] == printed(4)
    assert immediate(got["o0"]["text"], "1e240")
    assert not immediate(got["o2"]["text"], "1e240")
    src = tmp_path / "maskcmp.ll"
    assert "label %dead" in ir_text(rllvm_ir_bin, src, "-O0")
    assert "label %dead" not in ir_text(rllvm_ir_bin, src, "-O1")


def test_masked_compare_with_the_constant_first_swaps_the_predicate(rllvm_bin, rllvm_ir_bin, tmp_path):
    # `4096 u< (%x & 4095)` is never true: the checked `4096 - (%x & 4095)`
    # expands to it, and folding it as `(%x & 4095) u< 4096` made every
    # page round-up trap. `8 u> (%x & 7)` is always true, so -O1 still
    # drops that edge. The wrong returns are 123456 (0x1e240) and 654321.
    body = PRINTF + """
define i64 @f(i64 %x) {
entry:
  %m = and i64 %x, 4095
  %c = icmp ult i64 4096, %m
  br i1 %c, label %wrong, label %next
next:
  %n = and i64 %x, 7
  %d = icmp ugt i64 8, %n
  br i1 %d, label %live, label %dead
live:
  ret i64 %x
wrong:
  ret i64 123456
dead:
  ret i64 654321
}
define i32 @main() {
entry:
  %r = call i64 @f(i64 4097)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "maskleft", body)
    assert got["o2"]["stdout"] == printed(4097)
    src = tmp_path / "maskleft.ll"
    folded = ir_text(rllvm_ir_bin, src, "-O1")
    assert "label %wrong" not in folded
    assert "label %dead" not in folded


def test_phi_with_identical_inputs_becomes_that_value(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i1 %c, i64 %v, ptr %p) {
entry:
  br i1 %c, label %a, label %b
a:
  store volatile i64 1, ptr %p
  br label %join
b:
  store volatile i64 2, ptr %p
  br label %join
join:
  %r = phi i64 [ %v, %a ], [ %v, %b ]
  ret i64 %r
}
define i32 @main() {
entry:
  %p = alloca i64
  %a = call i64 @f(i1 true, i64 15, ptr %p)
  %b = call i64 @f(i1 false, i64 15, ptr %p)
  %c = add i64 %a, %b
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %c)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "samephi", body)
    assert got["o0"]["stdout"] == printed(30)
    src = tmp_path / "samephi.ll"
    assert "phi " in fn_text(ir_text(rllvm_ir_bin, src, "-O0"), "f")
    assert "phi " not in fn_text(ir_text(rllvm_ir_bin, src, "-O2"), "f")


def test_diamond_arms_become_one_select(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i1 %c, i64 %x) {
entry:
  br i1 %c, label %yes, label %no
yes:
  %a = add i64 %x, 1
  br label %join
no:
  %b = add i64 %x, 2
  br label %join
join:
  %r = phi i64 [ %a, %yes ], [ %b, %no ]
  ret i64 %r
}
define i32 @main() {
entry:
  %a = call i64 @f(i1 true, i64 10)
  %b = call i64 @f(i1 false, i64 10)
  %c = add i64 %a, %b
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %c)
  %z = trunc i64 %c to i32
  ret i32 %z
}
"""
    got = optimize(rllvm_bin, tmp_path, "diamond", body)
    assert got["o0"]["stdout"] == printed(23)
    src = tmp_path / "diamond.ll"
    raw = fn_text(ir_text(rllvm_ir_bin, src, "-O0"), "f")
    assert "label %yes" in raw and "label %no" in raw and "phi " in raw
    folded = fn_text(ir_text(rllvm_ir_bin, src, "-O2"), "f")
    assert "select " in folded
    assert "phi " not in folded
    assert "label %yes" not in folded and "label %no" not in folded


def test_load_of_a_private_constant_global_folds(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
@g = private constant i64 42
define i64 @f() {
entry:
  %v = load i64, ptr @g
  ret i64 %v
}
define i32 @main() {
entry:
  %r = call i64 @f()
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "cglob", body)
    assert got["o0"]["stdout"] == printed(42)
    f0 = objdump(got["o0"]["obj"], "f")
    f2 = objdump(got["o2"]["obj"], "f")
    assert "(%rip)" in f0
    assert "(%rip)" not in f2
    src = tmp_path / "cglob.ll"
    assert "load " in fn_text(ir_text(rllvm_ir_bin, src, "-O0"), "f")
    assert "load " not in fn_text(ir_text(rllvm_ir_bin, src, "-O2"), "f")


def test_second_load_of_the_same_address_is_reused(rllvm_bin, rllvm_ir_bin, tmp_path):
    body = PRINTF + """
define i64 @f(ptr %p) {
entry:
  %a = load i64, ptr %p
  %k = add i64 %a, 1
  %b = load i64, ptr %p
  %c = add i64 %k, %b
  ret i64 %c
}
define i32 @main() {
entry:
  %p = alloca i64
  store i64 20, ptr %p
  %r = call i64 @f(ptr %p)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "reloads", body)
    assert got["o0"]["stdout"] == printed(41)
    src = tmp_path / "reloads.ll"
    assert fn_text(ir_text(rllvm_ir_bin, src, "-O0"), "f").count("load ") == 2
    assert fn_text(ir_text(rllvm_ir_bin, src, "-O2"), "f").count("load ") == 1


def test_invariant_mul_leaves_a_multi_block_loop(rllvm_bin, tmp_path):
    body = PRINTF + """
define i64 @work(i64 %a, i64 %n) {
entry:
  br label %header
header:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %s = phi i64 [ 0, %entry ], [ %s1, %body ]
  %c = icmp slt i64 %i, %n
  br i1 %c, label %body, label %exit
body:
  %k = mul i64 %a, %a
  %u = add i64 %k, 1
  %s1 = add i64 %s, %u
  %i1 = add i64 %i, 1
  br label %header
exit:
  ret i64 %s
}
define i32 @main() {
entry:
  %r = call i64 @work(i64 5, i64 4)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "mlicm", body)
    assert got["o0"]["stdout"] == printed(104)

    def imul_is_before_the_loop(text: str) -> bool:
        rows = []
        for line in text.splitlines():
            parsed = re.match(r"\s*([0-9a-f]+):(.*)$", line)
            if parsed:
                rows.append((int(parsed.group(1), 16), parsed.group(2)))
        heads = []
        for addr, rest in rows:
            jump = re.search(r"\bj[a-z]*\s+([0-9a-f]+)\b", rest)
            if jump and int(jump.group(1), 16) < addr:
                heads.append(int(jump.group(1), 16))
        assert heads, text
        imuls = [addr for addr, rest in rows if re.search(r"\bimul\b", rest)]
        assert imuls, text
        return all(addr < min(heads) for addr in imuls)

    assert not imul_is_before_the_loop(objdump(got["o0"]["obj"], "work"))
    assert imul_is_before_the_loop(objdump(got["o2"]["obj"], "work"))


def test_induction_gep_becomes_a_pointer_bump(rllvm_bin, rllvm_ir_bin, tmp_path):
    # Four i32 elements, 1+2+3+4. The index scale is 4; the bump adds 4.
    body = PRINTF + """
@arr = global [4 x i32] [i32 1, i32 2, i32 3, i32 4]
define i64 @sum(ptr %base, i64 %n) {
entry:
  br label %header
header:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %k = phi i64 [ 0, %entry ], [ %k1, %body ]
  %acc = phi i64 [ 0, %entry ], [ %acc1, %body ]
  %c = icmp slt i64 %k, %n
  br i1 %c, label %body, label %exit
body:
  %p = getelementptr i32, ptr %base, i64 %i
  %v = load i32, ptr %p
  %w = sext i32 %v to i64
  %acc1 = add i64 %acc, %w
  %i1 = add i64 %i, 1
  %k1 = add i64 %k, 1
  br label %header
exit:
  ret i64 %acc
}
define i32 @main() {
entry:
  %r = call i64 @sum(ptr @arr, i64 4)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "pbump", body)
    assert got["o0"]["stdout"] == printed(10)
    s0 = objdump(got["o0"]["obj"], "sum")
    s2 = objdump(got["o2"]["obj"], "sum")
    scaled = r"\(%\w+,%\w+,4\)"
    assert re.search(scaled, s0), s0
    assert not re.search(scaled, s2), s2
    src = tmp_path / "pbump.ll"
    raw = fn_text(ir_text(rllvm_ir_bin, src, "-O0"), "sum")
    assert "getelementptr i32" in raw
    folded = fn_text(ir_text(rllvm_ir_bin, src, "-O2"), "sum")
    assert "getelementptr i32" not in folded


def test_narrow_induction_index_is_not_a_pointer_bump(rllvm_bin, rllvm_ir_bin, tmp_path):
    # 130 steps of an i8 index: 0..127, then -128 and -127. Those
    # sign-extended offsets sum to 7873. A bump that ignores the width
    # walks 0..129 and sums to 8385.
    body = PRINTF + """
@base = global i8 0
define i64 @sum(i64 %n) {
entry:
  br label %header
header:
  %i = phi i8 [ 0, %entry ], [ %i1, %body ]
  %k = phi i64 [ 0, %entry ], [ %k1, %body ]
  %acc = phi i64 [ 0, %entry ], [ %acc1, %body ]
  %c = icmp slt i64 %k, %n
  br i1 %c, label %body, label %exit
body:
  %p = getelementptr i8, ptr @base, i8 %i
  %pi = ptrtoint ptr %p to i64
  %bi = ptrtoint ptr @base to i64
  %d = sub i64 %pi, %bi
  %acc1 = add i64 %acc, %d
  %i1 = add i8 %i, 1
  %k1 = add i64 %k, 1
  br label %header
exit:
  ret i64 %acc
}
define i32 @main() {
entry:
  %r = call i64 @sum(i64 130)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "narrow", body)
    assert got["o0"]["stdout"] == printed(7873)
    src = tmp_path / "narrow.ll"
    raw = fn_text(ir_text(rllvm_ir_bin, src, "-O0"), "sum")
    assert "getelementptr i8" in raw
    folded = fn_text(ir_text(rllvm_ir_bin, src, "-O2"), "sum")
    assert "getelementptr i8" in folded
