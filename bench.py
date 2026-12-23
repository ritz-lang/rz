#!/usr/bin/env python3
"""bench.py <tag>...: instructions and user time of m/<tag>/ritz1 on toml.ritz
and the ritz1 self-build (every ritz1/src module), plus a hash of all its output."""
from concurrent.futures import ThreadPoolExecutor
import glob, hashlib, os, resource, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
R = "/home/aaron/dev/ritz-lang/rz-task-6555/projects/ritz"
TOML = ["../ritzlib/toml.ritz"]
SELF = ["src/" + os.path.basename(f) for f in sorted(glob.glob(R + "/ritz1/src/*.ritz"))]


def one(binary, f, count):
    # A fresh cache directory per compile keeps every compile cold.
    out = tempfile.mkdtemp(prefix="run-", dir=HERE / "runs")
    env = {**os.environ, "RITZ_PATH": R, "RITZ_CACHE_DIR": out + "/cache", "HOME": out}
    ll, cg = out + "/o.ll", out + "/cg"
    cmd = [binary, f, "-o", ll]
    if count:
        cmd = ["valgrind", "--tool=callgrind", "--callgrind-out-file=" + cg] + cmd
    r = subprocess.run(cmd, env=env, cwd=R + "/ritz1", capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"FAIL {binary} {f}: {r.returncode} {r.stderr[-400:]}")
    n = 0
    if count:
        n = int([l for l in open(cg) if l.startswith(("summary:", "totals:"))][-1].split()[1])
    return n, Path(ll).read_bytes(), cg


def run(binary, files, count):
    before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime
    if count:
        with ThreadPoolExecutor(20) as ex:
            res = list(ex.map(lambda f: one(binary, f, True), files))
    else:
        res = [one(binary, f, False) for f in files]
    h = hashlib.sha256()
    for r in res:
        h.update(r[1])
    if count:
        Path(binary).with_name("cg-self" if len(files) > 1 else "cg-toml").write_text("\n".join(r[2] for r in res))
    return sum(r[0] for r in res), resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime - before, h.hexdigest()[:10]


SAMPLE = ["src/" + m + ".ritz" for m in ("lexer", "mono_clone", "emitter_match", "sema_type")]
(HERE / "runs").mkdir(exist_ok=True)
full = "--time" in sys.argv
for tag in [a for a in sys.argv[1:] if a != "--time"]:
    b = str(HERE / "m" / tag / "ritz1")
    ti, _, th = run(b, TOML, True)
    si, _, sh = run(b, SAMPLE, True)
    line = f"{tag:14} toml {ti/1e6:8.1f}M | sample {si/1e6:9.1f}M | out {th} {sh}"
    if full:
        tt = sorted(run(b, TOML * 5, False)[1] / 5 for _ in range(5))[2]
        st = min(run(b, SELF, False)[1] for _ in range(2))
        line += f" | toml {tt*1000:.1f}ms self {st:.2f}s"
    print(line, flush=True)
