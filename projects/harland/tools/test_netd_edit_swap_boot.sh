#!/bin/bash
# Boot the developer image in mode=shell with sshd on and the storage disk's
# copy of the monorepo (tools/work_tree.sh), and take netd through the whole
# loop inside it (docs/NETD_LIVE_SWAP.md section 7): on the serial console,
# edit NETD_VERSION in Buddhafinger,
# `rz build --release` netd, sign it with the image's development key,
# rehearse it and `svc swap netd --binary` it, while the host's OpenSSH
# client holds a session on the guest's sshd that answers a `date` every
# 100 ms. tools/netd_edit_session.py types it all and holds the ssh session;
# its header names each check. Here:
#
#   - svcd swapped netd live, one to four times (netd_edit_session.py says
#     when it repeats), from its own copy of the build, and
#     never restarted it;
#   - the blackout svcd logged, less CPU 0's steal inside it, is under the
#     20 ms budget when the swap's CPUs ran at speed, or INCONCLUSIVE when
#     none did (blackout_judge.py, host_speed.sh);
#   - no panic, exception, fault or kernel complaint.
#
#   bash projects/harland/tools/test_netd_edit_swap_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial log there
#   NET_DUMP=FILE ...         capture the guest's frames there (pcap)
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#   BOOT_TIMEOUT=N            seconds each command may take (default 600; TCG: x4)
#   REQUIRE_KVM=1             without KVM, print SKIP and exit 0 (the guest
#                             build is too slow under TCG for the gate)
#
# The host adduser is authd's own build, which the gate makes with every
# other package before its boots.
#
# Exit: 0 = every check passed (or the REQUIRE_KVM skip); 1 = a check
# failed; 3 = a required tool is missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"
ADDUSER="$PROJECTS_DIR/authd/build/debug/adduser"
ACCOUNT=indium
BUDGET_US=20000

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

for tool in qemu-system-x86_64 python3 git ssh ssh-keygen; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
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
. "$SCRIPT_DIR/host_speed.sh"
[ "$ACCEL" = kvm ] && host_speed_build
# shellcheck source=SCRIPTDIR/work_tree.sh
. "$HARLAND_DIR/tools/work_tree.sh"
work_tree_need_goliath2
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/svcd.elf" \
         "$INITRAMFS_BIN/svc.elf" "$INITRAMFS_BIN/pkgsign.elf" "$INITRAMFS_BIN/netd.elf" \
         "$INITRAMFS_BIN/sshd.elf" "$INITRAMFS_BIN/rzsh.elf" "$INITRAMFS_BIN/buddhafinger.elf" \
         "$INITRAMFS_BIN/rz.elf" "$INITRAMFS_BIN/ritz1.elf" "$INITRAMFS_BIN/rllvm.elf" \
         "$INITRAMFS_BIN/rld.elf" "$ADDUSER"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
