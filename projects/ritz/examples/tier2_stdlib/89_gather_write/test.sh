#!/bin/bash
# Golden test for gatherwrite (examples/tier2_stdlib/89_gather_write):
# ritzlib.iovec's IoVecBuilder, its gather write and its two limits.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./gatherwrite linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

# The response's lines end in CRLF, byte for byte; the report's in LF.
printf 'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 23\r\n\r\nHello from one writev.\n' > "$T"/want
printf '\n-- 9 entries, 88 bytes\n' >> "$T"/want
printf 'static entries: 32 fit, then too many entries\n' >> "$T"/want
printf 'copied quarters of the pool: 4 fit, then the pool is full\n' >> "$T"/want
printf 'limits: 32 entries, 512 pool bytes\n' >> "$T"/want

./gatherwrite > "$T"/got 2> "$T"/err; rc=$?
[[ "$rc" == 0 ]] || fail "gatherwrite: exit $rc, want 0"
cmp -s "$T"/want "$T"/got || fail "gatherwrite: stdout differs
$(diff <(od -c "$T"/want) <(od -c "$T"/got))"
[[ -s "$T"/err ]] && fail "gatherwrite: stderr '$(cat "$T"/err)', want nothing"

# A device that takes no bytes: write_all's error reaches the caller.
if [[ -w /dev/full ]]; then
    ./gatherwrite > /dev/full 2> "$T"/err; rc=$?
    [[ "$rc" == 1 ]] || fail "gatherwrite > /dev/full: exit $rc, want 1"
    want_err='gatherwrite: writing the response: No space left on device'
    [[ "$(cat "$T"/err)" == "$want_err" ]] \
        || fail "gatherwrite > /dev/full: stderr '$(cat "$T"/err)', want '$want_err'"
fi

echo "gatherwrite: all cases passed"
