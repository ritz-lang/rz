#!/bin/bash
# The Harland toolchain builds a program on the guest (AGAST #5094): one
# boot of the Harland kernel with the packaged /bin/ritz1_bootstrap, /bin/rllvm,
# /bin/razm and /bin/rld (indium/initramfs.pkgs) and indium's toolchain_check
# as /bin/init.
#
# toolchain_check (projects/indium/user/toolchain_check.ritz) writes a
# self-contained hello.ritz under /tmp, then runs the Linux build's
# freestanding pipeline on the guest, each as a "[toolchain_check] PASS
# <name>" line:
#
#   ritz1_bootstrap /bin/ritz1_bootstrap hello.ritz -o hello.ll --target x86_64-unknown-none
#             --target-os harland: exit 0, a .ll defining main
#   rllvm     /bin/rllvm -c hello.ll -o hello.o: exit 0, an object written
#   rld       /bin/rld --pie --no-dynamic-linker -T linker_pie.ld -o hello
#             ritz_start.o hello.o: exit 0, a PIE written
#   run       /tmp/toolchain/hello prints "Hello, world!" and exits 0
#   razm      /bin/razm --64 -o isr_stubs.o isr_stubs.s: the kernel's ISR
#             stubs assemble to an object byte-identical to the Linux-built
#             one (#4788's acceptance)
#   ritzlib   /share/ritzlib's sources are readable
#
# then "[toolchain_check] ALL PASSED" and exits, which powers the machine
# off. The boot passes on that line, a clean power-off, no kernel exception
# or panic and no process killed for a fault.
#
# The image carries what a Harland link needs at fixed paths: the runtime
# shim object (/lib/ritz/ritz_start.o), the linker script (at its /src/rz path),
# the kernel .s and its Linux-built object, and ritzlib's sources
# (/share/ritzlib, a program that imports ritzlib compiles against it).
#
# Measured on skronk (KVM, 2026-11-30): the hello build (ritz1_bootstrap -> rllvm ->
# rld) took 620 ms in a 2 GiB guest (1992 MB usable), whose initramfs held
# 200 files with ritzlib's sources staged. TCG is several times slower.
#
# KVM (-accel kvm -cpu host) where /dev/kvm opens and QEMU's KVM
# accelerator starts, else TCG, said up front; REQUIRE_KVM=1 makes TCG a
# SKIP (exit 0) instead, for the KVM proof.
#
# Usage: tools/test_toolchain_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds the boot may take (default 300; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log (toolchain.log) into DIR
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
# Its staged initramfs holds /bin/ritz1_bootstrap, rllvm, razm and rld among every
# initramfs.pkgs entry.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

# What the guest link needs, at the fixed image paths toolchain_check names.
HOST_RAZM="$PROJECTS_DIR/razm/build/debug/razm"
SHIM="$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$PROJECTS_DIR/indium/user/linker_pie.ld"
KERNEL_S="$PROJECTS_DIR/razm/tests/corpus/kernel/isr_stubs.s"
RITZLIB="$PROJECTS_DIR/ritz/ritzlib"
[ -x "$HOST_RAZM" ] || setup_error "host razm not built: build projects/razm first"
[ -f "$SHIM" ] || setup_error "runtime shim not built: build the ritz1_bootstrap Harland ELF first"
[ -f "$LINK_SCRIPT" ] || setup_error "linker script not found: $LINK_SCRIPT"
[ -f "$KERNEL_S" ] || setup_error "kernel .s not found: $KERNEL_S"
[ -d "$RITZLIB" ] || setup_error "ritzlib sources not found: $RITZLIB"

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
for name in ritz1_bootstrap rllvm razm rld toolchain_check; do
    [ -f "$INITRAMFS_BIN/$name.elf" ] || { echo "FAIL: not in the packaged image: /bin/$name"; exit 1; }
done
echo "packaged: /bin/ritz1_bootstrap ($(stat -c %s "$INITRAMFS_BIN/ritz1_bootstrap.elf") bytes), /bin/rllvm, /bin/razm, /bin/rld, /bin/toolchain_check as /bin/init"

# The Linux-built object the guest's razm must reproduce (#4788).
"$HOST_RAZM" --64 -o "$WORK/isr_stubs.linux.o" "$KERNEL_S" \
    || { echo "FAIL: the host razm did not assemble $KERNEL_S"; exit 1; }
echo "Linux-built isr_stubs.o: $(stat -c %s "$WORK/isr_stubs.linux.o") bytes"

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --init toolchain_check \
    --file "$SHIM:/lib/ritz/ritz_start.o" \
    --file "$LINK_SCRIPT:/src/rz/projects/indium/user/linker_pie.ld" \
    --file "$KERNEL_S:/src/rz/projects/razm/tests/corpus/kernel/isr_stubs.s" \
    --file "$WORK/isr_stubs.linux.o:/lib/ritz/isr_stubs.linux.o" \
    --dir "$RITZLIB:/share/ritzlib" \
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

LOG="$WORK/toolchain.log"
echo "--- boot: toolchain_check (timeout ${TIMEOUT}s)"
timeout "$TIMEOUT" qemu-system-x86_64 "${ACCEL[@]}" -smp 2 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs"
qrc=$?

rc=0
grep -a '^\[toolchain_check\]' "$LOG" | tr -d '\r'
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
for name in ritz1_bootstrap rllvm rld run razm ritzlib; do
    grep -aqF "[toolchain_check] PASS $name" "$LOG" || { echo "FAIL: no \"[toolchain_check] PASS $name\""; rc=1; }
done
grep -aqF "[toolchain_check] ALL PASSED" "$LOG" || { echo "FAIL: toolchain_check did not report ALL PASSED"; rc=1; }
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 4000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: ritz1_bootstrap -> rllvm -> rld built and ran a program on Harland ($MODE)"
exit 0
