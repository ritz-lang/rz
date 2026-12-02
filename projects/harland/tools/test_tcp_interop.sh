#!/bin/bash
# The netstack TCP core against Linux's TCP (docs/TCP.md section 9): a tun
# device joins tools/tcp_interop (the core, netstack's [[bin]]) to
# tools/tcp_interop_peer.py (a Linux socket), and 16 MiB goes each way at
# each loss rate, through the same seeded faults as the host harness.
#
#   bash projects/harland/tools/test_tcp_interop.sh
#   SKIP_BUILD=1 bash ...       reuse the tcp_interop the last run built
#   LOSSES="0 10000 50000"      loss rates to run, in parts per million
#   INTEROP_BYTES=N             bytes each way (default 16 MiB)
#
# Making the device and giving Linux its address needs CAP_NET_ADMIN. Without
# it the script prints `SKIP: <reason>` and exits 77: a skip is not a pass.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
ROOT_DIR="$(cd "$HARLAND_DIR/../.." && pwd)"
EXIT_SKIP=77
TUN="rztcp$$"
LINUX_IP=10.77.0.1
CORE_IP=10.77.0.2
PORT=7005
BYTES="${INTEROP_BYTES:-16777216}"
LOSSES="${LOSSES:-0 10000 50000}"
SEED="${INTEROP_SEED:-5152}"
BIN="$HARLAND_DIR/netstack/build/debug/tcp_interop"

skip() { echo "SKIP: $*"; exit "$EXIT_SKIP"; }
setup_error() { echo "SETUP ERROR: $*" >&2; exit 3; }
command -v ip >/dev/null || skip "no ip(8) to make a tun device"
command -v python3 >/dev/null || setup_error "python3 not found"
[ -c /dev/net/tun ] || skip "no /dev/net/tun"

WORK="$(mktemp -d)"
cleanup() {
    ip tuntap del dev "$TUN" mode tun >/dev/null 2>&1
    rm -rf "$WORK"
}
trap cleanup EXIT

if ! ip tuntap add dev "$TUN" mode tun user "$(id -u)" 2>"$WORK/tuntap.err"; then
    skip "cannot make a tun device ($(tr -d '\n' <"$WORK/tuntap.err")); Linux interop needs CAP_NET_ADMIN"
fi
ip addr add "$LINUX_IP/30" dev "$TUN" || setup_error "cannot address $TUN"
ip link set "$TUN" up || setup_error "cannot bring $TUN up"

if [ "${SKIP_BUILD:-0}" != "1" ]; then
    (cd "$ROOT_DIR" && ./rz build projects/harland/netstack) >"$WORK/build.log" 2>&1 \
        || { cat "$WORK/build.log"; echo "FAIL: building tcp_interop"; exit 1; }
fi
[ -x "$BIN" ] || { echo "FAIL: not built: $BIN"; exit 1; }

rc=0
for loss in $LOSSES; do
    python3 -I "$SCRIPT_DIR/tcp_interop_peer.py" --listen "$LINUX_IP" --port "$PORT" \
        --bytes "$BYTES" >"$WORK/peer.out" 2>&1 &
    peer=$!
    # The listener must be up before the SYN leaves.
    for _ in $(seq 1 50); do
        python3 -I -c "import socket,sys; s=socket.socket(); s.settimeout(0.1); sys.exit(s.connect_ex(('$LINUX_IP', $PORT)) != 0)" 2>/dev/null && break
        sleep 0.1
    done
    "$BIN" --tun "$TUN" --local "$CORE_IP" --peer "$LINUX_IP" --port "$PORT" \
        --bytes "$BYTES" --seed "$SEED" --loss "$loss" >"$WORK/core.out" 2>&1
    core=$?
    wait "$peer"
    prc=$?
    if [ "$core" -eq 0 ] && [ "$prc" -eq 0 ]; then
        echo "PASS (loss $loss ppm): $(cat "$WORK/core.out")"
        cat "$WORK/peer.out"
    else
        echo "FAIL (loss $loss ppm): core exit $core, peer exit $prc"
        cat "$WORK/core.out" "$WORK/peer.out"
        rc=1
    fi
done
exit "$rc"
