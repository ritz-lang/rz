#!/bin/bash
# DNS on Harland, end to end (docs/DNS.md): boot on fakelan's
# hermetic LAN and exercise the resolver a user sees.
#
# fakelan (projects/fakelan) is the guest's whole network: its DHCP lease
# names DNS server 10.0.2.3, each of its DNS servers 10.0.2.3-.6 answers an
# A query with its own address plus 100, and every LAN address answers ping.
# The staged /etc/resolve.toml has no [default], so the default servers are
# the lease's; it sends split.test to 10.0.2.6 and gives profile `corp`
# (id 1) only corp.test, served by 10.0.2.5. The answer to each lookup
# names the server that gave it; dns_acceptance_session.py checks:
#
#   resolvctl status            default servers are the lease's 10.0.2.3; corp (id 1)
#   resolve host.test           10.0.2.103   the DHCP default
#   resolve www.split.test      10.0.2.106   the split rule
#   confine corp: www.corp.test 10.0.2.105   the profile's own server
#   confine corp: host.test     refused      outside the profile
#   ping -c 1 host.test         a reply from 10.0.2.103
#   ping nxdomain.test          Name or service not known, exit 2
#   resolve renew.lease.test    fakelan moves the lease to 10.0.2.4; after
#                               the guest renews, status and answers follow it
#
#   bash projects/harland/tools/test_dns_acceptance_boot.sh
#   KEEP_WORK=DIR ...         keep the serial, fakelan and config files there
#   NICS="virtio e1000e"      the NICs to boot on, one boot each (the default)
#
# Exit: 0 = every check passed on every NIC; 1 = a check failed; 3 = a
# required tool is missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
NICS="${NICS:-virtio e1000e}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
qemu-system-x86_64 -netdev help 2>/dev/null | grep -qx dgram \
    || setup_error "this QEMU has no dgram netdev (QEMU 7.2 or later)"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done
. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
FAKELAN="$PROJECTS_DIR/fakelan/build/debug/fakelan"
if [ "${SKIP_BUILD:-0}" != "1" ]; then
    (cd "$PROJECTS_DIR/.." && ./rz build fakelan >/dev/null) || { echo "FAIL: fakelan did not build"; exit 1; }
fi
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/resolvd.elf" "$INITRAMFS_BIN/resolve.elf" \
         "$INITRAMFS_BIN/resolvctl.elf" "$INITRAMFS_BIN/confine.elf" \
         "$INITRAMFS_BIN/ping.elf" "$INITRAMFS_BIN/rzsh.elf" "$FAKELAN"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
lan_pid=""
cleanup() {
    [ -n "$lan_pid" ] && kill "$lan_pid" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" \
        && cp "$WORK"/*.log "$WORK"/resolve.toml "$KEEP_WORK"/ 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT

# A free host UDP port on the loopback.
free_port() {
    python3 -I -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()'
}

# Start a fresh fakelan on `listen` for a guest on `guest`, logging to `log`;
# fail when it does not report it is listening within five seconds.
start_lan() {
    local listen="$1" guest="$2" log="$3"
    "$FAKELAN" "$listen" "$guest" >"$log" 2>&1 &
    lan_pid="$!"
    local _
    for _ in $(seq 1 50); do
        grep -q "fakelan: listening" "$log" && return 0
        kill -0 "$lan_pid" 2>/dev/null || break
        sleep 0.1
    done
    echo "FAIL: fakelan on $listen did not start"
    cat "$log" 2>/dev/null
    return 1
}

stop_lan() {
    [ -n "$lan_pid" ] && kill "$lan_pid" 2>/dev/null && wait "$lan_pid" 2>/dev/null
    lan_pid=""
}

cat >"$WORK/resolve.toml" <<'TOML'
# No [default]: the default servers are the DHCP lease's.

[[rule]]
suffix = "split.test"
servers = ["10.0.2.6"]

[[profile]]
id = 1
name = "corp"
rules = ["corp.test"]
servers = ["10.0.2.5"]
TOML

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$WORK/resolve.toml:/etc/resolve.toml" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# services-log=console: svcd's netd's lines on the serial log, where the
# session waits for its `[netd] configured` lease line.
printf '%s\n' "-- mode=shell services-log=console" > "$WORK/esp/harland/cmdline"

# Boot once on `nic` against a fresh fakelan, so each boot starts from the
# first lease. Returns 0 when every check passed.
boot_on() {
    local nic="$1" nic_dev
    case "$nic" in
        virtio) nic_dev="virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" ;;
        e1000e) nic_dev="e1000e,netdev=net0,romfile=" ;;
        *) setup_error "unknown NIC: $nic" ;;
    esac
    local listen guest
    listen=$(free_port) || { echo "FAIL: no free port"; return 1; }
    guest=$(free_port) || { echo "FAIL: no free port"; return 1; }
    local lan_log="$WORK/fakelan-$nic.log"
    start_lan "$listen" "$guest" "$lan_log" || return 1

    local vars=()
    if [ -n "$OVMF_VARS" ]; then
        cp "$OVMF_VARS" "$WORK/vars-$nic.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars-$nic.fd")
    fi
    local serial="$WORK/$nic.log"
    : >"$serial"
    echo "=== Boot ($nic): DNS acceptance on fakelan ($listen <-> $guest)"
    timeout "$TIMEOUT" python3 "$SCRIPT_DIR/dns_acceptance_session.py" \
        "$serial" "$TIMEOUT" -- \
        qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
        -smp 4 -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
        -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        -device "$nic_dev" \
        -netdev "dgram,id=net0,local.type=inet,local.host=127.0.0.1,local.port=$guest,remote.type=inet,remote.host=127.0.0.1,remote.port=$listen"
    local drc=$?
    stop_lan
    [ "$drc" -eq 3 ] && setup_error "QEMU could not be started"

    local ok=1
    [ "$drc" -eq 0 ] || ok=0
    grep -aq "KERNEL PANIC\|EXCEPTION" "$serial" && ok=0
    # The guest's lookups went over the LAN, not around it.
    grep -aqF "dns 10.0.2.3 host.test" "$lan_log" \
        || { echo "FAIL ($nic): the lease's server 10.0.2.3 was never asked"; ok=0; }
    grep -aqF "(lease dns now 10.0.2.4)" "$lan_log" \
        || { echo "FAIL ($nic): the lease change was never triggered"; ok=0; }
    if [ "$ok" -eq 0 ]; then
        echo "--- serial ($nic, tail) ---"
        tail -n 100 "$serial" 2>/dev/null
        echo "--- fakelan ($nic, tail) ---"
        tail -n 40 "$lan_log" 2>/dev/null
        return 1
    fi
    echo "PASS ($nic): DHCP default, split rule, profile, ping by name and lease change"
    return 0
}

rc=0
for nic in $NICS; do
    boot_on "$nic" || rc=1
done
exit "$rc"
