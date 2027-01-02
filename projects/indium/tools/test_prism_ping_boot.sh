#!/bin/bash
# Boot the Indium desktop, the command line `make prism` boots
# (`print-prism-cmdline`), on fakelan's hermetic LAN, log in, and run `ping -c 1 host.test` in the user's terminal: the name must
# resolve through resolvd and the reply come from the address DNS gave. Then
# `grab http://host.test/` in the same terminal must get past the lookup
# (fakelan serves no HTTP), so the session hands grab the resolver too.
#
# fakelan (projects/fakelan) is the guest's whole network: its DHCP lease
# names DNS server 10.0.2.3, which answers an A query with its own address
# plus 100, and every LAN address answers ping. The image is the real one,
# with no staged /etc/resolve.toml, so resolvd's servers are the lease's.
# prism_session.py's `--ping` scenario logs in as test_prism_boot.sh's
# desktop boots do, waits for resolvd to take the lease, types the command
# and reads the reply off the framebuffer.
#
#   bash projects/indium/tools/test_prism_ping_boot.sh
#   SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image read-only
#   KEEP_WORK=DIR   keep the serial log, fakelan's log and the last frame there
#   BOOT_TIMEOUT=N  seconds the boot may take (default 300)
#
# Exit: 0 = the ping was answered; 1 = a check failed; 3 = a required tool
# is missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"
GOP_WIDTH="${GOP_WIDTH:-1600}"
GOP_HEIGHT="${GOP_HEIGHT:-900}"

# The name pinged, and the address fakelan's lease server 10.0.2.3 gives it.
NAME="host.test"
ANSWER="10.0.2.103"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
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

. "$HARLAND_DIR/tools/accel.sh"
if [ -z "${ACCEL:-}" ]; then
    detect_accel
fi
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")
PRISM_CMDLINE="$(make -s --no-print-directory -C "$INDIUM_DIR" print-prism-cmdline)"
[ -n "$PRISM_CMDLINE" ] || setup_error "make print-prism-cmdline gave no command line"

. "$HARLAND_DIR/tools/os_out.sh"
. "$HARLAND_DIR/tools/esp_disk.sh"
os_out_build
FAKELAN="$PROJECTS_DIR/fakelan/build/debug/fakelan"
if [ "${SKIP_BUILD:-0}" != "1" ]; then
    (cd "$PROJECTS_DIR/.." && ./rz build fakelan >/dev/null) || { echo "FAIL: fakelan did not build"; exit 1; }
fi
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/prism_session.elf" "$INITRAMFS_BIN/rzsh.elf" \
         "$INITRAMFS_BIN/resolvd.elf" "$INITRAMFS_BIN/ping.elf" \
         "$INITRAMFS_BIN/grab.elf" "$FAKELAN"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
lan_pid=""
cleanup() {
    [ -n "$lan_pid" ] && kill "$lan_pid" 2>/dev/null
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        for f in "$WORK/serial.log" "$WORK/fakelan.log" "$WORK/shots/shot.ppm"; do
            if [ -e "$f" ]; then cp "$f" "$KEEP_WORK/prism-ping-$(basename "$f")"; fi
        done
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

# A free host UDP port on the loopback.
free_port() {
    python3 -I -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()'
}

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
# The splash ships pre-decoded, as the image build writes it.
python3 "$INDIUM_DIR/tools/prism_art.py" xrgb "$INDIUM_DIR/assets/indium.png" "$WORK/indium.xrgb" \
    || { echo "FAIL: the splash art did not convert"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" \
    --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$WORK/indium.xrgb:/share/indium/indium.xrgb" \
    --file "$INDIUM_DIR/assets/indium-wallpaper.png:/share/indium/indium-wallpaper.png" \
    --output "$WORK/esp/harland/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# log-input: prism_session.py times the splash keys by the kernel's key lines.
# services-log=console: the session reads resolvd's lease line there.
printf '%s\n' "log-input $PRISM_CMDLINE services-log=console" > "$WORK/esp/harland/cmdline"
esp_disk "$WORK/esp" || exit 1

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

listen=$(free_port) || { echo "FAIL: no free port"; exit 1; }
guest=$(free_port) || { echo "FAIL: no free port"; exit 1; }
"$FAKELAN" "$listen" "$guest" >"$WORK/fakelan.log" 2>&1 &
lan_pid="$!"
for _ in $(seq 1 50); do
    grep -q "fakelan: listening" "$WORK/fakelan.log" && break
    kill -0 "$lan_pid" 2>/dev/null || break
    sleep 0.1
done
grep -q "fakelan: listening" "$WORK/fakelan.log" \
    || { echo "FAIL: fakelan did not start"; cat "$WORK/fakelan.log"; exit 1; }

# test_prism_boot.sh's machine, with fakelan in place of QEMU's usernet.
echo "=== Boot: $PRISM_CMDLINE on fakelan ($listen <-> $guest), ping -c 1 $NAME"
rc=0
python3 "$SCRIPT_DIR/prism_session.py" watch --ping "$NAME" "$ANSWER" \
    --serial "$WORK/serial.log" --qmp "$WORK/qmp.sock" --shots "$WORK/shots" \
    --timeout "$TIMEOUT" -- \
    qemu-system-x86_64 -audio none -accel "$ACCEL" -cpu Haswell-v1 -smp 4 -m 2G \
    -machine q35,kernel-irqchip=split \
    -device intel-iommu,intremap=on,eim=on \
    -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -netdev "dgram,id=net0,local.type=inet,local.host=127.0.0.1,local.port=$guest,remote.type=inet,remote.host=127.0.0.1,remote.port=$listen" \
    -device "VGA,edid=on,xres=$GOP_WIDTH,yres=$GOP_HEIGHT" \
    -device "virtio-keyboard-pci,romfile=" \
    -no-reboot -monitor none -display none -serial "file:$WORK/serial.log" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    "${ESP_DISK[@]}" || rc=$?
[ "$rc" -eq 3 ] && setup_error "QEMU could not be started"

# The lookup went over the LAN to the lease's server, not around it.
if [ "$rc" -eq 0 ] && ! grep -aqF "dns 10.0.2.3 $NAME" "$WORK/fakelan.log"; then
    echo "FAIL: the lease's server 10.0.2.3 was never asked for $NAME"
    rc=1
fi
if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 60 "$WORK/serial.log" 2>/dev/null
    echo "--- fakelan (tail) ---"
    tail -n 30 "$WORK/fakelan.log" 2>/dev/null
    exit 1
fi
echo "PASS: the Indium desktop's terminal pings $NAME by name"
echo "PASS: grab in the same terminal resolves $NAME through resolvd"
