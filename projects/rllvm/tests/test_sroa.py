"""opt_sroa: a private struct is its fields.

ritz1 keeps every struct parameter and local in an alloca and reads fields
through getelementptr. Each witness links rllvm's object and clang's and
compares what they print; the code checks look for the frame accesses the
split removes.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from test_opt import compile_obj, objdump
from test_opt_local import text_of
from test_regs import HEAD, PRINTF, frame_operands, same_as_clang

TYPES = HEAD + PRINTF + """
%View = type { ptr, i64 }
%Span = type { %View, i64 }
%Mixed = type { i8, i32, double, i1 }
%Pair = type { i64, i64 }
%Half = type { i32, i32 }
"""


def main_of(*calls: str) -> str:
    lines = []
    for n, call in enumerate(calls):
        lines.append(f"  %r{n} = {call}")
        lines.append(f"  %q{n} = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r{n})")
    return "define i32 @main() {\nentry:\n" + "\n".join(lines) + "\n  ret i32 0\n}\n"


def test_a_struct_read_in_a_loop_leaves_the_frame(rllvm_bin, tmp_path):
    """StrView_eq as ritz1 writes it: both parameters are stored whole to an
    alloca ahead of the loop and each trip reads their fields."""
    text = TYPES + """
@a = private constant [6 x i8] c"abcdef"
@b = private constant [6 x i8] c"abcdxf"
define i64 @work(%View %s.arg, %View %t.arg) noinline {
entry:
  %s = alloca %View
  %t = alloca %View
  %i = alloca i64
  store %View %s.arg, ptr %s
  store %View %t.arg, ptr %t
  store i64 0, ptr %i
  br label %head
head:
  %i0 = load i64, ptr %i
  %np = getelementptr %View, ptr %s, i32 0, i32 1
  %n = load i64, ptr %np
  %more = icmp slt i64 %i0, %n
  br i1 %more, label %body, label %same
body:
  %ap = getelementptr %View, ptr %s, i32 0, i32 0
  %a = load ptr, ptr %ap
  %bp = getelementptr %View, ptr %t, i32 0, i32 0
  %b = load ptr, ptr %bp
  %i1 = load i64, ptr %i
  %ae = getelementptr i8, ptr %a, i64 %i1
  %be = getelementptr i8, ptr %b, i64 %i1
  %x = load i8, ptr %ae
  %y = load i8, ptr %be
  %ne = icmp ne i8 %x, %y
  br i1 %ne, label %diff, label %next
next:
  %i2 = add i64 %i1, 1
  store i64 %i2, ptr %i
  br label %head
diff:
  ret i64 %i1
same:
  ret i64 -1
}
""" + main_of(
        "call i64 @work(%View { ptr @a, i64 6 }, %View { ptr @b, i64 6 })",
        "call i64 @work(%View { ptr @a, i64 4 }, %View { ptr @b, i64 4 })")
    work = objdump(same_as_clang(rllvm_bin, tmp_path, "views", text), "work")
    assert frame_operands(work) == [], work


def test_a_struct_written_on_two_paths_and_nested_is_its_fields(rllvm_bin, tmp_path):
    """Whole stores of a constant and of a call's result, a field store on
    one path only, a nested struct read by path and whole, and a join."""
    text = TYPES + """
