"""128-bit integer vectors in %xmm registers.

A vector every reader and writer of which works in vector registers keeps one
of %xmm2-%xmm15 from its definition to its last use; %xmm0 and %xmm1 are
scratch, and what a call or a multiply overwrites holds nothing across it. A
rotate, a shift by a constant and the shuffles SSE2 has are one to five
instructions on registers. Each witness runs rllvm's object against clang's.
"""

from __future__ import annotations

import re

import pytest

from test_arx import KERNEL
from test_opt import compile_obj, objdump, run_linked
from test_regs import HEAD, PRINTF

V = "<4 x i32>"
FRAME = re.compile(r"\(%r[bs]p\)")

# @work reads vectors at %a and %b (64 bytes each) and writes 64 at %out.
MAIN = """
@a = global [16 x i32] [i32 1, i32 -2, i32 3, i32 2147483647, i32 50, i32 60, i32 -70, i32 80,
  i32 901, i32 802, i32 703, i32 604, i32 305419896, i32 -2023406815, i32 7, i32 -1], align 1
@b = global [16 x i32] [i32 11, i32 -12, i32 13, i32 14, i32 -1, i32 65536, i32 255, i32 0,
  i32 5, i32 4, i32 3, i32 2, i32 -559038737, i32 19088743, i32 -7, i32 31], align 1
@out = global [16 x i32] zeroinitializer, align 1
define i32 @main() {
entry:
  call void @work(ptr @a, ptr @b, ptr @out)
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %n, %loop ]
  %p = getelementptr i64, ptr @out, i64 %i
  %x = load i64, ptr %p
  %r = call i32 (ptr, ...) @printf(ptr @fmt, i64 %x)
  %n = add i64 %i, 1
  %c = icmp ult i64 %n, 8
  br i1 %c, label %loop, label %done
done:
  ret i32 0
}
"""


def at(name: str, base: str, k: int) -> str:
    return f"  %{name} = getelementptr i8, ptr %{base}, i64 {16 * k}\n"


def loads(*names: str) -> str:
    """%x0..%x3 from %a and %y0..%y3 from %b."""
    text = ""
    for n in names:
        text += at(f"p{n}", "a" if n[0] == "x" else "b", int(n[1:]))
        text += f"  %{n} = load {V}, ptr %p{n}, align 1\n"
    return text


def stores(*names: str) -> str:
    return "".join(at(f"o{k}", "out", k) + f"  store {V} %{n}, ptr %o{k}, align 1\n" for k, n in enumerate(names))


def work(body: str) -> str:
    return "define void @work(ptr %a, ptr %b, ptr %out) noinline {\nentry:\n" + body + "  ret void\n}\n"


def as_clang(rllvm: str, tmp, text: str, declares: str = "") -> str:
    """@work's kernel-model code; at every level the program prints what clang's does."""
    src = tmp / "t.ll"
    src.write_text(HEAD + PRINTF + declares + text + MAIN)
    want = run_linked(compile_obj("clang", src, tmp / "c.o", ["-c", "-O2"]), tmp / "c")
    assert want[0] == 0 and want[1], want
    for level in ("-O0", "-O1", "-O2"):
        got = run_linked(compile_obj(rllvm, src, tmp / "r.o", ["-c", level]), tmp / "r")
        assert got == want, level
    kernel = compile_obj(rllvm, src, tmp / "k.o", KERNEL)
    assert run_linked(kernel, tmp / "k") == want, "kernel model"
    return objdump(kernel, "work")


def splat(n: int) -> str:
    return f"<i32 {n}, i32 {n}, i32 {n}, i32 {n}>"


# ------------------------------------------------------------------ selection


@pytest.mark.parametrize("left", [16, 7, 20, 31])
def test_a_rotate_is_done_in_registers(rllvm_bin, tmp_path, left):
    body = loads("x0", "x3")
    for x in ("x0", "x3"):
        body += f"  %l{x} = shl {V} %{x}, {splat(left)}\n  %r{x} = lshr {V} %{x}, {splat(32 - left)}\n"
        body += f"  %q{x} = or {V} %r{x}, %l{x}\n"
    # %x0 is read again after its rotate, %x3 is not.
    code = as_clang(rllvm_bin, tmp_path, work(body + stores("qx0", "qx3", "x0")))
    assert not FRAME.search(code), code
    assert len(re.findall(r"pshuf[lh]w", code)) == (4 if left == 16 else 0), code
    assert len(re.findall(r"\bp(sll|srl)d", code)) == (0 if left == 16 else 4), code


