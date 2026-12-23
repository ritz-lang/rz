"""Witnesses for the optimizing pipeline.

Each test compiles one module with rllvm at -O0, rllvm at -O2 and clang at
-O2, links all three, and checks stdout and exit status. The -O2 object
must differ from the -O0 object in the way that class claims. The affine
suite is the same programs the bench times, at a trip count short enough
for the regression run.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

import corpus as c
import opt_bench
import test_frames
from conftest import run

HEAD = 'target triple = "x86_64-unknown-linux-gnu"\n'
PKG = Path(__file__).resolve().parent.parent
HARLAND = PKG / "build" / "debug" / "rllvm.harland.elf"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
FORBIDDEN = ("memcpy", "memset", "memmove", "bcmp", "strlen")

PRINTF = """
@fmt = private constant [6 x i8] c"%lld\\0A\\00"
declare i32 @printf(ptr, ...)
"""


def objdump(obj: Path, symbol: str | None = None) -> str:
    cmd = ["objdump", "-d", "--no-show-raw-insn"]
    if symbol is not None:
        cmd.append(f"--disassemble={symbol}")
    cmd.append(str(obj))
    dumped = subprocess.run(cmd, capture_output=True, text=True)
    assert dumped.returncode == 0, dumped.stderr
    return dumped.stdout


def immediate(text: str, hex_digits: str) -> bool:
    """True when `text` has the immediate `$0x<hex_digits>` and not a longer one."""
    return re.search(rf"\$0x{hex_digits}\b", text) is not None


def additions(text: str, hex_digits: str) -> int:
    """How many instructions add 0x<hex_digits>: an `add $k`, or a `lea k(%reg)`."""
    return len(re.findall(rf"\badd\w*\s+\$0x{hex_digits},|\blea\s+0x{hex_digits}\(", text))


def compile_obj(tool: str, src: Path, obj: Path, flags: list[str]) -> Path:
    compiled = run([tool, *flags, str(src), "-o", str(obj)])
    assert compiled.returncode == 0, compiled.stderr
    return obj


def run_linked(obj: Path, exe: Path) -> tuple[int, bytes]:
    linked = run(["clang", "-no-pie", str(obj), "-o", str(exe)])
    assert linked.returncode == 0, linked.stderr
    ran = subprocess.run([str(exe)], capture_output=True, timeout=30)
    return ran.returncode, ran.stdout


def optimize(rllvm: str, tmp: Path, name: str, body: str, rewrites: bool = True) -> dict:
    """Compile, link and run `body` at rllvm -O0, rllvm -O2 and clang -O2.

    `rewrites=False` is for a witness that -O2 must leave alone: its object
    may then equal the -O0 one.
    """
    src = tmp / f"{name}.ll"
    src.write_text(HEAD + body)
    out = {}
    for label, tool, flags in (
        ("o0", rllvm, ["-c", "-O0"]),
        ("o2", rllvm, ["-c", "-O2"]),
        ("clang", "clang", ["-c", "-O2"]),
    ):
        obj = compile_obj(tool, src, tmp / f"{name}-{label}.o", flags)
        status, stdout = run_linked(obj, tmp / f"{name}-{label}")
        out[label] = {"obj": obj, "status": status, "stdout": stdout,
                      "text": objdump(obj)}
    o0, o2, clang = out["o0"], out["o2"], out["clang"]
    assert o2["stdout"] == clang["stdout"] == o0["stdout"], (
        o0["stdout"], o2["stdout"], clang["stdout"])
    assert o2["status"] == clang["status"] == o0["status"], (
        o0["status"], o2["status"], clang["status"])
    if rewrites:
        assert o0["obj"].read_bytes() != o2["obj"].read_bytes()
    undefined = c.read_elf(o2["obj"]).undefined()
    assert not any(bad in name for bad in FORBIDDEN for name in undefined), undefined
    return out


def printed(value: int) -> bytes:
    return f"{value}\n".encode()


def test_o1_and_above_delete_a_dead_edge(rllvm_bin, tmp_path):
    # `%a == %a` is not a literal, so -O0 keeps both edges. The untaken
    # return is 123456 (0x1e240).
    body = PRINTF + """
