#!/bin/bash
# `rz package` on Harland (projects/indium/docs/PACKAGES.md section 2): one
# boot of the dev-box image in which init runs the guest's own rz on a
# package, and then harland svc's pkg_install, on the host, installs the
# `.rzpkg` it wrote.
#
#   tools/test_rz_package_boot.sh [PACKAGE]
#
# PACKAGE is a directory of the monorepo (default projects/steven). The image
# is test_rz_test_boot.sh's: /bin and /test from out/<compiler>/<profile>,
# the runtime's link inputs in /lib and the monorepo at /src/rz, copied to
# the storage disk at /home/harland/rz (tools/work_tree.sh). \harland\cmdline
# is
#
#   -- run=/bin/rz package /home/harland/rz/PACKAGE \
#        --sign file:KEYS/release.key --cert KEYS/release.cert -o /var/rzpkg
#
# KEYS being projects/rz/testdata/fixtures/pkgkeys in the work tree, the
# throwaway DEV chain rz's own tests sign with. init starts rz in `/`, so the
# package is named by its absolute path. rz prints "Packaged PATH"; init
# prints "[init] run /bin/rz exited N" and exits, and the power-off saves the
# pool (the kernel's fs/persist.ritz, flush_pending), so PATH is on the
# storage disk.
#
# After power-off the host's goliath2 copies PATH off that disk; its index
# must say built_on = "harland". Then
# `RZPKG=FILE ./rz test rz test/test_package_cmd.ritz -k
# test_pkg_install_takes_an_unpacked_rzpkg` unpacks it and runs pkg_install,
# which checks the signature against the DEV root, each file's digest and
# path, and stages every file and the installed record.
#
# A run passes when rz exits 0, the machine powers off, no kernel exception,
# panic or fault is on the serial console, and pkg_install takes the package.
#
# KVM where QEMU can start under it (tools/accel.sh), else TCG at four times
# the cap; REQUIRE_KVM=1 makes TCG a SKIP (exit 0) instead.
#
# Environment:
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds the boot may take (default 900; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log (rz_package.log), the package
#                        and the install's output (install.log) into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass (or the REQUIRE_KVM skip); 1 a check or a build failed; 2 a
# usage error; 3 a required tool or input is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
# Where rz's tests keep the DEV chain, below the work tree.
KEYS_REL=projects/rz/testdata/fixtures/pkgkeys
# The guest's output directory: /var is on the storage disk.
GUEST_OUT=/var/rzpkg
INSTALL_TEST=test_pkg_install_takes_an_unpacked_rzpkg

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
usage() { echo "usage: $0 [PACKAGE]" >&2; exit 2; }

[ "$#" -le 1 ] || usage
case "${1:-}" in -*) usage ;; esac
PACKAGE="${1:-projects/steven}"
PACKAGE="${PACKAGE%/}"
[ -f "$ROOT_DIR/$PACKAGE/ritz.toml" ] || usage
for f in release.key release.cert root.pub; do
    [ -f "$ROOT_DIR/$KEYS_REL/$f" ] || setup_error "fixture key not found: $KEYS_REL/$f"
done

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v git >/dev/null || setup_error "git not found (src_layer.py lists the tracked files)"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

# shellcheck source=SCRIPTDIR/accel.sh
. "$SCRIPT_DIR/accel.sh"
accel_setup
# As test_rz_test_boot.sh: the dev box's memory, for rz's parallel ritz1 steps.
GUEST_MEM=2G

# shellcheck source=SCRIPTDIR/os_out.sh
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# shellcheck source=SCRIPTDIR/work_tree.sh
. "$HARLAND_DIR/tools/work_tree.sh"
work_tree_need_goliath2

for name in rz ritz1 rllvm rld; do
    [ -f "$INITRAMFS_BIN/$name.elf" ] || { echo "FAIL: not in the packaged image: /bin/$name"; exit 1; }
done
SHIM="$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld"
[ -f "$SHIM" ] || setup_error "runtime shim not built: $SHIM (build the ritz1 Harland ELF first)"
[ -f "$LINK_SCRIPT" ] || setup_error "linker script not found: $LINK_SCRIPT"

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
LOG="$WORK/rz_package.log"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$LOG" "$WORK"/*.rzpkg "$WORK/install.log" "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

python3 "$PROJECTS_DIR/indium/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/src" \
    > "$WORK/src.log" 2>&1
src_rc=$?
if [ "$src_rc" -ne 0 ]; then
    cat "$WORK/src.log"
    [ "$src_rc" -eq "$EXIT_SETUP" ] && setup_error "src_layer.py could not stage /src/rz"
    echo "FAIL: staging /src/rz failed"
    exit 1
fi

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$SHIM:/lib/ritz_start.o" \
    --file "$LINK_SCRIPT:/lib/linker_pie.ld" \
    --layer "$WORK/src/src.tar" \
    --output "$WORK/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
