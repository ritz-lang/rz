#!/bin/bash
# z8's ported sage corpus gate (epic #5183).
#
# The 172 cases in test/js/ are the sage tests that belong to z8, ported to
# end-to-end JavaScript; sage's two float.ritz tests moved to F1's ritzlib
# suite, so together the 174 are ported. Expectations were generated under
# the pinned Node 22 LTS (test/js/README.md). Every case must match its
# expectation, except those listed in test/expected-failures.txt, each with
# the open AGAST ticket that tracks it. A listed case must still fail: an
# unexpected pass (XPASS) fails this gate, so the list only shrinks and a
# case is promoted the moment the engine makes it true.
#
# test/gc/ is the GC stress corpus, run under `z8 --gc-stress` and judged
# the same way. Every case in both directories also runs under --gc-stress
# and must behave exactly as it does without it: the same stdout and exit
# status, never a leak (exit 3, the end-of-script check) and never a signal.
# The collector does not yet trace the realm's object model the VM runs on
# (#6018), so for now the check proves only that the flag is accepted; once
# it does, a difference is a rooting bug.
#
# RITZ_REF_NODE=/path/to/node re-runs every case against the reference and
# fails if an expectation has drifted. An unset or missing reference is a
# counted SKIP with its reason, never a pass (ritzunit DF1, #5231).
set -u
cd "$(dirname "$0")"

BIN=build/debug/z8
CASES=test/js
TOTAL_WANT=172
EXPECTED_FAILURES=test/expected-failures.txt
GC_CASES=test/gc
GC_TOTAL_WANT=6
EXIT_LEAK=3         # lib/cli.ritz: the heap leaked under --gc-stress
EXIT_SIGNAL=128     # a status at or past this is a signal, not an exit

# The generated parser must be what the grammar and ritzgen make today.
tools/regen.sh --check || exit 1

if [ ! -x "$BIN" ]; then
    echo "FAIL: $BIN not built; run ../../rz build z8" >&2
    exit 1
fi

TMP=$(mktemp -d) || { echo "FAIL: no scratch dir" >&2; exit 1; }
trap 'rm -rf "$TMP"' EXIT

total=$(find "$CASES" -maxdepth 1 -name '*.js' -type f | wc -l)
# Every tracked failure names a case that exists and an AGAST ticket.
while read -r case_name ticket _; do
    case "$case_name" in ''|'#'*) continue ;; esac
    if [ ! -f "$CASES/$case_name.js" ] && [ ! -f "$GC_CASES/$case_name.js" ]; then
        echo "FAIL: $EXPECTED_FAILURES lists $case_name, which is no case" >&2
        exit 1
    fi
    case "$ticket" in
        ''|*[!0-9]*) echo "FAIL: $EXPECTED_FAILURES: $case_name cites no AGAST ticket" >&2; exit 1 ;;
    esac
done < "$EXPECTED_FAILURES"

if [ "$total" -ne "$TOTAL_WANT" ]; then
    echo "FAIL: $total cases in $CASES, want $TOTAL_WANT" >&2
    exit 1
fi
gc_total=$(find "$GC_CASES" -maxdepth 1 -name '*.js' -type f | wc -l)
if [ "$gc_total" -ne "$GC_TOTAL_WANT" ]; then
    echo "FAIL: $gc_total cases in $GC_CASES, want $GC_TOTAL_WANT" >&2
    exit 1
fi

# True when $TMP/(out|err) and ACTUAL_RC match the case named by BASE.
matches() {
    local base=$1 want_rc=$2 actual_rc=$3
    [ -f "$base.out" ] || return 1
    cmp -s "$TMP/out" "$base.out" || return 1
    [ "$actual_rc" -eq "$want_rc" ] || return 1
    if [ -s "$base.err" ]; then
        grep -Fq -- "$(cat "$base.err")" "$TMP/err" || return 1
    fi
    return 0
}

REF="${RITZ_REF_NODE:-}"
node_state=skipped
if [ -n "$REF" ]; then
    if [ ! -x "$REF" ]; then
        echo "FAIL: RITZ_REF_NODE=$REF is not executable" >&2
        exit 1
    fi
    node_state=running
fi

passed=0
failed=0
expected_fail=0
xpass=0
node_ok=0
node_bad=0
node_skipped=0
missing=0
stress_ok=0
stress_bad=0

# The AGAST ticket that tracks case NAME as an expected failure, or nothing.
tracked_ticket() {
    awk -v name="$1" '$1 == name { print $2; exit }' "$EXPECTED_FAILURES"
}

