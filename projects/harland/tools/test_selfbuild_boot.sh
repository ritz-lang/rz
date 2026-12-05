#!/bin/bash
# The compiler builds itself on Harland (M1.6): one boot of the dev-box
# image in which the guest's own rz builds ritz1 from /src/rz with the
# image's ritz1_bootstrap -> rllvm -> rld, and the binary comes back to the
# host on the guest's data disk.
#
# The image is the dev box's (projects/indium/Makefile, DEVBOX_INITRAMFS),
# assembled from the gate's OS build like every boot step:
#
#   /bin, /test          out/<compiler>/<profile>'s staged ELFs (rz,
#                        ritz1_bootstrap, rllvm, rld, /test/selfbuild_check)
#   /lib/ritz_start.o    the runtime's _start and the PIE linker script, the
#   /lib/linker_pie.ld   link inputs the guest's rz reads
#   /src/rz              the monorepo, every tracked file, and /share/ritzlib
#                        linked into it (projects/indium/tools/src_layer.py)
#
# The TAR is \harland\initramfs.tar on the ESP, as `make shell` boots it: the
# loader keeps it in boot memory and the kernel adopts its files in place.
# \harland\cmdline is `-- run=/test/selfbuild_check`, so init starts the
# program, prints "[init] run /test/selfbuild_check exited N" and powers off.
#
# selfbuild_check (projects/harland/tier1/src/selfbuild_check.ritz) runs
# `rz build /src/rz/projects/ritz/ritz1`, prints the linked ritz1.harland's
# size and sha256, writes it to /var/ritz1.harland and syncs /var. kfs saves
# /var to virtio-blk device 1, a blank raw disk here (device 0 is an empty
# placeholder: the initramfs comes from the ESP). After power-off
# tools/selfbuild_copyout.py takes the file out of the disk's goliath image
# with the host goliath CLI and refuses a copy whose size or sha256 is not
# the guest's. The copy is what M1.6's byte-for-byte comparison with the
# Linux build reads. COM1 carries the log only: 12 MB over a 16550 cost one
# VM exit per byte, 414 s of a 739 s boot.
#
# What it measures, printed on the last lines: the guest's build time, the
# time to save the ELF to /var, the ELF's size and sha256, and the boot's
# wall time.
#
# KVM where QEMU can start under it (tools/accel.sh), else TCG at four
# times the cap; REQUIRE_KVM=1 makes TCG a SKIP (exit 0) instead, for the
# gate.
#
# Usage: tools/test_selfbuild_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log (selfbuild.log) and the guest's
#                        ritz1.harland into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass (or the REQUIRE_KVM skip); 1 a check or a build failed; 3 a
# required tool or input is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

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
# A KVM boot builds ritz1 in 236-292 s and saves it to /var in seconds;
# 600 s is twice the slowest build.
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

# ritz1_bootstrap reserves far more address space than it touches: compiling
# ritz1's main.ritz with no interface cache (the guest's first step) maps
# 2606 MiB at its peak (a parser arena per source, then the 1 GiB IR arena)
# with an RSS of 225 MiB. Harland's anonymous mmap is demand-paged, so the
# guest pays for the touched pages only, and the dev box's 2G is enough.
# The kernel logs the fewest free pages it had; the most the boot used at
# once, against the free pages at boot, must stay under PEAK_BUDGET_MIB.
GUEST_MEM=2G
PEAK_BUDGET_MIB=768

# The OS image in out/<compiler>/<profile>/, built once per compiler per
# gate by indium/tools/build_os.sh and consumed read-only here.
# shellcheck source=SCRIPTDIR/os_out.sh
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
for name in rz ritz1_bootstrap rllvm rld; do
    [ -f "$INITRAMFS_BIN/$name.elf" ] || { echo "FAIL: not in the packaged image: /bin/$name"; exit 1; }
done
[ -f "$INITRAMFS_TEST/selfbuild_check.elf" ] \
    || { echo "FAIL: not in the packaged image: /test/selfbuild_check"; exit 1; }
# The host CLI that reads the data disk's goliath image, built with the OS
# by build_os.sh.
GOLIATH="$PROJECTS_DIR/goliath/build/debug/goliath"
[ -x "$GOLIATH" ] || setup_error "goliath CLI not built: $GOLIATH (indium/tools/build_os.sh builds it)"
SHIM="$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld"
[ -f "$SHIM" ] || setup_error "runtime shim not built: $SHIM (build the ritz1_bootstrap Harland ELF first)"
[ -f "$LINK_SCRIPT" ] || setup_error "linker script not found: $LINK_SCRIPT"

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/selfbuild.log "$WORK"/ritz1.harland "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

