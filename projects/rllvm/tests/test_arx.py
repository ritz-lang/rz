"""What an add-rotate-xor round costs: BLAKE3, ChaCha20 and their kind.

Ritz's `x.rotr(n)` is an `llvm.fshr` of one value by a constant. It is one
instruction that writes one register, so the words a round carries keep
theirs across it. A kernel-model function that calls nothing may use every
register (../razm/DESIGN.md "Optimization bar"), and a word that has none is
read where it lies. Each witness runs rllvm's object against clang's.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from test_frames import frames
from test_leaf import main_of
from test_opt import compile_obj, objdump, run_linked
from test_regs import HEAD, PRINTF, same_as_clang

KERNEL = ["-c", "-O1", "--target=x86_64-none-elf", "-mcmodel=kernel", "-mno-red-zone"]
SLOT = re.compile(r"-0x[0-9a-f]+\(%rbp\)")
CALLEE_SAVED = re.compile(r"%(rbx|ebx|r1[2-5]d?)\b")


def kernel_as_clang(rllvm: str, tmp: Path, name: str, text: str) -> Path:
    """rllvm's kernel-model object of `text`, which must run as clang's does."""
    src = tmp / f"{name}.ll"
    src.write_text(text)
    obj = compile_obj(rllvm, src, tmp / f"{name}.o", KERNEL)
    ref = compile_obj("clang", src, tmp / f"{name}.clang.o", ["-c", "-O2"])
    got = run_linked(obj, tmp / name)
    assert got == run_linked(ref, tmp / f"{name}.clang")
    assert got[0] == 0, got
    return obj


# ------------------------------------------------------------------ rotates

COUNTS = [(8, 3), (8, 11), (16, 5), (16, 0), (32, 7), (32, 16), (32, 39), (64, 1), (64, 63)]


def rotate(way: str, w: int, n: int) -> str:
    narrow = f"trunc i64 %x to i{w}" if w < 64 else "add i64 %x, 0"
    widen = f"zext i{w} %r to i64" if w < 64 else "add i64 %r, 0"
    return f"""
