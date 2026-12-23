#!/usr/bin/env python3
"""Build rllvm once per WIP rewrite switched off. Restores the tree after each."""
import shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
W = HERE / "dev"
S = W / "projects/rllvm/src"
OFF = {
    "o5-frame": [("cli.ritz", "            O0 | O1 => false\n            O2 | O3 | Os | Oz => true", "            O0 | O1 => false\n            O2 | O3 | Os | Oz => false")],
    "o5-cmp": [("lower.ritz", "        if v.kind == ValueKind.Null\n            return Some(0)\n", ""),
               ("lower.ritz", "if bits == 32 then OpSize.Long else OpSize.Quad\n        let extends: bool = bits < 32", "if bits == 99 then OpSize.Long else OpSize.Quad\n        let extends: bool = bits < 64"),
               ("lower.ritz", "        if bits == 32\n            return Some(low_sext(k, 32))\n", "")],
    "o5-lea": [("lower.ritz", "and is_imm32(n) then Some(n)", "and n == 77777777 then Some(n)"), ("lower.ritz", "if inst.op == Opcode.Add and rr != ra", "if inst.op == Opcode.Add and rr == 99")],
    "o5-al": [("lower.ritz", "let variadic: bool = self.call_type_is_variadic(inst)", "let variadic: bool = not win64 or self.call_type_is_variadic(inst)")],
    "m5-trap": [("lower.ritz", "if self.stay.frameless and self.calls_in(@blk)", "if self.stay.frameless and blk.count < 0")],
    "m5-calls": [("lower.ritz", "else if g.calls != calls", "else if g.calls < calls")],
    "m5-asm": [("lower.ritz", "            g.calls += 1\n", "")],
    "m5-stack": [("gen.ritz", "if names_stack(@insn.ops[i])", "if i > 5 and names_stack(@insn.ops[i])")],
    "m5-mem": [("gen.ritz", "Some(r) => is_stack_reg(r)", "Some(r) => r.num > 99")],
    "m5-close": [("lower.ritz", "        g.stack_uses = body\n", "        if body < 0\n            g.stack_uses = body\n")],
    "m5-kernel": [("cli.ritz", "            O0 | O1 => false\n            O2 | O3 | Os | Oz => true", "            O0 | O1 => true\n            O2 | O3 | Os | Oz => true")],
    "m5-neg": [("lower.ritz", "if op == Opcode.Sub then 0 - k else k", "if op == Opcode.Mul then 0 - k else k")],
    "m5-imm": [("lower.ritz", "and is_imm32(n) then Some(n)", "then Some(n)")],
    "m5-zext": [("lower.ritz", "g.mem_at(@sum), reg_op(rr, osz))?\n            if bits < 32", "g.mem_at(@sum), reg_op(rr, osz))?\n            if bits < 3")],
    "m5-wide": [("lower.ritz", "if bits == 32 then OpSize.Long else OpSize.Quad\n        let extends", "if bits == 99 then OpSize.Long else OpSize.Quad\n        let extends")],
    "m5-ext": [("lower.ritz", "let extends: bool = bits < 32 and", "let extends: bool = bits < 16 and")],
    "m5-bool": [("lower.ritz", "let from: i64 = if self.is_i1(pt.ty) then 8 else pt.size", "let from: i64 = if pt.size > 0 then 8 else pt.size")],
}
for tag in sys.argv[1:] or OFF:
    saved = {}
    try:
        for name, old, new in OFF[tag]:
            text = (S / name).read_text()
            saved.setdefault(name, text)
            assert text.count(old) == 1, (tag, name, old, text.count(old))
            (S / name).write_text(text.replace(old, new))
        begun = __import__("time").time()
        r = subprocess.run(["./rz", "build", "rllvm"], cwd=W, capture_output=True, text=True)
        if r.returncode:
            print(tag, "BUILD FAILED", (r.stdout + r.stderr)[-300:])
            if (W / "projects/rllvm/build/debug/rllvm").stat().st_mtime < begun:
                continue
        shutil.copy(W / "projects/rllvm/build/debug/rllvm", HERE / f"rllvm-{tag}")
        shutil.copy(W / "projects/rllvm/build/debug/rllvm-ir", HERE / f"irb-{tag}")
        print(tag, "built", flush=True)
    finally:
        for name, text in saved.items():
            (S / name).write_text(text)
