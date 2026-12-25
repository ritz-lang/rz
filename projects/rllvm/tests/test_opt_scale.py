"""-O2 on one large function or module stays near linear.

Each module is shaped like ritz0's output for one big monomorphized
function: many private aggregates, many blocks, many internal functions, many
named types. A pass that rescans the function per instruction or per block, or
the module per function or per type, takes minutes on these; the build gives an
object compile 300 seconds. Each case must compile inside BUDGET_S and print
what the program computes.
"""

from __future__ import annotations

import subprocess
import time

import pytest

from test_opt import HEAD, PRINTF, printed, run_linked

BUDGET_S = 30
TYPE_USERS = 40


def main_printing(fn: str) -> str:
    return (f"define i32 @main() {{\nentry:\n  %r = call i64 @{fn}(i64 3)\n"
            "  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)\n  ret i32 0\n}\n")


def many_aggregates(n: int) -> str:
    """n private {i64, i64} allocas, each stored, field-stored and loaded back."""
    lines = ["%Pair = type { i64, i64 }", "define i64 @many(i64 %a) noinline {", "entry:"]
    acc = "%a"
    for i in range(n):
        lines += [f"  %s{i} = alloca %Pair",
                  f"  store %Pair zeroinitializer, ptr %s{i}",
                  f"  %f{i} = getelementptr %Pair, ptr %s{i}, i32 0, i32 1",
                  f"  store i64 {acc}, ptr %f{i}",
                  f"  %p{i} = load %Pair, ptr %s{i}",
                  f"  %x{i} = extractvalue %Pair %p{i}, 1",
                  f"  %y{i} = add i64 %x{i}, 1"]
        acc = f"%y{i}"
    lines += [f"  ret i64 {acc}", "}"]
    return "\n".join(lines) + "\n" + main_printing("many")


def many_blocks(n: int) -> str:
    """A four-trip loop whose body is a chain of n compare-and-branch blocks."""
    lines = ["define i64 @many(i64 %a) noinline {", "entry:", "  br label %head", "head:",
             "  %i = phi i64 [ 0, %entry ], [ %i1, %latch ]",
             "  %acc = phi i64 [ 0, %entry ], [ %acc1, %latch ]",
             "  br label %b0"]
    for k in range(n):
        nxt = f"b{k + 1}" if k + 1 < n else "latch"
        lines += [f"b{k}:", f"  %c{k} = icmp eq i64 %i, {k + 1000000}",
                  f"  br i1 %c{k}, label %latch, label %{nxt}"]
    lines += ["latch:", "  %inv = mul i64 %a, %a", "  %acc1 = add i64 %acc, %inv",
              "  %i1 = add i64 %i, 1", "  %done = icmp eq i64 %i1, 4",
              "  br i1 %done, label %exit, label %head", "exit:", "  ret i64 %acc1", "}"]
    return "\n".join(lines) + "\n" + main_printing("many")


def many_functions(n: int) -> str:
    """A chain of n internal functions main reaches, and a ring of n it does not."""
    parts = []
    for k in range(n):
        if k + 1 < n:
            body = f"  %r = call i64 @f{k + 1}(i64 %x)\n  %s = add i64 %r, 1\n  ret i64 %s"
        else:
            body = "  ret i64 %x"
        parts.append(f"define internal i64 @f{k}(i64 %x) noinline {{\nentry:\n{body}\n}}")
        parts.append(f"define internal i64 @u{k}(i64 %x) noinline {{\nentry:\n"
                     f"  %r = call i64 @u{(k + 1) % n}(i64 %x)\n  ret i64 %r\n}}")
    parts.append("define i64 @many(i64 %a) noinline {\nentry:\n"
                 "  %r = call i64 @f0(i64 %a)\n  ret i64 %r\n}")
    return "\n".join(parts) + "\n" + main_printing("many")


def many_types(n: int) -> str:
    """n named structs; TYPE_USERS functions each step through a field of the last 1000."""
    lines = [f"%T{i} = type {{ i64, i64 }}" for i in range(n)]
    for k in range(TYPE_USERS):
        lines += [f"define void @use{k}(ptr %p) noinline {{", "entry:"]
        for i in range(n - 1000, n):
            lines += [f"  %f{i} = getelementptr %T{i}, ptr %p, i32 0, i32 1",
                      f"  store i64 {k}, ptr %f{i}"]
        lines += ["  ret void", "}"]
    lines += ["define i64 @many(i64 %a) noinline {", "entry:", "  %s = alloca %T0",
              f"  call void @use{TYPE_USERS - 1}(ptr %s)",
              "  %f = getelementptr %T0, ptr %s, i32 0, i32 1", "  %v = load i64, ptr %f",
              "  %r = add i64 %v, %a", "  ret i64 %r", "}"]
    return "\n".join(lines) + "\n" + main_printing("many")


CASES = [
    pytest.param(many_aggregates, 800, 3 + 800, id="aggregates"),
    pytest.param(many_blocks, 1000, 4 * 9, id="blocks"),
    pytest.param(many_functions, 6000, 3 + 5999, id="functions"),
    pytest.param(many_types, 200000, 3 + TYPE_USERS - 1, id="types"),
]


@pytest.mark.parametrize("make,n,want", CASES)
def test_o2_compiles_a_large_input_in_budget(rllvm_bin, tmp_path, make, n, want):
    src = tmp_path / "big.ll"
    src.write_text(HEAD + PRINTF + make(n))
    obj = tmp_path / "big.o"
    began = time.monotonic()
    try:
        compiled = subprocess.run([rllvm_bin, "-c", "-O2", str(src), "-o", str(obj)],
                                  capture_output=True, text=True, timeout=BUDGET_S)
    except subprocess.TimeoutExpired:
        pytest.fail(f"rllvm -O2 took over {BUDGET_S}s")
    took = time.monotonic() - began
    assert compiled.returncode == 0, compiled.stderr
    assert took < BUDGET_S, took
    status, stdout = run_linked(obj, tmp_path / "big")
    assert (status, stdout) == (0, printed(want))