SHIM="$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld"
[ -f "$SHIM" ] || setup_error "runtime shim not built: $SHIM (build the ritz1 Harland ELF first)"
[ -f "$LINK_SCRIPT" ] || setup_error "linker script not found: $LINK_SCRIPT"

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
cleanup() {
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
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

mkdir -p "$WORK/authd" "$WORK/ssh-keys"
printf '%s\n' "$ACCOUNT" | "$ADDUSER" --store "$WORK/authd" "$ACCOUNT" >/dev/null \
    || { echo "FAIL: adduser could not make the $ACCOUNT account"; exit 1; }
ssh-keygen -q -t ed25519 -N "" -C edit-swap -f "$WORK/key" || setup_error "ssh-keygen failed"
# init copies it into the account's home, which is on the storage disk.
cp "$WORK/key.pub" "$WORK/ssh-keys/$ACCOUNT"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$SHIM:/lib/ritz_start.o" --file "$LINK_SCRIPT:/lib/linker_pie.ld" \
    --dev-keys "$WORK/keys" --dir "$WORK/authd:/etc/authd" --dir "$WORK/ssh-keys:/etc/sshd/authorized_keys" \
    --layer "$WORK/src/src.tar" --output "$WORK/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
printf '%s\n' "-- mode=shell sshd=on services-log=console" > "$WORK/cmdline"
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

PORT=$(python3 -I -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')

# The host's speed, for the judge, before the guest loads it.
[ "$ACCEL" = kvm ] && host_speed_read
LOG="$WORK/serial.log"
echo "=== Boot: mode=shell sshd=on, netd edited, built and swapped live in the guest, guest port 22 at 127.0.0.1:$PORT"
started=$(date +%s)
# NET_DUMP: every frame between the guest's NIC and QEMU's user network, as
# a pcap, to tell a lost frame from a slow host in the ssh session's gaps.
dump=()
[ -n "${NET_DUMP:-}" ] && dump=(-object "filter-dump,id=dump0,netdev=net0,file=$NET_DUMP")
HOST_TICKS="${HOST_TICKS:-}" python3 "$SCRIPT_DIR/netd_edit_session.py" "$LOG" "$TIMEOUT" "$PORT" "$ACCOUNT" "$WORK/key" -- \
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
    -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:$PORT-:22" "${dump[@]}"
rc=$?
[ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
echo "wall: $(( $(date +%s) - started ))s"
python3 "$SCRIPT_DIR/lines_whole.py" "$LOG" || rc=1

fail() { echo "FAIL: $*"; rc=1; }
# The console carries the shell's prompt too, so a service's line may not
# start its line.
count() { tr -d '\r' <"$LOG" 2>/dev/null | grep -acE "$1"; }
# count, of what the services wrote: a kernel line that landed inside one of
# their lines is taken out of it.
service_count() {
    tr -d '\r' <"$LOG" 2>/dev/null \
        | sed -zE 's/([^\n])\[ *[0-9]+\.[0-9]{6}\] [^\n]*\n/\1/g' | grep -acE "$1"
}

[ "$(count 'KERNEL PANIC|!!! EXCEPTION !!!')" -eq 0 ] || fail "kernel exception or panic"
[ "$(count '\[fault\]')" -eq 0 ] || fail "a process faulted: $(grep -aF "[fault]" "$LOG" | head -1)"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || rc=1
# Once, again up to twice when svcd left a blackout unjudged, and once more
# when the ssh gap around a swap at speed was over (netd_edit_session.py).
swaps=$(service_count '\[svcd\] passed: swap of netd to .*/build/release/netd \(rehearsed\): live from /run/svcd/bin/[0-9]+/netd, blackout')
[ "$swaps" -ge 1 ] && [ "$swaps" -le 4 ] \
    || fail "svcd did not swap netd live, once or up to three times again, to its copy of the rehearsed build"
[ "$(service_count '\[svcd\] started netd pid')" -eq 1 ] || fail "svcd did not start netd exactly once"
[ "$(service_count '\[svcd\] (restarting netd|netd exited)|\[netd\] (not adopted|adopt failed)')" -eq 0 ] \
    || fail "netd was restarted, or did not adopt its predecessor's state"
blackout=$(tr -d '\r' <"$LOG" 2>/dev/null | sed -nE 's/.*\[svcd\] swapped netd .*: blackout ([0-9]+) us.*/\1/p' | head -1)
# The budget: met, missed, or not judged when no swap's CPUs ran at speed.
budget_said=""
if [ "$ACCEL" = kvm ]; then
    python3 "$SCRIPT_DIR/blackout_judge.py" "$LOG" "$BUDGET_US" "$HOST_TICKS" "$HOST_NOTE"
    case $? in
        0) ;;
        4) budget_said=" (budget INCONCLUSIVE)" ;;
        *) fail "the blackout is over the budget" ;;
    esac
fi

if [ "$rc" -ne 0 ]; then
    echo "--- serial (services) ---"
    tr -d '\r' <"$LOG" 2>/dev/null | grep -aE "\[(svcd|netd|net|init|resolvd)\]|sshd:" | tail -n 60
    echo "--- serial (tail) ---"
    tail -c 2000 "$LOG" 2>/dev/null | tr -d '\r'
    exit 1
fi
echo "PASS: netd edited, built, signed, rehearsed and swapped live inside Indium in a $blackout us blackout$budget_said; the ssh session stayed up"
exit 0
