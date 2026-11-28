#!/bin/bash
# ritz1 and ritz-lsp run on Harland (AGAST #4959, Buddhafinger M7.5): one
# boot of the Harland kernel with the packaged /bin/ritz1 and /bin/ritz-lsp
# (indium/initramfs.pkgs) and indium's ritz_check as /bin/init.
#
# ritz_check (projects/indium/user/ritz_check.ritz) writes a good and a bad
# Ritz file under /tmp (the kernel's RAM-only /tmp) and checks, each as a
# "[ritz_check] PASS <name>" line:
#
#   ritz1 good        the good file compiles: exit 0, a .ll defining main
#   ritz1 bad         exit 1 and `bad.ritz:3:18: error: Unknown identifier:
#                     undefined_total` on stderr
#   lsp initialize    /bin/ritz-lsp answers initialize over a pipe
#   lsp diagnostics   didOpen of the bad text publishes ritz1's error at
#                     line 2, character 17 (LSP's 0-based), from a ritz1 that
#                     ritz-lsp found and spawned itself
#   lsp clean         didOpen of the good text publishes no diagnostics
#   lsp exit          shutdown and exit: ritz-lsp exits 0
#
# then "[ritz_check] ALL PASSED" and exits, which powers the machine off.
# The boot passes on that line, a clean power-off, no kernel exception or
# panic and no process killed for a fault.
#
# KVM (-accel kvm -cpu host) where /dev/kvm opens and QEMU's KVM
# accelerator starts, else TCG, said up front; REQUIRE_KVM=1 makes TCG a
# SKIP (exit 0) instead, for the KVM proof.
#
# Usage: tools/test_ritz1_boot.sh
#        SKIP_BUILD=1    stage the existing build/debug outputs
#        BOOT_TIMEOUT=N  seconds the boot may take (default 300; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log (ritz1.log) into DIR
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

# The kernel, then the image's packages: indium (ritz_check), ritz1's and
# ritz-lsp's Harland ELFs. The other initramfs.pkgs entries are not needed
# here; staging them --no-build skips any not built.
STAGE="$PROJECTS_DIR/indium/tools/stage_initramfs.sh"
if [ "${SKIP_BUILD:-0}" != "1" ]; then
    for pkg in harland indium ritz/ritz1 ritz-lsp; do
        (cd "$ROOT_DIR" && ./rz build "$pkg")
        brc=$?
        [ "$brc" -eq "$EXIT_SETUP" ] && setup_error "build of $pkg: a toolchain binary is missing"
        [ "$brc" -eq 0 ] || { echo "FAIL: build of $pkg failed"; exit 1; }
    done
fi

KERNEL_ELF="$HARLAND_DIR/build/debug/harland.elf"
LOADER_EFI="$HARLAND_DIR/build/debug/BOOTX64.EFI"
for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
bash "$STAGE" --no-build "$WORK/bin" >/dev/null || { echo "FAIL: staging the initramfs packages failed"; exit 1; }
for name in ritz1 ritz-lsp ritz_check; do
    [ -f "$WORK/bin/$name.elf" ] || { echo "FAIL: not in the packaged image: /bin/$name"; exit 1; }
done
echo "packaged: /bin/ritz1 ($(stat -c %s "$WORK/bin/ritz1.elf") bytes), /bin/ritz-lsp, /bin/ritz_check as /bin/init"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$WORK/bin" --init ritz_check \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

LOG="$WORK/ritz1.log"
echo "--- boot: ritz_check (timeout ${TIMEOUT}s)"
timeout "$TIMEOUT" qemu-system-x86_64 "${ACCEL[@]}" -smp 2 -m 2G \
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
for name in "ritz1 good" "ritz1 bad" "lsp initialize" "lsp diagnostics" "lsp clean" "lsp exit"; do
    grep -aqF "[ritz_check] PASS $name" "$LOG" || { echo "FAIL: no \"[ritz_check] PASS $name\""; rc=1; }
done
grep -aqF "[ritz_check] ALL PASSED" "$LOG" || { echo "FAIL: ritz_check did not report ALL PASSED"; rc=1; }
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: ritz1 and ritz-lsp ran on Harland ($MODE)"
exit 0