define i64 @{way}{w}_{n}(i64 %x) noinline {{
entry:
  %n = {narrow}
  %r = call i{w} @llvm.fsh{way}.i{w}(i{w} %n, i{w} %n, i{w} {n})
  %z = {widen}
  ret i64 %z
}}
"""


@pytest.mark.parametrize("way", ["l", "r"])
def test_a_rotate_by_a_constant_needs_no_count_register(rllvm_bin, tmp_path, way):
    text = HEAD + PRINTF
    text += "".join(f"declare i{w} @llvm.fsh{way}.i{w}(i{w}, i{w}, i{w})\n" for w in (8, 16, 32, 64))
    text += "".join(rotate(way, w, n) for w, n in COUNTS)
    text += main_of(*(f"@{way}{w}_{n}(i64 {x})" for w, n in COUNTS for x in (-7046029254386353131, 129)))
    obj = same_as_clang(rllvm_bin, tmp_path, "rot", text)
    for w, n in COUNTS:
        body = objdump(obj, f"{way}{w}_{n}")
        assert not re.search(r"%cl\b", body), body
        assert bool(re.search(r"\bro[lr]", body)) == (n % w != 0), body


# Integer intrinsics work in %rax, %rdx and %rcx: what is live across one stays
# in another register, and so does the result.
INTRINSICS = {
    "fshl": (64, "@llvm.fshl.i64(i64 %x, i64 %y, i64 %k)", "i64, i64, i64"),
    "fshr": (16, "@llvm.fshr.i16(i16 %x, i16 %y, i16 %k)", "i16, i16, i16"),
    "funnel8": (8, "@llvm.fshr.i8(i8 %x, i8 %y, i8 %k)", "i8, i8, i8"),
    "rotate": (32, "@llvm.fshr.i32(i32 %x, i32 %x, i32 %k)", "i32, i32, i32"),
    "ctlz": (64, "@llvm.ctlz.i64(i64 %x, i1 false)", "i64, i1"),
    "cttz": (16, "@llvm.cttz.i16(i16 %x, i1 false)", "i16, i1"),
    "ctpop": (32, "@llvm.ctpop.i32(i32 %x)", "i32"),
    "bswap": (16, "@llvm.bswap.i16(i16 %x)", "i16"),
}


@pytest.mark.parametrize("name", INTRINSICS)
def test_values_stay_in_registers_across_an_integer_intrinsic(rllvm_bin, tmp_path, name):
    w, call, params = INTRINSICS[name]
    narrow = [f"  %{v} = {f'trunc i64 %{p} to i{w}' if w < 64 else f'add i64 %{p}, 0'}"
              for v, p in (("x", "a"), ("y", "b"), ("k", "n"))]
    text = HEAD + PRINTF + f"declare i{w} {call.split('(')[0]}({params})\n" + "\n".join([
        "define i64 @across(i64 %a, i64 %b, i64 %n) noinline {", "entry:", *narrow,
        f"  %r = call i{w} {call}",
        f"  %z = {f'zext i{w} %r to i64' if w < 64 else 'add i64 %r, 0'}",
        "  %s = mul i64 %z, 31", "  %t = xor i64 %s, %a", "  %u = add i64 %t, %b",
        "  %v = sub i64 %u, %n", "  ret i64 %v", "}\n"])
    text += main_of("@across(i64 -7046029254386353131, i64 81985529216486895, i64 13)",
                    "@across(i64 0, i64 255, i64 0)", "@across(i64 65280, i64 -1, i64 71)")
    body = objdump(same_as_clang(rllvm_bin, tmp_path, name, text), "across")
    saves = re.compile(r"mov\s+(%(rbx|r1[2-5]),-0x[0-9a-f]+\(%rbp\)|-0x[0-9a-f]+\(%rbp\),%(rbx|r1[2-5]))$")
    assert not [ln for ln in body.splitlines() if SLOT.search(ln) and not saves.search(ln)], body


# ------------------------------------------------------------------- rounds


def rounds(words: int, tail: str = "") -> str:
    """`words` words mixed a quarter round at a time, eight times round."""
    quarter = words // 4
    out = ["declare i32 @llvm.fshl.i32(i32, i32, i32)",
           "define i64 @mix(ptr %p) noinline {", "entry:"]
    for i in range(words):
        out += [f"  %a{i} = getelementptr i32, ptr %p, i64 {i}", f"  %w{i} = load i32, ptr %a{i}"]
    out += ["  br label %loop", "loop:", "  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]"]
    out += [f"  %x{i} = phi i32 [ %w{i}, %entry ], [ %LAST{i}, %loop ]" for i in range(words)]
    now = [f"%x{i}" for i in range(words)]
    n = 0

    def op(text: str) -> str:
        nonlocal n
        n += 1
        out.append(f"  %t{n} = {text}")
        return f"%t{n}"

    for turn in range(2):
        for q in range(quarter):
            a, b, c, d = (q, quarter + (q + turn) % quarter, 2 * quarter + (q + 2 * turn) % quarter,
                          3 * quarter + (q + 3 * turn) % quarter)
            for x, y, z, k in ((a, b, d, 16), (c, d, b, 12), (a, b, d, 8), (c, d, b, 7)):
                now[x] = op(f"add i32 {now[x]}, {now[y]}")
                mixed = op(f"xor i32 {now[z]}, {now[x]}")
                now[z] = op(f"call i32 @llvm.fshl.i32(i32 {mixed}, i32 {mixed}, i32 {k})")
    out += ["  %i1 = add i64 %i, 1", "  %more = icmp ult i64 %i1, 8",
            "  br i1 %more, label %loop, label %done", "done:"]
    total = "0"
    for i in range(words):
        n += 1
        out.append(f"  %z{i} = zext i32 {now[i]} to i64")
        out.append(f"  %h{i} = mul i64 {total}, 1000003")
        out.append(f"  %s{i} = xor i64 %h{i}, %z{i}")
        total = f"%s{i}"
    out += [tail, f"  ret i64 {total}", "}"]
    text = "\n".join(out)
    for i in range(words):
        text = text.replace(f"%LAST{i},", f"{now[i]},")
    return text + "\n@state = global [16 x i32] [" + ", ".join(f"i32 {i * 99991 + 5}" for i in range(16)) + "]\n"


def loop_of(body: str) -> str:
    """The instructions of `body` from its first rotate to its last."""
    lines = body.splitlines()
    at = [i for i, line in enumerate(lines) if re.search(r"\bro[lr]", line)]
    assert at, body
    return "\n".join(lines[at[0]:at[-1] + 1])


def test_eight_words_mix_in_registers_in_the_kernel(rllvm_bin, tmp_path):
    obj = kernel_as_clang(rllvm_bin, tmp_path, "mix8", HEAD + PRINTF + rounds(8) + main_of("@mix(ptr @state)"))
    loop = loop_of(objdump(obj, "mix"))
    assert not SLOT.search(loop), loop


def test_sixteen_words_touch_memory_less_than_once_an_operation(rllvm_bin, tmp_path):
    """Sixteen words and a counter do not fit twelve registers. A quarter
    round is twelve operations on four words, so what does not fit moves at
    most four in and four out."""
    obj = kernel_as_clang(rllvm_bin, tmp_path, "mix16", HEAD + PRINTF + rounds(16) + main_of("@mix(ptr @state)"))
    loop = loop_of(objdump(obj, "mix"))
    quarters = 8
    assert len(SLOT.findall(loop)) <= 8 * quarters, loop
    assert len(loop.splitlines()) <= 20 * quarters, loop


CALLS_OUT = """
declare i32 @puts(ptr)
@word = private constant [3 x i8] c"hi\\00"
"""


def test_a_kernel_function_that_calls_saves_no_register(rllvm_bin, tmp_path):
    """Its frame is one of many on a 4 KiB stack."""
    text = HEAD + PRINTF + CALLS_OUT + rounds(8, "  %u = call i32 @puts(ptr @word)") + main_of("@mix(ptr @state)")
    body = objdump(kernel_as_clang(rllvm_bin, tmp_path, "calls", text), "mix")
    assert not CALLEE_SAVED.search(body), body


def test_a_kernel_leaf_gives_back_the_registers_it_uses(rllvm_bin, tmp_path):
    text = HEAD + PRINTF + rounds(8) + main_of("@mix(ptr @state)")
    body = objdump(kernel_as_clang(rllvm_bin, tmp_path, "saved", text), "mix")
    used = {r.replace("ebx", "rbx").rstrip("d") for r in CALLEE_SAVED.findall(body)}
    assert used, body
    for r in used:
        assert re.search(rf"mov\s+%{r},-0x[0-9a-f]+\(%rbp\)", body), f"{r} is not saved\n{body}"
        assert re.search(rf"mov\s+-0x[0-9a-f]+\(%rbp\),%{r}\b", body), f"{r} is not restored\n{body}"


# A table's entry picks the word added next: BLAKE3's message schedule.
TABLE = """
@order = internal constant [8 x i64] [i64 3, i64 1, i64 0, i64 2, i64 1, i64 3, i64 2, i64 0]
@words = global [4 x i32] [i32 11, i32 -5, i32 700, i32 9]
define i64 @pick(ptr %m, i64 %row) noinline {
entry:
  %r4 = shl i64 %row, 2
  %i = add i64 %r4, 1
  %p = getelementptr [8 x i64], ptr @order, i64 0, i64 %i
  %k = load i64, ptr %p
  %b = shl i64 %k, 2
  %q = getelementptr i8, ptr %m, i64 %b
  %v = load i32, ptr %q
  %z = zext i32 %v to i64
  ret i64 %z
}
"""


def test_a_table_lookup_adds_up_in_the_address(rllvm_bin, tmp_path):
    text = HEAD + PRINTF + TABLE + main_of("@pick(ptr @words, i64 0)", "@pick(ptr @words, i64 1)")
    obj = kernel_as_clang(rllvm_bin, tmp_path, "pick", text)
    body = objdump(obj, "pick")
    assert re.search(r"mov\s+0x[0-9a-f]+\(,%r\w+,8\)", body), body
    assert re.search(r"mov\s+\(%rdi,%r\w+,4\),%e", body), body
    assert not re.search(r"\blea\b|\badd\b|\$0x0,", body), body


# An index's add or shift that something else reads too is still made.
SHARED_INDEX = """
@row = internal global [16 x i64] zeroinitializer
define i64 @shared(i64 %n) noinline {
entry:
  %a = add i64 %n, 3
  %s = shl i64 %a, 1
  %p = getelementptr i64, ptr @row, i64 %a
  store i64 %s, ptr %p
  %q = getelementptr i32, ptr @row, i64 %s
  %v = load i32, ptr %q
  %z = zext i32 %v to i64
  %t = mul i64 %z, %a
  ret i64 %t
}
"""


@pytest.mark.parametrize("build", [same_as_clang, kernel_as_clang])
def test_an_index_read_twice_is_still_computed(rllvm_bin, tmp_path, build):
    build(rllvm_bin, tmp_path, "shared", HEAD + PRINTF + SHARED_INDEX + main_of("@shared(i64 2)", "@shared(i64 -3)"))


# ----------------------------------------------------------------- loop edges

# Phis of slotted values, more than there are registers: two that swap, one
# that takes another's old value, one read after the loop, one that keeps its
# value, and the rest stepped.
PHIS = 18


def shuffle(swap_first: bool) -> str:
    new = {i: f"%n{i}" for i in range(PHIS)}
    a, b = (0, 1) if swap_first else (1, 0)
    new[a], new[b], new[2], new[3] = f"%x{b}", f"%x{a}", "%x0", "%x3"
    out = ["define i64 @shuffle(i64 %n) noinline {", "entry:"]
    out += [f"  %e{i} = mul i64 %n, {2 * i + 3}" for i in range(PHIS)]
    out += ["  br label %head", "head:", "  %i = phi i64 [ 0, %entry ], [ %i1, %body ]"]
    out += [f"  %x{i} = phi i64 [ %e{i}, %entry ], [ {new[i]}, %body ]" for i in range(PHIS)]
    out += ["  %more = icmp ult i64 %i, 7", "  br i1 %more, label %body, label %done", "body:"]
    out += [f"  %n{i} = xor i64 %x{i}, %x{(i + 5) % PHIS}" for i in range(4, PHIS)]
    out += ["  %i1 = add i64 %i, 1", "  br label %head", "done:"]
    total = "0"
    for i in range(PHIS):
        out += [f"  %h{i} = mul i64 {total}, 31", f"  %s{i} = add i64 %h{i}, %x{i}"]
        total = f"%s{i}"
    return "\n".join([*out, f"  ret i64 {total}", "}"]) + "\n"


@pytest.mark.parametrize("swap_first", [True, False])
def test_phis_in_slots_move_all_at_once(rllvm_bin, tmp_path, swap_first):
    text = HEAD + PRINTF + shuffle(swap_first) + main_of("@shuffle(i64 5)", "@shuffle(i64 -99)")
    same_as_clang(rllvm_bin, tmp_path, "shuffle", text)
    kernel_as_clang(rllvm_bin, tmp_path, "shuffle_kernel", text)


def test_a_loop_edge_moves_nothing_that_is_in_place(rllvm_bin, tmp_path):
    """Each word's last value of a trip is made in the slot its phi has."""
    obj = kernel_as_clang(rllvm_bin, tmp_path, "edge", HEAD + PRINTF + rounds(16) + main_of("@mix(ptr @state)"))
    body = objdump(obj, "mix")
    loop = body[body.index("rol "):body.rindex("jmp ")]
    assert "%r11" not in loop, body


