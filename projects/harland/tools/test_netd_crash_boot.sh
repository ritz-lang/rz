#!/bin/bash
# Boot the Indium shell image and crash its netd (docs/NETD_LIVE_SWAP.md
# section 5): once with an rperf stream and an ssh session open through it,
# then over and over. tools/netd_crash_session.py types the commands and
# makes the checks: svcd restarts netd, rperf completes a new stream, ssh
# reports the drop and a new one works, valet and sshd serve on through the
# next netd; a netd that keeps crashing is
# restarted after longer and longer waits, then given up on with a logged
# reason until `svc restart netd`. Besides:
#
#   - no process faulted: a client that kept using a dead netd's rings would;
#   - each killed netd's NIC reset was read back before the next one got it.
#
# svcd supervises the image's own netd.toml, and beside it the fixture
# services_netd_crash: the service that may kill netd, when the shell asks.
# ssh talks to a throwaway sshd on the host (projects/ssh/test/harness).
#
#   bash projects/harland/tools/test_netd_crash_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial and sshd logs there
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#   BOOT_TIMEOUT=N            seconds the boot may take (default 300)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR); 77 = OpenSSH is absent (SKIP, never a pass).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"

EXIT_SETUP=3
EXIT_SKIP=77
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
         "$INITRAMFS_BIN/svc.elf" "$INITRAMFS_BIN/netd.elf" "$INITRAMFS_BIN/rzsh.elf" \
         "$INITRAMFS_BIN/rperf.elf" "$INITRAMFS_BIN/ssh.elf" \
         "$INITRAMFS_TEST/netd_crasher.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
SSHD_PID=""
cleanup() {
    [ -n "$SSHD_PID" ] && { kill "$SSHD_PID" 2>/dev/null; wait "$SSHD_PID" 2>/dev/null; }
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

python3 -I "$PROJECTS_DIR/ssh/test/harness/harness.py" serve --workdir "$WORK/sshd" \
    >"$WORK/sshd-harness.log" 2>&1 &
SSHD_PID=$!
for _ in $(seq 1 200); do
    grep -q '^READY' "$WORK/sshd-harness.log" && break
    if ! kill -0 "$SSHD_PID" 2>/dev/null; then
        wait "$SSHD_PID"
        rc=$?
        SSHD_PID=""
        cat "$WORK/sshd-harness.log"
        [ "$rc" -eq "$EXIT_SKIP" ] && exit "$EXIT_SKIP"
        echo "FAIL: the hermetic sshd did not start"
        exit 1
    fi
    sleep 0.1
done
grep -q '^READY' "$WORK/sshd-harness.log" || { echo "FAIL: the hermetic sshd never listened"; exit 1; }
field() { awk -v k="$1" '$1 == k {print $2; exit}' "$WORK/sshd-harness.log"; }

# What the open ssh session runs on the host: a line every 200 ms, for at
# most two minutes, so nothing outlives the test.
cat >"$WORK/ticker" <<'SH'
#!/bin/sh
i=0
while [ "$i" -lt 600 ]; do i=$((i + 1)); echo "ssh-tick $i"; sleep 0.2; done
SH
chmod +x "$WORK/ticker"

mkdir -p "$WORK/services"
cp "$PROJECTS_DIR"/indium/services/{netd,resolvd}.toml "$HARLAND_DIR"/svc/test/fixtures/services_netd_crash/*.toml \
    "$WORK/services/" || setup_error "the service manifests are missing"

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$SCRIPT_DIR/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$(field KEY):/keys/id_ed25519" --services "$WORK/services" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "-- mode=shell services-log=console" > "$WORK/esp/harland/cmdline"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

SERIAL="$WORK/netd-crash.log"
: >"$SERIAL"
echo "=== Boot: netd killed under rperf and ssh, then until svcd gives up, timeout ${TIMEOUT}s"
timeout "$TIMEOUT" python3 "$SCRIPT_DIR/netd_crash_session.py" \
    "$SERIAL" "$TIMEOUT" "$(field PORT)" "$(field USER)" "$WORK/ticker" -- \
    qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on
rc=$?
[ "$rc" -eq 3 ] && setup_error "QEMU could not be started"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
[ "$rc" -eq 0 ] || ok=0
[ "$rc" -eq 124 ] && fail "the session did not end within ${TIMEOUT}s"
grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$SERIAL" || ok=0
grep -aF "[fault]" "$SERIAL" | head -3
grep -aqF "[fault]" "$SERIAL" && fail "a process faulted"
# Every netd that died, the kernel's first one included, had the NIC reset
# under it, and each one svcd started was given it only after that.
resets=$(grep -acE "\[quiesce\] pid [0-9]+ status 0" "$SERIAL")
taken=$(grep -acE "\[device\] nic -> pid [0-9]+: a new owner, its reset checked" "$SERIAL")
[ "$resets" -ge "$taken" ] && [ "$taken" -ge 2 ] \
    || fail "$taken netds took the NIC after $resets confirmed resets"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, netd, net, device, init) ---"
    tr -d '\r' <"$SERIAL" | grep -aE "\[(svcd|netd|net|device|quiesce|init|resolvd|fault)\]|^(rperf|ssh):" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$SERIAL"
    exit 1
fi
echo "PASS: netd's crash was recovered by svcd, its clients reconnected, and a crash loop ended"
exit 0
