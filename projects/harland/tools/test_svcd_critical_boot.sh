#!/bin/bash
# Boot Harland in mode=services with a storage disk and a root-critical
# service (docs/SUPERVISOR.md 23; manifests in
# svc/test/fixtures/services_critical). /test/critical_probe is both the
# service, root_probe, and critical_check, which asks svcd for what it must
# refuse, swaps root_probe and kills it. The checks:
#
#   - root_probe starts first, from a copy in /run, and critical_check, which
#     is not root-critical, only once init says that storage has settled;
#   - a root-critical manifest whose program is on the pool is refused, and
#     so is another service's that takes root_probe's name;
#   - a stop, a disable, a rollback, a swap without a rehearsal and a restart
#     to another binary are each refused, and root_probe runs on;
#   - it is swapped to two builds on the pool, each deleted there at once;
#     killed in the second's watch window it goes back to the first, whose
#     only copy is in /run;
#   - killed ten times in all, it is back each time, tried every 8 s, and is
#     never failed;
#   - a swap whose copy does not fit in /run is refused before it starts.
#
#   bash projects/harland/tools/test_svcd_critical_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial log there
#   COMPILER=ritz1 ...        which OS image (default ritz1_bootstrap)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$HARLAND_DIR/svc/test/fixtures/services_critical"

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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-200}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/svc.elf" \
         "$INITRAMFS_BIN/svclog.elf" "$INITRAMFS_BIN/svcstore.elf" \
         "$INITRAMFS_TEST/critical_probe.elf" "$INITRAMFS_TEST/hello.elf"; do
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

# Two builds of root_probe: critical_probe's own bytes, and
# the same with a byte after them, which no loader reads, so each has a
# digest and a signature of its own.
python3 "$HARLAND_DIR/tools/pkgkeys.py" dev-root --dir "$WORK/keys" >/dev/null \
    || { echo "FAIL: pkgkeys.py dev-root failed"; exit 1; }
cp "$INITRAMFS_TEST/critical_probe.elf" "$WORK/root_build_1"
{ cat "$INITRAMFS_TEST/critical_probe.elf"; printf '\0'; } > "$WORK/root_build_2"
builds=()
for build in root_build_1 root_build_2; do
    printf 'service = "root_probe"\nsha256 = "%s"\n' "$(sha256sum "$WORK/$build" | cut -d' ' -f1)" >"$WORK/$build.index"
    python3 "$HARLAND_DIR/tools/pkgkeys.py" sign-index --cert "$WORK/keys/release.cert" \
        --signer "file:$WORK/keys/release.key" --index "$WORK/$build.index" --out "$WORK/$build.sig" >/dev/null \
        || { echo "FAIL: pkgkeys.py sign-index $build failed"; exit 1; }
    builds+=(--file "$WORK/$build:/test/$build" --file "$WORK/$build.sig:/test/$build.sig")
done
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --services "$MANIFESTS" --dev-keys "$WORK/keys" "${builds[@]}" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
# Blank: the kernel formats it, and /var is then on its pool.
truncate -s 512M "$WORK/storage.img"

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
echo "=== Boot: mode=services, svcd supervising a root-critical service"
qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device virtio-blk-pci,drive=storage \
    -drive "file=$WORK/storage.img,format=raw,if=none,id=storage" \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aqE "^\[critical_probe\] (done|FAIL)" "$SERIAL" && break
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from critical_check within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""
LOG="$WORK/serial.clean.log"
tr -d '\r' <"$SERIAL" >"$LOG"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0
grep -a "^\[critical_probe\] FAIL" "$LOG"
has "[critical_probe] done" || fail "critical_check did not finish"

# What came first, by the line each is on.
order=$(sed -n \
    -e 's/^\[svcd\] 1 root-critical service(s) first, .*/first/p' \
    -e 's/^\[svcd\] started root_probe pid .* from \/run\/svcd\/bin\/1\/root_probe$/root_probe/p' \
    -e 's/^\[svcd\] passed: storage has settled: supervising 2 service(s)$/settled/p' \
    -e 's/^\[svcd\] started critical_check pid .*/critical_check/p' "$LOG" | paste -sd' ')
[ "$order" = "first root_probe settled critical_check" ] \
    || fail "the boot went '$order', not root_probe from /run, then storage settled, then critical_check"
has "[svcd] refused root_on_pool.toml: a root-critical service's exec must be in RAM: /var/root_on_pool is not" \
    || fail "a root-critical manifest with its program on the pool was not refused"
has "[svcd] refused a manifest of root_probe: root_probe is root-critical, and the image's" \
    || fail "a manifest that takes root_probe's name was not refused"

for verb in stop disable swap restart rollback; do
    has "[svcd] refused: $verb root_probe: it is root-critical: " || fail "a $verb of root_probe was not refused for its class"
done
# Each of the two swaps stops the build it replaces; nothing else does.
stopped=$(grep -ac "^\[svcd\] stopped root_probe" "$LOG")
[ "$stopped" -eq 2 ] || fail "root_probe was stopped $stopped time(s), not once for each swap"
grep -aqE "^\[svcd\] root_probe failed: " "$LOG" && fail "root_probe was failed"

# The builds each start ran: the image's, each swap's, and after the kill in
# the second's watch window the first swap's for good.
has "[svcd] root_probe failed within 30000 ms of its swap: rolling back" || fail "a kill in the watch window did not roll back"
ran=$(sed -n 's/^\[svcd\] started root_probe pid .* from \/run\/svcd\/bin\/\([0-9]*\)\/root_probe$/\1/p' "$LOG" | paste -sd' ')
[ "$ran" = "1 2 3 2 2 2 2 2 2 2 2 2 2" ] || fail "root_probe ran its copies '$ran', not 1, 2, 3 and then 2 ten times"
kills=$(grep -ac "^\[critical_probe\] kill " "$LOG")
[ "$kills" -eq 10 ] || fail "root_probe came back from $kills kill(s), not ten"
waits=$(sed -n 's/^\[svcd\] restarting root_probe in \([0-9]*\) ms$/\1/p' "$LOG")
[ "$(wc -w <<<"$waits")" -eq 9 ] || fail "svcd restarted root_probe after '$(paste -sd' ' <<<"$waits")' ms, not nine times"
longest=$(sort -n <<<"${waits:-0}" | tail -n 1)
[ "$longest" -le 8000 ] || fail "svcd waited past 8 s to try root_probe again"
[ "$longest" -ge 4000 ] || fail "svcd tried root_probe again at once each time, not every 8 s"
grep -aqE "^\[svcd\] refused: swap of root_probe: /var/root_huge: /run has no room for its 4294967296 bytes " "$LOG" \
    || fail "a swap that does not fit in /run was not refused for its room"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, critical_probe, init) ---"
    grep -aE "^\[(svcd|critical_probe|init)\]" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    exit 1
fi
echo "PASS: a root-critical service started from /run before storage settled, and every other once it had"
echo "PASS: it was killed ten times and came back, in the watch window on the build deleted from the pool"
echo "PASS: stopping it, and a swap that does not fit in /run, were refused"
exit 0
