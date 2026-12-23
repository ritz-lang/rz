"""Witnesses for promoting allocas to SSA values across blocks (mem2reg).

ritz0 and ritz1 keep every local in an alloca and reload it in each block
that reads it. At -O1 and above rllvm promotes a scalar or whole-vector
alloca whose every use is a plain load or store of its own type: each load
becomes the value
stored on the paths that reach it, with a phi where paths merge. Each test
links rllvm -O0, rllvm -O2 and clang -O2 objects and compares what they print
(test_opt.optimize); the shape checks read the -O2 disassembly.
"""

from __future__ import annotations

import re
import subprocess

from test_opt import PRINTF, compile_obj, objdump, optimize, printed

# The ritz0 shape of `for i in 0..n: acc += i * k` with every local in an
# alloca: entry, cond, body, incr, end, as ritz0 names them.
SUM_LOOP = """
define i64 @sum(i64 %n.arg, i64 %k.arg) {
entry:
  %n = alloca i64
  %k = alloca i64
  %i = alloca i64
  %acc = alloca i64
  store i64 %n.arg, ptr %n
  store i64 %k.arg, ptr %k
  store i64 0, ptr %acc
  store i64 0, ptr %i
  br label %for.cond
for.cond:
  %i0 = load i64, ptr %i
  %n0 = load i64, ptr %n
  %c = icmp slt i64 %i0, %n0
  br i1 %c, label %for.body, label %for.end
for.body:
  %a0 = load i64, ptr %acc
  %i1 = load i64, ptr %i
  %k0 = load i64, ptr %k
  %p = mul i64 %i1, %k0
  %a1 = add i64 %a0, %p
  store i64 %a1, ptr %acc
  br label %for.incr
for.incr:
  %i2 = load i64, ptr %i
  %i3 = add i64 %i2, 1
  store i64 %i3, ptr %i
  br label %for.cond
for.end:
  %r = load i64, ptr %acc
  ret i64 %r
}
"""

MAIN_SUM = """
@gn = global i64 10
@gk = global i64 3
define i32 @main() {
entry:
  %n = load volatile i64, ptr @gn
  %k = load volatile i64, ptr @gk
  %r = call i64 @sum(i64 %n, i64 %k)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""


def frame_refs(text: str) -> int:
    """How many instructions address the frame: `(%rbp)` operands."""
    return len(re.findall(r"\(%rbp\)", text))


def loop_body(text: str) -> str:
    """The instructions between the function's first backward jump target
    and that jump: the loop, in a disassembly with one loop."""
    lines = [ln for ln in text.splitlines() if re.match(r"\s+[0-9a-f]+:\s", ln)]
    addr = [int(ln.split(":")[0], 16) for ln in lines]
    for at, ln in enumerate(lines):
        m = re.search(r"\bj[a-z]+\s+([0-9a-f]+)\s", ln)
        if m and int(m.group(1), 16) <= addr[at]:
            start = addr.index(int(m.group(1), 16))
            return "\n".join(lines[start:at + 1])
    raise AssertionError("no backward jump in:\n" + text)


def test_loop_locals_leave_the_frame(rllvm_bin, tmp_path):
    # sum(10, 3) = 3 * 45 = 135.
    got = optimize(rllvm_bin, tmp_path, "sumloop", PRINTF + SUM_LOOP + MAIN_SUM)
    assert got["o0"]["stdout"] == printed(135)
    loop0 = loop_body(objdump(got["o0"]["obj"], "sum"))
    loop2 = loop_body(objdump(got["o2"]["obj"], "sum"))
    # -O0 reloads i, n, k and acc from their allocas on every trip. Promoted,
    # i and acc are phis in registers and n, k never change: at most the two
    # incoming copies on the back edge touch the frame.
    assert frame_refs(loop0) >= 8, loop0
    assert frame_refs(loop2) <= 4, loop2
    assert len(loop2.splitlines()) < len(loop0.splitlines()), (loop0, loop2)
    # The exit test jumps straight out; the only unconditional jump is the
    # back edge.
    assert len(re.findall(r"\bjmp\b", loop2)) == 1, loop2


def test_a_diamond_merges_both_stores(rllvm_bin, tmp_path):
    # pick(c) stores 70 or 9 on the two arms; the join reads whichever ran.
    body = PRINTF + """
