#!/bin/bash
# Boot Harland in mode=services with a virtio-net NIC: svcd starts netd with
# a control page, and four /test/swap_check services beside it, and netd is
# swapped live three times (docs/NETD_LIVE_SWAP.md sections 3, 4 and 9)
# while two connections through it carry traffic:
#
#   - stream: the host sends STREAM_BYTES (3 GiB; 256 MiB on TCG) of a pattern
#     (byte i is i mod 251) on 10.0.2.2:8091, and the guest checks every
#     byte and the count;
#   - echo: the host's ticker on 10.0.2.2:8092 sends a line every 100 ms
#     and times each line's echo: the longest wait is what a terminal
#     session through netd would see;
#   - sysfs: the guest reads /sys/net/version without a pause, so a read is
#     in flight at every swap.
#
# Once the stream runs, swap_check asks `svc swap netd --binary PATH
# --skip-rehearsal`, a second apart, to:
#
#   - /test/netd_signed, /bin/netd's bytes: the same build;
#   - /test/netd_strict, whose connection record has a required field this
#     build lacks: refused before Freeze, naming the field;
#   - /test/netd_next, the same field optional: a build one newer;
#   - /test/netd_signed again: the rollback.
#
# Each is signed for netd by a development chain made fresh for
# this boot (tools/pkgkeys.py dev-root), since svcd swaps only to a binary
# whose signature holds. A swap freezes the live
# netd, which writes its state and its virtio-net queues into a buffer svcd
# granted; the successor takes the frozen device whole (no reset), every app
# exchange with it, restores, and serves on. svcd logs each blackout, from
# Freeze to the successor's answer to Adopt.
#
# The checks: three swaps, each logged with its blackout, and the schema
# checks before them; the strict build refused; every byte of the
# stream as sent, and the host saw no reset; every tick echoed, and no echo
# waited longer than the longest blackout plus 250 ms of slack (the echo
# shares the guest's CPUs with the stream's checker), judged by the swaps'
# speed readings around the wait as a blackout is;
# every read of /sys/net/version answered;
# netd was started once and never restarted, no adopt failed, and no netd
# let go of a radio (none is asked for here). Under
# KVM the guest reads steal time, which keeps its idle CPUs from polling
# while a loaded host has vCPUs waiting (kernel/src/proc/idlepoll.ritz), and
# each blackout, less CPU 0's steal inside it, is held to the 20 ms budget
# when the swap's CPUs ran at speed beside the boot's and the host's fastest
# (blackout_judge.py, host_speed.sh); with none at speed the budget is
# INCONCLUSIVE, not failed. Under TCG the freeze limit is looser and the
# budget is not checked, only logged.
#
# With GUEST_CPUS=1 netd shares the BSP with the stream's checker, which runs
# flat out, so it is usually late to Freeze: the boot checks instead that
# svcd homes netd on cpu 0, that the one swap asked for is either refused at
# the freeze deadline with nothing frozen or made, and says which, and that
# netd serves throughout (the stream whole, every tick echoed, every sysfs
# read answered, netd never restarted). The stream is shorter (default
# 256 MiB), and neither the blackout nor the echo's wait is judged, only
# logged: one CPU is not the case the budget is for.
#
#   bash projects/harland/tools/test_netd_swap_live_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial and fixture logs there
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#   STREAM_BYTES=N            the stream's length (default 3 GiB; TCG: 256 MiB)
#   FREEZE_MS=N               the live netd's freeze limit (default 5; TCG: 200)
#   BOOT_TIMEOUT=N            seconds the boot may take (default 600; TCG: x4)
#   GUEST_CPUS=N              the guest's CPUs (default 4; 1: see above)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v sha256sum >/dev/null || setup_error "sha256sum not found (coreutils)"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

# The binaries swapped to, in order; swap_check's `refused:` is one svcd
# must refuse, and `either:` one it may make or refuse.
STEPS=(/test/netd_signed refused:/test/netd_strict /test/netd_next /test/netd_signed)
SWAPS=3
# The swaps swap_check makes again, at most, when svcd leaves a blackout
# unjudged (blackout_judge.py): the last step's binary each time.
REPEATS_MAX=4
GUEST_CPUS="${GUEST_CPUS:-4}"
ECHO_SLACK_MS=250
# One CPU: the one swap, which svcd refuses at the freeze deadline or makes.
if [ "$GUEST_CPUS" -eq 1 ]; then
    STEPS=(either:/test/netd_signed)
    SWAPS=0
    STREAM_BYTES="${STREAM_BYTES:-268435456}"
