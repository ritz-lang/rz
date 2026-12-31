#!/bin/bash
# lx run (docs/OCI.md, Done when 1 and 2, and section 4): an image pulled
# from a registry, unpacked and run as an lx island; images, ps, rm and rmi
# around it; and the image store's layers, shared, cloned and freed.
#
# ociinit is init. The host runs tools/oci_registry_fixture.py, a local
# registry serving the alpine:3.20 Docker Hub served when projects/oci
# recorded its pull (the transcript is pinned in oci's transcripts.lock and
# cached by sha256), so the test is hermetic once the cache holds it.
# QEMU's user network shows it to the guest at 10.0.2.2, and init names it
# lx's mirror. Init then runs `lx run alpine:3.20 -- cat /etc/os-release`,
# which pulls, unpacks and prints Alpine's release; `lx run --rm`, which
# prints it again and removes its container as it exits; `lx run -it alpine:3.20
# sh` on a terminal, which says hi and exits 3; and `lx images`, `lx ps
# -a`, `lx rm` and `lx rmi`. A blank second disk is the storage pool the image
# store is in: `lx run layered:1`, alpine with one small layer more, must
# grow it by the top layer only, a container's writes and chowns must not
# reach the next one, and rmi must give the space back; goliath2 then checks
# the pool. test_lx_docker_boot.sh has no pool, and runs without one's
# layers. The registry's log must show the pull: the
# tag, the amd64 manifest, the config and the layer, each once.
#
# The guest runs on harland's SVM backend under TCG, or on the host's own SVM
# or VMX with LX_BACKEND.
#
# Usage: tools/test_lx_oci_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        LX_BACKEND=B   svm (TCG, the default), svm-kvm or vmx (accel.sh)
#        BOOT_TIMEOUT=N seconds the boot may take (default 900; TCG: x4)
#        KEEP_WORK=DIR  qemu writes the serial log there as it runs
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#        OCI_FIXTURE_CACHE, OCI_FIXTURE_URL   as projects/oci's tests take them
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing,
# the transcript cannot be had, or the registry's port is taken.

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
command -v truncate >/dev/null || setup_error "truncate not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

TRANSCRIPT="$(python3 -I "$SCRIPT_DIR/oci_registry_fixture.py" fetch alpine-3.20)" \
    || setup_error "the alpine:3.20 transcript cannot be had"

REGISTRY_PORT="$(python3 -I -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')"
[ -n "$REGISTRY_PORT" ] || setup_error "no free port on 127.0.0.1"

. "$SCRIPT_DIR/accel.sh"
accel_lx "${LX_BACKEND:-svm}" +rdrand
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-900}")

. "$HARLAND_DIR/tools/os_out.sh"
. "$SCRIPT_DIR/server_ready.sh"
os_out_build

( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" ) || { echo "FAIL: lx did not build"; exit 1; }
( cd "$ROOT_DIR" && ./rz build goliath >/dev/null ) || { echo "FAIL: goliath did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
INIT_ELF="$ROOT_DIR/projects/lx/build/debug/ociinit.elf"
NETD_ELF="$INITRAMFS_BIN/netd.elf"
GOLIATH2="$PROJECTS_DIR/goliath/build/debug/goliath2"
STORAGE_SIZE=1G
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$INIT_ELF" "$NETD_ELF" "$GOLIATH2"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_oci_boot.log"
REG_LOG="$WORK/registry.log"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOG="$KEEP_WORK/lx_oci_boot.log"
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

STORAGE="$WORK/storage.img"
truncate -s "$STORAGE_SIZE" "$STORAGE" || { echo "FAIL: no storage disk"; exit 1; }

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$INIT_ELF" "$BINDIR/ociinit.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
cp "$NETD_ELF" "$BINDIR/netd.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init ociinit \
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
    --log "$REG_LOG" --transcript "$TRANSCRIPT" --layered library/layered:1 --lifetime "$((TIMEOUT + 60))" 2>"$REG_ERR")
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

echo "--- boot: lx run from a local registry (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split \
    "${ACCEL_ARGS[@]}" -smp 3 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "file=fat:rw:$ESP,format=raw,if=none,id=boot" \
    -device "virtio-blk-pci,drive=boot,bootindex=1" \
    -drive "file=$STORAGE,format=raw,if=none,id=storage" \
    -device "virtio-blk-pci,drive=storage" \
    -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -netdev user,id=net0
rc=$?

if [ "$rc" -eq 124 ]; then
    echo "FAIL: timed out after ${TIMEOUT}s"
    tail -n 80 "$LOG" 2>/dev/null || true
    exit 1
fi
[ -f "$LOG" ] || { echo "FAIL: no serial log"; exit 1; }

python3 -I - "$LOG" "$REG_LOG" <<'PY'
import re
import sys
# lx marks the serial terminal's foreground with OSC sequences (ESC ] .. BEL);
# a terminal shows none of them, so neither does a line compared here.
log = re.sub(rb"\x1b\][^\x07]*\x07", b"", open(sys.argv[1], "rb").read())
requests = open(sys.argv[2]).read().split("\n")
fail = False
for bad in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit", b"oci: FAIL"):
    if bad in log:
        print("FAIL: found", bad.decode())
        fail = True
lines = [raw[:-1] if raw.endswith(b"\r") else raw for raw in log.split(b"\n")]
pos = 0
marks = (
    b"oci: start",
    b'PRETTY_NAME="Alpine Linux v3.20"',
    b"oci: alpine's release printed, exit 0",
    b'PRETTY_NAME="Alpine Linux v3.20"',
    b"oci: lx run --rm printed it again and left no container",
    b"hi",
    b"oci: interactive shell said hi and exited 3",
    b"oci: images and ps list them; rmi refuses an image in use",
    b"the top layer",
    b"oci: two images share alpine's layer",
    b"oci: a container's writes and owners stay its own",
    b"Untagged: alpine:3.20",
    b"oci: rm and rmi left no container and no image",
    b"oci: all done",
)
for mark in marks:
    found = next((i for i in range(pos, len(lines)) if lines[i].strip() == mark), -1)
    if found < 0:
        print("FAIL: missing", mark.decode())
        fail = True
        break
    pos = found + 1
if not fail and log.find(b"[exit] init exited with code 0", log.find(b"oci: all done")) < 0:
    print("FAIL: missing [exit] init exited with code 0")
    fail = True
# One pull: the tag, the amd64 manifest, the config and the one layer.
gets = [r for r in requests if r.startswith("GET /v2/library/alpine/")]
want = {
    "GET /v2/library/alpine/manifests/3.20 200": 1,
    "GET /v2/library/alpine/manifests/sha256:": 1,
    "GET /v2/library/alpine/blobs/sha256:": 2,
}
for prefix, n in want.items():
    got = sum(1 for r in gets if r.startswith(prefix))
    if got != n:
        print("FAIL: the registry saw %d request(s) like `%s`, not %d" % (got, prefix, n))
        fail = True
if fail:
    print("----- registry -----")
    print("\n".join(requests))
    sys.exit(1)
print("PASS: lx run pulled alpine:3.20, ran cat and an interactive sh (exit 3), images shared a layer, and images/ps/rm/rmi kept the store")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 200 "$LOG" || true
    exit 1
fi
"$GOLIATH2" check "$STORAGE" || { echo "FAIL: goliath2 check of the storage disk"; exit 1; }
exit 0
