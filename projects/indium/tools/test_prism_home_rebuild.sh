#!/bin/bash
# Prove that rebuilding `make prism-image` never touches PRISM_STORAGE, the
# qcow2 disk prism's persistent /home lives on. The guarantee
# is the Makefile's: `$(PRISM_BOOT)` (prism-image's one prerequisite) lists
# only `kernel $(SYSTEM_POOL) $(BOOT_TAR) FORCE`, never $(PRISM_STORAGE), and the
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
#                    every object the OS build cached misses. The
#                    first build must then reuse every object: it stops at
#                    rz's first rebuild line and names the moved inputs
#                    (tools/rebuild_cause.py) rather than run on cold. It
#                    names them against the manifests as the OS build left
#                    them, copied before the build: rz's line can reach the
#                    log after the rebuild has rewritten them.
# Exit: 0 = unchanged; 1 = the rebuild touched the disk, or (SKIP_BUILD=1)
#       the first build began rebuilding; 3 = a required tool is missing or
#       the build itself failed (a SETUP ERROR).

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

KERNEL_ELF="$PROJECTS_DIR/harland/build/debug/harland.elf"
RECORDS="$WORK/records"

# Copy every freestanding binary's manifest under PROJECTS_DIR to RECORDS,
# at the same relative path, as the OS build left them.
keep_records() {
    local manifest
    while IFS= read -r -d '' manifest; do
        mkdir -p "$RECORDS/$(dirname "${manifest#"$PROJECTS_DIR"/}")"
        cp "$manifest" "$RECORDS/${manifest#"$PROJECTS_DIR"/}"
    done < <(find "$PROJECTS_DIR" -path '*/build/debug/*.elf.manifest.json' -print0)
}

# Print the inputs of `binary` that moved since it was built, read from its
# record in RECORDS. rebuild_cause exits 1 when it named some (the expected
# case here) and 0 when none moved; anything else is its own failure, said
# so rather than hidden.
name_moved_inputs() {
    local rc=0 record="$RECORDS/${1#"$PROJECTS_DIR"/}.manifest.json"
    python3 "$SCRIPT_DIR/rebuild_cause.py" "$1" --manifest "$record" || rc=$?
    case $rc in
        0) echo "  (none of its recorded inputs moved)" ;;
        1) ;;
        *) echo "  rebuild_cause.py failed on $1 (exit $rc)" ;;
    esac
}

# Stop the build of process group `pgid` at its rebuild line `hammer` and
# fail, naming the inputs of the cached kernel (and of the target the line
# names, when that is another binary) that moved since the OS build.
fail_cold_build() {
    local pgid=$1 hammer=$2 name manifest
    kill -TERM -- "-$pgid" 2>/dev/null
    wait "$pgid" 2>/dev/null
    {
        echo "FAIL: the first prism-image build is rebuilding, not reusing the OS build's objects (a cold rebuild runs past the step's cap):"
        echo "$hammer"
        echo "  the inputs of the OS build's kernel that moved since it was built:"
        name_moved_inputs "$KERNEL_ELF"
        name="$(printf '%s\n' "$hammer" | sed -n 's/.*🔨 \([^ ]*\) <-.*/\1/p')"
        if [ -n "$name" ] && [ "$name" != harland ]; then
            manifest="$(find "$RECORDS" -path "*/build/debug/$name.elf.manifest.json" -print -quit)"
            if [ -n "$manifest" ]; then
                echo "  the inputs of $name that moved:"
                manifest="${manifest#"$RECORDS"/}"
                name_moved_inputs "$PROJECTS_DIR/${manifest%.manifest.json}"
            fi
        fi
    } >&2
    exit 1
}

# The first build. Under SKIP_BUILD=1 the OS build left every object of the
# image current, so this only relinks and packs; rz's first `🔨` line starts
# a cold rebuild of the kernel and every package. The build runs in its own
# process group (job control), so stopping it stops rz's compiles too.
first_prism_image() {
    local log="$WORK/first-build.log" pgid hammer
    if [ "${SKIP_BUILD:-0}" != 1 ]; then
        make "${MAKE_ARGS[@]}" prism-image >/dev/null \
            || setup_error "the first prism-image build failed"
        return
    fi
    keep_records
    set -m
    make "${MAKE_ARGS[@]}" prism-image >"$log" 2>&1 &
    pgid=$!
    set +m
    while kill -0 "$pgid" 2>/dev/null; do
        hammer="$(grep -m1 '🔨' "$log")"
        [ -n "$hammer" ] && fail_cold_build "$pgid" "$hammer"
        sleep 0.2
    done
    if ! wait "$pgid"; then
        tail -n 20 "$log" >&2
        setup_error "the first prism-image build failed"
    fi
    hammer="$(grep -m1 '🔨' "$log")"
    [ -n "$hammer" ] && fail_cold_build "$pgid" "$hammer"
}

# Each phase's seconds, for the TIME line.
began=$SECONDS
first_prism_image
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
