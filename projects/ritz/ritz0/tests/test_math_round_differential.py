"""Differential check of ritzlib.math.round against correctly rounded oracles.

Each case is a small Ritz program that reads raw f64 inputs from stdin and
writes the result bits; the test compares them with CPython's `math` (glibc)
for the operations glibc rounds correctly, and with exact `Fraction`
arithmetic where it does not. glibc 2.43's `cbrt` is *not* correctly rounded
(`cbrt(27)` returns 3.0000000000000004), so `cbrt` is checked against the
nearest float computed exactly; `fma` overflow is checked against the exact
`Fraction` result because CPython raises on it.

The suite runs a few hundred cases per function. For the ticket's million-case
sweep, run this file directly:

    RZ_MATH_DIFF_CASES=1000000 python3 -m pytest \
        projects/ritz/ritz0/tests/test_math_round_differential.py -q
"""

import math
import os
import random
import struct
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pytest

RITZ_ROOT = Path(__file__).resolve().parents[2]
CASES = int(os.environ.get("RZ_MATH_DIFF_CASES", "300"))

TEMPLATE = r"""import ritzlib.math.round {{ {funcs} }}
import ritzlib.sys {{ sys_read, sys_write }}

fn bits_of(x: f64) -> u64
    var v: f64 = x
    *(@&v as *u64)

fn from_bits(b: u64) -> f64
    var v: f64 = 0.0
    *(@&v as *u64) = b
    v

fn read_exact(fd: i32, p: *u8, n: i64) -> i64
    var got: i64 = 0
    while got < n
        let k: i64 = sys_read(fd, p + got, n - got)
        if k <= 0
            return got
        got += k
    got

fn main() -> i32
    var ib: [24]u8
    var ob: [16]u8
    loop
        let got_bytes: i64 = read_exact(0, @ib[0], {nbytes})
        if got_bytes < {nbytes}
            break
{loads}
{compute}
        sys_write(1, @ob[0], {outbytes})
    0
"""

# function -> (arg count, Ritz expression). frexp/modf return a struct and
# write two words.
FUNCS = {
    "trunc": (1, "trunc(x)"),
    "floor": (1, "floor(x)"),
    "ceil": (1, "ceil(x)"),
    "round": (1, "round(x)"),
    "round_half_even": (1, "round_half_even(x)"),
    "ulp": (1, "ulp(x)"),
    "nextafter": (2, "nextafter(x, y)"),
    "fmod": (2, "fmod(x, y)"),
    "remainder": (2, "remainder(x, y)"),
    "hypot": (2, "hypot(x, y)"),
    "cbrt": (1, "cbrt(x)"),
    "ldexp": (2, "ldexp(x, n)"),
    "fma": (3, "fma(x, y, z)"),
    "frexp": (1, "frexp(x)"),
    "modf": (1, "modf(x)"),
}
STRUCT2 = frozenset({"frexp", "modf"})


def is_nan_bits(q):
    return (q & 0x7FF0000000000000) == 0x7FF0000000000000 and (
        q & 0xFFFFFFFFFFFFF) != 0


def f64_bits(x):
    return struct.unpack("<Q", struct.pack("<d", x))[0]


def bits_f64(q):
    return struct.unpack("<d", struct.pack("<Q", q))[0]


def exact_cbrt(x):
    """The correctly rounded cube root (glibc 2.43's cbrt is not)."""
    if math.isnan(x):
        return math.nan
    if math.isinf(x) or x == 0.0:
        return x
    sign = -1.0 if x < 0.0 else 1.0
    a = Fraction(abs(x))
    from decimal import Decimal, getcontext
    getcontext().prec = 90
    c = float(Decimal(abs(x)) ** (Decimal(1) / Decimal(3)))

    def dist(v):
        fv = Fraction(v)
        return abs(fv * fv * fv - a)

    best = min((c, math.nextafter(c, -math.inf),
                math.nextafter(c, math.inf)), key=dist)
    return sign * best


