#!/usr/bin/env bash
# Tests for latency.sh: the per-car merge-latency journal and its summary.
# Run: bash test-latency.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fails=0
ok()  { echo "ok   - $1"; }
bad() { echo "FAIL - $1"; fails=$((fails + 1)); }
has() { grep -qF -- "$2" <<<"$1" && ok "$3" || { bad "$3"; echo "$1" | sed 's/^/     | /'; }; }
eq()  { [[ "$1" == "$2" ]] && ok "$3" || { bad "$3 (got '$1', want '$2')"; }; }

LAT="$HERE/latency.sh"
ep() { date -u -d "$1" +%s; }

# --- 1. summary: stage percentiles over a fixture journal ------------------
# Five cars, enqueued at 1000.  Stage durations per car k=1..5:
#   enqueue->gate 100k, gate 10k, gate->push k, push->ci 60k.
# p50 nearest-rank (ceil(.5*5)=3rd) = k=3; p90 (ceil(.9*5)=5th) = k=5.
J="$T/j1.tsv"
: > "$J"
for k in 1 2 3 4 5; do
    enq=1000
    gs=$((1000 + 100 * k))
    ge=$((gs + 10 * k))
    push=$((ge + k))
    ci=$((push + 60 * k))
    printf 'car\ttip%d\treap%d\tr%d\t%s\t%s\t%s\t%s\n' "$k" "$k" "$k" "$enq" "$gs" "$ge" "$push" >> "$J"
    printf 'ci\ttip%d\t%s\n' "$k" "$ci" >> "$J"
done
out="$(RZ_LATENCY_LOG="$J" bash "$LAT" summary --tsv --n 5)"
eq "$(grep -P '^enqueue->gate\t' <<<"$out")" $'enqueue->gate\t5\t300\t500' "enqueue->gate p50/p90"
eq "$(grep -P '^gate\t' <<<"$out")" $'gate\t5\t30\t50' "gate p50/p90"
eq "$(grep -P '^gate->push\t' <<<"$out")" $'gate->push\t5\t3\t5' "gate->push p50/p90"
eq "$(grep -P '^push->ci\t' <<<"$out")" $'push->ci\t5\t180\t300' "push->ci p50/p90"
eq "$(grep -P '^total\t' <<<"$out")" $'total\t5\t513\t855' "total end-to-end p50/p90"

# --- 2. summary: the window is the last N by push, not file order ----------
# Reverse the file order; the last 3 by push are k=3,4,5, whose total is
# 171k: p50 nearest-rank of [513,684,855] = 684, p90 = 855.
sort -r "$J" > "$T/j1r.tsv"
out="$(RZ_LATENCY_LOG="$T/j1r.tsv" bash "$LAT" summary --tsv --n 3)"
eq "$(grep -P '^total\t' <<<"$out")" $'total\t3\t684\t855' "window is the last N by push"

# --- 3. summary: a missing stage narrows only that row ---------------------
# tip3 has no gate start/end: enqueue->gate, gate and gate->push lose one
# sample; push->ci and total keep all five.
sed 's/^\(car\ttip3\t[^\t]*\t[^\t]*\t[^\t]*\)\t[^\t]*\t[^\t]*/\1\t-\t-/' "$J" > "$T/j2.tsv"
out="$(RZ_LATENCY_LOG="$T/j2.tsv" bash "$LAT" summary --tsv --n 5)"
eq "$(grep -P '^gate\t' <<<"$out")" $'gate\t4\t20\t50' "gate row drops the uncovered car"
eq "$(grep -P '^push->ci\t' <<<"$out")" $'push->ci\t5\t180\t300' "push->ci keeps every car"
eq "$(grep -P '^total\t' <<<"$out")" $'total\t5\t513\t855' "total keeps every car"

