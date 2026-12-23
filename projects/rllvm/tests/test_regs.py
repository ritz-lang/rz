"""Witnesses for the register assignment around cold trap blocks.

ritz1 and ritz0 check every `+ - *`, index and shift: each check branches to
a block that writes a message, exits and ends in `unreachable`, laid out
between the hot blocks of the loop it guards. A call there clobbers every
caller-saved register, but nothing outside the block is live after it: the
block never returns. So the values a loop carries across such a block keep
their registers (DESIGN.md "Optimization bar"). Each witness links rllvm's
object and clang's, and checks stdout and exit status; the code checks count
stack operands.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from test_opt import compile_obj, objdump, run_linked

HEAD = 'target triple = "x86_64-unknown-linux-gnu"\n'

PRINTF = """
@fmt = private constant [6 x i8] c"%lld\\0A\\00"
@msg = private constant [5 x i8] c"trap\\0A"
declare i32 @printf(ptr, ...)
"""

# ritz1's trap: write the message to stderr, then exit(1).
RITZ_TRAP = """
  %m = ptrtoint ptr @msg to i64
  %w = call i64 asm sideeffect "syscall", "=&{rax},{rax},{rdi},{rsi},{rdx},~{rcx},~{r11},~{memory}"(i64 1, i64 2, i64 %m, i64 5)
  %x = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 1)
  unreachable
"""

# `work` sums 3*i+k over i < n for eight k live across the loop, with a
# guard on `i` whose failure is `{trap}`. Eight carried values and the
# counter outnumber the seven allocatable registers.
WORK = """
define i64 @work(i64 %n, i64 %limit) {{
entry:
  %k0 = add i64 %n, 1
  %k1 = add i64 %n, 2
  %k2 = add i64 %n, 3
  %k3 = add i64 %n, 4
  %k4 = add i64 %n, 5
  %k5 = add i64 %n, 6
  %k6 = add i64 %n, 7
  %k7 = add i64 %n, 8
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %ok ]
  %s = phi i64 [ 0, %entry ], [ %s9, %ok ]
  %bad = icmp sgt i64 %i, %limit
  br i1 %bad, label %trap, label %ok
trap:
{trap}
ok:
  %t = mul i64 %i, 3
  %s1 = add i64 %s, %t
  %s2 = add i64 %s1, %k0
  %s3 = xor i64 %s2, %k1
  %s4 = add i64 %s3, %k2
  %s5 = sub i64 %s4, %k3
  %s6 = add i64 %s5, %k4
  %s7 = xor i64 %s6, %k5
  %s8 = add i64 %s7, %k6
  %s9 = sub i64 %s8, %k7
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, %n
  br i1 %more, label %loop, label %done
done:
  ret i64 %s9
}}
"""

MAIN = """
define i32 @main() {{
entry:
  %r = call i64 @work(i64 {n}, i64 {limit})
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}}
"""


def module(trap: str, n: int = 1000, limit: int = 1 << 40) -> str:
    return HEAD + PRINTF + WORK.format(trap=trap) + MAIN.format(n=n, limit=limit)


def build(tool: str, tmp: Path, name: str, text: str, flags: list[str]) -> tuple[Path, int, bytes]:
    src = tmp / f"{name}.ll"
    src.write_text(text)
    obj = compile_obj(tool, src, tmp / f"{name}-{Path(tool).name}.o", flags)
    status, stdout = run_linked(obj, tmp / f"{name}-{Path(tool).name}")
    return obj, status, stdout


def stack_operands(obj: Path, symbol: str) -> int:
    """Memory operands addressed off %rbp in `symbol`: slot traffic."""
    return objdump(obj, symbol).count("(%rbp)")


def loop_stack_operands(obj: Path, symbol: str) -> int:
    """(%rbp) operands on a backward edge, the prologue's saves excluded."""
    text = objdump(obj, symbol)
    rows: list[tuple[int, str]] = []
    for line in text.splitlines():
        if ":" not in line or "\t" not in line:
            continue
        addr_s, _, rest = line.partition(":")
        try:
            addr = int(addr_s.strip().split()[-1], 16)
        except ValueError:
            continue
        rows.append((addr, rest))
    most = 0
    saw = False
    for addr, rest in rows:
        parts = rest.split()
        if "jmp" not in parts:
            continue
        at = parts.index("jmp")
        if at + 1 >= len(parts):
            continue
        try:
            target = int(parts[at + 1], 16)
        except ValueError:
            continue
        if target >= addr:
            continue
        saw = True
        n = sum(1 for at, body in rows if target <= at <= addr and "(%rbp)" in body)
        if n > most:
            most = n
    if not saw:
        return stack_operands(obj, symbol)
    return most


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_sealed_trap_costs_the_loop_no_stack_traffic(rllvm_bin, tmp_path, level):
    """A trap block whose only call is its own costs what a `ret` there
    costs: the loop's values stay in registers across it."""
    trapping, status, out = build(rllvm_bin, tmp_path, "trap", module(RITZ_TRAP), ["-c", level])
    plain, plain_status, plain_out = build(rllvm_bin, tmp_path, "plain", module("  ret i64 -1"), ["-c", level])
    assert (status, out) == (plain_status, plain_out)
    # The trap's own values: %m stored and read, %w and %x stored.
    assert stack_operands(trapping, "work") <= stack_operands(plain, "work") + 4, (
        objdump(trapping, "work"))


