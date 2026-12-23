#!/usr/bin/env python3
"""Build rllvm once per WIP rewrite switched off. Restores the tree after each."""
import shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
W = HERE / "dev"
S = W / "projects/rllvm/src"
OFF = {
    "o7-over": [("main.ritz", "    if o.level != OptLevel.O0\n        jump_on_overflow(@&m)\n", "")],
    "o7-kin": [("lower.ritz", "                Some(other) => assigned.get(other)\n", "                Some(other) => 0 - 1\n")],
    "o7-imul": [("lower.ritz", "                if inst.op == Opcode.Mul\n", "                if inst.op == Opcode.Mul and bits == 0\n")],
    "o7-first": [("lower.ritz", "        if inst.op != Opcode.Load\n            return vid\n        match self.folded", "        if inst.op != Opcode.Load or vid >= 0\n            return vid\n        match self.folded")],
    "m7-least": [("opt_overflow.ritz", "sum.op == Opcode.Sub and step == least", "sum.op == Opcode.Sub and step == 0")],
    "m7-leak": [("lower.ritz", "rr == ra or self.is_checked()", "rr == ra")],
    "m7-lear": [("lower.ritz", "rr != ra and not self.is_checked()", "rr != ra")],
    "m7-cond": [("opt_overflow.ritz", "reads.get(cond).unwrap_or(0) == 1", "reads.get(cond).unwrap_or(0) >= 1")],
    "m7-parts": [("opt_overflow.ritz", "unwrap_or(0) != 1\n            return false", "unwrap_or(0) < 1\n            return false")],
    "m7-bits": [("opt_overflow.ritz", "if bits != 32 and bits != 64\n        return None\n    if passes", "if bits < 1\n        return None\n    if passes")],
    "m7-way": [("opt_overflow.ritz", "l.eq(x) and up == (step > 0) and", "l.eq(x) and")],
    "m7-way2": [("opt_overflow.ritz", ".eq(x) and up == (step < 0)", ".eq(x)")],
    "m7-bound": [("opt_overflow.ritz", " and canon(bound, bits) == last -% step", "")],
    "m7-x": [("opt_overflow.ritz", "return l.eq(x) and", "return")],
    "m7-x2": [("opt_overflow.ritz", "local_bare(m, operand(m, ci, 1)).eq(x) and up", "up")],
    "m7-l2": [("opt_overflow.ritz", "    l.eq(sigil_name(sum.name)) and local", "    local")],
    "m7-sub": [("opt_overflow.ritz", "if sum.op == Opcode.Sub then a else s", "s")],
    "m7-and": [("opt_overflow.ritz", "if not pairs(m, @both, Opcode.And,", "if not pairs(m, @both, both.op,")],
    "m7-zero": [("opt_overflow.ritz", 'ci.pred.eq("slt") and zero and', 'ci.pred.eq("slt") and')],
    "m7-slt": [("opt_overflow.ritz", 'ci.pred.eq("slt") and zero and', "zero and")],
    "m7-zext": [("lower.ritz", 'reg_op(rr, osz))?\n        if bits < 32\n            self.zext_reg(g, rr, bits)?\n        self.define_result(g, inst, rr)\n\n    # An address one', 'reg_op(rr, osz))?\n        self.define_result(g, inst, rr)\n\n    # An address one')],
    "m7-free": [("lower.ritz", "not self.may_assign(hint) or act_v.get(hint) >= 0", "not self.may_assign(hint)")],
    "m7-takes": [("lower.ritz", "                if takes(hint, int_ops, call)\n", "                if hint >= 0\n")],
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
