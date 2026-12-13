#!/bin/bash
# Golden test for intopsdemo (examples/tier2_stdlib/71_int_ops): ritzlib.int_ops
# at the boundaries of i8, u8, i32, i64 and u64. The expected values are
# Python's arbitrary-precision answers to the same questions.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./intopsdemo linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want=$(cat <<'WANT'
== overflowing ==
i8 overflowing_add(127, 1) = -128, overflowed: yes
i8 overflowing_add(100, 27) = 127, overflowed: no
u8 overflowing_add(250, 10) = 4, overflowed: yes
u8 overflowing_sub(0, 1) = 255, overflowed: yes
i32 overflowing_mul(65536, 65536) = 0, overflowed: yes
i32 overflowing_sub(-2147483648, 1) = 2147483647, overflowed: yes
i64 overflowing_add(9223372036854775807, 1) = -9223372036854775808, overflowed: yes
u64 overflowing_mul(4294967296, 4294967296) = 0, overflowed: yes
u64 overflowing_mul(4294967295, 4294967297) = 18446744073709551615, overflowed: no
== checked ==
i8 checked_add(100, 27) = 127
i8 checked_add(100, 28) = None
u8 checked_sub(4, 3) = 1
u8 checked_sub(3, 4) = None
i32 checked_mul(46340, 46340) = 2147395600
i32 checked_mul(46341, 46341) = None
i64 checked_sub(-9223372036854775807, 1) = -9223372036854775808
i64 checked_sub(-9223372036854775808, 1) = None
u64 checked_add(18446744073709551614, 1) = 18446744073709551615
u64 checked_add(18446744073709551615, 1) = None
== division ==
i32 checked_div(7, 0) = None
i32 checked_rem(7, 0) = None
i64 checked_div(-7, 2) = -3
i64 checked_rem(-7, 2) = -1
i8 checked_div(-128, -1) = None
i8 checked_rem(-128, -1) = None
i8 checked_div(-127, -1) = 127
i64 checked_div(-9223372036854775808, -1) = None
u8 checked_div(255, 255) = 1
u64 checked_rem(18446744073709551615, 10) = 5
== negation ==
i8 checked_neg(-128) = None
i8 checked_neg(127) = -127
u8 checked_neg(0) = 0
u8 checked_neg(1) = None
i64 checked_neg(-9223372036854775808) = None
== shifts ==
u8 checked_shl(1, 7) = 128
u8 checked_shl(3, 7) = 128
u8 checked_shl(1, 8) = None
i32 checked_shl(1, -1) = None
i32 checked_shl(1, 31) = -2147483648
i64 checked_shr(-16, 2) = -4
u64 checked_shr(18446744073709551615, 63) = 1
u64 checked_shr(18446744073709551615, 64) = None
== min, max, clamp, abs ==
i8 int_min(-5, 3) = -5
u64 int_max(0, 18446744073709551615) = 18446744073709551615
i32 int_clamp(15, 0, 10) = 10
i32 int_clamp(-3, 0, 10) = 0
i32 int_clamp(5, 0, 10) = 5
i32 int_clamp(5, 10, 0) = 10
i64 int_abs(-42) = 42
i8 checked_abs(-127) = 127
i8 checked_abs(-128) = None
u8 checked_abs(200) = 200
== parse_int ==
u8 "255" radix 10: 255
u8 "256" radix 10: number does not fit the type
i8 "-128" radix 10: -128
i8 "-129" radix 10: number does not fit the type
i8 "+127" radix 10: 127
u8 "ff" radix 16: 255
u8 "FF" radix 16: 255
i32 "777" radix 8: 511
i32 "-1010" radix 2: -10
i64 "zz" radix 36: 1295
i64 "-9223372036854775808" radix 10: -9223372036854775808
i64 "9223372036854775808" radix 10: number does not fit the type
u64 "18446744073709551615" radix 10: 18446744073709551615
u64 "ffffffffffffffff" radix 16: 18446744073709551615
u64 "10000000000000000" radix 16: number does not fit the type
u8 "-1" radix 10: invalid digit
i32 "12a" radix 10: invalid digit
i32 "129" radix 8: invalid digit
i32 " 1" radix 10: invalid digit
i32 "+-1" radix 10: invalid digit
i32 "" radix 10: no digits
i32 "-" radix 10: no digits
i32 "10" radix 1: radix outside 2..36
i32 "10" radix 37: radix outside 2..36
WANT
)

out=$(./intopsdemo 2>"$T"/err </dev/null); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]] || fail "intopsdemo: exit $rc, want 0"
[[ -z "$err" ]] || fail "intopsdemo: stderr '$err', want none"
[[ "$out" == "$want" ]] || fail "intopsdemo: stdout
--- got ---
$out
--- want ---
$want"

echo "intopsdemo: all cases passed"