fi
# The live netd's freeze limit (section 3: 5 ms), and the blackout budget
# (section 9: under 20 ms on KVM). TCG runs every instruction in software.
if [ "$ACCEL" = "kvm" ]; then
    FREEZE_MS="${FREEZE_MS:-5}"
    BUDGET_US=20000
    # Long enough on a quiet host (about 3.5 s a GiB) for the swaps, the
    # repeats of unjudged ones and the second between each.
    STREAM_BYTES="${STREAM_BYTES:-3221225472}"
else
    FREEZE_MS="${FREEZE_MS:-200}"
    BUDGET_US=""
    STREAM_BYTES="${STREAM_BYTES:-268435456}"
fi

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
. "$SCRIPT_DIR/host_speed.sh"
[ -n "$BUDGET_US" ] && host_speed_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/netd.elf" \
         "$INITRAMFS_BIN/svc.elf" "$INITRAMFS_TEST/swap_check.elf" \
         "$INITRAMFS_TEST/netd_next.elf" "$INITRAMFS_TEST/netd_strict.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
QEMU_PID=""
FIXTURE_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "$FIXTURE_PID" ] && kill "$FIXTURE_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

# The manifests: netd with its device and a control page, and swap_check's
# four roles. The swap role starts /bin/svc in its own job with its
# namespace; the stream role writes its marks under /tmp.
MANIFESTS="$WORK/services"
mkdir -p "$MANIFESTS"
cat >"$MANIFESTS/netd.toml" <<'TOML'
name = "netd"
exec = "/bin/netd"
restart = "always"
control = true
cpu = "service"

[[cap]]
kind = "device"
rights = ["assign"]
TOML
role() {
    local name="$1" args="$2" spawns="$3"
    cat >"$MANIFESTS/$name.toml" <<TOML
name = "$name"
exec = "/test/swap_check"
args = [$args]
restart = "never"
spawns = $spawns

[[cap]]
kind = "namespace"
path = "/"
rights = ["read", "write", "execute", "create", "delete", "list"]
TOML
}
role swap_stream "\"stream\", \"$STREAM_BYTES\"" false
role swap_echo "\"echo\"" false
role swap_sysfs "\"sysfs\"" false
role swap_swap "\"swap\", \"$FREEZE_MS\"$(printf ', "%s"' "${STEPS[@]}")" true
cat >>"$MANIFESTS/swap_swap.toml" <<'TOML'

[[cap]]
kind = "connect"
service = "svcd.admin"
rights = ["swap"]
TOML

python3 "$HARLAND_DIR/tools/pkgkeys.py" dev-root --dir "$WORK/keys" >/dev/null \
    || { echo "FAIL: pkgkeys.py dev-root failed"; exit 1; }
# sign BINARY NAME: $WORK/NAME.sig vouches for BINARY's bytes as netd's.
sign() {
    printf 'service = "netd"\nsha256 = "%s"\n' "$(sha256sum "$1" | cut -d' ' -f1)" >"$WORK/$2.index"
    python3 "$HARLAND_DIR/tools/pkgkeys.py" sign-index --cert "$WORK/keys/release.cert" \
        --signer "file:$WORK/keys/release.key" --index "$WORK/$2.index" --out "$WORK/$2.sig" >/dev/null \
        || { echo "FAIL: pkgkeys.py sign-index $2 failed"; exit 1; }
}
sign "$INITRAMFS_BIN/netd.elf" netd_signed
sign "$INITRAMFS_TEST/netd_next.elf" netd_next
sign "$INITRAMFS_TEST/netd_strict.elf" netd_strict

