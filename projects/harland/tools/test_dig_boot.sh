#!/bin/bash
# Boot Harland with a slirp user network and run /bin/dig in rzsh against a
# hermetic DNS fixture.
#
# The fixture (projects/dns's `fixture`, built Ritz, started by
# tools/dns_fixture.sh on a port it picks) listens on the host's
# 127.0.0.1:PORT over UDP and TCP and answers a canned example.test zone:
# A, MX, PTR, NXDOMAIN, a truncated answer, and big.example.test, whose 40 A
# records come truncated over UDP and whole over TCP. QEMU's user network
# maps the guest's 10.0.2.2 to the host's loopback, so no internet is
# needed. The guest runs:
#
#   dig @10.0.2.2 -p PORT example.test A
#   dig @10.0.2.2 -p PORT example.test MX
#   dig @10.0.2.2 -p PORT -x 10.0.2.2
#   dig @10.0.2.2 -p PORT +short example.test A
#   dig @10.0.2.2 -p PORT nxdomain.test A
#   dig @10.0.2.2 -p PORT truncated.test A
#   dig @10.0.2.2 -p PORT big.example.test A
#   dig @10.0.2.2 -p PORT +ignore big.example.test A
#   dig @10.0.2.2 -p PORT +tcp example.test A
#
# and tools/dig_session.py checks each section, +short's one-line form, the
# NXDOMAIN status, the tc flag of an answer still truncated over TCP, the TCP
# retry of a truncated answer, +ignore keeping it, and +tcp. `dig @10.0.2.3
# localhost` asks slirp's own forwarder; its answer is logged but not
# required (it needs the host's resolver).
#
# slirp offers IPv6 by default, and when the host has IPv6 loopback the fixture
# also answers UDP on [::1]:PORT, which the guest reaches at fec0::2. The
# guest then runs `dig @fec0::2 -p PORT example.test AAAA` and must get
# 2001:db8::5eed over IPv6; slirp's IPv6 forwarder fec0::3 is asked too,
# logged and not required.
#
# A last boot puts the guest on fakelan (projects/fakelan), a hermetic LAN
# over QEMU's dgram netdev whose DHCP lease names DNS server 10.0.2.3, and
# runs `dig example.test` and `dig +short example.test` with no @server:
# dig must ask the lease's server, which answers 10.0.2.103.
#
# Both NIC lines run: a modern virtio-net and an e1000e, each behind the
# IOMMU, the machines netd's ring-2 exchanges run on (docs/RING2_NET.md).
#
#   bash projects/harland/tools/test_dig_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the ELFs the last run built
#   KEEP_WORK=DIR ...         keep the serial and fixture logs there
#   NIC=virtio|e1000e         one NIC (default: both, in turn; the lease
#                             boot runs on the first)
#
# Exit: 0 = every boot passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"
NIC="${NIC:-both}"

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
. "$SCRIPT_DIR/dns_fixture.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

# The kernel, loader, staged initramfs and the host DNS fixture are the
# gate's one OS build, consumed read-only.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
FIXTURE="$PROJECTS_DIR/dns/build/debug/fixture"
# fakelan is a host tool, built with the rest by `./rz build --all` (or
# `./rz build fakelan`), not by this script.
FAKELAN="$PROJECTS_DIR/fakelan/build/debug/fakelan"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/dig.elf" "$INITRAMFS_BIN/rzsh.elf" "$FIXTURE" "$FAKELAN"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# services-log=console: svcd's netd's lines on the serial log, where the
# session waits for its `[netd] configured` lease line.
printf '%s\n' "-- mode=shell services-log=console" > "$WORK/esp/harland/cmdline"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# A host port free for both UDP and TCP, for fakelan's two ends.
free_port() {
    python3 -I -c 'import socket
for _ in range(100):
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    u.bind(("127.0.0.1", 0))
    port = u.getsockname()[1]
    t = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        t.bind(("127.0.0.1", port))
    except OSError:
        continue
    finally:
        t.close()
        u.close()
    print(port)
    break
else:
    raise SystemExit(1)'
}

