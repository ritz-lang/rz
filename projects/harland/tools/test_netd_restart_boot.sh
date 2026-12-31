#!/bin/bash
# Boot Indium in mode=services with a virtio-net NIC and the monorepo:
# svcd starts netd (projects/harland/svc/test/fixtures/services_netd_restart)
# and /test/netd_restart_check beside it. The check builds netd in the
# guest, in the storage disk's copy of the monorepo (tools/work_tree.sh),
# asks `svc restart netd --binary` with the unsigned build, signs it with
# the image's development key (/bin/pkgsign) and asks again. The checks:
#
#   - the netd the guest built is byte for byte the one the host's toolchain
#     builds from the same tree (tools/guest_reference.sh);
#   - svcd refused the unsigned build, naming why, and netd kept running;
#   - svcd restarted netd from its own copy of the signed build;
#   - the TCP connection the check held through the old netd ended with
#     "network service gone" instead of hanging, and the check reattached
#     through libnet's reconnect and fetched over a new connection;
#   - both netds configured a DHCP lease, and grab fetched from the host
#     through the new one;
#   - no panic, exception or fault.
#
# The development chain is made fresh for each boot (mkinitramfs.py
# --dev-keys, which the developer image packs too): its root record goes to
# /etc/keys/dev/, which is what lets svcd trust a DEV chain, and its release
# key and cert to /etc/keys/dev-signer/ for pkgsign. A release ships
# neither.
#
# The host listens on 127.0.0.1:8088, the guest's 10.0.2.2: it holds the
# first connection open and answers every later GET with a short page.
#
#   bash projects/harland/tools/test_netd_restart_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the logs and the host's netd.reference there
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#   BOOT_TIMEOUT=N            seconds the boot may take (default 600; TCG: x4)
#   REQUIRE_KVM=1             without KVM, print SKIP and exit 0 (the guest
#                             build is too slow under TCG for the gate)
#
# Exit: 0 = every check passed (or the REQUIRE_KVM skip); 1 = a check
# failed; 3 = a required tool is missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"
MANIFESTS="$HARLAND_DIR/svc/test/fixtures/services_netd_restart"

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
. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# shellcheck source=SCRIPTDIR/work_tree.sh
. "$HARLAND_DIR/tools/work_tree.sh"
work_tree_need_goliath2
# shellcheck source=SCRIPTDIR/guest_reference.sh
. "$HARLAND_DIR/tools/guest_reference.sh"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/svcd.elf" \
         "$INITRAMFS_BIN/svc.elf" "$INITRAMFS_BIN/pkgsign.elf" "$INITRAMFS_BIN/netd.elf" \
         "$INITRAMFS_BIN/grab.elf" "$INITRAMFS_BIN/rz.elf" "$INITRAMFS_BIN/ritz1.elf" \
         "$INITRAMFS_BIN/rllvm.elf" "$INITRAMFS_BIN/rld.elf" \
         "$INITRAMFS_TEST/netd_restart_check.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
guest_reference_need

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
echo "work: $WORK"
QEMU_PID=""
FIXTURE_PID=""
cleanup() {
    guest_reference_stop
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "$FIXTURE_PID" ] && kill "$FIXTURE_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$WORK/netd.reference" "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

python3 "$PROJECTS_DIR/indium/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/src" \
    > "$WORK/src.log" 2>&1
src_rc=$?
if [ "$src_rc" -ne 0 ]; then
    cat "$WORK/src.log"
    [ "$src_rc" -eq "$EXIT_SETUP" ] && setup_error "src_layer.py could not stage /src/rz"
    echo "FAIL: staging /src/rz failed"
    exit 1
fi

guest_reference_start "$WORK/src/src.tar" "$WORK" projects/harland/system netd debug

files=(
    --file "$SHIM:/lib/ritz_start.o"
    --file "$LINK_SCRIPT:/lib/linker_pie.ld"
    --services "$MANIFESTS"
    --dev-keys "$WORK/keys"
)
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    "${files[@]}" --layer "$WORK/src/src.tar" \
    --output "$WORK/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
printf '%s\n' "-- mode=services" > "$WORK/cmdline"
python3 "$HARLAND_DIR/inventory/esp_image.py" build "$WORK/esp.img" --no-readme --label HARLAND \
    --file "EFI/BOOT/BOOTX64.EFI=$LOADER_EFI" \
    --file "harland/kernel.elf=$KERNEL_ELF" \
    --file "harland/initramfs.tar=$WORK/initramfs.tar" \
    --file "harland/cmdline=$WORK/cmdline" >/dev/null || { echo "FAIL: building the ESP image failed"; exit 1; }
rm -f "$WORK/initramfs.tar"
vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done
# kfs keeps /var and /home on virtio-blk device 1; device 0 is the ESP the
# firmware boots.
work_tree_disk "$WORK/src/src.tar" "$WORK/data.img" 1G || exit 1