files=(
    --file "$INITRAMFS_BIN/netd.elf:/test/netd_signed"
    --file "$WORK/netd_signed.sig:/test/netd_signed.sig"
    --file "$WORK/netd_next.sig:/test/netd_next.sig"
    --file "$WORK/netd_strict.sig:/test/netd_strict.sig"
)
for m in "$MANIFESTS"/*.toml; do
    files+=(--file "$m:/etc/services/$(basename "$m")")
done
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --dev-keys "$WORK/keys" "${files[@]}" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "-- mode=services" > "$WORK/esp/harland/cmdline"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

# The host's ends, through QEMU's user network (the guest's 10.0.2.2 is
# the host's loopback): the stream on 8091 and the ticker on 8092. The
# ticker runs until $WORK/stop exists, then reports.
python3 - "$WORK" "$STREAM_BYTES" <<'PY' &
import socket, sys, threading, time, os
work, total = sys.argv[1], int(sys.argv[2])
# Every time in the host's logs is seconds since this, so a wait and a
# swap read on one clock.
T0 = time.monotonic()
def clock():
    return time.monotonic() - T0
def log(name, line):
    with open(os.path.join(work, name), "a") as f:
        f.write(line + "\n")
def listener(port):
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", port))
    s.listen(2)
    return s
PERIOD = 251
chunk = bytes(i % PERIOD for i in range(PERIOD * 4096))
def stream(s):
    conn, _ = s.accept()
    log("stream.log", "accepted")
    sent = 0
    began = time.monotonic()
    try:
        while sent < total:
            n = min(len(chunk), total - sent)
            conn.sendall(chunk[:n])
            sent += n
            if sent % (64 << 20) < n:
                log("stream.log", "%.3f s: %d bytes" % (time.monotonic() - began, sent))
        conn.shutdown(socket.SHUT_WR)
        conn.recv(1)
        log("stream.log", "sent %d bytes" % sent)
    except OSError as e:
        log("stream.log", "error after %d bytes: %s" % (sent, e))
    conn.close()
def ticker(s):
    conn, _ = s.accept()
    log("ticker.log", "accepted")
    sent_at = {}
    waits = []
    stop = threading.Event()
    def reader():
        buf = b""
        while True:
            try:
                data = conn.recv(4096)
            except OSError as e:
                log("ticker.log", "read error: %s" % e)
                return
            if not data:
                return
            now = clock()
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                n = int(line.split()[1])
                waits.append((n, sent_at[n], now - sent_at[n]))
    t = threading.Thread(target=reader, daemon=True)
    t.start()
    n = 0
    try:
        while not os.path.exists(os.path.join(work, "stop")):
            sent_at[n] = clock()
            conn.sendall(b"tick %06d\n" % n)
            n += 1
            time.sleep(0.1)
    except OSError as e:
        log("ticker.log", "send error after %d ticks: %s" % (n, e))
    time.sleep(1)
    conn.shutdown(socket.SHUT_WR)
    t.join(5)
    conn.close()
    # Every wait, from when its tick was sent, for blackout_judge.py --echo.
    with open(os.path.join(work, "echo.log"), "w") as f:
        for tick, began, w in waits:
            f.write("tick %d sent at %.3f s waited %d ms\n" % (tick, began, int(w * 1000)))
    worst = max(waits, key=lambda x: x[2], default=(0, 0.0, 0.0))
    log("ticker.log", "ticks %d echoed %d longest %d ms from %.3f s"
        % (n, len(waits), int(worst[2] * 1000), worst[1]))
# The guest's svcd and swap_check lines as the host saw them arrive, on
# the ticker's clock: QEMU writes the serial file as the guest writes the
# UART, and a read every 10 ms places a line within that.
def serial_clock(path, until):
    seen = b""
    pos = 0
    with open(os.path.join(work, "serial.clock.log"), "a") as out:
        while not until.is_set():
            try:
                with open(path, "rb") as f:
                    f.seek(pos)
                    data = f.read()
            except FileNotFoundError:
                data = b""
            now = clock()
            pos += len(data)
            seen += data
            while b"\n" in seen:
                line, seen = seen.split(b"\n", 1)
                line = line.rstrip(b"\r")
                if line.startswith((b"[svcd]", b"[swap_check]")):
                    out.write("%.3f %s\n" % (now, line.decode("utf-8", "replace")))
                    out.flush()
            time.sleep(0.01)
try:
    st, tk = listener(8091), listener(8092)
except OSError as e:
    log("stream.log", "bind failed: %s" % e)
    sys.exit(1)
log("stream.log", "listening")
a = threading.Thread(target=stream, args=(st,))
b = threading.Thread(target=ticker, args=(tk,))
done = threading.Event()
c = threading.Thread(target=serial_clock, args=(os.path.join(work, "serial.log"), done), daemon=True)
a.start(); b.start(); c.start(); a.join(); b.join()
done.set(); c.join(1)
PY
FIXTURE_PID=$!
for _ in $(seq 1 25); do
    grep -q listening "$WORK/stream.log" 2>/dev/null && break
    sleep 0.2
done
grep -q listening "$WORK/stream.log" 2>/dev/null || { echo "FAIL: the host fixtures did not listen"; cat "$WORK/stream.log" 2>/dev/null; exit 1; }

# The host's speed, for the judge, while the host fixtures only listen.
[ -n "$BUDGET_US" ] && host_speed_read
SERIAL="$WORK/serial.log"
: >"$SERIAL"
echo "=== Boot: mode=services, $SWAPS live swaps of netd under a ${STREAM_BYTES}-byte stream, freeze limit ${FREEZE_MS} ms, timeout ${TIMEOUT}s"
qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp "$GUEST_CPUS" -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on \
    -netdev user,id=net0 \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for the swap role's verdict and the
# stream's, for QEMU to exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    if grep -aqE "^\[swap_check\] (done|FAIL)" "$SERIAL"; then
        grep -aqE "^\[swap_check\] (stream: [0-9]+ bytes, every|FAIL)" "$SERIAL" && break
    fi
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from swap_check within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
# Stop the ticker and let it report while the guest still echoes.
: >"$WORK/stop"
for _ in $(seq 1 30); do
    grep -q "longest" "$WORK/ticker.log" 2>/dev/null && break
    sleep 0.2
done
sleep 1
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""
tr -d '\r' <"$SERIAL" >"$WORK/serial.clean.log"
LOG="$WORK/serial.clean.log"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0
has "[init] svcd started" || fail "init did not start svcd"
grep -a "^\[swap_check\] FAIL" "$LOG" | while read -r line; do echo "FAIL: $line"; done
has "[swap_check] FAIL" && ok=0
grep -aE "^\[netd\] (not adopted|adopt failed)" "$LOG" | while read -r line; do echo "FAIL: $line"; done
grep -aqE "^\[netd\] (not adopted|adopt failed)" "$LOG" && ok=0

# Three swaps, each with its blackout, and a repeat for each that swap_check
# made again.
swapped=$(grep -acE "^\[svcd\] swapped netd pid [0-9]+ for pid [0-9]+: blackout [0-9]+ us" "$LOG")
repeated=$(grep -acE "^\[swap_check\] [0-9]+ of [0-9]+ swaps judged: swap " "$LOG")
[ "$repeated" -le "$REPEATS_MAX" ] || fail "swap_check repeated $repeated swaps, past $REPEATS_MAX"
for step in "${STEPS[@]}"; do
    has "[swap_check] swap $step went as it should" || fail "the swap $step did not go as it should"
done
one_cpu_swap=""
if [ "$GUEST_CPUS" -gt 1 ]; then
    [ "$swapped" -eq $((SWAPS + repeated)) ] || fail "svcd swapped netd $swapped time(s), not $SWAPS and $repeated repeated"
elif has "[swap_check] swap either:/test/netd_signed went as it should: swapped"; then
    one_cpu_swap="made"
    [ "$swapped" -eq 1 ] || fail "swap_check says the swap was made, and svcd swapped netd $swapped time(s)"
else
    one_cpu_swap="refused at the freeze deadline ($FREEZE_MS ms), nothing frozen"
    [ "$swapped" -eq 0 ] || fail "swap_check says the swap was refused, and svcd swapped netd $swapped time(s)"
    has "[svcd] failed: swap of netd to /test/netd_signed: netd did not freeze: the service refused: the deadline passed: nothing was frozen; it keeps running" \
        || fail "svcd did not refuse the swap at the freeze deadline with netd running"
fi
# What each binary made of the live state before anything froze: the same
# build reads it whole, the newer one defaults its new field, the rollback
# skips it, and the strict one refuses and is named to the operator. A
# repeat swaps the same build again.
if [ "$GUEST_CPUS" -gt 1 ]; then
    reads=$(grep -aoE "^\[netd\] schema check: .*" "$LOG" | sed 's/^\[netd\] schema check: //')
    expected="the live state reads: 0 fields skipped, 0 defaulted
refused: this build's required field conn.next is not in the state
the live state reads: 0 fields skipped, 1 defaulted
the live state reads: 1 fields skipped, 0 defaulted"
    for _ in $(seq 1 "$repeated"); do
        expected="$expected
the live state reads: 0 fields skipped, 0 defaulted"
    done
    [ "$reads" = "$expected" ] || { fail "the schema checks were not the ones expected:"; echo "$reads"; }
    has "[svcd] refused: swap of netd to /test/netd_strict: the binary cannot read the live state: this build's required field conn.next is not in the state; netd keeps running" \
        || fail "svcd did not refuse the strict build naming the field"
fi
grep -aq "thawed" "$LOG" && fail "a refused swap froze netd"
blackouts=$(grep -aoE "^\[svcd\] swapped netd .*: blackout [0-9]+ us" "$LOG" | grep -oE "[0-9]+ us$" | grep -oE "[0-9]+")
worst_us=0
for b in $blackouts; do
    [ "$b" -gt "$worst_us" ] && worst_us=$b
done
# The budget: met, missed, or not judged when no swap's CPUs ran at speed.
budget_said=""
if [ -n "$BUDGET_US" ] && [ "$SWAPS" -gt 0 ]; then
    python3 "$SCRIPT_DIR/blackout_judge.py" "$LOG" "$BUDGET_US" "$HOST_TICKS" "$HOST_NOTE"
    case $? in
        0) ;;
        4) budget_said=", budget INCONCLUSIVE" ;;
        *) ok=0 ;;
    esac
fi
grep -aE "^\[svcd\] swapped netd" "$LOG" | sed 's/^/  /'

# netd started once by svcd and never restarted: each successor took over.
started=$(grep -ac "^\[svcd\] started netd pid " "$LOG")
[ "$started" -eq 1 ] || fail "svcd started netd $started time(s), not once"
grep -aqE "^\[svcd\] (restarting netd|netd exited)" "$LOG" && fail "svcd restarted netd"
# Nothing in this boot asks for a radio, so netd has none to let go: a
# print in the successor's first pass is a forwarded call in the blackout.
grep -aqE "^\[netd\] radio: " "$LOG" && fail "netd let go of a radio nobody held: $(grep -aE -m1 "^\[netd\] radio: " "$LOG")"
# netd is marked a service holding the NIC's device capability, so svcd's
# netd and each successor run on the AP the kernel pinned the NIC to: on
# the BSP, behind everything else, netd is late to the next swap's Freeze.
homed=$(grep -acE "^\[svcd\] netd pid [0-9]+ is homed on cpu [0-9]+" "$LOG")
swapped=$(grep -acE "^\[svcd\] swapped netd pid " "$LOG")
[ "$homed" -eq $((swapped + 1)) ] || fail "svcd named the home of $homed netd(s), not of its first and $swapped successor(s)"
if [ "$GUEST_CPUS" -gt 1 ]; then
    on_bsp=$(grep -aE -m1 "^\[svcd\] netd pid [0-9]+ is homed on cpu 0\b" "$LOG")
    [ -z "$on_bsp" ] || fail "netd was placed on the BSP with an AP free: $on_bsp"
    # And on the CPU the kernel pinned the NIC to, where the kernel's netd
    # ran: each one polls there, and the NIC's MSI-X stays aimed at it.
    pinned=$(grep -aoE "\[net-ring1\] /bin/netd pid [0-9]+ on cpu [0-9]+" "$LOG" | head -1 | grep -oE "[0-9]+$")
    if [ -z "$pinned" ]; then
        fail "the kernel named no CPU for its netd (\"[net-ring1] /bin/netd pid P on cpu K\")"
    else
        off_pin=$(grep -aE "^\[svcd\] netd pid [0-9]+ is homed on cpu [0-9]+" "$LOG" | grep -avE " on cpu $pinned\b" | head -1)
        [ -z "$off_pin" ] || fail "a netd svcd started is off the NIC's cpu $pinned: $off_pin"
        polling=$(grep -acF "[netd] polling on cpu $pinned: parks after " "$LOG")
        [ "$polling" -ge $((homed + 1)) ] || fail "$polling netd(s) polled on cpu $pinned, not the kernel's and svcd's $homed"
        parked=$(grep -aE -m1 "\[netd\] on cpu [0-9]+: parks after every pass" "$LOG")
        [ -z "$parked" ] || fail "a netd did not poll: $parked"
        aimed=$(grep -aE "\[msix\] NIC .* aimed at cpu [0-9]+" "$LOG" | grep -avE " aimed at cpu $pinned " | head -1)
        [ -z "$aimed" ] || fail "the NIC's interrupt left netd's cpu $pinned: $aimed"
    fi
else
    grep -aqE "^\[svcd\] netd pid [0-9]+ is homed on cpu 0\b" "$LOG" \
        || fail "svcd did not home netd on cpu 0, the one CPU"
fi

# The kernel registered for KVM's steal time: over a whole boot the host
# keeps a vCPU waiting at least once.
if [ "$ACCEL" = "kvm" ]; then
    grep -aqE "^\[swap_check\] cpu 0 steal [1-9][0-9]* ns" "$LOG" || fail "the guest read no steal time under KVM"
fi

# The stream: every byte as sent, and the host saw no reset.
has "[swap_check] stream: $STREAM_BYTES bytes, every byte as sent" || fail "the stream did not arrive whole"
grep -q "^sent $STREAM_BYTES bytes" "$WORK/stream.log" 2>/dev/null || fail "the host's stream did not end cleanly: $(tail -n1 "$WORK/stream.log" 2>/dev/null)"

grep -aqE "^\[swap_check\] sysfs: [1-9][0-9]* reads answered" "$LOG" || fail "/sys/net did not answer through the swaps"
grep -aE "^\[swap_check\] sysfs:" "$LOG" | sed 's/^/  /'

# The ticker: every tick echoed, at any speed, and none waiting past the
# worst blackout and ECHO_SLACK_MS: the echo service shares the guest's CPUs
# with the stream's checker, which runs flat out, so a wait can include a
# scheduler quantum that has nothing to do with netd. A wait over that is
# judged as a blackout is, by the swaps' speed readings around it on the
# host's clock (blackout_judge.py --echo); none at speed leaves it
# INCONCLUSIVE, not failed.
echo_said=""
ticker=$(grep "longest" "$WORK/ticker.log" 2>/dev/null)
echo "  ticker: ${ticker:-no report}"
if [ -z "$ticker" ]; then
    fail "the ticker did not report"
else
    sent=$(echo "$ticker" | awk '{print $2}')
    echoed=$(echo "$ticker" | awk '{print $4}')
    longest=$(echo "$ticker" | awk '{print $6}')
    [ "$sent" -gt 0 ] && [ "$sent" -eq "$echoed" ] || fail "the ticker sent $sent ticks and $echoed came back"
    limit_ms=$(( worst_us / 1000 + ECHO_SLACK_MS ))
    if [ "$SWAPS" -gt 0 ]; then
        python3 "$SCRIPT_DIR/blackout_judge.py" --echo "$WORK/serial.clock.log" "$WORK/echo.log" \
            "$limit_ms" ${BUDGET_US:+"$HOST_TICKS" "$HOST_NOTE"}
        case $? in
            0) ;;
            4) echo_said=", echo INCONCLUSIVE" ;;
            *) ok=0 ;;
        esac
    fi
fi
grep -q "error" "$WORK/ticker.log" 2>/dev/null && fail "the ticker's connection failed: $(grep error "$WORK/ticker.log")"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, netd, swap_check, svc, device) ---"
    grep -aE "^\[(svcd|netd|swap_check|svc|device|init)\]" "$LOG" | tail -n 100
    echo "--- host ---"
    cat "$WORK/stream.log" "$WORK/ticker.log" 2>/dev/null
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- qemu ---"
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
if [ "$GUEST_CPUS" -eq 1 ]; then
    blackout_said=""
    [ "$one_cpu_swap" = "made" ] && blackout_said=", blackout $worst_us us (not judged on one CPU)"
    echo "PASS: netd homed on cpu 0, the one CPU; the swap $one_cpu_swap$blackout_said ($ACCEL)"
    echo "PASS: $STREAM_BYTES bytes streamed through the swap, every byte as sent, no reset"
    echo "PASS: every tick echoed, the longest wait $longest ms (not judged: no blackout on one CPU)"
    exit 0
fi
echo "PASS: a build that requires a field the live state lacks was refused before Freeze, naming it"
echo "PASS: netd swapped live to a build with a new field and back"
echo "PASS: netd swapped live $swapped times, worst blackout $worst_us us (freeze limit $FREEZE_MS ms, $ACCEL$budget_said)"
echo "PASS: $STREAM_BYTES bytes streamed through the swaps, every byte as sent, no reset"
echo "PASS: every tick echoed, the longest wait $longest ms (limit $limit_ms ms$echo_said)"
exit 0
