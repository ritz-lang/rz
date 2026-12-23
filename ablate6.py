#!/usr/bin/env python3
"""Build rllvm once per WIP rewrite switched off. Restores the tree after each."""
import shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
W = HERE / "dev"
S = W / "projects/rllvm/src"
OFF = {
    "o6-back": [("lower.ritz", "if target > self.block or blk.count < 2", "if target >= 0 or blk.count < 2")],
    "o6-rot": [("lower.ritz", "        self.fold_rotates()\n", "")],
    "o6-flags": [("gen.ritz", "if k == 0 and self.is_tested(r, size)", "if k == 7 and self.is_tested(r, size)")],
    "o6-sums": [("opt.ritz", "    compare_sums(m)\n", "")],
    "m6-phi": [("lower.ritz", "if phi.op != Opcode.Phi or self.result_assign(@phi).is_none()", "if phi.op != Opcode.Phi")],
    "m6-extra": [("lower.ritz", "if phi.op != Opcode.Phi or self.result_assign(@phi).is_none()", "if phi.op == Opcode.Phi and self.result_assign(@phi).is_none()")],
    "m6-cond": [("lower.ritz", "if not cond.eq(sigil_name(ci.name))", "if cond.len == 0")],
    "m6-reg": [("lower.ritz", "self.vid_assigned(self.operand(ci, 0)) and (self.vid_assigned(b)", "bits > 0 and (b >= 0")],
    "m6-sext": [("lower.ritz", "        if bits < 32 and ci.pred.starts_with(\"s\")\n            return false\n", "")],
    "m6-body": [("lower.ritz", "or t == f or self.has_phis(body)", "or t == f")],
    "m6-from": [("lower.ritz", "        self.block = head\n        self.phi_copies(g, out)?", "        self.phi_copies(g, out)?")],
    "m6-out": [("lower.ritz", "        if out == here + 1\n            return Ok(())\n        g.jump(\"jmp\", self.first_label + out)", "        if out > here\n            return Ok(())\n        g.jump(\"jmp\", self.first_label + out)")],
    "m6-label": [("gen.ritz", "        self.flags = None\n        self.define(name", "        self.define(name")],
    "m6-at": [("gen.ritz", " and f.at == self.here()", "")],
    "m6-size": [("gen.ritz", " and f.size == size", "")],
    "m6-freg": [("gen.ritz", "f.reg == r and ", "")],
    "m6-reads": [("lower.ritz", "if reads.get(l).unwrap_or(0) != 1 or reads.get(r).unwrap_or(0) != 1", "if reads.get(l).unwrap_or(0) < 1 or reads.get(r).unwrap_or(0) < 1")],
    "m6-same": [("lower.ritz", " and self.same_value(one.ptr, two.ptr)", "")],
    "m6-apart": [("lower.ritz", "if (apart == bits or apart == 0 - bits) and", "if apart != 0 and")],
    "m6-left": [("lower.ritz", "if part.offset > 0 then part.offset else part.offset + bits", "if part.offset > 0 then part.offset else 0 - part.offset")],
    "m6-step": [("opt_overflow.ritz", "if c == step and", "if (c > 0) == (step > 0) and")],
    "m6-nparam": [("opt_ir.ritz", "    for p in m.params\n        longest = int_max<i64>(longest, leading_os(sigil_name(p.name)))\n", "")],
    "m6-nblock": [("opt_ir.ritz", "    for b in m.blocks\n        longest = int_max<i64>(longest, leading_os(unquoted(b.name)))\n", "")],
    "m6-ninst": [("opt_ir.ritz", "    for inst in m.insts\n        longest = int_max<i64>(longest, leading_os(sigil_name(inst.name)))\n", "")],
    "m6-x": [("opt_overflow.ritz", "local_bare(m, operand(m, @inst, 0)).eq(local_bare(m, x))", "c == step")],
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
