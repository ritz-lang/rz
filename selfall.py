import sys, time
sys.argv = ["bench.py"]
exec(open("bench.py").read().split("SAMPLE =")[0])
(HERE / "runs").mkdir(exist_ok=True)
print(len(SELF), "modules", flush=True)
for tag in ["car7"]:
    t = time.time(); b = str(HERE / "m" / tag / "ritz1")
    n1, _, h1 = run(b, TOML, True); n, _, h = run(b, SELF, True)
    print(f"{tag:6} toml {n1/1e6:.0f}M {h1} | self {n/1e6:.0f}M {h} | {time.time()-t:.0f}s", flush=True)