define i32 @f(i32 %a) {
entry:
  %c = icmp eq i32 %a, %a
  br i1 %c, label %live, label %dead
live:
  ret i32 7
dead:
  ret i32 123456
}
define i32 @main() {
entry:
  %r = call i32 @f(i32 4)
  %w = sext i32 %r to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 %r
}
"""
    got = optimize(rllvm_bin, tmp_path, "deadedge", body)
    assert got["o0"]["stdout"] == printed(7)
    assert immediate(got["o0"]["text"], "1e240")
    assert not immediate(got["o2"]["text"], "1e240")
    src = tmp_path / "deadedge.ll"
    for level in ("-O1", "-O3", "-Os", "-Oz"):
        obj = compile_obj(rllvm_bin, src, tmp_path / f"deadedge{level}.o",
                          ["-c", level])
        text = objdump(obj)
        assert not immediate(text, "1e240"), level
        status, stdout = run_linked(obj, tmp_path / f"deadedge{level}")
        assert stdout == printed(7) and status == got["clang"]["status"]


def test_dead_code_drops_an_unused_multiply(rllvm_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i64 %x) {
entry:
  %junk = mul i64 %x, %x
  ret i64 %x
}
define i32 @main() {
entry:
  %r = call i64 @f(i64 9)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "dce", body)
    assert got["o0"]["stdout"] == printed(9)
    assert got["o0"]["text"].count("imul") == 1
    assert "imul" not in objdump(got["o2"]["obj"], "f")


def test_algebra_turns_a_power_of_two_multiply_into_a_shift(rllvm_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i64 %x) {
entry:
  %y = mul i64 %x, 8
  ret i64 %y
}
define i32 @main() {
entry:
  %r = call i64 @f(i64 3)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "shl", body)
    assert got["o0"]["stdout"] == printed(24)
    f0 = objdump(got["o0"]["obj"], "f")
    f2 = objdump(got["o2"]["obj"], "f")
    assert "imul" in f0 and immediate(f0, "8")
    assert "imul" not in f2 and re.search(r"\bshl\b", f2) and immediate(f2, "3")


def test_pointer_offset_folds_to_a_byte_displacement(rllvm_bin, tmp_path):
    # Two constant i32 indexes, 4 then 1, are 16 + 4 bytes. -O2 folds them
    # into one byte displacement. -O0 lowers each getelementptr on its own.
    body = PRINTF + """
@g = global [8 x i32] [i32 0, i32 0, i32 0, i32 0, i32 0, i32 42, i32 0, i32 0]
define i32 @main() {
entry:
  %a = getelementptr i32, ptr @g, i64 4
  %b = getelementptr i32, ptr %a, i64 1
  %v = load i32, ptr %b
  %w = sext i32 %v to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 %v
}
"""
    got = optimize(rllvm_bin, tmp_path, "gep", body)
    assert got["o0"]["stdout"] == printed(42)
    main0 = objdump(got["o0"]["obj"], "main")
    main2 = objdump(got["o2"]["obj"], "main")
    # A constant getelementptr is a displacement. -O0 keeps each index
    # (16, then 4). -O2 folds them into one 20-byte displacement.
    assert re.search(r" 0x10\(", main0) and re.search(r" 0x4\(", main0)
    assert re.search(r" 0x14\(", main2)
    assert not re.search(r" 0x10\(", main2)
    assert not re.search(r" 0x4\(", main2)


def test_reassociation_combines_constants(rllvm_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i64 %x) {
entry:
  %a = add i64 %x, 3
  %b = add i64 %a, 5
  ret i64 %b
}
define i32 @main() {
entry:
  %r = call i64 @f(i64 10)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "reassoc", body)
    assert got["o0"]["stdout"] == printed(18)
    f0 = objdump(got["o0"]["obj"], "f")
    f2 = objdump(got["o2"]["obj"], "f")
    assert additions(f0, "3") == additions(f0, "5") == 1
    assert additions(f2, "8") == 1
    assert additions(f2, "3") == additions(f2, "5") == 0


def test_cfg_drops_an_empty_jump(rllvm_bin, tmp_path):
    body = PRINTF + """
