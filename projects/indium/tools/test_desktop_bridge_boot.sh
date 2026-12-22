#!/usr/bin/env bash
# `make indium-desktop NET=bridge`'s network, end to end, on a host-side LAN:
# a guest on a bridge takes its address from a DHCP server standing in for
# the home router, and the host logs in with ssh by that address.
#
#   - the guest boots with sshd=on on a blank storage disk, its NIC on a tap
#     in a bridge where dnsmasq leases 192.168.77.50-99;
#   - dnsmasq leases it an address on that LAN; init seeds harland's
#     authorized_keys from the image into the pool and sshd makes its host
#     key, and the power is cut as soon as sshd listens;
#   - a second boot on the same disk and MAC gets the same lease, finds the
#     seeded keys on the disk and presents the first boot's host key;
#   - `ssh -i key harland@<leased ip> uname` succeeds and `ip addr` there
#     shows the address; a password login is refused (sshd offers publickey
#     alone), and so is a key nobody authorized.
#
# The bridge, tap and dnsmasq need CAP_NET_ADMIN, so the LAN
# (desktop_bridge_rig.sh) runs in a rootless runc container's user and
# network namespaces, as rperf's queue test does
# (../rperf/tools/queue_bundle.py).
#
#   bash projects/indium/tools/test_desktop_bridge_boot.sh
#   SKIP_BUILD=1 bash ...     consume the existing out/<compiler>/<profile>/ image
#   KEEP_WORK=DIR ...         keep the logs there
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"
ACCOUNT=harland

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

# dnsmasq and ip live in sbin, which an unprivileged PATH may not hold.
PATH="$PATH:/usr/sbin:/sbin"
for tool in qemu-system-x86_64 qemu-img python3 runc dnsmasq ip ssh ssh-keygen make; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
[ -c /dev/net/tun ] || setup_error "no /dev/net/tun"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
. "$HARLAND_DIR/tools/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# The seed's login account is made on the host by authd's adduser.
ADDUSER="$PROJECTS_DIR/authd/build/debug/adduser"
if [ -z "${SKIP_BUILD:-}" ]; then
    (cd "$(dirname "$PROJECTS_DIR")" && ./rz build authd) >/dev/null || { echo "FAIL: ./rz build authd"; exit 1; }
fi
[ -x "$ADDUSER" ] || setup_error "authd's adduser is not built: ./rz build authd"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/sshd.elf" \
         "$INITRAMFS_BIN/netd.elf" "$INITRAMFS_BIN/ip.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
