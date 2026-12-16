#!/bin/bash
# Golden test for childrendemo (examples/tier2_stdlib/85_children):
# ritzlib.children's Children<C>, through a trailing child block, an impl
# per builder and a generic bound.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./childrendemo linked to that compiler's build.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want='Menu
  File
    New
    Open
    Recent
      notes.txt
      todo.txt
    Quit
  Edit
    Cut
    Copy
    Paste
  Help
    Manual
    About
items in the menu: 15
edit items counted without a tree: 3
tally: 3 numbers summing to 142'

out=$(./childrendemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "childrendemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "childrendemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "childrendemo: stderr '$err', want nothing"

echo "childrendemo: all cases passed"
