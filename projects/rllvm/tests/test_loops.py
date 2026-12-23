"""What one trip of a loop costs: its test, its rotates and its checks.

A `while` is laid out test first. The jump at the end of its body carries that
test, so a trip takes one branch.
"""

from __future__ import annotations

import re

import pytest

from test_leaf import main_of
from test_opt import objdump
from test_regs import HEAD, PRINTF, same_as_clang

LEVELS = pytest.mark.parametrize("level", ["-O0", "-O2"])


def jumps(text: str) -> list[str]:
    return re.findall(r"\bjmp\b.*", text)


COUNT = """
@bytes = global [6 x i8] c"abcdef"
define i64 @f(ptr %p, i64 %n) noinline {
entry:
  br label %head
head:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %t = phi i64 [ 7, %entry ], [ %t1, %body ]
  %in = icmp slt i64 %i, %n
  br i1 %in, label %body, label %out
body:
  %q = getelementptr i8, ptr %p, i64 %i
  %c = load i8, ptr %q
  %w = zext i8 %c to i64
  %m = mul i64 %t, 31
  %t1 = xor i64 %m, %w
  %i1 = add i64 %i, 1
  br label %head
out:
  ret i64 %t
}
""" + main_of("@f(ptr @bytes, i64 6)", "@f(ptr @bytes, i64 0)", "@f(ptr @bytes, i64 -1)", "@f(ptr @bytes, i64 1)")


def test_a_while_loop_has_one_branch_a_trip(rllvm_bin, tmp_path):
    f = objdump(same_as_clang(rllvm_bin, tmp_path, "count", HEAD + PRINTF + COUNT), "f")
    assert jumps(f) == [], f


@LEVELS
def test_an_exit_that_takes_values_gets_them_from_the_jump_back(rllvm_bin, tmp_path, level):
    """Both edges of the test at the bottom leave with the header's values:
    the exit's phis, and phis that trade places on the way back."""
    text = HEAD + PRINTF + """
define i64 @f(i64 %a, i64 %b, i64 %n) noinline {
entry:
  %skip = icmp eq i64 %n, 77
  br i1 %skip, label %out, label %head
head:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %x = phi i64 [ %a, %entry ], [ %y, %body ]
  %y = phi i64 [ %b, %entry ], [ %x, %body ]
  %t = phi i64 [ 1, %entry ], [ %t1, %body ]
  %in = icmp ult i64 %i, %n
  br i1 %in, label %body, label %out
body:
  %m = mul i64 %t, 5
  %t1 = add i64 %m, %x
  %i1 = add i64 %i, 1
  br label %head
out:
  %r = phi i64 [ 9, %entry ], [ %t, %head ]
  %s = phi i64 [ %a, %entry ], [ %x, %head ]
  %u = mul i64 %r, 1000
  %v = add i64 %u, %s
  ret i64 %v
}
""" + main_of(*[f"@f(i64 3, i64 4, i64 {n})" for n in (0, 1, 2, 5, 77)])
    same_as_clang(rllvm_bin, tmp_path, "trade", text, level)


@LEVELS
def test_a_loop_whose_test_reads_a_slot_or_calls_keeps_its_jump_right(rllvm_bin, tmp_path, level):
    """More values than registers, live across a call: the bound and the
    counter sit in slots, and the header reads them there."""
    held = "\n".join(f"  %k{n} = mul i64 %a, {n + 3}" for n in range(9))
    mix = "\n".join(f"  %m{n + 1} = add i64 %m{n}, %k{n}" for n in range(9))
    text = HEAD + PRINTF + f"""
define i64 @other(i64 %x) noinline {{
entry:
  %r = xor i64 %x, 5
  ret i64 %r
}}
define i64 @f(i64 %a, i64 %n) noinline {{
entry:
{held}
  br label %head
head:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %t = phi i64 [ 0, %entry ], [ %m9, %body ]
  %in = icmp slt i64 %i, %n
  br i1 %in, label %body, label %out
body:
  %m0 = call i64 @other(i64 %t)
{mix}
  %i1 = add i64 %i, 1
  br label %head
out:
  ret i64 %t
}}
""" + main_of("@f(i64 2, i64 4)", "@f(i64 2, i64 0)")
    same_as_clang(rllvm_bin, tmp_path, "slots", text, level)


