"""What a call costs: a function that uses no stack builds no frame.

ritz1 calls a small accessor or a check for most of what it does, so the
instructions around the body count for more than the body. -O2 drops the
frame of a function that neither calls nor touches its stack. -O0 and -O1
(the kernel's level) keep it: a walk of saved %rbp sees every function.
"""

from __future__ import annotations

import re
import subprocess

import pytest

from test_opt import compile_obj, objdump
from test_regs import HEAD, PRINTF, same_as_clang

FRAME = re.compile(r"%[re]bp|%[re]sp")


def main_of(*calls: str) -> str:
    lines = []
    for n, call in enumerate(calls):
        lines.append(f"  %r{n} = call i64 {call}")
        lines.append(f"  %q{n} = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r{n})")
    return "define i32 @main() {\nentry:\n" + "\n".join(lines) + "\n  ret i32 0\n}\n"


PICK = """
@words = global [3 x i64] [i64 7, i64 8, i64 9]
define i64 @pick(ptr %w, i64 %i, i64 %n) noinline {
entry:
  %in = icmp ult i64 %i, %n
  br i1 %in, label %read, label %none
read:
  %p = getelementptr i64, ptr %w, i64 %i
  %v = load i64, ptr %p
  ret i64 %v
none:
  ret i64 -1
}
""" + main_of("@pick(ptr @words, i64 2, i64 3)", "@pick(ptr @words, i64 3, i64 3)")


def test_a_leaf_that_uses_no_stack_has_no_frame(rllvm_bin, tmp_path):
    pick = objdump(same_as_clang(rllvm_bin, tmp_path, "pick", HEAD + PRINTF + PICK), "pick")
    assert not FRAME.search(pick), pick


@pytest.mark.parametrize("level", ["-O0", "-O1"])
def test_a_kernel_leaf_keeps_its_frame(rllvm_bin, tmp_path, level):
    pick = objdump(same_as_clang(rllvm_bin, tmp_path, "kept", HEAD + PRINTF + PICK, level), "pick")
    assert re.search(r"push\s+%rbp", pick), pick


# `@stop` prints how far %rsp is from the 16-byte alignment every callee may
# rely on.
CHECKED = """
declare void @_exit(i32)
declare i32 @fflush(ptr)
define void @stop(i64 %code) noinline {
entry:
  %sp = call i64 asm sideeffect "movq %rsp, $0", "=r"()
  %off = and i64 %sp, 15
  %t = add i64 %code, %off
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %t)
  %f = call i32 @fflush(ptr null)
  call void @_exit(i32 3)
  unreachable
}
@bytes = global [4 x i64] [i64 5, i64 6, i64 7, i64 8]
define i64 @at(ptr %w, i64 %i) noinline {
entry:
  %bad = icmp uge i64 %i, 4
  br i1 %bad, label %fail, label %go
fail:
  call void @stop(i64 99)
  unreachable
go:
  %p = getelementptr i64, ptr %w, i64 %i
  %v = load i64, ptr %p
  ret i64 %v
}
"""


@pytest.mark.parametrize("index", [3, 4])
def test_a_failed_check_builds_the_frame_its_call_needs(rllvm_bin, tmp_path, index):
    text = HEAD + PRINTF + CHECKED + main_of(f"@at(ptr @bytes, i64 {index})")
    at = objdump(same_as_clang(rllvm_bin, tmp_path, f"at{index}", text), "at")
    assert len(re.findall(r"push\s+%rbp", at)) == 1, at
    assert not re.search(r"pop\s+%rbp", at), at


STACKS = {
    "a value kept across a call": """
define i64 @other(i64 %x) noinline {
entry:
  %r = mul i64 %x, 3
  ret i64 %r
}
define i64 @f(i64 %a, i64 %b) noinline {
entry:
  %x = call i64 @other(i64 %a)
  %r = add i64 %x, %b
  ret i64 %r
}
""",
    "an array": """
define i64 @f(i64 %a, i64 %b) noinline {
entry:
  %room = alloca [4 x i64]
  %i = and i64 %a, 3
  %p = getelementptr [4 x i64], ptr %room, i64 0, i64 %i
  store volatile i64 %b, ptr %p
  %r = load volatile i64, ptr %p
  ret i64 %r
}
""",
    "inline asm": """
define i64 @f(i64 %a, i64 %b) noinline {
entry:
  call void asm sideeffect "nop", "~{memory}"()
  ret i64 7
}
""",
}