define i32 @chain() {
entry:
  br label %mid
end:
  ret i32 11
mid:
  br label %end
}
define i32 @main() {
entry:
  %r = call i32 @chain()
  %w = sext i32 %r to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 %r
}
"""
    got = optimize(rllvm_bin, tmp_path, "cfg", body)
    assert got["o0"]["stdout"] == printed(11)
    c0 = objdump(got["o0"]["obj"], "chain")
    c2 = objdump(got["o2"]["obj"], "chain")
    assert c0.count("jmp") > c2.count("jmp")


def test_store_forward_replaces_a_reload(rllvm_bin, tmp_path):
    body = PRINTF + """
define i32 @main() {
entry:
  %p = alloca i32
  store i32 42, ptr %p
  %v = load i32, ptr %p
  %w = sext i32 %v to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 %v
}
"""
    got = optimize(rllvm_bin, tmp_path, "mem", body)
    assert got["o0"]["stdout"] == printed(42)
    main0 = objdump(got["o0"]["obj"], "main")
    main2 = objdump(got["o2"]["obj"], "main")
    # -O0 stores the i32 to the alloca's slot and reads it back; -O2 reads
    # no 32-bit slot at all.
    stored = re.search(r"mov    %e[a-z0-9]+,(-0x[0-9a-f]+)\(%rbp\)", main0)
    assert stored, main0
    assert re.search(rf"mov    {stored.group(1)}\(%rbp\),%e[a-z0-9]+", main0), main0
    assert not re.search(r"\(%rbp\),%e[a-z0-9]+", main2), main2
    assert immediate(main2, "2a")


def test_cse_keeps_one_add(rllvm_bin, tmp_path):
    body = PRINTF + """
define i64 @f(i64 %x) {
entry:
  %a = add i64 %x, 2
  %b = add i64 %x, 2
  %c = add i64 %a, %b
  ret i64 %c
}
define i32 @main() {
entry:
  %r = call i64 @f(i64 5)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "cse", body)
    assert got["o0"]["stdout"] == printed(14)
    f0 = objdump(got["o0"]["obj"], "f")
    f2 = objdump(got["o2"]["obj"], "f")
    assert additions(f0, "2") == 2
    assert additions(f2, "2") == 1


def test_licm_hoists_an_invariant_multiply(rllvm_bin, tmp_path):
    # `%a * %a` is not a constant, so it stays an imul, and the extra add
    # keeps the loop off the affine stride. n = 4, a = 5: 4 * (25 + 1) = 104.
    body = PRINTF + """
define i64 @work(i64 %a, i64 %n) {
entry:
  br label %loop
loop:
  %i = phi i64 [ 0, %entry ], [ %i1, %loop ]
  %s = phi i64 [ 0, %entry ], [ %s1, %loop ]
  %k = mul i64 %a, %a
  %u = add i64 %k, 1
  %s1 = add i64 %s, %u
  %i1 = add i64 %i, 1
  %c = icmp slt i64 %i1, %n
  br i1 %c, label %loop, label %exit
exit:
  ret i64 %s1
}
define i32 @main() {
entry:
  %r = call i64 @work(i64 5, i64 4)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "licm", body)
    assert got["o0"]["stdout"] == printed(104)

    def imul_is_before_the_loop(text: str) -> bool:
        rows = []
        for line in text.splitlines():
            parsed = re.match(r"\s*([0-9a-f]+):(.*)$", line)
            if parsed:
                rows.append((int(parsed.group(1), 16), parsed.group(2)))
        heads = []
        for addr, rest in rows:
            jump = re.search(r"\bj[a-z]*\s+([0-9a-f]+)\b", rest)
            if jump and int(jump.group(1), 16) < addr:
                heads.append(int(jump.group(1), 16))
        assert heads, text
        imuls = [addr for addr, rest in rows if re.search(r"\bimul\b", rest)]
        assert imuls, text
        return all(addr < min(heads) for addr in imuls)

    assert not imul_is_before_the_loop(objdump(got["o0"]["obj"], "work"))
    assert imul_is_before_the_loop(objdump(got["o2"]["obj"], "work"))


def test_inline_removes_the_call(rllvm_bin, tmp_path):
    body = PRINTF + """
