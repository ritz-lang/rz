#!/bin/bash
# Golden test for floatdemo (examples/tier2_stdlib/69_float): ritzlib.float's
# parsing, shortest round-trip formatting, bits and decompose. The expected
# text is Python's float() and repr() digits laid out as ECMAScript's
# Number#toString, which is the layout format_f64 documents.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./floatdemo linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want=$(cat <<'WANT'
== parse_f64 ==
"0.1": 0.1 bits 0x3fb999999999999a
"-0": -0 bits 0x8000000000000000
"+2.5e2": 250 bits 0x406f400000000000
".5": 0.5 bits 0x3fe0000000000000
"5.": 5 bits 0x4014000000000000
"1E-3": 0.001 bits 0x3f50624dd2f1a9fc
"9007199254740993": 9007199254740992 bits 0x4340000000000000
"0.30000000000000004": 0.30000000000000004 bits 0x3fd3333333333334
"4.9e-324": 5e-324 bits 0x1
"2.4703282292062328e-324": 5e-324 bits 0x1
"1e-400": 0 bits 0x0
"-1e-400": -0 bits 0x8000000000000000
"1.7976931348623157e308": 1.7976931348623157e+308 bits 0x7fefffffffffffff
"1.7976931348623158e308": 1.7976931348623157e+308 bits 0x7fefffffffffffff
"1.7976931348623159e308": inf bits 0x7ff0000000000000
"1e99999999999": inf bits 0x7ff0000000000000
"INF": inf bits 0x7ff0000000000000
"-Infinity": -inf bits 0xfff0000000000000
"nan": nan bits 0x7ff8000000000000
"-NaN": nan bits 0xfff8000000000000
"": error: empty float text
"-": error: `-` is not a float
"abc": error: `abc` is not a float
" 1": error: ` 1` is not a float
"1 ": error: `1 ` is not a float
"1e": error: `1e` is not a float
"1e+": error: `1e+` is not a float
"1.2.3": error: `1.2.3` is not a float
"0x10": error: `0x10` is not a float
"--1": error: `--1` is not a float
"e5": error: `e5` is not a float
".": error: `.` is not a float
"infin": error: `infin` is not a float
== format_f64 ==
1: 1 (round-trips: yes)
100: 100 (round-trips: yes)
0.1 + 0.2: 0.30000000000000004 (round-trips: yes)
1 / 3: 0.3333333333333333 (round-trips: yes)
-123.456: -123.456 (round-trips: yes)
1e20: 100000000000000000000 (round-trips: yes)
1e21: 1e+21 (round-trips: yes)
0.000001: 0.000001 (round-trips: yes)
1.5e-7: 1.5e-7 (round-trips: yes)
2^53: 9007199254740992 (round-trips: yes)
-0: -0 (round-trips: yes)
min subnormal: 5e-324 (round-trips: yes)
max: 1.7976931348623157e+308 (round-trips: yes)
inf: inf (round-trips: yes)
-inf: -inf (round-trips: yes)
nan: nan (round-trips: yes)
== bits ==
float_bits(1.0) = 0x3ff0000000000000
float_bits(-2.5) = 0xc004000000000000
float_from_bits(0x400921fb54442d18) = 3.141592653589793
float_from_bits(0x8000000000000000) = -0
float_from_bits(0x7ff0000000000000) = inf
float_from_bits(0x10000000000000) = 2.2250738585072014e-308
nan payload 0x7ff8000000000123 survives: yes
== decompose ==
123.456: finite, negative: no, zero: no, digits "123456" (count 6), exponent 2
-0: finite, negative: yes, zero: yes, digits "" (count 0), exponent 0
1e21: finite, negative: no, zero: no, digits "1" (count 1), exponent 21
min subnormal: finite, negative: no, zero: no, digits "5" (count 1), exponent -324
-inf: infinite, negative: yes
inf: infinite, negative: no
nan: NaN
WANT
)

out=$(./floatdemo 2>"$T"/err </dev/null); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]] || fail "floatdemo: exit $rc, want 0"
[[ -z "$err" ]] || fail "floatdemo: stderr '$err', want none"
[[ "$out" == "$want" ]] || fail "floatdemo: stdout
--- got ---
$out
--- want ---
$want"

echo "floatdemo: all cases passed"