# --- 4. summary: last car line wins, earliest enqueue wins -----------------
# A car rebuilt twice keeps its first enqueue; its newer land record wins.
J2="$T/j3.tsv"
printf 'enq\treapX\t1000\nenq\treapX\t900\n' > "$J2"
printf 'car\ttipX\treapX\trX\t-\t5000\t5100\t5200\n' >> "$J2"
printf 'car\ttipX\treapX\trX\t-\t5000\t5100\t5400\n' >> "$J2"
printf 'ci\ttipX\t6000\n' >> "$J2"
out="$(RZ_LATENCY_LOG="$J2" bash "$LAT" summary --tsv --n 1)"
eq "$(grep -P '^enqueue->gate\t' <<<"$out")" $'enqueue->gate\t1\t4100\t4100' "enqueue is the earliest seen"
eq "$(grep -P '^gate->push\t' <<<"$out")" $'gate->push\t1\t300\t300' "the last car line wins"
eq "$(grep -P '^total\t' <<<"$out")" $'total\t1\t5100\t5100' "total from earliest enqueue to CI green"

# --- 5. span: gate start/end from a real-shaped log ------------------------
printf 'UNIT=ritz-gate-x\nSHA=deadbeef\nBASE=cafe\nWAITING for a gate slot, queue position 1 2026-11-29T22:00:00+00:00\nSLOT=0 START 2026-11-29T22:05:00+00:00\noutput\nUNIT=ritz-gate-x\nSHA=deadbeef\nEND=1795990500\nEXIT=0\n' \
    > "$T/g1.log"
eq "$(bash "$LAT" span "$T/g1.log")" "$(ep 2026-11-29T22:05:00Z) 1795990500" "span reads START and END"
# No END= line: the log's mtime is the gate's end.
printf 'UNIT=ritz-gate-y\nSHA=beef\nSLOT=1 START 2026-11-29T23:00:00+00:00\nEXIT=0\n' > "$T/g2.log"
touch -d @1795995000 "$T/g2.log"
eq "$(bash "$LAT" span "$T/g2.log")" "$(ep 2026-11-29T23:00:00Z) 1795995000" "span falls back to the log's mtime"
eq "$(bash "$LAT" span "$T/missing.log")" "- -" "span on a missing log is '- -'"

# --- 6. backfill: main history + gate logs + gh run list -------------------
# A throwaway origin with three car commits; a passing gate log covering c2
# and c3 (BASE=c1); a gh JSON with one run per commit.  Backfill writes car
# lines (enqueue from the commit's committer date, push from the run's
# createdAt, CI green from its updatedAt) and the summary can then print.
O="$T/origin.git"; M="$T/main"
git init -q --bare -b main "$O"
git clone -q "$O" "$M" 2>/dev/null
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
git -C "$M" commit -q --allow-empty -m init
tree="$(git -C "$M" rev-parse HEAD^{tree})"
c1="$(GIT_COMMITTER_DATE='2026-11-29T20:00:00Z' git -C "$M" commit-tree "$tree" -p "$(git -C "$M" rev-parse HEAD)" -m 'r1: 🤖 car one')"
git -C "$M" reset -q --hard "$c1"
c2="$(GIT_COMMITTER_DATE='2026-11-29T20:10:00Z' git -C "$M" commit-tree "$tree" -p "$c1" -m 'r2: 🤖 car two')"
git -C "$M" reset -q --hard "$c2"
c3="$(GIT_COMMITTER_DATE='2026-11-29T20:20:00Z' git -C "$M" commit-tree "$tree" -p "$c2" -m 'r3: 🤖 car three')"
git -C "$M" reset -q --hard "$c3"
git -C "$M" push -q origin HEAD:main
G="$T/gates"; mkdir -p "$G"
GEND="$(ep 2026-11-29T21:20:00Z)"
printf 'UNIT=ritz-gate-t\nSHA=%s\nBASE=%s\nSLOT=0 START 2026-11-29T21:00:00+00:00\nEND=%s\nEXIT=0\n' \
    "$c3" "$c1" "$GEND" > "$G/t-$c3.log"
cat > "$T/gh.json" <<JSON
[
 {"headSha":"$c1","status":"completed","conclusion":"success","createdAt":"2026-11-29T21:30:00Z","updatedAt":"2026-11-29T22:30:00Z"},
 {"headSha":"$c2","status":"completed","conclusion":"success","createdAt":"2026-11-29T21:35:00Z","updatedAt":"2026-11-29T22:45:00Z"},
 {"headSha":"$c3","status":"completed","conclusion":"success","createdAt":"2026-11-29T21:40:00Z","updatedAt":"2026-11-29T23:10:00Z"}
]
JSON
JB="$T/jb.tsv"
RZ_GATE_DIR="$G" RZ_MAIN_WT="$M" RZ_LATENCY_LOG="$JB" RZ_GH_JSON="$T/gh.json" \
    bash "$LAT" backfill >/dev/null
