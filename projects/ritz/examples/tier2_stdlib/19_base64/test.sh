#!/bin/bash
# Integration tests for `base64` — RFC 4648 encoding.
#
# build.py invokes with CWD=pkg_dir and `./base64` symlinked to build/debug/base64.
set -euo pipefail

fail() { echo "FAIL: $*" >&2; exit 1; }

# --- encode "hello\n" (classic test vector) ---
got=$(printf 'hello\n' | ./base64)
expected='aGVsbG8K'
[[ "$got" == "$expected" ]] || fail "encode hello: expected '$expected', got '$got'"

# --- encode empty input → empty output ---
got=$(printf '' | ./base64)
[[ -z "$got" ]] || fail "encode empty: got '$got'"

# --- encode single byte ---
got=$(printf 'A' | ./base64)
[[ "$got" == 'QQ==' ]] || fail "encode 'A': got '$got'"

# --- encode two bytes (exercises single-pad boundary) ---
got=$(printf 'AB' | ./base64)
[[ "$got" == 'QUI=' ]] || fail "encode 'AB': got '$got'"

# --- encode three bytes (no pad needed) ---
got=$(printf 'ABC' | ./base64)
[[ "$got" == 'QUJD' ]] || fail "encode 'ABC': got '$got'"

# --- argument parsing (ritzlib.argspec) ---
# usage_error WANT CMD...: CMD must exit 1 with exactly WANT on stderr.
usage_error() {
  local want=$1 rc=0 err; shift
  err=$("$@" 2>&1 >/dev/null </dev/null) || rc=$?
  [[ $rc -eq 1 ]] || fail "$*: expected exit 1, got $rc"
  [[ "$err" == "$want" ]] || fail "$*: expected stderr '$want', got '$err'"
}
got=$(printf 'hello world\n' | ./base64 -w 4)
[[ "$got" == $'aGVs\nbG8g\nd29y\nbGQK' ]] || fail "-w 4: got '$got'"
usage_error "base64: invalid number 'abc'" ./base64 -w abc
usage_error "base64: too many arguments (at most 1): unexpected 'b'" ./base64 a b

# --- decode, including wrapped input ---
got=$(printf 'aGVs\nbG8g\nd29y\nbGQK\n' | ./base64 -d)
[[ "$got" == 'hello world' ]] || fail "decode wrapped: got '$got'"

# --- invalid input is an error, not silent garbage ---
rc=0; err=$(printf 'aGV*bG8K' | ./base64 -d 2>&1 >/dev/null) || rc=$?
[[ $rc -eq 1 ]] || fail "decode invalid: expected exit 1, got $rc"
[[ "$err" == "base64: invalid input: invalid base64 byte 42 at offset 3" ]] || fail "decode invalid: stderr '$err'"

# --- a long input round-trips and wraps like coreutils' base64 ---
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
head -c 100003 /dev/urandom > "$tmp/in"
./base64 "$tmp/in" > "$tmp/ours"
if command -v base64 >/dev/null && [[ "$(command -v base64)" != "$PWD/base64" ]]; then
  command base64 "$tmp/in" | cmp -s - "$tmp/ours" || fail "100003 bytes: output differs from coreutils"
fi
./base64 -d "$tmp/ours" | cmp -s - "$tmp/in" || fail "100003 bytes: decode does not round-trip"

echo "ok - 11 base64 scenarios"
