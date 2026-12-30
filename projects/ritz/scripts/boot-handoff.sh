#!/usr/bin/env bash
# Hand build-all's build to the boot shards (main.yml's `boots` job).
#
#   boot-handoff.sh pack   DIR   build-all, after "Build the OS image"
#   boot-handoff.sh unpack DIR   a shard, before its boots
#   boot-handoff.sh check  DIR   a shard, after its boots
#
# build-all builds the workspace and the OS image (out/<compiler>/<profile>/
# with its MANIFEST) once; the shards boot it on runners of their own.  A
# boot reads more than out/: the host side of its fixtures (fakelan, the DNS
# fixture, goliath, rperf, ssh, ...) and the host's builds the guest's must
# match byte for byte.  So `pack` takes every file the build wrote, which is
# every git-ignored file outside the compile caches, into DIR/build.tar.zst.
#
# `unpack` lays it over the shard's checkout of the same commit and gives
# every file it laid down one mtime, the stamp file's: later than the
# checkout's sources and none later than another, so a build that goes by
# mtimes finds every output current.  Stamped as each file lands, a stamp
# the archive holds after the files it stamps (ritz1/build/seed.stamp after
# their .ll) would be the newer, and the shard's first `./rz` would rebuild
# ritz1.  It refuses an out/ whose MANIFEST does not name this tree.
# `check` fails when any file in out/ is newer than the stamp: no boot
# rebuilds the image (G6's rule).
set -euo pipefail

usage() {
    echo "usage: $0 {pack|unpack|check} DIR" >&2
    exit 2
}

[[ $# -eq 2 ]] || usage
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
DIR="$2"
TARBALL="$DIR/build.tar.zst"
STAMP="$DIR/unpacked.stamp"

case "$1" in
pack)
    [[ -f out/ritz1/debug/MANIFEST ]] || { echo "error: no OS image in out/; build it first" >&2; exit 1; }
    mkdir -p "$DIR"
    # The compile caches rebuild what is already built: the shards build nothing.
    git ls-files -z --others --ignored --exclude-standard \
        | grep -zvE '(^|/)(\.ritz-cache[^/]*|__pycache__|\.pytest_cache)/|^projects/harland/build/boot-logs/' \
        | tar -c -I 'zstd -T0 -3' -f "$TARBALL" --null -T -
    echo "=== Handed build-all's build to the boot shards: $(du -h "$TARBALL" | cut -f1) ==="
    ;;
unpack)
    unpacked="$DIR/unpacked.list"
    tar -x -v -I zstd -f "$TARBALL" > "$unpacked"
    touch "$STAMP"
    tr '\n' '\0' < "$unpacked" | xargs -0 touch -c -h -r "$STAMP"
    (
        # shellcheck source=SCRIPTDIR/../../harland/tools/os_out.sh
        source projects/harland/tools/os_out.sh
        os_out_require
    )
    echo "=== Unpacked build-all's build ==="
    ;;
check)
    [[ -f "$STAMP" ]] || { echo "error: no $STAMP: was the build unpacked?" >&2; exit 1; }
    rebuilt="$(find out -newer "$STAMP" -type f | head -20)"
    if [[ -n "$rebuilt" ]]; then
        echo "FAIL: a boot rebuilt the OS image build-all handed over (G6: boots only read out/):" >&2
        echo "$rebuilt" >&2
        exit 1
    fi
    echo "=== The OS image is build-all's: no boot rewrote out/ ==="
    ;;
*)
    usage
    ;;
esac