python3 "$PROJECTS_DIR/indium/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/src" \
    > "$WORK/src.log" 2>&1
src_rc=$?
if [ "$src_rc" -ne 0 ]; then
    cat "$WORK/src.log"
    [ "$src_rc" -eq "$EXIT_SETUP" ] && setup_error "src_layer.py could not stage /src/rz"
    echo "FAIL: staging /src/rz failed"
    exit 1
fi

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$SHIM:/lib/ritz_start.o" \
    --file "$LINK_SCRIPT:/lib/linker_pie.ld" \
    --layer "$WORK/src/src.tar" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
echo "image: $(stat -c %s "$ESP/harland/initramfs.tar") bytes, /src/rz layer $(stat -c %s "$WORK/src/src.tar") bytes"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "-- run=/test/selfbuild_check" > "$ESP/harland/cmdline"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

# kfs keeps /var on virtio-blk device 1; device 0 stands in for the
# initramfs disk this boot doesn't use. Both sparse: the data disk needs
# room for two images of /var (block_store.ritz).
truncate -s 1M "$WORK/placeholder.img"
truncate -s 256M "$WORK/data.img"

LOG="$WORK/selfbuild.log"
echo "--- boot: selfbuild_check (timeout ${TIMEOUT}s)"
started=$(date +%s)
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m "$GUEST_MEM" \
    -display none -vga none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -drive "file=$WORK/placeholder.img,format=raw,if=none,id=placeholder" \
    -device virtio-blk-pci,drive=placeholder,disable-legacy=on \
    -drive "file=$WORK/data.img,format=raw,if=none,id=data" \
    -device virtio-blk-pci,drive=data,disable-legacy=on
qrc=$?
wall=$(( $(date +%s) - started ))

rc=0
echo "guest memory: -m $GUEST_MEM; the kernel's PMM at boot:"
grep -aE "Total pages:|Free pages:" "$LOG" | head -2 | tr -d '\r'
boot_free=$(grep -aoE "Free pages: +[0-9]+" "$LOG" | head -1 | grep -oE "[0-9]+$")
low_water=$(grep -aoE "\[exit\] free pages low water [0-9]+" "$LOG" | head -1 | grep -oE "[0-9]+$")
grep -a '\[selfbuild\]' "$LOG" | tr -d '\r'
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
if [ -n "$boot_free" ] && [ -n "$low_water" ]; then
    peak_mib=$(( (boot_free - low_water) * 4 / 1024 ))
    echo "peak use: ${peak_mib} MiB of $(( boot_free * 4 / 1024 )) MiB free at boot (budget ${PEAK_BUDGET_MIB} MiB)"
    if [ "$peak_mib" -ge "$PEAK_BUDGET_MIB" ]; then
        echo "FAIL: the boot used ${peak_mib} MiB at its peak, over the ${PEAK_BUDGET_MIB} MiB budget"
        rc=1
    fi
else
    echo "FAIL: no \"Free pages:\" or \"[exit] free pages low water\" line on the serial console"
    rc=1
fi
grep -aqF "[selfbuild] ALL PASSED" "$LOG" || { echo "FAIL: selfbuild_check did not report ALL PASSED"; rc=1; }
grep -aqF "[init] run /test/selfbuild_check exited 0" "$LOG" \
    || { echo "FAIL: init's run mode did not report selfbuild_check's exit 0"; rc=1; }
python3 "$SCRIPT_DIR/selfbuild_copyout.py" "$LOG" "$WORK/data.img" "$WORK/ritz1.harland" \
    --goliath "$GOLIATH" || rc=1
if [ "$rc" -eq 0 ] && [ "$(head -c 4 "$WORK/ritz1.harland" | od -An -tx1 | tr -d ' ')" != "7f454c46" ]; then
    echo "FAIL: the copied ritz1.harland is not an ELF"
    rc=1
fi
echo "selfbuild: boot wall ${wall}s ($ACCEL)"
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: the guest built ritz1 with ritz1_bootstrap -> rllvm -> rld and sent it to the host ($ACCEL)"
exit 0
