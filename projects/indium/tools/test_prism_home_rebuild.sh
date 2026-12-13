#!/bin/bash
# Prove that rebuilding `make prism-image` never touches PRISM_STORAGE, the
# qcow2 disk prism's persistent /home lives on. The guarantee
# is the Makefile's: `$(PRISM_BOOT)` (prism-image's one prerequisite) lists
# only `kernel $(INDIUM_TAR) FORCE`, never $(PRISM_STORAGE), and the
# pattern rule that creates $(PRISM_STORAGE) has no prerequisites of its
# own, so make only runs it when the file is missing. This script is the
# automated form of that hand check: build the disk once, force a real
# rebuild of prism-image (FORCE already makes every `prism-image` rebuild;
# touching a source file also makes the userspace link underneath it real,
# not a no-op), and assert the disk's bytes and mtime did not move.
#
# Usage: tools/test_prism_home_rebuild.sh
#        COMPILER=C  the compiler both builds use (default: the Makefile's,
#                    ritz1 when it is built). Name the compiler the
#                    tree's objects were built with: test_prism_boot.sh passes
#                    its OS layer's, so the first build relinks rather than
#                    recompiling the kernel and every package cold.
#        SKIP_BUILD=1  the OS layer and its compiler are already built (the
#                    gate's boot steps): keep that compiler. `make`'s
#                    `compiler` step would bring ritz1 up to date, and
#                    outside the toolchain job's seed it rebuilds it, so
#                    every object the OS build cached misses.
# Exit: 0 = unchanged; 1 = the rebuild touched the disk; 3 = a required
#       tool is missing or the build itself failed (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-img >/dev/null || setup_error "qemu-img not found"
command -v sha256sum >/dev/null || setup_error "sha256sum not found"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
STORAGE="$WORK/prism-home-rebuild.qcow2"

# A source file in prism-image's dependency chain (projects/prism, which
# Indium's userspace build links into the image), touched below so the
# second build recompiles something real rather than finding everything
# already current.
TOUCH_FILE="$PROJECTS_DIR/prism/src/boot.ritz"
[ -f "$TOUCH_FILE" ] || setup_error "not found: $TOUCH_FILE"

MAKE_ARGS=(-C "$INDIUM_DIR" PRISM_STORAGE="$STORAGE")
[ -n "${COMPILER:-}" ] && MAKE_ARGS+=(COMPILER="$COMPILER")
[ "${SKIP_BUILD:-0}" = 1 ] && MAKE_ARGS+=(RITZ1_MAKE=true)

# Each phase's seconds, for the TIME line.
began=$SECONDS
make "${MAKE_ARGS[@]}" prism-image >/dev/null \
    || setup_error "the first prism-image build failed"
first_build=$((SECONDS - began))
began=$SECONDS
make "${MAKE_ARGS[@]}" "$STORAGE" >/dev/null \
    || setup_error "could not create the scratch PRISM_STORAGE"
scratch_disk=$((SECONDS - began))
[ -f "$STORAGE" ] || setup_error "PRISM_STORAGE was not created at $STORAGE"

sum_before="$(sha256sum "$STORAGE" | awk '{print $1}')"
mtime_before="$(stat -c %Y "$STORAGE")"

# mtime has one-second resolution on most filesystems; without this, a
# rebuild fast enough to land in the same second would pass by accident.
sleep 1
touch "$TOUCH_FILE"

began=$SECONDS
make "${MAKE_ARGS[@]}" prism-image >/dev/null \
    || setup_error "the second prism-image build failed"
echo "TIME first build ${first_build}s, scratch disk ${scratch_disk}s, rebuild $((SECONDS - began))s"

sum_after="$(sha256sum "$STORAGE" | awk '{print $1}')"
mtime_after="$(stat -c %Y "$STORAGE")"

rc=0
if [ "$sum_before" != "$sum_after" ]; then
    echo "FAIL: rebuilding prism-image changed PRISM_STORAGE's bytes (AGAST #6083)" >&2
    rc=1
fi
if [ "$mtime_before" != "$mtime_after" ]; then
    echo "FAIL: rebuilding prism-image touched PRISM_STORAGE's mtime ($mtime_before -> $mtime_after, AGAST #6083)" >&2
    rc=1
fi
[ "$rc" -eq 0 ] && echo "PASS: rebuilding prism-image left PRISM_STORAGE's bytes and mtime unchanged (AGAST #6083)"
exit "$rc"
