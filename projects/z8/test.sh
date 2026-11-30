#!/bin/bash
# z8's ported sage corpus gate (epic #5183).
#
# The 172 cases in test/js/ are the sage tests that belong to z8, ported to
# end-to-end JavaScript; sage's two float.ritz tests moved to F1's ritzlib
# suite, so together the 174 are ported. Expectations were generated under
# the pinned Node 22 LTS (test/js/README.md). z8 does not run scripts yet, so
# every case is a tracked expected failure, listed by name: green now means
# "all still failing for the expected reason", not "JavaScript works". An
# unexpected pass (XPASS) fails this gate so the case is promoted the moment
# the engine makes it true.
#
# RITZ_REF_NODE=/path/to/node re-runs every case against the reference and
# fails if an expectation has drifted. An unset or missing reference is a
# counted SKIP with its reason, never a pass (ritzunit DF1, #5231).
set -u
cd "$(dirname "$0")"

BIN=build/debug/z8
CASES=test/js
TOTAL_WANT=172

if [ ! -x "$BIN" ]; then
    echo "FAIL: $BIN not built; run ../../rz build z8" >&2
    exit 1
fi

TMP=$(mktemp -d) || { echo "FAIL: no scratch dir" >&2; exit 1; }
trap 'rm -rf "$TMP"' EXIT

total=$(find "$CASES" -maxdepth 1 -name '*.js' -type f | wc -l)
if [ "$total" -ne "$TOTAL_WANT" ]; then
    echo "FAIL: $total cases in $CASES, want $TOTAL_WANT" >&2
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

expected_fail=0
xpass=0
node_ok=0
node_bad=0
node_skipped=0
missing=0

for js in "$CASES"/*.js; do
    base=${js%.js}
    name=$(basename "$base")
    if [ ! -f "$base.out" ]; then
        echo "FAIL: $name has no .out expectation" >&2
        missing=$((missing + 1))
        continue
    fi
    want_rc=0
    [ -f "$base.exit" ] && want_rc=$(tr -d ' \n' < "$base.exit")

    # Reference check: the expectation must still be Node's answer.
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

    # z8 must not match yet: a match means the case is now green.
    "$BIN" "$js" > "$TMP/out" 2> "$TMP/err"
    rc=$?
    if matches "$base" "$want_rc" "$rc"; then
        echo "XPASS: $name matches its expectation; remove it from the tracked expected failures (#5183)" >&2
        xpass=$((xpass + 1))
    else
        echo "EXPECTED FAIL $name (#5183)"
        expected_fail=$((expected_fail + 1))
    fi
done

if [ "$node_state" = running ]; then
    echo "node reference: $node_ok verified, $node_bad disagreed"
else
    echo "node reference: SKIPPED ($node_skipped cases; RITZ_REF_NODE unset; expectations from node v22.23.5)"
fi
echo "sage corpus: $total cases here (+2 in F1's float suite), $expected_fail tracked expected failures (#5183), $xpass XPASS"

[ "$missing" -eq 0 ] || { echo "FAIL: $missing case(s) missing .out" >&2; exit 1; }
[ "$node_bad" -eq 0 ] || { echo "FAIL: $node_bad expectation(s) drifted from the reference" >&2; exit 1; }
[ "$xpass" -eq 0 ] || { echo "FAIL: $xpass case(s) passed and must be promoted out of the expected-failure set" >&2; exit 1; }
exit 0
