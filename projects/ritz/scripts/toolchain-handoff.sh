#!/usr/bin/env bash
# Hand the toolchain job's compiler build to the jobs that need it.
#
#   toolchain-handoff.sh pack    after "Build ritz1_bootstrap + ritz1"
#   toolchain-handoff.sh seed    first step of a job that `needs: toolchain`
#
# main.yml builds ritz1_bootstrap and ritz1 once, in the `toolchain` job, and
# runs the suites that need them as parallel jobs on other runners (or, under
# tools/ci_local.py --parallel, in other checkouts).  `pack` writes this
# checkout's projects/ritz/ritz1/build as a toolchain-<key> artifact
# (tools/toolchain_tarball.py, the format a published toolchain uses);
# `seed` installs it with fresh mtimes (tools/toolchain_gate.py seed), so the
# job's `make ritz1-bootstrap` is a no-op instead of a second bootstrap.
# The native rz goes with them (rz-<key>.tar: projects/rz/build, the
# binaries `./rz` builds with ritz0 and the key it stamps them with, and
# the projects/ritz/runtime shim objects that build lowered), so a job's
# first `./rz` runs it instead of building rz and rz.harland.
#
# The hand-off directory is $RZ_TOOLCHAIN_HANDOFF, else
# $RUNNER_TEMP/rz-toolchain-handoff (CI, where actions/upload-artifact and
# download-artifact carry it between runners).  Its unpack cache is private
# to it: a gate-built artifact never lands in the host's shared
# ~/.cache/rz-toolchain, where a later gate's plan would take it for a
# published one.
set -euo pipefail

usage() {
    echo "usage: $0 {pack|seed}" >&2
    exit 2
}

[[ $# -eq 1 ]] || usage
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
if [[ -n "${RZ_TOOLCHAIN_HANDOFF:-}" ]]; then
    DIR="$RZ_TOOLCHAIN_HANDOFF"
elif [[ -n "${RUNNER_TEMP:-}" ]]; then
    DIR="$RUNNER_TEMP/rz-toolchain-handoff"
else
    echo "error: set RZ_TOOLCHAIN_HANDOFF (or RUNNER_TEMP) to the hand-off directory" >&2
    exit 2
fi
BUILD=projects/ritz/ritz1/build
NATIVE=projects/rz/build
RUNTIME=projects/ritz/runtime

case "$1" in
pack)
    for compiler in ritz1_bootstrap ritz1; do
        if [[ ! -x "$BUILD/$compiler" ]]; then
            echo "error: no $BUILD/$compiler to hand off; build it first" >&2
            exit 1
        fi
    done
    if [[ ! -x "$NATIVE/debug/rz" || ! -f "$NATIVE/.native-key" ]]; then
        echo "error: no $NATIVE/debug/rz to hand off; build it first (./rz --version)" >&2
        exit 1
    fi
    KEY="$(python3 projects/ritz/tools/builder_src_key.py --toolchain HEAD)"
    mkdir -p "$DIR"
    stage="$(mktemp -d "$DIR/.stage.XXXXXX")"
    trap 'rm -rf "$stage"' EXIT
    mkdir -p "$stage/rz/projects/ritz/ritz1" "$stage/toolchain"
    # Hard links where the hand-off directory shares this checkout's
    # filesystem; a copy where it does not, over nothing: a refused `cp -al`
    # has already made the directories, and the copy would land inside them.
    cp -al "$BUILD" "$stage/rz/$BUILD" 2>/dev/null || {
        rm -rf "${stage:?}/rz/$BUILD"
        cp -a "$BUILD" "$stage/rz/$BUILD"
    }
    python3 projects/ritz/tools/toolchain_tarball.py pack \
        --rz "$stage/rz" --toolchain "$stage/toolchain" --key "$KEY" --out "$DIR" >/dev/null
    # With it, the runtime shim objects it lowered and their records: a
    # seeded rz.harland is current, so no seeded `./rz` lowers them again.
    shopt -s nullglob
    shims=("$RUNTIME"/*.o "$RUNTIME"/*.o.source "$RUNTIME"/*.o.producer)
    tar -cf "$DIR/rz-$KEY.tar" "$NATIVE" "${shims[@]}"
    echo "=== Handed off toolchain-$KEY to $DIR ==="
    ;;
seed)
    shopt -s nullglob
    descriptors=("$DIR"/toolchain-*.json)
    if [[ ${#descriptors[@]} -ne 1 ]]; then
        echo "error: expected one toolchain-<key>.json in $DIR, found ${#descriptors[@]};" \
             "did the toolchain job run?" >&2
        exit 1
    fi
    KEY="$(basename "${descriptors[0]}" .json)"
    KEY="${KEY#toolchain-}"
    python3 projects/ritz/tools/toolchain_gate.py seed HEAD --key "$KEY" \
        --publish-dir "$DIR" --cache "$DIR/.cache" --checkout "$ROOT" >/dev/null
    if [[ ! -x "$BUILD/ritz1" ]]; then
        echo "error: toolchain-$KEY in $DIR installed no $BUILD/ritz1" >&2
        exit 1
    fi
    if [[ ! -f "$DIR/rz-$KEY.tar" ]]; then
        echo "error: no rz-$KEY.tar in $DIR; did the toolchain job build the native rz?" >&2
        exit 1
    fi
    tar -xf "$DIR/rz-$KEY.tar"
    echo "=== Seeded the toolchain job's build (toolchain-$KEY) from $DIR ==="
    ;;
*)
    usage
    ;;
esac