@LEVELS
@pytest.mark.parametrize("width", [8, 16, 32, 64])
def test_narrow_and_constant_bounds(rllvm_bin, tmp_path, level, width):
    text = HEAD + PRINTF + "".join(f"""
define i64 @{pred}(i{width} %from) noinline {{
entry:
  br label %head
head:
  %i = phi i{width} [ %from, %entry ], [ %i1, %body ]
  %t = phi i64 [ 0, %entry ], [ %t1, %body ]
  %in = icmp {pred} i{width} %i, {bound}
  br i1 %in, label %body, label %out
body:
  store volatile i64 %t, ptr @seen
  %t1 = add i64 %t, 1
  %i1 = add i{width} %i, {step}
  br label %head
out:
  ret i64 %t
}}
""" for pred, bound, step in [("slt", -3, 1), ("sgt", -100, -7), ("ult", 90, 9), ("ne", -5, 1)])
    text += "@seen = global i64 0\n" + main_of(
        f"@slt(i{width} -9)", f"@slt(i{width} 4)", f"@sgt(i{width} 5)", f"@ult(i{width} 0)",
        f"@ult(i{width} -1)", f"@ne(i{width} -20)")
    same_as_clang(rllvm_bin, tmp_path, "narrow", text, level)


ROTATES = "".join(f"""
define i{w} @r{w}_{n}(i{w} %x) noinline {{
entry:
  %h = shl i{w} %x, {n}
  %l = lshr i{w} %x, {w - n}
  %r = or i{w} {pair}
  ret i{w} %r
}}
""" for w, n, pair in [(32, 7, "%h, %l"), (32, 25, "%l, %h"), (64, 1, "%h, %l"), (64, 63, "%l, %h")])


def test_two_shifts_and_an_or_are_one_rotate(rllvm_bin, tmp_path):
    text = HEAD + PRINTF + ROTATES + """
define i64 @f(i64 %x) noinline {
entry:
  %n = trunc i64 %x to i32
  %a = call i32 @r32_7(i32 %n)
  %b = call i32 @r32_25(i32 %n)
  %c = call i64 @r64_1(i64 %x)
  %d = call i64 @r64_63(i64 %x)
  %a1 = zext i32 %a to i64
  %b1 = zext i32 %b to i64
  %s = mul i64 %a1, %b1
  %t = add i64 %s, %c
  %u = xor i64 %t, %d
  ret i64 %u
}
""" + main_of("@f(i64 -7046029254386353131)", "@f(i64 1)", "@f(i64 2147483648)")
    obj = same_as_clang(rllvm_bin, tmp_path, "rot", text)
    for name in ("r32_7", "r32_25", "r64_1", "r64_63"):
        body = objdump(obj, name)
        assert re.search(r"\bro[lr]\b", body), body
        assert not re.search(r"\bsh[lr]\b", body), body


def test_shifts_that_are_not_a_rotate_stay(rllvm_bin, tmp_path):
    """Two values, two amounts that do not add up, a signed shift, and a
    rotate whose shifts are read again."""
    text = HEAD + PRINTF + """
define i64 @f(i64 %x, i64 %y) noinline {
entry:
  %a = shl i64 %x, 8
  %b = lshr i64 %y, 56
  %two = or i64 %a, %b
  %c = lshr i64 %x, 55
  %short = or i64 %a, %c
  %d = ashr i64 %x, 56
  %signed = or i64 %a, %d
  %e = shl i64 %y, 5
  %g = lshr i64 %y, 59
  %again = or i64 %e, %g
  %s1 = mul i64 %two, 3
  %s2 = xor i64 %s1, %short
  %s3 = mul i64 %s2, 5
  %s4 = xor i64 %s3, %signed
  %s5 = mul i64 %s4, 7
  %s6 = xor i64 %s5, %again
  %s7 = add i64 %s6, %e
  %s8 = xor i64 %s7, %g
  ret i64 %s8
}
""" + main_of("@f(i64 -7046029254386353131, i64 -2)", "@f(i64 81985529216486895, i64 -9223372036854775807)")
    same_as_clang(rllvm_bin, tmp_path, "notrot", text)


