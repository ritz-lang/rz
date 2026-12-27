"""Copies and fills whose code does not grow with the bytes they move.

An aggregate load, store, phi or by-value argument is a copy, and a
zeroinitializer store is a fill. From BLOCK bytes on, each is one `rep`
string instruction (DESIGN.md "Block moves"). A loaded aggregate that is only
stored moves straight from its source when the two places cannot overlap.
"""

from __future__ import annotations

import re

import pytest

from test_opt import compile_obj, objdump
from test_regs import HEAD, PRINTF, same_as_clang

FREESTANDING = ["-c", "--target=x86_64-unknown-none", "-ffreestanding", "-fno-builtin", "-O2"]
LEVELS = ["-O0", "-O2"]
# The gen.ritz threshold.
BLOCK = 128

THREE = """
%Big = type {{ [{n} x i8] }}
declare void @take(ptr byval(%Big))
define void @copy(ptr %d, ptr %s) {{
entry:
  %v = load %Big, ptr %s
  store %Big %v, ptr %d
  ret void
}}
define void @fill(ptr %d) {{
entry:
  store %Big zeroinitializer, ptr %d
  ret void
}}
define void @pass(ptr %s) {{
entry:
  call void @take(ptr byval(%Big) %s)
  ret void
}}
"""


def code_size(obj, symbol: str) -> int:
    """The bytes from `symbol` to the end of its last instruction, padding excluded."""
    at = [int(m.group(1), 16) for m in re.finditer(r"^\s+([0-9a-f]+):\t(?!nop|int3|xchg\s+%ax)", objdump(obj, symbol), re.M)]
    return at[-1] + 1 - at[0]


# @copy may be handed two overlapping places, so it goes through the value's
# own slot: two block moves.
@pytest.mark.parametrize("symbol, bound", [("copy", 112), ("fill", 64), ("pass", 64)])
def test_a_large_move_is_small_code(rllvm_bin, tmp_path, symbol, bound):
    sizes = []
    for n in (4096, 65536):
        src = tmp_path / f"big{n}.ll"
        src.write_text(HEAD + THREE.format(n=n))
        obj = compile_obj(rllvm_bin, src, tmp_path / f"big{n}.o", FREESTANDING)
        sizes.append(code_size(obj, symbol))
    assert max(sizes) <= bound, sizes
    assert sizes[1] - sizes[0] <= 8, sizes


