#!/bin/bash
# Golden test for tokencheck (examples/tier2_stdlib/86_token_check):
# ritzlib.ct's ct_eq, over the fixed candidates and over a TOKEN argument.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./tokencheck linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

# run WANT_RC WANT_STDOUT WANT_STDERR ARGS...
run() {
    local want_rc="$1" want_out="$2" want_err="$3"
    shift 3
    local out err rc
    out=$(./tokencheck "$@" 2>"$T"/err); rc=$?
    err=$(cat "$T"/err)
    [[ "$rc" == "$want_rc" ]]   || fail "tokencheck $*: exit $rc, want $want_rc"
    [[ "$out" == "$want_out" ]] || fail "tokencheck $*: stdout
--- got ---
$out
--- want ---
$want_out"
    [[ "$err" == "$want_err" ]] || fail "tokencheck $*: stderr '$err', want '$want_err'"
}

run 0 'the secret: accepted
one byte short: rejected
one byte long: rejected
last byte wrong: rejected
first byte wrong: rejected
wrong case: rejected
empty: rejected
no password, empty answer: accepted
no password, any answer: rejected' ''

run 0 accepted '' s3cr3t-t0ken-42
run 1 rejected '' s3cr3t-t0ken-4
run 1 rejected '' s3cr3t-t0ken-42x
run 1 rejected '' ''
run 2 '' 'usage: tokencheck [TOKEN]' a b

echo "tokencheck: all cases passed"