def test_a_masked_bit_is_tested_by_the_mask(rllvm_bin, tmp_path):
    text = HEAD + PRINTF + """
define i64 @f(i64 %x) noinline {
entry:
  %m = and i64 %x, 12
  %z = icmp eq i64 %m, 0
  br i1 %z, label %none, label %some
none:
  ret i64 1
some:
  ret i64 %m
}
define i64 @sign(i32 %x) noinline {
entry:
  %m = or i32 %x, 3
  %z = icmp slt i32 %m, 0
  br i1 %z, label %neg, label %pos
neg:
  ret i64 1
pos:
  %w = zext i32 %m to i64
  ret i64 %w
}
define i64 @between(i64 %x, i64 %y) noinline {
entry:
  %m = and i64 %x, 12
  %s = add i64 %y, 1
  %z = icmp eq i64 %m, 0
  br i1 %z, label %none, label %some
none:
  ret i64 %s
some:
  %r = mul i64 %m, %s
  ret i64 %r
}
""" + main_of("@f(i64 3)", "@f(i64 7)", "@sign(i32 -9)", "@sign(i32 9)", "@between(i64 3, i64 -1)", "@between(i64 4, i64 4)")
    f = objdump(same_as_clang(rllvm_bin, tmp_path, "mask", text), "f")
    assert not re.search(r"\btest\b|\bcmp\b", f), f


@pytest.mark.parametrize("op, k", [("sadd", 1), ("sadd", 40), ("sadd", -3), ("ssub", 1), ("ssub", -6)])
def test_a_checked_step_builds_no_64_bit_bound(rllvm_bin, tmp_path, op, k):
    """The sum on the wrong side of its operand says it overflowed."""
    text = HEAD + PRINTF + f"""
declare {{i64, i1}} @llvm.{op}.with.overflow.i64(i64, i64)
define i64 @f(i64 %x) noinline {{
entry:
  %r = call {{i64, i1}} @llvm.{op}.with.overflow.i64(i64 %x, i64 {k})
  %v = extractvalue {{i64, i1}} %r, 0
  %o = extractvalue {{i64, i1}} %r, 1
  br i1 %o, label %bad, label %good
bad:
  ret i64 111
good:
  ret i64 %v
}}
""" + main_of(*[f"@f(i64 {x})" for x in (0, 5, -5, *[9223372036854775807 - d for d in (0, 1, 5, 6, 7, 39, 40)],
                                          *[-9223372036854775808 + d for d in (0, 1, 2, 3, 5, 6)])])
    f = objdump(same_as_clang(rllvm_bin, tmp_path, "step", text), "f")
    assert "movabs" not in f, f


@LEVELS
def test_a_header_that_keeps_a_double_copies_it_each_trip(rllvm_bin, tmp_path, level):
    """A double phi lives in a slot the header fills, so the jump goes there."""
    text = HEAD + PRINTF + """
define i64 @f(i64 %n) noinline {
entry:
  br label %head
head:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %d = phi double [ 1.5, %entry ], [ %d1, %body ]
  %in = icmp slt i64 %i, %n
  br i1 %in, label %body, label %out
body:
  %d1 = fadd double %d, %d
  %i1 = add i64 %i, 1
  br label %head
out:
  %r = fptosi double %d to i64
  ret i64 %r
}
""" + main_of("@f(i64 0)", "@f(i64 1)", "@f(i64 5)")
    same_as_clang(rllvm_bin, tmp_path, "double", text, level)


@LEVELS
def test_an_exit_past_the_next_block_is_jumped_to(rllvm_bin, tmp_path, level):
    text = HEAD + PRINTF + """
define i64 @f(i64 %n, i64 %k) noinline {
entry:
  br label %head
head:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %in = icmp slt i64 %i, %n
  br i1 %in, label %body, label %out
body:
  store volatile i64 %i, ptr @seen
  %i1 = add i64 %i, 1
  br label %head
odd:
  store volatile i64 55, ptr @seen
  br label %last
out:
  %o = and i64 %k, 1
  %z = icmp eq i64 %o, 0
  br i1 %z, label %last, label %odd
last:
  %s = load volatile i64, ptr @seen
  ret i64 %s
}
@seen = global i64 0
""" + main_of("@f(i64 3, i64 2)", "@f(i64 3, i64 1)", "@f(i64 9, i64 0)")
    same_as_clang(rllvm_bin, tmp_path, "past", text, level)


