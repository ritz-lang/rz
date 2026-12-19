#!/bin/bash
# Golden test for ucat (examples/tier2_stdlib/90_unicode_categories):
# ritzlib.unicode_categories' GeneralCategory and its abbreviations.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./ucat linked to that compiler's build. The categories agree with
# Python's unicodedata for Unicode 16.0.0.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

# check NAME WANT_FILE ARGS...: stdout matches WANT_FILE, exit 0, no stderr.
check() {
    local name="$1" want="$2"
    shift 2
    ./ucat "$@" > "$T"/got 2> "$T"/err; local rc=$?
    [[ "$rc" == 0 ]] || fail "ucat $name: exit $rc, want 0"
    diff -u "$want" "$T"/got || fail "ucat $name: stdout differs (- want, + got)"
    [[ -s "$T"/err ]] && fail "ucat $name: stderr '$(cat "$T"/err)', want nothing"
}

cat > "$T"/sample <<'WANT'
U+0041  A  Lu  letter
U+00E9  é  Ll  letter
U+0301  ́  Mn  mark
U+65E5  日  Lo  letter
U+0037  7  Nd  number
U+0663  ٣  Nd  number
U+216B  Ⅻ  Nl  number
U+0028  (  Ps  punctuation
U+00BF  ¿  Po  punctuation
U+0029  )  Pe  punctuation
U+0024  $  Sc  symbol
U+20AC  €  Sc  symbol
U+1F600  😀  So  symbol
U+00A0     Zs  separator
U+00AD     Cf  other
letter: 3
mark: 1
number: 3
punctuation: 3
symbol: 3
separator: 1
other: 1
WANT
check sample "$T"/sample

# Arguments instead of the sample; a tab is a control (Cc), shown blank.
cat > "$T"/args <<'WANT'
U+0061  a  Ll  letter
U+0020     Zs  separator
U+0062  b  Ll  letter
U+0009     Cc  other
U+002D  -  Pd  punctuation
U+0031  1  Nd  number
U+00BD  ½  No  number
letter: 2
number: 2
punctuation: 1
separator: 1
other: 1
WANT
check args "$T"/args "a b"$'\t' "-1½"

echo "ucat: all cases passed"
