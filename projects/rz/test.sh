#!/bin/bash
# rz CLI behaviour: exit codes, and what each command does itself.
#
# rz must not report success for work it did not do.
# `build`, `clean`, `test` and `run` are native: none of them delegates to
# `python3 ./rz0`. Most error-path checks run rz inside a scratch workspace
# whose `./rz0` is a fake that prints the argv it got, so a regression that
# starts delegating again is caught without recursing into a real
# `./rz test rz` (which runs this script).
#
# The checks are split into independent parts (the part_* functions below),
# each with its own scratch directories, and the parts run at once. Each
# part's output is printed whole when it finishes, with its wall time, and a
# timing table closes the run.
#
#     bash test.sh                 # every part, all at once
#     bash test.sh parity real     # only these parts
#     RZ_TEST_SH_JOBS=1 bash test.sh   # one part at a time
#
# The parity part fans its cases out too: RZ_PARITY_JOBS sets how many run at
# once (test/parity.py -j).
set -u
cd "$(dirname "$0")" || exit 1
ROOT=$(cd ../.. && pwd)
BIN=$PWD/build/debug/rz
[ -x "$BIN" ] || { echo "FAIL: $BIN not built"; exit 1; }
TMP=$(mktemp -d)
# The package part `new` scaffolds in the real tree, removed on any exit.
GEN=zznew$$
GEN_DIR=$ROOT/projects/$GEN
trap 'rm -rf "$TMP" "$GEN_DIR"' EXIT
fails=0

# This run compares rz against rz0 under ritz0 (parts parity and real) only
# when `rz test` names ritz0 (`./rz test rz --compiler ritz0`, the CI parity
# step) or names none (bash test.sh by hand): the comparison is the same work
# whatever compiler a sweep is for, so a sweep under another compiler skips it.
PYRZ=$ROOT/rz0
PARITY_COMPILER=${RZ_TEST_COMPILER:-ritz0}
skip_parity() {
    echo "skip: $1 (ritz0 parity; this run is for $PARITY_COMPILER: ./rz test rz --compiler ritz0 runs it)"
}

# The fake ./rz0: prints its argv, echoes stdin when FAKE_RZ_STDIN=1, writes
# a line to stderr, and exits with $FAKE_RZ_EXIT (default 0).
WS=$TMP/ws
mkdir -p "$WS"
cat >"$WS/rz0" <<'EOF'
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
# rz run inside the fake workspace.
inws() { (cd "$WS" && exec "$BIN" "$@"); }

# --- part cli: help, version, unknown commands and the error paths that spawn nothing
part_cli() {
expect help      0       'Usage'           -- "$BIN" --help
expect version   0       'rz '             -- "$BIN" --version
expect unknown   nonzero 'Unknown command' -- "$BIN" no-such-command-2460
# There is no `./rz compare`: rz must not forward one, so `compare` is unknown and spawns nothing.
expect compare   2       'Unknown command' -- inws compare
if inws compare 2>&1 </dev/null | grep -q '^ARGV:'; then
    echo "FAIL: compare: delegated to a deleted ./rz command"; fails=$((fails+1))
fi
# list prints rz0's metadata table: run it from the workspace root.
expect list      0       'Projects \([0-9]+\):' -- bash -c 'cd ../.. && exec "$0" list' "$BIN"
# --help no longer advertises anything as unimplemented.
if "$BIN" --help | grep -qi 'not implemented'; then
    echo "FAIL: help-no-stubs: --help still lists unimplemented commands"; fails=$((fails+1))
else
    echo "ok: help-no-stubs"
fi

# `run` is native: it resolves the project and builds it, so a
# workspace with no such package reports that without touching the fake rz0.
expect run-noproject 1 '^Error: Specify a project to run$' -- inws run
expect run-unknown   1 "^Error: Project 'p' not found \\(no ritz.toml there\\)$" -- inws run p
if inws run p 2>&1 </dev/null | grep -q '^ARGV:'; then
    echo "FAIL: run-native: delegated to ./rz0"; fails=$((fails+1))
fi
expect run-all nonzero 'Error: Specify a project' -- inws run --all

# A command missing its project is an error, and spawns nothing.
expect build-noproject nonzero 'Error: Specify a project' -- inws build
if inws build 2>&1 </dev/null | grep -q '^ARGV:'; then
    echo "FAIL: build-noproject: delegated anyway"; fails=$((fails+1))
fi

# No ./rz0 to delegate to: an error, not a silent success.
mkdir -p "$TMP/empty"
expect no-rz nonzero '' -- bash -c 'cd "$1" && exec "$2" run p' _ "$TMP/empty" "$BIN"

# `build` is native: the error paths need no compiler, so they
# run here; a real build is covered by the parity harness (`build *` cases)
# and by ./rz test rz's own project build.
expect build-noproject 1 'Error: Specify a project' -- inws build
expect build-unknown-project 1 "Error: Project 'p' not found" -- inws build p
expect build-unknown-compiler 1 'Unknown compiler' -- inws build p --compiler nope
if inws build p 2>&1 </dev/null | grep -q '^ARGV:'; then
    echo "FAIL: build-native: delegated to ./rz0"; fails=$((fails+1))
fi
}

# --- part run: a real `rz run`: exit status, args after --, stdin, a 130 KiB child
part_run() {
# A real run builds then execs: the program's exit status is ours, the args
# after `--` reach it, stdin is inherited, and 130 KiB from the child does not
# deadlock (inherited stdio, not two pipes drained in turn). The fixture's
# status is stdin's length plus its argument count: 6 + 1 = 7 without args,
# 6 + 3 with `-- a b`.
RW=$TMP/runws
mkdir -p "$RW/projects/runner/src"
printf '%s\n' \
    '[workspace]' 'name = "runfixture"' 'version = "0.1.0"' \
    'members = ["projects/*"]' >"$RW/rz.toml"
printf '%s\n' \
    '[package]' 'name = "runner"' 'version = "0.1.0"' '' \
    '[[bin]]' 'name = "runner"' 'entry = "main::main"' \
    'target = "x86_64-unknown-linux-gnu"' 'target_os = "linux"' \
    'link_runtime = true' >"$RW/projects/runner/ritz.toml"
cat >"$RW/projects/runner/src/main.ritz" <<'EOF'
# The `run` fixture: status is stdin's length plus the argument count, after
# 130 KiB to stderr (a reader that pipes both and drains one first fills the
# other's 64 KiB pipe and hangs).
import ritzlib.fd { Fd, fd_adopt }
import ritzlib.span { Span }
import ritzlib.string { String, string_new }
import ritzlib.strview { StrView }

pub fn main(args: Span<StrView>) -> i32
    var i: i64 = 0
    while i < 2000
        eprint("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef\n")
        i += 1
    var text: String = string_new()
    let input: Fd = fd_adopt(0)
    match input.read_to_end(@&text)
        Ok(n) => (n + args.len) as i32
        Err(_) => 1
EOF
out=$(echo hello | timeout 30 bash -c 'cd "$1" && exec "$2" run runner' _ "$RW" "$BIN" 2>&1); rc=$?
if [ $rc -eq 7 ] && [ "${#out}" -gt 65536 ]; then
    echo "ok: run-native"
else
    echo "FAIL: run-native: exit $rc (want 7), stderr ${#out} bytes (want >65536)"; fails=$((fails+1))
fi
out=$(echo hello | timeout 30 bash -c 'cd "$1" && exec "$2" run runner -- a b' _ "$RW" "$BIN" 2>&1); rc=$?
if [ $rc -eq 9 ]; then
    echo "ok: run-passthru"
else
    echo "FAIL: run-passthru: exit $rc (want 9: 6 stdin bytes + 3 argv)"; fails=$((fails+1))
fi
}

