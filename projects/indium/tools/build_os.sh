#!/usr/bin/env bash
# Build the OS layer once for one compiler, into out/<compiler>/<profile>/,
# and write its MANIFEST (AGAST #5062).
#
#   build_os.sh [COMPILER]
#
# The OS layer is the harland kernel ELF, BOOTX64.EFI, HWINV.EFI and the
# staged initramfs packages (indium, rzsh, prism, harland/system, buddhafinger,
# ritz/ritz1, ritz-lsp) in out/initramfs (/bin) and out/initramfs-test
# (/test, the fixtures init's Tier-1 suite spawns; AGAST #5092). It is built
# ONCE per compiler per gate; every boot
# step then consumes out/<compiler>/<profile>/ read-only and refuses it when
# the MANIFEST does not name this tree (os_build.py check, sourced through
# harland/tools/os_out.sh).
#
# It also builds projects/dns's host-side `fixture`, the hermetic DNS server
# the dig boot runs on the host (AGAST #5123), and projects/goliath's CLI,
# which the selfbuild boot reads the guest's /var disk image with.
#
# A build with nothing to do prints one summary line and exits 0: the MANIFEST
# already names this tree and every file hashes as it records, so nothing is
# rebuilt. Compilers never overwrite each other: each has its own out/ dir.
#
# Environment: COMPILER (default RZ_OS_COMPILER, else ritz1_bootstrap;
# overridden by the first argument; ritz0 builds only when named),
# PROFILE (default debug), OS_TREE (the source-tree key; default
# `os_build.py tree`: the git HEAD, plus a digest of any uncommitted change,
# so an edit is built rather than answered with its commit's image. The
# builder image has no git, so `rz-builder os` passes it in). Exit 0 built or
# already up to date; 1 a build failed, or the tree changed while it built;
# 3 a toolchain binary is missing (rz's EXIT_SETUP, AGAST #1845).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
OS_BUILD_PY="$SCRIPT_DIR/os_build.py"
EXIT_SETUP=3

COMPILER="${1:-${COMPILER:-${RZ_OS_COMPILER:-ritz1_bootstrap}}}"
case "$COMPILER" in
    ritz0|ritz1_bootstrap|ritz1) ;;
    *) echo "usage: $0 [ritz0|ritz1_bootstrap|ritz1] (got '$COMPILER')" >&2; exit 2 ;;
esac
PROFILE="${PROFILE:-debug}"
OUT_DIR="$ROOT_DIR/out/$COMPILER/$PROFILE"

TREE="${OS_TREE:-}"
if [ -z "${OS_TREE:-}" ]; then
    TREE="$(python3 "$OS_BUILD_PY" tree "$ROOT_DIR")" || exit 1
fi
# The compiler's binary, which the MANIFEST names by sha256. ritz0 is Python
# and has none.
case "$COMPILER" in
    ritz0) COMPILER_BIN="" ;;
    *) COMPILER_BIN="$PROJECTS_DIR/ritz/ritz1/build/$COMPILER"
       [ -f "$COMPILER_BIN" ] || COMPILER_BIN="" ;;
esac

# A build with nothing to do: one summary line, no relinks. os_build.py check
# verifies the MANIFEST names this tree and every file still hashes to its
# recorded sha256.
if python3 "$OS_BUILD_PY" check "$OUT_DIR" --tree "$TREE" --compiler "$COMPILER" 2>/dev/null; then
    n="$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1])).get("files", {})))' "$OUT_DIR/MANIFEST" 2>/dev/null)"
    echo "OS build up to date: $COMPILER (${n:-0} files)"
    exit 0
fi

# Build the kernel + loader (harland.elf, BOOTX64.EFI, HWINV.EFI) and every
# package with a Harland [[bin]]. indium_build.py plans the image and
# builds each package with COMPILER; a package's `[indium] compiler` pin
# overrides ritz0 (buddhafinger, AGAST #4834).
echo "=== Building the OS layer with $COMPILER ==="
(cd "$ROOT_DIR" && ./rz build harland --compiler "$COMPILER")
brc=$?
[ "$brc" -eq "$EXIT_SETUP" ] && { echo "SETUP ERROR: build of harland: a toolchain binary is missing" >&2; exit "$EXIT_SETUP"; }
[ "$brc" -eq 0 ] || { echo "FAIL: build of harland failed"; exit 1; }

COMPILER="$COMPILER" python3 "$SCRIPT_DIR/indium_build.py" stage --build-only
brc=$?
[ "$brc" -eq "$EXIT_SETUP" ] && { echo "SETUP ERROR: building the initramfs packages: a toolchain binary is missing" >&2; exit "$EXIT_SETUP"; }
[ "$brc" -eq 0 ] || { echo "FAIL: building the initramfs packages failed"; exit 1; }

# Stage into out/<compiler>/<profile>/: the kernel, the loader, the inventory
# app and every initramfs ELF. Boots read these read-only.
mkdir -p "$OUT_DIR/initramfs" "$OUT_DIR/initramfs-test"
cp "$PROJECTS_DIR/harland/build/debug/harland.elf" "$OUT_DIR/harland.elf" || exit 1
cp "$PROJECTS_DIR/harland/build/debug/BOOTX64.EFI" "$OUT_DIR/BOOTX64.EFI" || exit 1
cp "$PROJECTS_DIR/harland/build/debug/HWINV.EFI" "$OUT_DIR/HWINV.EFI" || exit 1
COMPILER="$COMPILER" python3 "$SCRIPT_DIR/indium_build.py" stage --no-build \
    --check-compiler "$COMPILER" "$OUT_DIR/initramfs" "$OUT_DIR/initramfs-test" \
    || { echo "FAIL: staging the initramfs packages failed"; exit 1; }

# The dig boot's hermetic DNS server is a host program, not part of the
# image, but the boot consumes it, so the gate's one build produces it here
# (AGAST #5123).
(cd "$ROOT_DIR" && ./rz build dns --compiler "$COMPILER") \
    || { echo "FAIL: building the DNS fixture failed"; exit 1; }

# The selfbuild boot reads ritz1.harland out of the guest's /var disk image
# with the host goliath CLI.
(cd "$ROOT_DIR" && ./rz build goliath --compiler "$COMPILER") \
    || { echo "FAIL: building the goliath CLI failed"; exit 1; }

# The tree the build read must still be the tree: an edit made while it ran
# leaves no key that names what was built.
if [ -z "${OS_TREE:-}" ]; then
    now="$(python3 "$OS_BUILD_PY" tree "$ROOT_DIR")" || exit 1
    if [ "$now" != "$TREE" ]; then
        echo "FAIL: the source tree changed during the build ($TREE -> $now); rebuild the OS"
        git -C "$ROOT_DIR" status --short | head -20
        exit 1
    fi
fi

# The MANIFEST: compiler identity, object profile, source-tree key, and the
# sha256 of every file in out/. Written from inside OUT_DIR so the file paths
# in it are OUT_DIR-relative.
(
    cd "$OUT_DIR" || exit 1
    mapfile -t OS_FILES < <(find . -type f ! -name MANIFEST | sed 's|^\./||' | sort)
    python3 "$OS_BUILD_PY" write "$OUT_DIR" --compiler "$COMPILER" --profile "$PROFILE" \
        --tree "$TREE" --compiler-bin "$COMPILER_BIN" "${OS_FILES[@]}" || exit 1
    echo "OS build complete: $COMPILER (out/$COMPILER/$PROFILE, ${#OS_FILES[@]} files)"
)