@g1 = global i64 1
@g0 = global i64 0
define i64 @pick(i64 %c) {
entry:
  %x = alloca i64
  store i64 1, ptr %x
  %t = icmp ne i64 %c, 0
  br i1 %t, label %yes, label %no
yes:
  store i64 70, ptr %x
  br label %join
no:
  %old = load i64, ptr %x
  %nine = add i64 %old, 8
  store i64 %nine, ptr %x
  br label %join
join:
  %v = load i64, ptr %x
  ret i64 %v
}
define i32 @main() {
entry:
  %a = load volatile i64, ptr @g1
  %b = load volatile i64, ptr @g0
  %ra = call i64 @pick(i64 %a)
  %rb = call i64 @pick(i64 %b)
  %r = mul i64 %ra, 100
  %s = add i64 %r, %rb
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %s)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "diamond", body)
    assert got["o0"]["stdout"] == printed(7009)
    assert frame_refs(objdump(got["o2"]["obj"], "pick")) < frame_refs(
        objdump(got["o0"]["obj"], "pick"))


def test_a_swap_through_allocas_reads_the_old_values(rllvm_bin, tmp_path):
    # fib by `t = a; a = b; b = t + b`: the loop header's phis take each
    # other's values, so their incoming copies must all read before any is
    # written. fib(50) = 12586269025.
    body = PRINTF + """
@gn = global i64 50
define i64 @fib(i64 %n.arg) {
entry:
  %n = alloca i64
  %a = alloca i64
  %b = alloca i64
  %t = alloca i64
  %i = alloca i64
  store i64 %n.arg, ptr %n
  store i64 0, ptr %a
  store i64 1, ptr %b
  store i64 0, ptr %i
  br label %cond
cond:
  %i0 = load i64, ptr %i
  %n0 = load i64, ptr %n
  %c = icmp slt i64 %i0, %n0
  br i1 %c, label %body, label %done
body:
  %a0 = load i64, ptr %a
  store i64 %a0, ptr %t
  %b0 = load i64, ptr %b
  store i64 %b0, ptr %a
  %t0 = load i64, ptr %t
  %b1 = load i64, ptr %b
  %s = add i64 %t0, %b1
  store i64 %s, ptr %b
  %i1 = add i64 %i0, 1
  store i64 %i1, ptr %i
  br label %cond
done:
  %r = load i64, ptr %a
  ret i64 %r
}
define i32 @main() {
entry:
  %n = load volatile i64, ptr @gn
  %r = call i64 @fib(i64 %n)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "swap", body)
    assert got["o0"]["stdout"] == printed(12586269025)


def test_nested_loops_carry_their_counters(rllvm_bin, tmp_path):
    # sum over i < 7, j < i of (i ^ j): an inner loop whose counter is reset
    # in the outer body, and an accumulator live across both. Python:
    # sum(i ^ j for i in range(7) for j in range(i)) = 84.
    body = PRINTF + """
@gn = global i64 7
define i64 @tri(i64 %n.arg) {
entry:
  %i = alloca i64
  %j = alloca i64
  %acc = alloca i64
  store i64 0, ptr %i
  store i64 0, ptr %acc
  br label %outer
outer:
  %i0 = load i64, ptr %i
  %oc = icmp slt i64 %i0, %n.arg
  br i1 %oc, label %outer.body, label %out
outer.body:
  store i64 0, ptr %j
  br label %inner
inner:
  %j0 = load i64, ptr %j
  %i1 = load i64, ptr %i
  %ic = icmp slt i64 %j0, %i1
  br i1 %ic, label %inner.body, label %outer.next
inner.body:
  %x = xor i64 %i1, %j0
  %a0 = load i64, ptr %acc
  %a1 = add i64 %a0, %x
  store i64 %a1, ptr %acc
  %j1 = add i64 %j0, 1
  store i64 %j1, ptr %j
  br label %inner
outer.next:
  %i2 = add i64 %i1, 1
  store i64 %i2, ptr %i
  br label %outer
out:
  %r = load i64, ptr %acc
  ret i64 %r
}
define i32 @main() {
entry:
  %n = load volatile i64, ptr @gn
  %r = call i64 @tri(i64 %n)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "nested", body)
    assert got["o0"]["stdout"] == printed(84)


