#!/usr/bin/env python3
"""Build rllvm once per WIP rewrite switched off. Restores the tree after each."""
import shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
W = HERE / "dev"
S = W / "projects/rllvm/src"
OFF = {
    "m4-inline": [("opt_inline.ritz", "(src.op == Opcode.Call and not traps)", "src.op == Opcode.Call")],
    "m4-thread": [("opt.ritz", "    if skip_decided_branches(m)\n        changed = true\n", "")],
    "m4-index": [("lower.ritz", "if index.is_some() or int_width", "if index.is_none() or index.is_some() or int_width")],
    "m4-escapes": [("opt_thread.ritz", "has_constant(m, @phi) and not escapes(m, f, b)", "has_constant(m, @phi)")],
    "m4-beside": [("opt_thread.ritz", "if not contains_i64(@preds, pred)", "if preds.len >= 0")],
    "m4-brought": [("opt_thread.ritz", "Some(own) => value = input_from(m, f, @own, pred).unwrap_or(value)", "Some(own) => value = input_from(m, f, @own, -7).unwrap_or(value)")],
    "m4-forget": [("opt_thread.ritz", "comes_from(m, f, @phi, 2 * i) != pred", "comes_from(m, f, @phi, 2 * i) != -7")],
    "m4-blocks": [("lower.ritz", "at.index.is_none() or uses.wide.get(gname).is_none()", "at.offset != -77777")],
    "m4-width": [("lower.ritz", "int_width(self.m, iv.ty) != 64 or not", "not")],
    "m4-scale": [("lower.ritz", "or not is_index_scale(scale)", "or scale > 255")],
    "m4-live": [("slots.ritz", "Some(by) => local_index(m, index, folded, by.vid)", "Some(by) => if by.scale > 9 then local_index(m, index, folded, by.vid) else None")],
    "m4-hull": [("lower.ritz", "let start: i64 = int_min(r.start, span.start)", "let start: i64 = r.start")],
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
