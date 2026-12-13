#!/bin/bash
# Golden test for bigintdemo (examples/tier2_stdlib/70_bigint): ritzlib.bigint.
# The module's spec is Python's integer semantics, so the expected values
# are Python's answers to the same expressions (divmod, >>, & | ^ ~ on
# negatives, int(text, radix)).
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./bigintdemo linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want=$(cat <<'WANT'
== constructors ==
bigint_zero() = 0: zero, zero: true, negative: false, bit_length 0
bigint_one() = 1: positive, zero: false, negative: false, bit_length 1
bigint_from_i64(i64 min) = -9223372036854775808: negative, zero: false, negative: true, bit_length 64
bigint_from_u64(u64 max) = 18446744073709551615: positive, zero: false, negative: false, bit_length 64
== powers ==
2^200 = 1606938044258990275541962092341162602522202993782792835301376
2^200 bit_length = 201
2^200 in radix 16 = 100000000000000000000000000000000000000000000000000
50! = 30414093201713378043612608166064768844377641568960512000000000000
50! in radix 36 = 4q7eyp9zizmtqt0648txt4fm720cc1s00000000000
0^0 = 1
2^-1: error: negative exponent
== radixes ==
parse "-123456789012345678901234567890" radix 10 = -123456789012345678901234567890
parse "+ff" radix 16 = 255
parse "-Zz" radix 36 = -1295
parse "11111111111111111111111111111111111111111111111111111111111111111" radix 2 = 36893488147419103231
parse "" radix 10: error: empty text is not a number
parse "-" radix 10: error: empty text is not a number
parse "12x4" radix 10: error: byte 120 is not a digit in this radix
parse "129" radix 8: error: byte 57 is not a digit in this radix
parse "10" radix 1: error: radix 1 is outside 2..36
parse "10" radix 37: error: radix 37 is outside 2..36
-255 in radix 2 = -11111111
-255 in radix 36 = -73
-255 in radix 37: error: radix 37 is outside 2..36
== arithmetic ==
a = 123456789012345678901234567890
b = -987654321
a + b = 123456789012345678900246913569
a - b = 123456789012345678902222222211
b - a = -123456789012345678902222222211
a * b = -121932631124828532112482853211126352690
-a = -123456789012345678901234567890
|b| = 987654321
clone of b = -987654321
== division ==
7 / 2:
  divmod_trunc = q 3, r 1
  divmod_floor = q 3, r 1
-7 / 2:
  divmod_trunc = q -3, r -1
  divmod_floor = q -4, r 1
7 / -2:
  divmod_trunc = q -3, r 1
  divmod_floor = q -4, r -1
-7 / -2:
  divmod_trunc = q 3, r -1
  divmod_floor = q 3, r -1
-6 / 3:
  divmod_trunc = q -2, r 0
  divmod_floor = q -2, r 0
5 / 0:
  divmod_trunc: error: division by zero
  divmod_floor: error: division by zero
50! div_trunc -1000000007 = -30414092988814727121909518312698140655490656980525913136
50! rem_trunc -1000000007 = 318608048
50! div_floor -1000000007 = -30414092988814727121909518312698140655490656980525913137
50! rem_floor -1000000007 = -681391959
50! rem_floor 0: error: division by zero
== shifts ==
1 << 100 = 1267650600228229401496703205376
1 << -1: error: negative shift
5 >> 1 = 2
-5 >> 1 = -3
-1 >> 70 = -1
-5 >> -1: error: negative shift
-3 << 130 = -4083388403051261561560495289181218537472
(-3 << 130) >> 129 = -6
== bitwise ==
12, 10: and 8, or 14, xor 6, not -13
12, -5: and 8, or -1, xor -9, not -13
-12, -5: and -16, or -1, xor 15, not 11
0, -1: and 0, or -1, xor -1, not -1
(2^70 - 1) and -2^64 = 1162144876643701751808
(2^70 - 1) xor -2^64 = -1162144876643701751809
== cmp ==
cmp(-5, 3) = less
cmp(3, -5) = greater
cmp(-5, -3) = less
cmp(42, 42) = equal
cmp(0, 0) = equal
cmp(50!, i64 max) = greater
cmp(-50!, i64 max) = less
== conversions ==
to_i64(i64 min) = -9223372036854775808
to_i64(i64 max) = 9223372036854775807
to_i64(i64 max + 1) = None
to_i64(i64 min - 1) = None
to_i64(0) = 0
to_u64(u64 max) = 18446744073709551615
to_u64(u64 max + 1) = None
to_u64(i64 max + 1) = 9223372036854775808
to_u64(-1) = None
to_u64(0) = 0
WANT
)

out=$(./bigintdemo 2>"$T"/err </dev/null); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]] || fail "bigintdemo: exit $rc, want 0"
[[ -z "$err" ]] || fail "bigintdemo: stderr '$err', want none"
[[ "$out" == "$want" ]] || fail "bigintdemo: stdout
--- got ---
$out
--- want ---
$want"

echo "bigintdemo: all cases passed"