@a = private constant [6 x i8] c"abcdef"
define %View @pick(i64 %n) noinline {
entry:
  %p = getelementptr i8, ptr @a, i64 %n
  %v0 = insertvalue %View undef, ptr %p, 0
  %v1 = insertvalue %View %v0, i64 %n, 1
  ret %View %v1
}
define i64 @work(i64 %n) noinline {
entry:
  %s = alloca %Span
  %v = alloca %View
  store %Span zeroinitializer, ptr %s
  store %View { ptr @a, i64 3 }, ptr %v
  %big = icmp sgt i64 %n, 2
  br i1 %big, label %call, label %keep
call:
  %r = call %View @pick(i64 %n)
  store %View %r, ptr %v
  %k = getelementptr %Span, ptr %s, i32 0, i32 1
  store i64 100, ptr %k
  br label %join
keep:
  %lp = getelementptr %View, ptr %v, i32 0, i32 1
  store i64 7, ptr %lp
  br label %join
join:
  %w = load %View, ptr %v
  %inner = getelementptr %Span, ptr %s, i32 0, i32 0
  store %View %w, ptr %inner
  %whole = load %Span, ptr %s
  %len = extractvalue %Span %whole, 0, 1
  %tag = extractvalue %Span %whole, 1
  %deep = getelementptr %Span, ptr %s, i32 0, i32 0, i32 0
  %p = load ptr, ptr %deep
  %c = load i8, ptr %p
  %c1 = zext i8 %c to i64
  %x = mul i64 %len, 1000
  %y = add i64 %x, %tag
  %z = add i64 %y, %c1
  ret i64 %z
}
""" + main_of("call i64 @work(i64 1)", "call i64 @work(i64 4)")
    work = objdump(same_as_clang(rllvm_bin, tmp_path, "paths", text), "work")
    assert "alloca" not in work
    assert len(frame_operands(work)) <= 6, work


def test_a_struct_whose_address_escapes_stays_in_memory(rllvm_bin, tmp_path):
    """A callee that takes the address of the struct, or of one field, may
    reach the others through it; so may an index not known, and an access
    wider than the field it starts at."""
    text = TYPES + """
