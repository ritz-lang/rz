#!/bin/bash
# lx run --net vf (docs/NETWORK_FASTPATH.md section 3, tier 3g): a
# container on an SR-IOV virtual function of its own.
#
# c8init is init, with `net=vf`. The host runs tools/oci_registry_fixture.py,
# a local registry serving the alpine:3.20 Docker Hub served when
# projects/oci recorded its pull. QEMU's NIC is its 82576 (`-device igb`).
# Init pulls alpine through netd, on the physical function, then runs
# `lx run --net vf alpine:3.20`: the guest kernel drives the VF itself and
# takes a DHCP lease on it. The container shows its address and answers on
# port 8080. This script forwards a host port to that address (QEMU's
# monitor) and reads the container's line through it. The address must not
# be netd's, `ip addr` must show the VF's own MAC and the lease's /24, netd
# must have logged the VF's grant, and the kernel the VF's interrupt going
# into the guest, which spins in user mode beside its server.
#
# Then the Linux rperf in the container serves the host's, over the VF: TCP
# bulk, and TCP and UDP request/response. Each must finish; the numbers are
# TCG's, for rperf's matrix.py (its harland-linux-vf-lx row).
#
# The guest runs on harland's SVM backend under TCG, or on the host's own SVM
# or VMX with LX_BACKEND.
#
# Usage: tools/test_lx_vf_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        LX_BACKEND=B   svm (TCG, the default), svm-kvm or vmx (accel.sh)
#        BOOT_TIMEOUT=N seconds the boot may take (default 1500; TCG: x4)
#        KEEP_WORK=DIR  qemu writes the serial log there as it runs
#        RPERF_SECONDS=N, RPERF_SIZE=N   each run (default 3 s, 64 bytes)
#        OS_PROFILE=release   the release image, lx and rperf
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
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

FIXTURE="$SCRIPT_DIR/oci_registry_fixture.py"
ALPINE="$(python3 -I "$FIXTURE" fetch alpine-3.20)" || setup_error "the alpine:3.20 transcript cannot be had"

free_port() {
    python3 -I -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])'
}
REGISTRY_PORT="$(free_port)"
FORWARD="$(free_port)"
[ -n "$REGISTRY_PORT" ] && [ -n "$FORWARD" ] || setup_error "no free port on 127.0.0.1"

. "$SCRIPT_DIR/accel.sh"
accel_lx "${LX_BACKEND:-svm}" +rdrand
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-1500}")

. "$HARLAND_DIR/tools/os_out.sh"
. "$SCRIPT_DIR/server_ready.sh"
os_out_build

PROFILE_FLAG=()
[ "$OS_PROFILE" = release ] && PROFILE_FLAG=(--release)
for p in lx rperf; do
    ( cd "$ROOT_DIR" && ./rz build "$p" --compiler "$OS_COMPILER" "${PROFILE_FLAG[@]}" ) \
        || { echo "FAIL: $p did not build"; exit 1; }
done
RPERF_SECONDS="${RPERF_SECONDS:-3}"
RPERF_SIZE="${RPERF_SIZE:-64}"
HOST_RPERF="$ROOT_DIR/projects/rperf/build/$OS_PROFILE/rperf"

