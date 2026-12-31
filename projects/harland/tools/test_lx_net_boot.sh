#!/bin/bash
# lx run's container networking (docs/OCI.md section 5 and Done when 3):
# each container its own port on netd's lx0 bridge.
#
# c8init is init. The host runs tools/oci_registry_fixture.py, a local
# registry serving the nginx:alpine and alpine:3.20 Docker Hub served when
# projects/oci recorded its pulls (pinned in oci's transcripts.lock and
# cached by sha256, so the test is hermetic once the cache holds them),
# and a plain web server whose /c8.txt says `c8 host fixture`. QEMU's user
# network shows both to the guest at 10.0.2.2. Init runs
# `lx run -p 8080:80 --name web nginx:alpine`, then alpine:3.20 containers
# that fetch web's welcome page by web's address and by its name, show
# their own address with `ip addr`, and fetch the host's /c8.txt through
# netd's NAT. Then this script fetches the welcome page itself, from
# 127.0.0.1:<forward>, which QEMU's hostfwd sends to the lease's port 8080
# and netd's DNAT rule to web's port 80.
#
# The guest runs on harland's SVM backend under TCG, or on the host's own SVM
# or VMX with LX_BACKEND.
#
# Usage: tools/test_lx_net_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        LX_BACKEND=B   svm (TCG, the default), svm-kvm or vmx (accel.sh)
#        BOOT_TIMEOUT=N seconds the boot may take (default 1500; TCG: x4)
#        KEEP_WORK=DIR  qemu writes the serial log there as it runs
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#        OCI_FIXTURE_CACHE, OCI_FIXTURE_URL   as projects/oci's tests take them
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing,
# a transcript cannot be had, or a fixture's port is taken.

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
command -v curl >/dev/null || setup_error "curl not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

FIXTURE="$SCRIPT_DIR/oci_registry_fixture.py"
NGINX="$(python3 -I "$FIXTURE" fetch nginx-alpine)" || setup_error "the nginx:alpine transcript cannot be had"
ALPINE="$(python3 -I "$FIXTURE" fetch alpine-3.20)" || setup_error "the alpine:3.20 transcript cannot be had"

free_port() {
    python3 -I -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])'
}
REGISTRY_PORT="$(free_port)"
HOST_PORT="$(free_port)"
FORWARD="$(free_port)"
[ -n "$REGISTRY_PORT" ] && [ -n "$HOST_PORT" ] && [ -n "$FORWARD" ] || setup_error "no free port on 127.0.0.1"

. "$SCRIPT_DIR/accel.sh"
accel_lx "${LX_BACKEND:-svm}" +rdrand
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-1500}")

. "$HARLAND_DIR/tools/os_out.sh"
. "$SCRIPT_DIR/server_ready.sh"
os_out_build

( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" ) || { echo "FAIL: lx did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
INIT_ELF="$ROOT_DIR/projects/lx/build/debug/c8init.elf"
NETD_ELF="$INITRAMFS_BIN/netd.elf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$INIT_ELF" "$NETD_ELF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
OUT="$WORK"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    OUT="$KEEP_WORK"
fi
LOG="$OUT/lx_net_boot.log"
REG_LOG="$OUT/registry.log"
HOST_LOG="$OUT/host.log"
PAGE="$OUT/welcome.html"
: > "$REG_LOG"
: > "$HOST_LOG"
: > "$LOG"
REGISTRY_PID=""
HOST_PID=""
QEMU_PID=""
cleanup() {
    for pid in "$QEMU_PID" "$REGISTRY_PID" "$HOST_PID"; do
        [ -n "$pid" ] && kill "$pid" 2>/dev/null
    done
    wait 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$INIT_ELF" "$BINDIR/c8init.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
cp "$NETD_ELF" "$BINDIR/netd.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init c8init \
    --file "$LXK_ELF:/bin/lxk.elf" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
# Every user spawn is homed on the AP, netd's CPU, as test_lx_oci_boot.sh's.
printf 'place-ap -- registry=%s fixture=%s\n' "$REGISTRY_PORT" "$HOST_PORT" > "$ESP/harland/cmdline"

VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

REG_ERR="$WORK/registry.err"
exec 4< <(exec python3 -I "$FIXTURE" serve --port "$REGISTRY_PORT" --log "$REG_LOG" \
    --transcript "$NGINX" --repo library/nginx:alpine \
    --transcript "$ALPINE" --repo library/alpine:3.20 \
    --lifetime "$((TIMEOUT + 60))" 2>"$REG_ERR")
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

SITE="$WORK/site"
mkdir -p "$SITE"
echo "c8 host fixture" > "$SITE/c8.txt"
python3 -I -m http.server --bind 127.0.0.1 --directory "$SITE" "$HOST_PORT" >"$HOST_LOG" 2>&1 &
HOST_PID=$!

echo "--- boot: lx run on the lx0 bridge (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split \
    "${ACCEL_ARGS[@]}" -smp 3 -m 3G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "file=fat:rw:$ESP,format=raw,if=none,id=boot" \
    -device "virtio-blk-pci,drive=boot,bootindex=1" \
    -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:$FORWARD-:8080" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# Until init is ready for the host, fails, or the kernel stops.
deadline=$((SECONDS + TIMEOUT))
state=timeout
while kill -0 "$QEMU_PID" 2>/dev/null; do
    if grep -aqE "c8: FAIL|KERNEL PANIC|EXCEPTION|\[exit\] init exited" "$LOG"; then
        state=failed
        break
    fi
    if grep -aqF "c8: ready for the host" "$LOG"; then
        state=ready
        break
    fi
    [ "$SECONDS" -ge "$deadline" ] && break
    sleep 2
done
[ "$state" = timeout ] && ! kill -0 "$QEMU_PID" 2>/dev/null && state=failed

# The published port: hostfwd to the lease's 8080, netd's DNAT to web:80.
served=0
if [ "$state" = ready ]; then
    for _ in $(seq 1 30); do
        if curl -s -m 30 -o "$PAGE" "http://127.0.0.1:$FORWARD/" && grep -qF "Welcome to nginx!" "$PAGE"; then
            served=1
            break
        fi
        sleep 2
    done
fi
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""

python3 -I - "$LOG" "$state" "$served" "$HOST_LOG" <<'PY'
import re
import sys
# lx marks the serial terminal's foreground with OSC sequences (ESC ] .. BEL);
# a terminal shows none of them, so neither does a line compared here.
log = re.sub(rb"\x1b\][^\x07]*\x07", b"", open(sys.argv[1], "rb").read())
state, served = sys.argv[2], sys.argv[3] == "1"
host = open(sys.argv[4]).read()
fail = False
if state == "timeout":
    print("FAIL: timed out before init was ready for the host")
    fail = True
for bad in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit", b"c8: FAIL"):
    if bad in log:
        print("FAIL: found", bad.decode())
        fail = True
lines = [raw[:-1] if raw.endswith(b"\r") else raw for raw in log.split(b"\n")]
pos = 0
marks = (
    b"c8: start",
    b"c8: pulled nginx:alpine and alpine:3.20",
    b"c8: web's nginx started its workers",
    b"c8: web is at 10.88.",
    b"c8: alpine reached web at http://10.88.",
    b"c8: alpine reached web by its name",
    b"inet 10.88.",
    b"c8: ip addr shows the container's own address",
    b"c8 host fixture",
    b"c8: alpine reached the host through NAT",
    b"c8: ready for the host",
)
for mark in marks:
    found = next((i for i in range(pos, len(lines)) if lines[i].strip().startswith(mark)), -1)
    if found < 0:
        print("FAIL: missing", mark.decode())
        fail = True
        break
    pos = found + 1
web = re.search(rb"c8: web is at (10\.88\.\d+\.\d+)", log)
own = re.findall(rb"inet (10\.88\.\d+\.\d+)/16", log)
if web and own and all(a == web.group(1) for a in own):
    print("FAIL: ip addr showed web's address, not the container's own")
    fail = True
if "GET /c8.txt" not in host:
    print("FAIL: the host's fixture saw no request through NAT")
    fail = True
if state == "ready" and not served:
    print("FAIL: the host got no welcome page from the published port")
    fail = True
if fail:
    sys.exit(1)
print("PASS: web served by address, by name and through -p 8080:80; ip addr shows the container's own address; NAT reached the host")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 200 "$LOG" || true
    echo "----- qemu -----"
    cat "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
exit 0
