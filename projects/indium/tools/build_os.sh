#!/usr/bin/env bash
# Build the OS layer once for one compiler, into out/<compiler>/<profile>/,
# and write its MANIFEST.
#
#   build_os.sh [COMPILER]
#
# The OS layer is the harland kernel ELF, BOOTX64.EFI, HWINV.EFI and the
# staged initramfs packages (indium, rzsh, prism, harland/system, buddhafinger,
# ritz/ritz1, ritz-lsp) in out/initramfs (/bin) and out/initramfs-test
# (/test, the fixtures init's Tier-1 suite spawns). It is built
# ONCE per compiler per gate; every boot
# step then consumes out/<compiler>/<profile>/ read-only and refuses it when
# the MANIFEST does not name this tree (os_build.py check, sourced through
# harland/tools/os_out.sh).
#
# It also builds projects/dns's host-side `fixture`, the hermetic DNS server
# the dig boot runs on the host, and projects/goliath's CLI,
# which the selfbuild boot reads the guest's /var disk image with.
#
# A build with nothing to do prints one summary line and exits 0: the MANIFEST
# already names this tree and every file hashes as it records, so nothing is
# rebuilt. Compilers never overwrite each other: each has its own out/ dir.
#
# Environment: COMPILER (default RZ_OS_COMPILER, else ritz1;
# overridden by the first argument; ritz0 builds only when named),
# PROFILE (default debug), OS_TREE (the source-tree key; default
# `os_build.py tree`: the git HEAD, plus a digest of any uncommitted change,
# so an edit is built rather than answered with its commit's image. The
# builder image has no git, so `rz-builder os` passes it in), INDIUM_VERSION
# (the image version out/'s kernel is stamped with; default
# `indium_version.py version`, or with OS_TREE and no git, which has no tag to
# read, `0.0.0-untagged+<the tree's sha12>`). Exit 0 built or
# already up to date; 1 a build failed, or the tree changed while it built;
# 3 a toolchain binary is missing (rz's EXIT_SETUP).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
OS_BUILD_PY="$SCRIPT_DIR/os_build.py"
VERSION_PY="$SCRIPT_DIR/indium_version.py"
EXIT_SETUP=3

COMPILER="${1:-${COMPILER:-${RZ_OS_COMPILER:-ritz1}}}"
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
# The Indium version the kernel copy in out/ is stamped with, and every
# later tool here reads it from INDIUM_VERSION. With no git and no tree key
# there is none to give, and stamping the kernel says so.
if [ -z "${INDIUM_VERSION:-}" ]; then
    if git -C "$ROOT_DIR" rev-parse HEAD >/dev/null 2>&1; then
        INDIUM_VERSION="$(python3 "$VERSION_PY" version --root "$ROOT_DIR")" || exit 1
    elif [ -n "$TREE" ]; then
        INDIUM_VERSION="0.0.0-untagged+${TREE:0:12}"
    fi
fi
[ -n "${INDIUM_VERSION:-}" ] && export INDIUM_VERSION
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
if python3 "$OS_BUILD_PY" check "$OUT_DIR" --tree "$TREE" --compiler "$COMPILER" \
        --image-version "${INDIUM_VERSION:-}" 2>/dev/null; then
    n="$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1])).get("files", {})))' "$OUT_DIR/MANIFEST" 2>/dev/null)"
    echo "OS build up to date: $COMPILER (${n:-0} files)"
    exit 0
fi

# Build the kernel + loader (harland.elf, BOOTX64.EFI, HWINV.EFI) and every
# package with a Harland [[bin]]. indium_build.py plans the image and
# builds each package with COMPILER; a package's `[indium] compiler` pin
# overrides ritz0 (buddhafinger).
echo "=== Building the OS layer with $COMPILER ==="
(cd "$ROOT_DIR" && ./rz build harland --compiler "$COMPILER")
brc=$?
[ "$brc" -eq "$EXIT_SETUP" ] && { echo "SETUP ERROR: build of harland: a toolchain binary is missing" >&2; exit "$EXIT_SETUP"; }
[ "$brc" -eq 0 ] || { echo "FAIL: build of harland failed"; exit 1; }

COMPILER="$COMPILER" python3 "$SCRIPT_DIR/indium_build.py" stage --build-only
brc=$?
[ "$brc" -eq "$EXIT_SETUP" ] && { echo "SETUP ERROR: building the initramfs packages: a toolchain binary is missing" >&2; exit "$EXIT_SETUP"; }
[ "$brc" -eq 0 ] || { echo "FAIL: building the initramfs packages failed"; exit 1; }

# Stage into out/<compiler>/<profile>/: the kernel, stamped with the image
# version (the build's own copy stays unstamped), the loader, the inventory
# app and every initramfs ELF. Boots read these read-only.
mkdir -p "$OUT_DIR/initramfs" "$OUT_DIR/initramfs-test"
python3 "$VERSION_PY" stamp-kernel "$PROJECTS_DIR/harland/build/debug/harland.elf" \
    "$OUT_DIR/harland.elf" --root "$ROOT_DIR" || { echo "FAIL: stamping the kernel's version failed"; exit 1; }
cp "$PROJECTS_DIR/harland/build/debug/BOOTX64.EFI" "$OUT_DIR/BOOTX64.EFI" || exit 1
cp "$PROJECTS_DIR/harland/build/debug/HWINV.EFI" "$OUT_DIR/HWINV.EFI" || exit 1
# The kernel and loaders run with AVX off on any x86-64-v2 CPU (TCG's
# qemu64 too): a VEX/EVEX instruction there is #UD, so no image holds one.
python3 -I "$PROJECTS_DIR/harland/tools/check_no_avx.py" "$OUT_DIR/harland.elf" "$OUT_DIR/BOOTX64.EFI" "$OUT_DIR/HWINV.EFI" \
    || { echo "FAIL: the $COMPILER image holds AVX code"; exit 1; }
# No IRQ handler reaches a process's exit (a 4 KiB stack), and no call an AP
# runs puts a path on the BSP's heap.
python3 -I "$PROJECTS_DIR/harland/tools/check_call_paths.py" "$OUT_DIR/harland.elf" \
    || { echo "FAIL: the $COMPILER kernel calls what its call site cannot hold"; exit 1; }
COMPILER="$COMPILER" python3 "$SCRIPT_DIR/indium_build.py" stage --no-build \
    --check-compiler "$COMPILER" "$OUT_DIR/initramfs" "$OUT_DIR/initramfs-test" \
    || { echo "FAIL: staging the initramfs packages failed"; exit 1; }

# The dig boot's hermetic DNS server is a host program, not part of the
# image, but the boot consumes it, so the gate's one build produces it here.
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
        --tree "$TREE" --compiler-bin "$COMPILER_BIN" \
        --image-version "${INDIUM_VERSION:-}" "${OS_FILES[@]}" || exit 1
    echo "OS build complete: $COMPILER (out/$COMPILER/$PROFILE, ${#OS_FILES[@]} files)"
)
