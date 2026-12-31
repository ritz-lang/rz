"""min and median per commit, home and step, over every boot in a runs dir."""
import statistics as st, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import report as r
NAMES = ("preA", "before", "after")
rows, bad, copies = {}, [], {}
for p in sorted(Path(sys.argv[1]).glob("*/[0-9]*")):
    if not (p / "clean.log").exists():
        bad.append(f"{p.name}: no log"); continue
    _, name, stage = p.name.split("-", 2)
    variant = "sealed" if stage == "bench-sealed" else "plain"
    steps, snaps = r.parse_run(p)
    if [s for s, _ in steps] != list(r.STEPS) or any(snaps.get(k) is None for k in ("start", *r.STEPS)):
        bad.append(f"{p.name}: incomplete"); continue
    sealed = any(r.SEALED_HOME in s["datasets"] for s in snaps.values())
    if sealed != (variant == "sealed"):
        bad.append(f"{p.name}: home sealed={sealed}"); continue
    prev = snaps["start"]
    if sealed:  # linuxinit's copy of the inputs to ~/bench, before the first step
        cs = r.sub(prev, snaps["sealed"], ("data", "seal"))
        copies.setdefault(name, []).append(cs[2] / (cs[1] / r.MIB))
    for step, ms in steps:
        c = r.step_costs(prev, snaps[step]); c["wall_ms"] = ms; prev = snaps[step]
        ds = r.sub(snaps[step], snaps["start"], ("data", "seal"))
        c["seal_ns_per_mib"] = ds[2] / (ds[1] / r.MIB) if ds[1] else 0
        rows.setdefault((variant, step, name), []).append(c)
f = lambda xs, d=1000: f"{min(xs)/d:7.2f} {st.median(xs)/d:7.2f} {max(xs)/d:7.2f}"
print("home   step    commit n | wall s min/med/max      | crypt s min/med/max     | open ms/MiB min/med/max | opens")
for v in ("plain", "sealed"):
    for s in r.STEPS:
        for n in NAMES:
            x = rows.get((v, s, n))
            if x:
                g = lambda k: [c[k] for c in x]
                print(f"{v:6} {s:7} {n:6} {len(x):3} | {f(g('wall_ms'))} | {f(g('crypt_ms'))} | {f(g('ns_per_mib'),1e6)} | {st.median(g('open_calls')):.0f}")
print("bulk copy, data seal ms/MiB min/med/max")
for n in NAMES:
    if n in copies:
        print(f"  {n:6} {len(copies[n]):3} | {f(copies[n], 1e6)}")
print("\n".join("BAD " + b for b in bad))