def oracle(name, args):
    x = args[0]
    if name == "trunc":
        if math.isnan(x) or math.isinf(x):
            return x
        r = -float(math.floor(-x)) if x < 0 else float(math.floor(x))
        return math.copysign(0.0, x) if r == 0.0 else r
    if name == "floor":
        return x if (math.isnan(x) or math.isinf(x) or x == 0.0) else float(math.floor(x))
    if name == "ceil":
        if math.isnan(x) or math.isinf(x) or x == 0.0:
            return x
        r = float(math.ceil(x))
        return math.copysign(0.0, x) if r == 0.0 else r
    if name == "round":
        if math.isnan(x) or math.isinf(x) or abs(x) >= 2.0 ** 52:
            return x
        return math.copysign(float(math.floor(abs(x) + 0.5)), x)
    if name == "round_half_even":
        if math.isnan(x) or math.isinf(x):
            return x
        r = float(round(x))
        return math.copysign(0.0, x) if r == 0.0 else r
    if name == "nextafter":
        return math.nextafter(x, args[1])
    if name == "ulp":
        return math.ulp(x)
    if name == "fmod":
        try:
            return math.fmod(x, args[1])
        except ValueError:
            return math.nan
    if name == "remainder":
        try:
            return math.remainder(x, args[1])
        except ValueError:
            return math.nan
    if name == "hypot":
        return math.hypot(x, args[1])
    if name == "cbrt":
        return exact_cbrt(x)
    if name == "ldexp":
        try:
            return math.ldexp(x, args[1])
        except OverflowError:
            return math.copysign(math.inf, x)
    if name == "fma":
        try:
            return math.fma(x, args[1], args[2])
        except OverflowError:
            exact = Fraction(x) * Fraction(args[1]) + Fraction(args[2])
            return math.copysign(math.inf, 1.0 if exact > 0 else -1.0)
    if name == "frexp":
        return math.frexp(x)
    if name == "modf":
        frac, integral = math.modf(x)
        return frac, integral
    raise KeyError(name)


def gen_inputs(rng, n):
    edges = [
        0.0, -0.0, 1.0, -1.0, 0.5, -0.5, 1.5, -1.5, 2.5, -2.5, 3.5, -3.5,
        math.inf, -math.inf, math.nan, -math.nan,
        float.fromhex("0x1p-1074"), float.fromhex("-0x1p-1074"),
        float.fromhex("0x1p-1022"), float.fromhex("0x1.fffffffffffffp1023"),
        2.0 ** 52, 2.0 ** 52 + 1.0, 2.0 ** 51 + 0.5, -2.0 ** 52, 5.0, 2.0, 3.0,
    ]
    out = list(edges)
    for _ in range(n):
        kind = rng.getrandbits(3)
        if kind == 1:
            q = (rng.getrandbits(52) | (rng.randrange(1, 2047) << 52)
                 | (rng.getrandbits(1) << 63))
        elif kind == 2:
            q = rng.getrandbits(52) | (rng.getrandbits(1) << 63)
        else:
            q = rng.getrandbits(64)
        out.append(bits_f64(q))
    return out


def cases_for(name, inputs):
    nargs = FUNCS[name][0]
    rng = random.Random(0x99)
    special_y = [0.0, -0.0, math.inf, -math.inf, math.nan, 2.0, -2.0, 3.0,
                 0.5, 5.0, 1e300, 1e-300, float.fromhex("0x1p-1074")]
    for i, x in enumerate(inputs):
        if nargs == 1:
            args = (x,)
        elif name == "ldexp":
            args = (x, rng.randrange(-1150, 1150))
        elif nargs == 2:
            y = (special_y[i % len(special_y)] if i % 3 == 0
                 else inputs[(i * 7 + 1) % len(inputs)])
            args = (x, y)
        else:
            args = (x, inputs[(i * 7 + 1) % len(inputs)],
                    inputs[(i * 13 + 5) % len(inputs)])
        try:
            expected = oracle(name, args)
        except (ValueError, OverflowError):
            expected = math.nan
        yield args, expected