def test_two_shifts_that_are_no_rotate_stay_two_shifts(rllvm_bin, tmp_path):
    body = loads("x0", "x3")
    body += f"  %l = shl {V} %x0, {splat(16)}\n  %r = lshr {V} %x3, {splat(16)}\n  %q = or {V} %l, %r\n"
    body += f"  %m = shl {V} %x3, {splat(9)}\n  %n = lshr {V} %x3, {splat(9)}\n  %o = or {V} %m, %n\n"
    as_clang(rllvm_bin, tmp_path, work(body + stores("q", "o")))


@pytest.mark.parametrize("ty,n", [("<8 x i16>", 5), ("<4 x i32>", 9), ("<2 x i64>", 33)])
def test_a_shift_of_every_lane_by_a_constant(rllvm_bin, tmp_path, ty, n):
    lanes, elem = int(ty[1]), ty[5:-1]
    count = "<" + ", ".join([f"{elem} {n}"] * lanes) + ">"
    body = f"  %x = load {ty}, ptr %a, align 1\n"
    for k, op in enumerate(("shl", "lshr", "ashr")):
        body += f"  %s{k} = {op} {ty} %x, {count}\n" + at(f"o{k}", "out", k) + f"  store {ty} %s{k}, ptr %o{k}, align 1\n"
    as_clang(rllvm_bin, tmp_path, work(body))


def test_a_shift_with_a_count_for_each_lane(rllvm_bin, tmp_path):
    body = loads("x0", "x1") + f"  %s = lshr {V} %x0, <i32 1, i32 2, i32 3, i32 4>\n  %t = xor {V} %s, %x1\n"
    as_clang(rllvm_bin, tmp_path, work(body + stores("s", "t")))


SHUFFLES = {
    (0, 4, 1, 5): "punpckldq",
    (2, 6, 3, 7): "punpckhdq",
    (0, 1, 4, 5): "punpcklqdq",
    (2, 3, 6, 7): "punpckhqdq",
    (3, 0, 2, 2): "pshufd",
    (6, 7, 4, 5): "pshufd",
    (0, 5, 2, 7): None,
    (4, 0, 5, 1): None,
}


@pytest.mark.parametrize("mask", SHUFFLES, ids=str)
def test_a_shuffle_sse2_has_is_one_instruction(rllvm_bin, tmp_path, mask):
    m = "<" + ", ".join(f"i32 {i}" for i in mask) + ">"
    body = loads("x0", "y0") + f"  %s = shufflevector {V} %x0, {V} %y0, {V} {m}\n"
    body += f"  %t = xor {V} %s, %y0\n  %u = add {V} %t, %x0\n"
    code = as_clang(rllvm_bin, tmp_path, work(body + stores("s", "t", "u")))
    name = SHUFFLES[mask]
    if name:
        assert len(re.findall(rf"\b{name}\b", code)) == 1, code
        assert not FRAME.search(code), code


# ------------------------------------------------------------------ allocation


def test_a_subtraction_from_a_value_read_last(rllvm_bin, tmp_path):
    """The right operand's register is free, but the result is not made in it."""
    body = loads("x0", "x1", "y0")
    body += f"  %s = sub {V} %x0, %y0\n  %t = sub {V} %x1, %s\n  %u = sub {V} %x0, %t\n  %w = xor {V} %x1, %u\n"
    code = as_clang(rllvm_bin, tmp_path, work(body + stores("w", "u")))
    assert not FRAME.search(code), code


@pytest.mark.parametrize("op", ["aesenc", "aesenclast", "aesdec", "aesdeclast"])
def test_an_aes_round_is_done_in_registers(rllvm_bin, tmp_path, op):
    """Rounds that end their state's life, their key's, both and neither."""
    Q = "<2 x i64>"
    body = "".join(at(f"p{k}", "a", k) + f"  %s{k} = load {Q}, ptr %p{k}, align 1\n" for k in range(4))
    pairs = [("s0", "s1"), ("t0", "s0"), ("s2", "t1"), ("t2", "t2"), ("s3", "t3"), ("t4", "t1")]
    for n, (state, key) in enumerate(pairs):
        body += f"  %t{n} = call {Q} @llvm.x86.aesni.{op}({Q} %{state}, {Q} %{key})\n"
    text = work(body + stores("t5", "t4", "t1", "s3").replace(V, Q)).replace("noinline", 'noinline "target-features"="+aes"')
    code = as_clang(rllvm_bin, tmp_path, text, f"declare {Q} @llvm.x86.aesni.{op}({Q}, {Q})\n")
    assert len(re.findall(rf"\b{op}\b", code)) == len(pairs) and not FRAME.search(code), code



