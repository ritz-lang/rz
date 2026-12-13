#!/bin/bash
# Golden test for regexdemo (examples/tier2_stdlib/60_regex): ritzlib.regex.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./regexdemo linked to that compiler's build, so passing here under every
# stage means ritz0 and ritz1 builds agree on every case below.
set -uo pipefail
# Scratch from mktemp -d, removed only by this trap: gates share /tmp,
# so a fixed /tmp name is shared with every other gate.
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want=$(cat <<'EOF'
captures: \(\w\+\)@\(\w\+\) in "mail bob@example now"
  whole: 5..16 "bob@example"
  groups: 2
  group 1: 5..8 "bob"
  group 2: 9..16 "example"
  group 3, past the last: none
find all: [0-9]{2,3} in "a1 b22 c333 d4444"
  4..6 "22"
  8..11 "333"
  13..16 "444"
vim a\|ab in "ab": 0..1 "a"
gnu a\|ab in "ab": 0..2 "ab"
match_at b+ in "abbbc" at 1: 1..4 "bbb"
match_at b+ in "abbbc" at 0: none
find_before o in "foo boo" before 5: 2..3 "o"
find_before o in "foo boo" before 1: none
is_match ^[a-z]+$ "hello": true
is_match ^[a-z]+$ "Hello": false
ignore case hello in "Say HeLLo": 4..9 "HeLLo"
substring cat in "concat cat catalog": 3..6 "cat"
whole word cat in "concat cat catalog": 7..10 "cat"
required literal of disk[a-z]+ exceeded: " exceeded"
empty path x*|a+: true
empty path ^x*: false
error x\(abc: at 1: E54: Unmatched \(
error ab\): at 2: E55: Unmatched \)
error a**: at 2: E61: Nested *
error [z-a]: at 2: E944: Reverse range in character class
error a{3,2}: at 1: E554: Syntax error in {...}
error ab\: at 2: Trailing backslash
EOF
)

out=$(./regexdemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]      || fail "regexdemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "regexdemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]       || fail "regexdemo: stderr '$err', want nothing"

echo "regexdemo: all cases passed"