# Each buffer is `n` bytes with a guard byte on either side. @sum mixes in
# every byte's position, guards included, so a byte short, over or out of
# place shows.
RUN = """
%Big = type {{ [{n} x i8] }}
@src = global [{room} x i8] zeroinitializer
@dst = global [{room} x i8] zeroinitializer
define void @paint(ptr %p, i64 %seed) noinline {{
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %next, %loop ]
  %a = mul i64 %i, 37
  %b = add i64 %a, %seed
  %c = trunc i64 %b to i8
  %q = getelementptr i8, ptr %p, i64 %i
  store i8 %c, ptr %q
  %next = add i64 %i, 1
  %more = icmp ult i64 %next, {room}
  br i1 %more, label %loop, label %done
done:
  ret void
}}
define i64 @sum(ptr %p, i64 %n) noinline {{
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %next, %loop ]
  %h = phi i64 [ 7, %entry ], [ %h2, %loop ]
  %q = getelementptr i8, ptr %p, i64 %i
  %c = load i8, ptr %q
  %w = zext i8 %c to i64
  %m = mul i64 %h, 1000003
  %h2 = xor i64 %m, %w
  %next = add i64 %i, 1
  %more = icmp ult i64 %next, %n
  br i1 %more, label %loop, label %done
done:
  ret i64 %h
}}
define void @copy(ptr %d, ptr %s) noinline {{
entry:
  %v = load %Big, ptr %s
  store %Big %v, ptr %d
  ret void
}}
; The bases arrive in the registers the string instruction uses, swapped.
define i64 @kept(ptr %s, ptr %d, i64 %a, i64 %b, i64 %c, i64 %e) noinline {{
entry:
  %v = load %Big, ptr %s
  store %Big %v, ptr %d
  store %Big zeroinitializer, ptr %s
  %x = mul i64 %a, 3
  %y = add i64 %x, %b
  %z = mul i64 %y, %c
  %w = xor i64 %z, %e
  ret i64 %w
}}
define i64 @take(ptr byval(%Big) %v, i64 %k) noinline {{
entry:
  %h = call i64 @sum(ptr %v, i64 {n})
  %r = add i64 %h, %k
  ret i64 %r
}}
; %d arrives in %rsi, and %v cannot overlap it: one copy, register to register.
define i64 @unbox(i64 %k, ptr %d, ptr byval(%Big) %v) noinline {{
entry:
  %w = load %Big, ptr %v
  store %Big %w, ptr %d
  ret i64 %k
}}
define i64 @pick(i1 %c, ptr %a, ptr %b) noinline {{
entry:
  %out = alloca %Big
  br i1 %c, label %one, label %two
one:
  %v1 = load %Big, ptr %a
  br label %join
two:
  %v2 = load %Big, ptr %b
  br label %join
join:
  %v = phi %Big [ %v1, %one ], [ %v2, %two ]
  store %Big %v, ptr %out
  %r = call i64 @sum(ptr %out, i64 {n})
  ret i64 %r
}}
define void @show(i64 %v) noinline {{
entry:
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %v)
  ret void
}}
define void @both() noinline {{
entry:
  %a = call i64 @sum(ptr @src, i64 {room})
  call void @show(i64 %a)
  %b = call i64 @sum(ptr @dst, i64 {room})
  call void @show(i64 %b)
  ret void
}}
define i32 @main() {{
entry:
  %s = getelementptr i8, ptr @src, i64 1
  %d = getelementptr i8, ptr @dst, i64 1
  call void @paint(ptr @src, i64 5)
  call void @paint(ptr @dst, i64 99)
  call void @copy(ptr %d, ptr %s)
  call void @both()
  %t = call i64 @take(ptr byval(%Big) %s, i64 11)
  call void @show(i64 %t)
  call void @paint(ptr @dst, i64 42)
  %p = call i64 @pick(i1 true, ptr %s, ptr %d)
  call void @show(i64 %p)
  %q = call i64 @pick(i1 false, ptr %s, ptr %d)
  call void @show(i64 %q)
  %u = call i64 @unbox(i64 13, ptr %d, ptr byval(%Big) %s)
  call void @show(i64 %u)
  call void @both()
  %k = call i64 @kept(ptr %s, ptr %d, i64 2, i64 3, i64 5, i64 7)
  call void @show(i64 %k)
  call void @both()
  ret i32 0
}}
"""


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("n", [BLOCK - 1, BLOCK, BLOCK + 1, BLOCK + 7, 4099])
def test_moves_around_the_threshold_match_clang(rllvm_bin, tmp_path, n, level):
    same_as_clang(rllvm_bin, tmp_path, f"run{n}", HEAD + PRINTF + RUN.format(n=n, room=n + 2), level)


def test_the_threshold_is_where_the_string_instruction_starts(rllvm_bin, tmp_path):
    for n, reps in ((BLOCK - 1, 0), (BLOCK, 1)):
        src = tmp_path / f"at{n}.ll"
        src.write_text(HEAD + THREE.format(n=n))
        obj = compile_obj(rllvm_bin, src, tmp_path / f"at{n}.o", FREESTANDING)
        assert objdump(obj, "fill").count("rep stos") == reps
        assert objdump(obj, "pass").count("rep movs") == reps


# %v's only reader is the store, and nothing writes memory between them.
ONE_COPY = """
%Big = type { [4096 x i8] }
@g = global %Big zeroinitializer
@h = global %Big zeroinitializer
declare ptr @make()
declare void @use(ptr)
define void @into_local(ptr %s) {
entry:
  %a = alloca %Big
  %v = load %Big, ptr %s
  store %Big %v, ptr %a
  call void @use(ptr %a)
  ret void
}
define void @boxed(ptr byval(%Big) %x) {
entry:
  %p = call ptr @make()
  %v = load %Big, ptr %x
  store %Big %v, ptr %p
  ret void
}
define void @globals() {
entry:
  %v = load %Big, ptr @g
  store %Big %v, ptr @h
  ret void
}
define void @neighbours(ptr %p) {
entry:
  %q = getelementptr %Big, ptr %p, i64 1
  %v = load %Big, ptr %p
  store %Big %v, ptr %q
  ret void
}
"""