# --- part test-runner: `rz test`'s native runner: test.sh's compiler, snapshots, concurrent runs
part_test_runner() {
# `rz test` names the run's compiler to a package's test.sh in
# RZ_TEST_COMPILER: a test-only fixture whose test.sh records it.
SW=$TMP/testshws
mkdir -p "$SW/projects/shpkg"
printf '%s\n' '[workspace]' 'name = "testshfixture"' 'version = "0.1.0"' \
    'members = ["projects/*"]' >"$SW/rz.toml"
printf '%s\n' '[package]' 'name = "shpkg"' 'version = "0.1.0"' '' \
    '[build]' 'test_only = true' >"$SW/projects/shpkg/ritz.toml"
printf '%s\n' 'printf "%s" "${RZ_TEST_COMPILER-unset}" > seen' \
    >"$SW/projects/shpkg/test.sh"
for c in ritz0 ritz1; do
    rm -f "$SW/projects/shpkg/seen"
    ( cd "$SW" && timeout 60 "$BIN" test shpkg --compiler "$c" ) >"$TMP/testsh.out" 2>&1; rc=$?
    seen=$(cat "$SW/projects/shpkg/seen" 2>/dev/null)
    if [ $rc -eq 0 ] && [ "$seen" = "$c" ]; then
        echo "ok: test-sh-compiler-$c"
    else
        echo "FAIL: test-sh-compiler-$c: exit $rc, test.sh saw '$seen': $(tail -4 "$TMP/testsh.out")"
        fails=$((fails+1))
    fi
done

# --- native test ------------------------------------------------------------
# `test` no longer delegates: it resolves the project and runs the native
# runner. In a workspace with no rz.toml it reports rz0's errors and spawns
# nothing (the fake ./rz0 would print ARGV: if it were still forwarding).
expect test-noproject 1 '^Error: Specify a project or use --all$' -- inws test
if inws test 2>&1 </dev/null | grep -q '^ARGV:'; then
    echo "FAIL: test-noproject: delegated to ./rz0"; fails=$((fails+1))
fi
expect test-unknown 1 "^Error: Project 'nope' not found \\(no ritz.toml there\\)$" -- inws test nope
if inws test nope 2>&1 </dev/null | grep -q '^ARGV:'; then
    echo "FAIL: test-unknown: delegated to ./rz0"; fails=$((fails+1))
fi

# --update-snapshots rewrites one reviewed package's snapshots: as in rz0, a
# sweep refuses it before running anything.
expect test-update-snapshots-all 2 '^Error: --update-snapshots takes one project, not --all$' \
    -- inws test --all --update-snapshots

# --- --update-snapshots reaches each file run -------------------------------
# The native runner builds and runs each test file through
# `build.py test --unit-file`; a fake build.py records whether it was told to
# rewrite snapshots.
SNAP=$TMP/snap
mkdir -p "$SNAP/projects/ritz" "$SNAP/projects/snappkg/test"
cp "$BIN" "$SNAP/bin-rz"   # rz finds build.py above its own binary
cat >"$SNAP/projects/ritz/build.py" <<'PY'
#!/usr/bin/env python3
"""Fake build.py: record whether a --unit-file run was asked to rewrite
snapshots, and report a pass."""
import json, os, sys

argv = sys.argv
if len(argv) > 1 and argv[1] == "test" and "--unit-file" in argv:
    with open(os.environ["SNAP_LOG"], "a") as f:
        f.write(("update" if "--update-snapshots" in argv else "check") + "\n")
    with open(argv[argv.index("--unit-result") + 1], "w") as f:
        f.write(json.dumps({"status": "pass", "passed": 1, "failed": 0,
                            "skipped": 0, "wall_ms": 1}))
sys.exit(0)
PY
printf '%s\n' '[package]' 'name = "snappkg"' 'version = "0.1.0"' '' '[build]' 'test_only = true' \
    >"$SNAP/projects/snappkg/ritz.toml"
printf '%s\n' '[[test]]' 'fn t() -> i32' '    0' >"$SNAP/projects/snappkg/test/test_snap.ritz"
for mode in check update; do
    flag=(); [ "$mode" = update ] && flag=(--update-snapshots)
    : >"$SNAP/log"
    out=$(cd "$SNAP" && SNAP_LOG=$SNAP/log "$SNAP/bin-rz" test snappkg "${flag[@]}" 2>&1 </dev/null); rc=$?
    if [ $rc -eq 0 ] && [ "$(cat "$SNAP/log")" = "$mode" ]; then
        echo "ok: test-snapshots-$mode"
    else
        echo "FAIL: test-snapshots-$mode: rc=$rc runs=$(tr '\n' ' ' <"$SNAP/log"): $out"
        fails=$((fails+1))
    fi
done

# --- every build.py run is told how many modules to compile at once ---------
# rz builds a package itself, so build.py is run for its test file alone,
# unless --debug keeps the build's artifacts. A fake build.py logs `<verb> <package> <RITZ_BUILD_JOBS>`. One package's run
# takes -j, else rz.toml's max_jobs, and an exported RITZ_BUILD_JOBS outranks
# both; a unit of the sweep's pool compiles one module at a time.
JOBSWS=$TMP/jobsws
mkdir -p "$JOBSWS/projects/ritz" "$JOBSWS/projects/apkg/test" "$JOBSWS/projects/need" "$JOBSWS/tmp"
cp "$BIN" "$JOBSWS/bin-rz"
cat >"$JOBSWS/projects/ritz/build.py" <<'PY'
#!/usr/bin/env python3
"""Fake build.py: log the verb, the package and the job count it was given."""
import json, os, sys

argv = sys.argv
with open(os.environ["JOBS_LOG"], "a") as f:
    f.write(f"{argv[1]} {os.path.basename(argv[2])} {os.environ.get('RITZ_BUILD_JOBS')}\n")
if "--unit-result" in argv:
    with open(argv[argv.index("--unit-result") + 1], "w") as f:
        f.write(json.dumps({"status": "pass", "passed": 1, "failed": 0,
                            "skipped": 0, "wall_ms": 1}))
PY
# A script [[bin]] is a target rz's own build skips: it needs no compiler.
printf '%s\n' '[package]' 'name = "apkg"' 'version = "0.1.0"' '[[bin]]' 'name = "apkg"' \
    'path = "run.sh"' '[test]' 'needs = ["../need"]' >"$JOBSWS/projects/apkg/ritz.toml"
printf '%s\n' '[package]' 'name = "need"' 'version = "0.1.0"' '[[bin]]' 'name = "need"' \
    'path = "run.sh"' >"$JOBSWS/projects/need/ritz.toml"
printf '%s\n' '[[test]]' 'fn t() -> i32' '    0' >"$JOBSWS/projects/apkg/test/test_one.ritz"
printf '%s\n' '[workspace]' 'name = "jobsfixture"' 'version = "0.1.0"' \
    'members = ["projects/*"]' '[build]' 'max_jobs = 3' >"$JOBSWS/rz.toml"
# expect_runs NAME EXPORTED RUNS ARG...: `rz test ARG...` with RITZ_BUILD_JOBS
# exported as EXPORTED ("" for unset) runs build.py for exactly RUNS.
expect_runs() {
    local name=$1 exported=$2 want=$3 out rc got; shift 3
    : >"$JOBSWS/log"
    out=$(cd "$JOBSWS" && unset RITZ_BUILD_JOBS && { [ -z "$exported" ] || export RITZ_BUILD_JOBS=$exported; } \
        && JOBS_LOG=$JOBSWS/log TMPDIR=$JOBSWS/tmp "$JOBSWS/bin-rz" test "$@" 2>&1 </dev/null); rc=$?
    got=$(sort -u "$JOBSWS/log")
    if [ $rc -eq 0 ] && [ "$got" = "$want" ]; then
        echo "ok: test-build-jobs-$name"
    else
        echo "FAIL: test-build-jobs-$name: rc=$rc want: $(tr '\n' ';' <<<"$want") got: $(tr '\n' ';' <<<"$got"): $out"
        fails=$((fails+1))
    fi
}
# expect_jobs NAME EXPORTED WANT ARG...: WANT goes to both builds and the file run.
expect_jobs() {
    local name=$1 exported=$2 want=$3; shift 3
    expect_runs "$name" "$exported" \
        "$(printf '%s\n' "build apkg $want" "build need $want" "test apkg $want")" "$@"
}
expect_jobs cli "" 5 apkg -j5 --debug
expect_jobs config "" 3 apkg --debug
expect_jobs exported 2 2 apkg -j5 --debug
expect_runs own-build "" "test apkg 5" apkg -j5
expect_runs pool "" "test apkg 1" --all -j4
expect_runs pool-exported 2 "test apkg 1" --all -j4
expect_runs serial-sweep "" "test apkg 1" --all -j1
expect test-bad-jobs 2 '^rz: -j must be a positive integer$' \
    -- env -C "$JOBSWS" "$JOBSWS/bin-rz" test apkg -j0

# --- concurrent runs must not share one outcome file ------------------------
# Every file run writes its verdict to $TMPDIR/rz-test/unit-result*.json, and
# ci-local's parallel jobs share one TMPDIR. A fixed path let one `rz test`
# unlink/read/write another's file: a passing run spuriously failed, and the
# reverse read a peer's PASS and masked a failure. Drive two processes
# through a fake build.py that records the result path each was handed, and
# stagger them (the failing child lingers after writing FAIL) so the mask
# happens every time unless the paths differ.
RACE=$TMP/race
mkdir -p "$RACE/projects/ritz" "$RACE/projects/failpkg/test" \
         "$RACE/projects/passpkg/test" "$RACE/tmp"
cp "$BIN" "$RACE/bin-rz"
cat >"$RACE/projects/ritz/build.py" <<'PY'
#!/usr/bin/env python3
"""Fake build.py for the concurrent-run regression: `rz test` hands each file
run a --unit-result path. Record it and write the verdict, so the test can
see whether two concurrent runs share one file."""
import json, os, sys, time

argv = sys.argv

def flag(name):
    return argv[argv.index(name) + 1]

if len(argv) > 1 and argv[1] == "test" and "--unit-file" in argv:
    tfile = flag("--unit-file")
    result = flag("--unit-result")
    log = os.environ.get("RACE_RESULT_LOG")
    if log:
        with open(log, "a") as f:
            f.write(result + "\n")
    if "fail" in tfile:
        with open(result, "w") as f:
            f.write(json.dumps({"status": "fail", "passed": 0, "failed": 1,
                                "skipped": 0, "wall_ms": 1}))
        marker = os.environ.get("RACE_FAIL_WRITTEN")
        if marker:
            open(marker, "w").close()
        # Linger after writing: under a shared path the peer's PASS lands
        # here before this run is read, masking the failure.
        time.sleep(2)
        sys.exit(1)
    marker = os.environ.get("RACE_FAIL_WRITTEN")
    if marker:
        deadline = time.time() + 5
        while not os.path.exists(marker) and time.time() < deadline:
            time.sleep(0.01)
    with open(result, "w") as f:
        f.write(json.dumps({"status": "pass", "passed": 1, "failed": 0,
                            "skipped": 0, "wall_ms": 1}))
    sys.exit(0)
sys.exit(0)
PY
for p in failpkg passpkg; do
    printf '%s\n' '[package]' "name = \"$p\"" 'version = "0.1.0"' \
        '[[bin]]' "name = \"$p\"" 'path = "run.sh"' \
        >"$RACE/projects/$p/ritz.toml"
done
printf '%s\n' '[[test]]' 'fn t() -> i32' '    0' \
    >"$RACE/projects/failpkg/test/test_fail.ritz"
printf '%s\n' '[[test]]' 'fn t() -> i32' '    0' \
    >"$RACE/projects/passpkg/test/test_pass.ritz"
: >"$RACE/results.txt"
export RACE_RESULT_LOG=$RACE/results.txt RACE_FAIL_WRITTEN=$RACE/fail-written
( cd "$RACE" && TMPDIR=$RACE/tmp "$RACE/bin-rz" test failpkg >"$RACE/fail.out" 2>&1 ) &
fail_pid=$!
# Start the passing run only after the failing child wrote FAIL, so the two
# process lifetimes overlap deterministically rather than by luck.
for _ in $(seq 200); do [ -e "$RACE/fail-written" ] && break; sleep 0.01; done
( cd "$RACE" && TMPDIR=$RACE/tmp "$RACE/bin-rz" test passpkg >"$RACE/pass.out" 2>&1 ) &
pass_pid=$!
wait "$fail_pid"; fail_rc=$?
wait "$pass_pid"; pass_rc=$?
if [ ! -e "$RACE/fail-written" ]; then
    echo "FAIL: test-concurrent-no-mask: failing child never ran: $(tail -3 "$RACE/fail.out")"
    fails=$((fails+1))
elif [ "$fail_rc" -eq 0 ]; then
    echo "FAIL: test-concurrent-no-mask: failing run reported success (masked): $(tail -4 "$RACE/fail.out")"
    fails=$((fails+1))
elif [ "$pass_rc" -ne 0 ]; then
    echo "FAIL: test-concurrent-no-mask: passing run reported failure: $(tail -4 "$RACE/pass.out")"
    fails=$((fails+1))
elif [ "$(sort -u "$RACE/results.txt" | wc -l)" -ne 2 ]; then
    echo "FAIL: test-concurrent-unique-path: concurrent runs shared a result file: $(cat "$RACE/results.txt")"
    fails=$((fails+1))
else
    echo "ok: test-concurrent-runs"
fi
unset RACE_RESULT_LOG RACE_FAIL_WRITTEN

# --- `test --all -j N` runs units across packages ---------------------------
# Three packages, five test files, a fake build.py that takes a second per
# file: -j 1 and -j 4 must print the same PKG verdicts and Σ lines, a failing
# file fails only its own package, and four workers must run files at the same
# time while one never does. Each fake run logs its start and end, so overlap
# is read from those spans, not from wall time a loaded host can stretch.
SWEEP=$TMP/sweepws
mkdir -p "$SWEEP/projects/ritz"
cp "$BIN" "$SWEEP/bin-rz"
cat >"$SWEEP/projects/ritz/build.py" <<'PY'
#!/usr/bin/env python3
"""Fake build.py: a file run takes a second, appends its start and end to
$SWEEP_SPANS, and passes unless its name says fail."""
import json, os, sys, time

argv = sys.argv
if len(argv) > 1 and argv[1] == "test" and "--unit-file" in argv:
    start = time.monotonic_ns()
    time.sleep(1)
    with open(os.environ["SWEEP_SPANS"], "a") as spans:
        spans.write(f"{start} {time.monotonic_ns()}\n")
    status = "fail" if "fail" in argv[argv.index("--unit-file") + 1] else "pass"
    failed = 1 if status == "fail" else 0
    with open(argv[argv.index("--unit-result") + 1], "w") as f:
        f.write(json.dumps({"status": status, "passed": 1 - failed,
                            "failed": failed, "skipped": 0, "wall_ms": 1000}))
    sys.exit(failed)
sys.exit(0)
PY
# A script [[bin]] is a target rz's own build skips: it needs no compiler.
for p in apkg bpkg cpkg; do
    mkdir -p "$SWEEP/projects/$p/test"
    printf '[package]\nname = "%s"\nversion = "0.1.0"\n[[bin]]\nname = "%s"\npath = "run.sh"\n' "$p" "$p" >"$SWEEP/projects/$p/ritz.toml"
done
for f in apkg/test/test_one apkg/test/test_two bpkg/test/test_fail bpkg/test/test_ok cpkg/test/test_one; do
    printf '%s\n' '[[test]]' 'fn t() -> i32' '    0' >"$SWEEP/projects/$f.ritz"
done
printf '%s\n' '[workspace]' 'name = "sweepfixture"' 'version = "0.1.0"' \
    'members = ["projects/*"]' >"$SWEEP/rz.toml"
sweep() {
    : >"$SWEEP/j$1.spans"
    ( cd "$SWEEP" && SWEEP_SPANS=$SWEEP/j$1.spans TMPDIR=$SWEEP/tmp "$SWEEP/bin-rz" test --all -j "$1" ) >"$SWEEP/j$1.out" 2>&1
    echo $? >"$SWEEP/j$1.rc"
}
# The most file runs that were in flight at one instant, from j<N>.spans.
most_at_once() {
    python3 -c '
import sys
edges = []
for line in open(sys.argv[1]):
    start, end = map(int, line.split())
    edges += [(start, 1), (end, -1)]
now = peak = 0
for _, step in sorted(edges):
    now += step
    peak = max(peak, now)
print(peak)' "$SWEEP/j$1.spans"
}
mkdir -p "$SWEEP/tmp"
sweep 1
sweep 4
verdicts() { grep -E '^(PKG |  Σ|✗ Failed test)' "$SWEEP/j$1.out"; }
if [ "$(cat "$SWEEP/j1.rc")" != 1 ] || [ "$(cat "$SWEEP/j4.rc")" != 1 ]; then
    echo "FAIL: test-all-jobs-exit: j1=$(cat "$SWEEP/j1.rc") j4=$(cat "$SWEEP/j4.rc"): $(tail -5 "$SWEEP/j4.out")"
    fails=$((fails+1))
elif [ "$(verdicts 1)" != "$(verdicts 4)" ]; then
    echo "FAIL: test-all-jobs-parity: -j 1 and -j 4 differ:"; diff <(verdicts 1) <(verdicts 4)
    fails=$((fails+1))
elif ! verdicts 4 | grep -q '^PKG FAIL bpkg$' || [ "$(verdicts 4 | grep -c '^PKG PASS')" -ne 2 ]; then
    echo "FAIL: test-all-jobs-isolation: a failing file must fail only its package: $(verdicts 4)"
    fails=$((fails+1))
elif [ "$(wc -l <"$SWEEP/j1.spans")" -ne 5 ] || [ "$(wc -l <"$SWEEP/j4.spans")" -ne 5 ]; then
    echo "FAIL: test-all-jobs-spans: want 5 file runs each, got -j 1 $(wc -l <"$SWEEP/j1.spans"), -j 4 $(wc -l <"$SWEEP/j4.spans")"
    fails=$((fails+1))
elif [ "$(most_at_once 1)" -ne 1 ] || [ "$(most_at_once 4)" -lt 2 ]; then
    echo "FAIL: test-all-jobs-overlap: most file runs at once: -j 1 $(most_at_once 1) (want 1), -j 4 $(most_at_once 4) (want 2+)"
    fails=$((fails+1))
else
    echo "ok: test-all-jobs"
fi

# The spec tier at any -j: apkg runs only its `[test] spec` file, bpkg (no
# list) only its build, so its failing file never runs, and cpkg, named by
# --full, every file. dpkg, test-only with no list, has no build to wait on
# and still gets its verdict. Two file runs, a build-only note each for bpkg
# and dpkg, and a green sweep, serial or pooled.
printf '[test]\nspec = ["test/test_one.ritz"]\n' >>"$SWEEP/projects/apkg/ritz.toml"
mkdir -p "$SWEEP/projects/dpkg/test"
printf '[package]\nname = "dpkg"\nversion = "0.1.0"\n[build]\ntest_only = true\n' \
    >"$SWEEP/projects/dpkg/ritz.toml"
printf '%s\n' '[[test]]' 'fn t() -> i32' '    0' >"$SWEEP/projects/dpkg/test/test_one.ritz"
spec_sweep() {
    : >"$SWEEP/s$1.spans"
    ( cd "$SWEEP" && SWEEP_SPANS=$SWEEP/s$1.spans TMPDIR=$SWEEP/tmp "$SWEEP/bin-rz" \
        test --all --tier spec --full cpkg -j "$1" ) >"$SWEEP/s$1.out" 2>&1
    echo $? >"$SWEEP/s$1.rc"
}
spec_sweep 1
spec_sweep 4
for j in 1 4; do
    if [ "$(cat "$SWEEP/s$j.rc")" != 0 ] || [ "$(wc -l <"$SWEEP/s$j.spans")" -ne 2 ] \
        || [ "$(grep -c '^PKG PASS' "$SWEEP/s$j.out")" -ne 4 ] \
        || [ "$(grep -c '^  spec tier: no \[test\] spec list, build only$' "$SWEEP/s$j.out")" -ne 2 ]; then
        echo "FAIL: test-all-spec-tier: -j $j rc=$(cat "$SWEEP/s$j.rc") file runs=$(wc -l <"$SWEEP/s$j.spans") (want 0, 2): $(grep -E '^(PKG |  spec|error)' "$SWEEP/s$j.out")"
        fails=$((fails+1))
    else
        echo "ok: test-all-spec-tier -j $j"
    fi
done

# A package's test file spawns the binary its build unit produces: at -j 8 the
# file must not start before the build finishes.
BINWS=$TMP/binws
mkdir -p "$BINWS/projects/binpkg/src" "$BINWS/projects/binpkg/test"
cat >"$BINWS/projects/binpkg/ritz.toml" <<'TOML'
[package]
name = "binpkg"
version = "0.1.0"
sources = ["src"]

[[bin]]
name = "binpkg"
entry = "main::main"
TOML
printf 'fn main() -> i32\n    7\n' >"$BINWS/projects/binpkg/src/main.ritz"
printf '%s\n' 'import ritzlib.fs { is_file }' '' '[[test]]' \
    'fn test_binary_is_built() -> i32' \
    '    assert is_file("build/debug/binpkg"), "the build ran first"' '    0' \
    >"$BINWS/projects/binpkg/test/test_spawns_bin.ritz"
printf '%s\n' '[workspace]' 'name = "binfixture"' 'version = "0.1.0"' \
    'members = ["projects/*"]' >"$BINWS/rz.toml"
mkdir -p "$BINWS/tmp"
( cd "$BINWS" && TMPDIR=$BINWS/tmp "$BIN" test --all -j 8 ) >"$BINWS/out" 2>&1
binrc=$?
if [ "$binrc" != 0 ] || ! grep -q '^PKG PASS binpkg$' "$BINWS/out"; then
    echo "FAIL: test-all-jobs-build-first: a test file ran before its package's build: $(tail -5 "$BINWS/out")"
    fails=$((fails+1))
else
    echo "ok: test-all-jobs-build-first"
fi
}

