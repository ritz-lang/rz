#!/bin/bash
# Boot the developer image in mode=shell, mode=prism and mode=prism-v2, one
# machine each, and show svcd supervising the image's own services in every
# one: init starts svcd beside the mode (src/init_svcd.ritz,
# start_services_beside), svcd starts netd from the image's manifest
# (projects/indium/services/netd.toml), and a supervised netd killed is
# restarted. The image is packed as the Makefile packs the developer image
# (mkinitramfs.py's default /etc/services and --dev-keys), plus one test
# manifest beside the shipped one: /test/netd_check (harland
# svc/test/fixtures/services_net/netd_check.toml), which pings QEMU's
# gateway through netd, kills it, and pings through the netd svcd restarts.
# The checks, for each mode:
#
#   - the image carries the shipped manifests and the development chain;
#   - init started svcd, which supervises both services;
#   - svcd started netd twice, with two pids, and logged the restart;
#   - netd_check's pings were answered before and after the kill;
#   - resolvd, whose netd each takeover and kill retires, serves again on
#     the netd svcd started last;
#   - the kernel did not restart netd itself: svcd owns it;
#   - no panic, exception or kernel complaint.
#
#   bash projects/indium/tools/test_dev_services_boot.sh
#   SKIP_BUILD=1 bash ...       reuse the OS image the last build made
#   MODES="shell prism" ...     boot only these modes
#   KEEP_WORK=DIR ...           keep each mode's serial log there
#   COMPILER=ritz1 ...          which OS image (default ritz1)
#   BOOT_TIMEOUT=N              seconds each boot may take (default 300; TCG: x4)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$INDIUM_DIR/.." && pwd)"
HARLAND_DIR="$PROJECTS_DIR/harland"
CHECK_MANIFEST="$HARLAND_DIR/svc/test/fixtures/services_net/netd_check.toml"
MODES="${MODES:-shell prism prism-v2}"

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
. "$HARLAND_DIR/tools/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/svcd.elf" \
         "$INITRAMFS_BIN/netd.elf" "$INITRAMFS_TEST/netd_check.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
