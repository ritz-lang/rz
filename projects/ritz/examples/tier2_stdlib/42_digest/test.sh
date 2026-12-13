#!/bin/bash
# Golden tests for digest (examples/tier2_stdlib/42_digest): ritzlib.crc32,
# ritzlib.sha256 and ritzlib.siphash. The expected values are zlib's
# crc32, hashlib's sha256, and reference CRC-32C and SipHash
# implementations; "123456789" is the CRC catalogue's check input, and the
# empty message's siphash24 is the SipHash paper's first vector.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./digest linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

# expect <want-exit> <want-stdout> <want-stderr> -- args...
expect() {
    local want_rc="$1" want_out="$2" want_err="$3"; shift 4
    local out err rc
    out=$(./digest "$@" 2>"$T"/err); rc=$?
    err=$(cat "$T"/err)
    [[ "$rc" == "$want_rc" ]]   || fail "digest $*: exit $rc, want $want_rc"
    [[ "$out" == "$want_out" ]] || fail "digest $*: stdout
--- got ---
$out
--- want ---
$want_out"
    [[ "$err" == "$want_err" ]] || fail "digest $*: stderr '$err', want '$want_err'"
}

# --- the empty message ---
expect 0 'piece 0: 0 bytes, crc32 00000000
message: 0 bytes
crc32: 00000000
crc32 streamed, combined: agree, streamed, one-shot: agree
crc32c: 00000000
crc32c streamed, one-shot: agree
sha256: e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
sha256 digest bytes: e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
siphash24: 726fdb47dd0e0e31
siphash13: abac0158050fc4dc
siphash13 seed 42: fbfd451dabc409af' "" -- ""

# --- the CRC check input: crc32 cbf43926, crc32c e3069283 ---
expect 0 'piece 0: 9 bytes, crc32 cbf43926
message: 9 bytes
crc32: cbf43926
crc32 streamed, combined: agree, streamed, one-shot: agree
crc32c: e3069283
crc32c streamed, one-shot: agree
sha256: 15e2b0d3c33891ebb0f1ef609ec419420c20e320ce94c65fbc8c3312448eb225
sha256 digest bytes: 15e2b0d3c33891ebb0f1ef609ec419420c20e320ce94c65fbc8c3312448eb225
siphash24: ca60fc96020efefd
siphash13: f3c7afb338b5c3ee
siphash13 seed 42: 58e663e71a527b2a' "" -- 123456789

# --- pieces, an empty one among them: every split gives one answer ---
expect 0 'piece 0: 2 bytes, crc32 9e83486d
piece 1: 1 bytes, crc32 06b9df6f
piece 2: 0 bytes, crc32 00000000
piece 3: 2 bytes, crc32 7d90298b
message: 5 bytes
crc32: 8587d865
crc32 streamed, combined: agree, streamed, one-shot: agree
crc32c: c450d697
crc32c streamed, one-shot: agree
sha256: 36bbe50ed96841d10443bcb670d6554f0a34b761be67ec9c4a8ad2c0c44ca42c
sha256 digest bytes: 36bbe50ed96841d10443bcb670d6554f0a34b761be67ec9c4a8ad2c0c44ca42c
siphash24: a74563e1ea79b873
siphash13: 53ace3f1f252f978
siphash13 seed 42: 25c6285f14e1b7cc' "" -- ab c "" de
expect 0 'piece 0: 5 bytes, crc32 8587d865
message: 5 bytes
crc32: 8587d865
crc32 streamed, combined: agree, streamed, one-shot: agree
crc32c: c450d697
crc32c streamed, one-shot: agree
sha256: 36bbe50ed96841d10443bcb670d6554f0a34b761be67ec9c4a8ad2c0c44ca42c
sha256 digest bytes: 36bbe50ed96841d10443bcb670d6554f0a34b761be67ec9c4a8ad2c0c44ca42c
siphash24: a74563e1ea79b873
siphash13: 53ace3f1f252f978
siphash13 seed 42: 25c6285f14e1b7cc' "" -- abcde

# --- a message past one 64-byte SHA-256 block, in pieces that straddle it ---
long_a=$(printf 'x%.0s' {1..50})
long_b=$(printf 'y%.0s' {1..90})
expect 0 'piece 0: 50 bytes, crc32 ac628a03
piece 1: 90 bytes, crc32 8c833662
message: 140 bytes
crc32: 0a23db41
crc32 streamed, combined: agree, streamed, one-shot: agree
crc32c: 1eaf4709
crc32c streamed, one-shot: agree
sha256: c39fc2c13a569de123c151daa72c519fc6266e91c0001bbd74e60b6b54a38f89
sha256 digest bytes: c39fc2c13a569de123c151daa72c519fc6266e91c0001bbd74e60b6b54a38f89
siphash24: bfec69ddb074c2ee
siphash13: 8eaeb2df69d38bf3
siphash13 seed 42: 7a95578475d138ba' "" -- "$long_a" "$long_b"

expect 0 'piece 0: 43 bytes, crc32 414fa339
message: 43 bytes
crc32: 414fa339
crc32 streamed, combined: agree, streamed, one-shot: agree
crc32c: 22620404
crc32c streamed, one-shot: agree
sha256: d7a8fbb307d7809469ca9abcb0082e4f8d5651e46d3cdb762d02d0bf37c9e592
sha256 digest bytes: d7a8fbb307d7809469ca9abcb0082e4f8d5651e46d3cdb762d02d0bf37c9e592
siphash24: 52276105dc1f6fe4
siphash13: 9bd930430f05b1ce
siphash13 seed 42: 9c1946684dc29c56' "" -- "The quick brown fox jumps over the lazy dog"

# --- usage ---
expect 2 "" "usage: digest PIECE..." --

echo "digest: all cases passed"
