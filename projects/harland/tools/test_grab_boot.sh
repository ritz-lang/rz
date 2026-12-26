#!/bin/bash
# Boot Harland with a slirp user network and run /bin/grab in rzsh against
# projects/grab's hermetic HTTP and HTTPS fixture.
#
# The fixture (projects/grab/test/tls_fixture_server.py) listens on the
# host's 127.0.0.1 on two ports it picks, plain HTTP and TLS; QEMU's user
# network maps the guest's 10.0.2.2 to the host's loopback, so no internet
# is needed. Before the boot this script makes a throwaway CA and a leaf
# issued to 10.0.2.2 with openssl; the fixture serves the leaf and offers the
# CA's bundle at /ca.pem. tools/grab_session.py then types grab commands and
# checks each one's output and exit code: plain HTTP, redirects, gzip,
# --fail, a refused connect, --max-time, --retry, -o, --range and -C resume
# under /tmp, then HTTPS verified against the fetched bundle (which needs the
# guest's wall clock), an http -> https redirect, and an untrusted CA
# refused with 60. Last it runs /test/net_wait_test, which waits on netd the
# way a program with tasks does, and types the lines it asks for: a pipe or a
# typed line ends such a wait, and a task reads the terminal while another
# waits for the fixture's slow reply.
#
#   bash projects/harland/tools/test_grab_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial and fixture logs there
#   NIC=virtio|e1000e         the NIC (default virtio; netd's NIC coverage
#                             is test_tcp_boot.sh's)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
NIC="${NIC:-virtio}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v openssl >/dev/null || setup_error "openssl not found (the fixture's CA and leaf)"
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

# The kernel, loader and staged initramfs are the gate's one OS build,
# consumed read-only.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
FIXTURE="$PROJECTS_DIR/grab/test/tls_fixture_server.py"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/grab.elf" "$INITRAMFS_BIN/rzsh.elf" \
         "$INITRAMFS_TEST/net_wait_test.elf" "$FIXTURE"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
FIXTURE_PID=""
cleanup() {
    [ -n "$FIXTURE_PID" ] && kill "$FIXTURE_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT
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

# A throwaway CA and a leaf for the address the guest dials, the same shape
# as projects/grab/test/test_tls.ritz's.
make_pki() {
    openssl genpkey -algorithm ed25519 -out "$WORK/ca.key" &&
    openssl req -new -x509 -key "$WORK/ca.key" -out "$WORK/ca.pem" \
        -days 2 -subj "/CN=Ritz Grab Boot CA" &&
    openssl genpkey -algorithm ed25519 -out "$WORK/leaf.key" &&
    openssl req -new -key "$WORK/leaf.key" -out "$WORK/leaf.csr" -subj "/CN=10.0.2.2" &&
    openssl x509 -req -in "$WORK/leaf.csr" -CA "$WORK/ca.pem" -CAkey "$WORK/ca.key" \
        -set_serial 1 -out "$WORK/leaf.pem" -days 2
}
make_pki >"$WORK/openssl.log" 2>&1 \
    || { echo "FAIL: openssl could not make the CA and leaf"; cat "$WORK/openssl.log"; exit 1; }

# The fixture outlives the boot's own cap, then exits by itself.
exec 4< <(cd "$PROJECTS_DIR/grab/test" && exec python3 tls_fixture_server.py \
    --cert "$WORK/leaf.pem" --key "$WORK/leaf.key" --ca "$WORK/ca.pem" \
    --lifetime "$((TIMEOUT + 60))" 2>"$WORK/fixture.log")
FIXTURE_PID=$!
HTTP_PORT="" TLS_PORT=""
read -r -t 30 HTTP_PORT <&4
read -r -t 30 TLS_PORT <&4
case "$HTTP_PORT$TLS_PORT" in
    ''|*[!0-9]*) echo "FAIL: the fixture did not print its two ports"
                 cat "$WORK/fixture.log" 2>/dev/null; exit 1 ;;
esac

case "$NIC" in
    virtio) NIC_DEV="virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" ;;
    e1000e) NIC_DEV="e1000e,netdev=net0,romfile=" ;;
    *) setup_error "NIC must be virtio or e1000e, not '$NIC'" ;;
esac

SERIAL="$WORK/serial.log"
: > "$SERIAL"
echo "=== Boot ($NIC): /bin/grab against the fixture on 127.0.0.1:$HTTP_PORT (http), :$TLS_PORT (https)"
timeout "$TIMEOUT" python3 "$SCRIPT_DIR/grab_session.py" \
    "$SERIAL" "$TIMEOUT" "$HTTP_PORT" "$TLS_PORT" -- \
    qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device "$NIC_DEV" \
    -netdev "user,id=net0"
rc=$?

[ "$rc" -eq 3 ] && setup_error "QEMU could not be started"
grep -aq "KERNEL PANIC\|EXCEPTION" "$SERIAL" && rc=1
if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 100 "$SERIAL" 2>/dev/null
    echo "--- fixture ---"
    cat "$WORK/fixture.log" 2>/dev/null
    exit 1
fi
echo "PASS: /bin/grab fetches plain HTTP and verified HTTPS on Harland, with redirects, gzip, retries, resume and its exit codes; a wait on netd hears a pipe and the terminal"
exit 0