define void @bump(ptr %p) noinline {
entry:
  %q = getelementptr i64, ptr %p, i64 1
  %v = load i64, ptr %q
  %w = add i64 %v, 40
  store i64 %w, ptr %q
  ret void
}
define i64 @field(i64 %n) noinline {
entry:
  %t = alloca %Pair
  %a = getelementptr %Pair, ptr %t, i32 0, i32 0
  %b = getelementptr %Pair, ptr %t, i32 0, i32 1
  store i64 %n, ptr %a
  store i64 2, ptr %b
  call void @bump(ptr %a)
  %r = load i64, ptr %b
  ret i64 %r
}
define i64 @kept(i64 %n) noinline {
entry:
  %t = alloca %Pair
  %hold = alloca ptr
  store %Pair { i64 5, i64 6 }, ptr %t
  store ptr %t, ptr %hold
  %p = load ptr, ptr %hold
  call void @bump(ptr %p)
  %b = getelementptr %Pair, ptr %t, i32 0, i32 1
  %r = load i64, ptr %b
  ret i64 %r
}
define i64 @wide(i32 %x, i32 %y) noinline {
entry:
  %t = alloca %Half
  %a = getelementptr %Half, ptr %t, i32 0, i32 0
  %b = getelementptr %Half, ptr %t, i32 0, i32 1
  store i32 %x, ptr %a
  store i32 %y, ptr %b
  %r = load i64, ptr %a
  ret i64 %r
}
define i64 @indexed(i64 %i) noinline {
entry:
  %t = alloca %Pair
  %a = getelementptr %Pair, ptr %t, i32 0, i32 0
  %b = getelementptr %Pair, ptr %t, i32 0, i32 1
  store i64 11, ptr %a
  store i64 22, ptr %b
  %e = getelementptr i64, ptr %a, i64 %i
  %r = load i64, ptr %e
  ret i64 %r
}
""" + main_of("call i64 @field(i64 1)", "call i64 @kept(i64 1)",
              "call i64 @wide(i32 3, i32 4)", "call i64 @indexed(i64 1)")
    same_as_clang(rllvm_bin, tmp_path, "escape", text)


@pytest.mark.parametrize("ours", ["caller", "callee"])
def test_a_split_parameter_arrives_as_clang_passes_it(rllvm_bin, tmp_path, ours):
    """A struct parameter's fields take the registers and stack slots they
    took as one struct: rllvm's half of the program against clang's, both
    ways round, with floats, an i1 and arguments past the sixth register."""
    sig = "%View {a}, %Mixed {b}, i64 {c}, %Span {d}, %Mixed {e}"
    callee = TYPES + "define i64 @work(" + sig.format(a="%a", b="%b", c="%c", d="%d", e="%e") + """) noinline {
entry:
  %am = alloca %View
  %dm = alloca %Span
  %em = alloca %Mixed
  store %View %a, ptr %am
  store %Span %d, ptr %dm
  store %Mixed %e, ptr %em
  %anp = getelementptr %View, ptr %am, i32 0, i32 1
  %an = load i64, ptr %anp
  %b0 = extractvalue %Mixed %b, 0
  %b1 = extractvalue %Mixed %b, 1
  %b2 = extractvalue %Mixed %b, 2
  %b3 = extractvalue %Mixed %b, 3
  %dnp = getelementptr %Span, ptr %dm, i32 0, i32 0, i32 1
  %dn = load i64, ptr %dnp
  %dkp = getelementptr %Span, ptr %dm, i32 0, i32 1
  %dk = load i64, ptr %dkp
  %e1p = getelementptr %Mixed, ptr %em, i32 0, i32 1
  %e1 = load i32, ptr %e1p
  %e2p = getelementptr %Mixed, ptr %em, i32 0, i32 2
  %e2 = load double, ptr %e2p
  %e3p = getelementptr %Mixed, ptr %em, i32 0, i32 3
  %e3 = load i1, ptr %e3p
  %z0 = zext i8 %b0 to i64
  %z1 = sext i32 %b1 to i64
  %f = fadd double %b2, %e2
  %z2 = fptosi double %f to i64
  %z3 = zext i1 %b3 to i64
  %z4 = sext i32 %e1 to i64
  %z5 = zext i1 %e3 to i64
  %h0 = mul i64 %an, 31
  %h1 = add i64 %h0, %z0
  %h2 = mul i64 %h1, 31
  %h3 = add i64 %h2, %z1
  %h4 = mul i64 %h3, 31
  %h5 = add i64 %h4, %z2
  %h6 = mul i64 %h5, 31
  %h7 = add i64 %h6, %z3
  %h8 = mul i64 %h7, 31
  %h9 = add i64 %h8, %c
  %ha = mul i64 %h9, 31
  %hb = add i64 %ha, %dn
  %hc = mul i64 %hb, 31
  %hd = add i64 %hc, %dk
  %he = mul i64 %hd, 31
  %hf = add i64 %he, %z4
  %hg = mul i64 %hf, 31
  %hh = add i64 %hg, %z5
  ret i64 %hh
}
"""
    args = sig.format(a="{ ptr null, i64 5 }", b="{ i8 -3, i32 -7, double 2.5, i1 true }", c="17",
                      d="{ %View { ptr null, i64 19 }, i64 23 }", e="{ i8 1, i32 -9, double 4.0, i1 true }")
    caller = TYPES + "declare i64 @work(%View, %Mixed, i64, %Span, %Mixed)\n" + main_of(f"call i64 @work({args})")
    outs = []
    for half in (ours, None):
        objs = []
        for name, text in (("caller", caller), ("callee", callee)):
            tool = rllvm_bin if name == half else "clang"
            src = tmp_path / f"{name}.ll"
            src.write_text(text)
            objs.append(compile_obj(tool, src, tmp_path / f"{name}-{half}.o", ["-c", "-O2"]))
        exe = tmp_path / f"exe-{half}"
        subprocess.run(["clang", *map(str, objs), "-o", str(exe)], check=True)
        done = subprocess.run([str(exe)], capture_output=True, timeout=10)
        outs.append((done.returncode, done.stdout))
    assert outs[0] == outs[1]


def test_an_access_wider_than_its_field_or_of_another_type_keeps_the_struct(rllvm_bin, tmp_path):
    """A store of eight bytes at the first of two i32 fields writes both, and
    the whole struct read as an i64 is not its fields."""
    text = TYPES + """
