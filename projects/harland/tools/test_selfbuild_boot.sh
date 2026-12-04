#!/bin/bash
# The compiler builds itself on Harland (M1.6): one boot of the dev-box
# image in which the guest's own rz builds ritz1 from /src/rz with the
# image's ritz1_bootstrap -> rllvm -> rld, and the binary comes back to the
# host over COM1.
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
# `rz build /src/rz/projects/ritz/ritz1`, then writes the linked
# ritz1.harland to the console as "[selfbuild] b64" lines with its size and
# sha256. tools/selfbuild_copyout.py decodes them into ritz1.harland and
# refuses a copy whose line count, size or sha256 is not the guest's. The
# copy is what M1.6's byte-for-byte comparison with the Linux build reads.
#
# What it measures, printed on the last lines: the guest's build time, the
# copy-out time and line count, the ELF's size and sha256, and the boot's
# wall time.
#
# KVM (-accel kvm -cpu host) where QEMU's KVM accelerator starts
# (tools/accel.sh), else TCG at four times the cap; REQUIRE_KVM=1 makes TCG
# a SKIP (exit 0) instead, for the gate.
#
# Usage: tools/test_selfbuild_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds the boot may take (default 1200; TCG: x4)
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
if [ -z "${ACCEL:-}" ]; then
    detect_accel
fi
if [ "$ACCEL" = kvm ]; then
    ACCEL_ARGS=(-accel kvm -cpu host)
    echo "boot: KVM"
else
    if [ "${REQUIRE_KVM:-0}" = 1 ]; then
        echo "SKIP: KVM unavailable (REQUIRE_KVM=1)"
        exit 0
    fi
    ACCEL_ARGS=(-cpu Haswell-v1)
    echo "boot: TCG (KVM unavailable)"
fi
# A KVM boot took 739 s: 292 s building, 414 s sending the ELF over COM1 at
# ~40 KB/s. 1200 s is 1.6x that. Down to ~600 once the copy-out is fast
# (AGAST #5715). The guest has no display (-vga none): fbcon drawing 16 MB
# of base64 cost another 70 s.
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-1200}")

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

LOG="$WORK/selfbuild.log"
echo "--- boot: selfbuild_check (timeout ${TIMEOUT}s)"
started=$(date +%s)
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m "$GUEST_MEM" \
    -display none -vga none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP"
qrc=$?
wall=$(( $(date +%s) - started ))

rc=0
echo "guest memory: -m $GUEST_MEM; the kernel's PMM at boot:"
grep -aE "Total pages:|Free pages:" "$LOG" | head -2 | tr -d '\r'
boot_free=$(grep -aoE "Free pages: +[0-9]+" "$LOG" | head -1 | grep -oE "[0-9]+$")
low_water=$(grep -aoE "\[exit\] free pages low water [0-9]+" "$LOG" | head -1 | grep -oE "[0-9]+$")
# The b64 lines are the binary: show every other line the program wrote.
grep -a '\[selfbuild\]' "$LOG" | grep -avF '[selfbuild] b64 ' | tr -d '\r'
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
python3 "$SCRIPT_DIR/selfbuild_copyout.py" "$LOG" "$WORK/ritz1.harland" || rc=1
if [ "$rc" -eq 0 ] && [ "$(head -c 4 "$WORK/ritz1.harland" | od -An -tx1 | tr -d ' ')" != "7f454c46" ]; then
    echo "FAIL: the copied ritz1.harland is not an ELF"
    rc=1
fi
echo "selfbuild: boot wall ${wall}s ($ACCEL)"
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail (b64 lines left out) -----"
    grep -avF '[selfbuild] b64 ' "$LOG" | tail -c 3000 | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: the guest built ritz1 with ritz1_bootstrap -> rllvm -> rld and sent it to the host ($ACCEL)"
exit 0
