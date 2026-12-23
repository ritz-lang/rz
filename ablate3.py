#!/usr/bin/env python3
"""Build rllvm once per WIP rewrite switched off. Restores the tree after each."""
import shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
W = HERE / "dev"
S = W / "projects/rllvm/src"
OFF = {
    "m3-allocas": [("opt.ritz", "    while split_allocas(m)\n        pass\n", "")],
    "m3-params": [("opt.ritz", "    if split_params(m)\n        pass\n", "")],
    "m3-extracts": [("opt_sroa.ritz", "        if has_body(@f) and extracts_fn(m, @f)", "        if has_body(@f) and f.nblocks < 0 and extracts_fn(m, @f)")],
    "m3-nested": [("lower.ritz", "and not self.is_int_agg(part)", "and part >= -9")],
    "m3-phi": [("lower.ritz", "Some(fv) => return if fv < 0 then None else self.source_reg(fv)", "Some(fv) => pass")],
    "m3-escape": [("opt_sroa.ritz", "        None => return false\n    if whole\n", "        None => return true\n    if whole\n")],
    "m3-type": [("opt_sroa.ritz", "return ty_eq(m, ty, p.ty) and not inst.is_volatile", "return not inst.is_volatile")],
    "m3-size": [("opt_sroa.ritz", "    type_size(m, ty) <= type_size(m, p.ty)", "    type_size(m, ty) >= 0")],
    "m3-volatile": [("opt_sroa.ritz", "ty_eq(m, ty, p.ty) and not inst.is_volatile and not inst.is_atomic", "ty_eq(m, ty, p.ty)")],
    "m3-index": [("opt_sroa.ritz", "if int_of(m, operand(m, gep, 1)).unwrap_or(-1) != 0", "if int_of(m, operand(m, gep, 1)).unwrap_or(-1) < -9")],
    "m3-into": [("opt_sroa.ritz", "into = m.ints.get(ins.idx_first) == field", "into = m.ints.get(ins.idx_first) >= field")],
    "m3-fix": [("lower.ritz", "while self.extend_field_live() or self.extend_alias_live()\n            pass", "if self.extend_field_live() or self.extend_alias_live()\n            pass")],
    "m3-reads": [("lower.ritz", "Ok(ty) => inst.idx_count == 1 and not self.is_aggregate(ty)", "Ok(ty) => ty >= -9")],
    "m3-array": [("opt_sroa.ritz", "m.types.get(m.resolve(part)).kind == TypeKind.Array or ", "")],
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