define i64 @over(i64 %x) noinline {
entry:
  %t = alloca %Half
  %a = getelementptr %Half, ptr %t, i32 0, i32 0
  %b = getelementptr %Half, ptr %t, i32 0, i32 1
  store i32 1, ptr %b
  store i64 %x, ptr %a
  %r = load i32, ptr %b
  %z = zext i32 %r to i64
  ret i64 %z
}
define i64 @pun(i32 %x, i32 %y) noinline {
entry:
  %t = alloca %Half
  %a = getelementptr %Half, ptr %t, i32 0, i32 0
  %b = getelementptr %Half, ptr %t, i32 0, i32 1
  store i32 %x, ptr %a
  store i32 %y, ptr %b
  %r = load i64, ptr %t
  ret i64 %r
}
""" + main_of("call i64 @over(i64 30064771073)", "call i64 @pun(i32 3, i32 4)")
    same_as_clang(rllvm_bin, tmp_path, "wider", text)


def test_a_volatile_copy_and_a_struct_with_an_array_stay_whole(rllvm_ir_bin, tmp_path):
    """A volatile access happens as written; an array field would turn one
    block copy into several."""
    text = HEAD + """
%Pair = type { i64, i64 }
%Block = type { i64, [4 x i64] }
define i64 @seen(%Pair %v) {
entry:
  %t = alloca %Pair
  store volatile %Pair %v, ptr %t
  %b = getelementptr %Pair, ptr %t, i32 0, i32 1
  %r = load i64, ptr %b
  ret i64 %r
}
define void @copy(ptr %from, ptr %to) {
entry:
  %t = alloca %Block
  %v = load %Block, ptr %from
  store %Block %v, ptr %t
  %n = getelementptr %Block, ptr %t, i32 0, i32 0
  store i64 7, ptr %n
  %w = load %Block, ptr %t
  store %Block %w, ptr %to
  ret void
}
"""
    src = tmp_path / "whole.ll"
    src.write_text(text)
    seen = text_of(rllvm_ir_bin, src, "-O2", "seen")
    assert "store volatile %Pair" in seen, seen
    copy = text_of(rllvm_ir_bin, src, "-O2", "copy")
    assert "[4 x i64]" not in copy, copy


def test_a_struct_field_of_a_chain_can_be_read_whole(rllvm_bin, tmp_path):
    """At -O0 nothing folds the extracts: a field that is a struct itself is
    read out of the chain whole, by one index, and through by two."""
    text = TYPES + """
@a = private constant [6 x i8] c"abcdef"
define i64 @work(ptr %p, i64 %n, i64 %k) noinline {
entry:
  %v0 = insertvalue %View undef, ptr %p, 0
  %v1 = insertvalue %View %v0, i64 %n, 1
  %s0 = insertvalue %Span undef, %View %v1, 0
  %s1 = insertvalue %Span %s0, i64 %k, 1
  %whole = extractvalue %Span %s1, 0
  %x = extractvalue %View %whole, 1
  %y = extractvalue %Span %s1, 0, 1
  %z = extractvalue %Span %s1, 1
  %q = mul i64 %x, 100
  %r = add i64 %q, %y
  %t = mul i64 %r, 100
  %u = add i64 %t, %z
  ret i64 %u
}
""" + main_of("call i64 @work(ptr @a, i64 6, i64 9)")
    same_as_clang(rllvm_bin, tmp_path, "whole", text, "-O0")


@pytest.mark.parametrize("level", ["-O0", "-O2"])
@pytest.mark.parametrize("uses_first", [False, True])
@pytest.mark.parametrize("links", [10, 70, 200])
def test_a_long_chain_of_fields_keeps_its_first_value(rllvm_bin, tmp_path, links, uses_first, level):
    """Each link puts the last one's field into a new struct and reads it
    back, so they are all one value. It is read again after enough other
    values to want its register, in a block laid out after the chain or
    ahead of it."""
    chain = "\n".join(
        f"  %v{n} = insertvalue %Pair undef, i64 %e{n - 1}, 0\n  %e{n} = extractvalue %Pair %v{n}, 0"
        for n in range(1, links))
    other = "\n".join(f"  %t{n} = mul i64 %y, {n + 3}" for n in range(12))
    total = "\n".join(f"  %s{n + 1} = add i64 %s{n}, %t{n}" for n in range(12))
    make = f"make:\n  %e0 = add i64 %x, 1\n{chain}\n  br label %use\n"
    use = f"""use:
{other}
  %s0 = mul i64 %e{links - 1}, 1000
{total}
  %again = mul i64 %e{links - 1}, 1000000
  %r = add i64 %s12, %again
  ret i64 %r
