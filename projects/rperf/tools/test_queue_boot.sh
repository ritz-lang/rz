#!/bin/bash
# Tier 2 on QEMU (harland docs/NETWORK_FASTPATH.md section 2): an rperf UDP
# server on a virtio-net queue pair of its own, beside one on netd's stack.
#
# Boots mode=services with a two-pair virtio-net (mq=on, rss=on) on a
# multiqueue tap. svcd starts netd, which brings the NIC up with RSS and
# keeps pair 1 back; rperf_queue (`-s --rr udp --queue -p 5201`, holding
# QUEUE with ASSIGN), which asks netd for the pair; and rperf_stack (`-s
# --rr udp -p 5202`) on netd's stack. The Linux rperf, on the tap's host
# end, measures UDP request/response against the stack server while the
# queue server holds its pair, then against the queue server. The checks:
#
#   - netd granted pair 1 to rperf_queue with 5201 steered to it, and the
#     kernel mapped it;
#   - each client finished its run with every reply, and each server
#     answered exactly the requests its client counted;
#   - the queue server saw no frame for another port (foreign 0), though
#     the stack server's traffic crossed the same NIC while it polled, and
#     made no system call between its first reply and the stop, less the
#     reads of its own counter (steady-state syscalls 0);
#   - no panic, exception or kernel complaint.
#
# A multiqueue tap needs CAP_NET_ADMIN, so the rig (queue_rig.sh) runs in
# a rootless runc container's user and network namespaces: runc is the
# one tool here AppArmor lets an unprivileged user make those with.
#
#   bash projects/rperf/tools/test_queue_boot.sh
#   SKIP_BUILD=1 bash ...     consume the existing out/<compiler>/<profile>/ image
#   KEEP_WORK=DIR ...         keep the serial, client and QEMU logs there
#   RPERF_SECONDS=N ...       each client's run (default 3)
#   RPERF_SIZE=N ...          the request and response size (default 64)
#   OS_PROFILE=release ...    the release image and Linux rperf (matrix.py)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RPERF_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$RPERF_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"
MANIFESTS="$SCRIPT_DIR/fixtures/services_queue"
RPERF_SECONDS="${RPERF_SECONDS:-3}"
RPERF_SIZE="${RPERF_SIZE:-64}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

for tool in qemu-system-x86_64 qemu-img python3 runc busybox ip; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
busybox --list | grep -qx udhcpd || setup_error "busybox has no udhcpd"
[ -c /dev/net/tun ] || setup_error "no /dev/net/tun"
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
# The host end is the Linux build, built with the rest by `./rz build --all`
# (or `./rz build rperf`), not by this script.
HOST_RPERF="$RPERF_DIR/build/$OS_PROFILE/rperf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/svcd.elf" \
         "$INITRAMFS_BIN/netd.elf" "$INITRAMFS_BIN/rperf.elf" "$HOST_RPERF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
