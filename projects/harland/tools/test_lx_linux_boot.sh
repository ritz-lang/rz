#!/bin/bash
# `linux`: Alpine from a terminal, with packages from the network, kept
# across a reboot. linuxinit is init and drives /bin/linux from
# /home/harland the way a user would. Boot 1 (`-- stage=install`):
#
#   linux uname -a                 the first run makes the Alpine root
#   linux sh -c 'echo hi > ~/x'    then ~/x is read natively, on the host
#   linux                          an interactive ash: ls, uname -m, then a
#                                  sleep that Ctrl-C ends (status 130), exit
#   linux sh -c 'echo ... > /etc/apk/repositories'
#   linux apk add --no-progress tree   fetched from tools/alpine_mirror.py
#   linux tree /etc/apk            the package runs
#
# Boot 2 (`-- stage=persisted`) boots the same /home disk and runs
# `linux tree /etc/apk` again: the root is not made again and the mirror
# serves no package.
#
# /home is the persistent subtree (the home-mount boot option) on a fresh
# qcow2, the machine's second virtio-blk disk; the ESP is its first. The
# NIC is a virtio-net behind the IOMMU, so the kernel hands it to /bin/netd,
# on QEMU's user network: the guest reaches the mirror, which listens on
# the host's 127.0.0.1:MIRROR_PORT, at 10.0.2.2. linuxinit names the same
# port. The mirror serves the real signed index of the minirootfs's release
# and the package's .apk, both cached under ~/.cache/ritz/alpine.
#
# The image carries Alpine's minirootfs where an Indium image does. Every
# pty transcript is copied to the serial line.
#
# KVM on this host is the host CPU and that CPU has no SVM, so this forces
# TCG's qemu64 with svm and npt. The tier-1 list does not name this boot.
#
# Usage: tools/test_lx_linux_boot.sh
#        SKIP_BUILD=1     consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N   seconds each boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR    the serial logs (written as qemu runs) and the
#                         mirror's request logs go there
#        MINIROOTFS=F     alpine-minirootfs-*.tar.gz (default: fetched, cached)
#        OVMF_CODE=F      OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing
# or the mirror's port is taken.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

export RZ_IMPL="${RZ_IMPL:-rz0}"

# linuxinit's SET_REPOSITORY names this port, and its PACKAGE this package.
MIRROR_PORT=18252
PACKAGE=tree

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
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
# qemu64 has SSE2. lx is compiled for x86-64-v2, whose copy loops use
# SSE4.1. Without these flags that instruction shuts the guest down.
# qemu64 does not advertise RDRAND; apk's libcrypto asks getrandom for it.
accel_tcg "the guest runs under SVM and this host CPU has none" "qemu64,+svm,+npt,+ssse3,+sse4.1,+sse4.2,+popcnt,+rdrand"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" ) || { echo "FAIL: lx did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
LINUX_ELF="$ROOT_DIR/projects/lx/build/debug/linux.elf"
INIT_ELF="$ROOT_DIR/projects/lx/build/debug/linuxinit.elf"
NETD_ELF="$INITRAMFS_BIN/netd.elf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$LINUX_ELF" "$INIT_ELF" "$NETD_ELF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOGDIR="$WORK"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOGDIR="$KEEP_WORK"
fi
MIRROR_PID=""
stop_mirror() {
    if [ -n "$MIRROR_PID" ]; then
        kill "$MIRROR_PID" 2>/dev/null
        wait "$MIRROR_PID" 2>/dev/null
        MIRROR_PID=""
    fi
}
cleanup() {
    stop_mirror
    rm -rf "$WORK"
}
trap cleanup EXIT

ROOTFS="${MINIROOTFS:-}"
if [ -z "$ROOTFS" ]; then
    ROOTFS="$(python3 "$SCRIPT_DIR/alpine_tree.py" minirootfs "$WORK/minirootfs.tar.gz")" || { echo "FAIL: minirootfs fetch failed"; exit 1; }
fi
[ -f "$ROOTFS" ] || { echo "FAIL: no minirootfs at $ROOTFS"; exit 1; }

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$INIT_ELF" "$BINDIR/linuxinit.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
cp "$LINUX_ELF" "$BINDIR/linux.elf"
cp "$NETD_ELF" "$BINDIR/netd.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init linuxinit \
    --file "$LXK_ELF:/bin/lxk.elf" \
    --file "$ROOTFS:/usr/share/linux/alpine-minirootfs.tar.gz" \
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

HOME_DISK="$WORK/home.qcow2"
qemu-img create -q -f qcow2 -o size=512M "$HOME_DISK" || { echo "FAIL: qemu-img create failed"; exit 1; }