# ------------------------------------------------------------ slots, operands

FOUR = """
define i64 @four(i64 %a, i64 %b) noinline {
entry:
  %c = mul i64 %a, %b
  %d = xor i64 %c, %a
  %e = add i64 %d, %b
  %f = mul i64 %e, %c
  %g = xor i64 %f, %d
  ret i64 %g
}
"""


def test_a_value_in_a_register_takes_no_slot(rllvm_bin, tmp_path):
    text = HEAD + PRINTF + FOUR + main_of("@four(i64 -77, i64 1234567)")
    obj = kernel_as_clang(rllvm_bin, tmp_path, "four", text)
    assert frames(obj)["four"] == 0, objdump(obj, "four")


# More values live at once than registers, each then read by one operation.
READS = ["add", "sub", "mul", "and", "or", "xor"]


def crowd(width: int) -> str:
    out = [f"define i{width} @crowd(ptr %p) noinline {{", "entry:"]
    for i in range(24):
        out += [f"  %a{i} = getelementptr i{width}, ptr %p, i64 {i}",
                f"  %v{i} = load volatile i{width}, ptr %a{i}"]
    acc = "%v23"
    for i in range(23):
        out.append(f"  %r{i} = {READS[i % len(READS)]} i{width} {acc}, %v{i}")
        acc = f"%r{i}"
    out += ["  %low = icmp ult " + f"i{width} {acc}, %v3",
            f"  %pick = select i1 %low, i{width} %v5, i{width} {acc}",
            f"  ret i{width} %pick", "}"]
    data = ", ".join(f"i{width} {i * i * 7919 + 3}" for i in range(24))
    return "\n".join(out) + f"\n@many = global [24 x i{width}] [{data}]\n"


