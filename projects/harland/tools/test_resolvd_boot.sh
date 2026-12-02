#!/bin/bash
# Boot Harland with a slirp user network and resolve through resolvd, the
# ring-3 resolver service, against a hermetic DNS fixture.
#
# The fixture (projects/dns's `fixture`) listens on the host's
# 127.0.0.1:PORT and answers a canned example.test zone; QEMU's user network
# maps the guest's 10.0.2.2 to the host's loopback, so no internet is
# needed. The image's /etc/resolve.toml names 10.0.2.2:PORT as the default
# server. init_interactive starts /bin/resolvd, and the guest runs the
# /test/resolvd_probe client, which reaches resolvd over its resolver
# capability:
#
#   resolvd_probe example.test A      twice: the second is a cache hit
#   resolvd_probe example.test MX
#   resolvd_probe nxdomain.test A     status: the name does not exist
#   resolvd_probe truncated.test A    status: the answer was truncated
#   resolvd_probe example.test A      ten more, one after another: each
#                                     client's exit frees its slot
#   resolvd_probe big.example.test A  40 answers: TC over UDP, whole over TCP
#
# Then /bin/resolvctl adds a split rule sending example.test to a second
# fixture, flushes, resolves, deletes the rule, flushes and resolves again
# (tools/resolvd_session.py has the steps). It checks each answer; this
# script checks from the fixtures' logs that the first saw example.test's A
# question twice (the first lookup, whose repeat is resolvd's cache, and the
# one after the rule is deleted) and the second fixture once (the lookup
# under the rule).
#
# Both NIC lines run: a modern virtio-net and an e1000e, each behind the
# IOMMU, the machines netd's ring-2 exchanges run on (docs/RING2_NET.md).
#
#   bash projects/harland/tools/test_resolvd_boot.sh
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
         "$INITRAMFS_BIN/resolvd.elf" "$INITRAMFS_BIN/resolvctl.elf" "$INITRAMFS_TEST/resolvd_probe.elf" \
         "$INITRAMFS_BIN/rzsh.elf" "$FIXTURE"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# A free host UDP port for the fixture; slirp keeps the same port on the
# guest's 10.0.2.2.
free_port() {
    python3 -I -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()'
}

run_nic() {
    local name="$1" nic_dev="$2"
    local serial="$WORK/$name.log"
    local fixture_log="$WORK/fixture-$name.log"
    local split_log="$WORK/split-$name.log"
    local port split_port
    port=$(free_port) || { echo "FAIL ($name): no free port"; return 1; }
    split_port=$(free_port) || { echo "FAIL ($name): no free port"; return 1; }
    [ "$split_port" != "$port" ] || split_port=$(free_port)

    : > "$serial"
    # The fixture's port is only known now, so each boot gets its own image
    # carrying /etc/resolve.toml.
    printf '[default]\nservers = ["10.0.2.2:%s"]\n' "$port" > "$WORK/resolve-$name.toml"
    python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
        --init init_interactive --file "$WORK/resolve-$name.toml:/etc/resolve.toml" \
        --output "$WORK/initramfs-$name.qcow2" >/dev/null \
        || { echo "FAIL ($name): mkinitramfs failed"; return 1; }
    "$FIXTURE" "$port" >"$fixture_log" 2>&1 &
    local fixture=$!
    "$FIXTURE" "$split_port" >"$split_log" 2>&1 &
    local split=$!
    local i log
    for log in "$fixture_log" "$split_log"; do
        for i in $(seq 1 50); do
            grep -q "fixture: listening" "$log" && break
            sleep 0.1
        done
        if ! grep -q "fixture: listening" "$log"; then
            echo "FAIL ($name): a DNS fixture did not start"
            cat "$log" 2>/dev/null
            kill "$fixture" "$split" 2>/dev/null
            return 1
        fi
    done

    echo "=== Boot ($name): resolvd against the fixture on 127.0.0.1:$port"
    timeout "$TIMEOUT" python3 "$SCRIPT_DIR/resolvd_session.py" \
        "$serial" "$TIMEOUT" "$port" "$split_port" -- \
        qemu-system-x86_64 -machine q35,kernel-irqchip=split -accel "$ACCEL" \
        -cpu Haswell-v1 -smp 4 -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
        -drive "file=$WORK/initramfs-$name.qcow2,format=qcow2,if=none,id=initramfs" \
        -device "$nic_dev" \
        -netdev "user,id=net0"
    local drc=$?
    kill "$fixture" "$split" 2>/dev/null
    wait "$fixture" "$split" 2>/dev/null

    if [ "$drc" -eq 3 ]; then
        setup_error "QEMU could not be started ($name)"
    fi
    local ok=1
    [ "$drc" -eq 0 ] || ok=0
    grep -aq "KERNEL PANIC\|EXCEPTION" "$serial" && ok=0
    for want in "example.test type 15 -> MX" "nxdomain.test type 1 -> NXDOMAIN" \
                "truncated.test type 1 -> TC" \
                "query big.example.test type 1 -> TC" \
                "tcp query big.example.test type 1 -> BIG"; do
        grep -aqF "$want" "$fixture_log" || { echo "FAIL ($name): fixture saw no '$want'"; ok=0; }
    done
    local asked split_asked
    asked=$(grep -acF "fixture: query example.test type 1 -> A" "$fixture_log")
    if [ "$asked" -ne 2 ]; then
        echo "FAIL ($name): fixture saw example.test A $asked times, want 2 (a cache hit, then the lookup after rule del and flush)"
        ok=0
    fi
    split_asked=$(grep -acF "fixture: query example.test type 1 -> A" "$split_log")
    if [ "$split_asked" -ne 1 ]; then
        echo "FAIL ($name): the split fixture saw example.test A $split_asked times, want 1 (the lookup under resolvctl's rule)"
        ok=0
    fi
    if [ "$ok" -eq 0 ]; then
        echo "--- serial (tail, $name) ---"
        tail -n 100 "$serial" 2>/dev/null
        echo "--- fixture ($name) ---"
        cat "$fixture_log" 2>/dev/null
        echo "--- split fixture ($name) ---"
        cat "$split_log" 2>/dev/null
        return 1
    fi
    echo "PASS ($name): resolvd answers A, MX, NXDOMAIN, TC and over TCP, caches, and resolvctl's split rule, flush and reload take effect"
    return 0
}

rc=0
if [ "$NIC" = both ] || [ "$NIC" = virtio ]; then
    run_nic virtio "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" || rc=1
fi
if [ "$NIC" = both ] || [ "$NIC" = e1000e ]; then
    run_nic e1000e "e1000e,netdev=net0,romfile=" || rc=1
fi
[ "$rc" -eq 0 ] && echo "PASS: clients resolve through resolvd on every NIC"
exit "$rc"
