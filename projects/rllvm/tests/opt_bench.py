#!/usr/bin/env python3
"""Before/after bench for rllvm's optimizing pipeline.

Ten counted affine loops. Each is written so one pass has to fire before the
loop matches the strided form: a dead edge, a dead multiply, a redundant
multiply, a loop-invariant multiply, a single-block call, a call whose
argument check can stop the program, a table read by a counted index, a test
at the top of the loop, or every local in an alloca, as ritz0 writes it.
`work` is `noinline`, so the loop timed is the one those passes left and not a
copy in `main`. The script discards one warmup, times each program five times,
and prints the geometric mean of the medians for rllvm -O0, rllvm -O2 and
clang -O2.

    python3 tests/opt_bench.py [out.txt]
"""

from __future__ import annotations

import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RLLVM = Path(__file__).resolve().parent.parent / "build" / "debug" / "rllvm"
N_BENCH = 100_000_000
N_CHECK = 40
SAMPLES = 5

HEAD = 'target triple = "x86_64-unknown-linux-gnu"\n'


def oracle(a: int, b: int, n: int, x0: int) -> int:
    """The do-while `x = a*x+b` counted with a signed `< n` test."""
    mask = (1 << 64) - 1
    x = x0 & mask
    i = 0
    while True:
        x = (a * x + b) & mask
        i += 1
        if not (i < n):
            return x


def _loop(prefix: str, update: str, induc: str) -> str:
    return f"""define i64 @work(i64 %a, i64 %b, i64 %n, i64 %x0) noinline {{
entry:
{prefix}
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
  %x = phi i64 [ %x0, %entry ], [ %x1, %loop ]
{update}
  %i1 = {induc}
  %c = icmp slt i64 %i1, %n
  br i1 %c, label %loop, label %exit
exit:
  ret i64 %x1
}}
"""


# The programs whose loop -O2 leaves a check, a table read or a test at the top
# in, so it is not the strided form.
STEPPED = {"checked", "table", "while"}


