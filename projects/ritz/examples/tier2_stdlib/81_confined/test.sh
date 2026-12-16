#!/bin/bash
# Golden test for confineddemo (examples/tier2_stdlib/81_confined):
# ritzlib.confined and ritzlib.file_mapping.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./confineddemo linked to that compiler's build. The program makes its own
# fixtures in a scratch directory and prints no path outside it; the scratch
# directory must be gone when it exits.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want='open `index.html`: <h1>hello</h1>
open `./css/style.css`: h1 { color: red }
open `../secret.txt`: refused, Escape: a `..` component leaves the root
open `css/../../secret.txt`: refused, Escape: a `..` component leaves the root
open `/etc/hostname`: refused, Absolute: an absolute path is not under the root
open `css//style.css`: refused, Empty: an empty path component
open `missing.txt`: refused, Io: No such file or directory
join `./css/./style.css`: css/style.css
join ``: refused, Empty: an empty path component
open `escape`: refused, Symlink: a symlink, which is never followed
remove escape: ok
open `notes.txt`: written through the root
create_new notes.txt again: refused, Io: File exists
mkdir_all ../up: refused, Escape: a `..` component leaves the root
open `.git/config`: refused, Denied: a component the root denies
open `css/.git`: refused, Denied: a component the root denies
mapped css/style.css: 18 bytes
mapped text: h1 { color: red }
first byte: 104
map 0 bytes: refused, EINVAL'

# TMPDIR points the scratch directory into $T, so a leftover is visible.
mkdir "$T"/scratch || fail "mkdir scratch"
out=$(TMPDIR="$T"/scratch ./confineddemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "confineddemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "confineddemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "confineddemo: stderr '$err', want nothing"
left=$(ls -A "$T"/scratch)
[[ -z "$left" ]]        || fail "confineddemo: left '$left' in its scratch directory"

echo "confineddemo: all cases passed"