@pytest.mark.parametrize("name", STACKS)
def test_a_function_that_uses_the_stack_keeps_its_frame(rllvm_bin, tmp_path, name):
    text = HEAD + PRINTF + STACKS[name] + main_of("@f(i64 2, i64 40)")
    f = objdump(same_as_clang(rllvm_bin, tmp_path, "stacks", text), "f")
    assert re.search(r"push\s+%rbp", f), f


def test_a_stack_argument_is_found_without_a_frame_or_with_one(rllvm_bin, tmp_path):
    text = HEAD + PRINTF + """
define i64 @f(i64 %a, i64 %b, i64 %c, i64 %d, i64 %e, i64 %g, i64 %h, i64 %i) noinline {
entry:
  %x = mul i64 %h, 10
  %y = add i64 %x, %i
  ret i64 %y
}
""" + main_of("@f(i64 1, i64 2, i64 3, i64 4, i64 5, i64 6, i64 7, i64 8)")
    same_as_clang(rllvm_bin, tmp_path, "eight", text)


def test_an_ordinary_call_does_not_set_al(rllvm_bin, tmp_path):
    """ritz1 declares every callee `(...)` and calls it as `i64 (args)`. The
    call's own type decides, as in LLVM: only a variadic call counts its
    vector registers in %al."""
    src = tmp_path / "al.ll"
    src.write_text(HEAD + """
declare i64 @far(...)
define i64 @plain(i64 %a) {
entry:
  %r = call i64 @far(i64 %a)
  ret i64 %r
}
define i64 @counted(i64 %a) {
entry:
  %r = call i64 (...) @far(i64 %a)
  ret i64 %r
}
""")
    obj = tmp_path / "al.o"
    subprocess.run([rllvm_bin, "-c", "-O2", str(src), "-o", str(obj)], check=True)
    assert not re.search(r"xor\s+%eax,%eax", objdump(obj, "plain"))
    assert re.search(r"xor\s+%eax,%eax", objdump(obj, "counted"))


def test_a_pointer_is_tested_against_null_in_one_instruction(rllvm_bin, tmp_path):
    text = HEAD + PRINTF + """
@word = global i64 5
define i64 @f(ptr %p, i64 %d) noinline {
entry:
  %none = icmp eq ptr %p, null
  br i1 %none, label %no, label %yes
yes:
  %v = load i64, ptr %p
  ret i64 %v
no:
  ret i64 %d
}
define i64 @g(ptr %p) noinline {
entry:
  %some = icmp ne ptr %p, null
  %r = zext i1 %some to i64
  ret i64 %r
}
""" + main_of("@f(ptr @word, i64 1)", "@f(ptr null, i64 1)", "@g(ptr @word)", "@g(ptr null)")
    obj = same_as_clang(rllvm_bin, tmp_path, "null", text)
    for name in ("f", "g"):
        body = objdump(obj, name)
        assert re.search(r"test\s+(%\w+),\1", body), body
        assert "$0x0" not in body, body


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_every_order_against_zero_reads_the_same_flags(rllvm_bin, tmp_path, level):
    """`test` stands in for a compare with 0 under every predicate."""
    bits = "\n".join(f"  %c{n} = icmp {p} i64 %x, 0\n  %z{n} = zext i1 %c{n} to i64\n"
                     f"  %s{n} = shl i64 %z{n}, {n}" for n, p in enumerate(PREDS))
    ors = "\n".join(f"  %o{n + 1} = or i64 %o{n}, %s{n}" for n in range(len(PREDS)))
    jumps = "\n".join(f"""define i64 @j{n}(i64 %x) noinline {{
entry:
  %c = icmp {p} i64 %x, 0
  br i1 %c, label %a, label %b
a:
  ret i64 1
b:
  ret i64 0
}}""" for n, p in enumerate(PREDS))
    text = (HEAD + PRINTF + f"define i64 @f(i64 %x) noinline {{\nentry:\n  %o0 = add i64 0, 0\n{bits}\n{ors}\n"
            f"  ret i64 %o{len(PREDS)}\n}}\n" + jumps + "\n"
            + main_of(*[f"@{fn}(i64 {x})" for fn in ["f"] + [f"j{n}" for n in range(len(PREDS))]
                        for x in (0, 1, -1, -9223372036854775808)]))
    same_as_clang(rllvm_bin, tmp_path, "zero", text, level)