eq "$(grep -cP "^car\t" "$JB")" 3 "backfill writes one car line per landed car"
eq "$(grep -P "^car\t$c1\t" "$JB" | awk -F'\t' '{print $6" "$7}')" "- -" "a car outside every gate log has no gate span"
eq "$(grep -P "^car\t$c2\t" "$JB" | awk -F'\t' '{print $5" "$6" "$7" "$8}')" \
    "$(ep 2026-11-29T20:10:00Z) $(ep 2026-11-29T21:00:00Z) $GEND $(ep 2026-11-29T21:35:00Z)" \
    "a covered car gets its gate span and push"
eq "$(grep -P "^car\t$c3\t" "$JB" | awk -F'\t' '{print $5}')" "$(ep 2026-11-29T20:20:00Z)" \
    "enqueue is the commit's committer date"
eq "$(grep -P '^ci\t'"$c3"'\t' "$JB" | awk -F'\t' '{print $3}')" "$(ep 2026-11-29T23:10:00Z)" \
    "CI green is the run's successful updatedAt"
out="$(RZ_LATENCY_LOG="$JB" bash "$LAT" summary --tsv --n 20)"
eq "$(grep -P '^push->ci\t' <<<"$out")" $'push->ci\t3\t4200\t5400' "push->ci over the backfilled cars"
eq "$(grep -P '^total\t' <<<"$out")" $'total\t3\t9300\t10200' "end-to-end over the backfilled cars"
# Idempotent: a second backfill adds no car line, and fills nothing twice.
RZ_GATE_DIR="$G" RZ_MAIN_WT="$M" RZ_LATENCY_LOG="$JB" RZ_GH_JSON="$T/gh.json" \
    bash "$LAT" backfill >/dev/null
eq "$(grep -cP "^car\t" "$JB")" 3 "backfill is idempotent"
eq "$(grep -cP '^ci\t'"$c3"'\t' "$JB")" 1 "backfill records CI green once"

# --- 7. summary: the window's gate jobs and boots over their wall ceiling --
# J's window is tip1..tip5: tip5's gate ran a boot over its ceiling,
# tip2's stayed within, and a gate outside the window is not read.
W="$T/walls"; mkdir -p "$W"
printf '[jobs]\n\n[boots]\n"Boot a" = { cost = 10, ceiling = 100 }\n' > "$T/wall.toml"
wall_log() { printf 'SHA=%s\nCPU_FACTOR=0.500 (host.env)\n[Boot a] END 2026-12-15T10:00:00+00:00 %ss rc=0\nEXIT=2\n' "$1" "$2" > "$W/$3"; }
wall_log tip5 60.0 train-5.log
wall_log tip2 40.0 train-2.log
wall_log tipZ 900.0 train-z.log
out="$(RZ_LATENCY_LOG="$J" RZ_GATE_DIR="$W" RZ_WALL_TABLE="$T/wall.toml" bash "$LAT" summary --n 5)"
has "$out" "wall budget: 1 breach(es) in 2 gate log(s) of these cars:" "summary counts the window's gate logs and breaches"
has "$out" "  train-5.log: [boot] Boot a: 60.0s raw, 120.0s normalised > ceiling 100s" "summary names the breach and its log"
[[ "$out" != *train-z.log* ]] && ok "a gate outside the window is not read" || bad "a gate outside the window is not read"
out="$(RZ_LATENCY_LOG="$J" RZ_GATE_DIR="$T/none" bash "$LAT" summary --n 5)"
has "$out" "wall budget: no gate log for these cars in $T/none" "no gate log is said, not silent"

echo
[[ $fails -eq 0 ]] && echo "all latency tests passed" || echo "$fails latency test(s) failed"
exit $((fails > 0))
