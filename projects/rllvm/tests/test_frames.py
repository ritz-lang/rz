"""Frame size: SSA values share stack slots (../razm/DESIGN.md "Optimization bar").

Harland's kernel stacks are 4 KiB above a guard page, so a kernel-model
object must not spend a slot on every SSA value (AGAST #4982: v1's frames
were 10-20x clang -O0's, and an AP's boot stack overflowed in klog_dec).
Two values share a slot when their live ranges do not overlap; the run
tests check that liveness keeps a value whose range crosses a loop, a
later-placed block or a phi edge in its own slot.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

import corpus as c
from conftest import run

HEAD = 'target triple = "x86_64-unknown-linux-gnu"\n'
FIXTURES = Path(__file__).resolve().parent / "fixtures"
KERNEL_FLAGS = c.PROFILE_FLAGS["kernel"]


def frames(obj: Path) -> dict[str, int]:
    """Each function's frame: the prologue's `sub $N,%rsp`, else 0."""
    dis = subprocess.run(["objdump", "-d", "--no-show-raw-insn", str(obj)],
                         capture_output=True, text=True, check=True).stdout
    out: dict[str, int] = {}
    for body in dis.split("\n\n"):
        m = re.search(r"^[0-9a-f]+ <(.+)>:$", body, re.M)
        if not m:
            continue
        head = body[m.end():].splitlines()[:12]
        subs = [re.search(r"sub\s+\$0x([0-9a-f]+),%rsp", ln) for ln in head]
        out[m.group(1)] = next((int(s.group(1), 16) for s in subs if s), 0)
    return out


def compile_with(tool: str, src: Path, obj: Path, flags: list[str]) -> Path:
    p = run([tool, *flags, str(src), "-o", str(obj)])
    assert p.returncode == 0, p.stderr
    return obj


# A chain of 64 integer temporaries, each dead after the next one is made:
# one slot per value was 64 slots, two suffice.
CHAIN = ["define i64 @chain(i64 %x) {", "entry:", "  %v0 = add i64 %x, 1"]
CHAIN += [f"  %v{i} = add i64 %v{i - 1}, {i}" for i in range(1, 64)]
CHAIN += ["  ret i64 %v63", "}"]


def test_dead_temporaries_share_slots(rllvm_bin, tmp_path):
    src = tmp_path / "chain.ll"
    src.write_text(HEAD + "\n".join(CHAIN) + "\n")
    f = frames(compile_with(rllvm_bin, src, tmp_path / "chain.o", ["-c"]))["chain"]
    assert f <= 0x20, f"64 short-lived temporaries took a {f:#x}-byte frame"


# ritz0 reads a field by loading the whole struct and extracting it (and
# extracting again from a nested one). Read in place, neither the 4 KiB load
# nor the nested struct needs a slot; nor does a load nothing reads.
BIG = "{ [512 x i64], i64, { i64, { i32, i32 } } }"
FOLD_IR = f"""
define i32 @field(ptr %p) {{
entry:
  %dead = load {BIG}, ptr %p
  %s = load {BIG}, ptr %p
  %inner = extractvalue {BIG} %s, 2
  %pair = extractvalue {{ i64, {{ i32, i32 }} }} %inner, 1
  %y = extractvalue {{ i32, i32 }} %pair, 1
  ret i32 %y
}}
"""


def test_struct_read_for_one_field_takes_no_slot(rllvm_bin, tmp_path):
    src = tmp_path / "fold.ll"
    src.write_text(HEAD + FOLD_IR)
    f = frames(compile_with(rllvm_bin, src, tmp_path / "fold.o", ["-c"]))["field"]
    assert f <= 0x20, f"a one-field read of a 4 KiB struct took a {f:#x}-byte frame"


# Live ranges that a straight-line scan would get wrong: %keep is defined
# before a loop and read after it, %acc is carried by a phi, the loop body
# is placed after the exit block, and %late is defined in a block laid out
# after the block that reads it. Each loop iteration makes fresh temporaries
# that are free to reuse slots (the %j chain after %acc2 and %i2, which only
# the phis read, on the edge back); none may land on a value still live.
LIVENESS_IR = r"""
declare void @rt_hex(...)

define i64 @loops(i64 %n) {
entry:
  %keep = mul i64 %n, 1000003
  %side = xor i64 %n, 85
  br label %head

exit:
  %out0 = add i64 %acc, %keep
  %out = add i64 %out0, %side
  ret i64 %out

head:
  %i = phi i64 [ 0, %entry ], [ %i2, %body ]
  %acc = phi i64 [ 7, %entry ], [ %acc2, %body ]
  %more = icmp ult i64 %i, %n
  br i1 %more, label %body, label %exit

body:
  %t0 = mul i64 %i, 31
  %t1 = add i64 %t0, %acc
  %t2 = xor i64 %t1, 12345
  %t3 = lshr i64 %t2, 3
  %t4 = add i64 %t3, %t1
  %acc2 = and i64 %t4, 1048575
  %i2 = add i64 %i, 1
  %j0 = mul i64 %i2, 7
  %j1 = add i64 %j0, %i2
  %j2 = xor i64 %j1, %j0
  %j3 = sub i64 %j2, %j1
  br label %head
}

