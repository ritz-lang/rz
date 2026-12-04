#!/bin/bash
# ritz1_bootstrap and ritz-lsp run on Harland (AGAST #4959, Buddhafinger M7.5): one
# boot of the Harland kernel with the packaged /bin/ritz1_bootstrap and /bin/ritz-lsp
# (indium/tools/indium_build.py), where indium's /bin/init runs the /test/ritz_check
# fixture as the boot's one job: the ESP's harland/cmdline is
# `-- run=/test/ritz_check` (projects/indium/docs/DISTRIBUTION.md section 7.4).
#
# ritz_check (projects/harland/tier1/src/ritz_check.ritz) writes a good and a bad
# Ritz file under /tmp (the kernel's RAM-only /tmp) and checks, each as a
# "[ritz_check] PASS <name>" line:
#
#   ritz1_bootstrap good  the good file compiles: exit 0, a .ll defining main
#   ritz1_bootstrap bad   exit 1 and `bad.ritz:3:18: error: Unknown identifier:
#                         undefined_total` on stderr
#   lsp initialize        /bin/ritz-lsp answers initialize over a pipe
#   lsp diagnostics       didOpen of the bad text publishes ritz1_bootstrap's
#                         error at line 2, character 17 (LSP's 0-based), from
#                         a ritz1_bootstrap that ritz-lsp found and spawned
#   lsp clean             didOpen of the good text publishes no diagnostics
#   lsp exit              shutdown and exit: ritz-lsp exits 0
#
# then "[ritz_check] ALL PASSED" and exits; init prints "[init] run
# /test/ritz_check exited 0" and exits, which powers the machine off. The
# boot passes on those lines, a clean power-off, no kernel exception or panic
# and no process killed for a fault.
#
# KVM (-accel kvm -cpu host) where /dev/kvm opens and QEMU's KVM
# accelerator starts, else TCG, said up front; REQUIRE_KVM=1 makes TCG a
# SKIP (exit 0) instead, for the KVM proof.
#
# Usage: tools/test_ritz1_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds the boot may take (default 300; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log (ritz1_bootstrap.log) into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass (or the REQUIRE_KVM skip); 1 a check or a build failed; 3 a
# required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
TIMEOUT="${BOOT_TIMEOUT:-300}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

ACCEL=(-cpu Haswell-v1) MODE=TCG
if ( exec 3<>/dev/kvm ) 2>/dev/null \
    && printf 'quit\n' | timeout 60 qemu-system-x86_64 -accel kvm -machine none \
        -display none -nodefaults -monitor stdio >/dev/null 2>&1; then
    ACCEL=(-accel kvm -cpu host) MODE=KVM
    echo "boot: KVM"
else
    if [ "${REQUIRE_KVM:-0}" = 1 ]; then
        echo "SKIP: KVM unavailable (REQUIRE_KVM=1)"
        exit 0
    fi
    TIMEOUT=$((TIMEOUT * 4))
    echo "boot: TCG (KVM unavailable)"
fi

# The OS image in out/<compiler>/<profile>/ (AGAST #5062), built once per
# compiler per gate by indium/tools/build_os.sh and consumed read-only here.
# Its staged initramfs holds indium (ritz_check), ritz1_bootstrap's and ritz-lsp's
# Harland ELFs among every Harland bin the image ships.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
for name in ritz1_bootstrap ritz-lsp; do
    [ -f "$INITRAMFS_BIN/$name.elf" ] || { echo "FAIL: not in the packaged image: /bin/$name"; exit 1; }
done
# ritz_check is a fixture (AGAST #5092): it lives in /test, and init's
# run mode starts it.
[ -f "$INITRAMFS_TEST/ritz_check.elf" ] || { echo "FAIL: not in the packaged image: /test/ritz_check"; exit 1; }
echo "packaged: /bin/ritz1_bootstrap ($(stat -c %s "$INITRAMFS_BIN/ritz1_bootstrap.elf") bytes), /bin/ritz-lsp, /test/ritz_check"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
RUN_LINE="-- run=/test/ritz_check"

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "$RUN_LINE" > "$ESP/harland/cmdline"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

LOG="$WORK/ritz1_bootstrap.log"
echo "--- boot: ritz_check (timeout ${TIMEOUT}s)"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL[@]}" -smp 2 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs"
qrc=$?

rc=0
grep -a '^\[ritz_check\]' "$LOG" | tr -d '\r'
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
for name in "ritz1_bootstrap good" "ritz1_bootstrap bad" "lsp initialize" "lsp diagnostics" "lsp clean" "lsp exit"; do
    grep -aqF "[ritz_check] PASS $name" "$LOG" || { echo "FAIL: no \"[ritz_check] PASS $name\""; rc=1; }
done
grep -aqF "[ritz_check] ALL PASSED" "$LOG" || { echo "FAIL: ritz_check did not report ALL PASSED"; rc=1; }
grep -aqF "[init] run /test/ritz_check exited 0" "$LOG" \
    || { echo "FAIL: init's run mode did not report ritz_check's exit 0"; rc=1; }
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: ritz1_bootstrap and ritz-lsp ran on Harland ($MODE)"
exit 0