PIDS=()
cleanup() {
    for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --dev-keys "$WORK/keys" --file "$CHECK_MANIFEST:/etc/services/netd_check.toml" \
    --output "$WORK/initramfs.tar" >"$WORK/mkinitramfs.log" 2>&1 \
    || { cat "$WORK/mkinitramfs.log"; echo "FAIL: mkinitramfs failed"; exit 1; }

ok=1
fail() { echo "FAIL: $*"; ok=0; }

# The image: the shipped manifests byte for byte, and the dev chain.
listing="$(tar -tf "$WORK/initramfs.tar")"
for m in "$INDIUM_DIR"/services/*.toml; do
    tar -xOf "$WORK/initramfs.tar" "./etc/services/$(basename "$m")" 2>/dev/null | cmp -s - "$m" \
        || fail "the image does not ship $(basename "$m") at /etc/services"
done
for k in etc/keys/dev/root.pub etc/keys/dev-signer/release.cert etc/keys/dev-signer/release.key; do
    grep -qx "./$k" <<<"$listing" || fail "the image lacks /$k"
done
qemu-img convert -f raw -O qcow2 "$WORK/initramfs.tar" "$WORK/initramfs.qcow2" \
    || { echo "FAIL: qemu-img convert failed"; exit 1; }

# True when resolvd, in serial log $1, served again after it last lost netd:
# it reattached to the netd running now. resolvd's own lines say so in order;
# svcd's `started netd` can land after the new netd is already served, so it
# is not read. A service's line may follow the shell's prompt on its line, so
# neither is anchored.
serving_on_last_netd() {
    awk '/\[resolvd\] netd.s exchange was retired/ { serving = 0 } /\[resolvd\] serving/ { serving = 1 }
         END { exit !serving }' "$1"
}

# One machine in `mode`, its serial log at $WORK/<mode>.log; returns once
# netd_check has its verdict and resolvd serves on the last netd, QEMU
# exits, or the boot cap passes.
boot() {
    local mode="$1"
    local dir="$WORK/$mode"
    mkdir -p "$dir/esp/EFI/BOOT" "$dir/esp/harland"
    cp "$LOADER_EFI" "$dir/esp/EFI/BOOT/BOOTX64.EFI"
    cp "$KERNEL_ELF" "$dir/esp/harland/kernel.elf"
    # services-log=console: svcd's and netd_check's lines on the serial log
    # these checks read, not in their logs alone.
    printf '%s\n' "-- mode=$mode services-log=console" > "$dir/esp/harland/cmdline"
    local vars=()
    for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
        if [ -f "$p" ]; then
            cp "$p" "$dir/vars.fd"
            vars=(-drive "if=pflash,format=raw,file=$dir/vars.fd")
            break
        fi
    done
    qemu-img create -q -f qcow2 -b "$WORK/initramfs.qcow2" -F qcow2 "$dir/initramfs.qcow2"
    local serial="$WORK/$mode.raw"
    : >"$serial"
    qemu-system-x86_64 -audio none \
        -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
        -smp 4 -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$dir/esp" \
        -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
        -drive "file=$dir/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on \
        -netdev user,id=net0 \
        -serial "file:$serial" >"$WORK/$mode.qemu.log" 2>&1 &
    local qemu=$!
    local waited=0
    while kill -0 "$qemu" 2>/dev/null; do
        grep -aqE "\[netd_check\] FAIL" "$serial" && break
        grep -aqE "\[netd_check\] done" "$serial" && serving_on_last_netd "$serial" && break
        grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$serial" && break
        [ "$waited" -ge "$TIMEOUT" ] && break
        sleep 1
        waited=$((waited + 1))
    done
    # One more second, so the lines svcd writes after the verdict are on the log.
    sleep 1
    kill "$qemu" 2>/dev/null
    wait "$qemu" 2>/dev/null
    tr -d '\r' <"$serial" >"$WORK/$mode.log"
}

echo "=== Boot: ${MODES}, svcd supervising the image's services, timeout ${TIMEOUT}s each"
for mode in $MODES; do
    boot "$mode" &
    PIDS+=($!)
done
wait "${PIDS[@]}"
PIDS=()

# The checks on one mode's serial log.
check_mode() {
    local mode="$1"
    local log="$WORK/$mode.log"
    local mode_ok=1
    mfail() { echo "FAIL: mode=$mode: $*"; mode_ok=0; }
    has() { grep -aqF -- "$1" "$log"; }

    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$log" && mfail "kernel exception or panic"
    bash "$HARLAND_DIR/tools/kernel_complaints.sh" "$log" || mfail "a kernel complaint"
    has "[init] svcd started" || mfail "init did not start svcd"
    has "[svcd] supervising 9 service(s)" || mfail "svcd does not supervise the image's authd, netd, resolvd, sshd, updated, updatefetch, update-check, wifid and netd_check"
    if [ "$mode" = prism-v2 ]; then
        has "[svcd] authd is ready" || mfail "svcd does not run authd where people log in"
    else
        has "[svcd] authd is not started: nobody logs in" || mfail "svcd starts authd where nobody logs in"
    fi
    has "[svcd] sshd is disabled" || mfail "svcd does not leave sshd to be asked for"
    has "[netd_check] done" || mfail "netd_check gave no verdict"
    grep -a "\[netd_check\] FAIL" "$log" | while read -r line; do echo "FAIL: mode=$mode: $line"; done
    has "[netd_check] FAIL" && mode_ok=0
    local pids
    mapfile -t pids < <(sed -n 's/.*\[svcd\] started netd pid \([0-9]*\) .*/\1/p' "$log")
    if [ "${#pids[@]}" -lt 2 ]; then
        mfail "svcd started netd ${#pids[@]} time(s), not twice"
    elif [ "${pids[0]}" = "${pids[1]}" ]; then
        mfail "the restarted netd has the first one's pid (${pids[0]})"
    fi
    has "[netd_check] ping 10.0.2.2 ok (netd pid" || mfail "no echo reply through the first netd"
    has "[netd_check] killed netd pid" || mfail "netd_check did not kill netd"
    has "[svcd] restarting netd" || mfail "svcd did not restart netd"
    has "[netd_check] ping 10.0.2.2 ok after restart (netd pid" || mfail "no echo reply through the restarted netd"
    serving_on_last_netd "$log" || mfail "resolvd is not serving on the netd svcd started last"
    if [ "$mode_ok" -eq 0 ]; then
        echo "--- mode=$mode serial (svcd, netd, netd_check, net, init) ---"
        grep -aE "^\[(svcd|netd|netd_check|net|init|init_prism)\]" "$log" | tail -n 60
        echo "--- mode=$mode serial (tail) ---"
        tail -n 30 "$log"
        return 1
    fi
    echo "PASS: mode=$mode: svcd restarted the netd netd_check killed (pids ${pids[0]}, ${pids[1]})"
}

for mode in $MODES; do
    check_mode "$mode" || ok=0
done

if [ "$ok" -eq 0 ]; then
    exit 1
fi
echo "PASS: the developer image runs svcd on its own services in: $MODES"
exit 0
