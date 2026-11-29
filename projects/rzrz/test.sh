#!/bin/bash
# rzrz CLI behaviour: exit codes, and what each command delegates to.
#
# rzrz must not report success for work it did not do (AGAST #2460).
# build/test/run delegate to `python3 ./rz <cmd> ...` in the current
# directory and exit with the child's status (AGAST #2790); clean is native
# (AGAST #5102) and spawns nothing. Most checks run rzrz inside a scratch
# workspace whose `./rz` is a fake that prints the argv it got, so they pin
# the exact delegation without recursing into a real `./rz test rzrz` (which
# runs this script).
set -u
cd "$(dirname "$0")"
# The Ritz binary: `rzrz` before R3, `rz` after (projects/rzrz -> projects/rz).
BIN=$PWD/build/debug/rzrz
[ -x "$BIN" ] || BIN=$PWD/build/debug/rz
[ -x "$BIN" ] || { echo "FAIL: no build/debug/rzrz or rz"; exit 1; }
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
fails=0

# The fake ./rz: prints its argv, echoes stdin when FAKE_RZ_STDIN=1, writes
# a line to stderr, and exits with $FAKE_RZ_EXIT (default 0).
WS=$TMP/ws
mkdir -p "$WS"
cat >"$WS/rz" <<'EOF'
import os, sys
print("ARGV:", " ".join(sys.argv[1:]), flush=True)
if os.environ.get("FAKE_RZ_STDIN") == "1":
    print("STDIN:", sys.stdin.read().strip(), flush=True)
print("FAKE-STDERR", file=sys.stderr, flush=True)
if os.environ.get("FAKE_RZ_BIG") == "1":
    sys.stderr.write("e" * (1 << 20)); sys.stderr.flush()
sys.exit(int(os.environ.get("FAKE_RZ_EXIT", "0")))
EOF

# expect NAME WANT_EXIT(0|nonzero|<n>) PATTERN(or '') -- CMD...
expect() {
    local name=$1 want=$2 pat=$3; shift 4
    local out rc
    out=$("$@" 2>&1 </dev/null); rc=$?
    if [ "$want" = nonzero ]; then
        if [ $rc -eq 0 ]; then
            echo "FAIL: $name: exit 0 for work not done: $out"; fails=$((fails+1)); return
        fi
    elif [ $rc -ne "$want" ]; then
        echo "FAIL: $name: exit $rc, want $want: $out"; fails=$((fails+1)); return
    fi
    if [ -n "$pat" ] && ! grep -qE -- "$pat" <<<"$out"; then
        echo "FAIL: $name: output lacks /$pat/: $out"; fails=$((fails+1)); return
    fi
    echo "ok: $name"
}
# rzrz run inside the fake workspace.
inws() { (cd "$WS" && exec "$BIN" "$@"); }

expect help      0       'Usage'           -- "$BIN" --help
expect version   0       'rz '             -- "$BIN" --version
expect unknown   nonzero 'Unknown command' -- "$BIN" no-such-command-2460
# `./rz compare` was deleted as dead code (AGAST #1836): rzrz must not
# forward to it, so `compare` is unknown and spawns nothing.
expect compare   2       'Unknown command' -- inws compare
if inws compare 2>&1 </dev/null | grep -q '^ARGV:'; then
    echo "FAIL: compare: delegated to a deleted ./rz command"; fails=$((fails+1))
fi
# list reads ./projects: run it from the workspace root.
expect list      0       'rzrz'            -- bash -c 'cd ../.. && exec "$0" list' "$BIN"
# --help no longer advertises anything as unimplemented.
if "$BIN" --help | grep -qi 'not implemented'; then
    echo "FAIL: help-no-stubs: --help still lists unimplemented commands"; fails=$((fails+1))
else
    echo "ok: help-no-stubs"
fi

# Exact delegation (anchored: nothing may follow the expected argv).
expect build         0 '^ARGV: build p --compiler ritz1_bootstrap$'                  -- inws build p
expect build-release 0 '^ARGV: build p --compiler ritz1_bootstrap --release$'        -- inws build p --release
expect test          0 '^ARGV: test p --compiler ritz1_bootstrap$'                   -- inws test p
expect test-all      0 '^ARGV: test --all --compiler ritz1_bootstrap$'               -- inws test --all
expect run           0 '^ARGV: run p --compiler ritz1_bootstrap$'                    -- inws run p
expect run-release   0 '^ARGV: run p --compiler ritz1_bootstrap --release$'          -- inws run p --release
expect run-passthru  0 '^ARGV: run p --compiler ritz1_bootstrap -- x -y --all$'      -- inws run p -- x -y --all
# `clean` is native (AGAST #5102): it must spawn nothing, checked below.
# The child's stderr reaches ours.
expect stderr        0 '^FAKE-STDERR$'                                     -- inws test p