run_nic() {
    local name="$1" nic_dev="$2"
    local serial="$WORK/$name.log"
    local fixture_log="$WORK/fixture-$name.log"
    : > "$serial"
    fixture_start "$fixture_log" || { echo "FAIL ($name): the DNS fixture did not start"; return 1; }
    local fixture=$FIXTURE_PID port=$FIXTURE_PORT

    # The fixture answers on [::1] too when the host has IPv6 loopback; the
    # guest then also asks it over IPv6, at slirp's fec0::2.
    local v6=0
    grep -aqF "fixture: also on [::1]:$port over UDP" "$fixture_log" && v6=1
    [ "$v6" -eq 1 ] || echo "INFO ($name): the host has no IPv6 loopback; dig over IPv6 is not asked"

    echo "=== Boot ($name): /bin/dig against the fixture on 127.0.0.1:$port"
    DIG_V6_FIXTURE=$v6 timeout "$TIMEOUT" python3 "$SCRIPT_DIR/dig_session.py" \
        "$serial" "$TIMEOUT" "$port" -- \
        qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
        -smp 4 -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
        -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        -device "$nic_dev" \
        -netdev "user,id=net0"
    local drc=$?
    kill "$fixture" 2>/dev/null
    wait "$fixture" 2>/dev/null

    if [ "$drc" -eq 3 ]; then
        setup_error "QEMU could not be started ($name)"
    fi
    local ok=1
    [ "$drc" -eq 0 ] || ok=0
    grep -aq "KERNEL PANIC\|EXCEPTION" "$serial" && ok=0
    for want in "example.test type 1 -> A" "example.test type 15 -> MX" \
                "in-addr.arpa type 12 -> PTR" "nxdomain.test type 1 -> NXDOMAIN" \
                "truncated.test type 1 -> TC" \
                "query big.example.test type 1 -> TC" \
                "tcp query big.example.test type 1 -> BIG" \
                "tcp query example.test type 1 -> A"; do
        grep -aqF "$want" "$fixture_log" || { echo "FAIL ($name): fixture saw no '$want'"; ok=0; }
    done
    if [ "$v6" -eq 1 ]; then
        grep -aqF "example.test type 28 -> AAAA" "$fixture_log" \
            || { echo "FAIL ($name): fixture saw no AAAA query over IPv6"; ok=0; }
    fi
    if [ "$ok" -eq 0 ]; then
        echo "--- serial (tail, $name) ---"
        tail -n 100 "$serial" 2>/dev/null
        echo "--- fixture ($name) ---"
        cat "$fixture_log" 2>/dev/null
        return 1
    fi
    echo "PASS ($name): dig A/MX/PTR/+short/NXDOMAIN/TC/TCP through slirp, AAAA over IPv6 when the host has it"
    return 0
}

# Boot on fakelan with `nic_dev` and run dig with no @server. Returns 0 when
# the lease's server answered.
run_lease() {
    local name="lease-$1" nic_dev="$2"
    local serial="$WORK/$name.log"
    local lan_log="$WORK/fakelan-$1.log"
    local listen guest
    listen=$(free_port) || { echo "FAIL ($name): no free port"; return 1; }
    guest=$(free_port) || { echo "FAIL ($name): no free port"; return 1; }

    : > "$serial"
    "$FAKELAN" "$listen" "$guest" >"$lan_log" 2>&1 &
    local lan=$!
    local i
    for i in $(seq 1 50); do
        grep -q "fakelan: listening" "$lan_log" && break
        kill -0 "$lan" 2>/dev/null || break
        sleep 0.1
    done
    if ! grep -q "fakelan: listening" "$lan_log"; then
        echo "FAIL ($name): fakelan did not start"
        cat "$lan_log" 2>/dev/null
        kill "$lan" 2>/dev/null
        return 1
    fi

    echo "=== Boot ($name): /bin/dig with no @server on fakelan ($listen <-> $guest)"
    timeout "$TIMEOUT" python3 "$SCRIPT_DIR/dig_session.py" \
        "$serial" "$TIMEOUT" lease -- \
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
    kill "$lan" 2>/dev/null
    wait "$lan" 2>/dev/null

    if [ "$drc" -eq 3 ]; then
        setup_error "QEMU could not be started ($name)"
    fi
    local ok=1
    [ "$drc" -eq 0 ] || ok=0
    grep -aq "KERNEL PANIC\|EXCEPTION" "$serial" && ok=0
    grep -aqF "dns 10.0.2.3 example.test" "$lan_log" \
        || { echo "FAIL ($name): the lease's server 10.0.2.3 was never asked"; ok=0; }
    if [ "$ok" -eq 0 ]; then
        echo "--- serial (tail, $name) ---"
        tail -n 100 "$serial" 2>/dev/null
        echo "--- fakelan ($name) ---"
        tail -n 40 "$lan_log" 2>/dev/null
        return 1
    fi
    echo "PASS ($name): dig with no @server asked the lease's 10.0.2.3"
    return 0
}

VIRTIO_DEV="virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on"
E1000E_DEV="e1000e,netdev=net0,romfile="

rc=0
if [ "$NIC" = both ] || [ "$NIC" = virtio ]; then
    run_nic virtio "$VIRTIO_DEV" || rc=1
fi
if [ "$NIC" = both ] || [ "$NIC" = e1000e ]; then
    run_nic e1000e "$E1000E_DEV" || rc=1
fi
if [ "$NIC" = e1000e ]; then
    run_lease e1000e "$E1000E_DEV" || rc=1
else
    run_lease virtio "$VIRTIO_DEV" || rc=1
fi
[ "$rc" -eq 0 ] && echo "PASS: /bin/dig answers A, MX, PTR, +short, NXDOMAIN, TC and TCP on every NIC, and asks the lease's server unprompted"
exit "$rc"