LX_ELF="$ROOT_DIR/projects/lx/build/$OS_PROFILE/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/$OS_PROFILE/lxk.elf"
LXVF_ELF="$ROOT_DIR/projects/lx/build/$OS_PROFILE/lxvf.elf"
INIT_ELF="$ROOT_DIR/projects/lx/build/$OS_PROFILE/c8init.elf"
NETD_ELF="$INITRAMFS_BIN/netd.elf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$LXVF_ELF" "$INIT_ELF" "$NETD_ELF" "$HOST_RPERF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
OUT="$WORK"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    OUT="$KEEP_WORK"
fi
LOG="$OUT/lx_vf_boot.log"
MONITOR="$WORK/monitor.sock"
REG_LOG="$OUT/registry.log"
: > "$REG_LOG"
: > "$LOG"
REGISTRY_PID=""
QEMU_PID=""
cleanup() {
    for pid in "$QEMU_PID" "$REGISTRY_PID"; do
        [ -n "$pid" ] && kill "$pid" 2>/dev/null
    done
    wait 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT

# The container has no ld.so: rperf's copy for it names none.
GUEST_RPERF="$WORK/rperf"
python3 - "$PROJECTS_DIR/rperf/tools" "$HOST_RPERF" "$GUEST_RPERF" <<'PY' || { echo "FAIL: rperf is no static PIE"; exit 1; }
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from matrix import without_interp
Path(sys.argv[3]).write_bytes(without_interp(Path(sys.argv[2]).read_bytes()))
PY
chmod +x "$GUEST_RPERF"

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$INIT_ELF" "$BINDIR/c8init.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
cp "$NETD_ELF" "$BINDIR/netd.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init c8init \
    --file "$LXK_ELF:/bin/lxk.elf" --file "$LXVF_ELF:/bin/lxvf.elf" \
    --file "$GUEST_RPERF:/bench/rperf" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
# Every user spawn is homed on the AP, netd's CPU, as test_lx_oci_boot.sh's.
printf 'place-ap -- registry=%s net=vf\n' "$REGISTRY_PORT" > "$ESP/harland/cmdline"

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

echo "--- boot: lx run --net vf (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split \
    "${ACCEL_ARGS[@]}" -smp 3 -m 3G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor "unix:$MONITOR,server,nowait" -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "file=fat:rw:$ESP,format=raw,if=none,id=boot" \
    -device "virtio-blk-pci,drive=boot,bootindex=1" \
    -device "igb,netdev=net0,romfile=" \
    -netdev "user,id=net0" >"$WORK/qemu.log" 2>&1 &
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

# One HMP command on QEMU's monitor; its reply on stdout.
monitor() {
    python3 -I - "$MONITOR" "$1" <<'EOF'
import socket, sys, time
s = socket.socket(socket.AF_UNIX)
s.connect(sys.argv[1])
s.settimeout(2)
def drain():
    out = b""
    try:
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            out += chunk
    except socket.timeout:
        pass
    return out
drain()
s.sendall(sys.argv[2].encode() + b"\n")
time.sleep(0.3)
sys.stdout.write(drain().decode(errors="replace"))
EOF
}

# The container's own address, from its `ip addr`, reached from the host.
ADDR="$(tr -d '\r' <"$LOG" | sed -n 's/^ *inet \(10\.0\.2\.[0-9]*\)\/.*/\1/p' | head -n 1)"
served=0
if [ "$state" = ready ] && [ -n "$ADDR" ]; then
    monitor "hostfwd_add net0 tcp:127.0.0.1:$FORWARD-$ADDR:8080" >"$WORK/monitor.log"
    for _ in $(seq 1 30); do
        if timeout 30 bash -c "exec 3<>/dev/tcp/127.0.0.1/$FORWARD && head -n 1 <&3" 2>/dev/null \
            | grep -qF "c8 vf container"; then
            served=1
            break
        fi
        sleep 2
    done
fi
# rperf's three servers, in the order the container starts them.
measured=0
if [ "$served" -eq 1 ]; then
    tcp_port="$(free_port)"
    udp_port="$(python3 -I -c 'import socket; s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
    monitor "hostfwd_add net0 tcp:127.0.0.1:$tcp_port-$ADDR:5201" >>"$WORK/monitor.log"
    monitor "hostfwd_add net0 udp:127.0.0.1:$udp_port-$ADDR:5201" >>"$WORK/monitor.log"
    for mode in tcp-bulk tcp-rr udp-rr; do
        want=$((measured + 1))
        for _ in $(seq 1 120); do
            [ "$(grep -ac '^rperf: listening 5201' "$LOG")" -ge "$want" ] && break
            sleep 1
        done
        case "$mode" in
            tcp-bulk) args=(-p "$tcp_port" -t "$RPERF_SECONDS") ;;
            tcp-rr) args=(-p "$tcp_port" --rr tcp --size "$RPERF_SIZE" --duration "$RPERF_SECONDS") ;;
            udp-rr) args=(-p "$udp_port" --rr udp --size "$RPERF_SIZE" --duration "$RPERF_SECONDS") ;;
        esac
        timeout "$((RPERF_SECONDS * 20 + 120))" "$HOST_RPERF" -c 127.0.0.1 "${args[@]}" \
            >"$OUT/client-$mode.log" 2>&1 || break
        measured=$((measured + 1))
    done
    for _ in $(seq 1 60); do
        grep -aqF "c8: vf measured" "$LOG" && break
        sleep 1
    done
