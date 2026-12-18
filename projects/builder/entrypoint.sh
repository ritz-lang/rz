#!/bin/bash
# Build and test one package with the image's ritz1.
#
#   docker run --rm --network=none --security-opt seccomp=unconfined \
#     -v "$PWD/projects/sage:/src/projects/sage:ro" \
#     -v "$PWD/out:/out" \
#     rz-builder:<tag> /src/projects/sage
#
#   docker run --rm --network=none --security-opt seccomp=unconfined \
#     -v "$PWD/out:/out" \
#     rz-builder:<tag> --build-only projects/harland
#
# The package is an in-tree path under the workspace (projects/sage,
# bench/regressions/...), or an absolute path of a mounted directory. A mounted package is copied into
# a private workspace; its path dependencies and ritzlib resolve against the
# image's sources. The mount is only read. Binaries, object files, the two
# logs and summary.json go to /out (or $RZ_OUT). Exit 0 only when the build
# succeeded and every test passed. --build-only skips tests (harland's
# kernel: the image has no QEMU).
#
# The compiler is the image's ritz1, named by $RITZ1 and by
# `./rz0 build|test --compiler ritz1`. The default compiler is
# never used. The two must be the same file.
#
# The workspace is the image's /rz, or $RZ_ROOT: a whole checkout mounted
# read-only (main.yml's builder-matrix), whose sources then
# replace the image's. The compiler stays the image's: a checkout's own
# ritz1/build is never used, and the image's ritz1 is linked where
# the pipeline looks for it.
#
# The CAS (compiled modules: the package's, ritzlib's, ritzunit's) is private
# to the run unless $RZ_BUILDER_CACHE names a writable directory, mounted
# for the purpose. The store is then $RZ_BUILDER_CACHE/<cache key>, so a
# run on the same compiler reuses the objects of the last; any other
# `ritz1-*` store there (an older compiler) is deleted unless a concurrent
# run is in it, and after the run the store is trimmed to
# $RZ_BUILDER_CACHE_MAX_BYTES (default 1536MiB). A CAS key already covers
# the compiler, clang, the flags and every source in a module's import
# closure, so a stale object is never reused. Concurrent runs on one store
# are safe (cas.py: atomic renames, a per-key lock). A $RZ_BUILDER_CACHE the
# run can't write warns and runs uncached: a missing cache never fails a
# package.
#
#   rz-builder --cache-key
#
# prints the key and exits: ritz1-<first 16 of ritz1's sha256,
# the image's dev.ritz.ritz1.sha256 label>-clang-<version>.
#
#   docker run --rm --network=none --security-opt seccomp=unconfined \
#     -e RZ_ROOT=/ws -v "$PWD:/ws:ro" -v "$PWD/out:/out" \
#     rz-builder:<tag> os --tree "$(python3 projects/indium/tools/os_build.py tree .)"
#
# builds the OS layer of the mounted checkout: its
# projects/indium/tools/build_os.sh, with the image's ritz1 and nothing else,
# into /out/ritz1/debug/ and its MANIFEST, which names the image's ritz1 by
# sha256 and the tree by --tree (the image has no git). That is the host's
# out/ritz1/debug/: a host boot consumes it as if the host had built it. The
# checkout is copied into the private workspace (build products, .git and
# out/ left behind) and never written. The CAS is as above; the build's log
# is /out/os-build.log.
set -euo pipefail

RZ_ROOT=${RZ_ROOT:-/rz}
OUT=${RZ_OUT:-/out}
BUILD_ONLY=0
CACHE_KEY_ONLY=0
MODE=package
TREE=
if [[ ${1:-} == os ]]; then
    MODE=os
    shift
fi

usage() {
    sed -n '2,/^set -euo/p' "$0" | sed 's/^# \{0,1\}//; $d'
    exit 2
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --build-only) BUILD_ONLY=1; shift ;;
        --tree) [[ $MODE == os && $# -ge 2 ]] || usage; TREE=$2; shift 2 ;;
        --cache-key) CACHE_KEY_ONLY=1; shift ;;
        -h|--help) usage ;;
        --) shift; break ;;
        -*) echo "rz-builder: unknown option $1" >&2; usage ;;
        *) break ;;
    esac
