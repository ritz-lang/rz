#!/usr/bin/env python3
"""For each captured module: its longest run of values handed through structs
(extractvalue of an insertvalue chain, whose field is itself such a value), its
longest insertvalue chain, and whether two rllvm builds give the same object."""
import re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
CAP = Path(__file__).resolve().parent
T = CAP.parent
OLD, NEW = T / "rllvm-t4h", T / "rllvm-t5c"
INS = re.compile(r"^\s*(%\S+) = insertvalue .*? (%\S+|undef|zeroinitializer|poison), .*? (\S+), (\d+)(?:\s*, !.*)?\s*$")
EXT = re.compile(r"^\s*(%\S+) = extractvalue .* (%\S+), (\d+)(?:\s*, !.*)?\s*$")

def chains(text):
    best = [0, 0]
    for fn in re.split(r"(?m)^define ", text)[1:]:
        ins, ext = {}, {}
        for line in fn.splitlines():
            if "insertvalue" in line and (m := INS.match(line)): ins[m[1]] = (m[2], m[3], m[4])
            elif "extractvalue" in line and (m := EXT.match(line)): ext[m[1]] = (m[2], m[3])
        for table, slot in ((ext, 0), (ins, 1)):
            for v in table:
                n, at, seen = 0, v, set()
                while at in table and at not in seen:
                    seen.add(at); n += 1
                    if slot: at = ins[at][0]
                    else:
                        node, k = ext[at]
                        while node in ins and ins[node][2] != k: node = ins[node][0]
                        if node not in ins: break
                        at = ins[node][1]
                best[slot] = max(best[slot], n)
    return best

def one(ll):
    flags = ll.with_suffix(".flags").read_text().split()
    out = []
    for tool in (OLD, NEW):
        obj = ll.with_suffix("." + tool.name + ".o")
        r = subprocess.run([str(tool), *flags, str(ll), "-o", str(obj)], capture_output=True)
        out.append((r.returncode, obj.read_bytes() if r.returncode == 0 else b""))
    e, i = chains(ll.read_text())
    return ll, e, i, out[0] == out[1], [o[0] for o in out], " ".join(flags)

with ThreadPoolExecutor(12) as ex:
    rows = list(ex.map(one, sorted((CAP / "mods").glob("*.ll"))))
print("modules", len(rows))
print("longest field run", max(r[1] for r in rows), " modules over 64:", sum(r[1] > 64 for r in rows))
print("longest insert chain", max(r[2] for r in rows), " modules over 64:", sum(r[2] > 64 for r in rows))
diff = [r for r in rows if not r[3]]
print("objects that differ:", len(diff), " exit codes seen:", sorted({tuple(r[4]) for r in rows}))
for r in diff[:40]:
    print(" ", r[0].name, r[0].with_suffix(".name").read_text().strip(), r[1], r[2], r[4], r[5][-60:])
