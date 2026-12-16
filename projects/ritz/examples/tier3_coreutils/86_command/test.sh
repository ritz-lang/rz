#!/bin/bash
# Golden test for commanddemo (examples/tier3_coreutils/86_command):
# ritzlib.command's Command and Child, ritzlib.job on Linux, ritzlib.ls.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./commanddemo linked to that compiler's build. The children are /bin/echo,
# /bin/sh, tr and sleep; the listing is of a scratch directory the program
# makes under $TMPDIR and removes, whose path it never prints.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want=$(cat <<'WANT'
echo: exit 0
  stdout: hello from echo
  stderr: (none)
sh -c: exit 3
  stdout: out
  stderr: oops
missing: cannot run: ENOENT (No such file or directory)
a directory: cannot run: EACCES (Permission denied)
find_command_in(sh): /bin/sh
find_command_in(no-such-program): not found
find_command_in(./local/tool): ./local/tool
environment: exit 0, GREETING=hi HOME=unset
stdin: exit 0, SHOUT THIS
sleep running after spawn: yes
sleep after kill: exit 137 (128 + SIGKILL: yes)
a second wait: ECHILD
job create_child: ENOSYS
job narrow: ENOSYS
job_of(self): ENOSYS
spawn in a job: ENOSYS
ls: status 0
notes.txt
run.sh
sub/
  stderr: (none)
ls -aF: status 0
./
.hidden
notes.txt
run.sh*
sub/
  stderr: (none)
ls -z: status 2
  stderr: ls: invalid option -- 'z'
WANT
)

out=$(TMPDIR="$T" ./commanddemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "commanddemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "commanddemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "commanddemo: stderr '$err', want nothing"
[[ -z "$(ls -A "$T" | grep -v '^err$')" ]] || fail "commanddemo: left files in \$TMPDIR"

echo "commanddemo: all cases passed"