@pytest.mark.parametrize("live", [8, 13, 20, 40])
def test_more_vectors_than_registers(rllvm_bin, tmp_path, live):
    body = loads("x0", "x1", "x2", "x3")
    names = ["x0", "x1", "x2", "x3"]
    for k in range(live):
        body += f"  %v{k} = add {V} %{names[-4]}, %{names[-1]}\n"
        names.append(f"v{k}")
    acc = "x0"
    for k in range(live):
        body += f"  %w{k} = {'xor' if k % 3 else 'sub'} {V} %v{k}, %{acc}\n"
        acc = f"w{k}"
    code = as_clang(rllvm_bin, tmp_path, work(body + stores(acc, "v0", f"v{live - 1}")))
    assert bool(FRAME.search(code)) == (live > 14), code


CLOBBERS = {
    "call": f"  %c = call {V} @other({V} %x1)\n",
    "mul": f"  %c = mul {V} %x1, %y0\n",
    "aes": f"  %i = bitcast {V} %x1 to <2 x i64>\n"
    "  %j = call <2 x i64> @llvm.x86.sse2.psad.bw(<16 x i8> zeroinitializer, <16 x i8> zeroinitializer)\n"
    f"  %k = xor <2 x i64> %i, %j\n  %c = bitcast <2 x i64> %k to {V}\n",
    "float": "  %f = load double, ptr %a, align 1\n  %g = fadd double %f, %f\n  store double %g, ptr %b, align 1\n"
    f"  %c = load {V}, ptr %b, align 1\n",
}
# Every register a value may be kept in, overwritten; %v is in %xmm0.
WIPE = "\\0A".join(f"pcmpeqd %xmm{i}, %xmm{i}" for i in range(2, 16))
OTHER = f"""define {V} @other({V} %v) noinline {{
entry:
  call void asm sideeffect "{WIPE}", ""()
  %r = add {V} %v, %v
  ret {V} %r
}}
"""
PSADBW = "declare <2 x i64> @llvm.x86.sse2.psad.bw(<16 x i8>, <16 x i8>)\n"


@pytest.mark.parametrize("what", CLOBBERS)
def test_a_value_outlives_what_overwrites_the_registers(rllvm_bin, tmp_path, what):
    body = loads("x0", "x1", "x2", "x3", "y0", "y1")
    names = [f"k{i}" for i in range(9)]
    for i, n in enumerate(names):
        body += f"  %{n} = add {V} %x{i % 4}, %y{i % 2}\n"
    body += CLOBBERS[what]
    acc = "c"
    for i, n in enumerate(names):
        body += f"  %m{i} = {'sub' if i % 2 else 'xor'} {V} %{acc}, %{n}\n"
        acc = f"m{i}"
    as_clang(rllvm_bin, tmp_path, OTHER + work(body + stores(acc, "k8", "c")), PSADBW)


def loop(state: int, mix: str, init: dict[int, str] | None = None, back: list[int] | None = None) -> str:
    """Nine turns of `mix` on %s0.., which leaves %n0..; each %s takes %n of `back`."""
    init = init or {}
    back = back or list(range(state))
    text = "define void @work(ptr %a, ptr %b, ptr %out) noinline {\nentry:\n" + loads("x0", "x1", "x2", "x3")
    text += "  br label %head\nhead:\n  %i = phi i64 [ 0, %entry ], [ %in, %body ]\n"
    for k in range(state):
        text += f"  %s{k} = phi {V} [ {init.get(k, f'%x{k % 4}')}, %entry ], [ %n{back[k]}, %body ]\n"
    text += "  %go = icmp slt i64 %i, 9\n  br i1 %go, label %body, label %done\nbody:\n"
    text += "  %off = and i64 %i, 3\n  %q = getelementptr <4 x i32>, ptr %b, i64 %off\n"
    text += f"  %w = load {V}, ptr %q, align 1\n" + mix + "  %in = add i64 %i, 1\n  br label %head\ndone:\n"
    acc = "s0"
    for k in range(1, state):
        text += f"  %f{k} = {'add' if k % 2 else 'xor'} {V} %{acc}, %s{k}\n"
        acc = f"f{k}"
    return text + stores(acc, "s0", f"s{state - 1}") + "  ret void\n}\n"