define internal i64 @step(i64 %x, i64 %y) {
entry:
  %p = mul i64 %x, %y
  %s = add i64 %p, 1
  ret i64 %s
}
define i32 @main() {
entry:
  %r = call i64 @step(i64 6, i64 7)
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  %t = trunc i64 %r to i32
  ret i32 %t
}
"""
    got = optimize(rllvm_bin, tmp_path, "inline", body)
    assert got["o0"]["stdout"] == printed(43)
    assert "<step>" in objdump(got["o0"]["obj"], "main")
    main2 = objdump(got["o2"]["obj"], "main")
    assert "<step>" not in main2
    assert immediate(main2, "2b")


def test_jump_thread_drops_the_untaken_return(rllvm_bin, tmp_path):
    # The hot block repeats the entry condition, so the 999999 return
    # (0xf423f) never runs. The load is volatile, so the condition is not a
    # constant at -O0.
    body = PRINTF + """
@gn = global i64 1
define i32 @pick() {
entry:
  %n = load volatile i64, ptr @gn
  %c = icmp sgt i64 %n, 0
  br i1 %c, label %hot, label %cold
hot:
  br i1 %c, label %yes, label %no
yes:
  ret i32 7
no:
  ret i32 999999
cold:
  ret i32 8
}
define i32 @main() {
entry:
  %r = call i32 @pick()
  %w = sext i32 %r to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %w)
  ret i32 %r
}
"""
    got = optimize(rllvm_bin, tmp_path, "thread", body)
    assert got["o0"]["stdout"] == printed(7)
    pick0 = objdump(got["o0"]["obj"], "pick")
    pick2 = objdump(got["o2"]["obj"], "pick")
    assert immediate(pick0, "f423f")
    assert not immediate(pick2, "f423f")


def test_switch_matches_a_narrow_constant_either_way_it_is_spelled(rllvm_bin, tmp_path):
    # i8 -1 and i8 255 are the same value. One switch spells the selector
    # as 255 and the case as -1; the other folds 254+1 and spells the case
    # as 255. The hit arm returns 7. The default returns 9.
    body = PRINTF + """
define i32 @from_lit() {
entry:
  switch i8 255, label %def [
    i8 -1, label %hit
  ]
hit:
  ret i32 7
def:
  ret i32 9
}
define i32 @from_add() {
entry:
  %s = add i8 254, 1
  switch i8 %s, label %def [
    i8 255, label %hit
  ]
hit:
  ret i32 7
def:
  ret i32 9
}
define i32 @main() {
entry:
  %a = call i32 @from_lit()
  %b = call i32 @from_add()
  %wa = sext i32 %a to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %wa)
  %wb = sext i32 %b to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %wb)
  %s = add i32 %a, %b
  ret i32 %s
}
"""
    got = optimize(rllvm_bin, tmp_path, "switch", body)
    assert got["o0"]["stdout"] == b"7\n7\n"


def test_phi_forwards_when_one_predecessor_remains(rllvm_bin, tmp_path):
    # A phi with one live input is replaced by that input. `@one` is born
    # that way. `@trimmed` loses `%dead` once `%a == %a` is proved, which is
    # the shape that used to read off the front of the value table.
    body = PRINTF + """
define i32 @one() {
entry:
  br label %join
join:
  %p = phi i32 [ 7, %entry ]
  ret i32 %p
}
define i32 @trimmed(i32 %a) {
entry:
  %c = icmp eq i32 %a, %a
  br i1 %c, label %live, label %dead
live:
  br label %join
dead:
  br label %join
join:
  %p = phi i32 [ 7, %live ], [ 9, %dead ]
  ret i32 %p
}
define i32 @main() {
entry:
  %a = call i32 @one()
  %b = call i32 @trimmed(i32 4)
  %wa = sext i32 %a to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %wa)
  %wb = sext i32 %b to i64
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %wb)
  %s = add i32 %a, %b
  ret i32 %s
}
"""
    got = optimize(rllvm_bin, tmp_path, "phi", body)
    assert got["o0"]["stdout"] == b"7\n7\n"


def test_affine_suite_matches_o0_and_clang(rllvm_bin, tmp_path):
    """The bench's programs, at a short trip count, plus the stride shift."""
    for name, work, x0, scale in opt_bench.programs():
        text = opt_bench.module(work, x0, opt_bench.N_CHECK)
        src = tmp_path / f"{name}.ll"
        src.write_text(text)
        produced = {}
        for label, tool, flags in (
            ("o0", rllvm_bin, ["-c", "-O0"]),
            ("o2", rllvm_bin, ["-c", "-O2"]),
            ("clang", "clang", ["-c", "-O2"]),
        ):
            obj = compile_obj(tool, src, tmp_path / f"{name}-{label}.o", flags)
            status, stdout = run_linked(obj, tmp_path / f"{name}-{label}")
            produced[label] = (obj, status, stdout)
        expect = opt_bench.oracle(3 * scale, 5, opt_bench.N_CHECK, x0)
        want = f"{expect:x}\n".encode()
        for label, (_obj, status, stdout) in produced.items():
            assert stdout == want, (name, label, stdout, want)
            assert (status & 0xFF) == (expect & 0xFF), (name, label, status)
        work_text = objdump(produced["o2"][0], "work")
        assert name in opt_bench.STEPPED or re.search(r"\$0x5\b", work_text), name
        undefined = c.read_elf(produced["o2"][0]).undefined()
        assert not any(bad in sym for bad in FORBIDDEN for sym in undefined), (
            name, undefined)