# kfs keeps /var and /home on virtio-blk device 1; device 0 is the ESP the
# firmware boots.
work_tree_disk "$WORK/src/src.tar" "$WORK/data.img" 1G || exit 1

KEYS="$WORK_TREE/$KEYS_REL"
RUN="/bin/rz package $WORK_TREE/$PACKAGE --sign file:$KEYS/release.key --cert $KEYS/release.cert -o $GUEST_OUT"
printf '%s\n' "-- run=$RUN" > "$WORK/cmdline"
python3 "$HARLAND_DIR/inventory/esp_image.py" build "$WORK/esp.img" --no-readme --label HARLAND \
    --file "EFI/BOOT/BOOTX64.EFI=$LOADER_EFI" \
    --file "harland/kernel.elf=$KERNEL_ELF" \
    --file "harland/initramfs.tar=$WORK/initramfs.tar" \
    --file "harland/cmdline=$WORK/cmdline" >/dev/null || { echo "FAIL: building the ESP image failed"; exit 1; }
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

TIMEOUT="$(accel_timeout "${BOOT_TIMEOUT:-900}")"
echo "--- boot: $RUN (timeout ${TIMEOUT}s)"
started=$(date +%s)
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m "$GUEST_MEM" \
    -display none -vga none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "file=$WORK/esp.img,format=raw,if=none,id=esp" \
    -device virtio-blk-pci,drive=esp,disable-legacy=on,bootindex=0 \
    -drive "file=$WORK/data.img,format=raw,if=none,id=data" \
    -device virtio-blk-pci,drive=data,disable-legacy=on
qrc=$?
wall=$(( $(date +%s) - started ))

echo "----- the guest's rz package -----"
sed -n '/\[init\] run \/bin\/rz/,$p' "$LOG" | tr -d '\r' | grep -av "^\[\(kfs\|exit\|sched\|smp\)\]"
echo "----------------------------------"
echo "boot wall ${wall}s ($ACCEL)"

rc=0
if [ "$qrc" -eq 124 ]; then
    echo "FAIL: the boot did not power off within ${TIMEOUT}s"
    rc=1
elif [ "$qrc" -ne 0 ]; then
    echo "FAIL: QEMU exited $qrc"
    rc=1
fi
if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG"; then
    echo "FAIL: kernel exception or panic on the serial console"
    rc=1
fi
if grep -aqF "[fault]" "$LOG"; then
    echo "FAIL: a process faulted: $(grep -aF "[fault]" "$LOG" | head -1 | tr -d '\r')"
    rc=1
fi
grep -aqF "[init] run /bin/rz exited 0" "$LOG" \
    || { echo "FAIL: init's run mode did not report /bin/rz's exit 0"; rc=1; }
GUEST_PKG="$(tr -d '\r' < "$LOG" | sed -n 's/^Packaged \(\/.*\.rzpkg\)$/\1/p' | tail -1)"
[ -n "$GUEST_PKG" ] || { echo "FAIL: rz printed no \"Packaged PATH.rzpkg\""; rc=1; }
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi

HOST_PKG="$WORK/$(basename "$GUEST_PKG")"
"$GOLIATH2" cat "$WORK/data.img" "$GUEST_PKG" > "$HOST_PKG" \
    || { echo "FAIL: $GUEST_PKG is not in the storage disk's pool"; exit 1; }
echo "copied $GUEST_PKG off the storage disk: $(stat -c %s "$HOST_PKG") bytes, sha256 $(sha256sum "$HOST_PKG" | cut -c1-64)"

# The archive's first member is the signed index; its TOML says where it was
# built.
python3 -I - "$HOST_PKG" <<'PY' || exit 1
import sys, tarfile
with tarfile.open(sys.argv[1]) as tar:
    members = tar.getmembers()
    if not members or members[0].name != "index.signed":
        sys.exit(f"FAIL: the first member is {members[0].name if members else 'missing'}, not index.signed")
    index = tar.extractfile(members[0]).read()
    if b'built_on = "harland"' not in index:
        sys.exit("FAIL: the index does not say built_on = \"harland\"")
    print("members: " + " ".join(m.name for m in members))
PY

(cd "$ROOT_DIR" && RZPKG="$HOST_PKG" ./rz test rz test/test_package_cmd.ritz -k "$INSTALL_TEST") \
    > "$WORK/install.log" 2>&1
irc=$?
cat "$WORK/install.log"
[ "$irc" -eq 0 ] || { echo "FAIL: pkg_install did not take $GUEST_PKG (exit $irc)"; exit 1; }
# -k matching nothing would pass having run nothing: the one test must have.
grep -qF "Σ ✓ 1 of 1 files passed (1 tests" "$WORK/install.log" \
    || { echo "FAIL: rz test did not run $INSTALL_TEST, the one test"; exit 1; }
echo "PASS: the guest's rz package wrote $(basename "$GUEST_PKG") and pkg_install installs it ($ACCEL)"
exit 0
