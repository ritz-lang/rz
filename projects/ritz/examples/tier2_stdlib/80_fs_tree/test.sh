#!/bin/bash
# Golden test for fstreedemo (examples/tier2_stdlib/80_fs_tree):
# ritzlib.fs.temp, fs.atomic, fs.copy and fs.walk.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./fstreedemo linked to that compiler's build. The program makes its own
# scratch directory and prints paths relative to it, so the output is the
# same on every host; the scratch directory must be gone when it exits.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want='src/main.txt after two writes: fn main
notes.txt: kept by persist
backup/src/lib/util.txt: fn util
second writer while README is locked: File exists
README after commit: the first writer
README.lock left behind: no
the whole tree:
  README (file, depth 1)
  backup (dir, depth 1)
  backup/src (dir, depth 2)
  backup/src/lib (dir, depth 3)
  backup/src/lib/util.txt (file, depth 4)
  backup/src/main.txt (file, depth 3)
  notes.txt (file, depth 1)
  src (dir, depth 1)
  src/lib (dir, depth 2)
  src/lib/util.txt (file, depth 3)
  src/main.txt (file, depth 2)
depth 1 only:
  README (file, depth 1)
  backup (dir, depth 1)
  notes.txt (file, depth 1)
  src (dir, depth 1)
backup:
  lib (dir, depth 1)
  lib/util.txt (file, depth 2)
  main.txt (file, depth 1)
missing root: unreadable, No such file or directory
walk ends after the error: yes
scratch directory removed on drop: yes'

# TMPDIR points the scratch directory into $T, so a leftover is visible.
mkdir "$T"/scratch || fail "mkdir scratch"
out=$(TMPDIR="$T"/scratch ./fstreedemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "fstreedemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "fstreedemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "fstreedemo: stderr '$err', want nothing"
left=$(ls -A "$T"/scratch)
[[ -z "$left" ]]        || fail "fstreedemo: left '$left' in its scratch directory"

echo "fstreedemo: all cases passed"
