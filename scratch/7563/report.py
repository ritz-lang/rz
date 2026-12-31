"""Bench-only (AGAST #7563 step 2, not committed): read tf_bench.sh's runs.

Each run dir holds clean.log, the serial log, where linuxinit prints
`bench-step <step> ms=<n>` after each step and /sys/storage/crypt between
`bench-crypt <label>` and `bench-crypt-end` before the first step (`start`)
and after each one. A step's encryption is its snapshot less the one before.

Per variant (plain, sealed) and step, the median over rounds of:
  wall      the step's time, from linuxinit (the guest's `date +%N` is busybox's
            and reads 0, so the guest's own bench-time lines are ignored)
  crypt     ns in every cipher the pool runs: the disk layer's encrypt and
            decrypt plus node, space, data and log seal and open. The pool runs
            on the BSP and the guest on the APs, so this can overlap the
            guest's own work: share = crypt / wall is an upper bound
  reopen    the record cache's hits on sealed records, each a record already
            opened once and opened again
  save1     what "open each record once per pass" saves at most: data open ns
            x reopens / data open calls (a reopen costs an average open)
  ns/MiB    data open's cost per MiB, which a faster ChaCha20 / Poly1305 cuts
Then sealed - plain wall time beside sealed - plain crypt: if encryption is the
gap, the two agree. Rows are kept apart by the commit each boot ran (its `sha`
file); with two commits, the before/after table follows, before being the
--before commit (default the first seen).

Usage: report.py [--before SHA] RUN_DIR...
"""

import re
import statistics
import sys
from pathlib import Path

TALLY = re.compile(
    r"^(?P<what>.+?) (?P<way>seal|open|encrypt|decrypt) calls (?P<calls>\d+) "
    r"bytes (?P<bytes>\d+) ns (?P<ns>\d+) slowest_ns (?P<slowest>\d+)$"
)
CACHE = re.compile(r"^cache hits (\d+) misses (\d+) reopens (\d+)$")
STEP = re.compile(r"^bench-step (\S+) ms=(\d+)$")
CIPHER_WHATS = ("node", "space", "data", "log")
STEPS = ("setup", "version", "init", "reinit")
MIB = 1 << 20
SEALED_HOME = "dataset harland own-key"
# A boot that starts above this 1-minute load is marked and left out of the medians.
LOAD_LIMIT = 4.0


def parse_snapshot(lines):
    """One /sys/storage/crypt text: {(what, way): (calls, bytes, ns, slowest)}, cache, datasets."""
    tallies, cache, datasets = {}, (0, 0, 0), set()
    for line in lines:
        m = TALLY.match(line)
        if m:
            key = (m["what"], m["way"])
            tallies[key] = tuple(int(m[k]) for k in ("calls", "bytes", "ns", "slowest"))
            if m["what"].startswith("dataset "):
                datasets.add(m["what"])
            continue
        c = CACHE.match(line)
        if c:
            cache = tuple(int(x) for x in c.groups())
    return {"tallies": tallies, "cache": cache, "datasets": datasets}


def parse_run(path):
    """Steps in order with their ms, and every snapshot by label."""
    steps, snaps, label, body = [], {}, None, []
    for raw in (path / "clean.log").read_text(errors="replace").splitlines():
        line = raw.strip()
        if label is not None:
            if line == "bench-crypt-end":
                snaps[label] = parse_snapshot(body)
                label, body = None, []
            else:
                body.append(line)
            continue
        if line.startswith("bench-crypt "):
            label = line.split(" ", 2)[1]
            if line.endswith(" unreadable"):
                snaps[label] = None
                label = None
            continue
        m = STEP.match(line)
        if m:
            steps.append((m[1], int(m[2])))
    return steps, snaps


def sub(after, before, key):
    a = after["tallies"].get(key, (0, 0, 0, 0))
    b = before["tallies"].get(key, (0, 0, 0, 0))
    return tuple(x - y for x, y in zip(a[:3], b[:3]))


def step_costs(before, after):
    crypt_ns = 0
    for (what, way) in after["tallies"]:
        if what.startswith("disk ") or what in CIPHER_WHATS:
            crypt_ns += sub(after, before, (what, way))[2]
    d_calls, d_bytes, d_ns = sub(after, before, ("data", "open"))
    reopens = after["cache"][2] - before["cache"][2]
    save1 = d_ns * reopens / d_calls if d_calls else 0
    return {
        "crypt_ms": crypt_ns / 1e6,
        "open_mib": d_bytes / MIB,
        "open_calls": d_calls,
        "reopens": reopens,
        "save1_ms": min(save1, d_ns) / 1e6,
        "ns_per_mib": d_ns / (d_bytes / MIB) if d_bytes else 0,
    }


def loads(path):
    """The 1-minute load average from each `uptime` line of load.txt: (at start, at end)."""
    found = [float(line.split("load average:")[1].split(",")[0])
             for line in (path / "load.txt").read_text().splitlines() if "load average:" in line]
    return (found[0] if found else None, found[-1] if len(found) > 1 else None)


def speeds(first, last):
    """ns per MiB and MiB/s over the whole run, for each cipher way that moved bytes."""
    out = []
    for key in sorted(last["tallies"]):
        what, way = key
        if what.startswith("dataset "):
            continue
        calls, nbytes, ns = sub(last, first, key)
        if nbytes > 0 and ns > 0:
            per_mib = ns / (nbytes / MIB)
            out.append(f"{what} {way} {nbytes / MIB:.0f} MiB {per_mib:,.0f} ns/MiB = {1e9 / per_mib:.0f} MiB/s")
    return out


