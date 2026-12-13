#!/bin/bash
# Golden tests for paths (examples/tier2_stdlib/45_paths): ritzlib.path,
# ritzlib.path_norm and ritzlib.glob. Resolution is lexical, so no path
# here need exist; `here` runs in the package directory and prints it as
# $CWD. The wildmatch answers are git's (`git check-ignore` semantics).
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./paths linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

# expect <want-exit> <want-stdout> <want-stderr> -- args...
expect() {
    local want_rc="$1" want_out="$2" want_err="$3"; shift 4
    local out err rc
    out=$(./paths "$@" 2>"$T"/err); rc=$?
    err=$(cat "$T"/err)
    [[ "$rc" == "$want_rc" ]]   || fail "paths $*: exit $rc, want $want_rc"
    [[ "$out" == "$want_out" ]] || fail "paths $*: stdout
--- got ---
$out
--- want ---
$want_out"
    [[ "$err" == "$want_err" ]] || fail "paths $*: stderr '$err', want '$want_err'"
}

# --- '..' drops a name and stops at the root; '.' and '//' collapse; an
#     absolute path ignores the cwd; empty is ENOENT; too long for the
#     small buffer is reported by path_normalize_into ---
expect 0 'a/../b/./c
  resolved: /home/u/b/c
  in 16 bytes: /home/u/b/c
../../..
  resolved: /
  in 16 bytes: /
/abs//x/
  resolved: /abs/x
  in 16 bytes: /abs/x

  resolved: ENOENT
  in 16 bytes: empty path
.
  resolved: /home/u
  in 16 bytes: /home/u
a/very/long/name/indeed
  resolved: /home/u/a/very/long/name/indeed
  in 16 bytes: too long' "" -- resolve /home/u a/../b/./c ../../.. /abs//x/ "" . a/very/long/name/indeed

# --- a relative cwd is refused for a relative path, not an absolute one ---
expect 0 'x
  resolved: EINVAL
  in 16 bytes: cwd is not absolute
/y
  resolved: /y
  in 16 bytes: /y' "" -- resolve rel x /y

# --- against the working directory ---
expect 0 '.: $CWD
src: $CWD/src
./src/../src/main.ritz: $CWD/src/main.ritz
/etc/../srv: /srv
: ENOENT' "" -- here . src ./src/../src/main.ritz /etc/../srv ""

# --- '**/' is any depth, even none; '*' never crosses '/' in the shell
#     dialect, and crosses it in wildmatch unless WM_PATHNAME ---
expect 0 'src/main.ritz: glob yes, wildmatch yes, pathname yes, casefold yes
main.ritz: glob yes, wildmatch no, pathname yes, casefold no
a/b/C.RITZ: glob no, wildmatch no, pathname no, casefold yes
src/main.c: glob no, wildmatch no, pathname no, casefold no' "" -- match '**/*.ritz' src/main.ritz main.ritz a/b/C.RITZ src/main.c
expect 0 'src/x.ritz: glob yes, wildmatch yes, pathname yes, casefold yes
src/a/x.ritz: glob no, wildmatch yes, pathname no, casefold yes
SRC/x.ritz: glob no, wildmatch no, pathname no, casefold yes' "" -- match 'src/*.r[a-z]tz' src/x.ritz src/a/x.ritz SRC/x.ritz
expect 0 'a/b: glob no, wildmatch yes, pathname no, casefold yes
ab: glob yes, wildmatch yes, pathname yes, casefold yes
axb: glob yes, wildmatch yes, pathname yes, casefold yes' "" -- match 'a*b' a/b ab axb

# --- a negated class, '?' and '/', and an escaped '*' ---
expect 0 'bc: glob yes, wildmatch yes, pathname yes, casefold yes
ab: glob no, wildmatch no, pathname no, casefold no
b/: glob no, wildmatch yes, pathname no, casefold yes' "" -- match '[!a]?' bc ab b/
expect 0 'x*: glob yes, wildmatch yes, pathname yes, casefold yes
xy: glob no, wildmatch no, pathname no, casefold no' "" -- match 'x\*' 'x*' xy

# --- usage ---
expect 2 "" "usage: paths resolve CWD PATH... | here PATH... | match PATTERN PATH..." -- resolve /
expect 2 "" "usage: paths resolve CWD PATH... | here PATH... | match PATTERN PATH..." -- glob x y

echo "paths: all cases passed"