# Each could overlap, or changes the source before the store.
TWO_COPIES = """
%Big = type { [4096 x i8] }
declare ptr @make()
declare ptr @keep(ptr)
define void @params(ptr %d, ptr %s) {
entry:
  %v = load %Big, ptr %s
  store %Big %v, ptr %d
  ret void
}
define void @escaped() {
entry:
  %a = alloca [8192 x i8]
  %p = call ptr @keep(ptr %a)
  %v = load %Big, ptr %a
  store %Big %v, ptr %p
  %q = call ptr @keep(ptr %a)
  ret void
}
define void @into_escaped() {
entry:
  %a = alloca [8192 x i8]
  %p = call ptr @keep(ptr %a)
  %v = load %Big, ptr %p
  store %Big %v, ptr %a
  %q = call ptr @keep(ptr %a)
  ret void
}
define void @volatile(ptr %s) {
entry:
  %a = alloca %Big
  %v = load %Big, ptr %s
  store volatile %Big %v, ptr %a
  %q = call ptr @keep(ptr %a)
  ret void
}
define void @shifted(ptr %p) {
entry:
  %q = getelementptr i8, ptr %p, i64 8
  %v = load %Big, ptr %p
  store %Big %v, ptr %q
  ret void
}
define void @indexed(ptr %p, i64 %i) {
entry:
  %q = getelementptr i8, ptr %p, i64 %i
  %v = load %Big, ptr %p
  store %Big %v, ptr %q
  ret void
}
define void @written(ptr %s) {
entry:
  %a = alloca %Big
  %v = load %Big, ptr %s
  store i8 1, ptr %s
  store %Big %v, ptr %a
  %q = call ptr @keep(ptr %a)
  ret void
}
"""


@pytest.mark.parametrize("text, copies", [(ONE_COPY, 1), (TWO_COPIES, 2)], ids=["apart", "maybe-overlapping"])
def test_a_loaded_aggregate_is_copied_once_when_the_places_are_apart(rllvm_bin, tmp_path, text, copies):
    src = tmp_path / "m.ll"
    src.write_text(HEAD + text)
    obj = compile_obj(rllvm_bin, src, tmp_path / "m.o", FREESTANDING)
    found = {f: objdump(obj, f).count("rep movs") for f in re.findall(r"^define void @(\w+)", text, re.M)}
    assert found == dict.fromkeys(found, copies)


OVERLAP = """
%Big = type { [256 x i8] }
@buf = global [600 x i8] zeroinitializer
define void @move(ptr %d, ptr %s) noinline {
entry:
  %v = load %Big, ptr %s
  store %Big %v, ptr %d
  ret void
}
define void @up(ptr %p) noinline {
entry:
  %q = getelementptr i8, ptr %p, i64 8
  %v = load %Big, ptr %p
  store %Big %v, ptr %q
  ret void
}
define i32 @main() {
entry:
  br label %paint
paint:
  %i = phi i64 [ 0, %entry ], [ %i1, %paint ]
  %c = trunc i64 %i to i8
  %q = getelementptr i8, ptr @buf, i64 %i
  store i8 %c, ptr %q
  %i1 = add i64 %i, 1
  %more = icmp ult i64 %i1, 600
  br i1 %more, label %paint, label %go
go:
  %d = getelementptr i8, ptr @buf, i64 24
  call void @move(ptr %d, ptr @buf)
  call void @up(ptr @buf)
  br label %show
show:
  %k = phi i64 [ 0, %go ], [ %k1, %show ]
  %r = getelementptr i8, ptr @buf, i64 %k
  %b = load i8, ptr %r
  %w = zext i8 %b to i64
  %o = call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  %k1 = add i64 %k, 1
  %again = icmp ult i64 %k1, 600
  br i1 %again, label %show, label %done
done:
  ret i32 0
}
"""


@pytest.mark.parametrize("level", LEVELS)
def test_overlapping_places_still_read_the_whole_value_first(rllvm_bin, tmp_path, level):
    same_as_clang(rllvm_bin, tmp_path, "overlap", HEAD + PRINTF + OVERLAP, level)