PREDS = ["eq", "ne", "slt", "sle", "sgt", "sge", "ult", "ule", "ugt", "uge"]


@pytest.mark.parametrize("width", [8, 16, 32])
@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_a_compare_reads_only_its_own_width(rllvm_bin, tmp_path, level, width):
    """The registers arrive with rubbish above the operands' width, and each
    constant is one that a wider compare could read another way."""
    lo, hi = -(1 << (width - 1)), (1 << (width - 1)) - 1
    fns, calls = [], []
    values = (0, 1, -1, lo, hi, -12)
    for p in PREDS:
        for n, k in enumerate(["%b", "-1", "-12", str(lo), str(hi)]):
            fns.append(f"""define i64 @{p}{n}(i64 %wa, i64 %wb) noinline {{
entry:
  %a = trunc i64 %wa to i{width}
  %b = trunc i64 %wb to i{width}
  %c = icmp {p} i{width} %a, {k}
  %z = zext i1 %c to i64
  br i1 %c, label %yes, label %no
yes:
  %y = add i64 %z, 10
  ret i64 %y
no:
  %u = add i64 %z, 20
  ret i64 %u
}}""")
            above = 5 << width
            for x in values:
                for y in values if n == 0 else (0,):
                    calls.append(f"@{p}{n}(i64 {(x % (1 << width)) + above}, i64 {(y % (1 << width)) + 2 * above})")
    same_as_clang(rllvm_bin, tmp_path, "width", HEAD + PRINTF + "\n".join(fns) + "\n" + main_of(*calls), level)


def test_a_signed_i32_compare_extends_nothing(rllvm_bin, tmp_path):
    text = HEAD + PRINTF + """
define i64 @f(i32 %a, i32 %b) noinline {
entry:
  %c = icmp slt i32 %a, %b
  br i1 %c, label %yes, label %no
yes:
  %d = icmp sgt i32 %a, -7
  %z = zext i1 %d to i64
  ret i64 %z
no:
  ret i64 9
}
""" + main_of("@f(i32 -8, i32 3)", "@f(i32 -3, i32 3)", "@f(i32 4, i32 3)")
    f = objdump(same_as_clang(rllvm_bin, tmp_path, "narrow", text), "f")
    assert "movs" not in f and "cltq" not in f, f


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_a_sum_into_another_register_is_one_lea(rllvm_bin, tmp_path, level):
    """Both operands live on, so each sum needs a register of its own."""
    text = HEAD + PRINTF + """
define i64 @f(i64 %a, i64 %b) noinline {
entry:
  %s = add i64 %a, 7
  %d = sub i64 %a, 9
  %t = add i64 %a, %b
  %x = mul i64 %s, %d
  %y = mul i64 %x, %t
  %z = mul i64 %y, %a
  %w = xor i64 %z, %b
  ret i64 %w
}
define i64 @narrow(i32 %a, i16 %h, i16 %h9) noinline {
entry:
  %s = add i32 %a, 7
  %d = sub i32 %a, -2147483648
  %h0 = add i16 %h, %h9
  %h1 = add i16 %h, 3
  %h3 = zext i16 %h0 to i32
  %h4 = zext i16 %h1 to i32
  %h2 = mul i32 %h3, %h4
  %x = mul i32 %s, %d
  %y = xor i32 %x, %a
  %z = add i32 %y, %h2
  %q = zext i16 %h to i32
  %k = xor i32 %z, %q
  %k1 = zext i16 %h9 to i32
  %k2 = mul i32 %k, %k1
  %w = zext i32 %k2 to i64
  ret i64 %w
}
define i64 @far(i64 %a) noinline {
entry:
  %s = sub i64 %a, -2147483648
  %t = add i64 %a, -2147483648
  %x = mul i64 %s, %t
  %y = xor i64 %x, %a
  ret i64 %y
}
""" + main_of("@far(i64 3)", "@f(i64 5, i64 11)", "@f(i64 -5, i64 9223372036854775807)",
              "@narrow(i32 -3, i16 -1, i16 5)", "@narrow(i32 2147483647, i16 32767, i16 -7)")
    obj = same_as_clang(rllvm_bin, tmp_path, "sums", text, level)
    if level == "-O2":
        f = objdump(obj, "f")
        assert len(re.findall(r"\blea\b", f)) == 3, f
        assert not re.search(r"\badd\b|\bsub\b", f), f


