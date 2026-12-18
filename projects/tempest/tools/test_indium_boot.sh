#!/bin/bash
# Boot the Indium shell image on QEMU's user network and run /bin/tempest-dump
# from rzsh against tempest's hermetic page server on the host.
#
# test/page_server.py (the server the hosted tests fetch from) listens on the
# host's 127.0.0.1, the guest's 10.0.2.2. projects/dns's fixture answers
# example.test with 10.0.2.2 and the staged /etc/resolve.toml points
# resolvd's default profile at it, so the guest dumps a page by name.
# tools/dump_session.py types the commands and checks each one's output and
# exit code:
#
#   tempest-dump http://example.test:PORT/moved       the page's dump, 0
#   tempest-dump http://example.test:PORT/missing     HTTP 404, exit 1
#   confine --no-resolver -- tempest-dump ...         no resolver capability, 1
#
#   bash projects/tempest/tools/test_indium_boot.sh
#   SKIP_BUILD=1 bash ...     consume the existing out/<compiler>/<profile>/ image
#   KEEP_WORK=DIR ...         keep the serial and fixture logs there
#   BOOT_TIMEOUT=N            seconds the boot may take (default 300)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEMPEST_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$TEMPEST_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"

# What the DNS fixture answers for example.test: the host, as slirp shows it.
HOST_ADDRESS="10.0.2.2"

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
. "$HARLAND_DIR/tools/accel.sh"
. "$HARLAND_DIR/tools/dns_fixture.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# The DNS fixture is the Linux build, built with the rest by `./rz build
# --all` (or `./rz build dns`), not by this script.
FIXTURE="$PROJECTS_DIR/dns/build/debug/fixture"
PAGE_SERVER="$TEMPEST_DIR/test/page_server.py"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/rzsh.elf" "$INITRAMFS_BIN/resolvd.elf" \
         "$INITRAMFS_BIN/confine.elf" "$INITRAMFS_BIN/tempest-dump.elf" \
         "$FIXTURE" "$PAGE_SERVER"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
servers=()
cleanup() {
    local pid
    for pid in "${servers[@]}"; do kill "$pid" 2>/dev/null; done
    [ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT

fixture_start "$WORK/tempest-dns.log" "$HOST_ADDRESS" || exit 1
servers+=("$FIXTURE_PID")
dns_port=$FIXTURE_PORT

# The page server outlives the boot's own cap, then exits by itself.
exec 4< <(exec python3 -I "$PAGE_SERVER" --lifetime "$((TIMEOUT + 60))" 2>"$WORK/tempest-pages.log")
servers+=("$!")
page_port=""
read -r -t 30 page_port <&4
case "$page_port" in
    ''|*[!0-9]*) echo "FAIL: the page server did not print its port"
                 cat "$WORK/tempest-pages.log" 2>/dev/null; exit 1 ;;
esac

cat >"$WORK/resolve.toml" <<TOML
[default]
servers = ["$HOST_ADDRESS:$dns_port"]
tries = 1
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

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

SERIAL="$WORK/tempest-indium.log"
: > "$SERIAL"
echo "=== Boot: /bin/tempest-dump from rzsh, pages on $page_port, DNS on $dns_port"
timeout "$TIMEOUT" python3 "$SCRIPT_DIR/dump_session.py" \
    "$SERIAL" "$TIMEOUT" "$page_port" -- \
    qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -netdev "user,id=net0"
rc=$?

[ "$rc" -eq 3 ] && setup_error "QEMU could not be started"
grep -aq "KERNEL PANIC\|EXCEPTION" "$SERIAL" && rc=1
grep -aqF "example.test type 1 -> A" "$WORK/tempest-dns.log" \
    || { echo "FAIL: resolvd never asked the DNS fixture for example.test"; rc=1; }
if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 100 "$SERIAL" 2>/dev/null
    echo "--- fixtures ---"
    cat "$WORK/tempest-dns.log" "$WORK/tempest-pages.log" 2>/dev/null
    echo "FAIL: /bin/tempest-dump on Indium"
    exit 1
fi
echo "PASS: /bin/tempest-dump on Indium dumps a page fetched by a name resolvd resolves"
exit 0