def test_an_escaping_or_punned_alloca_stays_in_memory(rllvm_bin, tmp_path):
    # %e's address goes to @bump, which writes through it; %d is stored as an
    # i64 and read back as a double. Neither is a plain value, so both keep
    # their memory, and the loop around them still sees each write.
    # bump runs 4 times: e = 4; the double's bits read back are 2.0.
    body = PRINTF + """
@gn = global i64 4
define void @bump(ptr %p) {
entry:
  %v = load i64, ptr %p
  %w = add i64 %v, 1
  store i64 %w, ptr %p
  ret void
}
define i64 @run(i64 %n) {
entry:
  %e = alloca i64
  %d = alloca i64
  %i = alloca i64
  store i64 0, ptr %e
  store i64 4611686018427387904, ptr %d
  store i64 0, ptr %i
  br label %cond
cond:
  %i0 = load i64, ptr %i
  %c = icmp slt i64 %i0, %n
  br i1 %c, label %body, label %done
body:
  call void @bump(ptr %e)
  %i1 = add i64 %i0, 1
  store i64 %i1, ptr %i
  br label %cond
done:
  %ev = load i64, ptr %e
  %dv = load double, ptr %d
  %di = fptosi double %dv to i64
  %r = mul i64 %ev, 10
  %s = add i64 %r, %di
  ret i64 %s
}
define i32 @main() {
entry:
  %n = load volatile i64, ptr @gn
  %r = call i64 @run(i64 %n)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "escape", body)
    assert got["o0"]["stdout"] == printed(42)


# harland's vio_status_reset, as ritz1 emits it: write 0 to a device's
# status byte, then poll it with a volatile load until it reads 0 or a
# deadline call says stop. The promoted `status` slot becomes a phi, but the
# volatile load it takes each value from must stay in the loop. @tick plays
# the device: on its third call it clears the byte with a plain store.
STATUS_POLL = """
@dev = global i8 64
@ticks = global i64 0
define i1 @tick() noinline {
entry:
  %t = load i64, ptr @ticks
  %t1 = add i64 %t, 1
  store i64 %t1, ptr @ticks
  %done = icmp eq i64 %t1, 3
  br i1 %done, label %clear, label %out
clear:
  store i8 0, ptr @dev
  br label %out
out:
  %late = icmp sgt i64 %t1, 1000
  ret i1 %late
}
define i8 @reset(ptr %reg.arg) {
entry:
  %reg = alloca ptr
  %status = alloca i8
  store ptr %reg.arg, ptr %reg
  %r0 = load ptr, ptr %reg
  %s0 = load volatile i8, ptr %r0
  store i8 %s0, ptr %status
  br label %cond
cond:
  %s = load i8, ptr %status
  %busy = icmp ne i8 %s, 0
  br i1 %busy, label %more, label %done
more:
  %late = call i1 @tick()
  br i1 %late, label %done, label %body
body:
  %r1 = load ptr, ptr %reg
  %s1 = load volatile i8, ptr %r1
  store i8 %s1, ptr %status
  br label %cond
done:
  %v = load i8, ptr %status
  ret i8 %v
}
define i32 @main() {
entry:
  %v = call i8 @reset(ptr @dev)
  %w = zext i8 %v to i64
  %t = load i64, ptr @ticks
  %r = mul i64 %t, 1000
  %s = add i64 %r, %w
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %s)
  ret i32 0
}
"""


def test_a_volatile_status_poll_rereads_each_trip(rllvm_bin, tmp_path):
    # The byte reads 64 until the third tick clears it: three ticks, 0 last
    # read. A load hoisted out of the loop would spin to the deadline (1001
    # ticks) and return 64.
    got = optimize(rllvm_bin, tmp_path, "poll", PRINTF + STATUS_POLL)
    assert got["o0"]["stdout"] == printed(3000)
    loop2 = loop_body(objdump(got["o2"]["obj"], "reset"))
    # The volatile byte load is in the loop, through the register holding
    # %reg, not the frame.
    assert re.search(r"\bmov[zs]?b[lqw]?\s+\(%r(?!bp)[a-z0-9]+\)", loop2), loop2
    assert "call" in loop2, loop2


def test_a_local_inline_asm_writes_through_its_address(rllvm_bin, tmp_path):
    # harland's rdtsc: `low` and `high` are written by inline asm through
    # pointers held in two more locals. Their addresses escape, so both stay
    # in memory and the reads after the asm see the asm's stores.
    body = PRINTF + """