# Two parts of one or, each read once, that are not one rotate.
NOT_ROTATES = {
    "values": ("shl i64 %x, 8", "lshr i64 %y, 56"),
    "amounts": ("shl i64 %x, 8", "lshr i64 %x, 55"),
    "both-left": ("shl i64 %x, 8", "shl i64 %x, 56"),
    "signed": ("shl i64 %x, 8", "ashr i64 %x, 56"),
}


@pytest.mark.parametrize("parts", NOT_ROTATES)
def test_a_pair_that_is_not_a_rotate(rllvm_bin, tmp_path, parts):
    left, right = NOT_ROTATES[parts]
    text = HEAD + PRINTF + f"""
define i64 @f(i64 %x, i64 %y) noinline {{
entry:
  %a = {left}
  %b = {right}
  %r = or i64 %a, %b
  ret i64 %r
}}
""" + main_of("@f(i64 -7046029254386353131, i64 -2)", "@f(i64 81985529216486895, i64 -9223372036854775807)")
    same_as_clang(rllvm_bin, tmp_path, parts, text)


# Where the last `and` or `or` did not set the flags the branch needs.
STALE = {
    # A block two paths reach: %q comes from the one that did no `and`.
    "label": """
  %c = icmp ult i64 %y, 100
  br i1 %c, label %mask, label %other
other:
  %q = mul i64 %y, %x
  store volatile i64 %q, ptr @seen
  br label %join
mask:
  store volatile i64 %y, ptr @seen
  %m = and i64 %x, 12
  br label %join
join:
  %p = phi i64 [ %q, %other ], [ %m, %mask ]
  %z = icmp eq i64 %p, 0""",
    # The difference sets the flags after the `and`.
    "between": """
  %p = and i64 %x, 12
  %d = sub i64 %y, %x
  store volatile i64 %d, ptr @seen
  %z = icmp eq i64 %p, 0""",
    # Another register is the one compared.
    "register": """
  %m = and i64 %x, 12
  store volatile i64 %y, ptr @seen
  %p = or i64 %m, 1
  %z = icmp eq i64 %y, 0""",
    # The low half is zero, the whole is not.
    "width": """
  %p = and i64 %x, -16
  %t = trunc i64 %p to i32
  %z = icmp eq i32 %t, 0""",
}


@pytest.mark.parametrize("level", ["-O0", "-O1", "-O2"])
@pytest.mark.parametrize("why", STALE)
def test_flags_that_say_something_else_are_not_used(rllvm_bin, tmp_path, why, level):
    text = HEAD + PRINTF + f"""
@seen = global i64 0
define i64 @f(i64 %x, i64 %y) noinline {{
entry:{STALE[why]}
  br i1 %z, label %none, label %some
none:
  ret i64 -1
some:
  %e = sub i64 %p, %x
  ret i64 %e
}}
""" + main_of("@f(i64 4, i64 4)", "@f(i64 3, i64 9)", "@f(i64 0, i64 700)", "@f(i64 7, i64 0)",
              "@f(i64 4294967296, i64 1)", "@f(i64 5, i64 300)", "@f(i64 4, i64 700)", "@f(i64 3, i64 3)")
    same_as_clang(rllvm_bin, tmp_path, why, text, level)


# A sum beside a bound that is not the sum's own.
OTHER_BOUNDS = {
    "step": ("add i64 %x, 3", "sgt i64 %x, 9223372036854775802"),
    "value": ("add i64 %y, 5", "sgt i64 %x, 9223372036854775802"),
    "direction": ("add i64 %x, -9223372036854775806", "sgt i64 %x, -3"),
    "down": ("add i64 %x, 9223372036854775805", "slt i64 %x, -3"),
}