CONTAINER="rperf-queue-$$"
cleanup() {
    runc --root "$WORK/runc" kill "$CONTAINER" KILL >/dev/null 2>&1
    runc --root "$WORK/runc" delete --force "$CONTAINER" >/dev/null 2>&1
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

files=()
for m in "$MANIFESTS"/*.toml; do
    files+=(--file "$m:/etc/services/$(basename "$m")")
done
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    "${files[@]}" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "-- mode=services" > "$WORK/esp/harland/cmdline"
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then cp "$p" "$WORK/vars.fd"; break; fi
done

python3 "$SCRIPT_DIR/queue_bundle.py" "$WORK/bundle" "$OVMF_CODE" -- \
    bash "$SCRIPT_DIR/queue_rig.sh" "$WORK" "$TIMEOUT" "$HOST_RPERF" "$RPERF_SECONDS" "$RPERF_SIZE" \
    || { echo "FAIL: could not write the runc bundle"; exit 1; }
echo "=== Boot: mode=services, rperf on its own queue pair beside rperf on netd, ${RPERF_SECONDS}s of UDP rr each"
timeout "$((TIMEOUT + 120))" runc --root "$WORK/runc" run --bundle "$WORK/bundle" "$CONTAINER" \
    >"$WORK/runc.log" 2>&1
rc=$?
if [ "$rc" -ne 0 ] && grep -aqi "unshare\|user namespace\|operation not permitted" "$WORK/runc.log" \
    && [ ! -s "$WORK/serial.log" ]; then
    cat "$WORK/runc.log"
    setup_error "runc could not make the container's namespaces"
fi

tr -d '\r' <"$WORK/serial.log" >"$WORK/serial.clean.log" 2>/dev/null
LOG="$WORK/serial.clean.log"
ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$HARLAND_DIR/tools/kernel_complaints.sh" "$LOG" || ok=0
[ "$rc" -eq 0 ] || fail "the rig did not finish (exit $rc) $(cat "$WORK/rig.log" 2>/dev/null)"

has "[virtio-net] RSS on: 2 queue pairs" || fail "netd did not bring the NIC up with RSS on two pairs"
grep -aqE "^\[netd\] queue: pair 1 to pid [0-9]+, port 5201 steered to it" "$LOG" \
    || fail "netd did not grant pair 1 with 5201 steered to it"
grep -aqE "^(\[ *[0-9.]+\] )?\[queue\] pid [0-9]+ -> pid [0-9]+: [0-9]+ DMA runs, doorbells mapped" "$LOG" \
    || fail "the kernel did not map the pair"
# A client's count: its report's `count N`, or empty without a report.
counted() { sed -n 's/^rperf: rr udp size [0-9]* count \([0-9]*\) .*/\1/p' "$WORK/client-$1.log" 2>/dev/null | tail -n 1; }
queue_count=$(counted 5201)
stack_count=$(counted 5202)
[ -n "$queue_count" ] || fail "the client of the queue server did not report: $(tail -n 3 "$WORK/client-5201.log" 2>/dev/null)"
[ -n "$stack_count" ] || fail "the client of the stack server did not report: $(tail -n 3 "$WORK/client-5202.log" 2>/dev/null)"
served=$(sed -n 's/^rperf: queue served \([0-9]*\), foreign \([0-9]*\), unanswered \([0-9]*\), steady-state syscalls \(-\?[0-9]*\)$/\1 \2 \3 \4/p' "$LOG")
if [ -z "$served" ]; then
    fail "the queue server did not report"
else
    read -r replies foreign unanswered steady <<<"$served"
    [ "$replies" = "$queue_count" ] || fail "the queue server answered $replies, its client counted ${queue_count:-none}"
    [ "$foreign" -eq 0 ] || fail "the queue server saw $foreign frames for other ports"
    [ "$unanswered" -eq 0 ] || fail "the queue server left $unanswered requests with no TX buffer"
    [ "$steady" -eq 0 ] || fail "the queue server made $steady syscalls in the steady state"
fi
stack_served=$(sed -n 's/^rperf: rr server udp count \([0-9]*\)$/\1/p' "$LOG" | tail -n 1)
[ -n "$stack_served" ] && [ "$stack_served" = "$stack_count" ] \
    || fail "the stack server answered ${stack_served:-nothing}, its client counted ${stack_count:-none}"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, netd, queue, rperf, virtio-net, init) ---"
    grep -aE "^\[(svcd|netd|queue|virtio-net|init)\]|^rperf" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- clients, runc, qemu ---"
    cat "$WORK/client-5202.log" "$WORK/client-5201.log" "$WORK/runc.log" 2>/dev/null | tail -n 20
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
grep -ah "^rperf: rr udp" "$WORK/client-5202.log" "$WORK/client-5201.log"
echo "PASS: rperf on its own queue pair answered all $queue_count requests to 5201, saw no other port's frame and made no syscall in the steady state"
echo "PASS: rperf on netd's stack answered all $stack_count requests to 5202 through the same NIC"
exit 0