define i64 @stamp() {
entry:
  %low = alloca i32
  %high = alloca i32
  %low_ptr = alloca ptr
  %high_ptr = alloca ptr
  store i32 0, ptr %low
  store i32 0, ptr %high
  store ptr %low, ptr %low_ptr
  store ptr %high, ptr %high_ptr
  %lp = load ptr, ptr %low_ptr
  %hp = load ptr, ptr %high_ptr
  call void asm sideeffect "movl $$7, ($0)\\0Amovl $$5, ($1)", "r,r,~{memory}"(ptr %lp, ptr %hp)
  %h = load i32, ptr %high
  %h64 = zext i32 %h to i64
  %hs = shl i64 %h64, 32
  %l = load i32, ptr %low
  %l64 = zext i32 %l to i64
  %r = or i64 %hs, %l64
  ret i64 %r
}
define i32 @main() {
entry:
  %r = call i64 @stamp()
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "asmlocal", body)
    assert got["o0"]["stdout"] == printed((5 << 32) | 7)


def test_a_switch_with_two_edges_to_one_block(rllvm_bin, tmp_path):
    # Cases 1 and 2 both go to %two from the same block, so the phi at %two
    # has two entries from it; case 3 stores first. classify(1..4) = 5, 5, 8,
    # 6 -> 5586.
    body = PRINTF + """
define i64 @classify(i64 %v) {
entry:
  %x = alloca i64
  store i64 5, ptr %x
  switch i64 %v, label %other [ i64 1, label %two
                                i64 2, label %two
                                i64 3, label %three ]
three:
  store i64 8, ptr %x
  br label %two
other:
  store i64 6, ptr %x
  br label %two
two:
  %r = load i64, ptr %x
  ret i64 %r
}
@g = global i64 1
define i32 @main() {
entry:
  %a = load volatile i64, ptr @g
  %r1 = call i64 @classify(i64 %a)
  %b = add i64 %a, 1
  %r2 = call i64 @classify(i64 %b)
  %c = add i64 %a, 2
  %r3 = call i64 @classify(i64 %c)
  %d = add i64 %a, 3
  %r4 = call i64 @classify(i64 %d)
  %s1 = mul i64 %r1, 1000
  %s2 = mul i64 %r2, 100
  %s3 = mul i64 %r3, 10
  %t1 = add i64 %s1, %s2
  %t2 = add i64 %t1, %s3
  %t3 = add i64 %t2, %r4
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %t3)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "switch2", body)
    assert got["o0"]["stdout"] == printed(5586)


def test_an_unreachable_block_and_a_narrow_flag(rllvm_bin, tmp_path):
    # %dead has no predecessor yet loads and stores %x; %flag is an i1
    # alloca, and %b an i8 one whose read before any store on the first trip
    # is never used. count(5) = 5 trips with the flag set: 5 * 3 = 15.
    body = PRINTF + """