def test_harland_rllvm_is_an_elf():
    assert HARLAND.is_file(), f"no freestanding compiler at {HARLAND}"
    assert HARLAND.read_bytes()[:4] == b"\x7fELF"


@pytest.mark.parametrize("module", ["kernel_klog", "kernel_fmt"])
def test_kernel_fixtures_at_o2_stay_in_the_frame_bar(rllvm_bin, tmp_path, module):
    src = FIXTURES / f"{module}.ll"
    ours = test_frames.frames(compile_obj(
        rllvm_bin, src, tmp_path / "r.o",
        [*test_frames.KERNEL_FLAGS, "-O2"]))
    oracle = test_frames.frames(compile_obj(
        "clang", src, tmp_path / "c.o", test_frames.KERNEL_FLAGS))
    assert ours, module
    assert all(n <= 4096 for n in ours.values()), ours
    total, oracle_total = sum(ours.values()), sum(oracle.values())
    assert total <= 2 * oracle_total, (
        f"{module}: {total:#x} bytes of frames against clang's {oracle_total:#x}")
    over = {fn: (n, oracle.get(fn, 0)) for fn, n in ours.items()
            if n > max(2 * oracle.get(fn, 0), oracle.get(fn, 0) + 0x60)}
    assert not over, over
    undefined = c.read_elf(tmp_path / "r.o").undefined()
    assert not any(bad in sym for bad in FORBIDDEN for sym in undefined), undefined


def test_kernel_corpus_entry_links_at_o2(rllvm_bin, tmp_path):
    entry = c.entry("freestanding/kernel.ll")
    obj = compile_obj(rllvm_bin, entry.path, tmp_path / "kernel.o",
                      [*c.PROFILE_FLAGS["kernel"], "-O2"])
    extra = c.assemble("freestanding", tmp_path / "extra.o")
    linked = c.link_script("freestanding/kernel.ld", [obj, extra],
                           tmp_path / "kernel.elf")
    assert linked.returncode == 0, linked.stderr
    assert (tmp_path / "kernel.elf").read_bytes()[:4] == b"\x7fELF"
    undefined = c.read_elf(obj).undefined()
    assert not any(bad in sym for bad in FORBIDDEN for sym in undefined), undefined


