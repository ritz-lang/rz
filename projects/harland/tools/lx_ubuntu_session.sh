#!/bin/bash
# diag (r7497, dropped before the squash): Aaron's `lx run -ti ubuntu:latest`
# session, once, on the machine his Indium VM was (KVM, -cpu host, so lx
# runs on VMX; 16 CPUs, 8 GiB) with a storage pool. ubuntuinit is init; the host serves the
# pinned Ubuntu 26.04.1 as library/ubuntu:latest. One boot: nothing here
# runs it again, whatever it ends as.
#
# Usage: tools/lx_ubuntu_session.sh
#        KEEP_WORK=DIR   the serial and registry logs go there
#        BOOT_TIMEOUT=N  seconds (default 900)

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

export RZ_IMPL="${RZ_IMPL:-rz0}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v timeout >/dev/null || setup_error "timeout not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

UBUNTU="library/ubuntu:latest@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd"
python3 -I "$SCRIPT_DIR/oci_registry_fixture.py" fetch-image "$UBUNTU" >/dev/null \
    || setup_error "the ubuntu image cannot be had"

REGISTRY_PORT="$(python3 -I -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')"
[ -n "$REGISTRY_PORT" ] || setup_error "no free port on 127.0.0.1"

. "$SCRIPT_DIR/accel.sh"
accel_vmx
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-900}")

. "$HARLAND_DIR/tools/os_out.sh"
. "$SCRIPT_DIR/server_ready.sh"
os_out_build

( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" ) || { echo "FAIL: lx did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
INIT_ELF="$ROOT_DIR/projects/lx/build/debug/ubuntuinit.elf"
NETD_ELF="$INITRAMFS_BIN/netd.elf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$INIT_ELF" "$NETD_ELF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_ubuntu_session.log"
REG_LOG="$WORK/registry.log"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOG="$KEEP_WORK/lx_ubuntu_session.log"
    REG_LOG="$KEEP_WORK/registry.log"
fi
: > "$REG_LOG"
REGISTRY_PID=""
cleanup() {
    if [ -n "$REGISTRY_PID" ]; then
        kill "$REGISTRY_PID" 2>/dev/null
        wait "$REGISTRY_PID" 2>/dev/null
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$INIT_ELF" "$BINDIR/ubuntuinit.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
cp "$NETD_ELF" "$BINDIR/netd.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init ubuntuinit \
    --file "$LXK_ELF:/bin/lxk.elf" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
# Every user spawn is homed on the AP, netd's CPU, so the guest runs where
# the NIC's vectors and the kicks land (as test_lx_linux_boot.sh's net stage).
printf 'place-ap -- registry=%s\n' "$REGISTRY_PORT" > "$ESP/harland/cmdline"

VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

REG_ERR="$WORK/registry.err"
exec 4< <(exec python3 -I "$SCRIPT_DIR/oci_registry_fixture.py" serve --port "$REGISTRY_PORT" \
    --log "$REG_LOG" --image "$UBUNTU" --lifetime "$((TIMEOUT + 60))" 2>"$REG_ERR")
REGISTRY_PID=$!
await_ready "$REGISTRY_PID" 4 60
rrc=$?
exec 4<&-
if [ "$rrc" -ne 0 ]; then
    REGISTRY_PID=""
    cat "$REG_ERR" >&2
    [ "$rrc" -eq "$EXIT_SETUP" ] && setup_error "the registry's port $REGISTRY_PORT is taken"
    echo "FAIL: the registry did not start"
    exit 1
fi

# A blank disk, which kfs formats as the storage pool: /var/lib/lx, lx's
# store, is then on the pool, as Aaron's store under /home was.
qemu-img create -q -f raw "$WORK/storage.raw" 4G || { echo "FAIL: qemu-img create failed"; exit 1; }
echo "--- boot: lx run -ti ubuntu:latest (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split \
    "${ACCEL_ARGS[@]}" -smp 16 -m 8G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "file=fat:rw:$ESP,format=raw,if=none,id=boot" \
    -device "virtio-blk-pci,drive=boot,bootindex=1" \
    -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -netdev user,id=net0 \
    -device virtio-blk-pci,drive=storage \
    -drive "file=$WORK/storage.raw,format=raw,if=none,id=storage"
rc=$?

if [ "$rc" -eq 124 ]; then
    echo "FAIL: timed out after ${TIMEOUT}s"
    tail -n 80 "$LOG" 2>/dev/null || true
    exit 1
fi
[ -f "$LOG" ] || { echo "FAIL: no serial log"; exit 1; }

echo "----- ubu and diag lines -----"
grep -aE "ubu: |^x[a-z0-9] |Segmentation|enosys|EXCEPTION|PANIC|\[vm\]" "$LOG"
grep -aq "ubu: all done" "$LOG" || exit 1
exit 0