# start_mirror NAME: the mirror on MIRROR_PORT, its requests logged to
# $LOGDIR/mirror-NAME.log. Returns once it listens.
start_mirror() {
    local log="$LOGDIR/mirror-$1.log"
    local err="$WORK/mirror-$1.err"
    : > "$log"
    exec 4< <(exec python3 -I "$SCRIPT_DIR/alpine_mirror.py" serve --port "$MIRROR_PORT" \
        --log "$log" --minirootfs "$ROOTFS" --lifetime "$((TIMEOUT + 60))" "$PACKAGE" 2>"$err")
    MIRROR_PID=$!
    local ready=""
    read -r -t 300 ready <&4
    exec 4<&-
    case "$ready" in
        ready*) return 0 ;;
    esac
    wait "$MIRROR_PID"
    local mrc=$?
    MIRROR_PID=""
    cat "$err" >&2
    [ "$mrc" -eq "$EXIT_SETUP" ] && setup_error "the mirror's port $MIRROR_PORT is taken"
    echo "FAIL: the mirror did not start"
    exit 1
}

# boot NAME STAGE: one boot of the ESP and the /home disk with linuxinit in
# STAGE; its serial log is $LOGDIR/lx_linux_NAME.log.
boot() {
    local name="$1" stage="$2"
    local log="$LOGDIR/lx_linux_$name.log"
    : > "$log"
    printf 'home-mount -- stage=%s\n' "$stage" > "$ESP/harland/cmdline"
    start_mirror "$name"
    echo "--- boot $name: linux from a terminal, stage=$stage (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split \
        "${ACCEL_ARGS[@]}" -smp 2 -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none -serial "file:$log" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
        -drive "file=fat:rw:$ESP,format=raw,if=none,id=boot" \
        -device "virtio-blk-pci,drive=boot,bootindex=1" \
        -drive "file=$HOME_DISK,format=qcow2,if=none,id=home" \
        -device "virtio-blk-pci,drive=home,disable-legacy=on" \
        -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
        -netdev "user,id=net0"
    local rc=$?
    stop_mirror
    if [ "$rc" -eq 124 ]; then
        echo "FAIL: boot $name timed out after ${TIMEOUT}s"
        tail -n 80 "$log" 2>/dev/null || true
        return 1
    fi
    [ -f "$log" ] || { echo "FAIL: boot $name left no serial log"; return 1; }
}

# check NAME STAGE: boot NAME's serial log and mirror log, against STAGE.
check() {
    python3 -I - "$LOGDIR/lx_linux_$1.log" "$LOGDIR/mirror-$1.log" "$2" "$PACKAGE" <<'PY'
import sys
log = open(sys.argv[1], "rb").read()
served = open(sys.argv[2], "rb").read()
stage = sys.argv[3]
package = sys.argv[4].encode()
fail = False


def bad(why):
    global fail
    print("FAIL (%s): %s" % (stage, why))
    fail = True


for word in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit"):
    if word in log:
        bad("found " + word.decode())
if b"[netd] configured " not in log:
    bad("netd took no lease")
fetched = b"GET /alpine/main/x86_64/" + package + b"-"
if stage == "install":
    marks = [
        b"linuxinit: start",
        b"linux: making the Alpine root",
        b"Linux ",
        b"linuxinit: uname ok",
        b"linuxinit: note ok",
        b"alpine:~$ ",
        b"x86_64",
        b"status-130",
        b"linuxinit: shell ok",
        b"repository-set",
        b"Installing " + package,
        b"linuxinit: apk ok",
        b" directories, ",
        b"linuxinit: pkg ran",
        b"linuxinit: done",
        b"[exit] init exited with code 0",
    ]
    if b"GET /alpine/main/x86_64/APKINDEX.tar.gz 200" not in served:
        bad("the mirror served no index")
    if fetched not in served:
        bad("the mirror served no " + package.decode())
else:
    marks = [
        b"[OK] Persistent storage (goliath image: boot 2",
        b"linuxinit: start",
        b" directories, ",
        b"linuxinit: pkg persisted",
        b"linuxinit: done",
        b"[exit] init exited with code 0",
    ]
    if b"linux: making the Alpine root" in log:
        bad("the Alpine root was made again: /home did not persist")
    if fetched in served:
        bad(package.decode() + " was fetched again")
pos = 0
for mark in marks:
    at = log.find(mark, pos)
    if at < 0:
        bad("missing " + mark.decode())
        break
    pos = at + len(mark)
sys.exit(1 if fail else 0)
PY
    local status=$?
    if [ "$status" -ne 0 ]; then
        echo "----- serial ($1) -----"
        tail -n 200 "$LOGDIR/lx_linux_$1.log" || true
        echo "----- mirror ($1) -----"
        cat "$LOGDIR/mirror-$1.log" || true
    fi
    return "$status"
}

boot install install || exit 1
check install install || exit 1
echo "PASS (install): linux uname, a note in ~ read natively, ash with Ctrl-C, apk add $PACKAGE from the mirror, $PACKAGE ran"
boot reboot persisted || exit 1
check reboot persisted || exit 1
echo "PASS (reboot): $PACKAGE ran from the persisted /home and was not fetched again"
exit 0