CONTAINER="indium-bridge-$$"
cleanup() {
    runc --root "$WORK/runc" kill "$CONTAINER" KILL >/dev/null 2>&1
    runc --root "$WORK/runc" delete --force "$CONTAINER" >/dev/null 2>&1
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$WORK"/*.log "$WORK"/*.out "$WORK"/*.err "$WORK"/*.leases "$KEEP_WORK"/ 2>/dev/null
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT
trap 'exit 1' TERM INT

# The image NET=bridge builds: harland's authd account and the key, laid out
# by the Makefile's own seed rule.
ssh-keygen -q -t ed25519 -N "" -C desktop -f "$WORK/id_ed25519" || setup_error "ssh-keygen failed"
ssh-keygen -q -t ed25519 -N "" -C wrong -f "$WORK/wrong_ed25519" || setup_error "ssh-keygen failed"
SEED="$WORK/build/ssh-seed"
make -s --no-print-directory -C "$INDIUM_DIR" BUILD_DIR="$WORK/build" NET=bridge \
    SSH_PUBKEY="$WORK/id_ed25519.pub" SSH_ADDUSER="$ADDUSER" "$SEED.stamp" \
    || { echo "FAIL: the Makefile's ssh seed rule failed"; exit 1; }
# shellcheck disable=SC2016 # $(SSH_SEED_FILES) is make's, not the shell's.
SEED_FILES="$(make -s --no-print-directory -C "$INDIUM_DIR" BUILD_DIR="$WORK/build" NET=bridge \
    --eval 'print-seed-files: ; @echo $(SSH_SEED_FILES)' print-seed-files)"
[ -n "$SEED_FILES" ] || { echo "FAIL: NET=bridge names no seed files"; exit 1; }
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
# shellcheck disable=SC2086 # SEED_FILES is mkinitramfs words.
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    $SEED_FILES --output "$ESP/harland/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "-- mode=shell sshd=on" >"$ESP/harland/cmdline"
# print-shell-qemu's machine boots SHELL_BOOT.img.
python3 "$HARLAND_DIR/inventory/esp_image.py" build "$ESP.img" --no-readme --label HARLAND --dir "$ESP" >/dev/null \
    || { echo "FAIL: building the boot volume failed"; exit 1; }

# The desktop's disk and MAC, by the Makefile's rules for them.
DISK="$WORK/desktop-home.qcow2"
make -s --no-print-directory -C "$INDIUM_DIR" DESKTOP_STORAGE="$DISK" "$DISK" "$DISK.mac" \
    PRISM_STORAGE="$DISK" >/dev/null \
    || { echo "FAIL: make could not create the disk and its MAC"; exit 1; }
cp "$DISK.mac" "$WORK/mac"

# The shell machine, its netdev left to the rig (the tap exists only there).
make -s --no-print-directory -C "$INDIUM_DIR" print-shell-qemu OVMF_CODE="$OVMF_CODE" \
    SHELL_BOOT="$ESP" SHELL_STORAGE="$DISK" NETDEV=PLACEHOLDER >"$WORK/qemu.full" \
    || { echo "FAIL: make print-shell-qemu failed"; exit 1; }
python3 -I - "$WORK/qemu.full" "$WORK/qemu.argv" <<'EOF' || { echo "FAIL: no -netdev in the machine"; exit 1; }
import sys
words = open(sys.argv[1]).read().splitlines()
i = words.index("-netdev")
assert words[i + 1] == "PLACEHOLDER"
open(sys.argv[2], "w").write("\n".join(words[:i] + words[i + 2:]) + "\n")
EOF

python3 "$PROJECTS_DIR/rperf/tools/queue_bundle.py" "$WORK/bundle" "$OVMF_CODE" -- \
    bash "$SCRIPT_DIR/desktop_bridge_rig.sh" "$WORK" "$TIMEOUT" \
    || { echo "FAIL: could not write the runc bundle"; exit 1; }
echo "=== Boot twice on a bridged LAN: dnsmasq leases, power cut, ssh $ACCOUNT@<lease> by key"
timeout "$((2 * TIMEOUT + 600))" runc --root "$WORK/runc" run --bundle "$WORK/bundle" "$CONTAINER" \
    >"$WORK/runc.log" 2>&1
rc=$?
if [ "$rc" -ne 0 ] && grep -aqi "unshare\|user namespace\|operation not permitted" "$WORK/runc.log" \
    && [ ! -s "$WORK/rig.out" ]; then
    cat "$WORK/runc.log"
    setup_error "runc could not make the container's namespaces"
fi

cat "$WORK/rig.out" 2>/dev/null
if [ "$rc" -ne 0 ] || ! [ -s "$WORK/rig.out" ] || grep -q '^FAIL' "$WORK/rig.out"; then
    echo "FAIL: the bridged boot (rig exit $rc)"
    echo "--- runc ---"; tail -n 20 "$WORK/runc.log"
    echo "--- dnsmasq ---"; tail -n 20 "$WORK/dnsmasq.log" 2>/dev/null
    for log in "$WORK"/serial-*.log; do
        [ -e "$log" ] || continue
        echo "--- $(basename "$log"): init, netd, sshd ---"
        tr -d '\r' <"$log" | grep -aE '^(\[init\]|\[netd\]|\[svcd\]|sshd:)' | tail -n 30
    done
    exit 1
fi
grep -aE "KERNEL PANIC|!!! EXCEPTION !!!|\[fault\]" "$WORK"/serial-*.log \
    && { echo "FAIL: a kernel complaint or a fault on the console"; exit 1; }
IP="$(sed -n 's/^ok: boot 1: dnsmasq leased \([0-9.]*\) to .*/\1/p' "$WORK/rig.out")"
echo "PASS: leased $IP from the LAN's DHCP; after a power cut the same lease, keys and host key; ssh in by key, no password"
exit 0