# The child's exit status is ours, unchanged (not flattened to 1).
for sub in build test run; do
    expect "$sub-exit" 3 '^ARGV: '"$sub"' p' -- env FAKE_RZ_EXIT=3 bash -c 'cd "$1" && exec "$2" "$3" p' _ "$WS" "$BIN" "$sub"
done

# A command missing its project is an error, and spawns nothing.
for sub in build test run; do
    expect "$sub-noproject" nonzero 'Error: Specify a project' -- inws "$sub"
    if inws "$sub" 2>&1 </dev/null | grep -q '^ARGV:'; then
        echo "FAIL: $sub-noproject: delegated anyway"; fails=$((fails+1))
    fi
done
expect run-all nonzero 'Error: Specify a project' -- inws run --all

# --- native clean (AGAST #5102) --------------------------------------------
# clean removes build/ itself and needs no ./rz. The fixture has two projects
# with build/, one without, and one [workspace].exclude with build/ (must be
# left alone). It has no ./rz, so any delegation would fail outright.
CW=$TMP/cleanws
mkdir -p "$CW/projects/alpha/build/debug" "$CW/projects/beta" \
         "$CW/projects/nested/gamma/build" "$CW/projects/skip/build"
printf '%s\n' \
    '[workspace]' 'name = "fixture"' 'version = "0.1.0"' \
    'members = [' '    "projects/**",' ']' '' \
    '[workspace.exclude]' '"projects/skip" = "covered elsewhere"' >"$CW/rz.toml"
for p in alpha beta nested/gamma skip; do
    printf '[package]\nname = "%s"\nversion = "0.1.0"\n' "$p" >"$CW/projects/$p/ritz.toml"
done
incw() { (cd "$CW" && exec "$BIN" "$@"); }

# whole workspace: sorted "Cleaning:" lines, excluded and buildless untouched
out=$(incw clean --all 2>&1); rc=$?
want=$(printf 'Cleaning: alpha\nCleaning: nested/gamma')
if [ $rc -ne 0 ]; then
    echo "FAIL: clean-all: exit $rc: $out"; fails=$((fails+1))
elif [ "$out" != "$want" ]; then
    echo "FAIL: clean-all: output '$out', want '$want'"; fails=$((fails+1))
elif [ -d "$CW/projects/alpha/build" ] || [ -d "$CW/projects/nested/gamma/build" ]; then
    echo "FAIL: clean-all: a build/ survived"; fails=$((fails+1))
elif [ ! -d "$CW/projects/beta" ] || [ ! -d "$CW/projects/skip/build" ]; then
    echo "FAIL: clean-all: removed a project dir or an excluded build/"; fails=$((fails+1))
else
    echo "ok: clean-all"
fi

# one project: only its build/ goes; a project id prints as the id
mkdir -p "$CW/projects/alpha/build/debug" "$CW/projects/nested/gamma/build"
out=$(incw clean alpha 2>&1); rc=$?
if [ $rc -ne 0 ] || [ "$out" != 'Cleaning: alpha' ]; then
    echo "FAIL: clean-one: exit $rc: $out"; fails=$((fails+1))
elif [ -d "$CW/projects/alpha/build" ]; then
    echo "FAIL: clean-one: alpha/build survived"; fails=$((fails+1))
elif [ ! -d "$CW/projects/nested/gamma/build" ]; then
    echo "FAIL: clean-one: cleaned another project"; fails=$((fails+1))
else
    echo "ok: clean-one"
fi

# a project given by path resolves to the same id and message
mkdir -p "$CW/projects/nested/gamma/build"
out=$(incw clean projects/nested/gamma 2>&1); rc=$?
if [ $rc -ne 0 ] || [ "$out" != 'Cleaning: nested/gamma' ]; then
    echo "FAIL: clean-path: exit $rc: $out"; fails=$((fails+1))
elif [ -d "$CW/projects/nested/gamma/build" ]; then
    echo "FAIL: clean-path: build survived"; fails=$((fails+1))