python3 - "$WORK/fixture.log" <<'PY' &
import socket, sys
log_path = sys.argv[1]
def log(line):
    with open(log_path, "a") as f:
        f.write(line + "\n")
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    s.bind(("127.0.0.1", 8088))
except OSError as e:
    log("bind failed: %s" % e)
    sys.exit(1)
s.listen(8)
log("listening")
held, _ = s.accept()
log("held the check's connection")
body = b"fetched\n"
resp = (b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body)) + body
while True:
    conn, _ = s.accept()
    data = b""
    while b"\r\n\r\n" not in data and len(data) < 8192:
        chunk = conn.recv(1024)
        if not chunk:
            break
        data += chunk
    conn.sendall(resp)
    conn.close()
    log("answered grab")
PY
FIXTURE_PID=$!
for _ in $(seq 1 25); do
    grep -q listening "$WORK/fixture.log" 2>/dev/null && break
    kill -0 "$FIXTURE_PID" 2>/dev/null || break
    sleep 0.2
done
grep -q listening "$WORK/fixture.log" 2>/dev/null \
    || { echo "FAIL: the host fixture did not listen"; cat "$WORK/fixture.log" 2>/dev/null; exit 1; }

SERIAL="$WORK/serial.log"
: >"$SERIAL"
echo "=== Boot: mode=services, netd rebuilt in the guest and restarted signed, timeout ${TIMEOUT}s"
started=$(date +%s)
qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -vga none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "file=$WORK/esp.img,format=raw,if=none,id=esp" \
    -device virtio-blk-pci,drive=esp,disable-legacy=on,bootindex=0 \
    -drive "file=$WORK/data.img,format=raw,if=none,id=data" \
    -device virtio-blk-pci,drive=data,disable-legacy=on \
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on \
    -netdev user,id=net0 \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for the check's verdict, for QEMU
# to exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aqE "^\[netd_restart\] (done|FAIL)" "$SERIAL" && break
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from netd_restart_check within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
qemu_exited=0
kill -0 "$QEMU_PID" 2>/dev/null || qemu_exited=1
sleep 1
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
qemu_rc=$?
QEMU_PID=""
wall=$(( $(date +%s) - started ))
tr -d '\r' <"$SERIAL" >"$WORK/serial.clean.log"
LOG="$WORK/serial.clean.log"
python3 "$SCRIPT_DIR/lines_whole.py" "$LOG" || exit 1

guest_reference_wait || exit 1

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }

if [ "$qemu_exited" -eq 1 ]; then
    fail "QEMU exited $qemu_rc before the check's verdict"
    tail -n 20 "$WORK/qemu.log" | sed 's/^/  qemu: /'
fi

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
grep -aqF "[fault]" "$LOG" && fail "a process faulted: $(grep -aF "[fault]" "$LOG" | head -1)"
grep -a "^\[netd_restart\] FAIL" "$LOG" | while read -r line; do echo "FAIL: $line"; done
grep -aq "^\[netd_restart\] FAIL" "$LOG" && ok=0
for step in "connected to 10.0.2.2" "built " "elf " "refused unsigned" "signed" \
            "dropped: network service gone" "reconnected and fetched" "restarted" \
            "grab ok" "done"; do
    has "[netd_restart] $step" || fail "the check never logged: $step"
done
grep -aqE "^\[svcd\] refused: a restart of netd: .*netd: .*signature" "$LOG" \
    || fail "svcd did not refuse the unsigned build for its signature"
grep -aqE "^\[svcd\] passed: restarted netd pid [0-9]+ from /run/svcd/bin/1/netd$" "$LOG" \
    || fail "svcd did not restart netd from its copy of the signed build"
grep -aqE "^\[svcd\] started netd pid [0-9]+ job [0-9]+ from /bin/netd$" "$LOG" \
    || fail "svcd never started the image's netd"
guest_reference_verdict "harland/tools/test_netd_restart_boot.sh netd-sha256" "$LOG" || ok=0
configured=$(grep -ac "^\[netd\] configured " "$LOG")
[ "$configured" -ge 2 ] || fail "$configured netd lease(s) configured; want one per netd"
grep -q "answered grab" "$WORK/fixture.log" 2>/dev/null || fail "the host never answered grab"

echo "wall: ${wall}s"
if [ "$ok" -ne 1 ]; then
    echo "--- the log's service lines"
    grep -aE "^\[(svcd|netd|netd_restart|net|init|pkgsign)\]|^svc:" "$LOG" | tail -n 80
    exit 1
fi
grep -aE "^\[(svcd|netd_restart)\]" "$LOG"
echo "PASS: netd rebuilt in the guest, $IDENTICAL, the unsigned build refused, the signed one restarted; connection dropped, lease and grab after"
exit 0