"""
    text = HEAD + PRINTF + "%Pair = type { i64, i64 }\n" + (
        "define i64 @work(i64 %x, i64 %y) noinline {\nentry:\n  br label %make\n"
        + (use + make if uses_first else make + use) + "}\n"
    ) + main_of("call i64 @work(i64 4, i64 1)")
    same_as_clang(rllvm_bin, tmp_path, "chain", text, level)


@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_a_long_chain_of_inserts_keeps_a_field_set_first(rllvm_bin, tmp_path, level):
    """Two hundred writes of one field over a struct whose other field was
    set ahead of them all."""
    chain = "\n".join(f"  %v{n} = insertvalue %Pair %v{n - 1}, i64 {n}, 1" for n in range(1, 200))
    text = HEAD + PRINTF + "%Pair = type { i64, i64 }\n" + f"""
define i64 @work(i64 %x) noinline {{
entry:
  %v0 = insertvalue %Pair undef, i64 %x, 0
{chain}
  %a = extractvalue %Pair %v199, 0
  %b = extractvalue %Pair %v199, 1
  %c = mul i64 %a, 1000
  %r = add i64 %c, %b
  ret i64 %r
}}
""" + main_of("call i64 @work(i64 7)")
    same_as_clang(rllvm_bin, tmp_path, "inserts", text, level)


@pytest.mark.parametrize("links", [1, 2, 3])
@pytest.mark.parametrize("level", ["-O0", "-O2"])
def test_a_chain_of_fields_that_feeds_itself_compiles(rllvm_bin, tmp_path, links, level):
    """A block nothing reaches may define a chain in terms of its own end."""
    chain = "\n".join(
        f"  %v{n} = insertvalue %Pair undef, i64 %e{(n - 1) % links}, 0\n  %e{n} = extractvalue %Pair %v{n}, 0"
        for n in range(links))
    text = HEAD + PRINTF + "%Pair = type { i64, i64 }\n" + f"""
define i64 @work(i64 %x) noinline {{
entry:
  ret i64 %x
dead:
{chain}
  %z = add i64 %e0, 1
  br label %dead
}}
""" + main_of("call i64 @work(i64 7)")
    same_as_clang(rllvm_bin, tmp_path, "cycle", text, level)


def test_a_compare_read_by_an_earlier_block_keeps_its_operands(rllvm_bin, tmp_path):
    """`%use` is laid out ahead of `%make`, whose compare it branches on."""
    other = "\n".join(f"  %t{n} = mul i64 %y, {n + 3}" for n in range(12))
    total = "\n".join(f"  %s{n + 1} = add i64 %s{n}, %t{n}" for n in range(12))
    text = HEAD + PRINTF + f"""
define i64 @work(i64 %x, i64 %y) noinline {{
entry:
  br label %make
use:
{other}
  %s0 = add i64 %y, 1
{total}
  br i1 %c, label %yes, label %no
yes:
  ret i64 %s12
no:
  ret i64 0
make:
  %a = mul i64 %x, 7
  %b = mul i64 %y, 5
  %c = icmp ugt i64 %a, %b
  br label %use
}}
""" + main_of("call i64 @work(i64 4, i64 1)", "call i64 @work(i64 0, i64 1)")
    same_as_clang(rllvm_bin, tmp_path, "compare", text, "-O0")