def test_a_small_aggregate_is_copied_once_outside_the_kernel_model(rllvm_bin, tmp_path):
    src = tmp_path / "small.ll"
    src.write_text(HEAD + """
%Row = type { [4 x i64] }
declare void @use(ptr)
define void @into_local(ptr %s) {
entry:
  %a = alloca %Row
  %v = load %Row, ptr %s
  store %Row %v, ptr %a
  call void @use(ptr %a)
  ret void
}
""")
    kernel = ["-c", "--target=x86_64-none-elf", "-mcmodel=kernel", "-mno-red-zone", "-ffreestanding", "-fno-builtin", "-O2"]
    loads = {}
    for model, flags in (("user", FREESTANDING), ("kernel", kernel)):
        code = objdump(compile_obj(rllvm_bin, src, tmp_path / f"{model}.o", flags), "into_local")
        loads[model] = len(re.findall(r"mov\s+(?:0x\w+|-0x\w+)?\(%\w+\),%r11", code))
    assert loads == {"user": 4, "kernel": 8}


def test_a_rep_string_instruction_runs_as_clang(rllvm_bin, tmp_path):
    """`rep movsq` and `rep stosq` in inline asm: ritzlib.str's long runs."""
    text = HEAD + PRINTF + """
@src = global [4 x i64] [i64 11, i64 -22, i64 33, i64 -44]
@dst = global [4 x i64] zeroinitializer
define i32 @main() {
entry:
  %c = call { ptr, ptr, i64 } asm sideeffect "rep movsq", "={rdi},={rsi},={rcx},0,1,2,~{memory},~{dirflag},~{fpsr},~{flags}"(ptr @dst, ptr @src, i64 3)
  %at = extractvalue { ptr, ptr, i64 } %c, 0
  %f = call { ptr, i64 } asm sideeffect "rep stosq", "={rdi},={rcx},0,1,{rax},~{memory},~{dirflag},~{fpsr},~{flags}"(ptr %at, i64 1, i64 5)
  %a = load i64, ptr @dst
  %p1 = getelementptr i64, ptr @dst, i64 2
  %b = load i64, ptr %p1
  %p2 = getelementptr i64, ptr @dst, i64 3
  %d = load i64, ptr %p2
  %s = mul i64 %a, %b
  %t = mul i64 %s, %d
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %t)
  ret i32 0
}
"""
    same_as_clang(rllvm_bin, tmp_path, "rep", text)


def test_a_byte_copy_with_a_named_fault_address_runs_as_clang(rllvm_bin, tmp_path):
    """ritzlib.filepager's copy: `rep movsb` under a label whose address the
    block hands out, so the kernel knows the one instruction that may fault."""
    text = HEAD + PRINTF + r"""
@src = global [8 x i8] c"abcdefgh"
@dst = global [8 x i8] zeroinitializer
define i64 @copy(i64 %d, i64 %s, i64 %n) naked noinline {
entry:
  call void asm sideeffect "testq %rdi, %rdi\0Ajz 2f\0Amovq %rdx, %rcx\0Axorl %eax, %eax\0A1:\0Arep movsb\0Aretq\0A2:\0Aleaq 1b(%rip), %rax\0Aretq", "~{memory},~{dirflag},~{fpsr},~{flags}"()
  unreachable
}
define i32 @main() {
entry:
  %d = ptrtoint ptr @dst to i64
  %s = ptrtoint ptr @src to i64
  %r = call i64 @copy(i64 %d, i64 %s, i64 7)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %v = load i64, ptr @dst
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %v)
  %at = call i64 @copy(i64 0, i64 0, i64 0)
  %p = inttoptr i64 %at to ptr
  %code = load i16, ptr %p
  %wide = zext i16 %code to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %wide)
  ret i32 0
}
"""
    same_as_clang(rllvm_bin, tmp_path, "bytes", text)


def test_string_instructions_and_hypercalls_assemble_as_clang(rllvm_bin, tmp_path):
    """Every width of `rep movs` and `rep stos`, and both vendors' hypercalls."""
    lines = [f"rep {op}{width}" for op in ("movs", "stos") for width in "bwlq"] + ["vmmcall", "vmcall", "retq"]
    src = tmp_path / "strings.ll"
    src.write_text(HEAD + """
define void @f() naked {
entry:
  call void asm sideeffect "%s", "~{memory}"()
  unreachable
}
""" % r"\0A".join(lines))

    def instructions(compiler, name: str) -> list[str]:
        obj = compile_obj(compiler, src, tmp_path / f"{name}.o", FREESTANDING)
        return re.findall(r"^\s+[0-9a-f]+:\t(.*?)\s*$", objdump(obj, "f"), re.M)[:len(lines)]

    ours = instructions(rllvm_bin, "rllvm")
    assert len(ours) == len(lines)
    assert ours == instructions("clang", "clang")