@pytest.mark.parametrize("width", [32, 64])
def test_an_operation_reads_a_slot_where_it_lies(rllvm_bin, tmp_path, width):
    call = "@wide(ptr @many)"
    wide = f"""
define i64 @wide(ptr %p) noinline {{
entry:
  %v = call i{width} @crowd(ptr %p)
  %z = {"zext i32 %v to i64" if width == 32 else "add i64 %v, 0"}
  ret i64 %z
}}
"""
    obj = same_as_clang(rllvm_bin, tmp_path, "crowd", HEAD + PRINTF + crowd(width) + wide + main_of(call))
    body = objdump(obj, "crowd")
    ops = re.findall(r"\b(add|sub|imul|and|or|xor|cmp)\w*\s+-0x[0-9a-f]+\(%rbp\),", body)
    assert set(ops) >= {"add", "sub", "imul", "and", "or", "xor"}, body


# ------------------------------------------------------------ returned arrays

RETURNED = """
@from = global [16 x i32] zeroinitializer
declare void @fill(ptr)
define [16 x i32] @local() noinline {
entry:
  %a = alloca [16 x i32]
  %r = alloca [16 x i32]
  call void @fill(ptr %a)
  %v = load [16 x i32], ptr %a
  store [16 x i32] %v, ptr %r
  %w = load [16 x i32], ptr %r
  ret [16 x i32] %w
}
define [16 x i32] @passed(ptr %p) noinline {
entry:
  %v = load [16 x i32], ptr %p
  ret [16 x i32] %v
}
"""


