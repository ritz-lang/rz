#!/bin/bash
# Bench-only (AGAST #7563, not committed): `terraform init` on a plain and on a
# sealed home, with /sys/storage/crypt read around every step. Room
# ritz-task-7559's terraform bench (its inputs, guest `run` script and
# linuxinit patch), plus a `reinit` step and the sealed stage.
#
#   tf_bench.sh compare [REF] [ROUNDS]
#                       THE before/after run, in one command, for a quiet slot:
#                       builds REF (default origin/main) unless its image is
#                       there, checks REF has car A and car B2, then ROUNDS
#                       (default 2) rounds of four boots, before and after,
#                       plain and sealed, the order mirrored every round, into
#                       runs/<UTC time>/, and the report. The before is
#                       BEFORE (default a6ffc982a43f, the step 2 commit),
#                       whose image is kept in img-a6ffc982a43f/.
#   tf_bench.sh build [REF]    build REF's release OS image, with linuxinit
#                       patched, into img-<sha12>/. Checks out REF detached in
#                       the room's worktree and goes back to the branch after.
#                       The tree must be clean and stay unedited meanwhile.
#   tf_bench.sh report [DIR]   the report of DIR (default the latest run).
#
# Environment: BUILD_JOBS (default 8, at nice 19), BENCH_MEM (default 8G),
# FORCE=1 to boot although the host's load is above LOAD_LIMIT (default 4).
set -u
R=$HOME/tmp/rz-room-7563/r7563-tf
WT=/home/aaron/dev/ritz-lang/rz-task-7563
UPSTREAM_PATCH=$R/bench_patch_7559.py
BEFORE=${BEFORE:-a6ffc982a43f}
CAR_A=4f51458b53c2
LOAD_LIMIT=${LOAD_LIMIT:-4}

load1() { cut -d' ' -f1 /proc/loadavg; }

# build REF: prints the image dir on its last line.
build() {
    ref=$1
    cd "$WT" || return 1
    git fetch -q origin || return 1
    sha=$(git rev-parse --short=12 "$ref^{commit}") || return 1
    img=$R/img-$sha
    if [ -f "$img/SHA" ]; then echo "image $img already built"; echo "$img"; return 0; fi
    [ -z "$(git status --porcelain)" ] || { echo "tree not clean"; return 1; }
    back=$(git symbolic-ref -q --short HEAD || git rev-parse HEAD)
    git checkout -q --detach "$sha" || return 1
    python3 -I "$R/patch.py" projects/lx/src/linuxinit.ritz "$UPSTREAM_PATCH"; rc=$?
    started=$SECONDS
    if [ $rc -eq 0 ]; then
        # A shared host: nice 19 and at most BUILD_JOBS jobs, module slots included.
        jobs=${BUILD_JOBS:-8}
        RZ_GATE_JOBS=$jobs MAKEFLAGS=-j$jobs PROFILE=release nice -n 19 \
            bash projects/indium/tools/build_os.sh ritz1 > "$R/build-$sha.log" 2>&1; rc=$?
    fi
    if [ $rc -eq 0 ]; then
        rm -rf "$img.tmp"; cp -a out/ritz1/release "$img.tmp" && echo "$sha" > "$img.tmp/SHA" \
            && mv "$img.tmp" "$img" || rc=1
    fi
    git checkout -q -- projects/lx/src/linuxinit.ritz
    git checkout -q "$back"
    [ -z "$(git status --porcelain)" ] || echo "WARNING: tree dirty after the build"
    echo "build rc=$rc secs=$((SECONDS - started)) sha=$sha"
    [ $rc -eq 0 ] || { grep -a -i error "$R/build-$sha.log" | head -8; return 1; }
    echo "$img"
}

# boot IMG STAGE OUT: one boot of IMG's image, its logs into OUT.
boot() {
    img=$1 stage=$2 out=$3
    mkdir -p "$out"
    cat "$img/SHA" > "$out/sha"
    uptime > "$out/load.txt"
    started=$SECONDS
    BENCH_IMG=$img BENCH_STAGE=$stage SKIP_BUILD=1 OS_PROFILE=release BENCH_DIR=$R/bench STAGES=bench \
        KEEP_WORK=$out BENCH_MEM=${BENCH_MEM:-8G} bash "$R/boot.sh" vmx > "$out/run.log" 2>&1
    echo "boot rc=$? secs=$((SECONDS - started))" >> "$out/load.txt"
    uptime >> "$out/load.txt"
    tr -d '\r' < "$out/lx_linux_bench.log" > "$out/clean.log" 2>/dev/null
    echo "== $(basename "$out") $(cat "$out/sha"): $(sed -n 2p "$out/load.txt")"
    grep -a "bench-step\|bench-seal" "$out/clean.log"
}

case "${1:-}" in
build)
    build "${2:-origin/main}"
    ;;
compare)
    ref=${2:-origin/main}; rounds=${3:-2}
    before_img=$R/img-$BEFORE
    [ -f "$before_img/SHA" ] || { echo "no before image $before_img"; exit 1; }
    cd "$WT" && git fetch -q origin || exit 1
    sha=$(git rev-parse --short=12 "$ref^{commit}") || exit 1
    # Car A landed as itself; B2 may be rebased by its train, so look for its code.
    git merge-base --is-ancestor "$CAR_A" "$sha" || { echo "$sha lacks car A ($CAR_A)"; exit 1; }
    git grep -q "pub fn hold_nodes" "$sha" -- projects/goliath/src \
        || { echo "$sha lacks car B2 (no Groups.hold_nodes)"; exit 1; }
    out=$(build "$ref"); rc=$?; echo "$out" | sed '$d'
    [ $rc -eq 0 ] || exit 1
    after_img=$(echo "$out" | tail -1)
    # The boots need a quiet host: boots that start above LOAD_LIMIT are left out of the medians.
    l=$(load1)
    if awk -v l="$l" -v m="$LOAD_LIMIT" 'BEGIN { exit !(l > m) }' && [ "${FORCE:-0}" != 1 ]; then
        echo "load $l is above $LOAD_LIMIT: not booting (FORCE=1 to boot anyway)"; exit 1
    fi
    echo "qemu processes on the host before the boots: $(pgrep -c qemu-system || true)"
    runs=$R/runs/$(date -u +%Y%m%dT%H%M%SZ)
    mkdir -p "$runs"; ln -sfn "$runs" "$R/runs/latest"
    # Round 1: after plain, after sealed, before sealed, before plain; round 2 the mirror.
    order="after:bench after:bench-sealed before:bench-sealed before:bench"
    mirror="before:bench before:bench-sealed after:bench-sealed after:bench"
    for i in $(seq 1 "$rounds"); do
        list=$order; [ $((i % 2)) -eq 0 ] && list=$mirror
        for item in $list; do
            which=${item%%:*} stage=${item#*:}
            img=$after_img; [ "$which" = before ] && img=$before_img
            boot "$img" "$stage" "$runs/$which-$stage-$i"
        done
    done
    python3 -I "$R/report.py" --before "$BEFORE" "$runs"/*/ | tee "$runs/report.txt"
    ;;
report)
    python3 -I "$R/report.py" --before "$BEFORE" "${2:-$R/runs/latest}"/*/
    ;;
*)
    sed -n 2,25p "$0"; exit 2 ;;
esac
