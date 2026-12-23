#!/usr/bin/env python3
"""bis.py <tag> <project> <pattern>: the modules, then functions, whose rllvm code makes the suite fail."""
import os, re, subprocess, sys, glob
T = os.environ["TMPDIR"]; tag, proj, pat = sys.argv[1:4]
d = f"{T}/ll/{proj.replace('/', '_')}-{pat}"
def fails(only, fn=None):
    e = dict(os.environ);  e.pop("FN", None)
    if fn: e["FN"] = fn
    r = subprocess.run([f"{T}/mix.sh", tag, proj, pat, only], capture_output=True, text=True, env=e).stdout
    if "rc=1" in r and "test_" not in r.split("rc=1", 1)[1]: sys.exit("build failure: " + open(T + "/ll/last.log").read()[-1500:])
    return "rc=0" not in r
def search(items, bad):
    out = []
    def go(xs):
        if not bad(xs): return
        if len(xs) == 1: out.append(xs[0]); return
        h = len(xs) // 2; n = len(out); go(xs[:h]); go(xs[h:])
        if len(out) == n: out.append(("only together", xs))
    go(items); return out
rx = lambda xs: "^(" + "|".join(map(re.escape, xs)) + ")$"
assert not fails("zzz")
mods = sorted(map(os.path.basename, glob.glob(d + "/*.ll")))
ms = search(mods, lambda xs: fails(rx(xs))); print("modules", ms, flush=True)
for m in ms:
    if isinstance(m, tuple): continue
    fs = re.findall(r'^define .*?@("?[^"( ]+"?)\(', open(f"{d}/{m}").read(), re.M)
    print(m, "functions", search(fs, lambda xs: fails(rx([m]), rx(xs))), flush=True)
