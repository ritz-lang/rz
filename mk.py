#!/usr/bin/env python3
"""mk.py <tag> <rllvm path|clang> [ir dir]: build m/<tag>/ritz1 from the ritz1 _sh IR.

Never deletes: a tag that exists is refused, so each build has its own directory.
"""
import glob, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
RITZ = Path("/home/aaron/dev/ritz-lang/rz-task-6555/projects/ritz")
tag, cc = sys.argv[1], sys.argv[2]
src = sys.argv[3] if len(sys.argv) > 3 else str(HERE / "ir")
out = HERE / "m" / tag
out.mkdir(parents=True)


def one(ll):
    obj = out / (Path(ll).stem + ".o")
    t = time.time()
    r = subprocess.run([cc, "--target=x86_64-unknown-linux-gnu", "-c", "-O2", ll, "-o", str(obj)],
                       capture_output=True, text=True)
    return ll, r.returncode, r.stderr, time.time() - t


t0 = time.time()
with ThreadPoolExecutor(16) as ex:
    res = list(ex.map(one, sorted(glob.glob(src + "/*_sh.ll"))))
bad = [r for r in res if r[1]]
for ll, rc, err, _ in bad:
    print("FAILED", Path(ll).name, rc, err.strip()[:300])
objs = sorted(str(p) for p in out.glob("*.o"))
lib = [o for o in objs if "/ritzlib_" in o]
rest = [o for o in objs if "/ritzlib_" not in o]
r = subprocess.run(["ld", "-dynamic-linker", "/lib64/ld-linux-x86-64.so.2", "-lc", "-o", str(out / "ritz1"),
                    str(HERE / "ir/ritz_start.x86_64.o"), *lib, *rest], capture_output=True, text=True)
print(r.stderr[:800], end="")
size = subprocess.run(["size", str(out / "ritz1")], capture_output=True, text=True).stdout.splitlines()
slow = max(res, key=lambda r: r[3])
print(f"{tag}: {len(objs)} objs in {time.time()-t0:.1f}s, cpu {sum(r[3] for r in res):.1f}s, "
      f"slowest {Path(slow[0]).name} {slow[3]:.1f}s, text {size[1].split()[0] if len(size) > 1 else '?'}")
