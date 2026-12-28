#!/bin/bash
# What a request to a marked service costs (docs/SMP_USER.md section 4,
# docs/STORAGE_SERVICE.md section 4.1): one boot where indium's /bin/init
# runs /bin/storeprobe (projects/rperf/storeprobe) as the boot's one job.
# Its last rows are of a service spawned with SPAWN_SERVICE; each is read
# against the same boot's rows of two unmarked processes. The boot passes
# when:
#
#   - a call to the parked service 100 us after the last one, with a busy
#     loop on every CPU, takes at most twice what a parked round trip after
#     the same quiet takes with no loops (medians): a kick that waited for
#     the tick would take milliseconds. Over that, a call within twice an
#     unmarked call over batch loops (the same kick under the same load, the
#     control) is INCONCLUSIVE, named in the last line: the host makes the
#     kick cost that (service_sched_rows.py);
#   - every wake of either loaded pong sent its busy CPU a kick
#     (/sys/cpu/<n>/wakes), held on any host;
#   - a round trip with the service on the caller's own CPU takes less than
#     one between two unmarked processes on that CPU (medians);
#   - every row was measured, and the machine powered off cleanly.
#
# The call after 2 ms of quiet is printed beside a forwarded syscall after
# the same quiet, with no limit: a KVM host sleeps the vCPU by then.
#
# The figures are latencies, so the boot needs KVM: under TCG, or with fewer
# host CPUs than the guest has, the limits are printed and not held.
#
# Usage: tools/test_service_sched_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds the boot may take (default 180; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing
# (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CPUS=4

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

. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-180}")

. "$SCRIPT_DIR/os_out.sh"
os_out_build
[ -f "$INITRAMFS_BIN/storeprobe.elf" ] \
    || { echo "FAIL: not in the packaged image: /bin/storeprobe"; exit 1; }

WORK="$(mktemp -d)"
LOG="$WORK/service_sched_boot.log"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$LOG" "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
python3 "$SCRIPT_DIR/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "-- run=/bin/storeprobe" > "$ESP/harland/cmdline"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

echo "--- boot: storeprobe, $CPUS CPUs, $ACCEL (timeout ${TIMEOUT}s); host load $(cut -d' ' -f1-3 /proc/loadavg)"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp "$CPUS" -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs"
qrc=$?

rc=0
fail() { echo "FAIL: $*"; rc=1; }
if [ "$qrc" -eq 124 ]; then
    fail "the boot did not power off within ${TIMEOUT}s"
elif [ "$qrc" -ne 0 ]; then
    fail "QEMU exited $qrc"
fi
if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG"; then
    fail "kernel exception or panic on the serial console"
fi
if grep -aqF "[fault]" "$LOG"; then
    fail "a process faulted: $(grep -aF "[fault]" "$LOG" | head -1 | tr -d '\r')"
fi
grep -aqF "[init] run /bin/storeprobe exited 0" "$LOG" \
    || fail "init's run mode did not report /bin/storeprobe's exit 0"

HOLD=1
[ "$ACCEL" = kvm ] && [ "$(nproc)" -ge "$CPUS" ] || HOLD=0
ROWS="$WORK/rows.txt"
python3 "$SCRIPT_DIR/service_sched_rows.py" --hold "$HOLD" "$LOG" > "$ROWS"
case $? in
    0) unjudged="" ;;
    4) unjudged=$(grep -a "^call under load INCONCLUSIVE: " "$ROWS") ;;
    *) rc=1 ;;
esac
grep -av "^call under load INCONCLUSIVE: " "$ROWS"

[ "$rc" -eq 0 ] || exit "$rc"
echo "PASS: a request to a marked service runs it next"
[ -z "$unjudged" ] || echo "$unjudged"
exit 0