done
if [[ $MODE == os ]]; then
    [[ $# -eq 0 && $BUILD_ONLY -eq 0 && $CACHE_KEY_ONLY -eq 0 ]] || usage
    # The tree key a boot checks the MANIFEST against: a git object name,
    # and the digest of an uncommitted change when there is one.
    if [[ ! $TREE =~ ^[0-9a-f]{40}([0-9a-f]{24})?(-dirty-[0-9a-f]{16})?$ ]]; then
        echo "rz-builder: os needs --tree <the checkout's os_build.py tree key>, got '$TREE'" >&2
        exit 2
    fi
else
    [[ $# -eq $((1 - CACHE_KEY_ONLY)) ]] || usage
fi
PKG_ARG=${1:-}

# summary.py sits beside this script in the repo and under /usr/local/lib
# in the image.
SCRIPT=$(readlink -f "$0")
if [[ -f $(dirname "$SCRIPT")/summary.py ]]; then
    SUMMARY=$(dirname "$SCRIPT")/summary.py
elif [[ -f /usr/local/lib/rz-builder/summary.py ]]; then
    SUMMARY=/usr/local/lib/rz-builder/summary.py
else
    echo "rz-builder: summary.py not found next to $SCRIPT" >&2
    exit 2
fi

SELFHOSTED=projects/ritz/ritz1/build/ritz1
IMAGE_RITZ1=/rz/$SELFHOSTED
if [[ -z ${RITZ1:-} ]]; then
    if [[ $RZ_ROOT != /rz && -x $IMAGE_RITZ1 ]]; then
        RITZ1=$IMAGE_RITZ1
    else
        RITZ1=$RZ_ROOT/$SELFHOSTED
    fi
fi
[[ -x $RITZ1 ]] || { echo "rz-builder: ritz1 is not executable at $RITZ1" >&2; exit 2; }

cache_key() {
    local sha clang_version
    sha=$(sha256sum "$RITZ1" | cut -c1-16)
    clang_version=$(clang --version 2>/dev/null \
        | sed -n '1s/.*clang version \([0-9][0-9.]*\).*/\1/p')
    if [[ -z $clang_version ]]; then
        echo "rz-builder: no clang version from \`clang --version\`" >&2
        return 2
    fi
    printf 'ritz1-%s-clang-%s\n' "$sha" "$clang_version"
}
if [[ $CACHE_KEY_ONLY -eq 1 ]]; then
    cache_key
    exit
fi
[[ -d $RZ_ROOT/projects/ritz ]] || { echo "rz-builder: $RZ_ROOT is not a builder workspace" >&2; exit 2; }
# The image's rllvm, razm and rld (RITZ_RLLVM, RITZ_RAZM, RITZ_RLD) are built from the
# image's sources, and its packed ritzlib's harland-user archive was keyed by
# them (pack_tree.py). A mounted checkout brings its own sources, so it
# builds its own producers from them.
if [[ $RZ_ROOT != /rz ]]; then
    unset RITZ_RLLVM RITZ_RAZM RITZ_RLD
fi

if [[ $MODE == os ]]; then
    [[ -f $RZ_ROOT/projects/indium/tools/build_os.sh ]] \
        || { echo "rz-builder: $RZ_ROOT has no projects/indium/tools/build_os.sh to build" >&2; exit 2; }
elif [[ $PKG_ARG == /* ]]; then
    SRC=$PKG_ARG
else
    # An in-tree path names its own place in the workspace, under projects/
    # or not (bench/regressions/...). -s: lexical; refuse one that leaves.
    IN_TREE=$(realpath -ms --relative-to=/ "/$PKG_ARG")
    if [[ $IN_TREE == .. || $IN_TREE == ../* || $IN_TREE == . ]]; then
        echo "rz-builder: $PKG_ARG is outside the workspace" >&2
        exit 2
    fi
    SRC=$RZ_ROOT/$IN_TREE
fi
# Where the package sits in the workspace. A path that contains a projects/
# component keeps it (projects/sage, projects/ritz/ritzlib/tests), so path
# dependencies land on the image's copies. Anything else is projects/<name>.
rel_of() {
    local src=$1
    local -a parts=()
    local IFS=/
    read -ra parts <<< "${src#/}"
    local i j rel
    for ((i = 0; i < ${#parts[@]}; i++)); do
        if [[ ${parts[i]} == projects ]]; then
            rel=projects
            for ((j = i + 1; j < ${#parts[@]}; j++)); do
                rel=$rel/${parts[j]}
            done
            printf '%s\n' "$rel"
            return 0
        fi
    done
    printf 'projects/%s\n' "$(basename "$src")"
}
if [[ $MODE == package ]]; then
    [[ -f $SRC/ritz.toml ]] || { echo "rz-builder: no ritz.toml in $SRC" >&2; exit 2; }
    if [[ -n ${IN_TREE:-} ]]; then
        REL=$IN_TREE
    else
        REL=$(rel_of "$SRC")
    fi
fi

if ! mkdir -p "$OUT" || ! touch "$OUT/.write-test"; then
    echo "rz-builder: $OUT is not writable" >&2
    exit 2
fi
rm -f "$OUT/.write-test"
OS_COMPILER=ritz1
OS_PROFILE=debug
if [[ $MODE == os ]]; then
    rm -rf "${OUT:?}/$OS_COMPILER/$OS_PROFILE" "$OUT/os-build.log"
else
    rm -rf "${OUT:?}/bin" "$OUT/obj" "$OUT/build" "$OUT/summary.json" \
        "$OUT/build.log" "$OUT/test.log" "$OUT/cas-stats.jsonl"
fi

# One fixed path, not mktemp's: the workspace has no checkout
# or package marker, so a CAS key names the package's own modules by their
# absolute path, and a random one missed them on every run of a persistent
# store. A container has /tmp to itself; a path already taken (two runs on
# one host) falls back to a private one, which is only uncached.
WS=${TMPDIR:-/tmp}/rz-builder-ws
mkdir "$WS" 2>/dev/null || WS=$(mktemp -d)
cleanup() {
    if [[ -n ${WS:-} && -d $WS ]]; then
        rm -rf "$WS"
    fi
}
trap cleanup EXIT

# One entry of a source directory, placed in the workspace: a Python file is
# copied, anything else linked. Python resolves a script's symlink, so a
# linked build.py would import build_pipeline from the source tree, look for
# ritz1 there and put the runtime objects next to it, in a
# read-only mount. Ritz sources stay links: the import
# resolver names a module by its real path, and a copy beside a link would
# be two definitions of one module.
place() {
    local child=$1 dest=$2
    if [[ $child == *.py && -f $child && ! -L $child ]]; then
        cp -p "$child" "$dest"
    else
        ln -s "$child" "$dest"
    fi
}

# A symlink to a directory, replaced by a real directory of its entries
# (place), so a new file created inside it (a build/, a runtime .o) stays in
# the workspace.
explode() {
    local link=$1 target child
    [[ -L $link ]] || return 0
    target=$(readlink -f "$link")
    [[ -d $target ]] || return 0
    rm "$link"
    mkdir "$link"
    for child in "$target"/*; do
        [[ -e $child ]] || continue
        case $(basename "$child") in
            build|.ritz-cache*) continue ;;
        esac
        place "$child" "$link/$(basename "$child")"
    done
}

# Parents of the package are real directories. Siblings come from the image,
# so a mounted sage still imports the image's ritzlib and path dependencies.
# `build` is never linked: the build creates its own, in the workspace.
materialize() {
    local rel=$1 src=$2
    local -a parts=()
    local IFS=/
    read -ra parts <<< "$rel"
    local dest_parent=$WS image_parent=$RZ_ROOT
    local i part next image_here child name
    for ((i = 0; i < ${#parts[@]} - 1; i++)); do
        part=${parts[i]}
        next=${parts[i + 1]}
        mkdir -p "$dest_parent/$part"
        image_here=$image_parent/$part
        if [[ -d $image_here && ! -L $dest_parent/$part ]]; then
            for child in "$image_here"/*; do
                [[ -e $child ]] || continue
                name=$(basename "$child")
                [[ $name == "$next" ]] && continue
                case $name in
                    build|.ritz-cache*) continue ;;
                esac
                if [[ ! -e $dest_parent/$part/$name ]]; then
                    place "$child" "$dest_parent/$part/$name"
                fi
            done
        fi
        dest_parent=$dest_parent/$part
        image_parent=$image_here
    done
    local dest=$WS/$rel
    rm -rf "$dest"
    mkdir -p "$dest"
    # Top-level build/ and .git stay behind. The source is only read.
    tar -C "$src" --exclude=./build --exclude=./.git --exclude=./.ritz-cache \
        -cf - . | tar -C "$dest" -xf -
}

if [[ $MODE == os ]]; then
    # The whole checkout, copied: the OS build writes a build/ into every
    # package it stages. Ritz sources are copies too, never links back, so
    # each module has one real path. ritz1's Makefile stays behind: the
    # compiler is the image's, and `./rz` rebuilds ritz1 from its sources
    # wherever that Makefile is (the image has no make to run it).
    tar -C "$RZ_ROOT" --exclude=./.git --exclude=./out --exclude=build \
        --exclude='.ritz-cache*' --exclude=__pycache__ \
        --exclude=./projects/ritz/ritz1/Makefile -cf - . | tar -C "$WS" -xf -
else
    # rz0's WORKSPACE_ROOT is the script's own directory after symlinks, so the
    # script is a real file in the workspace, not a link back to the image.
    cp -aL "$RZ_ROOT/rz0" "$WS/rz0"
    chmod +x "$WS/rz0"
    ln -s "$RZ_ROOT/rz.toml" "$WS/rz.toml"
    if [[ -d $RZ_ROOT/known-failures ]]; then
        ln -s "$RZ_ROOT/known-failures" "$WS/known-failures"
    fi

    materialize "$REL" "$SRC"
    # A package outside projects/ (bench/...) has no projects/ of its own:
    # materialize only fills its own parents. Link the workspace's, then make it
    # a real directory like the rest.
    if [[ ! -e $WS/projects ]]; then
        ln -s "$RZ_ROOT/projects" "$WS/projects"
    fi
    explode "$WS/projects"
    explode "$WS/projects/ritz"
    explode "$WS/projects/ritz/runtime"
fi

# A mounted workspace's compiler is the image's (header): link it where the
# pipeline looks, unless the workspace's own path already is $RITZ1.
if [[ $(readlink -f "$WS/$SELFHOSTED") != $(readlink -f "$RITZ1") ]]; then
    explode "$WS/projects/ritz/ritz1"
    mkdir -p "$WS/projects/ritz/ritz1/build"
    ln -sfn "$RITZ1" "$WS/$SELFHOSTED"
fi

# The binary --compiler ritz1 will execute, by the pipeline's
# own path, must be the file $RITZ1 names.
chosen=$(cd "$WS" && python3 -c '
import sys
from pathlib import Path
sys.path.insert(0, "projects/ritz")
import build_pipeline
print(Path(build_pipeline.RITZ1_SELFHOSTED_BIN).resolve())
')
if [[ $(readlink -f "$RITZ1") != $(readlink -f "$chosen") ]]; then
    echo "rz-builder: RITZ1=$RITZ1 is not the ritz1 this workspace runs ($chosen)" >&2
    exit 2
fi
export RITZ1

# Runs on one host share a mounted cache (room and train gates),
# each in the store of its own compiler. A run holds <store>.lock shared for
# its whole life (the fd is inherited by ./rz0 and everything it starts), and
# a store is pruned only under that lock taken exclusively without waiting:
# never while another run is in it.
hold_store() {  # <store>
    local lock=$1.lock
    while :; do
        exec {STORE_LOCK_FD}>>"$lock"
        flock -s "$STORE_LOCK_FD"
        # A pruner unlinks the lock it held. One opened before that guards
        # nothing: open the path again.
        [[ /proc/self/fd/$STORE_LOCK_FD -ef $lock ]] && return 0
        exec {STORE_LOCK_FD}>&-
    done
}

# Every other compiler's store (and a lock left without its store), unless a
# run holds it. A failed removal warns: a stale store never fails a package.
prune_stores() {  # <cache root> <own key>
    local root=$1 own=$2 entry old fd
    for entry in "$root"/ritz1-*; do
        old=${entry%.lock}
        [[ $old != "$root/$own" && -e $entry ]] || continue
        # A store and its lock are one entry: handled at the store.
        [[ $entry == "$old" || ! -e $old ]] || continue
        exec {fd}>>"$old.lock"
        if flock -n -x "$fd"; then
            if [[ -e $old ]]; then
                echo "rz-builder: removing $old, the store of another compiler"
            fi
            rm -rf "$old" && rm -f "$old.lock" \
                || echo "rz-builder: could not remove $old; it stays" >&2
        else
            echo "rz-builder: keeping $old, the store of a run still in it"
        fi
        exec {fd}>&-
    done
}

CACHE_ROOT=${RZ_BUILDER_CACHE:-}
if [[ -n $CACHE_ROOT ]]; then
    if [[ $CACHE_ROOT != /* || ! -d $CACHE_ROOT || ! -w $CACHE_ROOT ]]; then
        echo "rz-builder: RZ_BUILDER_CACHE=$CACHE_ROOT is not a writable absolute directory;" \
            "running uncached" >&2
        CACHE_ROOT=
    fi
fi
if [[ -n $CACHE_ROOT ]]; then
    key=$(cache_key)
    hold_store "$CACHE_ROOT/$key"
    prune_stores "$CACHE_ROOT" "$key"
    export RITZ_CACHE_DIR=$CACHE_ROOT/$key
    echo "rz-builder: CAS $RITZ_CACHE_DIR ($(find "$RITZ_CACHE_DIR" -name '*.o' 2>/dev/null | wc -l) objects)"
else
    export RITZ_CACHE_DIR=$WS/cas
fi
mkdir -p "$RITZ_CACHE_DIR"
# What the store saved, for summary.json's `cas`; the marker's mtime is the
# run's start, which tells this run's objects from the store's others.
export RITZ_CAS_STATS_LOG=$WS/cas-stats.jsonl
touch "$WS/run-start"
export RITZ_BUILD_CACHE_DIR=$WS/bcache
export PYTHONUNBUFFERED=1

# rz0 reads RZ_ROOT as *its* workspace root (the parity harness points it
# at a fixture copy). For the builder, RZ_ROOT names the mounted
# checkout, whose sources were just materialized into $WS and must never be
# built in place (the mount is read-only). The child runs from $WS, which its
# script directory already makes the workspace root, so clear it.
unset RZ_ROOT

cd "$WS"
set +e
if [[ $MODE == os ]]; then
    # rz0 for every `./rz` command: rz would first have to be built, and the
    # parity harness holds the two to the same output.
    RZ_IMPL=rz0 OS_TREE=$TREE PROFILE=$OS_PROFILE \
        bash projects/indium/tools/build_os.sh "$OS_COMPILER" 2>&1 | tee "$OUT/os-build.log"
    verdict=${PIPESTATUS[0]}
    if [[ $verdict -eq 0 ]]; then
        mkdir -p "$OUT/$OS_COMPILER" \
            && cp -a "out/$OS_COMPILER/$OS_PROFILE" "$OUT/$OS_COMPILER/$OS_PROFILE" \
            || verdict=1
    fi
else
    ./rz0 build "$REL" --compiler ritz1 2>&1 | tee "$OUT/build.log"
    build_rc=${PIPESTATUS[0]}
    test_rc=0
    if [[ $BUILD_ONLY -eq 0 && $build_rc -eq 0 ]]; then
        ./rz0 test "$REL" --compiler ritz1 2>&1 | tee "$OUT/test.log"
        test_rc=${PIPESTATUS[0]}
    else
        : > "$OUT/test.log"
    fi

    python3 "$SUMMARY" finish \
        --out "$OUT" \
        --build-log "$OUT/build.log" \
        --build-rc "$build_rc" \
        --test-log "$OUT/test.log" \
        --test-rc "$test_rc" \
        --build-only "$BUILD_ONLY" \
        --package-build "$WS/$REL/build" \
        --cas "$RITZ_CACHE_DIR" \
        --since "$WS/run-start" \
        --cas-stats "$RITZ_CAS_STATS_LOG" \
        --source "$PKG_ARG" \
        --manifest "$WS/$REL/ritz.toml" \
        --ritz1 "$RITZ1"
    verdict=$?
    cp "$RITZ_CAS_STATS_LOG" "$OUT/cas-stats.jsonl" 2>/dev/null || true
fi
if [[ -n $CACHE_ROOT ]]; then
    python3 "$WS/projects/ritz/cas.py" gc --max-bytes "${RZ_BUILDER_CACHE_MAX_BYTES:-1536MiB}" \
        | tail -1 || echo "rz-builder: trimming $RITZ_CACHE_DIR failed; the verdict stands" >&2
fi
set -e

# /out is a host mount. Files created as root stay root-owned, and the host
# user then cannot remove them (test.sh's cleanup would fail the run). Hand
# the tree back to whoever owns the mount.
if [[ $(id -u) -eq 0 ]]; then
    out_uid=$(stat -c %u "$OUT")
    out_gid=$(stat -c %g "$OUT")
    if [[ $out_uid -ne 0 ]]; then
        chown -R "$out_uid:$out_gid" "$OUT" || true
    fi
    # The same for a mounted cache, which the host saves and restores.
    if [[ -n $CACHE_ROOT && $(stat -c %u "$CACHE_ROOT") -ne 0 ]]; then
        chown -R "$(stat -c %u:%g "$CACHE_ROOT")" "$CACHE_ROOT" || true
    fi
fi
exit "$verdict"