else
    echo "ok: clean-path"
fi

# unknown project: rz's message, exit 1, nothing printed with "Cleaning:"
out=$(incw clean nope 2>&1); rc=$?
if [ $rc -ne 1 ]; then
    echo "FAIL: clean-unknown: exit $rc, want 1: $out"; fails=$((fails+1))
elif [ "$out" != "Error: Project 'nope' not found (no ritz.toml there)" ]; then
    echo "FAIL: clean-unknown: output '$out'"; fails=$((fails+1))
else
    echo "ok: clean-unknown"
fi

# no project: rz's message, exit 1
out=$(incw clean 2>&1); rc=$?
if [ $rc -ne 1 ] || [ "$out" != 'Error: Specify a project or use --all' ]; then
    echo "FAIL: clean-noproject: exit $rc: $out"; fails=$((fails+1))
else
    echo "ok: clean-noproject"
fi

# `run` hands the child our stdin (an interactive program must not block on
# a pipe nobody writes).
out=$(cd "$WS" && echo hello-stdin | FAKE_RZ_STDIN=1 "$BIN" run p 2>&1); rc=$?
if [ $rc -eq 0 ] && grep -q '^STDIN: hello-stdin$' <<<"$out"; then
    echo "ok: run-stdin"
else
    echo "FAIL: run-stdin: exit $rc: $out"; fails=$((fails+1))
fi

# A child that writes 1 MiB to stderr does not hang rzrz (LARB #1874 (b)):
# a pipe drained stdout-first would fill at 64 KiB and deadlock.
for sub in build test; do
    expect "$sub-big-stderr" 0 '^ARGV: ' -- env FAKE_RZ_BIG=1 timeout 30 bash -c 'cd "$1" && exec "$2" "$3" p' _ "$WS" "$BIN" "$sub"
done

# No ./rz to delegate to: an error, not a silent success.
mkdir -p "$TMP/empty"
expect no-rz nonzero '' -- bash -c 'cd "$1" && exec "$2" test p' _ "$TMP/empty" "$BIN"

# --- rz parity harness (AGAST #5100) ---------------------------------------
# Run commands through the Python rz and the Ritz rz, each in its own fresh
# copy of testdata/fixtures/workspace, and compare exit status, normalised
# output and produced files. The Python implementation is rz0 after R3, rz
# before.
ROOT=$(cd "$PWD/../.." && pwd -P)
PYRZ=$ROOT/rz0
[ -x "$PYRZ" ] || PYRZ=$ROOT/rz
if [ ! -x "$PYRZ" ]; then
    echo "FAIL: parity: no Python rz (rz0 or rz) at $ROOT"; fails=$((fails+1))
elif ! command -v python3 >/dev/null 2>&1; then
    echo "FAIL: parity: python3 not found"; fails=$((fails+1))
elif python3 "$PWD/test/parity.py" "$PYRZ" "$BIN" \
        --cases "$PWD/test/parity-cases.txt" --fixtures "$PWD/testdata/fixtures"; then
    echo "ok: parity"
else
    echo "FAIL: parity: a case differs"; fails=$((fails+1))
fi

# A deliberately broken implementation must be caught: a differing version
# line and an extra produced file both have to show up in a readable diff.
broken=$TMP/rz-broken
cat >"$broken" <<'EOF'
#!/bin/sh
printf 'rz 9.9.9\n'
: > parity-extra
exit 0
EOF
chmod +x "$broken"
plog=$TMP/parity-broken.log
if python3 "$PWD/test/parity.py" "$PYRZ" "$broken" \
        --cases "$PWD/test/parity-cases.txt" --fixtures "$PWD/testdata/fixtures" \
        --filter version >"$plog" 2>&1; then
    echo "FAIL: parity-broken: a differing implementation was accepted"
    fails=$((fails+1))
elif ! grep -q '^FAIL: version' "$plog" \
     || ! grep -q -- '-rz 0.1.0' "$plog" \
     || ! grep -q -- '+rz 9.9.9' "$plog" \
     || ! grep -q 'only in B: parity-extra' "$plog"; then
    echo "FAIL: parity-broken: the diff is not readable:"
    sed 's/^/    /' "$plog"
    fails=$((fails+1))
else
    echo "ok: parity-broken-diff"
fi

[ $fails -eq 0 ] || { echo "$fails rzrz CLI check(s) failed"; exit 1; }
