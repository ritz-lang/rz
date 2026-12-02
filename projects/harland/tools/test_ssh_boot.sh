#!/bin/bash
# ssh-keygen and the ssh transport run on Harland: one translating boot of
# the packaged image (so the kernel spawns /bin/netd) on QEMU's user
# network, with the ssh package's ssh_boot fixture
# (projects/ssh/test/harland/ssh_boot.ritz) as /bin/init and a throwaway
# OpenSSH sshd on the host's loopback, which the guest reaches as 10.0.2.2.
#
# ssh_boot reports each check as a "[ssh_boot] PASS <name>" line:
#
#   keygen       `ssh-keygen -t ed25519 -N '' -f /tmp/k` exits 0; /tmp/k is
#                an OpenSSH private key; /tmp/k.pub exists
#   public       -y prints the line /tmp/k.pub holds
#   fingerprint  -l prints a `256 SHA256:` line
#   kex          ssh.transport over libnet TCP completes the key exchange
#                with sshd, its host key pinned to the one this script made
#   mismatch     the same handshake pinning /tmp/k.pub instead is refused
#                with HostKeyMismatch
#
# It prints the key line ("[ssh_boot] PUB ...") and the fingerprint line
# ("[ssh_boot] FP ..."); this script checks the host's OpenSSH ssh-keygen
# prints the same fingerprint line for that key, byte for byte. The boot
# passes on that, "[ssh_boot] ALL PASSED", a clean power-off, no kernel
# exception or panic and no process killed for a fault.
#
# Without sshd on the host (openssh-server) the guest gets no port file and
# says "[ssh_boot] SKIP kex, mismatch"; the boot then passes on the keygen
# checks alone, and this script says so. It is never reported as a pass of
# the network checks.
#
# KVM (-accel kvm -cpu host) where /dev/kvm opens and QEMU's KVM
# accelerator starts, else TCG (-cpu Haswell-v1, which has the RDRAND
# GetRandom needs), said up front; REQUIRE_KVM=1 makes TCG a SKIP (exit 0)
# instead, as the other toolchain boots in the gate do.
#
# Usage: tools/test_ssh_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds the boot may take (default 300; TCG: x4)
#        KEEP_WORK=DIR   copy the serial and sshd logs into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass (or the REQUIRE_KVM skip); 1 a check or a build failed; 3 a
# required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
TIMEOUT="${BOOT_TIMEOUT:-300}"
GUEST_HOST="10.0.2.2"   # the host, as QEMU's user network shows it

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v ssh-keygen >/dev/null || setup_error "ssh-keygen not found (openssh-client): the host's fingerprint is the oracle"
SSHD=""
for p in /usr/sbin/sshd "$(command -v sshd 2>/dev/null)"; do
    if [ -n "$p" ] && [ -x "$p" ]; then SSHD="$p"; break; fi
done
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

ACCEL=(-cpu Haswell-v1) MODE=TCG
if ( exec 3<>/dev/kvm ) 2>/dev/null \
    && printf 'quit\n' | timeout 60 qemu-system-x86_64 -accel kvm -machine none \
        -display none -nodefaults -monitor stdio >/dev/null 2>&1; then
    ACCEL=(-accel kvm -cpu host) MODE=KVM
    echo "boot: KVM"
else
    if [ "${REQUIRE_KVM:-0}" = 1 ]; then
        echo "SKIP: KVM unavailable (REQUIRE_KVM=1)"
        exit 0
    fi
    TIMEOUT=$((TIMEOUT * 4))
    echo "boot: TCG (KVM unavailable)"
fi

# The OS image in out/<compiler>/<profile>/, built by indium/tools/build_os.sh
# and consumed read-only here.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

