"""Per round: after - before for init's wall and cipher seconds, the reopen cost, and other time."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import report as r
R = {}
for p in sorted(Path(sys.argv[1]).glob("*/[0-9]*")):
    if not (p / "clean.log").exists(): continue
    n, name, stage = p.name.split("-", 2)
    steps, snaps = r.parse_run(p); d = dict(steps)
    c = r.step_costs(snaps["version"], snaps["init"])
    R[(int(n), name)] = (stage, d["init"] / 1e3, c["crypt_ms"] / 1e3, c["reopens"], c["save1_ms"] / 1e3, r.loads(p))
for n in sorted({k[0] for k in R}):
    a, b, z = R[(n, "after")], R[(n, "before")], R[(n, "preA")]
    print(f"round {n-1} {a[0]:12} load {a[5]} wall preA/before/after {z[1]:.1f}/{b[1]:.1f}/{a[1]:.1f} diff {a[1]-b[1]:+.1f} | crypt {z[2]:.2f}/{b[2]:.2f}/{a[2]:.2f} ratio {a[2]/b[2] if b[2] else 0:.2f} diff {a[2]-b[2]:+.2f} | after: reopens {a[3]} save1 {a[4]:.2f} (before {b[4]:.2f})")
