#!/bin/bash
# Golden test for diffdemo (examples/tier2_stdlib/63_diff): ritzlib.diff's
# edit scripts and unified output.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./diffdemo linked to that compiler's build. The unified text below is what
# `git diff --no-index` prints for the same inputs (the patience patch with
# `--patience`, the bare hunks with `-U0`), past its `diff --git` and `index`
# lines; the integer scripts are git's `-U0 --no-indent-heuristic` hunks over
# one number per line.
set -uo pipefail
# Scratch from mktemp -d, removed only by this trap: gates share /tmp.
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$T"/want <<'EOF'
split_lines: old 11, new 12, empty 0
new ends without a newline: yes
diff_lines: 6 runs, 5 changed lines, empty: no
  equal  old 0+2 new 0+2
  delete old 2+1 new 2+0
  insert old 3+0 new 2+1
  equal  old 3+7 new 3+7
  delete old 10+1 new 10+0
  insert old 11+0 new 10+2
--- format_patch, default context ---
--- a/settings
+++ b/settings
@@ -1,6 +1,6 @@
 fn main
     a = 1
-    b = 2
+    b = 20
     c = 3
     d = 4
     e = 5
@@ -8,4 +8,5 @@ fn main
     g = 7
     h = 8
     i = 9
-end
+    j = 10
+end
\ No newline at end of file
--- format_hunks, no context ---
@@ -3 +3 @@ fn main
-    b = 2
+    b = 20
@@ -11 +11,2 @@ fn main
-end
+    j = 10
+end
\ No newline at end of file
unchanged: 1 runs, 0 changed lines, empty: yes
unchanged patch: 0 bytes
braces, Myers: 7 runs, 4 changed lines, empty: no
  equal  old 0+2 new 0+2
  delete old 2+1 new 2+0
  insert old 3+0 new 2+1
  equal  old 3+2 new 3+2
  delete old 5+1 new 5+0
  insert old 6+0 new 5+1
  equal  old 6+2 new 6+2
braces, patience: 5 runs, 6 changed lines, empty: no
  equal  old 0+2 new 0+2
  delete old 2+3 new 2+0
  equal  old 5+2 new 2+2
  insert old 7+0 new 4+3
  equal  old 7+1 new 7+1
--- patience hunks, default context ---
@@ -1,8 +1,8 @@
 x
 {
-a
-}
-{
 b
 }
+{
+a
+}
 y
numbers, diff: 5 runs, 2 changed lines, empty: no
  equal  old 0+1 new 0+1
  delete old 1+1 new 1+0
  equal  old 2+2 new 1+2
  insert old 4+0 new 3+1
  equal  old 4+2 new 4+2
numbers, diff_patience: 5 runs, 2 changed lines, empty: no
numbers, diff_with Myers: 7 runs, 4 changed lines, empty: no
numbers, diff_with Patience: 5 runs, 6 changed lines, empty: no
EOF

./diffdemo > "$T"/got; rc=$?
[[ "$rc" == 0 ]] || fail "diffdemo: exit $rc, want 0"
diff -u "$T"/want "$T"/got || fail "diffdemo: stdout differs (- want, + got)"

echo "diffdemo: all cases passed"