def test_a_bool_result_is_masked_once(rllvm_bin, tmp_path):
    text = HEAD + PRINTF + """
define i1 @odd(i64 %x) noinline {
entry:
  %r = trunc i64 %x to i1
  ret i1 %r
}
define i64 @f(i64 %x) noinline {
entry:
  %c = call i1 @odd(i64 %x)
  br i1 %c, label %a, label %b
a:
  ret i64 10
b:
  ret i64 20
}
""" + main_of("@f(i64 3)", "@f(i64 4)")
    f = objdump(same_as_clang(rllvm_bin, tmp_path, "odd", text), "f")
    assert "movzb" not in f, f


def test_a_narrow_result_is_cut_to_its_width(rllvm_bin, tmp_path):
    """A callee may leave rubbish above an i8 or an i1 result."""
    text = HEAD + PRINTF + """
define i64 @wide(i64 %x) noinline {
entry:
  %r = mul i64 %x, 257
  ret i64 %r
}
@slot = global ptr @wide
define i64 @f(i64 %x) noinline {
entry:
  %fp = load volatile ptr, ptr @slot
  %b = call i8 %fp(i64 %x)
  %o = call i1 %fp(i64 %x)
  %b1 = zext i8 %b to i64
  %o1 = zext i1 %o to i64
  %s = shl i64 %b1, 1
  %r = add i64 %s, %o1
  ret i64 %r
}
""" + main_of("@f(i64 3)", "@f(i64 254)")
    same_as_clang(rllvm_bin, tmp_path, "cut", text)


@pytest.mark.parametrize("op", ["sadd", "uadd", "ssub", "usub"])
@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_checked_i32_arithmetic_with_a_negative_constant(rllvm_bin, tmp_path, level, op):
    """The constant is an immediate of the 32-bit instruction, whose flags
    say what the check reads."""
    constants = [-1, -7, -2147483648, 2147483647]
    fns = "\n".join(f"""define i64 @f{n}(i32 %a) noinline {{
entry:
  %r = call {{i32, i1}} @llvm.{op}.with.overflow.i32(i32 %a, i32 {k})
  %v = extractvalue {{i32, i1}} %r, 0
  %o = extractvalue {{i32, i1}} %r, 1
  %v1 = zext i32 %v to i64
  %o1 = zext i1 %o to i64
  %s = shl i64 %v1, 1
  %t = or i64 %s, %o1
  ret i64 %t
}}""" for n, k in enumerate(constants))
    calls = [f"@f{n}(i32 {a})" for n in range(len(constants)) for a in (0, 1, -1, 6, 7, 2147483647, -2147483648)]
    text = (HEAD + PRINTF + f"declare {{i32, i1}} @llvm.{op}.with.overflow.i32(i32, i32)\n" + fns + "\n" + main_of(*calls))
    same_as_clang(rllvm_bin, tmp_path, "checked", text, level)
