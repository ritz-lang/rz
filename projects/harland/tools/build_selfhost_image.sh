#!/usr/bin/env bash
# The self-host image variant (AGAST #5233): the OS image with the compiler
# source tree a build on Harland reads, at /src/rz, and its MANIFEST.sha256.
#
#   tools/build_selfhost_image.sh [OUT]
#
# OUT defaults to build/selfhost-initramfs.tar (pass a .qcow2 path for the
# QEMU disk form). The image is the OS build in out/<compiler>/<profile>/
# (AGAST #5062, consumed read-only here) plus:
#
#   /src/rz/projects/ritz/ritz1/     the compiler (ritz.toml + src/*.ritz)
#   /src/rz/projects/ritz/ritzlib/   ritzlib's modules (tests excluded)
#   /src/rz/projects/ritz/runtime/   the Harland _start shim's .ll
#   /src/rz/projects/ritz/runtime/harland/linker_pie.ld
#   /src/rz/MANIFEST.sha256          sha256sum lines for every file above
#
# tools/selfhost_src.py stages that tree and writes the manifest; the paths
# keep the workspace's projects/ depth so ritz1/ritz.toml's
# ../../ritz/runtime/harland/linker_pie.ld and RITZ_PATH resolve unchanged on the
# guest.
#
# The default image and its boot are unchanged: nothing here is in the
# default Makefile targets or the Indium plan's /bin; src_check
# stages in /test and is only this image's /bin/init.
#
# Environment: COMPILER (the OS build's compiler, default ritz1_bootstrap),
# SKIP_BUILD=1 consumes an existing out/ and never rebuilds it (the gate).
#
# Exit: 0 the image is written; 1 a build or the manifest check failed;
# 3 a toolchain binary or input is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
OUT="${1:-$HARLAND_DIR/build/selfhost-initramfs.tar}"
EXIT_SETUP=3

command -v python3 >/dev/null || { echo "SETUP ERROR: python3 not found" >&2; exit "$EXIT_SETUP"; }

# The OS build (kernel, loader and the staged /bin and /test packages).
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_TEST/src_check.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f" >&2; exit 1; }
done

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

python3 "$HARLAND_DIR/tools/selfhost_src.py" stage --root "$ROOT_DIR" --out "$WORK/src"
rc=$?
[ "$rc" -eq "$EXIT_SETUP" ] && { echo "SETUP ERROR: a source input is missing" >&2; exit "$EXIT_SETUP"; }
[ "$rc" -eq 0 ] || { echo "FAIL: staging the compiler sources failed" >&2; exit 1; }
python3 "$HARLAND_DIR/tools/selfhost_src.py" check "$WORK/src/rz" \
    || { echo "FAIL: the staged sources do not match their manifest" >&2; exit 1; }

mkdir -p "$(dirname "$OUT")"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" \
    --bin-dir "$INITRAMFS_BIN" \
    --test-dir "$INITRAMFS_TEST" \
    --init src_check \
    --dir "$WORK/src/rz:/src/rz" \
    --output "$OUT" || { echo "FAIL: mkinitramfs failed" >&2; exit 1; }

echo "self-host image: $OUT ($(stat -c %s "$OUT") bytes)"
