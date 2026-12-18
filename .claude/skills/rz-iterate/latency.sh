#!/usr/bin/env bash
#
# Per-car merge latency: enqueue -> gate -> push -> CI green.
#
# The train appends to a journal in the gate log dir, <gate dir>/latency.tsv
# (RZ_LATENCY_LOG overrides), so the number is measured per car, not guessed:
#
#   enq <car-sha> <epoch>       build saw the car (its REAP sha; a rebuild
#                               records it again, the summary keeps the first)
#   car <tip> <reaped> <branch> <enq> <gate-start> <gate-end> <push>
#                               land landed <tip>; '-' for an unknown field
#   ci  <tip> <epoch>           the GitHub run for <tip> finished green
#
# train.sh's `build` writes `enq`, and its `land` writes `car` with the span
# parsed from the train's gate log (run-gate.sh's SLOT=... START and END=
# lines) and the push, so every car is recorded as it lands.  CI green comes
# from `gh run list` after the push: `backfill` folds it in (and fills cars
# that landed before this journal existed, from main's history).
#
# Commands:
#   latency.sh enq <reaped>                     record a car's enqueue (now)
#   latency.sh car <tip> <reaped> <branch> \
#                <enq> <gstart> <gend> <push>   record a landed car
#   latency.sh ci <tip> [<epoch>]               record a car's CI green
#   latency.sh span <gate-log>                  print "<start> <end>" epochs
#                                               (END=, else the log's mtime)
#   latency.sh backfill [--no-gh]               fill cars/CI from main's
#                                               history, gate logs and
#                                               `gh run list` (RZ_GH_JSON
#                                               reads a saved JSON instead)
#   latency.sh summary [--tsv] [--n N]          p50/p90 per stage over the
#                                               last N merges whose CI went
#                                               green (default 20), then the
#                                               gate jobs and boots over
#                                               their wall ceiling in those
#                                               cars' gate logs
#   latency.sh report  [--tsv] [--n N]          backfill, then summary
#
# Percentiles are nearest-rank: sorted samples, index ceil(p*n)-1.  A car
# still waiting on CI is not an end-to-end sample, so the window is the last
# N cars that are green (falling back to every landed car when none is, so
# the partial stages still print).  A stage uses only cars where both ends
# are known, so a missing gate span narrows the gate rows and never poisons
# the end-to-end number.
#
# Wall budget: the human summary ends with the gate jobs and
# boots over their ceiling (projects/ritz/tools/boot_costs.toml) in the gate
# logs whose SHA= is a car of the window, each checked as
# `boot_costs.py check` does.  RZ_WALL_TABLE names another table.
set -euo pipefail

GATES="${RZ_GATE_DIR:-$HOME/dev/ritz-lang/gate-logs}"
TOOLS="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../projects/ritz/tools" && pwd -P)"
LOG="${RZ_LATENCY_LOG:-$GATES/latency.tsv}"
MAIN_WT="${RZ_MAIN_WT:-$HOME/dev/ritz-lang/rz}"
N="${RZ_LATENCY_N:-20}"

die() { echo "error: $*" >&2; exit 1; }
now() { echo "${RZ_TRAIN_NOW:-$(date +%s)}"; }

# span <log>: the gate's start and end as epoch seconds, '-' for unknown.
# run-gate.sh writes `SLOT=<n> START <ISO>` when it takes a slot and `END=`
# beside the verdict trailer; an older or foreign log has no END, so its
# mtime (the last write) stands in.
cmd_span() {
    local f="${1:?usage: latency.sh span <gate-log>}" s e
    [[ -f "$f" ]] || { echo "- -"; return 0; }
    s="$(sed -n 's/^SLOT=[0-9][0-9]* START //p' "$f" | head -1)"
    if [[ -n "$s" ]]; then s="$(date -d "$s" +%s 2>/dev/null || echo -)"; else s=-; fi
    e="$(sed -n 's/^END=//p' "$f" | tail -1)"
    [[ -n "$e" ]] || e="$(stat -c %Y "$f" 2>/dev/null || echo -)"
    echo "$s $e"
}