def programs() -> list[tuple[str, int, int]]:
    """(name, x0, coefficient scale). scale 3 means the step multiplies by a*3."""
    step = _loop(
        "  br label %loop",
        "  %p = mul i64 %x, %a\n  %x1 = add i64 %p, %b",
        "add i64 %i, 1",
    )
    dead = _loop(
        "  %c0 = icmp eq i64 %a, %a\n  br i1 %c0, label %loop, label %dead\ndead:\n  ret i64 1",
        "  %p = mul i64 %x, %a\n  %x1 = add i64 %p, %b",
        "add i64 %i, 1",
    )
    dce = _loop(
        "  br label %loop",
        "  %p = mul i64 %x, %a\n  %junk = mul i64 %x, %x\n  %x1 = add i64 %p, %b",
        "add i64 %i, 1",
    )
    cse = _loop(
        "  br label %loop",
        "  %p = mul i64 %x, %a\n  %q = mul i64 %x, %a\n  %x1 = add i64 %p, %b\n"
        "  %d = sub i64 %q, %p\n  %z = add i64 %d, 1",
        "add i64 %i, %z",
    )
    licm = _loop(
        "  br label %loop",
        "  %k = mul i64 %a, 3\n  %p = mul i64 %x, %k\n  %x1 = add i64 %p, %b",
        "add i64 %i, 1",
    )
    helper = """define internal i64 @step(i64 %x, i64 %a, i64 %b) {
entry:
  %p = mul i64 %x, %a
  %s = add i64 %p, %b
  ret i64 %s
}
"""
    inline = helper + _loop(
        "  br label %loop",
        "  %x1 = call i64 @step(i64 %x, i64 %a, i64 %b)",
        "add i64 %i, 1",
    )
    # A ritz `>>` or `[]`: the operation behind a check that ends the program.
    trap = """define void @halt(i64 %code) noinline noreturn {
entry:
  call void @llvm.trap()
  unreachable
}
declare void @llvm.trap()
define i64 @step(i64 %x, i64 %a, i64 %b, i64 %i) {
entry:
  %bad = icmp slt i64 %i, 0
  br i1 %bad, label %stop, label %go
stop:
  call void @halt(i64 7)
  unreachable
go:
  %p = mul i64 %x, %a
  %s = add i64 %p, %b
  ret i64 %s
}
"""
    checked = trap + _loop(
        "  br label %loop",
        "  %x1 = call i64 @step(i64 %x, i64 %a, i64 %b, i64 %i)",
        "add i64 %i, 1",
    )
    # Both words of the table are `b`.
    table = _loop(
        "  %tab = alloca [2 x i64]\n  store i64 %b, ptr %tab\n"
        "  %t1 = getelementptr i64, ptr %tab, i64 1\n  store i64 %b, ptr %t1\n  br label %loop",
        "  %p = mul i64 %x, %a\n  %odd = and i64 %i, 1\n"
        "  %at = getelementptr [2 x i64], ptr %tab, i64 0, i64 %odd\n"
        "  %add = load i64, ptr %at\n  %x1 = add i64 %p, %add",
        "add i64 %i, 1",
    )
    # A `while`: the test is at the top, and the body jumps back to it.
    top_test = """define i64 @work(i64 %a, i64 %b, i64 %n, i64 %x0) noinline {
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %body ]
  %x = phi i64 [ %x0, %entry ], [ %x1, %body ]
  %c = icmp slt i64 %i, %n
  br i1 %c, label %body, label %exit
body:
  %p = mul i64 %x, %a
  %x1 = add i64 %p, %b
  %i1 = add i64 %i, 1
  br label %loop
exit:
  ret i64 %x
}
"""
    # ritz0's shape: every local an alloca, reloaded in each block that reads
    # it. Promotion has to turn the slots back into the phis above.
    alloca = """define i64 @work(i64 %a.arg, i64 %b.arg, i64 %n.arg, i64 %x0) noinline {
entry:
  %a = alloca i64
  %b = alloca i64
  %n = alloca i64
  %x = alloca i64
  %i = alloca i64
  store i64 %a.arg, ptr %a
  store i64 %b.arg, ptr %b
  store i64 %n.arg, ptr %n
  store i64 %x0, ptr %x
  store i64 0, ptr %i
  br label %body
body:
  %xv = load i64, ptr %x
  %av = load i64, ptr %a
  %p = mul i64 %xv, %av
  %bv = load i64, ptr %b
  %x1 = add i64 %p, %bv
  store i64 %x1, ptr %x
  br label %incr
incr:
  %iv = load i64, ptr %i
  %i1 = add i64 %iv, 1
  store i64 %i1, ptr %i
  br label %cond
cond:
  %i2 = load i64, ptr %i
  %nv = load i64, ptr %n
  %c = icmp slt i64 %i2, %nv
  br i1 %c, label %body, label %exit
exit:
  %r = load i64, ptr %x
  ret i64 %r
}
"""
    return [
        ("clean", step, 1, 1),
        ("dead", dead, 2, 1),
        ("dce", dce, 7, 1),
        ("cse", cse, 9, 1),
        ("licm", licm, 4, 3),
        ("inline", inline, 11, 1),
        ("checked", checked, 6, 1),
        ("table", table, 8, 1),
        ("while", top_test, 10, 1),
        ("alloca", alloca, 13, 1),
    ]


def module(work: str, x0: int, n: int) -> str:
    return f"""{HEAD}
@ga = global i64 3
@gb = global i64 5
@gn = global i64 {n}
@fmt = private constant [6 x i8] c"%llx\\0A\\00"
declare i32 @printf(ptr, ...)
{work}
define i32 @main() {{
entry:
  %a = load volatile i64, ptr @ga
  %b = load volatile i64, ptr @gb
  %n = load volatile i64, ptr @gn
  %r = call i64 @work(i64 %a, i64 %b, i64 %n, i64 {x0})
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}}
"""