@pytest.mark.parametrize("level", ["-O0", "-O2"])
@pytest.mark.parametrize("n, limit", [(1000, 1 << 40), (1000, 500)])
def test_trap_under_register_pressure_matches_clang(rllvm_bin, tmp_path, level, n, limit):
    """Nine values live across the trap block, which needs scratch
    registers of its own: the loop's sum is clang's, and a taken trap
    exits as clang's does."""
    text = module(RITZ_TRAP, n, limit)
    _, status, out = build(rllvm_bin, tmp_path, "pressure", text, ["-c", level])
    _, want_status, want_out = build("clang", tmp_path, "pressure", text, ["-c", "-O2"])
    assert (status, out) == (want_status, want_out)


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_dead_end_reading_a_loop_value_matches_clang(rllvm_bin, tmp_path, level):
    """A dead-end block that reads a value defined outside it is not
    sealed: that value is still there for its call to pass."""
    trap = """
  %code = trunc i64 %k3 to i32
  %w = call i64 asm sideeffect "syscall", "={rax},{rax},{rdi},~{rcx},~{r11},~{memory}"(i64 60, i64 %k3)
  unreachable
"""
    for limit in (1 << 40, 500):
        text = module(trap, 1000, limit)
        _, status, out = build(rllvm_bin, tmp_path, "unsealed", text, ["-c", level])
        _, want_status, want_out = build("clang", tmp_path, "unsealed", text, ["-c", "-O2"])
        assert (status, out) == (want_status, want_out)
        if limit == 500:
            assert status == 1004 % 256


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_eviction_inside_a_loop_matches_clang(rllvm_bin, tmp_path, level):
    """Nine values live across a loop whose header needs a scratch
    register: a value moved to its slot there must be right on every trip,
    not only the first (AGAST #5739)."""
    text = module("  ret i64 -1")
    _, status, out = build(rllvm_bin, tmp_path, "evict", text, ["-c", level])
    _, want_status, want_out = build("clang", tmp_path, "evict", text, ["-c", "-O2"])
    assert (status, out) == (want_status, want_out) == (0, b"3493412\n")