cmd_enq() {
    [[ $# -eq 1 ]] || die "usage: latency.sh enq <reaped>"
    mkdir -p "$(dirname "$LOG")"
    printf 'enq\t%s\t%s\n' "$1" "$(now)" >> "$LOG"
}

cmd_car() {
    [[ $# -eq 7 ]] || die "usage: latency.sh car <tip> <reaped> <branch> <enq> <gstart> <gend> <push>"
    mkdir -p "$(dirname "$LOG")"
    printf 'car\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$@" >> "$LOG"
}

cmd_ci() {
    [[ $# -eq 1 || $# -eq 2 ]] || die "usage: latency.sh ci <tip> [<epoch>]"
    mkdir -p "$(dirname "$LOG")"
    printf 'ci\t%s\t%s\n' "$1" "${2:-$(now)}" >> "$LOG"
}

# --- summary ---------------------------------------------------------------
cmd_summary() {
    local mode=human
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --tsv) mode=tsv ;;
            --n) shift; N="${1:?--n needs a number}" ;;
            *) die "unknown summary option '$1'" ;;
        esac
        shift
    done
    [[ "$N" =~ ^[1-9][0-9]*$ ]] || die "--n must be a whole number >= 1"
    if [[ ! -f "$LOG" ]]; then
        echo "latency: no journal at $LOG (nothing landed yet)" >&2
        [[ "$mode" == tsv ]] && printf 'enqueue->gate\t0\t-\t-\n'
        return 0
    fi
    python3 - "$LOG" "$N" "$mode" "$GATES" "$TOOLS" "${RZ_WALL_TABLE:-}" <<'PY'
import glob, math, os, re, sys, datetime
from pathlib import Path

log, n, mode = sys.argv[1], int(sys.argv[2]), sys.argv[3]
gates, tools, wall_table = sys.argv[4], sys.argv[5], sys.argv[6] or None
STAGES = ["enqueue->gate", "gate", "gate->push", "push->ci", "total"]

def num(x):
    return int(x) if x.lstrip("-").isdigit() else None

enq = {}                      # reaped sha -> earliest enqueue
cars = {}                     # tip -> last car record
ci = {}                       # tip -> last CI-green epoch
with open(log, encoding="utf-8") as fh:
    for line in fh:
        f = line.rstrip("\n").split("\t")
        if not f or f[0].startswith("#"):
            continue
        if f[0] == "enq" and len(f) >= 3:
            t = num(f[2])
            if t is not None:
                enq[f[1]] = min(enq.get(f[1], t), t)
        elif f[0] == "car" and len(f) >= 8:
            cars[f[1]] = {"reaped": f[2], "branch": f[3], "enq": f[4],
                          "gs": f[5], "ge": f[6], "push": f[7]}
        elif f[0] == "ci" and len(f) >= 3:
            t = num(f[2])
            if t is not None:
                ci[f[1]] = t

rows = []
for tip, r in cars.items():
    push = num(r["push"])
    if push is None:          # not landed (or no CI data yet): not a car yet
        continue
    start = num(r["enq"])
    if start is None and r["reaped"] in enq:
        start = enq[r["reaped"]]
    rows.append({"tip": tip, "enq": start, "gs": num(r["gs"]),
                 "ge": num(r["ge"]), "push": push, "ci": ci.get(tip)})
rows.sort(key=lambda r: (r["push"], r["tip"]))
total_cars = len(rows)
# A percentile is taken over completed merges: a car still waiting on CI has
# no end-to-end latency yet.  When nothing is green (a fresh journal), fall
# back to every landed car so the partial stages still print.
complete = [r for r in rows if r["ci"] is not None]
pool = complete if complete else rows
rows = pool[-n:]

def pct(vals, p):
    vals = sorted(vals)
    return vals[max(0, math.ceil(p * len(vals)) - 1)]

def stage(row):
    a, b, c, d, e = row["enq"], row["gs"], row["ge"], row["push"], row["ci"]
    return {
        "enqueue->gate": b - a if a is not None and b is not None else None,
        "gate": c - b if b is not None and c is not None else None,
        "gate->push": d - c if c is not None and d is not None else None,
        "push->ci": e - d if d is not None and e is not None else None,
        "total": e - a if a is not None and e is not None else None,
    }

samples = {s: [] for s in STAGES}
for r in rows:
    for s, v in stage(r).items():
        if v is not None:
            samples[s].append(v)

if mode == "tsv":
    for s in STAGES:
        v = samples[s]
        print("%s\t%d\t%s\t%s" % (s, len(v),
                                  pct(v, 0.5) if v else "-",
                                  pct(v, 0.9) if v else "-"))
else:
    def iso(t):
        return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    def dur(t):
        if t >= 3600:
            return "%dh%02dm" % (t // 3600, (t % 3600) // 60)
        if t >= 60:
            return "%dm%02ds" % (t // 60, t % 60)
        return "%ds" % t
    window = ""
    if rows:
        window = ", push window %s .. %s" % (iso(rows[0]["push"]), iso(rows[-1]["push"]))
    print("latency: %d car(s) landed, %d complete (CI green), last %d%s"
          % (total_cars, len(complete), len(rows), window))
    print("%-15s %4s %9s %9s" % ("stage", "n", "p50", "p90"))
    for s in STAGES:
        v = samples[s]
        if v:
            print("%-15s %4d %9s %9s" % (s, len(v), dur(pct(v, 0.5)), dur(pct(v, 0.9))))
        else:
            print("%-15s %4d %9s %9s" % (s, 0, "-", "-"))

    # The window's gate logs, checked against the wall ceilings.
    sys.path.insert(0, tools)
    import boot_costs
    tips = {r["tip"] for r in rows}
    checked, breaches = 0, []
    for path in sorted(glob.glob(os.path.join(gates, "*.log"))):
        text = Path(path).read_text(errors="replace")
        shas = re.findall(r"^SHA=(\S+)$", text, re.M)
        if not shas or shas[-1] not in tips:
            continue
        checked += 1
        lines, _ = boot_costs.check_text(text, Path(wall_table) if wall_table else None)
        breaches += ["  %s:%s" % (os.path.basename(path), b[1:]) for b in lines[1:]]
    if not checked:
        print("wall budget: no gate log for these cars in %s" % gates)
    else:
        print("wall budget: %d breach(es) in %d gate log(s) of these cars%s"
              % (len(breaches), checked, ":" if breaches else ""))
        for b in breaches:
            print(b)
PY
}

# --- backfill --------------------------------------------------------------
# A car is a main-branch squash commit (`...: 🤖 ...`): hand landings and
# train-reconcile commits are not cars.  Enqueue is the commit's committer
# date (the room's REAP commit keeps it through the cherry-pick); push and CI
# green are the oldest run for the SHA's createdAt and the oldest successful
# run's updatedAt, from `gh run list`.  A gate log with EXIT=0 covers every
# main commit in BASE..SHA, which supplies that car's gate span.
gh_tsv() {
    python3 - "$1" <<'PY'
import datetime, json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        runs = json.load(fh)
except Exception as e:
    sys.stderr.write("latency: cannot parse gh run list JSON: %s\n" % e)
    raise SystemExit(1)
def ep(s):
    return int(datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
               .replace(tzinfo=datetime.timezone.utc).timestamp())
push, green = {}, {}
for r in runs:
    sha = r.get("headSha") or ""
    if not sha or not r.get("createdAt"):
        continue
    c = ep(r["createdAt"])
    push[sha] = min(push.get(sha, c), c)
    if r.get("conclusion") == "success" and r.get("updatedAt"):
        u = ep(r["updatedAt"])
        green[sha] = min(green.get(sha, u), u)
for sha, t in push.items():
    print("PUSH\t%s\t%d" % (sha, t))
for sha, t in green.items():
    print("GREEN\t%s\t%d" % (sha, t))
PY
}

cmd_backfill() {
    local use_gh=1
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --no-gh) use_gh=0 ;;
            *) die "unknown backfill option '$1'" ;;
        esac
        shift
    done
    mkdir -p "$(dirname "$LOG")"
    declare -A push_of=() green_of=() span_s=() span_e=()
    declare -A known=() have_ci=()

    # Cars already recorded (live landings).
    if [[ -f "$LOG" ]]; then
        while IFS=$'\t' read -r kind a _; do
            case "$kind" in
                car) known[$a]=1 ;;
                ci) have_ci[$a]=1 ;;
            esac
        done < "$LOG"
    fi

    # CI data: one `gh run list` for main, or a saved JSON for a test.
    local gj="${RZ_GH_JSON:-}" src="gh run list"
    if [[ -z "$gj" ]]; then
        if [[ $use_gh -eq 1 ]] && command -v gh >/dev/null 2>&1; then
            gj="$(mktemp)"
            gh run list --workflow main.yml --branch main --limit 200 \
                --json headSha,status,conclusion,createdAt,updatedAt > "$gj" 2>/dev/null \
                || { echo "latency: gh run list failed; backfilling gate spans only" >&2; : > "$gj"; }
            BACKFILL_GH_TMP="$gj"
        else
            src="none (no gh)"; gj=/dev/null
        fi
    fi
    if [[ -n "$gj" && "$gj" != /dev/null && -s "$gj" ]]; then
        local k a b
        while IFS=$'\t' read -r k a b; do
            case "$k" in
                PUSH) push_of[$a]="$b" ;;
                GREEN) green_of[$a]="$b" ;;
            esac
        done < <(gh_tsv "$gj" || true)
    fi
    [[ -z "${BACKFILL_GH_TMP:-}" ]] || { rm -f "$BACKFILL_GH_TMP"; unset BACKFILL_GH_TMP; }

    # Gate spans: a passing log covers every commit between its BASE and SHA.
    git -C "$MAIN_WT" fetch -q origin 2>/dev/null || true
    local f sha base rc s e c
    shopt -s nullglob
    for f in "$GATES"/*.log; do
        [[ "$f" == *.unit.sh ]] && continue
        sha="$(sed -n 's/^SHA=//p' "$f" | tail -1)"
        base="$(sed -n 's/^BASE=//p' "$f" | tail -1)"
        rc="$(sed -n 's/^EXIT=//p' "$f" | tail -1)"
        [[ -n "$sha" && -n "$base" && "$rc" == 0 ]] || continue
        read -r s e < <(cmd_span "$f")
        while read -r c; do
            [[ -n "${span_s[$c]:-}" ]] || { span_s[$c]="$s"; span_e[$c]="$e"; }
        done < <(git -C "$MAIN_WT" rev-list "$base..$sha" 2>/dev/null)
    done
    shopt -u nullglob

    # Main's car commits, newest first.
    local added=0 cig=0 tip ct subj branch gs ge push
    while IFS=$'\t' read -r tip ct subj; do
        [[ "$subj" == *🤖* ]] || continue
        [[ -n "${known[$tip]:-}" ]] || {
            push="${push_of[$tip]:--}"
            [[ "$push" != - ]] || continue        # no run: not a landed car yet
            branch="${subj%%: *}"; [[ "$branch" != "$subj" ]] || branch=-
            gs="${span_s[$tip]:--}"; ge="${span_e[$tip]:--}"
            printf 'car\t%s\t-\t%s\t%s\t%s\t%s\t%s\n' \
                "$tip" "$branch" "$ct" "$gs" "$ge" "$push" >> "$LOG"
            known[$tip]=1; added=$((added + 1))
        }
        # CI green for a car already in the journal (it landed, then CI ran).
        if [[ -n "${green_of[$tip]:-}" && -z "${have_ci[$tip]:-}" ]]; then
            printf 'ci\t%s\t%s\n' "$tip" "${green_of[$tip]}" >> "$LOG"
            have_ci[$tip]=1; cig=$((cig + 1))
        fi
    done < <(git -C "$MAIN_WT" log origin/main -n 200 --no-merges \
                 --format='%H%x09%ct%x09%s' 2>/dev/null)

    echo "latency: backfill added $added car(s) and $cig CI-green event(s) from $src" >&2
}

# --- dispatch --------------------------------------------------------------
verb="${1:-report}"
[[ $# -gt 0 ]] && shift
case "$verb" in
    span) cmd_span "$@" ;;
    enq) cmd_enq "$@" ;;
    car) cmd_car "$@" ;;
    ci) cmd_ci "$@" ;;
    backfill) cmd_backfill "$@" ;;
    summary) cmd_summary "$@" ;;
    report) cmd_backfill; cmd_summary "$@" ;;
    -h|--help|help) sed -n '2,48p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' ;;
    *) die "unknown command '$verb' (try: enq, car, ci, span, backfill, summary, report)" ;;
esac