# --- part sweep-reuse: `test --all` compiles nothing `build --all` compiled
part_sweep_reuse() {
# One package, real compiler, a store of its own. The store keeps a meta file
# per object, naming the source it was compiled from: a module with two was
# compiled twice. The gate builds and tests in two worktrees, so the store is
# all the test has of the build: build/ is removed between them.
local W=$TMP/reusews P=$TMP/reusews/projects/reuse
mkdir -p "$P/src" "$P/test/support" "$W/tmp"
export RITZ_CACHE_DIR=$W/cas RZ_TEST_COST_HISTORY=$W/costs
printf '%s\n' '[workspace]' 'name = "reusefixture"' 'version = "0.1.0"' \
    'members = ["projects/*"]' >"$W/rz.toml"
cat >"$P/ritz.toml" <<'TOML'
[package]
name = "reuse"
version = "0.1.0"
sources = ["src"]

[[bin]]
name = "reuse"
entry = "main::main"
TOML
printf 'pub fn answer() -> i32\n    42\n' >"$P/src/answer.ritz"
printf 'import src.answer { answer }\n\nfn main() -> i32\n    answer()\n' >"$P/src/main.ritz"
printf 'pub fn expected() -> i32\n    42\n' >"$P/test/support/expected.ritz"
for t in one two; do
    printf '%s\n' 'import src.answer { answer }' 'import test.support.expected { expected }' '' \
        '[[test]]' "fn test_answer_$t() -> i32" \
        '    assert answer() == expected(), "the answer"' '    0' >"$P/test/test_$t.ritz"
done
reuse_run() { ( cd "$W" && TMPDIR=$W/tmp timeout 600 "$BIN" "$@" ) >"$W/out" 2>&1; }
# compiles SOURCE: how many objects of the package's SOURCE the store holds.
# rz names a module by its path in the workspace, build.py one outside its own
# tree by its basename.
compiles() {
    python3 - "$RITZ_CACHE_DIR" "$1" <<'PY'
import json, pathlib, sys
metas = pathlib.Path(sys.argv[1], "meta").glob("*/*.json")
modules = [json.loads(m.read_text())["module"] for m in metas]
names = [m if isinstance(m, str) else m[0] for m in modules]
wanted = (f"projects/reuse/{sys.argv[2]}", f"ext/{pathlib.Path(sys.argv[2]).name}")
print(sum(name in wanted for name in names))
PY
}
# sweep_reuse_check NAME WANT_RC PATTERN SOURCE=COUNT...: the last run's
# status, a line of its output, and how often each source has been compiled.
sweep_reuse_check() {
    local name=$1 want=$2 pat=$3 got=$rc bad="" pair n; shift 3
    [ "$got" -eq "$want" ] || bad="exit $got, want $want;"
    grep -qE -- "$pat" "$W/out" || bad="$bad no line /$pat/;"
    for pair in "$@"; do
        n=$(compiles "${pair%=*}")
        [ "$n" -eq "${pair#*=}" ] || bad="$bad ${pair%=*} compiled $n times, want ${pair#*=};"
    done
    if [ -z "$bad" ]; then
        echo "ok: $name"
    else
        echo "FAIL: $name: $bad $(tail -12 "$W/out")"; fails=$((fails+1))
    fi
}
local rc
reuse_run build --all -j 4; rc=$?
sweep_reuse_check sweep-reuse-build 0 '^PKG PASS reuse$' src/answer.ritz=1 src/main.ritz=1
rm -rf "$P/build"
reuse_run test --all -j 4; rc=$?
sweep_reuse_check sweep-reuse-test 0 '^PKG PASS reuse$' \
    src/answer.ritz=1 src/main.ritz=1 test/support/expected.ritz=1
# An edit after the build reaches the binary and the tests.
sed -i 's/42/43/' "$P/src/answer.ritz"
reuse_run test --all -j 4; rc=$?
sweep_reuse_check sweep-reuse-edit-is-seen 1 '^PKG FAIL reuse$' src/answer.ritz=2
"$P/build/debug/reuse"; rc=$?
sweep_reuse_check sweep-reuse-edit-is-built 43 '^PKG FAIL reuse$'
sed -i 's/43/42/' "$P/src/answer.ritz"
# A module only the tests import that does not compile fails the package,
# once, and none of its files runs.
printf 'pub fn expected() -> i32\n    nowhere\n' >"$P/test/support/expected.ritz"
reuse_run test --all -j 4; rc=$?
sweep_reuse_check sweep-reuse-broken-module 1 'module objects failed to compile'
if [ "$(grep -c 'module objects failed to compile' "$W/out")" -ne 1 ] \
        || grep -qE 'test_(one|two)\.ritz' "$W/out"; then
    echo "FAIL: sweep-reuse-broken-module-once: $(cat "$W/out")"; fails=$((fails+1))
else
    echo "ok: sweep-reuse-broken-module-once"
fi
# A package that does not build fails there: no test object, no file.
printf 'pub fn answer() -> i32\n    nowhere\n' >"$P/src/answer.ritz"
reuse_run test --all -j 4; rc=$?
sweep_reuse_check sweep-reuse-broken-build 1 'Failed to build reuse'
if grep -qE 'module objects failed|Running 2 .ritz' "$W/out"; then
    echo "FAIL: sweep-reuse-broken-build-skips: $(cat "$W/out")"; fails=$((fails+1))
else
    echo "ok: sweep-reuse-broken-build-skips"
fi
# Nothing of a sweep's objects outlives it.
if ls "$W"/tmp/rz-test/*objects* >/dev/null 2>&1; then
    echo "FAIL: sweep-reuse-no-leftovers: $(ls "$W/tmp/rz-test")"; fails=$((fails+1))
else
    echo "ok: sweep-reuse-no-leftovers"
fi
}

# --- part generate: [[generate]] programs run during `rz build`, built and run for real
part_generate() {
G=$TMP/genws
P=$G/projects/game
export RITZ_CACHE_DIR=$G/cas
mkdir -p "$P/src" "$P/assets" "$P/test" "$G/projects/user/src"
printf '%s\n' '[workspace]' 'name = "genfixture"' 'version = "0.1.0"' \
    'members = ["projects/*"]' >"$G/rz.toml"
# `table` makes the source `game` compiles; `shade`, a Harland program, makes
# a file from assets/. Each adds a line to <name>.runs.
cat >"$P/ritz.toml" <<'TOML'
[package]
name = "game"
version = "0.1.0"
sources = ["src"]

[[bin]]
name = "game"
entry = "main::main"

[[bin]]
name = "table"
entry = "table::main"

[[bin]]
name = "shade"
entry = "shade::main"
target = "x86_64-unknown-none"
target_os = "harland"
freestanding = true
link_runtime = true

[bin.shade.linker]
script = "HARLAND_LD"

[bin.shade.flags]
pic = true

[[generate]]
name = "tables"
bin = "table"
args = ["7"]
inputs = []
outputs = ["src/made.ritz"]

[[generate]]
name = "shaders"
bin = "shade"
inputs = ["assets"]
outputs = ["build/shaders"]
TOML
sed -i "s|HARLAND_LD|$ROOT/projects/ritz/runtime/harland/linker_pie.ld|" "$P/ritz.toml"
cat >"$P/src/main.ritz" <<'RITZ'
import src.made { MADE }

pub fn main() -> i32
    MADE
RITZ
cat >"$P/src/count.ritz" <<'RITZ'
import ritzlib.fs { read_file, write_file }
import ritzlib.result { Result }
import ritzlib.string { String, string_new }
import ritzlib.strview { StrView }

# Add a line to the file at `path`.
pub fn count(path: StrView)
    var text: String = match read_file(path)
        Ok(t) => t
        Err(_) => string_new()
    text.push_str("x\n")
    write_file(path, text.as_view())
RITZ
cat >"$P/src/table.ritz" <<'RITZ'
import ritzlib.fs { write_file }
import ritzlib.span { Span }
import ritzlib.string { String, string_new }
import ritzlib.strview { StrView }
import src.count { count }

pub fn main(args: Span<StrView>) -> i32
    count("table.runs")
    var text: String = string_new()
    format_into(@&text, "pub const MADE: i32 = {args[1]}\n")
    write_file("src/made.ritz", text.as_view())
    0
RITZ
cat >"$P/src/shade.ritz" <<'RITZ'
import ritzlib.fs { mkdir_all, read_file, write_file }
import ritzlib.result { Result }
import ritzlib.string { String }
import ritzlib.strview { StrView }
import src.count { count }

pub fn main() -> i32
    count("shade.runs")
    let text: String = match read_file("assets/a.frag")
        Ok(t) => t
        Err(_) => return 1
    if text.as_view().contains("bad")
        eprint("a.frag: bad shader\n")
        return 3
    mkdir_all("build/shaders")
    write_file("build/shaders/a.spv", text.as_view())
    0
RITZ
cat >"$P/test/test_made.ritz" <<'RITZ'
import src.made { MADE }

[[test]]
fn test_a_test_sees_the_generated_source() -> i32
    assert MADE == 9, "made with the manifest's argument"
    0
RITZ
echo one >"$P/assets/a.frag"
gen() { ( cd "$G" && timeout 300 "$BIN" "$@" ) >"$G/out" 2>&1; }
runs() { if [ -f "$P/$1.runs" ]; then wc -l <"$P/$1.runs"; else echo 0; fi; }
# gcheck NAME RC WANT-RC TABLE-RUNS SHADE-RUNS [PATTERN]
gcheck() {
    local got="rc=$2 table=$(runs table) shade=$(runs shade)" want="rc=$3 table=$4 shade=$5"
    if [ "$got" != "$want" ]; then
        echo "FAIL: generate-$1: $got, want $want: $(cat "$G/out")"; fails=$((fails+1))
    elif [ -n "${6:-}" ] && ! grep -qE -- "$6" "$G/out"; then
        echo "FAIL: generate-$1: output lacks /$6/: $(cat "$G/out")"; fails=$((fails+1))
    else
        echo "ok: generate-$1"
    fi
}
# The Harland program runs on Linux, apart from the one built for Harland.
gen build game; gcheck build $? 0 1 1
"$P/build/debug/game"; rc=$?
[ "$(cat "$P/build/shaders/a.spv")" = one ] || rc="$rc, no shader"
[ "$rc" = 7 ] && echo "ok: generate-source-compiled" \
    || { echo "FAIL: generate-source-compiled: $rc, want 7"; fails=$((fails+1)); }
if [ -x "$P/build/debug/host/shade" ] && [ -e "$P/build/debug/shade.elf" ]; then
    echo "ok: generate-host-apart"
else
    echo "FAIL: generate-host-apart: $(ls "$P/build/debug" "$P/build/debug/host")"; fails=$((fails+1))
fi
gen build game; gcheck current $? 0 1 1 'shaders up to date'
echo two >"$P/assets/a.frag"
gen build game --target-os harland; gcheck cross-os $? 0 1 2
[ "$(cat "$P/build/shaders/a.spv")" = two ] && echo "ok: generate-cross-os-output" \
    || { echo "FAIL: generate-cross-os-output: $(cat "$G/out")"; fails=$((fails+1)); }
sed -i 's/args = \["7"\]/args = ["9"]/' "$P/ritz.toml"
gen build game --bin game; gcheck bin $? 0 2 2
gen run game; gcheck run $? 9 2 2
rm "$P/src/made.ritz"
gen test game -j4; gcheck test $? 0 3 2 '1 passed'
# A failed run fails the build, each time, and the package's targets wait.
echo bad >"$P/assets/a.frag"; rm "$P/build/debug/game"
gen build game; gcheck fails $? 1 3 3 'shade exited with 3'
gen build game; gcheck fails-again $? 1 3 4 'a.frag: bad shader'
[ ! -e "$P/build/debug/game" ] && echo "ok: generate-fails-first" \
    || { echo "FAIL: generate-fails-first: game was built"; fails=$((fails+1)); }
echo three >"$P/assets/a.frag"
gen build game; gcheck mended $? 0 3 5
# An image's tools link Harland programs, so a build with them (stubs here)
# makes the files with programs built for Linux first.
mkdir -p "$G/img/bin" "$G/img/lib" "$G/img/share/ritzlib"
ln -s /bin/true "$G/img/bin/ritz1"; ln -s /bin/true "$G/img/bin/rllvm"; ln -s /bin/true "$G/img/bin/rld"
echo five >"$P/assets/a.frag"
gen build game --image-root "$G/img" --bin shade; gcheck image-root $? 0 3 6
echo bad >"$P/assets/a.frag"
gen build game --image-root "$G/img" --bin shade; gcheck image-root-fails $? 1 3 7 'shade exited with 3'
# Depending on a package does not run its generators.
echo four >"$P/assets/a.frag"
printf '%s\n' '[package]' 'name = "user"' 'version = "0.1.0"' 'sources = ["src"]' \
    '[dependencies]' 'game = { path = "../game" }' '[[bin]]' 'name = "user"' \
    'entry = "main::main"' >"$G/projects/user/ritz.toml"
printf '%s\n' 'pub fn main() -> i32' '    0' >"$G/projects/user/src/main.ritz"
gen build user; gcheck dependency $? 0 3 7
# A package that was fetched does not run one.
printf '%s\n' '[package]' 'name = "game"' >"$P/ritz-package.toml"
gen build game; gcheck installed $? 1 3 7 'installed package'
rm "$P/ritz-package.toml"
# In no workspace: run when it is what was asked for, not when the tests of
# another package need it.
rm -rf "$P/build"; mkdir -p "$TMP/alone/app/src" "$TMP/alone/app/test"; cp -r "$P" "$TMP/alone/game"
printf '%s\n' '[package]' 'name = "app"' 'version = "0.1.0"' '[test]' 'needs = ["../game"]' \
    >"$TMP/alone/app/ritz.toml"
cp "$G/projects/user/src/main.ritz" "$TMP/alone/app/src/main.ritz"
printf '%s\n' '[[test]]' 'fn test_nothing() -> i32' '    0' >"$TMP/alone/app/test/test_app.ritz"
P=$TMP/alone/game
gen test "$TMP/alone/app" -j4; gcheck standalone-needed $? 1 3 7 'no rz.toml'
echo six >"$P/assets/a.frag"
gen test "$P" -j4; gcheck standalone $? 0 4 8 '1 passed'
P=$G/projects/game
# One whose program does not build here fails by name.
echo 'pub fn main() -> i32' >"$P/src/shade.ritz"; echo '    nothing()' >>"$P/src/shade.ritz"
gen build game; gcheck unbuildable $? 1 4 7 'shaders: its \[\[bin\]\] shade did not build here'
}

# --- part windows: a Windows [[bin]] links as a PE, and runs where the host runs one
part_windows() {
W=$TMP/winws
P=$W/projects/hello
export RITZ_CACHE_DIR=$W/cas
mkdir -p "$P/src"
printf '%s\n' '[workspace]' 'name = "winfixture"' 'version = "0.1.0"' \
    'members = ["projects/*"]' >"$W/rz.toml"
cat >"$P/ritz.toml" <<'TOML'
[package]
name = "hello"
version = "0.1.0"
sources = ["src"]

[[bin]]
name = "hello"
entry = "main::main"
target_os = "windows"
freestanding = true
link_runtime = true
TOML
cp "$PWD/testdata/windows/selfcheck.ritz" "$P/src/main.ritz"
win() { ( cd "$W" && timeout 600 "$BIN" "$@" ) >"$W/out" 2>&1; }
EXE=$P/build/debug/hello.exe
win build hello; rc=$?
if [ $rc -eq 0 ] && [ "$(head -c 2 "$EXE" 2>/dev/null)" = MZ ]; then
    echo "ok: windows-links-a-pe"
else
    echo "FAIL: windows-links-a-pe: rc=$rc: $(cat "$W/out")"; fails=$((fails+1))
fi
# Every name the image imports comes from a DLL the link was told about.
if strings "$EXE" 2>/dev/null | grep -qi '^kernel32\.dll$'; then
    echo "ok: windows-imports-kernel32"
else
    echo "FAIL: windows-imports-kernel32: $(strings "$EXE" 2>/dev/null | grep -i '\.dll$')"
    fails=$((fails+1))
fi
# WSL runs a PE from the Linux shell; no other host here does.
if [ -e /proc/sys/fs/binfmt_misc/WSLInterop ] && ( cd "$P" && "$EXE" one "two words" ) >"$W/ran" 2>&1; then
    if grep -q '^FAIL' "$W/ran" || ! grep -q '^  \[two words\]$' "$W/ran" \
        || ! grep -q '^0 failed' "$W/ran"; then
        echo "FAIL: windows-selfcheck: $(cat "$W/ran")"; fails=$((fails+1))
    else
        echo "ok: windows-selfcheck ($(grep -c '^ok' "$W/ran") checks on Windows)"
    fi
elif [ -e /proc/sys/fs/binfmt_misc/WSLInterop ]; then
    echo "FAIL: windows-selfcheck: $(cat "$W/ran")"; fails=$((fails+1))
else
    echo "skip: windows-selfcheck (this host runs no PE; WSL does)"
fi
# The PE optional header's Subsystem: 3 is a console program, 2 a GUI one.
pe_subsystem() {
    local pe; pe=$(od -An -tu4 -j60 -N4 "$1" 2>/dev/null | tr -d ' ')
    od -An -tu2 -j$((${pe:-0} + 92)) -N2 "$1" 2>/dev/null | tr -d ' '
}
# wcheck NAME RC WANT-RC WANT-SUBSYSTEM('' when nothing is linked) [PATTERN]
wcheck() {
    local got="rc=$2 subsystem=$(pe_subsystem "$EXE")" want="rc=$3 subsystem=$4"
    if [ "$got" != "$want" ]; then
        echo "FAIL: windows-$1: $got, want $want: $(cat "$W/out")"; fails=$((fails+1))
    elif [ -n "${5:-}" ] && ! grep -q -- "$5" "$W/out"; then
        echo "FAIL: windows-$1: output lacks /$5/: $(cat "$W/out")"; fails=$((fails+1))
    else
        echo "ok: windows-$1"
    fi
}
wcheck console-by-default 0 0 3
# A bin that names the GUI subsystem is linked again, as one.
printf '%s\n' '' '[bin.hello.linker]' 'subsystem = "gui"' >>"$P/ritz.toml"
win build hello; wcheck gui-subsystem $? 0 2
# Started with no standard streams, as from the desktop, a GUI program's
# prints go nowhere and it still ends with main's status. `start` passes it
# none; it runs from a folder of Windows' own, which cmd.exe can stand in.
if [ -e /proc/sys/fs/binfmt_misc/WSLInterop ] && command -v cmd.exe >/dev/null; then
    stage=$(wslpath -u "$(cd /mnt/c && cmd.exe /c 'echo %TEMP%' 2>/dev/null | tr -d '\r')")
    stage=${stage:?}/rz-test-windows-$$
    mkdir -p "$stage" && cp "$EXE" "$stage/hello.exe"
    got=$(cd "$stage" && timeout 120 cmd.exe /c 'start /wait hello.exe & call echo status=%^errorlevel%' \
        2>/dev/null | tr -d '\r' | tail -1)
    rm -rf "${stage:?}"
    [ "$got" = status=0 ] && echo "ok: windows-gui-without-streams" \
        || { echo "FAIL: windows-gui-without-streams: $got, want status=0"; fails=$((fails+1)); }
else
    echo "skip: windows-gui-without-streams (this host runs no PE; WSL does)"
fi
# A bin that names a screensaver is written as that `.scr` too: the same
# image, put back when it is gone, and never outside the build's folder.
SCR=$P/build/debug/rain.scr
scheck() {              # NAME RC WANT-RC WANT(same|none)
    local got=none; [ -e "$SCR" ] && got=differs; cmp -s "$EXE" "$SCR" && got=same
    if [ "$2" != "$3" ] || [ "$got" != "$4" ]; then
        echo "FAIL: windows-$1: rc=$2 scr=$got, want rc=$3 scr=$4: $(cat "$W/out")"
        fails=$((fails+1))
    else
        echo "ok: windows-$1"
    fi
}
printf '%s\n' 'screensaver = "rain"' >>"$P/ritz.toml"
win build hello; scheck screensaver-written $? 0 same
rm "$SCR"
win build hello; scheck screensaver-restored $? 0 same
sed -i 's|^screensaver = "rain"$|screensaver = "../rain"|' "$P/ritz.toml"
rm -f "$SCR" "$EXE"
win build hello; scheck screensaver-name-refused $? 1 none
[ ! -e "$P/build/rain.scr" ] && grep -q "'../rain'" "$W/out" && echo "ok: windows-screensaver-stays-inside" \
    || { echo "FAIL: windows-screensaver-stays-inside: $(cat "$W/out")"; fails=$((fails+1)); }
sed -i '/^screensaver = /d' "$P/ritz.toml"
# A Windows bin's `.s` files are assembled as COFF and linked in, so the
# image can carry a file.
C=$W/projects/carried
mkdir -p "$C/src"
cat >"$C/ritz.toml" <<'TOML'
[package]
name = "carried"
version = "0.1.0"
sources = ["src"]

[[bin]]
name = "carried"
entry = "main::main"
target_os = "windows"
freestanding = true
link_runtime = true

[bin.carried.asm]
files = ["carried.s"]
TOML
cp "$PWD/testdata/windows/carried.ritz" "$C/src/main.ritz"
cp "$PWD/testdata/windows/carried.s" "$C/carried.s"
printf 'held in the image\n' >"$C/carried.txt"
CEXE=$C/build/debug/carried.exe
win build carried; rc=$?
if [ $rc -ne 0 ] || [ "$(head -c 2 "$CEXE" 2>/dev/null)" != MZ ]; then
    echo "FAIL: windows-links-assembly: rc=$rc: $(cat "$W/out")"; fails=$((fails+1))
elif ! grep -aq 'held in the image' "$CEXE"; then
    echo "FAIL: windows-links-assembly: the image does not hold carried.txt"; fails=$((fails+1))
else
    echo "ok: windows-links-assembly"
fi
if [ -e /proc/sys/fs/binfmt_misc/WSLInterop ]; then
    got=$( cd "$C" && "$CEXE" 2>&1 | tr -d '\r' )
    if [ "$got" = "held in the image" ]; then
        echo "ok: windows-reads-what-it-carries"
    else
        echo "FAIL: windows-reads-what-it-carries: '$got'"; fails=$((fails+1))
    fi
else
    echo "skip: windows-reads-what-it-carries (this host runs no PE; WSL does)"
fi
# The file it carries is part of what the image is built from.
printf 'held anew\n' >"$C/carried.txt"
win build carried; rc=$?
if [ $rc -eq 0 ] && grep -aq 'held anew' "$CEXE" && ! grep -aq 'held in the image' "$CEXE"; then
    echo "ok: windows-carried-file-change-relinks"
else
    echo "FAIL: windows-carried-file-change-relinks: rc=$rc: $(cat "$W/out")"; fails=$((fails+1))
fi
# `as` writes ELF objects, which no PE is linked from: asked for, it is
# refused by name as a fault of the setup (3), and nothing is linked.
rm -f "$CEXE"
( cd "$W" && RITZ_ASM_PRODUCER=as timeout 600 "$BIN" build carried ) >"$W/out" 2>&1; rc=$?
if [ $rc -eq 3 ] && [ ! -e "$CEXE" ] && grep -q 'writes no COFF object' "$W/out"; then
    echo "ok: windows-as-assembler-refused"
else
    echo "FAIL: windows-as-assembler-refused: rc=$rc: $(cat "$W/out")"; fails=$((fails+1))
fi
# A name that is no subsystem is refused with the names that are.
sed -i 's/^subsystem = "gui"$/subsystem = "windowed"/' "$P/ritz.toml"
rm -f "$EXE"
win build hello; wcheck unknown-subsystem-refused $? 1 '' "'windowed'.*console.*gui"
# A DLL the link has no .def for is named, and nothing is linked.
sed -i 's/^subsystem = "windowed"$/libs = ["nosuchdll"]/' "$P/ritz.toml"
win build hello; wcheck unknown-dll-refused $? 1 '' 'nosuchdll'
}

# --- part sweep-slots: a sweep's -j is shared: a package compiles on every slot no other needs
part_sweep_slots() {
# `big` has 12 modules, each `small` one, and `after` waits for `dies`. A
# python3 shim logs each module compile as it starts and ends.
local W=$TMP/slotsws REAL p i
REAL=$(command -v python3)
export RITZ_CACHE_DIR=$W/cas RZ_TEST_COST_HISTORY=$W/costs
slots_package() {        # NAME MODULES [MANIFEST LINE...]
    local name=$1 n=$2 dir=$W/$ws/projects/$1 i; shift 2
    mkdir -p "$dir/src"
    { printf '%s\n' '[package]' "name = \"$name\"" 'version = "0.1.0"' 'sources = ["src"]' \
        '' '[[bin]]' "name = \"$name\"" 'entry = "main::main"' "$@"; } >"$dir/ritz.toml"
    : >"$dir/src/main.ritz"
    for ((i = 1; i < n; i++)); do
        printf 'pub fn %s%d() -> i32\n    0\n' "$name" "$i" >"$dir/src/$name$i.ritz"
        printf 'import src.%s%d { %s%d }\n' "$name" "$i" "$name" "$i" >>"$dir/src/main.ritz"
    done
    printf '\nfn main() -> i32\n    0' >>"$dir/src/main.ritz"
    for ((i = 1; i < n; i++)); do printf ' + %s%d()' "$name" "$i" >>"$dir/src/main.ritz"; done
    printf '\n' >>"$dir/src/main.ritz"
}
slots_workspace() {
    ws=$1; mkdir -p "$W/$ws/tmp"
    printf '%s\n' '[workspace]' "name = \"$ws\"" 'version = "0.1.0"' 'members = ["projects/*"]' \
        >"$W/$ws/rz.toml"
}
local ws
slots_workspace wide
slots_package big 12
for i in 1 2 3; do slots_package "small$i" 1; done
slots_workspace killed
slots_package dies 8
slots_package after 8 '' '[dependencies]' 'dies = { path = "../dies" }'
slots_workspace alone
slots_package big 12
mkdir -p "$W/shim"
# A compile in `dies` kills the package build that started it, once four run:
# the shim's parent is the module's worker, and that one's is the build.
# Every compile in `dies` outlives the build's reap by two seconds.
cat >"$W/shim/python3" <<EOF
#!/bin/bash
case "\$*" in *ritz0.py*/src/*.ritz*) ;; *) exec "$REAL" "\$@" ;; esac
pkg=\$(grep -oE 'projects/[a-z0-9]+/src/' <<<"\$*" | head -1 | cut -d/ -f2)
echo "START \$pkg \$(date +%s%N)" >>"\$SLOTS_LOG"
sleep 0.4
if [ "\$pkg" = dies ] && [ "\$(grep -c '^START dies' "\$SLOTS_LOG")" -ge 4 ] && mkdir "\$SLOTS_LOG.killed" 2>/dev/null; then
    build=\$(ps -o ppid= -p "\$PPID" | tr -d ' ')
    [ "\$(cat "/proc/\$build/comm")" = rz ] && kill -9 "\$build"
fi
if [ "\$pkg" = dies ]; then
    for i in \$(seq 50); do [ -d "\$SLOTS_LOG.killed" ] && break; sleep 0.1; done
    sleep 2
fi
"$REAL" "\$@"; rc=\$?
echo "END \$pkg \$(date +%s%N)" >>"\$SLOTS_LOG"
exit \$rc
EOF
chmod +x "$W/shim/python3"
slots_run() {            # LABEL WORKSPACE RZ-ARGS...: rc, and the log in $W/LABEL.log
    local label=$1 dir=$W/$2; shift 2
    : >"$W/$label.log"
    ( cd "$dir" && SLOTS_LOG=$W/$label.log PATH="$W/shim:$PATH" TMPDIR=$dir/tmp \
        timeout 300 "$BIN" "$@" --compiler ritz0 --no-cache ) >"$W/$label.out" 2>&1
}
# most LOG [PACKAGE]: the most compiles at one instant, and with PACKAGE the
# most since every other package's last one ended.
most() {
    python3 - "$@" <<'PY'
import sys
events = sorted((int(at), 1 if kind == "START" else -1, pkg)
                for kind, pkg, at in (line.split() for line in open(sys.argv[1])))
since = max((at for at, _, pkg in events if sys.argv[2:] and pkg != sys.argv[2]), default=0)
now = peak = 0
for at, step, _ in events:
    now += step
    if at > since:
        peak = max(peak, now)
print(peak)
PY
}
slots_check() {          # NAME LABEL WANT-RC WANT-MOST PACKAGE WANT-MOST-ALONE
    local got alone
    got=$(most "$W/$2.log"); alone=$(most "$W/$2.log" "$5")
    if [ "$rc" -ne "$3" ] || [ "$got" -ne "$4" ] || [ "$alone" -ne "$6" ]; then
        echo "FAIL: $1: exit $rc, want $3; $got compiles at once, want $4; $alone once only $5 was left, want $6: $(tail -5 "$W/$2.out")"
        fails=$((fails+1))
    else
        echo "ok: $1"
    fi
}
local rc
slots_run build wide build --all -j4; rc=$?
slots_check sweep-slots-build build 0 4 big 4
slots_run serial wide build --all -j1; rc=$?
slots_check sweep-slots-build-j1 serial 0 1 small3 1
slots_run test wide test --all -j4; rc=$?
slots_check sweep-slots-test test 0 4 big 4
slots_run killed killed build --all -j4; rc=$?
slots_check sweep-slots-killed-build killed 1 4 after 4
if ! grep -q '^PKG FAIL dies$' "$W/killed.out" || ! grep -q '^PKG PASS after$' "$W/killed.out"; then
    echo "FAIL: sweep-slots-killed-verdicts: $(grep '^PKG' "$W/killed.out")"; fails=$((fails+1))
fi
rmdir "$W/killed.log.killed"
slots_run killed-test killed test --all -j4; rc=$?
slots_check sweep-slots-killed-test killed-test 1 4 after 4
# A jobs file raised while the only package left is building widens it.
for i in build test; do
    echo 1 >"$W/share"
    ( until [ "$(grep -c '^START' "$W/widen-$i.log" 2>/dev/null)" -ge 2 ]; do sleep 0.05; done
      echo 4 >"$W/share" ) &
    slots_run "widen-$i" alone "$i" --all -j1 --jobs-file "$W/share"; rc=$?
    slots_check "sweep-slots-$i-jobs-file" "widen-$i" 0 4 big 4
    wait
    if ! grep -q 'on 1 to 4 worker(s)' "$W/widen-$i.out"; then
        echo "FAIL: sweep-slots-$i-workers: $(grep 'worker(s)' "$W/widen-$i.out")"; fails=$((fails+1))
    fi
done
expect sweep-slots-no-path 2 '^rz: --jobs-file needs a path$' -- \
    bash -c 'cd "$1" && exec "$2" build --all --jobs-file' _ "$W/alone" "$BIN"
}

# --- part clean: native clean on a fixture workspace
part_clean() {
# --- native clean -----------------------------------------------------------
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
}

# --- part jobs: -j bounds the compiler processes; a current binary or archive is reused
part_jobs() {
# --- -j bounds concurrent compiler processes --------------------------------
# A single-package build runs one compiler process per module; `-j N` is the
# ceiling on how many run at once. It used to be parsed and then ignored, so
# every module compiled one at a time. Count the compiler runs with a python3
# shim that logs when each starts and ends; the sleep makes the overlap a
# property of the pool rather than of how fast the host spawns.
# Named `*.tmp` as the gate's TMPDIR is (<unit>.tmp): ritz0's sig cache
# mirrors source paths under the store, so that name lands there as a
# directory, and object-cache-concurrent must tell it from a temp file.
JW=$TMP/jobsws.tmp
mkdir -p "$JW/projects/multi/src" "$JW/shim"
# The machine's object store, kept to this fixture: a module compiled by
# another run must not turn this part's compiles into hits.
export RITZ_CACHE_DIR=$JW/cas
printf '%s\n' '[workspace]' 'name = "jobsfixture"' 'version = "0.1.0"' \
    'members = ["projects/*"]' >"$JW/rz.toml"
printf '%s\n' '[package]' 'name = "multi"' 'version = "0.1.0"' \
    'sources = ["src"]' '' '[[bin]]' 'name = "multi"' 'entry = "main::main"' \
    'target = "x86_64-unknown-linux-gnu"' 'target_os = "linux"' \
    'link_runtime = true' >"$JW/projects/multi/ritz.toml"
python3 - "$JW/projects/multi/src" <<'PY'
import pathlib, sys
src = pathlib.Path(sys.argv[1])
mods = range(1, 9)
for i in mods:
    (src / f"m{i}.ritz").write_text(f"pub fn f{i}() -> i32\n    {i}\n")
imports = "\n".join(f"import src.m{i} {{ f{i} }}" for i in mods)
calls = " + ".join(f"f{i}()" for i in mods)
(src / "main.ritz").write_text(f"{imports}\n\nfn main() -> i32\n    {calls}\n")
PY
REALPY=$(command -v python3)
cat >"$JW/shim/python3" <<EOF
#!/bin/bash
echo "START \$\$ \$(date +%s%N)" >> "$JW/concurrency.log"
sleep 0.25
"$REALPY" "\$@"
rc=\$?
echo "END \$\$ \$(date +%s%N)" >> "$JW/concurrency.log"
exit \$rc
EOF
chmod +x "$JW/shim/python3"
peaks() {
    python3 - "$1" <<'PY'
import sys
events = []
for line in open(sys.argv[1]):
    parts = line.split()
    if len(parts) == 3 and parts[0] in ("START", "END"):
        events.append((int(parts[2]), 1 if parts[0] == "START" else -1))
events.sort()
peak = now = 0
for _, delta in events:
    now += delta
    peak = max(peak, now)
print(peak)
PY
}
# --no-cache: every run must compile, or a binary the last run linked is
# reused and no compiler runs at all.
jrun() {
    : >"$JW/concurrency.log"
    ( cd "$JW" && PATH="$JW/shim:$PATH" timeout 120 "$BIN" build multi "$@" \
        --compiler ritz0 --no-cache ) >"$JW/build.out" 2>&1
}
jrun -j4; rc=$?; peak=$(peaks "$JW/concurrency.log")
if [ $rc -ne 0 ]; then
    echo "FAIL: build-jobs-parallel: exit $rc: $(tail -4 "$JW/build.out")"; fails=$((fails+1))
elif [ "$peak" -ne 4 ]; then
    echo "FAIL: build-jobs-parallel: peak $peak compiler processes for -j4, want 4"; fails=$((fails+1))
else
    echo "ok: build-jobs-parallel"
fi
jrun -j1; rc=$?; peak=$(peaks "$JW/concurrency.log")
if [ $rc -ne 0 ]; then
    echo "FAIL: build-jobs-serial: exit $rc: $(tail -4 "$JW/build.out")"; fails=$((fails+1))
elif [ "$peak" -ne 1 ]; then
    echo "FAIL: build-jobs-serial: peak $peak compiler processes for -j1, want 1"; fails=$((fails+1))
else
    echo "ok: build-jobs-serial"
fi
# Builds side by side share the slots in $RZ_JOB_SLOTS: with 2 spare, -j8 runs
# 3 compilers, its own slot's and one for each, and both slots are back after.
# It returns a slot with each module that ends, so it is at 3 again and again.
mkfifo "$JW/slots"; exec 8<>"$JW/slots"; printf '++' >&8
RZ_JOB_SLOTS=$JW/slots jrun -j8; rc=$?; peak=$(peaks "$JW/concurrency.log")
full=$(sort -n -k3 "$JW/concurrency.log" | awk '$1 == "START" { if (++n == 3) full++ } $1 == "END" { n-- } END { print full + 0 }')
back=; while read -r -t 0.2 -N 1 -u 8 slot; do back+=$slot; done; exec 8>&-
if [ $rc -ne 0 ]; then
    echo "FAIL: build-jobs-slots: exit $rc: $(tail -4 "$JW/build.out")"; fails=$((fails+1))
elif [ "$peak" -ne 3 ] || [ "$full" -lt 2 ] || [ "$back" != ++ ]; then
    echo "FAIL: build-jobs-slots: peak $peak compiler processes, want 3, reached $full time(s), want 2 or more; slots back '$back', want '++'"; fails=$((fails+1))
else
    echo "ok: build-jobs-slots"
fi
# A package's targets build side by side on the same slots. The package was
# started on one, and takes one of the 2 spare for its second target before
# that compiles anything: -j8 runs 3 compilers, not one for each target beside
# the 2 spare, and both slots are back after.
mkdir -p "$JW/projects/pair/src"
printf '%s\n' '[package]' 'name = "pair"' 'version = "0.1.0"' 'sources = ["src"]' \
    '' '[[bin]]' 'name = "left"' 'entry = "left::main"' \
    'target = "x86_64-unknown-linux-gnu"' 'target_os = "linux"' 'link_runtime = true' \
    '' '[[bin]]' 'name = "right"' 'entry = "right::main"' \
    'target = "x86_64-unknown-linux-gnu"' 'target_os = "linux"' 'link_runtime = true' \
    >"$JW/projects/pair/ritz.toml"
python3 - "$JW/projects/pair/src" <<'PY'
import pathlib, sys
src = pathlib.Path(sys.argv[1])
for side in ("left", "right"):
    mods = [f"{side}{i}" for i in range(1, 5)]
    for m in mods:
        (src / f"{m}.ritz").write_text(f"pub fn {m}() -> i32\n    1\n")
    imports = "\n".join(f"import src.{m} {{ {m} }}" for m in mods)
    calls = " + ".join(f"{m}()" for m in mods)
    (src / f"{side}.ritz").write_text(f"{imports}\n\nfn main() -> i32\n    {calls}\n")
PY
exec 8<>"$JW/slots"; printf '++' >&8
: >"$JW/concurrency.log"
( cd "$JW" && RZ_JOB_SLOTS=$JW/slots PATH="$JW/shim:$PATH" timeout 120 "$BIN" build pair -j8 \
    --compiler ritz0 --no-cache ) >"$JW/build.out" 2>&1; rc=$?
peak=$(peaks "$JW/concurrency.log")
back=; while read -r -t 0.2 -N 1 -u 8 slot; do back+=$slot; done; exec 8>&-
if [ $rc -ne 0 ]; then
    echo "FAIL: build-jobs-slots-targets: exit $rc: $(tail -4 "$JW/build.out")"; fails=$((fails+1))
elif [ "$peak" -ne 3 ] || [ "$back" != ++ ]; then
    echo "FAIL: build-jobs-slots-targets: peak $peak compiler processes, want 3; slots back '$back', want '++'"; fails=$((fails+1))
else
    echo "ok: build-jobs-slots-targets"
fi
jrun -j0; rc=$?
if [ $rc -eq 2 ] && grep -q -- '-j must be a positive integer' "$JW/build.out"; then
    echo "ok: build-jobs-invalid"
else
    echo "FAIL: build-jobs-invalid: exit $rc, want 2 with the -j message: $(cat "$JW/build.out")"; fails=$((fails+1))
fi

# --- a binary proven current is reused, never served stale -----------------
# The same fixture, cache on. A second build reuses the binary its manifest
# proves current, from the closure the first recorded: no Python process
# runs. Each change that makes the binary stale rebuilds it, and the rebuilt
# binary's exit status (the sum of the f<i>, mod 256) shows the change took.
urun() {
    : >"$JW/concurrency.log"
    ( cd "$JW" && PATH="$JW/shim:$PATH" timeout 120 "$BIN" build multi \
        --compiler ritz0 "$@" ) >"$JW/build.out" 2>&1
}
pyruns() { grep -c '^START' "$JW/concurrency.log"; }
# ucheck NAME rebuilt|reused EXIT_STATUS [MIN_PYTHON_RUNS MAX_PYTHON_RUNS]
ucheck() {
    local name=$1 want=$2 status=$3 lo=${4:-0} hi=${5:-1000} got runs runs_status
    if grep -q 'up to date' "$JW/build.out"; then got=reused; else got=rebuilt; fi
    "$JW/projects/multi/build/debug/multi"; runs_status=$?
    runs=$(pyruns)
    if [ "$got" != "$want" ]; then
        echo "FAIL: $name: $got, want $want: $(tail -4 "$JW/build.out")"; fails=$((fails+1))
    elif [ "$runs_status" -ne "$status" ]; then
        echo "FAIL: $name: the binary exits $runs_status, want $status (stale?)"; fails=$((fails+1))
    elif [ "$runs" -lt "$lo" ] || [ "$runs" -gt "$hi" ]; then
        echo "FAIL: $name: $runs Python processes, want $lo..$hi"; fails=$((fails+1))
    else
        echo "ok: $name"
    fi
}
# The --no-cache builds above left a current binary and its record: this
# section needs a genuinely first build, or its "rebuilt" is a lie.
rm -rf "$JW/projects/multi/build"
urun; ucheck build-uptodate-first rebuilt 36
urun; ucheck build-uptodate-reused reused 36 0 0
grep -qE '^(\[\+[0-9]+\.[0-9]{3}s\] )?  = multi up to date: projects/multi/build/debug/multi$' "$JW/build.out" \
    && echo "ok: build-uptodate-line" \
    || { echo "FAIL: build-uptodate-line: $(cat "$JW/build.out")"; fails=$((fails+1)); }
touch "$JW/projects/multi/src/"*.ritz
urun; ucheck build-uptodate-touch reused 36 0 0
sed -i 's/^    3$/    30/' "$JW/projects/multi/src/m3.ritz"
urun; ucheck build-uptodate-edit rebuilt 63
printf 'pub fn f9() -> i32\n    9\n' >"$JW/projects/multi/src/m9.ritz"
sed -i -e '1i import src.m9 { f9 }' -e 's/f8()$/f8() + f9()/' "$JW/projects/multi/src/main.ritz"
urun; ucheck build-uptodate-new-import rebuilt 72
urun; ucheck build-uptodate-new-import-reused reused 72 0 0
# The resolver probes src/src/m3.ritz before src/m3.ritz: a file there now
# shadows the import, so the recorded closure no longer holds.
mkdir -p "$JW/projects/multi/src/src"
printf 'pub fn f3() -> i32\n    100\n' >"$JW/projects/multi/src/src/m3.ritz"
urun; ucheck build-uptodate-shadowed rebuilt 142
urun; ucheck build-uptodate-shadowed-reused reused 142 0 0
printf 'x' >>"$JW/projects/multi/build/debug/multi"
urun; ucheck build-uptodate-rewritten-binary rebuilt 142
urun --no-cache; ucheck build-uptodate-no-cache rebuilt 142

# An archive is proven current the same way: its record holds every module
# its members' closures do, so an edit to one rebuilds it.
mkdir -p "$JW/projects/lp/lib"
printf '%s\n' '[package]' 'name = "lp"' 'version = "0.1.0"' 'sources = ["lib"]' \
    '' '[[lib]]' 'name = "lp"' >"$JW/projects/lp/ritz.toml"
printf 'import lib.b { two }\n\npub fn three() -> i32\n    two() + 1\n' >"$JW/projects/lp/lib/a.ritz"
printf 'pub fn two() -> i32\n    2\n' >"$JW/projects/lp/lib/b.ritz"
lrun() {
    : >"$JW/concurrency.log"
    ( cd "$JW" && PATH="$JW/shim:$PATH" timeout 120 "$BIN" build lp \
        --compiler ritz0 "$@" ) >"$JW/build.out" 2>&1
}
# lcheck NAME rebuilt|reused [MAX_PYTHON_RUNS]
lcheck() {
    local name=$1 want=$2 hi=${3:-1000} got runs
    if grep -qE '^(\[\+[0-9]+\.[0-9]{3}s\] )?  = liblp up to date: ' "$JW/build.out"; then
        got=reused
    elif grep -q '🔨 liblp' "$JW/build.out"; then
        got=rebuilt
    else
        got=failed
    fi
    runs=$(pyruns)
    if [ "$got" != "$want" ]; then
        echo "FAIL: $name: $got, want $want: $(tail -4 "$JW/build.out")"; fails=$((fails+1))
    elif [ "$runs" -gt "$hi" ]; then
        echo "FAIL: $name: $runs Python processes, want at most $hi"; fails=$((fails+1))
    else
        echo "ok: $name"
    fi
}
lrun; lcheck archive-uptodate-first rebuilt
[ -f "$JW/projects/lp/build/debug/liblp.a.manifest.json" ] \
    && echo "ok: archive-record-written" \
    || { echo "FAIL: archive-record-written: no liblp.a.manifest.json"; fails=$((fails+1)); }
lrun; lcheck archive-uptodate-reused reused 0
sed -i 's/^    2$/    20/' "$JW/projects/lp/lib/b.ritz"
lrun; lcheck archive-uptodate-import-edit rebuilt
lrun; lcheck archive-uptodate-import-edit-reused reused 0
printf 'x' >>"$JW/projects/lp/build/debug/liblp.a"
lrun; lcheck archive-uptodate-rewritten rebuilt
lrun --no-cache; lcheck archive-uptodate-no-cache rebuilt

# --- one object per module per machine --------------------------------------
# Two packages import the same dependency modules. The first compiles them;
# the second, and a rebuild of the first from scratch, take their objects
# from the shared store and run no compiler for them. An edit misses for the
# edited module and its importers only.
mkdir -p "$JW/projects/common/lib" "$JW/projects/pa/src" "$JW/projects/pb/src"
printf '%s\n' '[package]' 'name = "common"' 'version = "0.1.0"' 'sources = ["lib"]' \
    >"$JW/projects/common/ritz.toml"
printf 'pub fn c1() -> i32\n    1\n' >"$JW/projects/common/lib/c1.ritz"
printf 'import common.c3 { c3 }\n\npub fn c2() -> i32\n    c3() + 1\n' \
    >"$JW/projects/common/lib/c2.ritz"
printf 'pub fn c3() -> i32\n    3\n' >"$JW/projects/common/lib/c3.ritz"
for p in pa pb; do
    printf '%s\n' '[package]' "name = \"$p\"" 'version = "0.1.0"' 'sources = ["src"]' '' \
        '[[bin]]' "name = \"$p\"" 'entry = "main::main"' \
        'target = "x86_64-unknown-linux-gnu"' 'target_os = "linux"' 'link_runtime = true' '' \
        '[dependencies]' 'common = { path = "../common" }' >"$JW/projects/$p/ritz.toml"
done
printf 'import common.c1 { c1 }\nimport common.c2 { c2 }\n\nfn main() -> i32\n    c1() + c2()\n' \
    >"$JW/projects/pa/src/main.ritz"
printf 'import common.c1 { c1 }\nimport common.c2 { c2 }\n\nfn main() -> i32\n    10 + c1() + c2()\n' \
    >"$JW/projects/pb/src/main.ritz"
orun() {
    local pkg=$1; shift
    : >"$JW/concurrency.log"
    ( cd "$JW" && PATH="$JW/shim:$PATH" timeout 120 "$BIN" build "$pkg" \
        --compiler ritz0 "$@" ) >"$JW/build.out" 2>&1
}
# ocheck NAME PKG HITS STATUS MAX_PYTHON_RUNS: HITS is "<n> of <m>", or "none"
# when no object may come from the store.
ocheck() {
    local name=$1 pkg=$2 hits=$3 status=$4 hi=$5 got runs runs_status
    got=$(sed -n 's/.*♻ \([0-9]* of [0-9]*\) module object(s) from the shared cache$/\1/p' \
        "$JW/build.out")
    [ -n "$got" ] || got=none
    "$JW/projects/$pkg/build/debug/$pkg"; runs_status=$?
    runs=$(pyruns)
    if [ "$got" != "$hits" ]; then
        echo "FAIL: $name: hits $got, want $hits: $(tail -6 "$JW/build.out")"; fails=$((fails+1))
    elif [ "$runs_status" -ne "$status" ]; then
        echo "FAIL: $name: the binary exits $runs_status, want $status (stale?)"; fails=$((fails+1))
    elif [ "$runs" -gt "$hi" ]; then
        echo "FAIL: $name: $runs Python processes, want at most $hi"; fails=$((fails+1))
    else
        echo "ok: $name"
    fi
}
# pa: its closure, then main, c1, c2 and c3 compiled.
orun pa; ocheck object-cache-first pa none 5 5
# pb: only its own main compiles; c1, c2 and c3 are pa's objects.
orun pb; ocheck object-cache-second-package pb "3 of 4" 15 2
rm -rf "$JW/projects/pa/build"
orun pa; ocheck object-cache-rebuild-all-hits pa "4 of 4" 5 1
# c3 changes: c3, its importer c2 and pb's main (which reaches c3) miss.
sed -i 's/^    3$/    30/' "$JW/projects/common/lib/c3.ritz"
orun pb; ocheck object-cache-edit-misses pb "1 of 4" 42 4
orun pa --no-cache; ocheck object-cache-off pa none 32 5

# A relink from a full store reads a source as often whether 3 modules import
# it or 12: the target's modules are keyed together, not one walk each. In
# chain<n>, m1 imports m2, and so on to m<n>, which every module reaches.
counter=$PWD/test/count_opens.py
for n in 3 12; do
    mkdir -p "$JW/projects/chain$n/src"
    sed "s/\"pa\"/\"chain$n\"/; /^\[dependencies\]/,\$d" "$JW/projects/pa/ritz.toml" \
        >"$JW/projects/chain$n/ritz.toml"
    for ((i = 1; i < n; i++)); do
        printf 'import src.m%d { f%d }\n\npub fn f%d() -> i32\n    f%d() + 1\n' \
            $((i + 1)) $((i + 1)) "$i" $((i + 1)) >"$JW/projects/chain$n/src/m$i.ritz"
    done
    printf 'pub fn f%d() -> i32\n    1\n' "$n" >"$JW/projects/chain$n/src/m$n.ritz"
    printf 'import src.m1 { f1 }\n\nfn main() -> i32\n    f1()\n' \
        >"$JW/projects/chain$n/src/main.ritz"
    orun "chain$n"; rm -rf "$JW/projects/chain$n/build"
    opens=$(cd "$JW" && python3 "$counter" "projects/chain$n/src/m$n.ritz" -- \
        timeout 120 "$BIN" build "chain$n" -j1 --compiler ritz0 2>"$JW/build.out"); rc=$?
    if [ $rc -ne 0 ] || ! grep -q "♻ $((n + 1)) of $((n + 1)) module" "$JW/build.out"; then
        echo "FAIL: object-cache-reads-chain$n: exit $rc: $(tail -4 "$JW/build.out")"; fails=$((fails+1))
    fi
    declare "opens_$n=$opens"
done
if [ "$opens_3" -gt 0 ] && [ "$opens_3" -eq "$opens_12" ]; then
    echo "ok: object-cache-reads-once ($opens_3 opens)"
else
    echo "FAIL: object-cache-reads-once: the last module is opened $opens_3 times in a chain of 3," \
        "$opens_12 in one of 12, want the same"; fails=$((fails+1))
fi

# Two builds that miss together into an empty store: each module compiles
# once (the first to take its key's lock compiles it, the other copies it),
# both link the right program, and no write leaves a torn or temp file.
export RITZ_CACHE_DIR=$JW/cas-race
rm -rf "$JW/projects/pa/build" "$JW/projects/pb/build"
: >"$JW/concurrency.log"
for p in pa pb; do
    ( cd "$JW" && PATH="$JW/shim:$PATH" timeout 120 "$BIN" build "$p" --compiler ritz0 \
        >"$JW/race-$p.out" 2>&1 ) &
done
wait
"$JW/projects/pa/build/debug/pa"; sa=$?
"$JW/projects/pb/build/debug/pb"; sb=$?
compiles=$(( $(pyruns) - 2 ))
# Files only: every store writer's temp is a regular file, and a directory
# named *.tmp is a mirrored source path (see JW).
torn=$(find "$RITZ_CACHE_DIR" -type f -name '*.tmp' | wc -l)
if [ $sa -ne 32 ] || [ $sb -ne 42 ]; then
    echo "FAIL: object-cache-concurrent: programs exit $sa and $sb, want 32 and 42:" \
        "$(tail -4 "$JW/race-pa.out") $(tail -4 "$JW/race-pb.out")"; fails=$((fails+1))
elif [ "$compiles" -ne 5 ]; then
    echo "FAIL: object-cache-concurrent: $compiles compiles, want 5 (c1-c3 once, two mains)"
    fails=$((fails+1))
elif [ "$torn" -ne 0 ]; then
    echo "FAIL: object-cache-concurrent: $torn temp file(s) left in the store:" \
        "$(find "$RITZ_CACHE_DIR" -type f -name '*.tmp' -printf '%P ')"; fails=$((fails+1))
else
    echo "ok: object-cache-concurrent"
fi
}

# --- part new: the deps-env reference, then native new (it adds a package to the real tree)
part_new() {
# --- dependency / namespace / child-env reference ---------------------------
# test/test_deps_env_corpus.ritz holds the Ritz resolver to the checked-in
# Python reference; this keeps the reference in step with the tree, so a
# manifest change that moves a dependency, namespace or RITZ_PATH entry fails
# here until it is regenerated.
if ! command -v python3 >/dev/null 2>&1; then
    echo "FAIL: deps-env-reference: python3 not found"; fails=$((fails+1))
elif python3 "$ROOT/projects/rz/tools/deps_env_corpus.py" --check; then
    echo "ok: deps-env-reference"
else
    echo "FAIL: deps-env-reference: regenerate projects/rz/testdata/deps_env_corpus.json"
    fails=$((fails+1))
fi

# --- native new -------------------------------------------------------------
# The scaffolded files and the refusals. The generated package is a member of
# the workspace it lands in (projects/* here, projects/** at the root), so
# build/test/run accept it without any rz.toml edit.
NW=$TMP/newws
mkdir -p "$NW/projects"
printf '%s\n' '[workspace]' 'name = "newfixture"' 'version = "0.1.0"' \
    'members = ["projects/*"]' >"$NW/rz.toml"
innew() { (cd "$NW" && exec "$BIN" "$@"); }

out=$(innew new hello 2>&1); rc=$?
if [ $rc -eq 0 ] && grep -qx 'Created projects/hello (bin)' <<<"$out" \
    && [ -f "$NW/projects/hello/ritz.toml" ] \
    && [ -f "$NW/projects/hello/src/main.ritz" ] \
    && [ -f "$NW/projects/hello/src/greeting.ritz" ] \
    && [ -f "$NW/projects/hello/test/test_hello.ritz" ] \
    && grep -q '^\[\[bin\]\]$' "$NW/projects/hello/ritz.toml" \
    && grep -q 'ritzlib = { path = "../ritz/ritzlib" }' "$NW/projects/hello/ritz.toml" \
    && grep -q '^\[\[test\]\]$' "$NW/projects/hello/test/test_hello.ritz"; then
    echo "ok: new-bin"
else
    echo "FAIL: new-bin: rc=$rc: $out"; fails=$((fails+1))
fi

out=$(innew new hello 2>&1); rc=$?
if [ $rc -eq 1 ] && [ "$out" = 'Error: projects/hello already exists' ]; then
    echo "ok: new-exists"
else
    echo "FAIL: new-exists: rc=$rc: $out"; fails=$((fails+1))
fi

out=$(innew new 'bad name' 2>&1); rc=$?
if [ $rc -eq 1 ] && grep -q 'not a valid project name' <<<"$out"; then
    echo "ok: new-invalid-name"
else
    echo "FAIL: new-invalid-name: rc=$rc: $out"; fails=$((fails+1))
fi

out=$(innew new --lib mylib 2>&1); rc=$?
if [ $rc -eq 0 ] && [ -f "$NW/projects/mylib/lib/mylib.ritz" ] \
    && grep -q '^\[\[lib\]\]$' "$NW/projects/mylib/ritz.toml" \
    && ! grep -q '^\[\[bin\]\]$' "$NW/projects/mylib/ritz.toml"; then
    echo "ok: new-lib"
else
    echo "FAIL: new-lib: rc=$rc: $out"; fails=$((fails+1))
fi

out=$(innew create other 2>&1); rc=$?
if [ $rc -eq 0 ] && [ -d "$NW/projects/other" ]; then
    echo "ok: new-create-alias"
else
    echo "FAIL: new-create-alias: rc=$rc: $out"; fails=$((fails+1))
fi

# From a subdirectory the workspace is the nearest directory above holding
# rz.toml, and the path printed is one the caller can cd into from there.
out=$(cd "$NW/projects" && exec "$BIN" new deeper 2>&1); rc=$?
if [ $rc -eq 0 ] && [ -f "$NW/projects/deeper/ritz.toml" ] \
    && grep -qx "Created $(cd "$NW" && pwd -P)/projects/deeper (bin)" <<<"$out"; then
    echo "ok: new-from-subdir"
else
    echo "FAIL: new-from-subdir: rc=$rc: $out"; fails=$((fails+1))
fi

# Outside any workspace the Linux CLI refuses and writes nothing.
OUT=$TMP/outside
mkdir -p "$OUT"
out=$(cd "$OUT" && exec "$BIN" new stray 2>&1); rc=$?
if [ $rc -eq 1 ] && grep -q 'not inside a Ritz workspace' <<<"$out" \
    && [ -z "$(ls -A "$OUT")" ]; then
    echo "ok: new-outside-workspace"
else
    echo "FAIL: new-outside-workspace: rc=$rc: $out"; fails=$((fails+1))
fi

# The generated package builds, tests and lists under the default compiler
# in the real tree, where the ritzlib dependency resolves.
rm -rf "$GEN_DIR"
out=$(cd "$ROOT" && "$BIN" new "$GEN" 2>&1); rc=$?
out2=$(cd "$ROOT" && "$BIN" build "$GEN" 2>&1); rc2=$?
out3=$(cd "$ROOT" && "$BIN" test "$GEN" 2>&1); rc3=$?
out4=$(cd "$ROOT" && "$BIN" list 2>&1); rc4=$?
if [ $rc -eq 0 ] && [ $rc2 -eq 0 ] && [ $rc3 -eq 0 ] && [ $rc4 -eq 0 ] \
    && grep -q 'All tests passed' <<<"$out3" \
    && grep -q "^  $GEN " <<<"$out4"; then
    echo "ok: new-builds-tests-lists"
else
    echo "FAIL: new-builds-tests-lists: new=$rc build=$rc2 test=$rc3 list=$rc4"
    tail -n 8 <<<"$out2" | sed 's/^/    build: /'
    tail -n 8 <<<"$out3" | sed 's/^/    test: /'
    fails=$((fails+1))
fi
rm -rf "$GEN_DIR"

}

# --- part dispatch: the root ./rz dispatcher
part_dispatch() {
# ---------------------------------------------------------------------------
# The root ./rz: tools/rz-routes, the fall to rz0,
# the cached native build, and no silent fallback.
# ---------------------------------------------------------------------------
# A sandbox workspace holds the real dispatcher and routing table, a fake rz0
# that "builds" a fake native binary, and no git (the key is then 'nogit').
D=$TMP/dispatch
mkdir -p "$D/tools" "$D/projects/rz/build/debug"
cp "$ROOT/rz" "$D/rz"
cp "$ROOT/tools/rz-routes" "$D/tools/rz-routes"
chmod +x "$D/rz"
NATIVE=$D/projects/rz/build/debug/rz
LOG=$D/log
: > "$LOG"
cat >"$D/rz0" <<'EOF'
#!/bin/sh
# Test double for rz0. `build rz` "compiles" the native binary; any other
# argv is a routed command and is only logged.
echo "RZ0 $*" >> "$DISPATCH_LOG"
if [ "${1-}" = build ] && [ "${2-}" = rz ]; then
    echo "BUILD" >> "$DISPATCH_LOG"
    mkdir -p "$(dirname "$DISPATCH_NATIVE")"
    cat >"$DISPATCH_NATIVE" <<STUB
#!/bin/sh
echo "NATIVE \$*"
echo "CWD \$(pwd -P)"
exit \${FAKE_NATIVE_EXIT:-0}
STUB
    chmod +x "$DISPATCH_NATIVE"
    exit "${FAKE_BUILD_EXIT:-0}"
fi
exit "${FAKE_RZ0_EXIT:-0}"
EOF
chmod +x "$D/rz0"
export DISPATCH_LOG=$LOG DISPATCH_NATIVE=$NATIVE
# Keep git from finding the enclosing checkout: the sandbox is not a repo.
export GIT_CEILING_DIRECTORIES=$TMP
dispatch() { (cd "$D" && exec "$D/rz" "$@"); }
builds() { grep -c '^BUILD$' "$LOG" || true; }

# A native command builds the binary the first time, then reuses it.
out=$(dispatch list 2>/dev/null); rc=$?
if [ $rc -eq 0 ] && grep -qx 'NATIVE list' <<<"$out" && [ "$(builds)" -eq 1 ]; then
    echo "ok: dispatch-native-build"
else
    echo "FAIL: dispatch-native-build: rc=$rc builds=$(builds): $out"; fails=$((fails+1))
fi
out=$(dispatch list 2>/dev/null); rc=$?
if [ $rc -eq 0 ] && grep -qx 'NATIVE list' <<<"$out" && [ "$(builds)" -eq 1 ]; then
    echo "ok: dispatch-native-cached"
else
    echo "FAIL: dispatch-native-cached: rc=$rc builds=$(builds): $out"; fails=$((fails+1))
fi

# A failing native command is the result; rz0 is never retried in its place.
: > "$LOG"
out=$(FAKE_NATIVE_EXIT=7 dispatch list 2>&1); rc=$?
if [ $rc -eq 7 ] && ! grep -q '^RZ0 list' "$LOG"; then
    echo "ok: dispatch-no-fallback"
else
    echo "FAIL: dispatch-no-fallback: rc=$rc log=$(tr '\n' ';' <"$LOG")"; fails=$((fails+1))
fi

# A command the table does not list runs rz0. `cache` is still rz0's
# (cache and lib stay on the Python reference).
: > "$LOG"
out=$(dispatch cache path 2>&1); rc=$?
if [ $rc -eq 0 ] && grep -qx 'RZ0 cache path' "$LOG" && ! grep -q '^NATIVE' <<<"$out"; then
    echo "ok: dispatch-default-rz0"
else
    echo "FAIL: dispatch-default-rz0: rc=$rc: $out"; fails=$((fails+1))
fi

# build/test/run/install/uninstall are native in the table: `./rz` starts
# no Python for them, only rz. The fake native echoes its argv; the
# fake rz0 logs every argv it receives, so a Python start would show up.
for sub in build test run install uninstall; do
    : > "$LOG"
    out=$(dispatch "$sub" p 2>&1); rc=$?
    if [ $rc -eq 0 ] && grep -qx "NATIVE $sub p" <<<"$out" \
            && ! grep -q "^RZ0 $sub p" "$LOG"; then
        echo "ok: dispatch-$sub-native"
    else
        echo "FAIL: dispatch-$sub-native: rc=$rc log=$(tr '\n' ';' <"$LOG"): $out"; fails=$((fails+1))
    fi
done

# RZ_IMPL overrides the table either way.
: > "$LOG"
out=$(RZ_IMPL=rz0 dispatch list 2>&1)
if grep -qx 'RZ0 list' "$LOG"; then
    echo "ok: dispatch-impl-rz0"
else
    echo "FAIL: dispatch-impl-rz0: $out"; fails=$((fails+1))
fi
: > "$LOG"
out=$(RZ_IMPL=native dispatch build p 2>&1)
if grep -qx 'NATIVE build p' <<<"$out"; then
    echo "ok: dispatch-impl-native"
else
    echo "FAIL: dispatch-impl-native: $out"; fails=$((fails+1))
fi

# `clean` is native in tools/rz-routes.
out=$(dispatch clean p 2>/dev/null); rc=$?
if [ $rc -eq 0 ] && grep -qx 'NATIVE clean p' <<<"$out"; then
    echo "ok: dispatch-clean-native"
else
    echo "FAIL: dispatch-clean-native: rc=$rc: $out"; fails=$((fails+1))
fi

# `new` and `create` scaffold where the caller is, so rz runs in
# the caller's directory; every other command runs from the workspace root.
ELSEWHERE=$TMP/elsewhere
mkdir -p "$ELSEWHERE"
for sub in new create; do
    out=$(cd "$ELSEWHERE" && exec "$D/rz" "$sub" x 2>/dev/null); rc=$?
    if [ $rc -eq 0 ] && grep -qx "NATIVE $sub x" <<<"$out" \
            && grep -qx "CWD $(cd "$ELSEWHERE" && pwd -P)" <<<"$out"; then
        echo "ok: dispatch-$sub-keeps-cwd"
    else
        echo "FAIL: dispatch-$sub-keeps-cwd: rc=$rc: $out"; fails=$((fails+1))
    fi
done
out=$(cd "$ELSEWHERE" && exec "$D/rz" list 2>/dev/null); rc=$?
if [ $rc -eq 0 ] && grep -qx "CWD $(cd "$D" && pwd -P)" <<<"$out"; then
    echo "ok: dispatch-list-runs-at-root"
else
    echo "FAIL: dispatch-list-runs-at-root: rc=$rc: $out"; fails=$((fails+1))
fi

# A failing native build exits with its status; there is no fallback.
D2=$TMP/dispatch-nobuild
mkdir -p "$D2/tools" "$D2/projects/rz/build"
cp "$ROOT/rz" "$D2/rz"
cp "$ROOT/tools/rz-routes" "$D2/tools/rz-routes"
chmod +x "$D2/rz"
cat >"$D2/rz0" <<'EOF'
#!/bin/sh
echo "RZ0 $*" >> "$DISPATCH_LOG"
exit 5
EOF
chmod +x "$D2/rz0"
: > "$LOG"
out=$(cd "$D2" && DISPATCH_LOG=$LOG DISPATCH_NATIVE="$D2/projects/rz/build/debug/rz" ./rz list 2>&1); rc=$?
if [ $rc -eq 5 ] && ! grep -q '^RZ0 list' "$LOG"; then
    echo "ok: dispatch-build-fail"
else
    echo "FAIL: dispatch-build-fail: rc=$rc: $out"; fails=$((fails+1))
fi

# A build, test or run asks ritz1's Makefile whether the compiler it hands
# rz is current, even when the binary exists: a binary older than its
# sources is rebuilt, never used. A fake `make` on PATH logs each call.
D3=$TMP/dispatch-compiler
mkdir -p "$D3/tools" "$D3/bin" "$D3/projects/ritz/ritz1/build" "$D3/projects/ritz/scripts"
cp "$ROOT/projects/ritz/scripts/ritz1-jobs.sh" "$D3/projects/ritz/scripts/"
cp "$ROOT/rz" "$D3/rz"
cp "$ROOT/tools/rz-routes" "$D3/tools/rz-routes"
chmod +x "$D3/rz"
cp "$D/rz0" "$D3/rz0"
: > "$D3/projects/ritz/ritz1/Makefile"
cat >"$D3/bin/make" <<'EOF'
#!/bin/sh
echo "MAKE $*" >> "$DISPATCH_LOG"
exit "${FAKE_MAKE_EXIT:-0}"
EOF
chmod +x "$D3/bin/make"
RITZ1_BIN=$D3/projects/ritz/ritz1/build/ritz1
compiler_dispatch() {
    (cd "$D3" && DISPATCH_NATIVE="$D3/projects/rz/build/debug/rz" PATH="$D3/bin:$PATH" \
        exec "$D3/rz" "$@")
}
dispatch_compiler_case() {
    local name=$1 want=$2; shift 2
    : > "$LOG"
    out=$(compiler_dispatch "$@" 2>&1); rc=$?
    local made
    made=$(grep '^MAKE' "$LOG" | tr '\n' ';')
    if [ $rc -eq 0 ] && grep -qx "NATIVE $*" <<<"$out" && [ "$made" = "$want" ]; then
        echo "ok: $name"
    else
        echo "FAIL: $name: rc=$rc make='$made', want '$want': $out"; fails=$((fails+1))
    fi
}
: > "$RITZ1_BIN"
chmod +x "$RITZ1_BIN"
J=$(sh "$ROOT/projects/ritz/scripts/ritz1-jobs.sh")
FRESH="MAKE -s --no-print-directory -j$J -C projects/ritz/ritz1"
for sub in build test run; do
    dispatch_compiler_case "dispatch-$sub-checks-ritz1" "$FRESH build/ritz1;" "$sub" p
done
dispatch_compiler_case dispatch-checks-ritz1-named "$FRESH build/ritz1;" build p --compiler ritz1
dispatch_compiler_case dispatch-checks-ritz1-alias "$FRESH build/ritz1;" \
    build p --compiler=ritz1_selfhosted
dispatch_compiler_case dispatch-checks-bootstrap "$FRESH build/ritz1_bootstrap;" \
    build p --compiler ritz1_bootstrap
dispatch_compiler_case dispatch-checks-bootstrap-eq "$FRESH build/ritz1_bootstrap;" \
    test p --compiler=ritz1_bootstrap
dispatch_compiler_case dispatch-ritz0-no-make "" build p --compiler ritz0
dispatch_compiler_case dispatch-list-no-make "" list
# After `--` the words are the program's argv, not a compiler rz was given.
dispatch_compiler_case dispatch-program-args-not-compiler "$FRESH build/ritz1;" \
    run p -- --compiler ritz0

# The commands rz0 serves that compile check the same binary first.
for args in "fuzz p" "bench p" "pack p" "bench p --compiler ritz1_bootstrap"; do
    want="$FRESH build/ritz1;"
    [[ $args == *ritz1_bootstrap ]] && want="$FRESH build/ritz1_bootstrap;"
    : > "$LOG"
    # shellcheck disable=SC2086 # the words of $args are the argv
    out=$(compiler_dispatch $args 2>&1); rc=$?
    made=$(grep '^MAKE' "$LOG" | tr '\n' ';')
    if [ $rc -eq 0 ] && grep -qx "RZ0 $args" "$LOG" && [ "$made" = "$want" ]; then
        echo "ok: dispatch-rz0-checks-compiler ($args)"
    else
        echo "FAIL: dispatch-rz0-checks-compiler ($args): rc=$rc make='$made', want '$want': $out"
        fails=$((fails+1))
    fi
done

# A compiler that cannot be brought up to date fails the command, loudly; rz
# never runs with the binary that was there.
: > "$LOG"
out=$(FAKE_MAKE_EXIT=2 compiler_dispatch build p 2>&1); rc=$?
if [ $rc -ne 0 ] && ! grep -q '^NATIVE' <<<"$out" \
        && grep -q 'rz: rebuilding projects/ritz/ritz1/build/ritz1 failed' <<<"$out"; then
    echo "ok: dispatch-stale-rebuild-fails"
else
    echo "FAIL: dispatch-stale-rebuild-fails: rc=$rc: $out"; fails=$((fails+1))
fi

# With no ritz1 at all, the bootstrap chain builds it, as before.
mv "$RITZ1_BIN" "$TMP/ritz1.moved"
dispatch_compiler_case dispatch-builds-missing-ritz1 \
    "MAKE -C projects/ritz ritz1-bootstrap;" build p

# The native binary's key follows the content of uncommitted work, not only
# which files are dirty: a second edit of an already edited file, and a new
# file, rebuild it too. The sandbox is a git repository (the key is its tree
# hashes plus what differs from them) with no ritz1 to check.
D4=$TMP/dispatch-native-git
mkdir -p "$D4/tools" "$D4/projects/rz/src"
cp "$ROOT/rz" "$D4/rz"
cp "$ROOT/tools/rz-routes" "$D4/tools/rz-routes"
cp "$D/rz0" "$D4/rz0"
printf 'build/\n' > "$D4/.gitignore"
echo 'fn a() -> i32' > "$D4/projects/rz/src/main.ritz"
git_d4() { git -C "$D4" -c user.name=t -c user.email=t@t "$@"; }
git_d4 init -q && git_d4 add -A && git_d4 commit -qm base
# native_key_case NAME WANT_BUILDS: run `./rz build p` in the sandbox.
native_key_case() {
    local out rc
    out=$(cd "$D4" && DISPATCH_NATIVE="$D4/projects/rz/build/debug/rz" "$D4/rz" build p 2>&1); rc=$?
    if [ $rc -eq 0 ] && [ "$(builds)" -eq "$2" ]; then
        echo "ok: $1"
    else
        echo "FAIL: $1: rc=$rc builds=$(builds) (want $2): $out"; fails=$((fails+1))
    fi
}
: > "$LOG"
native_key_case dispatch-key-first-build 1
native_key_case dispatch-key-cached 1
echo 'fn b() -> i32' >> "$D4/projects/rz/src/main.ritz"
native_key_case dispatch-key-edit 2
echo 'fn c() -> i32' >> "$D4/projects/rz/src/main.ritz"
native_key_case dispatch-key-edited-again 3
native_key_case dispatch-key-edit-cached 3
echo 'fn d() -> i32' > "$D4/projects/rz/src/new.ritz"
native_key_case dispatch-key-new-file 4
echo 'fn e() -> i32' >> "$D4/projects/rz/src/new.ritz"
native_key_case dispatch-key-new-file-edited 5
}

# --- part stale-compiler: a ritz1 source edit reaches the next ./rz build
# A copy of the tree whose ritz1 binary is current; then ritz1's check for a
# statement with no effect is switched off in the copy's sources. A program
# ritz1 refused must build at once, with no explicit rebuild: before the
# freshness check, ./rz ran the old binary and refused it still.
part_stale_compiler() {
local exe ritz root_hash
exe=$(readlink -f "$BIN")
ritz=$(cd "$(dirname "$exe")/../../../ritz" && pwd -P)
root_hash=$(printf '%s' "$ritz" | sha256sum | cut -c1-12)
local producers=$ritz/build/producers/$root_hash
if [ ! -x "$ritz/ritz1/build/ritz1" ] || [ ! -x "$producers/rllvm" ] \
        || [ ! -x "$producers/rld" ]; then
    echo "FAIL: stale-compiler: needs $ritz/ritz1/build/ritz1 and the producers in $producers"
    fails=$((fails+1))
    return
fi
local C=$TMP/stale-tree
mkdir -p "$C/tools" "$C/projects/rz/build/debug" "$C/projects/ritz"
cp "$ROOT/rz" "$ROOT/rz.toml" "$C/"
cp "$ROOT/tools/rz-routes" "$C/tools/"
cp "$exe" "$C/projects/rz/build/debug/rz"
# Outside git the native key is `nogit`: the copied rz is reused as built.
echo nogit > "$C/projects/rz/build/.native-key"
(cd "$ritz" && git ls-files -z -- . ':!examples' ':!docs' ':!ucd' ':!fuzz' \
    | cpio -0 -pdm --quiet "$C/projects/ritz")
cp -a "$ritz/ritz1/build" "$C/projects/ritz/ritz1/build"
rm -f "$C/projects/ritz/ritz1/build/.lock"
local P=$C/projects/zzstale
mkdir -p "$P/src"
printf '[package]\nname = "zzstale"\nversion = "0.1.0"\n\n[[bin]]\nname = "zzstale"\npath = "src/main.ritz"\n' \
    >"$P/ritz.toml"
printf 'fn main() -> i32\n    42\n    0\n' >"$P/src/main.ritz"
stale_build() {
    (cd "$C" && GIT_CEILING_DIRECTORIES=$TMP RITZ_RLLVM=$producers/rllvm \
        RITZ_RLD=$producers/rld exec ./rz build projects/zzstale) 2>&1
}
out=$(stale_build); rc=$?
if [ $rc -ne 0 ] && grep -q 'statement has no effect' <<<"$out"; then
    echo "ok: stale-compiler-refuses-first"
else
    echo "FAIL: stale-compiler-refuses-first: rc=$rc: $out"; fails=$((fails+1))
    return
fi
local src=$C/projects/ritz/ritz1/src/no_effect.ritz
sed -i 's/^    if not ne_refused(sm, e, k)$/    if ne_refused(sm, e, k) or not ne_refused(sm, e, k)/' "$src"
if ! grep -q 'or not ne_refused' "$src"; then
    echo "FAIL: stale-compiler: no_effect_check changed shape; update the mutation here"
    fails=$((fails+1))
    return
fi
out=$(stale_build); rc=$?
if [ $rc -eq 0 ] && [ -x "$P/build/debug/zzstale" ]; then
    echo "ok: stale-compiler-rebuilt"
else
    echo "FAIL: stale-compiler-rebuilt: rc=$rc (ritz1 ran stale): $out"; fails=$((fails+1))
fi
}

# --- part parity: rz against rz0 on the fixture cases, and a broken rz caught
part_parity() {
# --- rz parity harness ------------------------------------------------------
# Run commands through rz0 and rz, each in its own fresh
# copy of testdata/fixtures/workspace, and compare exit status, normalised
# output and produced files.
#
# The build-real cases build real packages twice with `--no-cache` (once per
# implementation), which is minutes of compilation, not seconds: the 300 s
# per-run default reddened under a loaded gate and hid the real error behind
# a timeout. The limit is 1.5x to 3x the slowest case's slowest pass
# (projects/ritz/tools/test_ci_time_limits.py), so a case that outgrows it
# is replaced by a smaller real package, not given a longer limit.
if [ "$PARITY_COMPILER" != ritz0 ]; then
    skip_parity parity
elif [ ! -x "$PYRZ" ]; then
    echo "FAIL: parity: no Python rz0 at $PYRZ"; fails=$((fails+1))
elif ! command -v python3 >/dev/null 2>&1; then
    echo "FAIL: parity: python3 not found"; fails=$((fails+1))
elif python3 "$PWD/test/parity.py" "$PYRZ" "$BIN" \
        --cases "$PWD/test/parity-cases.txt" --fixtures "$PWD/testdata/fixtures" \
        --timeout 900 -j "${RZ_PARITY_JOBS:-4}"; then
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
}

# --- part plan: multi-project plan: stage order, the job cap, identical artifacts
part_plan() {
# --- multi-project plan: stage order, the job cap, identical artifacts -----
if ! command -v python3 >/dev/null 2>&1; then
    echo "FAIL: plan: python3 not found"; fails=$((fails+1))
elif python3 "$PWD/test/test_plan.py" "$BIN"; then
    echo "ok: plan"
else
    echo "FAIL: plan"; fails=$((fails+1))
fi
}

# --- part guest-image: the guest's build of an app importing the image's libraries undeclared
part_guest_image() {
python3 "$PWD/test/test_guest_image.py" "$BIN"
case $? in
    0) echo "ok: guest-image" ;;
    77) echo "skip: guest-image (the image's host tools are not built)" ;;
    *) echo "FAIL: guest-image"; fails=$((fails+1)) ;;
esac
}

# --- part closure-ref: tools/closure_reference.py on a cold interface store
part_closure_ref() {
if python3 "$PWD/test/test_closure_reference.py"; then
    echo "ok: closure-ref"
else
    echo "FAIL: closure-ref"; fails=$((fails+1))
fi
}

# --- part real: `rz test` against rz0 on real packages
part_real() {
# --- test parity on real projects -------------------------------------------
# The fixture cases prove the four outcomes; these two prove the runner on
# real packages. Both implementations run from the workspace root and only
# the verdict lines are compared (timings normalised): build chatter is not
# part of the verdict. The second run reuses the first's build.
summ() {
    python3 - "$1" <<'PY'
import re, sys
r = re.compile(r"^(?:  Σ |  🧪 |    [✓✗⏱] |PKG |📦 |⚠ |🎉 |✓ All |✗ Some tests failed|✗ Failed test: )")
text = open(sys.argv[1], "rb").read().decode("utf-8", "surrogateescape")
# rz stamps the lines of a build of its own, rz0's build.py does not.
lines = [re.sub(r"^\[\+\d+\.\d+s\] ", "", line) for line in text.splitlines()]
out = [line for line in lines if r.match(line)]
out = [re.sub(r"\d+(?:\.\d+)?\s*(?:ns|us|µs|ms|s)(?=\b)", "<T>", line) for line in out]
sys.stdout.buffer.write(("\n".join(out) + ("\n" if out else "")).encode("utf-8", "surrogateescape"))
PY
}
# The exit codes are the check, so a mismatch is the whole report unless the
# runs say why: name the failed verdicts, each failed test with its assertion
# (the indented block under a file's ✗ line), each failed object compile's
# cause, and the tails that carry them.
failed_verdicts() {
    awk '/^ *(✗|Σ|✓ All)/ { print; in_fail = /^    ✗ /; next }
         / -c failed on / { print; next }
         in_fail && /^        / { print; next }
         { in_fail = 0 }' "$1" | tail -n 40
}
why_differ() {
    echo "---- $1 under $PYRZ ----"
    failed_verdicts "$TMP/r0-$1.out"
    tail -n 10 "$TMP/r0-$1.out"
    echo "---- $1 under $BIN ----"
    failed_verdicts "$TMP/nm-$1.out"
    tail -n 10 "$TMP/nm-$1.out"
}
# Between them the packages reach each step of a package's run: rld (a hosted
# and a Harland bin, a lib, a workspace dependency, a test.sh), imds (a fuzz
# replay). Each suite runs twice, so they are small packages whose own gate is
# the workspace sweep (projects/ritz/tools/test_nested_packages.py). Two runs
# that fail alike still agree, so the reference run must also pass: a package
# that no longer builds must not hide behind a matching exit code.
REAL_PACKAGES=(rld imds)
local p rc0 rcn
for p in "${REAL_PACKAGES[@]}"; do
    if [ "$PARITY_COMPILER" != ritz0 ]; then
        skip_parity "test-real-$p"
        continue
    fi
    (cd "$ROOT" && "$PYRZ" test "$p" --compiler ritz0) >"$TMP/r0-$p.out" 2>&1; rc0=$?
    (cd "$ROOT" && "$BIN" test "$p" --compiler ritz0) >"$TMP/nm-$p.out" 2>&1; rcn=$?
    summ "$TMP/r0-$p.out" >"$TMP/r0-$p.sum"
    summ "$TMP/nm-$p.out" >"$TMP/nm-$p.sum"
    if [ $rc0 -ne 0 ]; then
        echo "FAIL: test-real-$p: rz0 test exits $rc0, want 0"
        fails=$((fails+1))
        why_differ "$p"
    elif [ $rc0 -ne $rcn ]; then
        echo "FAIL: test-real-$p: exit $rcn, want $rc0"; fails=$((fails+1))
        why_differ "$p"
    elif ! diff -u "$TMP/r0-$p.sum" "$TMP/nm-$p.sum" >"$TMP/d-$p"; then
        echo "FAIL: test-real-$p: verdict lines differ"; sed 's/^/    /' "$TMP/d-$p"; fails=$((fails+1))
    else
        echo "ok: test-real-$p"
    fi
done
}

# --- the runner -------------------------------------------------------------
# Longest first, so the parts that bound the wall time start at once.
ALL_PARTS=(parity real stale-compiler jobs new plan guest-image closure-ref test-runner sweep-reuse sweep-slots generate windows run dispatch clean cli)

usage() {
    echo "usage: bash test.sh [PART...]   parts: ${ALL_PARTS[*]}" >&2
    exit 2
}
if [ $# -gt 0 ]; then
    parts=("$@")
    for p in "${parts[@]}"; do
        [[ " ${ALL_PARTS[*]} " == *" $p "* ]] || { echo "test.sh: no part '$p'" >&2; usage; }
    done
else
    parts=("${ALL_PARTS[@]}")
fi
jobs=${RZ_TEST_SH_JOBS:-${#parts[@]}}
[[ "$jobs" =~ ^[1-9][0-9]*$ ]] || { echo "test.sh: RZ_TEST_SH_JOBS must be a positive integer" >&2; usage; }

# One part in a subshell, so its variables, exports and `fails` stay its own.
# It leaves its output, its failure count and its wall time under $TMP; a
# part that dies before counting leaves no count, and that is a failure.
run_part() {
    local name=$1 t0=$SECONDS
    ( fails=0; "part_${name//-/_}"; echo "$fails" >"$TMP/part-$name.fails" ) \
        >"$TMP/part-$name.log" 2>&1 </dev/null
    echo $((SECONDS - t0)) >"$TMP/part-$name.secs"
    echo "… part $name finished in $(cat "$TMP/part-$name.secs")s"
}

t_all=$SECONDS
echo "test.sh: ${#parts[@]} part(s), $jobs at once: ${parts[*]}"
running=0
for p in "${parts[@]}"; do
    if [ "$running" -ge "$jobs" ]; then
        wait -n; running=$((running - 1))
    fi
    run_part "$p" &
    running=$((running + 1))
done
wait
wall=$((SECONDS - t_all))

for p in "${parts[@]}"; do
    echo "=== part $p ($(cat "$TMP/part-$p.secs")s)"
    cat "$TMP/part-$p.log"
    if [ -s "$TMP/part-$p.fails" ]; then
        fails=$((fails + $(cat "$TMP/part-$p.fails")))
    else
        echo "FAIL: part $p: stopped before it finished"; fails=$((fails+1))
    fi
done
echo "=== part times (wall ${wall}s, $jobs at once)"
for p in "${parts[@]}"; do
    printf 'time: %-12s %5ss\n' "$p" "$(cat "$TMP/part-$p.secs")"
done | sort -k3 -n -r

[ $fails -eq 0 ] || { echo "$fails rz CLI check(s) failed"; exit 1; }