# A loop whose body divides, takes a remainder and shifts by a runtime
# count: the fixed-register forms, with the counter and the sum live across
# each. Constant divisor and bound keep the live values within the four
# registers outside %rax, %rdx and %rcx.
FIXED = """
@fmt = private constant [6 x i8] c"%lld\\0A\\00"
declare i32 @printf(ptr, ...)
define i64 @work() {
entry:
  br label %loop
loop:
  %i = phi i64 [ 1, %entry ], [ %i1, %loop ]
  %s = phi i64 [ 0, %entry ], [ %s3, %loop ]
  %q = udiv i64 %s, 7
  %s1 = add i64 %s, %q
  %r = srem i64 %i, 7
  %k = and i64 %i, 7
  %sh = shl i64 %r, %k
  %s2 = add i64 %s1, %sh
  %s3 = add i64 %s2, %i
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, 1000
  br i1 %more, label %loop, label %done
done:
  ret i64 %s3
}
define i32 @main() {
entry:
  %r = call i64 @work()
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_values_keep_registers_across_a_divide_and_a_shift(rllvm_bin, tmp_path, level):
    """A divide and a runtime shift work in %rax, %rdx and %rcx: the loop's
    values live in other registers across them and the results are clang's,
    with nothing on the stack."""
    text = HEAD + FIXED
    obj, status, out = build(rllvm_bin, tmp_path, "fixed", text, ["-c", level])
    _, want_status, want_out = build("clang", tmp_path, "fixed", text, ["-c", "-O2"])
    assert (status, out) == (want_status, want_out)
    assert stack_operands(obj, "work") == 0, objdump(obj, "work")


# Phis that trade values on the back edge: `p, q = q, p` and a rotation
# of three. In registers, the copies form a 2-cycle and a 3-cycle.
SWAPS = """
@fmt = private constant [6 x i8] c"%lld\\0A\\00"
declare i32 @printf(ptr, ...)
define i64 @work() {
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
  %p = phi i64 [ 4, %entry ], [ %q, %loop ]
  %q = phi i64 [ 5, %entry ], [ %p, %loop ]
  %x = phi i64 [ 1, %entry ], [ %y, %loop ]
  %y = phi i64 [ 2, %entry ], [ %z, %loop ]
  %z = phi i64 [ 3, %entry ], [ %x, %loop ]
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, 50
  br i1 %more, label %loop, label %done
done:
  %xz = mul i64 %x, 100
  %yz = mul i64 %y, 10
  %r0 = add i64 %xz, %yz
  %r1 = add i64 %r0, %z
  %pq = mul i64 %p, 10000
  %qq = mul i64 %q, 1000
  %r2 = add i64 %r1, %pq
  %r = add i64 %r2, %qq
  ret i64 %r
}
define i32 @main() {
entry:
  %r = call i64 @work()
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_phis_that_trade_values_on_the_back_edge_match_clang(rllvm_bin, tmp_path, level):
    """Each phi's register takes its incoming value on the edge, all read
    before any is written: a swap and a three-way rotation come out as
    clang's, with no phi copy through the stack."""
    text = HEAD + SWAPS
    obj, status, out = build(rllvm_bin, tmp_path, "swaps", text, ["-c", level])
    _, want_status, want_out = build("clang", tmp_path, "swaps", text, ["-c", "-O2"])
    assert (status, out) == (want_status, want_out)
    assert stack_operands(obj, "work") == 0, objdump(obj, "work")


# A loop that calls an opaque function each trip: its counter, its sum and
# `%n` are live across the call.
ACROSS_CALL = """
@fmt = private constant [6 x i8] c"%lld\\0A\\00"
declare i32 @printf(ptr, ...)
define i64 @twice(i64 %x) noinline {
entry:
  %y = shl i64 %x, 1
  ret i64 %y
}
define i64 @work(i64 %n) {
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
  %s = phi i64 [ 0, %entry ], [ %s1, %loop ]
  %t = call i64 @twice(i64 %i)
  %s1 = add i64 %s, %t
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, %n
  br i1 %more, label %loop, label %done
done:
  ret i64 %s1
}
define i32 @main() {
entry:
  %r = call i64 @work(i64 1000)
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""


def test_values_live_across_a_call_keep_callee_saved_registers(rllvm_bin, tmp_path):
    """The callee keeps %rbx and %r12-%r15: the loop's values stay in them
    across each call, and the prologue saves the ones used."""
    text = HEAD + ACROSS_CALL
    obj, status, out = build(rllvm_bin, tmp_path, "across", text, ["-c", "-O2"])
    _, want_status, want_out = build("clang", tmp_path, "across", text, ["-c", "-O2"])
    assert (status, out) == (want_status, want_out)
    work = objdump(obj, "work")
    body = work[work.index("\tcall "):work.index("\tjmp ")]
    # Only the call's own result goes through its slot: stored, read back.
    assert body.count("(%rbp)") <= 2, work
    assert "%rbx" in work, work


def test_kernel_model_code_keeps_to_caller_saved_registers(rllvm_bin, tmp_path):
    """A kernel frame stays small: no callee-saved register, no save slot."""
    text = 'target triple = "x86_64-unknown-none"\n' + ACROSS_CALL.split("define i32 @main")[0].replace(
        '@fmt = private constant [6 x i8] c"%lld\\0A\\00"\ndeclare i32 @printf(ptr, ...)\n', "")
    src = tmp_path / "kern.ll"
    src.write_text(text)
    obj = compile_obj(rllvm_bin, src, tmp_path / "kern.o", ["-c", "-O2", "-mcmodel=kernel"])
    work = objdump(obj, "work")
    assert not any(r in work for r in ("%rbx", "%r12", "%r13", "%r14", "%r15")), work


# Five words and an index carried across a round, plus the one-use temps of
# the boolean function and the rotates. The shape of SHA-1's compress loop.
# The carried words outlive every temp, so a scratch must not park them in
# the frame for the whole round.
CARRY = """
@fmt = private constant [6 x i8] c"%lld\\0A\\00"
declare i32 @printf(ptr, ...)
define i64 @carry(ptr %w) {
entry:
  br label %loop
loop:
  %a = phi i32 [ 1732584193, %entry ], [ %step, %loop ]
  %b = phi i32 [ -271733879, %entry ], [ %a, %loop ]
  %c = phi i32 [ -1732584194, %entry ], [ %crot, %loop ]
  %d = phi i32 [ 271733878, %entry ], [ %c, %loop ]
  %e = phi i32 [ -1009589776, %entry ], [ %d, %loop ]
  %t = phi i64 [ 0, %entry ], [ %t1, %loop ]
  %bz = zext i32 %b to i64
  %cz = zext i32 %c to i64
  %and1 = and i64 %bz, %cz
  %notb = xor i64 %bz, -1
  %dz = zext i32 %d to i64
  %and2 = and i64 %notb, %dz
  %f = or i64 %and1, %and2
  %az = zext i32 %a to i64
  %shl = shl i64 %az, 5
  %shr = lshr i64 %az, 27
  %rot = or i64 %shl, %shr
  %s1 = add i64 %rot, %f
  %ez = zext i32 %e to i64
  %s2 = add i64 %s1, %ez
  %s3 = add i64 %s2, 1518500249
  %wp = getelementptr i32, ptr %w, i64 %t
  %wv = load i32, ptr %wp
  %wz = zext i32 %wv to i64
  %s4 = add i64 %s3, %wz
  %step = trunc i64 %s4 to i32
  %b2 = zext i32 %b to i64
  %cshl = shl i64 %b2, 2
  %cshr = lshr i64 %b2, 30
  %crot64 = or i64 %cshl, %cshr
  %crot = trunc i64 %crot64 to i32
  %t1 = add i64 %t, 1
  %more = icmp slt i64 %t1, 20
  br i1 %more, label %loop, label %done
done:
  %aw = zext i32 %step to i64
  %bw = zext i32 %a to i64
  %sum = add i64 %aw, %bw
  ret i64 %sum
}
define i32 @main() {
entry:
  %w = alloca [20 x i32], align 4
  br label %fill
fill:
  %i = phi i64 [ 0, %entry ], [ %i1, %fill ]
  %p = getelementptr [20 x i32], ptr %w, i64 0, i64 %i
  %iv = trunc i64 %i to i32
  store i32 %iv, ptr %p
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, 20
  br i1 %more, label %fill, label %go
go:
  %r = call i64 @carry(ptr %w)
  %n = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""


def test_carried_words_stay_in_registers_across_a_round(rllvm_bin, tmp_path):
    """A round's five words and its index stay in registers: the one-use
    temps of the round do not push them into the frame."""
    text = HEAD + CARRY
    obj, status, out = build(rllvm_bin, tmp_path, "carry", text, ["-c", "-O2"])
    _, want_status, want_out = build("clang", tmp_path, "carry", text, ["-c", "-O2"])
    assert (status, out) == (want_status, want_out)
    assert loop_stack_operands(obj, "carry") <= 2, objdump(obj, "carry")


# The SHA-1 collision check's per-word step: a constant-displacement load,
# then `((xor >> 29) & 1) - 1` or'd into a mask. The displacement belongs
# on the load, and the arithmetic shift is a 32-bit sar.
BIT = """
@words = constant [8 x i32] [i32 -2147483648, i32 536870912, i32 1, i32 -1, i32 29, i32 65535, i32 0, i32 42]
define i64 @bit(ptr %w) noinline {
entry:
  %p0 = getelementptr i8, ptr %w, i64 0
  %a0 = load i32, ptr %p0
  %p1 = getelementptr i8, ptr %w, i64 4
  %a1 = load i32, ptr %p1
  %x = xor i32 %a0, %a1
  %s = ashr i32 %x, 29
  %m = and i32 %s, 1
  %d = sub i32 %m, 1
  %o = or i32 %d, -42180737
  %q0 = getelementptr i8, ptr %w, i64 8
  %b0 = load i32, ptr %q0
  %q1 = getelementptr i8, ptr %w, i64 12
  %b1 = load i32, ptr %q1
  %q2 = getelementptr i8, ptr %w, i64 16
  %b2 = load i32, ptr %q2
  %q3 = getelementptr i8, ptr %w, i64 20
  %b3 = load i32, ptr %q3
  %q4 = getelementptr i8, ptr %w, i64 24
  %b4 = load i32, ptr %q4
  %q5 = getelementptr i8, ptr %w, i64 28
  %b5 = load i32, ptr %q5
  %u0 = xor i32 %o, %b0
  %u1 = xor i32 %u0, %b1
  %u2 = xor i32 %u1, %b2
  %u3 = xor i32 %u2, %b3
  %u4 = xor i32 %u3, %b4
  %u5 = xor i32 %u4, %b5
  %z = zext i32 %u5 to i64
  ret i64 %z
}
define i32 @main() {
entry:
  %r = call i64 @bit(ptr @words)
  %n = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""


def test_narrow_shift_and_displacement_load_match_clang(rllvm_bin, tmp_path):
    """A 32-bit arithmetic shift is one sar, and a constant getelementptr
    is the load's displacement. The address is not stored and reloaded."""
    text = HEAD + PRINTF + BIT
    obj, status, out = build(rllvm_bin, tmp_path, "bit", text, ["-c", "-O2", "-fPIC"])
    _, want_status, want_out = build("clang", tmp_path, "bit", text, ["-c", "-O2", "-fPIC"])
    assert (status, out) == (want_status, want_out)
    dumped = objdump(obj, "bit")
    assert "movslq" not in dumped, dumped
    assert "0x4(" in dumped, dumped
    assert "\tadd" not in dumped, dumped
    assert "\tlea" not in dumped, dumped


def loop_witness(live: int, reads: int, body: str, extra: str = "") -> str:
    """`work` keeps `live` words across a loop and reads each once per trip;
    `%hot` outlives the loop and is read `reads` times in it."""
    defs = "\n".join(f"  %k{i} = add i64 %n, {i + 1}" for i in range(live))
    steps, last = [], "%s"
    for i in range(live):
        steps.append(f"  %a{i} = xor i64 {last}, %k{i}")
        last = f"%a{i}"
    for i in range(reads):
        steps.append(f"  %h{i} = add i64 {last}, %hot")
        last = f"%h{i}"
    return HEAD + PRINTF + f"""
@cells = global [64 x {{ i64, i64, i64 }}] zeroinitializer
define i64 @work(ptr %p, i64 %n) noinline {{
entry:
  %hot = xor i64 %n, 85
{defs}
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
  %s = phi i64 [ 0, %entry ], [ %s1, %loop ]
{chr(10).join(steps)}
{body.format(last=last)}
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, 40
  br i1 %more, label %loop, label %done
done:
  %r = add i64 %s1, %hot
  ret i64 %r
}}
define i32 @main() {{
entry:
  %r = call i64 @work(ptr @cells, i64 9)
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}}
"""


def test_a_scratch_takes_a_free_callee_saved_register(rllvm_bin, tmp_path):
    """The loop's words fill the caller-saved registers and the scaled index
    needs a scratch copy: it comes from %rbx or %r12-%r15, not from a word
    the loop reads every trip."""
    text = loop_witness(2, 1, """  %e = getelementptr { i64, i64, i64 }, ptr %p, i64 %i
  store i64 {last}, ptr %e
  %v = load i64, ptr %e
  %s1 = add i64 %v, %i""".replace("{ i64, i64, i64 }", "{{ i64, i64, i64 }}"))
    obj, status, out = build(rllvm_bin, tmp_path, "scratch", text, ["-c", "-O2"])
    _, want_status, want_out = build("clang", tmp_path, "scratch", text, ["-c", "-O2"])
    assert (status, out) == (want_status, want_out)
    loop = objdump(obj, "work")
    assert loop_stack_operands(obj, "work") == 0, loop


def test_pressure_spills_the_word_read_least(rllvm_bin, tmp_path):
    """Thirteen words outnumber the twelve registers. The one read six times
    a trip keeps its register though it lives longest; one read once does
    not."""
    text = loop_witness(12, 6, "  %s1 = add i64 {last}, %i")
    obj, status, out = build(rllvm_bin, tmp_path, "pressure", text, ["-c", "-O2"])
    _, want_status, want_out = build("clang", tmp_path, "pressure", text, ["-c", "-O2"])
    assert (status, out) == (want_status, want_out)
    assert loop_stack_operands(obj, "work") <= 4, objdump(obj, "work")


def test_a_constant_operand_is_an_immediate(rllvm_bin, tmp_path):
    """add, sub, and, or and xor take an imm32 as it is, sign-extended at
    64 bits. A constant outside that range still goes through a register."""
    text = HEAD + PRINTF + """
define i64 @work(i64 %x, i32 %y) noinline {
entry:
  %a = add i64 %x, 100
  %b = xor i64 %a, -7
  %c = or i64 %b, 4096
  %d = and i64 %c, -17
  %y1 = sub i32 %y, 77
  %y2 = and i32 %y1, -256
  %z = zext i32 %y2 to i64
  %e = add i64 %d, %z
  ret i64 %e
}
define i64 @wide(i64 %x) noinline {
entry:
  %a = and i64 %x, 4294967295
  %b = xor i64 %a, 2147483648
  ret i64 %b
}
define i32 @main() {
entry:
  %r = call i64 @work(i64 -123456789012, i32 -5)
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %w = call i64 @wide(i64 -3)
  %v = call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 0
}
"""
    obj, status, out = build(rllvm_bin, tmp_path, "imm", text, ["-c", "-O2"])
    _, want_status, want_out = build("clang", tmp_path, "imm", text, ["-c", "-O2"])
    assert (status, out) == (want_status, want_out)
    work = objdump(obj, "work")
    loaded = [line for line in work.splitlines() if "mov " in line and "$0x" in line]
    assert loaded == [], work


def frame_operands(code: str) -> list[str]:
    """The lines of `code` that read or write the frame."""
    return [line for line in code.splitlines() if "(%rbp)" in line]


def same_as_clang(rllvm_bin, tmp_path, stem: str, text: str, level: str = "-O2") -> Path:
    """Build `text` with rllvm and clang, check both print the same, return rllvm's object."""
    obj, status, out = build(rllvm_bin, tmp_path, stem, text, ["-c", level])
    _, want_status, want_out = build("clang", tmp_path, stem, text, ["-c", level])
    assert (status, out) == (want_status, want_out)
    return obj


def test_a_parameter_goes_straight_to_its_register(rllvm_bin, tmp_path):
    """A leaf function's parameters stay in registers from the first
    instruction: none is written to the frame to be read back. The narrow
    ones arrive with rubbish above their width."""
    text = HEAD + PRINTF + """
define i64 @work(i64 %a, i64 %b, i32 %c, i8 %d, i1 %e, i16 %f) noinline {
entry:
  %c1 = zext i32 %c to i64
  %d1 = zext i8 %d to i64
  %e1 = zext i1 %e to i64
  %f1 = zext i16 %f to i64
  %s1 = sub i64 %b, %a
  %s2 = add i64 %s1, %c1
  %s3 = xor i64 %s2, %d1
  %s4 = add i64 %s3, %e1
  %s5 = sub i64 %s4, %f1
  ret i64 %s5
}
@fn = global ptr @work
define i32 @main() {
entry:
  %f = load volatile ptr, ptr @fn
  %r = call i64 %f(i64 3, i64 10, i64 -4294967289, i64 -1280, i64 254, i64 -65531)
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    obj = same_as_clang(rllvm_bin, tmp_path, "params", text)
    work = objdump(obj, "work")
    assert frame_operands(work) == [], work


def test_a_call_result_and_its_arguments_stay_in_registers(rllvm_bin, tmp_path):
    """A call's result is used from the register it is given, and a value
    whose last use is a call's argument moves straight to the argument
    register."""
    text = HEAD + PRINTF + """
define i64 @leaf(i64 %a, i64 %b) noinline {
entry:
  %r = mul i64 %a, %b
  ret i64 %r
}
define i64 @work(i64 %a, i64 %b) noinline {
entry:
  %x = add i64 %a, 5
  %y = xor i64 %b, 9
  %r = call i64 @leaf(i64 %x, i64 %y)
  %s = add i64 %r, 1
  %t = call i64 @leaf(i64 %s, i64 %r)
  %u = sub i64 %t, 7
  ret i64 %u
}
define i32 @main() {
entry:
  %r = call i64 @work(i64 3, i64 10)
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    obj = same_as_clang(rllvm_bin, tmp_path, "results", text)
    work = objdump(obj, "work")
    assert frame_operands(work) == [], work


# Every permutation shape an argument list can ask for: a swap, a rotation of
# all six, one register read twice while its own is overwritten, and a
# rotation beside a constant and an address.
SHUFFLE = HEAD + PRINTF + """
@seen = global i64 0
define void @show(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e, i64 %f) noinline {
entry:
  %a1 = mul i64 %a, 100000
  %b1 = mul i64 %b, 10000
  %c1 = mul i64 %c, 1000
  %d1 = mul i64 %d, 100
  %e1 = mul i64 %e, 10
  %s1 = add i64 %a1, %b1
  %s2 = add i64 %s1, %c1
  %s3 = add i64 %s2, %d1
  %s4 = add i64 %s3, %e1
  %s5 = add i64 %s4, %f
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %s5)
  ret void
}
define void @swap(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e, i64 %f) noinline {
entry:
  call void @show(i64 %b, i64 %a, i64 %c, i64 %d, i64 %f, i64 %e)
  ret void
}
define void @rotate(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e, i64 %f) noinline {
entry:
  call void @show(i64 %b, i64 %c, i64 %d, i64 %e, i64 %f, i64 %a)
  ret void
}
define void @twice(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e, i64 %f) noinline {
entry:
  call void @show(i64 %b, i64 %a, i64 %a, i64 %b, i64 %c, i64 %c)
  ret void
}
define void @beside(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e, i64 %f) noinline {
entry:
  call void @show(i64 7, i64 %c, i64 %b, i64 8, i64 %d, i64 %e)
  ret void
}
define void @through(ptr %fn, i64 %b, i64 %c, i64 %d, i64 %e, i64 %f) noinline {
entry:
  call void %fn(i64 %f, i64 %e, i64 %d, i64 %c, i64 %b, i64 9)
  ret void
}
define {{ i64, i64 }} @pair(i64 %a, i64 %b, i64 %c) noinline {{
entry:
  %x = insertvalue {{ i64, i64 }} undef, i64 %c, 0
  %y = insertvalue {{ i64, i64 }} %x, i64 %a, 1
  ret {{ i64, i64 }} %y
}}
define void @unpack(ptr %p, i64 %b, i64 %c) noinline {{
entry:
  %q = getelementptr i8, ptr %p, i64 16
  %x = load {{ i64, i64 }}, ptr %q
  %y = load {{ i64, i64 }}, ptr %p
  call void @take({{ i64, i64 }} %x, {{ i64, i64 }} %y, i64 %c, i64 %b)
  ret void
}}
define void @take({{ i64, i64 }} %x, {{ i64, i64 }} %y, i64 %e, i64 %f) noinline {{
entry:
  %a = extractvalue {{ i64, i64 }} %x, 0
  %b = extractvalue {{ i64, i64 }} %x, 1
  %c = extractvalue {{ i64, i64 }} %y, 0
  %d = extractvalue {{ i64, i64 }} %y, 1
  call void @show(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e, i64 %f)
  ret void
}}
define {{ i64, i64 }} @fetch(ptr %p) noinline {{
entry:
  %x = load {{ i64, i64 }}, ptr %p
  ret {{ i64, i64 }} %x
}}
@four = global [4 x i64] [i64 4, i64 5, i64 6, i64 7]
define i32 @main() {
entry:
  call void @unpack(ptr @four, i64 2, i64 3)
  %z = call {{ i64, i64 }} @fetch(ptr @four)
  call void @take({{ i64, i64 }} %z, {{ i64, i64 }} %z, i64 0, i64 0)
  call void @swap(i64 1, i64 2, i64 3, i64 4, i64 5, i64 6)
  call void @rotate(i64 1, i64 2, i64 3, i64 4, i64 5, i64 6)
  call void @twice(i64 1, i64 2, i64 3, i64 4, i64 5, i64 6)
  call void @beside(i64 1, i64 2, i64 3, i64 4, i64 5, i64 6)
  call void @through(ptr @show, i64 2, i64 3, i64 4, i64 5, i64 6)
  %p = call {{ i64, i64 }} @pair(i64 1, i64 2, i64 3)
  %p0 = extractvalue {{ i64, i64 }} %p, 0
  %p1 = extractvalue {{ i64, i64 }} %p, 1
  call void @show(i64 %p0, i64 %p1, i64 0, i64 0, i64 0, i64 0)
  ret i32 0
}
""".replace("{{", "{").replace("}}", "}")


def test_arguments_move_as_if_all_at_once(rllvm_bin, tmp_path):
    """No argument is written over one still to be read, nor over the pointer
    a struct argument is still to be loaded through."""
    obj = same_as_clang(rllvm_bin, tmp_path, "shuffle", SHUFFLE)
    for fn in ("swap", "rotate", "twice", "beside", "through", "pair", "unpack", "fetch"):
        code = objdump(obj, fn)
        assert frame_operands(code) == [], code


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_a_value_live_into_a_call_ahead_of_its_definition(rllvm_bin, tmp_path, level):
    """`use` is laid out before the block that defines %v, so %v's range
    starts at the call `use` opens with. It is live across that call, not
    defined by it. `leaf` clears every register it may."""
    text = HEAD + PRINTF + """
@noted = global i64 0
define i64 @leaf(i64 %a) noinline {
entry:
  %s = xor i64 %a, 1
  call void asm sideeffect "xorl %ecx, %ecx", "~{rcx}"()
  call void asm sideeffect "xorl %edx, %edx", "~{rdx}"()
  call void asm sideeffect "xorl %esi, %esi", "~{rsi}"()
  call void asm sideeffect "xorl %edi, %edi", "~{rdi}"()
  call void asm sideeffect "xorl %r8d, %r8d", "~{r8}"()
  call void asm sideeffect "xorl %r9d, %r9d", "~{r9}"()
  ret i64 %s
}
define i64 @work(i64 %n) noinline {
entry:
  br label %def
use:
  %c = call i64 @leaf(i64 7)
  %r = add i64 %c, %v
  ret i64 %r
def:
  %v = mul i64 %n, 11
  %odd = trunc i64 %n to i1
  br i1 %odd, label %note, label %use
note:
  store i64 %n, ptr @noted
  br label %use
}
define i32 @main() {
entry:
  %a = call i64 @work(i64 4)
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  %b = call i64 @work(i64 5)
  %q2 = call i32 (ptr, ...) @printf(ptr @fmt, i64 %b)
  ret i32 0
}
"""
    _, status, out = build(rllvm_bin, tmp_path, "ahead", text, ["-c", level])
    _, want_status, want_out = build("clang", tmp_path, "ahead", text, ["-c", level])
    assert (status, out) == (want_status, want_out)


def test_a_value_is_computed_where_the_abi_wants_it(rllvm_bin, tmp_path):
    """Parameters passed on in the same places, a result computed for an
    argument and a result returned as it came need no register copy."""
    text = HEAD + PRINTF + """
define i64 @leaf(i64 %a, i64 %b, i64 %c) noinline {
entry:
  %r = mul i64 %a, %b
  %s = add i64 %r, %c
  ret i64 %s
}
define i64 @work(i64 %a, i64 %b, ptr %p) noinline {
entry:
  %c = load i64, ptr %p
  %r = call i64 @leaf(i64 %a, i64 %b, i64 %c)
  %s = add i64 %r, 7
  ret i64 %s
}
define i32 @main() {
entry:
  %p = alloca i64
  store i64 21, ptr %p
  %r = call i64 @work(i64 3, i64 10, ptr %p)
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    work = objdump(same_as_clang(rllvm_bin, tmp_path, "placed", text), "work")
    copies = [line for line in work.splitlines()
              if re.search(r"mov +%r\w+,%r\w+$", line) and "%rbp" not in line]
    assert copies == [], work


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_a_phi_input_read_out_of_a_struct_moves_with_the_others(rllvm_bin, tmp_path, level):
    """The back edge trades %a and %b, and %b is read back out of a struct
    it was put in: it names %b's register, which the other move overwrites."""
    text = HEAD + PRINTF + """
define i64 @work(i64 %n) noinline {
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
  %a = phi i64 [ 1, %entry ], [ %back, %loop ]
  %b = phi i64 [ 2, %entry ], [ %a, %loop ]
  %s0 = insertvalue { i64, i64 } undef, i64 %b, 0
  %s1 = insertvalue { i64, i64 } %s0, i64 %i, 1
  %back = extractvalue { i64, i64 } %s1, 0
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, %n
  br i1 %more, label %loop, label %done
done:
  %x = mul i64 %a, 10
  %y = add i64 %x, %b
  ret i64 %y
}
define i32 @main() {
entry:
  %r = call i64 @work(i64 4)
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    _, status, out = build(rllvm_bin, tmp_path, "trade", text, ["-c", level])
    _, want_status, want_out = build("clang", tmp_path, "trade", text, ["-c", level])
    assert (status, out) == (want_status, want_out)


def test_a_struct_of_structs_needs_no_bytes(rllvm_bin, tmp_path):
    """A chain whose element is itself a chain goes to the call's registers
    field by field, and so does one that is read in a loop."""
    text = HEAD + PRINTF + """
%V = type { ptr, i64 }
%S = type { %V, i64 }
define i64 @leaf(%S %s, i64 %k) noinline {
entry:
  %v = extractvalue %S %s, 0
  %n = extractvalue %V %v, 1
  %t = extractvalue %S %s, 1
  %a = mul i64 %n, %k
  %b = add i64 %a, %t
  ret i64 %b
}
define i64 @work(ptr %p, i64 %n, i64 %m) noinline {
entry:
  %v0 = insertvalue %V undef, ptr %p, 0
  %v1 = insertvalue %V %v0, i64 %n, 1
  %s0 = insertvalue %S undef, %V %v1, 0
  %s1 = insertvalue %S %s0, i64 %m, 1
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
  %t = phi i64 [ 0, %entry ], [ %t1, %loop ]
  %r = call i64 @leaf(%S %s1, i64 %i)
  %t1 = add i64 %t, %r
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, 5
  br i1 %more, label %loop, label %done
done:
  ret i64 %t1
}
define i32 @main() {
entry:
  %r = call i64 @work(ptr null, i64 3, i64 4)
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    obj = same_as_clang(rllvm_bin, tmp_path, "nested", text)
    loop = objdump(obj, "work")
    copies = [line for line in frame_operands(loop) if "%r11" in line]
    assert copies == [], loop


def test_a_table_read_in_a_loop_is_one_instruction(rllvm_bin, tmp_path):
    """An element's address is its load's or store's operand: base, index
    and the element's size, with nothing added up ahead of it."""
    text = HEAD + PRINTF + """
@words = global [5 x i64] [i64 3, i64 1, i64 4, i64 1, i64 5]
@bytes = global [5 x i8] c"abcde"
define i64 @work(ptr %w, ptr %b, i64 %n) noinline {
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
  %t = phi i64 [ 0, %entry ], [ %t1, %loop ]
  %wp = getelementptr i64, ptr %w, i64 %i
  %x = load i64, ptr %wp
  %bp = getelementptr i8, ptr %b, i64 %i
  %c = load i8, ptr %bp
  %y = zext i8 %c to i64
  %s = add i64 %x, %y
  store i64 %s, ptr %wp
  %t1 = add i64 %t, %s
  %i1 = add i64 %i, 1
  %more = icmp slt i64 %i1, %n
  br i1 %more, label %loop, label %done
done:
  %lp = getelementptr i64, ptr %w, i64 4
  %l = load i64, ptr %lp
  %r = add i64 %t1, %l
  ret i64 %r
}
define i32 @main() {
entry:
  %r = call i64 @work(ptr @words, ptr @bytes, i64 5)
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    work = objdump(same_as_clang(rllvm_bin, tmp_path, "table", text), "work")
    assert len(re.findall(r"\(%\w+,%\w+,8\)", work)) == 2, work
    assert len(re.findall(r"movzbl \(%\w+,%\w+,1\)", work)) == 1, work


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_an_address_x86_cannot_add_up_is_still_right(rllvm_bin, tmp_path, level):
    """A 24-byte element, an i32 index that is negative, two indices at
    once, a frame array, and a struct moved whole through an indexed
    address."""
    text = HEAD + PRINTF + """
%Row = type { i64, i64, i64 }
%Pair = type { i64, double }
%Half = type { i32, float }
@halves = global [2 x %Half] [%Half { i32 5, float 1.0 }, %Half { i32 6, float 2.0 }]
@rows = global [3 x %Row] [%Row { i64 1, i64 2, i64 3 }, %Row { i64 4, i64 5, i64 6 }, %Row { i64 7, i64 8, i64 9 }]
@grid = global [2 x [2 x i32]] [[2 x i32] [i32 10, i32 20], [2 x i32] [i32 30, i32 40]]
@pairs = global [2 x %Pair] [%Pair { i64 100, double 1.0 }, %Pair { i64 200, double 2.0 }]
define i64 @work(i64 %i, i32 %back, i64 %j) noinline {
entry:
  %frame = alloca [4 x i64]
  %held = alloca %Pair
  %rp = getelementptr [3 x %Row], ptr @rows, i64 0, i64 %i, i32 1
  %r = load i64, ptr %rp
  %end = getelementptr i64, ptr @rows, i64 8
  %bp = getelementptr i64, ptr %end, i32 %back
  %b = load i64, ptr %bp
  %gp = getelementptr [2 x [2 x i32]], ptr @grid, i64 0, i64 %i, i64 %j
  %g = load i32, ptr %gp
  %g1 = zext i32 %g to i64
  %fp = getelementptr [4 x i64], ptr %frame, i64 0, i64 %j
  store i64 %r, ptr %fp
  %fq = getelementptr [4 x i64], ptr %frame, i64 0, i64 %i
  store i64 %b, ptr %fq
  %f = load i64, ptr %fp
  %pp = getelementptr %Pair, ptr @pairs, i64 %i
  %p = load %Pair, ptr %pp
  store %Pair %p, ptr %held
  %hq = getelementptr i8, ptr %held, i64 %j
  %h = load i64, ptr %hq
  %half = alloca %Half
  %xp = getelementptr %Half, ptr @halves, i64 %i
  %x = load %Half, ptr %xp
  store %Half %x, ptr %half
  %w = load i32, ptr %half
  %w1 = zext i32 %w to i64
  %s0 = mul i64 %f, 1000
  %s1 = add i64 %s0, %b
  %s2 = mul i64 %s1, 1000
  %s3 = add i64 %s2, %g1
  %s4 = mul i64 %s3, 1000
  %s5 = add i64 %s4, %h
  %s6 = mul i64 %s5, 10
  %s7 = add i64 %s6, %w1
  ret i64 %s7
}
define i32 @main() {
entry:
  %r = call i64 @work(i64 1, i32 -2, i64 0)
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""
    same_as_clang(rllvm_bin, tmp_path, "sums", text, level)


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_an_index_stays_in_its_register_until_the_load(rllvm_bin, tmp_path, level):
    """The address is named ahead of a dozen values that want registers, and
    read after them: its base and its index both have to last."""
    other = "\n".join(f"  %t{n} = mul i64 %y, {n + 3}" for n in range(12))
    total = "\n".join(f"  %s{n + 1} = xor i64 %s{n}, %t{n}" for n in range(12))
    text = HEAD + PRINTF + f"""
@words = global [5 x i64] [i64 3, i64 1, i64 4, i64 1, i64 5]
define i64 @work(ptr %w, i64 %y) noinline {{
entry:
  %i = add i64 %y, 1
  %at = getelementptr i64, ptr %w, i64 %i
{other}
  %s0 = add i64 %y, 1
{total}
  store i64 %s12, ptr %at
  %x = load i64, ptr %w
  %p = getelementptr i64, ptr %w, i64 2
  %v = load i64, ptr %p
  %u = mul i64 %v, 1000
  %r = add i64 %u, %x
  ret i64 %r
}}
define i32 @main() {{
entry:
  %r = call i64 @work(ptr @words, i64 1)
  %q = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}}
"""
    same_as_clang(rllvm_bin, tmp_path, "lasts", text, level)
