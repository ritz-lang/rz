# os_out.sh — the OS image in out/<compiler>/<profile>/ (AGAST #5062).
#
# Sourced by harland's boot scripts to consume the OS build read-only. The
# image is built once per compiler per gate by projects/indium/tools/build_os.sh
# and every boot step reads it from here; a boot never runs `rz build`.
#
# Defines:
#   OS_COMPILER    the compiler whose image to boot (COMPILER, else
#                  RZ_OS_COMPILER, else ritz1_bootstrap; ritz0 only when
#                  one of them names it)
#   OUT_DIR        out/<compiler>/<profile>
#   KERNEL_ELF      $OUT_DIR/harland.elf
#   LOADER_EFI      $OUT_DIR/BOOTX64.EFI
#   INITRAMFS_BIN   $OUT_DIR/initramfs  (the staged /bin ELFs)
#   INITRAMFS_TEST  $OUT_DIR/initramfs-test  (the staged /test fixtures,
#                   AGAST #5092)
# Functions:
#   os_out_require  refuse (exit 1) unless the MANIFEST names this tree and
#                   this compiler and every file hashes as it records, and
#                   the kernel/loader ELFs exist.
#   os_out_build    build the image via build_os.sh (unless SKIP_BUILD=1),
#                   then os_out_require. A boot step in the gate sets
#                   SKIP_BUILD=1 and only consumes.
#
# Sourced with its own paths resolved, so a boot script need not predefine
# HARLAND_DIR/PROJECTS_DIR/ROOT_DIR first. SCRIPT_DIR is deliberately NOT
# touched: a boot script under another project's tools/ (buddhafinger's
# console test) keeps its own SCRIPT_DIR for its own helpers.

OS_OUT_TOOLS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$OS_OUT_TOOLS_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
OS_BUILD_PY="$PROJECTS_DIR/indium/tools/os_build.py"

OS_COMPILER="${COMPILER:-${RZ_OS_COMPILER:-ritz1_bootstrap}}"
OS_PROFILE="${OS_PROFILE:-debug}"
OUT_DIR="$ROOT_DIR/out/$OS_COMPILER/$OS_PROFILE"
KERNEL_ELF="$OUT_DIR/harland.elf"
LOADER_EFI="$OUT_DIR/BOOTX64.EFI"
INITRAMFS_BIN="$OUT_DIR/initramfs"
INITRAMFS_TEST="$OUT_DIR/initramfs-test"

os_out_require() {
    local tree
    tree="$(python3 "$OS_BUILD_PY" tree "$ROOT_DIR")"
    python3 "$OS_BUILD_PY" check "$OUT_DIR" --tree "$tree" --compiler "$OS_COMPILER" \
        || { echo "FAIL: refusing to boot a stale OS build; rebuild with projects/indium/tools/build_os.sh $OS_COMPILER" >&2; exit 1; }
    for f in "$KERNEL_ELF" "$LOADER_EFI"; do
        [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
    done
}

os_out_build() {
    if [ "${SKIP_BUILD:-0}" != "1" ]; then
        bash "$PROJECTS_DIR/indium/tools/build_os.sh" "$OS_COMPILER"
        local brc=$?
        [ "$brc" -eq 3 ] && { echo "SETUP ERROR: building the OS: a toolchain binary is missing" >&2; exit 3; }
        [ "$brc" -eq 0 ] || { echo "FAIL: building the OS failed"; exit 1; }
    fi
    os_out_require
}
