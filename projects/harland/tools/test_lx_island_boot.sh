#!/bin/bash
# lx island root (docs/OCI.md, Run): an island over an unpacked tree sees
# only its rootfs and its binds.
#
# islandinit is init. It unpacks a small tree (busybox-job as /bin/busybox,
# /bin/sh a link to it, an /etc/os-release) into /island/root, writes the
# host's secret /var/lib/authd/accounts and plants links in the rootfs that
# lead to it, then runs `lx --root /island/root -v /island/data:/data`
# busybox sh. The guest must read its own os-release, be refused the
# secret by `..` and by both links (the kernel's narrowed NAMESPACE, not
# lxk, refuses a link), read the bound /data and write into it; init then
# reads the guest's write on the host.
#
# KVM on this host is the host CPU and that CPU has no SVM, so this forces
# TCG's qemu64 with svm and npt.
#
# Usage: tools/test_lx_island_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR  qemu writes the serial log there as it runs
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing.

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

. "$SCRIPT_DIR/accel.sh"
accel_tcg "the guest runs under SVM and this host CPU has none" "$HARLAND_SVM_CPU"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" ) || { echo "FAIL: lx did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
ISLAND_ELF="$ROOT_DIR/projects/lx/build/debug/islandinit.elf"
BUSYBOX="$ROOT_DIR/projects/lx/guest/busybox-job"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$ISLAND_ELF" "$BUSYBOX"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_island_boot.log"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOG="$KEEP_WORK/lx_island_boot.log"
fi
cleanup() {
    rm -rf "$WORK"
}
trap cleanup EXIT

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$ISLAND_ELF" "$BINDIR/islandinit.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
python3 - "$BUSYBOX" "$WORK/island.tar.gz" <<'PY' || { echo "FAIL: island archive"; exit 1; }
import io, sys, tarfile
busybox, out = sys.argv[1], sys.argv[2]
with tarfile.open(out, "w:gz", format=tarfile.USTAR_FORMAT) as tar:
    for d in ("bin", "etc"):
        info = tarfile.TarInfo(d)
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
        tar.addfile(info)
    tar.add(busybox, arcname="bin/busybox")
    link = tarfile.TarInfo("bin/sh")
    link.type = tarfile.SYMTYPE
    link.linkname = "busybox"
    tar.addfile(link)
    text = b'NAME="Alpine Linux"\nID=alpine\nPRETTY_NAME="island rootfs"\n'
    info = tarfile.TarInfo("etc/os-release")
    info.size = len(text)
    info.mode = 0o644
    tar.addfile(info, io.BytesIO(text))
PY
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init islandinit \
    --file "$WORK/island.tar.gz:/island.tar.gz" \
    --file "$LXK_ELF:/bin/lxk.elf" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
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

echo "--- boot: an lx island (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP"
rc=$?

if [ "$rc" -eq 124 ]; then
    echo "FAIL: timed out after ${TIMEOUT}s"
    tail -n 80 "$LOG" 2>/dev/null || true
    exit 1
fi
[ -f "$LOG" ] || { echo "FAIL: no serial log"; exit 1; }

python3 - "$LOG" <<'PY'
import re
import sys
# lx marks the serial terminal's foreground with OSC sequences (ESC ] .. BEL);
# a terminal shows none of them, so neither does a line compared here.
log = re.sub(rb"\x1b\][^\x07]*\x07", b"", open(sys.argv[1], "rb").read())
fail = False
for bad in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit", b"island: FAIL", b"island-secret"):
    if bad in log:
        print("FAIL: found", bad.decode())
        fail = True
lines = [raw[:-1] if raw.endswith(b"\r") else raw for raw in log.split(b"\n")]
pos = 0
marks = (
    b"island: start",
    b'PRETTY_NAME="island rootfs"',
    b"island: dotdot refused",
    b"island: link refused",
    b"island: relative link refused",
    b"island-bound",
    b"island: bind written",
    b"island: guest done",
    b"island: host sees the bind's write",
    b"island: all done",
)
for mark in marks:
    found = next((i for i in range(pos, len(lines)) if lines[i] == mark), -1)
    if found < 0:
        print("FAIL: missing", mark.decode())
        fail = True
        break
    pos = found + 1
if not fail and log.find(b"[exit] init exited with code 0", log.find(b"island: all done")) < 0:
    print("FAIL: missing [exit] init exited with code 0")
    fail = True
if fail:
    sys.exit(1)
print("PASS: the island reads its own os-release and its bind, and no `..` or link reaches the host's secret")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 160 "$LOG" || true
    exit 1
fi
exit 0