fi
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""

LOG_TEXT="$WORK/clean.log"
tr -d '\r' <"$LOG" >"$LOG_TEXT"
status=0
fail() { echo "FAIL: $*"; status=1; }
[ "$state" = ready ] || fail "init was not ready for the host ($state)"
for bad in "KERNEL PANIC" "EXCEPTION" "[vm] exit" "c8: FAIL"; do
    grep -aqF "$bad" "$LOG_TEXT" && fail "found $bad"
done
netd_addr="$(sed -n 's/^\[netd\] configured \([0-9.]*\)$/\1/p' "$LOG_TEXT" | tail -n 1)"
[ -n "$ADDR" ] || fail "the container showed no address"
[ -n "$netd_addr" ] || fail "netd logged no address"
[ "$ADDR" != "$netd_addr" ] || fail "the container has netd's own address $ADDR"
grep -aqE "^\[netd\] vf: VF [0-9]+ to pid [0-9]+, MAC " "$LOG_TEXT" || fail "netd gave no VF"
link_mac="$(sed -n 's/^ *link\/ether \([0-9a-f:]*\) .*/\1/p' "$LOG_TEXT" | head -n 1)"
vf_mac="$(sed -n 's/^\[netd\] vf: VF [0-9]* to pid [0-9]*, MAC \([0-9a-f:]*\).*/\1/p' "$LOG_TEXT" | head -n 1)"
[ -n "$vf_mac" ] && [ "$link_mac" = "$vf_mac" ] || fail "ip addr shows MAC ${link_mac:-none}, the VF has ${vf_mac:-none}"
grep -aqE "^ *inet $ADDR/24 " "$LOG_TEXT" || fail "ip addr does not show the lease's /24"
grep -aqF "[vm] a device interrupt first goes into a guest" "$LOG_TEXT" || fail "the VF's interrupt never went into the guest"
[ "$served" -eq 1 ] || fail "the host did not reach the container at ${ADDR:-its address}"
[ "$measured" -eq 3 ] || fail "$measured of rperf's 3 runs over the VF finished"
grep -aqF "c8: vf measured" "$LOG_TEXT" || fail "the container's rperf servers did not all end"
grep -ahE "^rperf:" "$OUT"/client-*.log
# A frame that waits for a park to run out waits a second. Three seconds of
# requests hide a few such waits from the p99, not from the p99.9.
for mode in tcp-rr udp-rr; do
    tail_ns="$(sed -nE 's/.* p99_9_ns ([0-9]+).*/\1/p' "$OUT/client-$mode.log" | tail -n 1)"
    [ -n "$tail_ns" ] && [ "$tail_ns" -lt 500000000 ] || fail "$mode: p99.9 is ${tail_ns:-missing} ns: a frame waited out the guest's sleep"
done
[ "$status" -eq 0 ] && echo "PASS: lx run --net vf leased $ADDR (netd $netd_addr) and answered the host on it, its rperf servers too"
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 200 "$LOG" || true
    echo "----- qemu -----"
    cat "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
exit 0
