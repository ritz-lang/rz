#!/bin/bash
# Boot Harland with a slirp user network and run /bin/dig in rzsh against a
# hermetic DNS fixture (AGAST #5123).
#
# The fixture (projects/dns's `fixture`, built Ritz) listens on the host's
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
# NXDOMAIN status, the TC exit 9, the TCP retry of a truncated answer,
# +ignore keeping it, and +tcp. `dig @10.0.2.3 localhost` asks slirp's
# own forwarder; its answer is logged but not required (it needs the host's
# resolver).
#
# Both NIC lines run: a modern virtio-net and an e1000e, each behind the
# IOMMU, the machines netd's ring-2 exchanges run on (docs/RING2_NET.md).
#
#   bash projects/harland/tools/test_dig_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the ELFs the last run built
#   KEEP_WORK=DIR ...         keep the serial and fixture logs there
#   NIC=virtio|e1000e         one NIC (default: both, in turn)
#
# Exit: 0 = every boot passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"
TIMEOUT="${BOOT_TIMEOUT:-300}"
NIC="${NIC:-both}"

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
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done
if [ -z "${ACCEL:-}" ]; then
    if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then ACCEL=kvm; else ACCEL=tcg; fi
fi

# The kernel, loader, staged initramfs and the host DNS fixture are the
# gate's one OS build (AGAST #5062), consumed read-only.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
FIXTURE="$PROJECTS_DIR/dns/build/debug/fixture"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init_interactive.elf" \
         "$INITRAMFS_BIN/dig.elf" "$INITRAMFS_BIN/rzsh.elf" "$FIXTURE"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --init init_interactive --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# A host port free for both UDP and TCP, since the fixture listens on both;
# slirp keeps the same port on the guest's 10.0.2.2.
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
    local port
    port=$(free_port) || { echo "FAIL ($name): no free port"; return 1; }

    : > "$serial"
    "$FIXTURE" "$port" >"$fixture_log" 2>&1 &
    local fixture=$!
    local i
    for i in $(seq 1 50); do
        grep -q "fixture: listening" "$fixture_log" && break
        kill -0 "$fixture" 2>/dev/null || break
        sleep 0.1
    done
    if ! grep -q "fixture: listening" "$fixture_log"; then
        echo "FAIL ($name): the DNS fixture did not start"
        cat "$fixture_log" 2>/dev/null
        kill "$fixture" 2>/dev/null
        return 1
    fi

    echo "=== Boot ($name): /bin/dig against the fixture on 127.0.0.1:$port"
    timeout "$TIMEOUT" python3 "$SCRIPT_DIR/dig_session.py" \
        "$serial" "$TIMEOUT" "$port" -- \
        qemu-system-x86_64 -machine q35,kernel-irqchip=split -accel "$ACCEL" \
        -cpu Haswell-v1 -smp 4 -m 2G \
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
    if [ "$ok" -eq 0 ]; then
        echo "--- serial (tail, $name) ---"
        tail -n 100 "$serial" 2>/dev/null
        echo "--- fixture ($name) ---"
        cat "$fixture_log" 2>/dev/null
        return 1
    fi
    echo "PASS ($name): dig A/MX/PTR/+short/NXDOMAIN/TC/TCP through slirp"
    return 0
}

rc=0
if [ "$NIC" = both ] || [ "$NIC" = virtio ]; then
    run_nic virtio "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" || rc=1
fi
if [ "$NIC" = both ] || [ "$NIC" = e1000e ]; then
    run_nic e1000e "e1000e,netdev=net0,romfile=" || rc=1
fi
[ "$rc" -eq 0 ] && echo "PASS: /bin/dig answers A, MX, PTR, +short, NXDOMAIN, TC and TCP on every NIC"
exit "$rc"