@gn = global i64 5
define i64 @count(i64 %n) {
entry:
  %x = alloca i64
  %flag = alloca i1
  %b = alloca i8
  store i64 0, ptr %x
  store i1 true, ptr %flag
  br label %loop
dead:
  %y = load i64, ptr %x
  %y1 = add i64 %y, 1000
  store i64 %y1, ptr %x
  br label %loop
loop:
  %x0 = load i64, ptr %x
  %f = load i1, ptr %flag
  %step = select i1 %f, i64 3, i64 1
  %x1 = add i64 %x0, %step
  store i64 %x1, ptr %x
  store i8 7, ptr %b
  %lim = mul i64 %n, 3
  %c = icmp slt i64 %x1, %lim
  br i1 %c, label %loop, label %done
done:
  %r = load i64, ptr %x
  ret i64 %r
}
define i32 @main() {
entry:
  %n = load volatile i64, ptr @gn
  %r = call i64 @count(i64 %n)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    got = optimize(rllvm_bin, tmp_path, "unreach", body)
    assert got["o0"]["stdout"] == printed(15)


# ritz0's memcpy, as it emits it: llvmlite's typed pointers and quoted names.
# clang 17 and later refuse typed pointers, so this one is checked against
# its own -O0 build and the bytes it must copy.
RITZ0_MEMCPY = """target triple = "x86_64-unknown-linux-gnu"
@"src" = global [12 x i8] c"hello world\\00"
@"dst" = global [12 x i8] zeroinitializer
@"gn" = global i64 12
declare i32 @"puts"(i8*)
define i8* @"copy"(i8* %"dest.arg", i8* %"src.arg", i64 %"n.arg")
{
entry:
  %"dest" = alloca i8*
  %"i" = alloca i64
  store i8* %"dest.arg", i8** %"dest"
  %"src" = alloca i8*
  store i8* %"src.arg", i8** %"src"
  %"n" = alloca i64
  store i64 %"n.arg", i64* %"n"
  %".11" = load i64, i64* %"n"
  store i64 0, i64* %"i"
  br label %"for.cond"
for.cond:
  %".14" = load i64, i64* %"i"
  %".15" = icmp slt i64 %".14", %".11"
  br i1 %".15", label %"for.body", label %"for.end"
for.body:
  %".17" = load i8*, i8** %"dest"
  %".18" = load i64, i64* %"i"
  %".19" = getelementptr i8, i8* %".17", i64 %".18"
  %".20" = load i8*, i8** %"src"
  %".21" = load i64, i64* %"i"
  %".22" = getelementptr i8, i8* %".20", i64 %".21"
  %".23" = load i8, i8* %".22"
  store i8 %".23", i8* %".19"
  br label %"for.incr"
for.incr:
  %".26" = load i64, i64* %"i"
  %".27" = add i64 %".26", 1
  store i64 %".27", i64* %"i"
  br label %"for.cond"
for.end:
  %".30" = load i8*, i8** %"dest"
  ret i8* %".30"
}
define i32 @"main"()
{
entry:
  %"n" = load volatile i64, i64* @"gn"
  %"d" = getelementptr [12 x i8], [12 x i8]* @"dst", i64 0, i64 0
  %"s" = getelementptr [12 x i8], [12 x i8]* @"src", i64 0, i64 0
  %"r" = call i8* @"copy"(i8* %"d", i8* %"s", i64 %"n")
  %".1" = call i32 @"puts"(i8* %"r")
  ret i32 0
}
"""


def test_ritz0_memcpy_loop_runs_from_registers(rllvm_bin, tmp_path):
    src = tmp_path / "memcpy.ll"
    src.write_text(RITZ0_MEMCPY)
    out = {}
    for level in ("-O0", "-O2"):
        obj = compile_obj(rllvm_bin, src, tmp_path / f"memcpy{level}.o", ["-c", level])
        exe = tmp_path / f"memcpy{level}"
        linked = subprocess.run(["clang", "-no-pie", str(obj), "-o", str(exe)],
                                capture_output=True, text=True)
        assert linked.returncode == 0, linked.stderr
        ran = subprocess.run([str(exe)], capture_output=True, timeout=30)
        assert (ran.returncode, ran.stdout) == (0, b"hello world\n")
        out[level] = loop_body(objdump(obj, "copy"))
    # -O0 reloads dest, src and i from the frame for each byte; promoted,
    # only the counter's incoming copy on the back edge may.
    assert frame_refs(out["-O0"]) >= 6, out["-O0"]
    assert frame_refs(out["-O2"]) <= 2, out["-O2"]
