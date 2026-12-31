#!/bin/bash
# Limits on a job, set from a svcd manifest (docs/SUPERVISOR.md 26.4): one
# boot on one CPU in mode=services, svcd supervising three services of
# /test/limits_probe (projects/harland/svc/test/fixtures/services_limits):
#
#   hog    memory_mib = 32, procs_max = 4
#   spin   three CPU-bound processes in one job
#   check  one CPU-bound process, printing each second its CPU time against
#          spin's job's
#
# The checks:
#
#   - the hog's child that runs past 32 MiB is ended alone, exit 137, with
#     the kernel's "[oom] job <id> at its limit" line, and the hog goes on;
#   - the hog's spawns stop at procs_max with EAGAIN, and the check, in
#     another job, still spawns a program after that;
#   - `svc status hog` while it is full gives its job's mem_max, its four
#     processes and the eater's kill; the hog itself, run past its limit, is
#     ended: svcd says it reached its memory limit, does not restart it
#     (restart = "never"), and `svc status hog` says so;
#   - once the hog has gone, the check's CPU time is at least 70% of spin's
#     whole job's: a share per job, equal weights, gives 100%, where a share
#     per process would give 33%;
#   - spin and check never exit: no other service was touched.
#
#   bash projects/harland/tools/test_job_limits_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial log there
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$HARLAND_DIR/svc/test/fixtures/services_limits"
# The least the check's CPU time may be of spin's job's, in percent.
RATIO_MIN=70
HOG_MAX_BYTES=33554432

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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/svcd.elf" \
         "$INITRAMFS_BIN/svc.elf" "$INITRAMFS_TEST/limits_probe.elf" "$INITRAMFS_TEST/hello.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --services "$MANIFESTS" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "-- mode=services" > "$WORK/esp/harland/cmdline"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

SERIAL="$WORK/serial.log"
: >"$SERIAL"
echo "=== Boot: mode=services, one CPU, svcd supervising hog, spin and check"
qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for the check to finish, for QEMU to
# exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aq "^\[limits_probe\] check done" "$SERIAL" && break
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: the check did not finish within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""
tr -d '\r' <"$SERIAL" >"$WORK/serial.clean.log"
LOG="$WORK/serial.clean.log"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0

has "[init] svcd started" || fail "init did not start svcd"
for svc in hog spin check; do
    has "[svcd] started $svc " || fail "svcd did not start $svc"
done

# The hog's job: "[svcd] started hog pid P job J from ...".
hog_job=$(sed -n 's/^\[svcd\] started hog pid [0-9]* job \([0-9]*\) .*/\1/p' "$LOG" | head -n 1)
[ -n "$hog_job" ] || fail "no job named for the hog"
kills=$(grep -acE "\[oom\] job ${hog_job:-x} at its limit: PID [0-9]+ ended" "$LOG")
[ "$kills" -ge 2 ] || fail "$kills kills at job ${hog_job:-?}'s limit, not the eater's and the hog's"
grep -aqE "^\[limits_probe\] hog child ended 137; hog pid [0-9]+ goes on" "$LOG" \
    || fail "the hog's eater was not ended alone with 137"
has "[limits_probe] hog spawned 3 then EAGAIN" || fail "the hog's spawns did not stop at procs_max 4 with EAGAIN"
has "[limits_probe] check spawned elsewhere, exit 0" || fail "another job could not spawn once the hog was full"
has "[limits_probe] LEAK" && fail "an eater ran past its job's limit"
has "[svcd] hog reached its memory limit" || fail "svcd did not count the hog's end as its memory limit"
# One status of the hog: its lines from `name = "hog"` to the verdict.
status_in() { awk -v state="state = \"$1\"" '/^name = "hog"$/ { body = ""; on = 1 } on { body = body $0 "\n" } /^passed: hog$/ { if (index(body, state)) found = body; on = 0 } END { printf "%s", found }' "$LOG"; }
full=$(status_in ready)
ended=$(status_in failed)
said() { grep -aqxE -- "$2" <<<"$1"; }
for line in 'last_exit = 137' 'last_exit_reason = "memory"' 'last_limit = "memory"'; do
    said "$ended" "$line" || fail "svc status hog, once ended, did not say $line"
done
# While it held procs_max: its job's limit, its four processes, the eater's kill.
for line in 'pid = [0-9]+' "job = ${hog_job:-x}" 'mem_bytes = [0-9]+' "mem_max = $HOG_MAX_BYTES" \
            'cpu_ns = [0-9]+' 'procs = 4' 'oom_kills = 1' 'last_limit = "memory"'; do
    said "$full" "$line" || fail "svc status hog, while full, did not say $line"
done
said "$full" 'last_exit = .*' && fail "svc status hog, in its first run, named a last exit"
has "[svcd] hog exited 137; not restarted" || fail "the hog was restarted or did not end with 137"

lowest=$(sed -n 's/^\[limits_probe\] check lowest ratio \(-\{0,1\}[0-9]*\)%.*/\1/p' "$LOG" | head -n 1)
if [ -z "$lowest" ] || [ "$lowest" -lt 0 ]; then
    fail "the check measured no ratio against spin"
elif [ "$lowest" -lt "$RATIO_MIN" ]; then
    fail "the check had ${lowest}% of spin's three-process job's CPU time, under ${RATIO_MIN}%"
fi
has "[limits_probe] spin with 3 processes" || fail "spin did not start its three processes"
for svc in spin check; do
    grep -aqE "^\[svcd\] $svc exited" "$LOG" && fail "$svc exited: a limit reached past its own job"
done

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, limits_probe, oom, passed) ---"
    grep -aE "^(\[(svcd|limits_probe|oom|init)\]|passed:|refused:)" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    exit 1
fi
echo "PASS: past memory_mib only the faulting process ended, 137, and svc status said memory"
echo "PASS: procs_max refused the hog's spawn with EAGAIN while another job still spawned"
echo "PASS: the check had at least ${lowest}% of a three-process job's CPU time on one CPU"
exit 0
