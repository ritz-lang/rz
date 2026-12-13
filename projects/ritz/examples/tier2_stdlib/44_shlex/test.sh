#!/bin/bash
# Golden tests for words (examples/tier2_stdlib/44_shlex): ritzlib.shlex.
# The expected words are Python's shlex.split and shlex.quote for the same
# input, and sh's own split for the line continuations and backslashes in
# double quotes, where Python's shlex is not POSIX.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./words linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

# expect <want-exit> <want-stdout> <want-stderr> -- args...
expect() {
    local want_rc="$1" want_out="$2" want_err="$3"; shift 4
    local out err rc
    out=$(./words "$@" 2>"$T"/err); rc=$?
    err=$(cat "$T"/err)
    [[ "$rc" == "$want_rc" ]]   || fail "words $*: exit $rc, want $want_rc"
    [[ "$out" == "$want_out" ]] || fail "words $*: stdout
--- got ---
$out
--- want ---
$want_out"
    [[ "$err" == "$want_err" ]] || fail "words $*: stderr '$err', want '$want_err'"
}

# --- quotes, an escaped space, an escaped quote, an empty word; without
#     comments a '#' is an ordinary word ---
expect 0 'words: 8
  [cat]
  [a b]
  [c d]
  [e f]
  [x"y]
  []
  [#]
  [not]' "" -- split $'cat "a b" \'c d\' e\\ f "x\\"y" \'\' # not'

# --- with comments: '#' runs to the end of its line, then words resume ---
expect 0 'words: 4
  [ls]
  [-l]
  [echo]
  [hi]' "" -- comments $'ls -l # list\n echo hi'
expect 0 'words: 1
  [a]' "" -- comments 'a#b c #d'

# --- POSIX backslashes: a line continuation outside and inside double
#     quotes; in double quotes '\$' escapes and '\a' is two bytes ---
expect 0 'words: 3
  [ab]
  [cd]
  [$x \a]' "" -- split $'a\\\nb "c\\\nd" "\\$x \\a"'

# --- nothing is expanded; only white space is no words ---
expect 0 'words: 3
  [$x]
  [`cmd`]
  [*.ritz]' "" -- split '$x `cmd` *.ritz'
expect 0 'words: 0' "" -- split $' \t\r\n '

# --- each error names its byte ---
expect 1 "" "words: unterminated single quote at byte 5" -- split "echo 'oops"
expect 1 "" "words: unterminated double quote at byte 2" -- split 'a "b'
expect 1 "" "words: trailing backslash at byte 1" -- split 'a\'

# --- quote and join: split(shlex_join(words)) gives the words back ---
quoted=$(cat <<'WANT'
  ''
  'it'"'"'s'
  plain
  'a b'
  '$HOME'
  x=1,y@z:/p%-+.
joined: '' 'it'"'"'s' plain 'a b' '$HOME' x=1,y@z:/p%-+.
split back: same words
WANT
)
expect 0 "$quoted" "" -- quote "" "it's" plain 'a b' '$HOME' 'x=1,y@z:/p%-+.'

# --- usage ---
expect 2 "" "usage: words split LINE | comments LINE | quote WORD..." -- split
expect 2 "" "usage: words split LINE | comments LINE | quote WORD..." -- split a b

echo "words: all cases passed"
