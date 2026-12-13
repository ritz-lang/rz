#!/bin/bash
# Golden tests for codec (examples/tier2_stdlib/40_codec): ritzlib.base64
# and ritzlib.hex. The vectors are RFC 4648 §10's and Python's base64 and
# binascii output for the same bytes.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./codec linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

# expect <want-exit> <want-stdout> <want-stderr> -- args...
expect() {
    local want_rc="$1" want_out="$2" want_err="$3"; shift 4
    local out err rc
    out=$(./codec "$@" 2>"$T"/err); rc=$?
    err=$(cat "$T"/err)
    [[ "$rc" == "$want_rc" ]]   || fail "codec $*: exit $rc, want $want_rc"
    [[ "$out" == "$want_out" ]] || fail "codec $*: stdout
--- got ---
$out
--- want ---
$want_out"
    [[ "$err" == "$want_err" ]] || fail "codec $*: stderr '$err', want '$want_err'"
}

# --- encode: RFC 4648 "foobar", and the empty string ---
expect 0 'bytes: 6
base64: Zm9vYmFy
base64url: Zm9vYmFy
base64url unpadded: Zm9vYmFy
base64 length: 8
unpadded length: 8
base64 into 16: 8 chars
base64url unpadded into 16: 8 chars
hex: 666f6f626172
HEX: 666F6F626172
hex length: 12
hex into 16: 12 chars
HEX into 16: 12 chars' "" -- encode foobar

expect 0 $'bytes: 0
base64: \nbase64url: \nbase64url unpadded: \nbase64 length: 0
unpadded length: 0
base64 into 16: 0 chars
base64url unpadded into 16: 0 chars
hex: \nHEX: \nhex length: 0
hex into 16: 0 chars
HEX into 16: 0 chars' "" -- encode ""

# --- the two alphabets differ only at 62 and 63; one byte pads to '==' ---
expect 0 'bytes: 2
base64: +/8=
base64url: -_8=
base64url unpadded: -_8
base64 length: 4
unpadded length: 3
base64 into 16: 4 chars
base64url unpadded into 16: 3 chars
hex: fbff
HEX: FBFF
hex length: 4
hex into 16: 4 chars
HEX into 16: 4 chars' "" -- encode $'\xfb\xff'

# --- too long for the 16-byte buffer: the _into forms name the size needed ---
expect 0 'bytes: 12
base64: aGVsbG8sIHdvcmxk
base64url: aGVsbG8sIHdvcmxk
base64url unpadded: aGVsbG8sIHdvcmxk
base64 length: 16
unpadded length: 16
base64 into 16: 16 chars
base64url unpadded into 16: 16 chars
hex: 68656c6c6f2c20776f726c64
HEX: 68656C6C6F2C20776F726C64
hex length: 24
hex into 16: hex output needs 24 bytes
HEX into 16: hex output needs 24 bytes' "" -- encode "hello, world"

# --- decode: each alphabet, and each refusing the other's symbols ---
expect 0 'decoded length: 6
bytes: 68693f3f3e3e
into 16: 6 bytes' "" -- unb64 'aGk/Pz4+'
expect 0 'decoded length: 6
bytes: 68693f3f3e3e
into 16: 6 bytes' "" -- unb64url 'aGk_Pz4-'
expect 1 "" "codec: invalid base64 byte 95 at offset 3" -- unb64 'aGk_Pz4-'
expect 1 "" "codec: invalid base64 byte 47 at offset 3" -- unb64url 'aGk/Pz4+'

# --- unpadded input decodes; a bigger output than the buffer is reported ---
expect 0 'decoded length: 1
bytes: 66
into 16: 1 bytes' "" -- unb64 Zg
expect 0 'decoded length: 20
bytes: 000102030405060708090a0b0c0d0e0f10111213
into 16: base64 output needs 20 bytes' "" -- unb64 AAECAwQFBgcICQoLDA0ODxAREhM=

# --- strict refuses whitespace; lenient skips it ---
expect 1 "" "codec: invalid base64 byte 32 at offset 4" -- unb64 'Zm9v YmFy'
expect 0 'decoded length: 6
bytes: 666f6f626172
into 16: 6 bytes' "" -- unb64-lenient $'Zm9v\nYmFy\n'

# --- every other base64 error ---
expect 1 "" "codec: bad base64 padding at offset 1" -- unb64 'Z=g='
expect 1 "" "codec: invalid base64 length at offset 4" -- unb64 'Zm9vY'
expect 1 "" "codec: non-zero trailing bits at offset 1" -- unb64 'Zh=='

# --- hex: either case decodes; odd length and a bad digit are errors ---
expect 0 'decoded length: 3
text: Hi!
into 16: 3 bytes' "" -- unhex 486921
expect 0 'decoded length: 3
text: Ji!
into 16: 3 bytes' "" -- unhex 4A6921
expect 1 "" "codec: hex text has odd length 3" -- unhex 486
expect 1 "decoded length: 1" "codec: invalid hex byte 103 at offset 1" -- unhex 4g
expect 0 'decoded length: 17
text: abcdefghijklmnopq
into 16: hex output needs 17 bytes' "" -- unhex 6162636465666768696a6b6c6d6e6f7071

# --- usage ---
expect 2 "" "usage: codec encode|unb64|unb64url|unb64-lenient|unhex TEXT" -- encode
expect 2 "" "usage: codec encode|unb64|unb64url|unb64-lenient|unhex TEXT" -- rot13 x

echo "codec: all cases passed"
