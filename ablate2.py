#!/usr/bin/env python3
"""Build rllvm once per WIP rewrite switched off. Restores the tree after each."""
import shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
W = HERE / "dev"
S = W / "projects/rllvm/src"
OFF = {
    "m2-defat": [("lower.ritz", "facts.def_at.get(v) == range.start and ", "")],
    "m2-cycle": [("moves.ritz", "m.from.reg = temp", "m.from.reg = aside")],
    "m2-order": [("moves.ritz", "if i != except and moves.get(i).from.reg == r", "if i != except and moves.get(i).from.reg == r and r < 0")],
    "m2-zext": [("gen.ritz", "        if bytes == 4\n            return self.op2(\"mov\", OpSize.Long, r32(from), r32(to))\n        if from == to", "        if from == to")],
    "m2-hints": [("lower.ritz", "if hint >= 0 and self.may_assign", "if hint >= 99 and self.may_assign")],
    "m2-ret": [("lower.ritz", "if inst.op == Opcode.Ret and self.sret == 0 and self.flat", "if inst.op == Opcode.Fence and self.sret == 0 and self.flat")],
    "m2-unread": [("lower.ritz", "Some(i) => self.live.get(i).end < 0 and p.attr", "Some(i) => self.live.get(i).end < -9 and p.attr")],
    "m2-callee": [("lower.ritz", "        if not direct\n            self.load_scalar(g, R11, cvid)?\n", ""), ("lower.ritz", "        else\n            g.op1(\"call\"", "        else\n            self.load_scalar(g, R11, cvid)?\n            g.op1(\"call\"")],
}
for tag in sys.argv[1:] or OFF:
    saved = {}
    try:
        for name, old, new in OFF[tag]:
            text = (S / name).read_text()
            saved.setdefault(name, text)
            assert text.count(old) == 1, (tag, name, old, text.count(old))
            (S / name).write_text(text.replace(old, new))
        r = subprocess.run(["./rz", "build", "rllvm"], cwd=W, capture_output=True, text=True)
        if r.returncode:
            print(tag, "BUILD FAILED", (r.stdout + r.stderr)[-900:])
            continue
        shutil.copy(W / "projects/rllvm/build/debug/rllvm", HERE / f"rllvm-{tag}")
        print(tag, "built", flush=True)
    finally:
        for name, text in saved.items():
            (S / name).write_text(text)
