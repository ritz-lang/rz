#!/bin/bash
# Boot Harland and clone the whole rz monorepo with /bin/deckard into /home,
# over verified HTTPS, then check the checkout against git's own clone of the
# same server, path by path: bytes, type, mode and symlink target.
#
# projects/deckard/tools/monorepo_mirror.sh makes a bare mirror of the commit
# under test (a fetch over the pack protocol, as a remote would pack it) and
# serves it with `git http-backend` over TLS on the host's loopback; the
# guest's 10.0.2.2 reaches it through QEMU's user network and dials it as
# git.corp.test, a name only its resolver knows (projects/dns's fixture,
# tools/dns_fixture.sh), under a throwaway CA the guest fetches with grab.
# The guest's /home is a Goliath pool on a blank second disk sized for the
# clone, so the checkout lives in the persistent tree, not in RAM.
# tools/deckard_monorepo_session.py types the commands and checks each one,
# then reports the clone's wall time and the memory it took, from the
# kernel's own counters (/sys/mem/free_pages and /sys/mem/low_water).
#
#   bash projects/harland/tools/test_deckard_monorepo_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial and server logs there
#   COMMIT=<rev> ...          clone that commit (default HEAD)
#   GUEST_MEM=2G ...          the guest's RAM (default 2G)
#   STORAGE_SIZE=4G ...       the /home disk, sparse (default 4G)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"
COMMIT="${COMMIT:-HEAD}"
GUEST_MEM="${GUEST_MEM:-2G}"
STORAGE_SIZE="${STORAGE_SIZE:-4G}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v openssl >/dev/null || setup_error "openssl not found (the server's CA and leaf)"
command -v git >/dev/null || setup_error "git not found (the mirror and the reference clone)"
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
. "$PROJECTS_DIR/deckard/tools/monorepo_mirror.sh"
accel_setup
# One command's limit, and the clone's and the whole-tree checks' own.
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")
CLONE_TIMEOUT=$(accel_timeout "${CLONE_TIMEOUT:-3600}")
TOTAL_TIMEOUT=$((TIMEOUT + 4 * CLONE_TIMEOUT))

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
FIXTURE="$PROJECTS_DIR/dns/build/debug/fixture"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/deckard.elf" \
         "$INITRAMFS_BIN/grab.elf" "$INITRAMFS_BIN/resolvd.elf" "$INITRAMFS_BIN/sha256sum.elf" \
         "$INITRAMFS_BIN/stat.elf" "$INITRAMFS_BIN/find.elf" "$INITRAMFS_BIN/ritzgrep.elf" \
         "$INITRAMFS_BIN/rzsh.elf" "$FIXTURE"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
SERVER_PIDS=()
cleanup() {
    monorepo_stop
    for pid in "${SERVER_PIDS[@]}"; do kill "$pid" 2>/dev/null; done
    [ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland" "$WORK/files"

fixture_start "$WORK/dns.log" 10.0.2.2 || { echo "FAIL: the DNS fixture did not start"; exit 1; }
SERVER_PIDS+=("$FIXTURE_PID")
printf '[default]\nservers = ["10.0.2.2:%s"]\n' "$FIXTURE_PORT" > "$WORK/resolve.toml"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$WORK/resolve.toml:/etc/resolve.toml" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "-- mode=shell services-log=console" > "$WORK/esp/harland/cmdline"
qemu-img create -q -f raw "$WORK/storage.raw" "$STORAGE_SIZE" || { echo "FAIL: qemu-img create failed"; exit 1; }

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# The mirror, and git's own clone of it: the reference. Harland has no
# umask (a file gets the mode it is created with), so git's checkout is made
# under umask 0, where its modes are the ones a checkout on the guest makes.
make_reference() {
    export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
    umask 0
    monorepo_mirror "$WORK/served" "$ROOT_DIR" "$COMMIT" &&
    git clone -q --no-local "$WORK/served/rz.git" "$WORK/reference"
}
make_reference >"$WORK/mirror.log" 2>&1 || { echo "FAIL: could not mirror $COMMIT"; cat "$WORK/mirror.log"; exit 1; }
echo "=== mirror: $(git -C "$WORK/served/rz.git" rev-parse main), $(du -sm "$WORK/served/rz.git/objects" | cut -f1) MiB of objects"

make_pki() {
    printf 'subjectAltName = DNS:git.corp.test\n' > "$WORK/leaf.ext" &&
    openssl genpkey -algorithm ed25519 -out "$WORK/ca.key" &&
    openssl req -new -x509 -key "$WORK/ca.key" -out "$WORK/files/ca.pem" \
        -days 2 -subj "/CN=Ritz Deckard Monorepo CA" &&
    openssl genpkey -algorithm ed25519 -out "$WORK/leaf.key" &&
    openssl req -new -key "$WORK/leaf.key" -out "$WORK/leaf.csr" -subj "/CN=git.corp.test" &&
    openssl x509 -req -in "$WORK/leaf.csr" -CA "$WORK/files/ca.pem" -CAkey "$WORK/ca.key" \
        -set_serial 1 -extfile "$WORK/leaf.ext" -out "$WORK/leaf.pem" -days 2
}
make_pki >"$WORK/openssl.log" 2>&1 \
    || { echo "FAIL: openssl could not make the CA and leaf"; cat "$WORK/openssl.log"; exit 1; }

LIFETIME=$((TOTAL_TIMEOUT + 60))
monorepo_serve "$WORK/served" "$LIFETIME" --tls "$WORK/leaf.pem" "$WORK/leaf.key" \
    || { echo "FAIL: the mirror's server did not start"; exit 1; }
TLS_PORT="$MIRROR_PORT"
exec {files_fd}< <(exec python3 "$SCRIPT_DIR/static_server.py" "$WORK/files" "$LIFETIME" 2>"$WORK/files.log")
SERVER_PIDS+=("$!")
FILES_PORT=""
read -r -t 30 FILES_PORT <&"$files_fd"
case "$FILES_PORT" in ''|*[!0-9]*) echo "FAIL: the files server did not print its port"; exit 1 ;; esac

SERIAL="$WORK/serial.log"
: > "$SERIAL"
echo "=== Boot (-m $GUEST_MEM, /home on $STORAGE_SIZE, $ACCEL): deckard clone https://git.corp.test:$TLS_PORT/rz.git /home/rz"
timeout "$TOTAL_TIMEOUT" python3 "$SCRIPT_DIR/deckard_monorepo_session.py" \
    "$SERIAL" "$TIMEOUT" "$CLONE_TIMEOUT" "$TLS_PORT" "$FILES_PORT" "$WORK/reference" "$WORK/files" -- \
    qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m "$GUEST_MEM" \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device virtio-blk-pci,drive=storage,disable-legacy=on \
    -drive "file=$WORK/storage.raw,format=raw,if=none,id=storage" \
    -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -netdev "user,id=net0"
rc=$?

[ "$rc" -eq 3 ] && setup_error "QEMU could not be started"
[ "$rc" -eq 124 ] && echo "FAIL: the session did not finish within ${TOTAL_TIMEOUT}s"
grep -aq "KERNEL PANIC\|EXCEPTION" "$SERIAL" && { echo "FAIL: kernel panic or exception"; rc=1; }
grep -aqF "[fault]" "$SERIAL" && { echo "FAIL: $(grep -aF "[fault]" "$SERIAL" | head -1 | tr -d '\r')"; rc=1; }
grep -aqF "query git.corp.test type 1 -> A" "$WORK/dns.log" \
    || { echo "FAIL: the DNS fixture saw no query for git.corp.test"; rc=1; }
if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 100 "$SERIAL" 2>/dev/null | tr -d '\r'
    echo "--- mirror server ---"
    tail -n 40 "$WORK/served.server.log" 2>/dev/null
    exit 1
fi
echo "PASS: /bin/deckard clones the whole monorepo into /home over verified https; every path's bytes, type, mode and link target are git's"
exit 0
