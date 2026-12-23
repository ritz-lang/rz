"""opt_thread: an edge that already knows which way a block branches skips it.

ritz's `and` and `or` meet in a phi of a constant and a compare, and an `if`
branches on that phi. Each witness runs against clang; the IR checks look
for the phi the pass removes.
"""

from __future__ import annotations

from test_opt_local import text_of
from test_regs import HEAD, PRINTF, same_as_clang


def main_of(*args: str) -> str:
    lines = []
    for n, given in enumerate(args):
        lines.append(f"  %r{n} = call i64 @work({given})")
        lines.append(f"  %q{n} = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r{n})")
    return "define i32 @main() {\nentry:\n" + "\n".join(lines) + "\n  ret i32 0\n}\n"


PAIRS = main_of("i64 0, i64 0", "i64 0, i64 5", "i64 9, i64 0", "i64 9, i64 5")

EITHER = """
define i64 @work(i64 %a, i64 %b) noinline {
entry:
  %x = icmp eq i64 %a, 0
  br i1 %x, label %join, label %rhs
rhs:
  %y = icmp eq i64 %b, 0
  br label %join
join:
  %c = phi i1 [ true, %entry ], [ %y, %rhs ]
  br i1 %c, label %yes, label %no
yes:
  ret i64 1
no:
  %d = udiv i64 %a, %b
  ret i64 %d
}
"""


def test_or_goes_straight_to_the_branch_target(rllvm_bin, rllvm_ir_bin, tmp_path):
    same_as_clang(rllvm_bin, tmp_path, "either", HEAD + PRINTF + EITHER + PAIRS)
    work = text_of(rllvm_ir_bin, tmp_path / "either.ll", "-O2", "work")
    assert "phi" not in work, work


def test_the_target_gets_the_value_that_edge_brought(rllvm_bin, rllvm_ir_bin, tmp_path):
    """`%v` is picked beside the condition and read by the target's own phi:
    the edge that skips `%join` brings 70, not `%join`'s phi."""
    text = HEAD + PRINTF + """
@seen = global i64 0
define i64 @work(i64 %a, i64 %b) noinline {
entry:
  %x = icmp eq i64 %a, 0
  br i1 %x, label %first, label %rhs
first:
  store volatile i64 1, ptr @seen
  %p = add i64 %b, 70
  br label %join
rhs:
  store volatile i64 2, ptr @seen
  %y = icmp eq i64 %b, 0
  %q = mul i64 %a, 3
  br label %join
join:
  %c = phi i1 [ false, %first ], [ %y, %rhs ]
  %v = phi i64 [ %p, %first ], [ %q, %rhs ]
  br i1 %c, label %yes, label %no
yes:
  %t = add i64 %a, 1000
  br label %no
no:
  %r = phi i64 [ %t, %yes ], [ %v, %join ]
  %s = phi i64 [ 1, %yes ], [ %a, %join ]
  %u = mul i64 %r, 100
  %w = add i64 %u, %s
  ret i64 %w
}
""" + PAIRS
    same_as_clang(rllvm_bin, tmp_path, "brought", text)
    work = text_of(rllvm_ir_bin, tmp_path / "brought.ll", "-O2", "work")
    assert "phi i1" not in work, work


def test_a_value_read_past_the_branch_keeps_its_phi(rllvm_bin, tmp_path):
    """`%v` is read in the target, which `%join` no longer dominates once an
    edge skips it."""
    text = HEAD + PRINTF + """
@seen = global i64 0
define i64 @work(i64 %a, i64 %b) noinline {
entry:
  %x = icmp eq i64 %a, 0
  br i1 %x, label %first, label %rhs
first:
  store volatile i64 1, ptr @seen
  %p = add i64 %b, 70
  br label %join
rhs:
  store volatile i64 2, ptr @seen
  %y = icmp eq i64 %b, 0
  %q = mul i64 %a, 3
  br label %join
join:
  %c = phi i1 [ true, %first ], [ %y, %rhs ]
  %v = phi i64 [ %p, %first ], [ %q, %rhs ]
  br i1 %c, label %yes, label %no
yes:
  %t = mul i64 %v, 2
  ret i64 %t
no:
  ret i64 %v
}
""" + PAIRS
    same_as_clang(rllvm_bin, tmp_path, "past", text)


def test_an_edge_beside_one_to_the_same_target_stays(rllvm_bin, tmp_path):
    """`%entry` reaches `%out` itself, bringing 5; by way of `%join` it
    brings 6. One phi cannot tell two edges from one block apart."""
    text = HEAD + PRINTF + """
define i64 @work(i64 %a, i64 %b) noinline {
entry:
  %x = icmp eq i64 %a, 0
  br i1 %x, label %join, label %rhs
rhs:
  %y = icmp eq i64 %b, 0
  br i1 %y, label %join, label %out
join:
  %c = phi i1 [ %x, %entry ], [ true, %rhs ]
  br i1 %c, label %out, label %no
out:
  %r = phi i64 [ 5, %rhs ], [ 6, %join ]
  ret i64 %r
no:
  ret i64 7
}
""" + PAIRS
    same_as_clang(rllvm_bin, tmp_path, "beside", text)


def test_a_loop_entered_on_a_constant_starts_in_its_body(rllvm_bin, tmp_path):
    """The first trip's test is decided; the later ones are not."""
    text = HEAD + PRINTF + """
define i64 @work(i64 %a, i64 %b) noinline {
entry:
  br label %head
head:
  %go = phi i1 [ true, %entry ], [ %more, %body ]
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %t = phi i64 [ %b, %entry ], [ %t1, %body ]
  br i1 %go, label %body, label %done
body:
  %k = phi i64 [ %i, %head ]
  %s = phi i64 [ %t, %head ]
  %t1 = add i64 %s, %k
  %i1 = add i64 %k, 1
  %more = icmp slt i64 %i1, %a
  br label %head
done:
  %out = phi i64 [ %t, %head ]
  ret i64 %out
}
""" + PAIRS
    same_as_clang(rllvm_bin, tmp_path, "loop", text)
