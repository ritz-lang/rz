#!/bin/bash
# Golden test for checkignore (examples/tier2_stdlib/88_check_ignore):
# ritzlib.ignore's layering of .git/info/exclude and nested .gitignore files.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./checkignore linked to that compiler's build. The verdicts agree with
# `git check-ignore -v --no-index` on the same tree.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

bin="$PWD/checkignore"
w="$T"/worktree
mkdir -p "$w"/.git/info "$w"/build "$w"/src/gen "$w"/docs/keep "$w"/logs || fail "mkdir"
printf '# build output\n*.log\nbuild/\n/TODO\n!keep.log\n' > "$w"/.gitignore
printf '*.tmp\n' > "$w"/.git/info/exclude
printf '*.rs\n!main.rs\n' > "$w"/src/.gitignore
printf '!*.log\n' > "$w"/logs/.gitignore
printf '*\n!.gitignore\n' > "$w"/src/gen/.gitignore

paths=(app.log keep.log build build/x.o TODO docs/TODO notes.tmp src/lib.rs
       src/main.rs src/gen/out.c src/gen/.gitignore logs/a.log README docs/keep/)

# expect NAME WANT_RC WANT_STDOUT WANT_STDERR ARGS...: run in the worktree.
expect() {
    local name="$1" want_rc="$2" want_out="$3" want_err="$4"
    shift 4
    local out err rc
    out=$(cd "$w" && "$bin" "$@" 2>"$T"/err); rc=$?
    err=$(cat "$T"/err)
    [[ "$rc" == "$want_rc" ]]   || fail "$name: exit $rc, want $want_rc"
    [[ "$out" == "$want_out" ]] || fail "$name: stdout
--- got ---
$out
--- want ---
$want_out"
    [[ "$err" == "$want_err" ]] || fail "$name: stderr '$err', want '$want_err'"
}

expect verbose 0 'root:2:*.log	app.log
root:5:!keep.log	keep.log
root:3:build/	build
root:3:build/	build/x.o
root:4:/TODO	TODO
info:1:*.tmp	notes.tmp
src:1:*.rs	src/lib.rs
src:2:!main.rs	src/main.rs
src/gen:1:*	src/gen/out.c
src/gen:2:!.gitignore	src/gen/.gitignore
logs:1:!*.log	logs/a.log' '' -v "${paths[@]}"

expect plain 0 'app.log
build
build/x.o
TODO
notes.tmp
src/lib.rs
src/gen/out.c' '' "${paths[@]}"

expect 'nothing ignored' 1 '' '' README docs/TODO src/main.rs
expect 'no PATH' 2 '' "checkignore: missing required argument 'PATH'"
expect 'unknown option' 2 '' "checkignore: unknown option '-x'" -x app.log

# A pattern file that exists and cannot be read stops the check.
chmod 000 "$w"/src/.gitignore
if ! cat "$w"/src/.gitignore >/dev/null 2>&1; then
    expect unreadable 2 '' 'checkignore: src/.gitignore: Permission denied' src/lib.rs
fi
chmod 644 "$w"/src/.gitignore

echo "checkignore: all cases passed"
