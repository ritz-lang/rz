#!/bin/bash
# Golden test for suggestdemo (examples/tier2_stdlib/62_suggest):
# ritzlib.suggest. The distances are the optimal-string-alignment ones and
# the "Did you mean" picks are CPython 3.14's (_suggestions._generate_suggestions).
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./suggestdemo linked to that compiler's build, so passing here under every
# stage means ritz0 and ritz1 builds agree on every case below.
set -uo pipefail
# Scratch from mktemp -d, removed only by this trap: gates share /tmp,
# so a fixed /tmp name is shared with every other gate.
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want=$(cat <<'EOF'
edit_distance kitten sitting (max 10): 3
edit_distance kitten sitting (max 2): over the limit
edit_distance ab ba (max 10): 1
edit_distance café cafe (max 10): 2
edit_distance_chars café cafe (max 10): 1
edit_distance 日本 本日 (max 10): 4
edit_distance_chars 日本 本日 (max 10): 1
closest colr (max 2): color
closest color (max 2): colour
closest zzz (max 2): none
closest lne (max 2): len
closest_cpython lne: none
NameError: name 'prnt' is not defined. Did you mean: 'print'?
NameError: name 'Print' is not defined. Did you mean: 'print'?
NameError: name 'PRINT' is not defined
NameError: name 'rnage' is not defined. Did you mean: 'range'?
NameError: name 'xyz' is not defined
AttributeError: 'list' object has no attribute 'apend'. Did you mean: 'append'?
AttributeError: 'list' object has no attribute 'revers'. Did you mean: 'reverse'?
AttributeError: 'list' object has no attribute 'cnt'
EOF
)

out=$(./suggestdemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "suggestdemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "suggestdemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "suggestdemo: stderr '$err', want nothing"

echo "suggestdemo: all cases passed"