define i64 @ordered(i64 %a) {
entry:
  %base = add i64 %a, 17
  br label %make

use:
  %u0 = mul i64 %late, 3
  %u1 = add i64 %u0, %base
  %u2 = sub i64 %u1, %a
  ret i64 %u2

make:
  %m0 = mul i64 %a, %a
  %m1 = add i64 %m0, 5
  %late = xor i64 %m1, 99
  br label %use
}

define { i64, i64 } @pair(i64 %a, i64 %b) {
entry:
  %p0 = insertvalue { i64, i64 } undef, i64 %a, 0
  %s = add i64 %a, %b
  %p1 = insertvalue { i64, i64 } %p0, i64 %s, 1
  %d = sub i64 %a, %b
  %e = mul i64 %d, %d
  %f = add i64 %e, %s
  %p2 = insertvalue { i64, i64 } %p1, i64 %f, 0
  ret { i64, i64 } %p2
}

; Read in place: a nested field, and two fields of one load. Not read in
; place: a load whose field is read after a store that may change it (the
; old value must come back), or one read in another block.
%T = type { i64, { i32, i64 }, [3 x i16] }

define i64 @inplace(ptr %p) {
entry:
  %s = load %T, ptr %p
  %a = extractvalue %T %s, 0
  %in = extractvalue %T %s, 1
  %b = extractvalue { i32, i64 } %in, 1
  %arr = extractvalue %T %s, 2
  %c = extractvalue [3 x i16] %arr, 2
  %cx = zext i16 %c to i64
  %ab = add i64 %a, %b
  %r = add i64 %ab, %cx
  ret i64 %r
}

define i64 @stale(ptr %p) {
entry:
  %s = load %T, ptr %p
  store i64 1000, ptr %p
  %a = extractvalue %T %s, 0
  %t = load %T, ptr %p
  br label %next

next:
  %b = extractvalue %T %t, 0
  store i64 5, ptr %p
  %r = add i64 %a, %b
  ret i64 %r
}

define i32 @main() {
  %mem = alloca %T
  store %T { i64 7, { i32, i64 } { i32 1, i64 40000 }, [3 x i16] [i16 1, i16 2, i16 65535] }, ptr %mem
  %f1 = call i64 @inplace(ptr %mem)
  call void (...) @rt_hex(i64 %f1)
  %f2 = call i64 @stale(ptr %mem)
  call void (...) @rt_hex(i64 %f2)
  %f3 = call i64 @inplace(ptr %mem)
  call void (...) @rt_hex(i64 %f3)
  %r1 = call i64 @loops(i64 0)
  call void (...) @rt_hex(i64 %r1)
  %r2 = call i64 @loops(i64 9)
  call void (...) @rt_hex(i64 %r2)
  %r3 = call i64 @loops(i64 200)
  call void (...) @rt_hex(i64 %r3)
  %r4 = call i64 @ordered(i64 12)
  call void (...) @rt_hex(i64 %r4)
  %pp = call { i64, i64 } @pair(i64 40, i64 2)
  %pa = extractvalue { i64, i64 } %pp, 0
  %pb = extractvalue { i64, i64 } %pp, 1
  call void (...) @rt_hex(i64 %pa)
  call void (...) @rt_hex(i64 %pb)
  ret i32 0
}
"""


def test_shared_slots_keep_live_values_match_clang(rllvm_bin, tmp_path):
    src = tmp_path / "live.ll"
    src.write_text(HEAD + LIVENESS_IR)
    shim = c.clang_compile(c.entry("hosted/shim.ll"), tmp_path / "shim.o")
    extra = c.assemble("hosted", tmp_path / "extra.o")
    results = []
    for tool in ("clang", rllvm_bin):
        name = Path(tool).name
        obj = compile_with(tool, src, tmp_path / f"live.{name}.o", c.PROFILE_FLAGS["hosted"])
        exe = tmp_path / f"live.{name}"
        link = c.link_hosted([shim, obj, extra], exe)
        assert link.returncode == 0, link.stderr
        results.append(c.run(exe))
    oracle, ours = results
    assert oracle.status == 0 and oracle.stdout.count(b"\n") == 9
    assert ours == oracle


# Harland modules as ritz1 emits them (frozen: klog, whose klog_dec is where
# the AP's boot stack overflowed, and fmt, whose fmt_i64_into klog_dec
# calls). The module's frames total at most twice clang -O0's on the same
# IR, and each function's is at most twice clang's or clang's plus 0x60:
# rllvm keeps every value in memory, so a small function's few live
# temporaries, which clang holds in registers, are a fixed cost on top.
@pytest.mark.parametrize("module", ["kernel_klog", "kernel_fmt"])
def test_kernel_frames_within_twice_clang(rllvm_bin, tmp_path, module):
    src = FIXTURES / f"{module}.ll"
    ours = frames(compile_with(rllvm_bin, src, tmp_path / "r.o", KERNEL_FLAGS))
    oracle = frames(compile_with("clang", src, tmp_path / "c.o", KERNEL_FLAGS))
    total, oracle_total = sum(ours.values()), sum(oracle.values())
    assert total <= 2 * oracle_total, f"{total:#x} bytes of frames against clang's {oracle_total:#x}"
    over = {f: (n, oracle.get(f, 0)) for f, n in ours.items()
            if n > max(2 * oracle.get(f, 0), oracle.get(f, 0) + 0x60)}
    assert not over, "frames past 2x clang -O0 (rllvm, clang): " + ", ".join(
        f"{f} ({n:#x}, {o:#x})" for f, (n, o) in sorted(over.items()))