WORK="$(mktemp -d)"
SSHD_PID=""
cleanup() {
    [ -n "$SSHD_PID" ] && kill "$SSHD_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT
[ -f "$INITRAMFS_BIN/ssh-keygen.elf" ] || { echo "FAIL: not in the packaged image: /bin/ssh-keygen"; exit 1; }
[ -f "$INITRAMFS_TEST/ssh_boot.elf" ] || { echo "FAIL: not in the packaged image: /test/ssh_boot"; exit 1; }
echo "packaged: /bin/ssh-keygen ($(stat -c %s "$INITRAMFS_BIN/ssh-keygen.elf") bytes), /test/ssh_boot as /bin/init"

# The throwaway sshd: a fresh ed25519 host key, loopback only, no logins.
# The guest gets its port and a known_hosts line pinning that key.
EXTRA=()
if [ -n "$SSHD" ]; then
    mkdir -m 700 "$WORK/sshd"
    ssh-keygen -q -t ed25519 -N '' -f "$WORK/sshd/host_ed25519" || { echo "FAIL: ssh-keygen for the host key"; exit 1; }
    PORT="$(python3 -I -c 'import socket
s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
    cat > "$WORK/sshd/sshd_config" <<EOF
ListenAddress 127.0.0.1
Port $PORT
HostKey $WORK/sshd/host_ed25519
PidFile none
UsePAM no
StrictModes no
UseDNS no
PasswordAuthentication no
PubkeyAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
KexAlgorithms curve25519-sha256
HostKeyAlgorithms ssh-ed25519
Ciphers aes128-gcm@openssh.com
LogLevel VERBOSE
EOF
    "$SSHD" -D -e -f "$WORK/sshd/sshd_config" 2> "$WORK/sshd.log" &
    SSHD_PID=$!
    printf '%s\n' "$PORT" > "$WORK/port"
    printf '[%s]:%s %s\n' "$GUEST_HOST" "$PORT" "$(cut -d' ' -f1,2 "$WORK/sshd/host_ed25519.pub")" > "$WORK/known_hosts"
    EXTRA=(--file "$WORK/port:/etc/ssh_boot/port" --file "$WORK/known_hosts:/etc/ssh_boot/known_hosts")
    echo "sshd: $SSHD on 127.0.0.1:$PORT ($GUEST_HOST:$PORT from the guest)"
else
    echo "SKIP kex, mismatch: no sshd on this host (openssh-server); the keygen checks still run"
fi

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" --init ssh_boot \
    "${EXTRA[@]}" --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

# A translating boot (the IOMMU), so the kernel spawns /bin/netd with the
# virtio NIC; the user network gives it a DHCP lease and the host as
# 10.0.2.2.
LOG="$WORK/ssh_boot.log"
echo "--- boot: ssh_boot (timeout ${TIMEOUT}s)"
timeout "$TIMEOUT" qemu-system-x86_64 -machine q35,kernel-irqchip=split "${ACCEL[@]}" -smp 2 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device "virtio-net-pci,netdev=nic0,romfile=,disable-legacy=on,iommu_platform=on" \
    -netdev "user,id=nic0"
qrc=$?

rc=0
grep -a '^\[ssh_boot\]' "$LOG" | tr -d '\r'
if [ "$qrc" -eq 124 ]; then
    echo "FAIL: the boot did not power off within ${TIMEOUT}s"
    rc=1
elif [ "$qrc" -ne 0 ]; then
    echo "FAIL: QEMU exited $qrc"
    rc=1
fi
if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG"; then
    echo "FAIL: kernel exception or panic on the serial console"
    rc=1
fi
if grep -aqF "[fault]" "$LOG"; then
    echo "FAIL: a process faulted: $(grep -aF "[fault]" "$LOG" | head -1 | tr -d '\r')"
    rc=1
fi
CHECKS=(keygen public fingerprint)
[ -n "$SSHD" ] && CHECKS+=(kex mismatch)
for name in "${CHECKS[@]}"; do
    grep -aqF "[ssh_boot] PASS $name" "$LOG" || { echo "FAIL: no \"[ssh_boot] PASS $name\""; rc=1; }
done
grep -aqF "[ssh_boot] ALL PASSED" "$LOG" || { echo "FAIL: ssh_boot did not report ALL PASSED"; rc=1; }

# The host's OpenSSH is the oracle: it must read the guest's key line and
# print the guest's fingerprint line.
guest_pub="$(grep -a '^\[ssh_boot\] PUB ' "$LOG" | head -1 | tr -d '\r' | sed 's/^\[ssh_boot\] PUB //')"
guest_fp="$(grep -a '^\[ssh_boot\] FP ' "$LOG" | head -1 | tr -d '\r' | sed 's/^\[ssh_boot\] FP //')"
if [ -z "$guest_pub" ] || [ -z "$guest_fp" ]; then
    echo "FAIL: no PUB or FP line to check on the host"
    rc=1
else
    printf '%s\n' "$guest_pub" > "$WORK/k.pub"
    host_fp="$(ssh-keygen -l -f "$WORK/k.pub" 2>&1)"
    if [ "$host_fp" != "$guest_fp" ]; then
        echo "FAIL: OpenSSH's fingerprint of the guest's key differs"
        echo "  guest: $guest_fp"
        echo "  host:  $host_fp"
        rc=1
    else
        echo "host: OpenSSH agrees: $host_fp"
    fi
fi

if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    if [ -f "$WORK/sshd.log" ]; then
        echo "----- sshd log -----"
        tail -n 20 "$WORK/sshd.log"
    fi
    echo "-----------------------"
    exit 1
fi
if [ -n "$SSHD" ]; then
    echo "PASS: ssh-keygen and the ssh transport (kex with sshd) ran on Harland ($MODE)"
else
    echo "PASS: ssh-keygen ran on Harland ($MODE); kex and mismatch SKIPPED: no sshd"
fi
exit 0