# One case: its reference check, then z8 with ENGINE_ARGS, which must not
# match yet, then the --gc-stress run, which must match z8's own answer.
run_case() {
    local js=$1
    local base=${js%.js}
    local name
    name=$(basename "$base")
    if [ ! -f "$base.out" ]; then
        echo "FAIL: $name has no .out expectation" >&2
        missing=$((missing + 1))
        return
    fi
    local want_rc=0
    [ -f "$base.exit" ] && want_rc=$(tr -d ' \n' < "$base.exit")

    # Reference check: the expectation must still be Node's answer.
    local rc
    if [ "$node_state" = running ]; then
        "$REF" "$js" > "$TMP/out" 2> "$TMP/err"
        rc=$?
        if matches "$base" "$want_rc" "$rc"; then
            node_ok=$((node_ok + 1))
        else
            echo "FAIL: $name: node version $( "$REF" --version ) disagrees with the recorded expectation" >&2
            node_bad=$((node_bad + 1))
        fi
    else
        node_skipped=$((node_skipped + 1))
    fi

    # z8 must match, unless the case is a tracked expected failure.
    "$BIN" "${ENGINE_ARGS[@]}" "$js" > "$TMP/out" 2> "$TMP/err"
    rc=$?
    local ticket
    ticket=$(tracked_ticket "$name")
    if matches "$base" "$want_rc" "$rc"; then
        if [ -n "$ticket" ]; then
            echo "XPASS: $name matches its expectation; remove it from $EXPECTED_FAILURES (#$ticket)" >&2
            xpass=$((xpass + 1))
        else
            passed=$((passed + 1))
        fi
    elif [ -n "$ticket" ]; then
        echo "EXPECTED FAIL $name (#$ticket)"
        expected_fail=$((expected_fail + 1))
    else
        echo "FAIL: $name: exit $rc, stderr: $(head -c 200 "$TMP/err")" >&2
        failed=$((failed + 1))
    fi

    # --gc-stress must change nothing a script can see, and must not leak.
    "$BIN" "$js" > "$TMP/plain" 2> /dev/null
    local plain_rc=$?
    "$BIN" --gc-stress "$js" > "$TMP/out" 2> "$TMP/err"
    rc=$?
    if [ "$rc" -eq "$EXIT_LEAK" ]; then
        echo "FAIL: $name leaks under --gc-stress: $(cat "$TMP/err")" >&2
        stress_bad=$((stress_bad + 1))
    elif [ "$rc" -ge "$EXIT_SIGNAL" ]; then
        echo "FAIL: $name dies by signal $((rc - EXIT_SIGNAL)) under --gc-stress" >&2
        stress_bad=$((stress_bad + 1))
    elif [ "$rc" -ne "$plain_rc" ] || ! cmp -s "$TMP/out" "$TMP/plain"; then
        echo "FAIL: $name behaves differently under --gc-stress (exit $rc, $plain_rc without)" >&2
        stress_bad=$((stress_bad + 1))
    else
        stress_ok=$((stress_ok + 1))
    fi
}

ENGINE_ARGS=()
for js in "$CASES"/*.js; do
    run_case "$js"
done
ENGINE_ARGS=(--gc-stress)
for js in "$GC_CASES"/*.js; do
    run_case "$js"
done

if [ "$node_state" = running ]; then
    echo "node reference: $node_ok verified, $node_bad disagreed"
else
    echo "node reference: SKIPPED ($node_skipped cases; RITZ_REF_NODE unset; expectations from node v22.23.5)"
fi
echo "sage corpus: $total cases here (+2 in F1's float suite); gc corpus: $gc_total cases; $passed pass, $failed fail, $expected_fail tracked expected failures, $xpass XPASS"
echo "gc-stress: $stress_ok cases unchanged under --gc-stress, $stress_bad changed, leaked or crashed"

[ "$missing" -eq 0 ] || { echo "FAIL: $missing case(s) missing .out" >&2; exit 1; }
[ "$node_bad" -eq 0 ] || { echo "FAIL: $node_bad expectation(s) drifted from the reference" >&2; exit 1; }
[ "$stress_bad" -eq 0 ] || { echo "FAIL: $stress_bad case(s) failed under --gc-stress" >&2; exit 1; }
[ "$failed" -eq 0 ] || { echo "FAIL: $failed case(s) do not match their expectation" >&2; exit 1; }
[ "$xpass" -eq 0 ] || { echo "FAIL: $xpass case(s) passed and must be promoted out of the expected-failure set" >&2; exit 1; }
exit 0