@pytest.mark.parametrize("bound", OTHER_BOUNDS)
def test_a_bound_of_another_sum_is_compared_as_it_is(rllvm_bin, tmp_path, bound):
    add, cmp = OTHER_BOUNDS[bound]
    text = HEAD + PRINTF + f"""
define i64 @f(i64 %x, i64 %y) noinline {{
entry:
  %s = {add}
  %z = icmp {cmp}
  br i1 %z, label %past, label %in
past:
  ret i64 %x
in:
  ret i64 %s
}}
""" + main_of(*[f"@f(i64 {x}, i64 {y})" for x in (0, 1, -1, -2, -3, -4, 9223372036854775807, 9223372036854775802,
                                                 9223372036854775803, 9223372036854775804, -9223372036854775808)
                for y in (0, 9223372036854775806)])
    same_as_clang(rllvm_bin, tmp_path, bound, text)


# What the header's compare reads: an i8 it must sign-extend, a bound that
# lives across a call, and one that is an address no register holds.
CROWDED = {
    "signed-i8": ("i8", "0", "slt i8 %i, %n", "add i8 %i, 1", ""),
    "call": ("i64", "0", "slt i64 %i, %n", "add i64 %i, 1",
             "  %c = call i64 @other(i64 %a)\n  store volatile i64 %c, ptr @seen\n"),
    "address": ("ptr", "@room", "ne ptr %i, getelementptr (i8, ptr @room, i64 5)", "getelementptr i8, ptr %i, i64 1", ""),
}


@LEVELS
@pytest.mark.parametrize("why", CROWDED)
@pytest.mark.parametrize("phis", [1, 3, 6])
def test_the_jump_back_keeps_the_values_it_just_copied(rllvm_bin, tmp_path, phis, why, level):
    """`%pN` is read in the body alone, and takes a constant on the way back.
    Its register looks idle there, but the compare must not use it."""
    ty, start, test, step, call = CROWDED[why]
    arg = "i64" if ty == "ptr" else ty
    trips = (0, 1, 4) if arg == ty else (0,)
    heads = "".join(f"  %p{k} = phi i64 [ {k + 1}, %entry ], [ {k + 20}, %body ]\n" for k in range(phis))
    held = "".join(f"  %h{k} = mul i64 %a, {k + 3}\n" for k in range(9))
    reads = "".join(f"  %r{k} = load volatile i64, ptr @seen\n  %s{k} = mul i64 %r{k}, 7\n"
                    f"  %u{k} = add i64 %s{k}, %p{k}\n  store volatile i64 %u{k}, ptr @seen\n" for k in range(phis))
    sums = "  %e0 = add i64 %a, 0\n" + "".join(f"  %e{k + 1} = add i64 %e{k}, %h{k}\n" for k in range(9))
    text = HEAD + PRINTF + f"""
@seen = global i64 0
@room = global [8 x i8] zeroinitializer
define i64 @other(i64 %x) noinline {{
entry:
  %r = xor i64 %x, 5
  ret i64 %r
}}
define i64 @f({arg} %n, i64 %a) noinline {{
entry:
{held}  br label %head
head:
  %i = phi {ty} [ {start}, %entry ], [ %i1, %body ]
{heads}  %in = icmp {test}
  br i1 %in, label %body, label %out
body:
{call}{reads}  %i1 = {step}
  br label %head
out:
{sums}  %last = load volatile i64, ptr @seen
  %all = xor i64 %last, %e9
  ret i64 %all
}}
""" + main_of(*[f"@f({arg} {n}, i64 3)" for n in trips])
    same_as_clang(rllvm_bin, tmp_path, "crowded", text, level)


@LEVELS
def test_a_header_that_branches_on_another_condition(rllvm_bin, tmp_path, level):
    """The compare just before the header's branch is a later block's."""
    text = HEAD + PRINTF + """
@seen = global i64 0
define i64 @f(i64 %n, i1 %go) noinline {
entry:
  br label %head
head:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %c = phi i1 [ %go, %entry ], [ %c1, %body ]
  %in = icmp slt i64 %i, %n
  br i1 %c, label %body, label %out
body:
  store volatile i64 %i, ptr @seen
  %i1 = add i64 %i, 1
  %c1 = icmp ne i64 %i1, 5
  br label %head
out:
  br i1 %in, label %low, label %high
low:
  ret i64 %i
high:
  ret i64 -7
}
""" + main_of("@f(i64 3, i1 1)", "@f(i64 9, i1 1)", "@f(i64 9, i1 0)", "@f(i64 0, i1 0)")
    same_as_clang(rllvm_bin, tmp_path, "other", text, level)