def build_and_run(name, cases, tmp_path):
    nargs = FUNCS[name][0]
    nbytes = 8 * nargs
    loads = "        let x: f64 = from_bits(*(@ib[0] as *u64))"
    if nargs >= 2:
        if name == "ldexp":
            loads += "\n        let n: i64 = *(@ib[8] as *i64)"
        else:
            loads += "\n        let y: f64 = from_bits(*(@ib[8] as *u64))"
    if nargs >= 3:
        loads += "\n        let z: f64 = from_bits(*(@ib[16] as *u64))"
    if name in STRUCT2:
        outbytes = 16
        if name == "frexp":
            compute = ("        let r = frexp(x)\n"
                       "        *(@ob[0] as *u64) = bits_of(r.frac)\n"
                       "        *(@ob[8] as *u64) = r.exp as u64")
        else:
            compute = ("        let r = modf(x)\n"
                       "        *(@ob[0] as *u64) = bits_of(r.integral)\n"
                       "        *(@ob[8] as *u64) = bits_of(r.fractional)")
    else:
        outbytes = 8
        compute = (f"        let r: f64 = {FUNCS[name][1]}\n"
                   "        *(@ob[0] as *u64) = bits_of(r)")
    src = TEMPLATE.format(funcs=name, nbytes=nbytes, outbytes=outbytes,
                          loads=loads, compute=compute)
    pkg = tmp_path / f"mathdiff_{name}"
    (pkg / "src").mkdir(parents=True)
    (pkg / "src" / "main.ritz").write_text(src)
    (pkg / "ritz.toml").write_text(
        f'[package]\nname = "mathdiff_{name}"\nversion = "0.1.0"\n')
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    build = subprocess.run(
        [sys.executable, str(RITZ_ROOT / "build.py"), "build", str(pkg),
         "--compiler", "ritz0"],
        cwd=str(RITZ_ROOT), env=env, capture_output=True, text=True, timeout=600)
    assert build.returncode == 0, (
        f"building the {name} probe failed:\n{build.stdout[-3000:]}\n"
        f"{build.stderr[-3000:]}")
    exe = pkg / "build" / "debug" / f"mathdiff_{name}"
    payload = b"".join(pack_args(name, a) for a, _ in cases)
    run = subprocess.run([str(exe)], input=payload, capture_output=True, timeout=600)
    return run.stdout, run.returncode


def pack_args(name, args):
    if name == "ldexp":
        return struct.pack("<d", args[0]) + struct.pack("<q", args[1])
    return b"".join(struct.pack("<d", a) for a in args)


def check(name, out, cases):
    width = 16 if name in STRUCT2 else 8
    assert len(out) == len(cases) * width, (
        f"{name}: got {len(out)} result bytes for {len(cases)} cases")
    for i, (args, expected) in enumerate(cases):
        chunk = out[i * width:(i + 1) * width]
        got = struct.unpack("<Q", chunk[0:8])[0]
        if name in STRUCT2:
            got2 = struct.unpack("<Q", chunk[8:16])[0]
            if name == "frexp":
                exp1 = f64_bits(expected[0])
                exp2 = struct.unpack("<Q", struct.pack("<q", expected[1]))[0]
            else:
                exp1 = f64_bits(expected[1])
                exp2 = f64_bits(expected[0])
            ok = (got == exp1 or (is_nan_bits(got) and is_nan_bits(exp1))) and (
                got2 == exp2 or (is_nan_bits(got2) and is_nan_bits(exp2)))
            assert ok, f"{name}({args}): got ({bits_f64(got)}, {got2}), wanted {expected}"
        else:
            exp = f64_bits(expected)
            if is_nan_bits(got) and is_nan_bits(exp):
                continue
            assert got == exp, (
                f"{name}({args}): got {bits_f64(got)!r} ({got:#x}), "
                f"wanted {expected!r} ({exp:#x})")


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(FUNCS))
def test_math_round_matches_the_oracle(name, tmp_path):
    rng = random.Random(0x5225)
    inputs = gen_inputs(rng, CASES)
    cases = list(cases_for(name, inputs))
    out, rc = build_and_run(name, cases, tmp_path)
    assert rc == 0, f"{name} probe exited {rc}"
    check(name, out, cases)