def variant_of(path):
    return "sealed" if "bench-sealed" in path.name else "plain"


def main(paths, before_sha=None):
    rows = {}  # (sha, variant, step) -> list of dicts
    shas = []
    problems = []
    for p in map(Path, paths):
        if not (p / "clean.log").exists():
            problems.append(f"{p.name}: no clean.log")
            continue
        variant = variant_of(p)
        steps, snaps = parse_run(p)
        load_start, load_end = loads(p)
        loaded = load_start is None or load_start > LOAD_LIMIT
        mark = f"  LOADED: started above load {LOAD_LIMIT:g}" if loaded else ""
        sha = (p / "sha").read_text().strip()
        if sha not in shas:
            shas.append(sha)
        print(f"{p.name}: sha {sha} load {load_start} -> {load_end}{mark}")
        print(f"  steps {' '.join(f'{s}={ms / 1000:.1f}s' for s, ms in steps)}")
        if any(v is None for v in snaps.values()) or "start" not in snaps:
            problems.append(f"{p.name}: /sys/storage/crypt unreadable")
            continue
        labels = sorted(set().union(*(s["datasets"] for s in snaps.values() if s)))
        disk = sorted({w for s in snaps.values() if s for (w, _) in s["tallies"] if w.startswith("disk ")})
        print(f"  {', '.join(disk) or 'disk none'}; {'; '.join(labels)}")
        sealed_home = any(SEALED_HOME in s["datasets"] for s in snaps.values() if s)
        if (variant == "sealed") != sealed_home:
            problems.append(f"{p.name}: {variant} run, but the home is {'sealed' if sealed_home else 'not sealed'}")
            continue
        before = snaps["start"]
        last = before
        for step, ms in steps:
            after = snaps.get(step)
            if after is None:
                break
            costs = step_costs(before, after)
            costs["wall_ms"] = ms
            costs["loaded"] = loaded
            rows.setdefault((sha, variant, step), []).append(costs)
            before = last = after
        for line in speeds(snaps["start"], last):
            print("  " + line)
    # Medians over the boots that started quiet; over all of them, said so, when none did.
    med = {}
    for k, v in rows.items():
        quiet = [r for r in v if not r["loaded"]]
        use = quiet or v
        med[k] = {f: statistics.median(r[f] for r in use) for f in use[0] if f != "loaded"}
        med[k]["n"] = len(use)
        if not quiet:
            problems.append(f"{k[0]} {k[1]} {k[2]}: every boot started above load {LOAD_LIMIT:g}; its medians are not a baseline")
    for sha in shas:
        print()
        print(f"{sha}")
        print(f"{'variant':7} {'step':8} {'n':>2} {'wall s':>8} {'crypt s':>8} {'share':>6} {'open MiB':>9}"
              f" {'opens':>8} {'reopens':>8} {'save1 s':>8} {'ns/MiB':>10}")
        for variant in ("plain", "sealed"):
            for step in STEPS:
                m = med.get((sha, variant, step))
                if m is None:
                    continue
                share = m["crypt_ms"] / m["wall_ms"] if m["wall_ms"] else 0
                print(f"{variant:7} {step:8} {m['n']:>2} {m['wall_ms'] / 1000:8.1f} {m['crypt_ms'] / 1000:8.1f}"
                      f" {share:6.0%} {m['open_mib']:9.0f} {m['open_calls']:8.0f} {m['reopens']:8.0f}"
                      f" {m['save1_ms'] / 1000:8.1f} {m['ns_per_mib']:10.0f}")
        for step in STEPS:
            p, q = med.get((sha, "plain", step)), med.get((sha, "sealed", step))
            if p and q:
                print(f"{step}: sealed - plain wall {(q['wall_ms'] - p['wall_ms']) / 1000:+.1f} s,"
                      f" crypt {(q['crypt_ms'] - p['crypt_ms']) / 1000:+.1f} s")
    if len(shas) == 2:
        b = next((x for x in shas if before_sha and x.startswith(before_sha)), shas[0])
        a = shas[1] if b == shas[0] else shas[0]
        print()
        print(f"before {b} -> after {a} (medians)")
        print(f"{'variant':7} {'step':8} {'wall before':>11} {'after':>7} {'change':>7}"
              f" {'crypt before':>12} {'after':>7} {'opens':>13} {'ns/MiB':>19}")
        for variant in ("plain", "sealed"):
            for step in STEPS:
                x, y = med.get((b, variant, step)), med.get((a, variant, step))
                if not (x and y):
                    continue
                change = (y["wall_ms"] - x["wall_ms"]) / x["wall_ms"] if x["wall_ms"] else 0
                print(f"{variant:7} {step:8} {x['wall_ms'] / 1000:11.1f} {y['wall_ms'] / 1000:7.1f} {change:+7.0%}"
                      f" {x['crypt_ms'] / 1000:12.1f} {y['crypt_ms'] / 1000:7.1f}"
                      f" {x['open_calls']:6.0f}->{y['open_calls']:<6.0f}"
                      f" {x['ns_per_mib']:9.0f}->{y['ns_per_mib']:<9.0f}")
    for why in problems:
        print("PROBLEM:", why)
    return 1 if problems else 0


if __name__ == "__main__":
    args = sys.argv[1:]
    before = None
    if args[:1] == ["--before"]:
        before, args = args[1], args[2:]
    sys.exit(main(args, before))