def _run(argv: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=120)


def build(td: Path, name: str, text: str, rllvm: Path) -> dict[str, Path]:
    src = td / f"{name}.ll"
    src.write_text(text)
    out: dict[str, Path] = {}
    specs = (
        ("o0", [str(rllvm), "-c", "-O0", str(src), "-o", str(td / f"{name}-o0.o")]),
        ("o2", [str(rllvm), "-c", "-O2", str(src), "-o", str(td / f"{name}-o2.o")]),
        ("clang", ["clang", "-c", "-O2", str(src), "-o", str(td / f"{name}-c.o")]),
    )
    for label, cmd in specs:
        compiled = _run(cmd)
        if compiled.returncode != 0:
            raise RuntimeError(f"{name} {label}: {compiled.stderr}")
        exe = td / f"{name}-{label}"
        obj = cmd[-1]
        linked = _run(["clang", "-no-pie", obj, "-o", str(exe)])
        if linked.returncode != 0:
            raise RuntimeError(f"{name} link {label}: {linked.stderr}")
        out[label] = exe
    return out


def geo(xs: list[float]) -> float:
    acc = 1.0
    for x in xs:
        acc *= x
    return acc ** (1.0 / len(xs))


def bench(rllvm: Path, n: int, samples: int) -> str:
    lines: list[str] = []
    med_o0: list[float] = []
    med_o2: list[float] = []
    med_c: list[float] = []
    with tempfile.TemporaryDirectory(prefix="rllvm-opt-bench-") as tmp:
        td = Path(tmp)
        for name, work, x0, scale in programs():
            text = module(work, x0, n)
            bins = build(td, name, text, rllvm)
            outs: dict[str, tuple[int, str]] = {}
            times: dict[str, list[float]] = {"o0": [], "o2": [], "clang": []}
            for label, exe in bins.items():
                for i in range(samples + 1):
                    t0 = time.perf_counter()
                    ran = subprocess.run([str(exe)], capture_output=True, timeout=120)
                    dt = time.perf_counter() - t0
                    if i == 0:
                        outs[label] = (ran.returncode, ran.stdout.decode())
                    else:
                        times[label].append(dt)
            expect = oracle(3 * scale, 5, n, x0)
            text_out = f"{expect:x}\n"
            for label, (status, stdout) in outs.items():
                if stdout != text_out or (status & 0xFF) != (expect & 0xFF):
                    raise RuntimeError(
                        f"{name} {label}: got {status} {stdout!r}, want {expect:#x}")
            m0 = statistics.median(times["o0"])
            m2 = statistics.median(times["o2"])
            mc = statistics.median(times["clang"])
            med_o0.append(m0)
            med_o2.append(m2)
            med_c.append(mc)
            lines.append(f"{name} o0={m0:.6f} o2={m2:.6f} clang={mc:.6f}")
    g0, g2, gc = geo(med_o0), geo(med_o2), geo(med_c)
    lines.append(f"geomean o0={g0:.6f} o2={g2:.6f} clang={gc:.6f}")
    lines.append(f"o2/o0={g2 / g0:.4f}")
    lines.append(f"o2<clang={g2 < gc}")
    lines.append(f"o2<=half_o0={g2 <= 0.5 * g0}")
    return "\n".join(lines) + "\n"


def main() -> int:
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    text = bench(RLLVM, N_BENCH, SAMPLES)
    sys.stdout.write(text)
    if dest is not None:
        dest.write_text(text)
    g_line = [ln for ln in text.splitlines() if ln.startswith("geomean")][0]
    # geomean o0=A o2=B clang=C
    parts = dict(tok.split("=") for tok in g_line.split()[1:])
    o0, o2, clang = float(parts["o0"]), float(parts["o2"]), float(parts["clang"])
    if not (o2 <= 0.5 * o0 and o2 < clang):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