CSE_ACROSS = PRINTF + """
define i64 @f(i64 %x, i64 %y) {
entry:
  %a = mul i64 %x, 3
  %big = icmp sgt i64 %a, %y
  br i1 %big, label %high, label %low
high:
  %b = mul i64 3, %x
  %c = add i64 %b, 1
  br label %join
low:
  %d = mul i64 %y, 5
  br label %join
join:
  %v = phi i64 [ %c, %high ], [ %d, %low ]
  %e = mul i64 %y, 5
  %r = add i64 %v, %e
  ret i64 %r
}
define i32 @main() {
entry:
  %r1 = call i64 @f(i64 5, i64 4)
  %r2 = call i64 @f(i64 1, i64 4)
  %r = add i64 %r1, %r2
  call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""


def test_cse_reaches_a_block_the_first_dominates(rllvm_bin, tmp_path):
    """`3 * x` in `high` repeats `x * 3` in the entry, which dominates it.
    The two arms are pure, so they become one select in the entry. `y * 5`
    from `low` then dominates the same multiply in `join`, and that one goes
    too. Two multiplies remain, each a shift and an add: `x * 3` and `y * 5`."""
    got = optimize(rllvm_bin, tmp_path, "cse_dom", CSE_ACROSS)
    assert got["o2"]["stdout"] == printed(16 + 20 + 20 + 20)
    f2 = objdump(got["o2"]["obj"], "f")
    assert len(re.findall(r"\bshl\b", f2)) == 2, f2


# `%z` is false, so `entry` stops reaching `join`; `mid` then merges into
# `entry` and becomes `join`'s only predecessor. A phi input left on the
# dropped edge would arrive from the merged block beside `mid`'s.
FOLDED_EDGE = """
define i64 @f(i64 %x) noinline {
entry:
  %z = icmp slt i64 0, 0
  br i1 %z, label %join, label %mid
mid:
  %q = icmp sge i64 0, %x
  br label %join
join:
  %p = phi i1 [ true, %entry ], [ %q, %mid ]
  br i1 %p, label %yes, label %no
yes:
  ret i64 1
no:
  ret i64 2
}
define i32 @main() {
entry:
  %a = call i64 @f(i64 5)
  %b = call i64 @f(i64 -1)
  %tens = mul i64 %a, 10
  %r = add i64 %tens, %b
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %r)
  ret i32 0
}
"""


def test_a_folded_branch_drops_the_phi_input_on_its_dead_edge(rllvm_bin, tmp_path):
    got = optimize(rllvm_bin, tmp_path, "folded_edge", PRINTF + FOLDED_EDGE)
    assert got["o2"]["stdout"] == printed(21)


# `mid` branches on `%c` and is reached only when `%c` holds, so threading
# makes it jump to `yes`: `out` then arrives from `entry` alone.
THREADED_EDGE = """
define i64 @g(i1 %c, i64 %v) {
entry:
  br i1 %c, label %mid, label %out
mid:
  %w = add i64 %v, 1
  br i1 %c, label %yes, label %out
yes:
  ret i64 %w
out:
  %r = phi i64 [ 0, %entry ], [ %w, %mid ]
  ret i64 %r
}
"""


def test_a_threaded_branch_drops_the_phi_input_on_its_dead_edge(rllvm_ir_bin, tmp_path):
    src = tmp_path / "threaded_edge.ll"
    src.write_text(HEAD + THREADED_EDGE)
    p = run([rllvm_ir_bin, "-O2", str(src)])
    assert p.returncode == 0, p.stderr
    assert "phi" not in p.stdout, p.stdout


def test_rllvm_ir_without_a_level_prints_the_module_unoptimized(rllvm_ir_bin, tmp_path):
    src = tmp_path / "threaded_edge.ll"
    src.write_text(HEAD + THREADED_EDGE)
    p = run([rllvm_ir_bin, str(src)])
    assert p.returncode == 0, p.stderr
    assert "[ %w, %mid ]" in p.stdout, p.stdout


# Both cases of the switch reach `join`, one phi input per edge. The
# switch folds to one jump, which `join` arrives on once.
FOLDED_SWITCH = """
define i64 @h(i64 %x) noinline {
entry:
  %k = add i64 0, 2
  switch i64 %k, label %other [ i64 1, label %join
                                i64 2, label %join ]
other:
  br label %join
join:
  %r = phi i64 [ %x, %entry ], [ %x, %entry ], [ 9, %other ]
  ret i64 %r
}
define i32 @main() {
entry:
  %a = call i64 @h(i64 7)
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %a)
  ret i32 0
}
"""


def test_a_folded_switch_keeps_one_phi_input_from_its_block(rllvm_bin, rllvm_ir_bin, tmp_path):
    got = optimize(rllvm_bin, tmp_path, "folded_switch", PRINTF + FOLDED_SWITCH)
    assert got["o2"]["stdout"] == printed(7)
    src = tmp_path / "folded_switch.ll"
    p = run([rllvm_ir_bin, "-O2", str(src)])
    assert p.returncode == 0, p.stderr
    assert "ret i64 %x" in p.stdout, p.stdout