def arx(state: int) -> str:
    text = ""
    for k in range(state):
        other = (k + 1) % state
        text += f"  %t{k} = add {V} %s{k}, %{'s' if other else 'n'}{other}\n"
        text += f"  %n{k} = xor {V} %t{k}, %w\n"
    return text


@pytest.mark.parametrize("state", [4, 8, 14, 18])
def test_a_loop_carries_its_vectors_in_registers(rllvm_bin, tmp_path, state):
    code = as_clang(rllvm_bin, tmp_path, loop(state, arx(state)))
    assert bool(FRAME.search(code)) == (state > 8), code


# Every edge into the loop moves the state all at once: a rotation of it, an
# exchange, and a value two phis take.
@pytest.mark.parametrize("state", [3, 16])
@pytest.mark.parametrize("turn", ["shift", "swap", "copy"])
def test_phis_take_their_values_all_at_once(rllvm_bin, tmp_path, state, turn):
    back = list(range(state))
    if turn == "shift":
        back = back[1:] + back[:1]
    elif turn == "swap":
        back[0], back[-1] = back[-1], back[0]
    else:
        back[1] = 0
    mix = "".join(f"  %n{k} = {'add' if k % 2 else 'sub'} {V} %w, %s{k}\n" for k in range(state))
    as_clang(rllvm_bin, tmp_path, loop(state, mix, {1: "zeroinitializer"}, back))


def test_phis_of_the_phis_themselves(rllvm_bin, tmp_path):
    """The loop hands its own phis round, so the moves on its edge form a cycle."""
    text = loop(5, "").replace("%n0,", "%s1,").replace("%n1,", "%s2,").replace("%n2,", "%s0,")
    text = text.replace("%n3,", "%s4,").replace("%n4,", "%s3,")
    code = as_clang(rllvm_bin, tmp_path, text)
    assert not FRAME.search(code), code


def test_an_address_keeps_its_register_across_vector_work(rllvm_bin, tmp_path):
    """The pointers are read once each, from where they arrive."""
    body = loads("x0", "y0")
    for k in range(6):
        body += f"  %v{k} = add {V} %{f'v{k - 1}' if k else 'x0'}, %y0\n"
    code = as_clang(rllvm_bin, tmp_path, work(body + stores("v5", "v4", "v3")))
    assert not FRAME.search(code), code


# A vector read once, by arithmetic, is loaded there and takes no register
# from the values that live across it: 13 of them and 6 loads made ahead.
def test_a_load_waits_for_the_arithmetic_that_reads_it(rllvm_bin, tmp_path):
    body = loads("x0", "x1", "x2", "x3")
    names = [f"k{i}" for i in range(13)]
    for i, n in enumerate(names):
        body += f"  %{n} = add {V} %x{i % 4}, %{names[i - 1] if i else 'x1'}\n"
    body += "".join(at(f"pw{i}", "b", i % 4) + f"  %w{i} = load {V}, ptr %pw{i}, align 1\n" for i in range(6))
    acc = "k0"
    for i in range(6):
        # On the left of a subtraction the load is no operand to wait for.
        body += f"  %t{i} = {'add' if i % 2 else 'xor'} {V} %w{i}, %{acc}\n"
        acc = f"t{i}"
    for i, n in enumerate(names):
        body += f"  %z{i} = sub {V} %{acc}, %{n}\n"
        acc = f"z{i}"
    code = as_clang(rllvm_bin, tmp_path, work(body + stores(acc)))
    assert not FRAME.search(code), code


def test_a_load_does_not_wait_past_a_store(rllvm_bin, tmp_path):
    body = loads("x0", "y0", "y1") + f"  store {V} %y1, ptr %px0, align 1\n  %s = add {V} %y0, %x0\n"
    body += f"  %d = sub {V} %x0, %s\n"
    as_clang(rllvm_bin, tmp_path, work(body + stores("s", "d")))
