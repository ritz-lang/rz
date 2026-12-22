#!/bin/bash
# Boot Harland with a slirp user network and resolve through resolvd, the
# ring-3 resolver service, against a hermetic DNS fixture.
#
# The fixture (projects/dns's `fixture`, started by tools/dns_fixture.sh)
# listens on a host port it picks, 127.0.0.1:PORT, and answers a canned
# example.test zone; QEMU's user network maps the guest's 10.0.2.2 to the
# host's loopback, so no internet is needed. The image's /etc/resolve.toml
# names 10.0.2.2:PORT as the default server. init's shell mode starts
# /bin/resolvd, and the guest runs the /test/resolvd_probe client, which
# reaches resolvd over its resolver capability:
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
# A fixture that does not start says how: its exit status and log, or that
# it was silent for the boot cap (FIXTURE_START_TIMEOUT overrides it).
#
# netd must configure its link (and on e1000e report link-up), and the
# kernel must never restart it. mode=shell also starts svcd, whose netd
# takes the NIC over with a control page; the kernel's netd never claims
# one.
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
. "$SCRIPT_DIR/accel.sh"
. "$SCRIPT_DIR/dns_fixture.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

# The kernel, loader, staged initramfs and the host DNS fixture are the
# gate's one OS build, consumed read-only.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
FIXTURE="$PROJECTS_DIR/dns/build/debug/fixture"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/resolvd.elf" "$INITRAMFS_BIN/resolvctl.elf" "$INITRAMFS_TEST/resolvd_probe.elf" \
         "$INITRAMFS_BIN/rzsh.elf" "$FIXTURE"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# services-log=console: the lines of svcd's netd on the serial log, beside
# the kernel's netd's, for the control-page count below.
printf '%s\n' "-- mode=shell services-log=console" > "$WORK/esp/harland/cmdline"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

run_nic() {
    local name="$1" nic_dev="$2"
    local serial="$WORK/$name.log"
    local fixture_log="$WORK/fixture-$name.log"
    local split_log="$WORK/split-$name.log"
    local fixture split port split_port

    # Each boot's image carries /etc/resolve.toml naming the fixture's port,
    # so the fixtures start first.
    fixture_start "$fixture_log" || { echo "FAIL ($name): the DNS fixture did not start"; return 1; }
    fixture=$FIXTURE_PID
    port=$FIXTURE_PORT
    if ! fixture_start "$split_log"; then
        echo "FAIL ($name): the split DNS fixture did not start"
        kill "$fixture" 2>/dev/null
        wait "$fixture" 2>/dev/null
        return 1
    fi
    split=$FIXTURE_PID
    split_port=$FIXTURE_PORT

    : > "$serial"
    printf '[default]\nservers = ["10.0.2.2:%s"]\n' "$port" > "$WORK/resolve-$name.toml"
    if ! python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
        --file "$WORK/resolve-$name.toml:/etc/resolve.toml" \
        --output "$WORK/initramfs-$name.qcow2" >/dev/null; then
        echo "FAIL ($name): mkinitramfs failed"
        kill "$fixture" "$split" 2>/dev/null
        wait "$fixture" "$split" 2>/dev/null
        return 1
    fi

    echo "=== Boot ($name): resolvd against the fixture on 127.0.0.1:$port"
    timeout "$TIMEOUT" python3 "$SCRIPT_DIR/resolvd_session.py" \
        "$serial" "$TIMEOUT" "$port" "$split_port" -- \
        qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
        -smp 4 -m 2G \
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
    # The kernel starts netd without svcd, so with no control page: it must
    # bring its link up, configure through it, and die of nothing but svcd's
    # takeover (status 137, told to exit).
    # Taking an SHM seed for a control page it was not given revokes its
    # link page, and its first link write faults. virtio-net logs its link
    # only when it changes, so a link already up at probe prints nothing;
    # e1000e logs it at link-up, the moment the fault struck.
    if [ "$name" = e1000e ] && ! grep -aq "\] link up" "$serial"; then
        echo "FAIL ($name): netd never reported link up"
        ok=0
    fi
    grep -aqF "[netd] configured" "$serial" || { echo "FAIL ($name): netd never configured its link"; ok=0; }
    if grep -aE "\[net\] netd pid [0-9]+ died" "$serial" | grep -vqF "(status 137)"; then
        echo "FAIL ($name): netd died of itself:"
        grep -aE "\[net\] netd pid [0-9]+ died|\[fault\]" "$serial" | head -3
        ok=0
    fi
    # Each control page is a netd svcd started: one per start at most.
    pages=$(grep -acF "[netd] control page from svcd" "$serial")
    starts=$(grep -acF "[svcd] started netd pid" "$serial")
    if [ "$pages" -gt "$starts" ]; then
        echo "FAIL ($name): the kernel's netd took a control page svcd never named"
        ok=0
    fi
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
