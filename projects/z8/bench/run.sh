#!/bin/bash
# z8's ZM4 benchmark harness (docs/DESIGN.md §10, ZM4).
#
#   bench/run.sh [--runs N] [--engine-option OPT]... [--baseline Z8] [BENCH...]
#
# Runs each bench/*.js (or the named ones) under the release z8 and under the
# pinned Node 22 (node.lock, fetched by tools/fetch-node.sh), N times each
# (default 5), and prints one Markdown table row per benchmark: the best CPU
# time (user + system, to 10 ms) of each engine, z8's factor over Node, z8's peak RSS, and the heap
# accounting z8 reports with --heap-stats. A benchmark whose stdout differs
# from Node's fails the run: a fast wrong answer is not a measurement.
# --baseline names another z8 binary (an earlier build) to run beside this
# one, alternating run by run so both see the same load; the table gains its
# time and this build's speed-up over it.
#
# Times include process start-up for both engines, about 30 ms for Node.
# CPU time rather than wall time, because a shared host's other load
# stretches wall time; the factor still has 10 ms granularity on Node's side.
#
# RESULTS.md holds the recorded numbers; after a change that moves them,
# re-run on a quiet machine and replace its tables with this output.
set -u
cd "$(dirname "$0")/.."

RUNS=5
BASE=""
OPTS=()
NAMES=()
while [ $# -gt 0 ]; do
    case "$1" in
        --runs) RUNS=$2; shift 2 ;;
        --engine-option) OPTS+=("$2"); shift 2 ;;
        --baseline) BASE=$2; shift 2 ;;
        -*) echo "bench: unknown option $1" >&2; exit 2 ;;
        *) NAMES+=("$1"); shift ;;
    esac
done
if [ ${#NAMES[@]} -eq 0 ]; then
    for f in bench/*.js; do NAMES+=("$(basename "$f" .js)"); done
fi

Z8=build/release/z8
if [ ! -x "$Z8" ]; then
    echo "bench: $Z8 not built; run ../../rz build z8 --release" >&2
    exit 1
fi
NODE=$(tools/fetch-node.sh) || { echo "bench: no pinned Node" >&2; exit 1; }

TMP=$(mktemp -d) || exit 1
trap 'rm -rf "$TMP"' EXIT

# One run of "$@" with its CPU time in ms on stdout; the command's stdout
# goes to $TMP/out.$TAG, its stderr to $TMP/err.$TAG and its peak RSS in KB
# to $TMP/rss.$TAG.
one_run() {
    local tag=$1
    shift
    /usr/bin/time -f "%U %S %M" -o "$TMP/time" "$@" > "$TMP/out.$tag" 2> "$TMP/err.$tag" || return 1
    awk '{ print $3 }' "$TMP/time" > "$TMP/rss.$tag"
    awk '{ printf "%d", ($1 + $2) * 1000 }' "$TMP/time"
}

# The smaller of two times, either of which may be empty.
min_ms() {
    if [ -z "$1" ] || { [ -n "$2" ] && [ "$2" -lt "$1" ]; }; then echo "$2"; else echo "$1"; fi
}

head="| benchmark | z8 CPU ms | node CPU ms | factor | z8 peak RSS KB | z8 heap |"
rule="|---|---:|---:|---:|---:|---|"
if [ -n "$BASE" ]; then
    head="$head baseline CPU ms | speed-up |"
    rule="$rule---:|---:|"
fi
echo "$head"
echo "$rule"
status=0
for name in "${NAMES[@]}"; do
    js=bench/$name.js
    node_ms="" z8_ms="" base_ms="" failed=""
    for _ in $(seq "$RUNS"); do
        ms=$(one_run node "$NODE" "$js") || { failed="node failed on $js"; break; }
        node_ms=$(min_ms "$node_ms" "$ms")
        ms=$(one_run z8 "$Z8" --heap-stats "${OPTS[@]}" "$js") || { failed="z8 failed on $js"; break; }
        z8_ms=$(min_ms "$z8_ms" "$ms")
        if [ -n "$BASE" ]; then
            ms=$(one_run base "$BASE" "$js") || { failed="the baseline failed on $js"; break; }
            base_ms=$(min_ms "$base_ms" "$ms")
        fi
    done
    if [ -n "$failed" ]; then
        echo "bench: $failed" >&2
        status=1
        continue
    fi
    if ! cmp -s "$TMP/out.z8" "$TMP/out.node"; then
        echo "bench: $js prints differently under z8 and node" >&2
        status=1
        continue
    fi
    rss=$(cat "$TMP/rss.z8")
    heap=$(sed -n 's/^z8-heap: //p' "$TMP/err.z8")
    factor=$(awk -v z="$z8_ms" -v n="$node_ms" 'BEGIN { printf "%.1f", z / (n > 0 ? n : 1) }')
    row="| $name | $z8_ms | $node_ms | ${factor}x | $rss | $heap |"
    if [ -n "$BASE" ]; then
        speedup=$(awk -v b="$base_ms" -v z="$z8_ms" 'BEGIN { printf "%.2f", b / (z > 0 ? z : 1) }')
        row="$row $base_ms | ${speedup}x |"
    fi
    echo "$row"
done
exit $status
