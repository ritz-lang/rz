#!/bin/bash
# Golden tests for search (examples/tier2_stdlib/43_search):
# ritzlib.literal_search and ritzlib.byte_search. The expected offsets are
# Python's bytes.startswith at every position, overlaps included.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./search linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

# expect <want-exit> <want-stdout> <want-stderr> -- args...
expect() {
    local want_rc="$1" want_out="$2" want_err="$3"; shift 4
    local out err rc
    out=$(./search "$@" 2>"$T"/err); rc=$?
    err=$(cat "$T"/err)
    [[ "$rc" == "$want_rc" ]]   || fail "search $*: exit $rc, want $want_rc"
    [[ "$out" == "$want_out" ]] || fail "search $*: stdout
--- got ---
$out
--- want ---
$want_out"
    [[ "$err" == "$want_err" ]] || fail "search $*: stderr '$err', want '$want_err'"
}

# n copies of a byte
rep() { printf "%$2s" "" | tr ' ' "$1"; }

# --- overlapping matches; no match; empty text ---
expect 0 'needle: 2 bytes
text: 4 bytes
  at 0
  at 1
  at 2
  matches: 3
text: 4 bytes
  matches: 0
text: 0 bytes
  matches: 0' "" -- aa aaaa xaxa ""
expect 0 'needle: 5 bytes
text: 34 bytes
  at 10
  at 25
  matches: 2' "" -- brown "the quick brown fox, the brown dog"

# --- a one-byte needle: find_byte and count_byte agree with the search,
#     past the 16-byte blocks the vector scan reads too ---
c33=$(rep c 33)
expect 0 'needle: 1 bytes
text: 6 bytes
  at 1
  at 3
  at 4
  matches: 3
  find_byte: 1, count_byte: 3
text: 68 bytes
  at 33
  at 67
  matches: 2
  find_byte: 33, count_byte: 2
text: 7 bytes
  matches: 0
  find_byte: 7, count_byte: 0' "" -- , "a,b,,c" "$c33,$c33," nocomma

# --- a needle of 16 bytes or more takes the skip loop ---
hay="$(rep h 200)needle-in-a-haystack!$(rep h 50)needle-in-a-haystack!"
expect 0 'needle: 21 bytes
text: 292 bytes
  at 200
  at 271
  matches: 2
text: 20 bytes
  matches: 0' "" -- "needle-in-a-haystack!" "$hay" "needle-in-a-haystack"

# --- repetitive text spends the verify budget and falls back to the
#     prefix-table scan, still finding the one match ---
expect 0 'needle: 18 bytes
text: 301 bytes
  at 283
  matches: 1
text: 300 bytes
  matches: 0' "" -- "$(rep a 17)b" "$(rep a 300)b" "$(rep a 300)"

# --- the empty needle matches before every byte ---
expect 0 'needle: 0 bytes
text: 3 bytes
  at 0
  at 1
  at 2
  matches: 3' "" -- "" abc

# --- usage ---
expect 2 "" "usage: search NEEDLE TEXT..." -- needle

echo "search: all cases passed"
