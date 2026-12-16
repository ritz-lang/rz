#!/bin/bash
# Golden test for textsplitdemo (examples/tier2_stdlib/79_text_split):
# ritzlib.xdiff.split's changed marks and ritzlib.merge3.text's conflict
# block writer.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./textsplitdemo linked to that compiler's build. The conflict blocks are
# the ones `git merge-file -p` writes for the same three files, except that
# git names the first two blocks' markers after the files; the labelled one
# is git's with --marker-size=3 -L ours -L base -L theirs. A carriage return
# is printed as <CR>.
set -uo pipefail
# Scratch from mktemp -d, removed only by this trap: gates share /tmp.
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$T"/want <<'WANT'
old: the [-quick-] brown [-fox-] jumps
new: the {+slow+} brown {+dog+} jumps
old: [-a-] [-b-] c
new: c {+b+} {+a+}
numbers, one moved to the end:
  old: X . . . . .
  new: . . . . . X
edit-cost limit sizes (bogosqrt): 0->1 3->2 100->16 10000->128 1000000->1024
lf (markers end in CRLF: no):
one
<<<<<<<
TWO
=======
zwei
>>>>>>>
crlf (markers end in CRLF: yes):
one<CR>
<<<<<<<<CR>
TWO<CR>
=======<CR>
zwei<CR>
>>>>>>><CR>
no final newline, labelled (markers end in CRLF: no):
one
<<< ours
TWO
===
zwei
>>> theirs
WANT

./textsplitdemo > "$T"/got 2> "$T"/err; rc=$?
[[ "$rc" == 0 ]]   || fail "textsplitdemo: exit $rc, want 0"
diff -u "$T"/want "$T"/got || fail "textsplitdemo: stdout differs (- want, + got)"
[[ -s "$T"/err ]] && fail "textsplitdemo: stderr '$(cat "$T"/err)', want nothing"

echo "textsplitdemo: all cases passed"
