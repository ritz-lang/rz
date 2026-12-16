#!/bin/bash
# Golden test for osinfodemo (examples/tier2_stdlib/83_os_info):
# ritzlib.os.uname, ritzlib.os.user and ritzlib.os.pid.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./osinfodemo linked to that compiler's build. The release, host name, uid
# and pid vary, so the program prints only what holds on any Linux host.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want='sysname: Linux
release named: yes
machine named: yes
host named: yes
release unchanged between calls: yes
user id unchanged between calls: yes
root'"'"'s id: 0
pid > 0: yes
pid unchanged between calls: yes'

out=$(./osinfodemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "osinfodemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "osinfodemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "osinfodemo: stderr '$err', want nothing"

echo "osinfodemo: all cases passed"