@pytest.mark.parametrize("level", ["-O0", "-O1", "-O2"])
@pytest.mark.parametrize("pred", ["sgt", "sge", "slt", "sle"])
def test_a_masked_i32_is_not_negative_once_widened(rllvm_bin, tmp_path, pred, level):
    text = HEAD + PRINTF + f"""
define i64 @f(i32 %x) noinline {{
entry:
  %m = or i32 %x, 3
  %w = zext i32 %m to i64
  %z = icmp {pred} i64 %w, 0
  br i1 %z, label %yes, label %no
yes:
  ret i64 %w
no:
  ret i64 -1
}}
""" + main_of("@f(i32 -9)", "@f(i32 9)")
    same_as_clang(rllvm_bin, tmp_path, pred, text, level)


@pytest.mark.parametrize("level", ["-O0", "-O1", "-O2"])
@pytest.mark.parametrize("back_when", ["true", "false"])
@pytest.mark.parametrize("exits", ["next", "later"])
def test_a_loop_left_from_its_head_or_its_body_takes_that_exits_value(rllvm_bin, tmp_path, exits, back_when, level):
    """The jump back is one arm of a branch, and the code after it is the
    other arm's: an exit from the head must not run into that."""
    arms = "label %head, label %out" if back_when == "true" else "label %out, label %head"
    pred = "ne" if back_when == "true" else "eq"
    between = "" if exits == "next" else """
apart:
  store volatile i64 1, ptr @seen
  br label %out
"""
    first = "label %head" if exits == "next" else "label %pick"
    pick = "" if exits == "next" else """
pick:
  %far = icmp eq i64 %n, 99
  br i1 %far, label %apart, label %head
"""
    phi = "" if exits == "next" else ", [ 7, %apart ]"
    start = "%entry" if exits == "next" else "%pick"
    text = HEAD + PRINTF + f"""
@seen = global i64 0
define i64 @f(i64 %n, i64 %k) noinline {{
entry:
  br {first}
{pick}
head:
  %i = phi i64 [ 0, {start} ], [ %i1, %body ]
  %in = icmp slt i64 %i, %n
  br i1 %in, label %body, label %out
body:
  store volatile i64 %i, ptr @seen
  %i1 = add i64 %i, 1
  %more = icmp {pred} i64 %i, %k
  br i1 %more, {arms}
{between}
out:
  %found = phi i64 [ 0, %head ], [ 1, %body ]{phi}
  %twice = mul i64 %found, 10
  %last = load volatile i64, ptr @seen
  %r = add i64 %twice, %last
  ret i64 %r
}}
""" + main_of("@f(i64 4, i64 9)", "@f(i64 4, i64 2)", "@f(i64 0, i64 0)", "@f(i64 1, i64 0)", "@f(i64 99, i64 3)")
    same_as_clang(rllvm_bin, tmp_path, "either", text, level)


@LEVELS
def test_a_switch_arm_that_jumps_back_leaves_by_the_heads_exit(rllvm_bin, tmp_path, level):
    text = HEAD + PRINTF + """
@seen = global i64 0
define i64 @f(i64 %n, i64 %k) noinline {
entry:
  br label %head
head:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ], [ %i1, %body ]
  %in = icmp slt i64 %i, %n
  br i1 %in, label %body, label %out
body:
  store volatile i64 %i, ptr @seen
  %i1 = add i64 %i, 1
  %left = sub i64 %k, %i
  switch i64 %left, label %out [ i64 5, label %head i64 4, label %head ]
out:
  %found = phi i64 [ 0, %head ], [ 1, %body ]
  %twice = mul i64 %found, 10
  %last = load volatile i64, ptr @seen
  %r = add i64 %twice, %last
  ret i64 %r
}
""" + main_of("@f(i64 1, i64 5)", "@f(i64 2, i64 5)", "@f(i64 9, i64 5)", "@f(i64 0, i64 5)", "@f(i64 9, i64 8)")
    same_as_clang(rllvm_bin, tmp_path, "switch", text, level)
