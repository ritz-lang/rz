#!/usr/bin/env python3
"""Build rllvm once per WIP rewrite switched off. Restores the tree after each."""
import shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
W = Path("/home/aaron/dev/ritz-lang/rz-task-6555")
S = W / "projects/rllvm/src"
OFF = {
    "no-addrgep": [("lower.ritz", "        self.fold_address_geps()\n", "")],
    "no-temps": [("compile.ritz", "trial.discover = true", "trial.discover = false")],
    "no-uses": [("lower.ritz", "Some(i) => uses.set(i, uses.get(i) + 1)", "Some(i) => uses.set(i, 0)")],
    "no-imm": [("lower.ritz", "        if bits < 1 or (bits > 32 and bits != 64)\n            return None\n        let k: i64 = match self.konst",
                "        if bits >= 0\n            return None\n        let k: i64 = match self.konst")],
    "no-lea": [("lower.ritz", "                if disp >= 0 - 2147483648 and disp <= 2147483647\n                    return self.lower_gep_disp",
                "                if disp >= 0 - 2147483648 and disp <= 0 - 2147483648\n                    return self.lower_gep_disp")],
    "no-narrow": [("opt.ritz", "if fold_narrow_trunc(m)", "if false"), ("opt.ritz", "if fold_zext_trunc(m)", "if false"),
                  ("opt.ritz", "fold_narrow_trunc, ", ""), ("opt.ritz", ", fold_zext_trunc", "")],
    "no-inline": [("opt_inline.ritz", "inline_budget(m, fi, true, MAX_ALWAYS_INLINE)", "inline_budget(m, fi, true, 0)")],
    "no-range": [("opt_range.ritz", "    if inst.op == Opcode.Phi\n        match rising_range(", "    if inst.op == Opcode.Phi and bits < 0\n        match rising_range("),
                 ("opt_range.ritz", "    if inst.op == Opcode.Add or inst.op == Opcode.Sub\n        match arith_range(", "    if inst.op == Opcode.Add and bits < 0\n        match arith_range(")],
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
