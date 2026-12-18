#!/bin/bash
# Boot Harland and resolve one name through resolvd under two client profiles
# (docs/DNS.md), then fetch from it by name with the shipped grab.
#
# Two hermetic fixtures (projects/dns's `fixture`, started by
# tools/dns_fixture.sh on ports they pick) listen on the host and
# answer the same example.test A with different addresses. The staged
# /etc/resolve.toml sends the default profile to the first and the `corp`
# profile to the second, so the answer tells which profile resolvd applied.
# The default fixture answers with 10.0.2.2, the host as QEMU's user network
# shows it, where a static HTTP server serves one file:
#
#   resolve example.test                              10.0.2.2   (default)
#   confine --resolver corp -- resolve example.test   192.0.2.2  (corp)
#   confine --no-resolver -- resolve example.test     no resolver capability, exit 2
#   confine --no-resolver -- resolve 10.0.2.2         10.0.2.2   (a literal asks no one)
#   grab http://example.test:PORT/hello               the file, exit 0
#   confine --no-resolver -- grab http://example.test:PORT/hello
#                                                     no resolver capability, exit 6
#
# tools/resolve_session.py types those in rzsh and checks each answer.
#
#   bash projects/harland/tools/test_resolve_boot.sh
#   KEEP_WORK=DIR ...         keep the serial, fixture and config files there
#   NIC=virtio|e1000e         one NIC (default: virtio)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
NIC="${NIC:-virtio}"

# The A answer each profile's fixture gives for example.test. The default's
# is the host, so grab can fetch from the name.
DEFAULT_ANSWER="10.0.2.2"
CORP_ANSWER="192.0.2.2"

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

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
FIXTURE="$PROJECTS_DIR/dns/build/debug/fixture"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/resolvd.elf" "$INITRAMFS_BIN/resolve.elf" \
         "$INITRAMFS_BIN/confine.elf" "$INITRAMFS_BIN/rzsh.elf" \
         "$INITRAMFS_BIN/grab.elf" "$FIXTURE"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
fixtures=()
cleanup() {
    local pid
    for pid in "${fixtures[@]}"; do kill "$pid" 2>/dev/null; done
    [ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$WORK"/resolve.toml "$KEEP_WORK"/ 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT

fixture_start "$WORK/fixture-default.log" "$DEFAULT_ANSWER" || exit 1
fixtures+=("$FIXTURE_PID")
default_port=$FIXTURE_PORT
fixture_start "$WORK/fixture-corp.log" "$CORP_ANSWER" || exit 1
fixtures+=("$FIXTURE_PID")
corp_port=$FIXTURE_PORT

# The file grab fetches by name, served from the host's loopback.
mkdir -p "$WORK/www"
printf 'hello from the host\n' >"$WORK/www/hello"
# Port 0: the kernel picks a free port and the server's banner names it, so
# no other test can take the port between choosing it and binding it.
python3 -I -u -m http.server --bind 127.0.0.1 --directory "$WORK/www" 0 \
    >"$WORK/http.log" 2>&1 &
fixtures+=("$!")
http_port=""
for _ in $(seq 1 50); do
    http_port=$(sed -n 's/^Serving HTTP on .* port \([0-9][0-9]*\) .*/\1/p' \
        "$WORK/http.log" 2>/dev/null | head -n 1)
    [ -n "$http_port" ] && break
    sleep 0.1
done
[ -n "$http_port" ] || { echo "FAIL: the HTTP server did not listen"; cat "$WORK/http.log"; exit 1; }

cat >"$WORK/resolve.toml" <<TOML
[default]
servers = ["10.0.2.2:$default_port"]
tries = 1

[[profile]]
id = 1
name = "corp"
rules = ["example.test"]
servers = ["10.0.2.2:$corp_port"]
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

case "$NIC" in
    virtio) nic_dev="virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" ;;
    e1000e) nic_dev="e1000e,netdev=net0,romfile=" ;;
    *) setup_error "unknown NIC: $NIC" ;;
esac

serial="$WORK/$NIC.log"
: >"$serial"
echo "=== Boot ($NIC): resolve under two profiles (fixtures on $default_port and $corp_port), grab on $http_port"
timeout "$TIMEOUT" python3 "$SCRIPT_DIR/resolve_session.py" \
    "$serial" "$TIMEOUT" "$DEFAULT_ANSWER" "$CORP_ANSWER" "$http_port" -- \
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
drc=$?
[ "$drc" -eq 3 ] && setup_error "QEMU could not be started"

ok=1
[ "$drc" -eq 0 ] || ok=0
grep -aq "KERNEL PANIC\|EXCEPTION" "$serial" && ok=0
grep -aqF "example.test type 1 -> A" "$WORK/fixture-default.log" \
    || { echo "FAIL: the default profile's fixture was never asked"; ok=0; }
grep -aqF "example.test type 1 -> A" "$WORK/fixture-corp.log" \
    || { echo "FAIL: the corp profile's fixture was never asked"; ok=0; }
grep -aqF "GET /hello" "$WORK/http.log" \
    || { echo "FAIL: grab never reached the host's HTTP server"; ok=0; }
if [ "$ok" -eq 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 100 "$serial" 2>/dev/null
    echo "--- fixtures ---"
    cat "$WORK"/fixture-*.log "$WORK"/http.log 2>/dev/null
    exit 1
fi
echo "PASS: resolve answers per profile through resolvd; no capability is NoResolver"
echo "PASS: grab fetches from a name resolvd resolves; without the capability it says so"
exit 0
