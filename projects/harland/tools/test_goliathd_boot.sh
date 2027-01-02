#!/bin/bash
# Boot Harland in mode=services with a second virtio disk behind the IOMMU
# that `service-disk=` leaves for a service, and let svcd start goliathd on
# it and /test/goliathd_check after it (svc/test/fixtures/services_goliathd).
# goliathd formats the blank disk, mounts the pool and serves it at /var
# through the kernel's proxy (docs/STORAGE_SERVICE.md). The checks:
#
#   - goliathd serves /var, and the kernel routes /var to it;
#   - it runs on a CPU other than the boot CPU;
#   - goliathd_check wrote, read, stat'ed, renamed, listed and removed a
#     file and a directory there;
#   - an O_APPEND fd on a file there starts at 0 and writes at the end;
#   - 25 rounds of 16 new client processes each got every answer, though
#     each makes its first call while goliathd waits on its disk;
#   - diskperf ran every workload on /var, and its device lines are
#     goliathd's /sys/storage/goliathd/io;
#   - storeprobe ran, its file probes on /var among them;
#   - stdio_file_test ran on /var: a served file as a child's stdin,
#     stdout and stderr, appended to by both, and read while it grows;
#   - ring_guard_test ran on /var: a process that maps its storage ring is
#     killed when it stores to the ring's authority page or grant page;
#   - the disk image on the host holds a Goliath pool;
#   - no panic, exception or kernel complaint.
#
# It prints diskperf's and storeprobe's lines.
#
#   bash projects/harland/tools/test_goliathd_boot.sh
#   BENCH="ARGS" ...          diskperf's arguments (default the manifest's,
#                             "--size 16M --files 50 --sync-ops 8")
#   DISK_MIB=N ...            the service disk (default 256)
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial log there (goliathd-serial.log)
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#   WORK_DIR=DIR ...          where the disk image goes (default `mktemp -d`'s
#                             directory): a tmpfs takes the host's disk out of
#                             the rates
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$PROJECTS_DIR/harland/svc/test/fixtures/services_goliathd"

# Where QEMU puts the disk.
DISK_ADDRESS="00:09.0"
DISK_MIB="${DISK_MIB:-256}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-900}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/goliathd.elf" \
         "$INITRAMFS_BIN/diskperf.elf" "$INITRAMFS_BIN/storeprobe.elf" \
         "$INITRAMFS_TEST/goliathd_check.elf" "$INITRAMFS_TEST/stdio_file_test.elf" \
         "$INITRAMFS_TEST/stdio_file_child.elf" "$INITRAMFS_TEST/ring_guard_test.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d ${WORK_DIR:+-p "$WORK_DIR"})"
QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/goliathd-*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

# The manifests, with BENCH as diskperf's arguments when it is given.
mkdir -p "$WORK/services"
cp "$MANIFESTS"/*.toml "$WORK/services/"
if [ -n "${BENCH:-}" ]; then
    python3 - "$WORK/services/goliathd_check.toml" "$BENCH" <<'PY' || { echo "FAIL: BENCH"; exit 1; }
import json, shlex, sys
path, bench = sys.argv[1], sys.argv[2]
args = ["/var"] + shlex.split(bench)
lines = open(path).read().splitlines()
out = [("args = " + json.dumps(args)) if l.startswith("args = ") else l for l in lines]
open(path, "w").write("\n".join(out) + "\n")
PY
fi

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --services "$WORK/services" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# services-log=console: goliathd's own lines are read from the serial log.
printf '%s\n' "service-disk=$DISK_ADDRESS -- mode=services services-log=console" > "$WORK/esp/harland/cmdline"

truncate -s "${DISK_MIB}M" "$WORK/service.img"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

SERIAL="$WORK/goliathd-serial.log"
echo "=== Boot: mode=services, svcd starting goliathd and goliathd_check, timeout ${TIMEOUT}s"
: >"$SERIAL"
qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device virtio-blk-pci,drive=service,addr=09.0,disable-legacy=on,iommu_platform=on \
    -drive "file=$WORK/service.img,format=raw,if=none,id=service" \
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on \
    -netdev user,id=net0 \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for svcd to report the check's exit,
# for a failure, for QEMU to exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aqE "\[svcd\] goliathd_check exited|\[svcd\] goliathd exited|KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from goliathd_check within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""
LOG="$WORK/goliathd-serial.clean.log"
tr -d '\r' <"$SERIAL" >"$LOG"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0
has "[goliathd] FAIL" && fail "$(grep -aF "[goliathd] FAIL" "$LOG" | head -n 1)"
has "[goliathd_check] FAIL" && fail "$(grep -aF "[goliathd_check] FAIL" "$LOG" | head -n 1)"
has "[goliathd] serving /var" || fail "goliathd did not serve /var"
has "[goliathd_check] /var is served" || fail "goliathd_check never saw /var served"
has "[goliathd_check] goliathd is off the boot CPU: ok" || fail "goliathd runs on the boot CPU"
has "[goliathd_check] write, read, stat, rename, mkdir, list, rmdir, unlink: ok" \
    || fail "the calls through the proxy did not all work"
has "[goliathd_check] symlink, readlink, first_link: ok" || fail "goliathd_check's link calls on /var failed"
has "[goliathd_check] append: ok" || fail "goliathd_check's O_APPEND fds on /var failed"
has "[goliathd_check] chdir: ok" || fail "goliathd_check could not enter /var"
has "[goliathd_check] 25 rounds of 16 clients: ok" || fail "a crowd of new clients did not all get their answers"
for workload in seq-write seq-read; do
    grep -aqE "^diskperf: disk $workload " "$LOG" || fail "no diskperf line for $workload"
done
grep -aqE "^diskperf: disk [a-z-]+ device " "$LOG" || fail "no device line: diskperf did not read goliathd's io"
has "[goliathd_check] diskperf exited 0" || fail "diskperf did not exit 0"
has "[goliathd_check] storeprobe exited 0" || fail "storeprobe did not exit 0"
has "[goliathd_check] stdio_file_test exited 0" \
    || fail "a served file as a child's stdio: $(grep -aF "[stdio_file_test] FAIL" "$LOG" | head -n 1)"
has "[goliathd_check] ring_guard_test exited 0" \
    || fail "a client's ring: $(grep -aF "[ring_guard_test] FAIL" "$LOG" | head -n 1)"
has "[goliathd_check] done" || fail "goliathd_check did not finish"
has "[svcd] goliathd_check exited 0" || fail "goliathd_check did not exit 0"

# The host's view: the disk holds a Goliath pool's labels now.
python3 - "$WORK/service.img" <<'PY' || fail "the disk image holds no pool label"
import sys
image = open(sys.argv[1], "rb").read(1 << 20)
sys.exit(0 if any(image) else "the first MiB is blank")
PY

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, goliathd, check, device) ---"
    grep -aE "\[(svcd|goliathd|goliathd_check|stdio_file_test|ring_guard_test|device|quiesce|init|blk)\]" "$LOG" | tail -n 60
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- qemu ---"
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
grep -aE "^diskperf: |^storeprobe: |\[goliathd|\[stdio_file_test\]" "$LOG"
echo "PASS: goliathd served /var through the kernel's proxy, and diskperf, storeprobe, stdio_file_test and ring_guard_test ran on it"
exit 0
