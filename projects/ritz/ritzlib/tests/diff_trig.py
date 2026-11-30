#!/usr/bin/env python3
"""Differential check: ritzlib.math.trig against the platform libm.

diff_main.ritz emits raw random inputs and this module's results, one 32-byte
record per case; this script recomputes each case with Python's `math` (which
wraps the host libm) and compares the two doubles. The pass bar is C Annex F
and the module's accuracy claim: the results agree within 1 ulp, bit for bit
on the classification of NaN and infinity.

Run through test.sh, or by hand:

    python3 diff_trig.py [cases-per-function]

The default is cheap enough to run often; a full sweep is
`python3 diff_trig.py 1000000`.
"""

import math
import os
import struct
import subprocess
import sys
import tempfile
from decimal import Decimal, Overflow, getcontext
from pathlib import Path

# A high-precision reference, used only where a result differs from libm by
# more than 1 ulp: glibc itself is not always correctly rounded (tanh is 2 ulp
# off on ~1e-5 of inputs), so the true value decides who is right.
getcontext().prec = 60

HERE = Path(__file__).resolve().parent
PROJECT_RITZ = HERE.parents[1]          # projects/ritz
ROOT = HERE.parents[3]                  # repository root
PROBE = HERE / "diff_main.ritz"

# id -> (name, libm function, takes a second argument)
FUNCS = {
    0: ("sin", math.sin, False),
    1: ("cos", math.cos, False),
    2: ("tan", math.tan, False),
    3: ("asin", math.asin, False),
    4: ("acos", math.acos, False),
    5: ("atan", math.atan, False),
    6: ("atan2", math.atan2, True),
    7: ("sinh", math.sinh, False),
    8: ("cosh", math.cosh, False),
    9: ("tanh", math.tanh, False),
    10: ("asinh", math.asinh, False),
    11: ("acosh", math.acosh, False),
    12: ("atanh", math.atanh, False),
}

MASK64 = (1 << 64) - 1


def from_bits(b):
    return struct.unpack("<d", struct.pack("<Q", b))[0]


def bits_of(x):
    return struct.unpack("<Q", struct.pack("<d", x))[0]


def order(b):
    """A monotonic key over IEEE doubles, so |a-b| is a ulp distance."""
    return (~b) & MASK64 if (b >> 63) else b | (1 << 63)


def ulp(a, b):
    return abs(order(bits_of(a)) - order(bits_of(b)))


def oracle(fn, a, b, two):
    """The libm result, or NaN where libm declares the argument a domain error
    and this module returns NaN."""
    try:
        return fn(a, b) if two else fn(a)
    except ValueError:
        return math.nan
    except OverflowError:
        # sinh overflows to the sign of its argument; cosh always to +inf.
        return math.copysign(math.inf, a) if fn is math.sinh else math.inf


def true_value(name, a):
    """The correctly rounded double nearest the true value of the hyperbolic
    function `name` at `a`, via 60-digit Decimal. None when the true value is
    not computable here (a trig function, or an exceptional argument)."""
    if not math.isfinite(a):
        return None
    try:
        d = Decimal(a)
        if name == "tanh":
            e = (2 * d).exp()
            v = (e - 1) / (e + 1)
        elif name == "sinh":
            e = d.exp()
            v = (e - 1 / e) / 2
        elif name == "cosh":
            e = d.exp()
            v = (e + 1 / e) / 2
        elif name == "asinh":
            v = (d + (d * d + 1).sqrt()).ln()
        elif name == "acosh":
            v = (d + (d * d - 1).sqrt()).ln()
        elif name == "atanh":
            v = ((1 + d).ln() - (1 - d).ln()) / 2
        else:
            return None
        return float(v)
    except (Overflow, ValueError):
        # The true magnitude overflows a double.
        if name == "cosh":
            return math.inf
        if name in ("sinh", "atanh"):
            return math.copysign(math.inf, a)
        return None


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
    with tempfile.TemporaryDirectory(prefix="trig-diff-") as tmp:
        out_path = Path(tmp) / "cases.bin"
        env = dict(os.environ, RITZ_PATH=str(PROJECT_RITZ))
        proc = subprocess.run(
            [sys.executable, str(PROJECT_RITZ / "build.py"), "run",
             str(PROBE), str(n), str(out_path)],
            cwd=str(PROJECT_RITZ), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        if proc.returncode != 0:
            print(proc.stdout[-4000:])
            print(f"diff_main failed: exit {proc.returncode}")
            return 1
        data = out_path.read_bytes()

    if len(data) % 32 != 0:
        print(f"truncated record file: {len(data)} bytes")
        return 1

    worst = {k: 0 for k in FUNCS}
    bad = {k: [] for k in FUNCS}
    count = {k: 0 for k in FUNCS}
    for off in range(0, len(data), 32):
        fid, abits, bbits, obits = struct.unpack_from("<QQQQ", data, off)
        if fid not in FUNCS:
            print(f"unknown function id {fid}")
            return 1
        name, fn, two = FUNCS[fid]
        a = from_bits(abits)
        b = from_bits(bbits)
        got = from_bits(obits)
        want = oracle(fn, a, b, two)
        count[fid] += 1
        if math.isnan(got) and math.isnan(want):
            continue
        if math.isnan(got) != math.isnan(want) or math.isinf(got) != math.isinf(want):
            bad[fid].append((a, b, got, want))
            continue
        d = ulp(got, want)
        if d > worst[fid]:
            worst[fid] = d
        if d > 1:
            # libm disagrees by more than a ulp: check against the true value.
            truth = true_value(name, a)
            if (truth is not None and not math.isnan(truth)
                    and ulp(got, truth) <= 1):
                continue
            bad[fid].append((a, b, got, want))

    failed = False
    for fid in sorted(FUNCS):
        name = FUNCS[fid][0]
        nbad = len(bad[fid])
        print(f"  {name:6s} {count[fid]:8d} cases  max {worst[fid]} ulp  "
              f"{nbad} over 1 ulp")
        if nbad:
            failed = True
            for a, b, got, want in bad[fid][:5]:
                print(f"    {name}({a!r}) got {got!r} want {want!r} "
                      f"({ulp(got, want)} ulp)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