def moves_to_frame(body: str) -> int:
    return len(re.findall(r"mov\s+%r11,-0x[0-9a-f]+\(%rbp\)", body))


def test_a_returned_local_is_copied_once(rllvm_bin, tmp_path):
    """Straight to the caller's memory: its two arrays and its value share
    no frame bytes because only one of the three is left."""
    src = tmp_path / "returned.ll"
    src.write_text(HEAD + RETURNED)
    obj = compile_obj(rllvm_bin, src, tmp_path / "returned.o", KERNEL)
    assert moves_to_frame(objdump(obj, "local")) == 0
    # A pointer the caller passed may reach the memory it returns into.
    assert moves_to_frame(objdump(obj, "passed")) == 8


# --------------------------------------------- arithmetic straight from memory

FROM_MEMORY = """
@table = global [4 x i32] [i32 3, i32 5, i32 7, i32 11]
define i64 @each(ptr %p, i64 %i, i32 %a, i64 %b) noinline {
entry:
  %p1 = getelementptr i32, ptr %p, i64 %i
  %w1 = load i32, ptr %p1
  %s1 = add i32 %a, %w1
  %p2 = getelementptr i8, ptr %p, i64 8
  %w2 = load i32, ptr %p2
  %s2 = xor i32 %w2, %s1
  %p3 = getelementptr [4 x i32], ptr @table, i64 0, i64 %i
  %w3 = load i32, ptr %p3
  %s3 = mul i32 %s2, %w3
  %w4 = load i64, ptr %p
  %s4 = sub i64 %b, %w4
  %z = zext i32 %s3 to i64
  %r = add i64 %z, %s4
  ret i64 %r
}
"""

# A store between, a second reader, and a load on the left of a `sub`: each
# keeps its load.
KEPT = """
define i32 @kept(ptr %p, ptr %q, i32 %a) noinline {
entry:
  %w1 = load i32, ptr %p
  store i32 %a, ptr %q
  %s1 = add i32 %a, %w1
  %q1 = getelementptr i8, ptr %q, i64 4
  %w2 = load i32, ptr %q1
  %s2 = xor i32 %s1, %w2
  %s3 = mul i32 %s2, %w2
  %q2 = getelementptr i8, ptr %q, i64 8
  %w3 = load i32, ptr %q2
  %s4 = sub i32 %w3, %s3
  ret i32 %s4
}
"""

WORDS = """
@words = global [4 x i32] [i32 -5, i32 1000003, i32 77, i32 -2147483648]
define i64 @both() noinline {
entry:
  %a = call i64 @each(ptr @words, i64 1, i32 -9, i64 123456789012)
  %q = getelementptr i8, ptr @words, i64 0
  %b = call i32 @kept(ptr @words, ptr %q, i32 41)
  %c = zext i32 %b to i64
  %d = mul i64 %a, 31
  %e = add i64 %d, %c
  ret i64 %e
}
"""


def test_a_load_one_operation_reads_is_its_operand(rllvm_bin, tmp_path):
    obj = kernel_as_clang(rllvm_bin, tmp_path, "memory", HEAD + PRINTF + FROM_MEMORY + KEPT + WORDS + main_of("@both()"))
    each = objdump(obj, "each")
    for op in (r"add\s+\(%rdi,%rsi,4\),%", r"xor\s+0x8\(%rdi\),%", r"imul\s+\(%r..,%rsi,4\),%", r"sub\s+\(%rdi\),%"):
        assert re.search(op, each), (op, each)
    kept = objdump(obj, "kept")
    assert len(re.findall(r"mov\s+(0x[0-9a-f]+)?\(%r[ds]i\),%", kept)) == 3, kept
