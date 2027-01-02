#!/bin/bash
# Boot Harland with a slirp user network and run `adele agent` rooms, each
# with the steven it starts, against projects/adele/tools/standin.py: the
# Adele server and the Claude API in one hermetic TLS server on the host's
# 127.0.0.1, the guest's 10.0.2.2. No account and no internet are needed.
#
# Before the boot this script makes a throwaway CA and a leaf issued to
# 10.0.2.2 with openssl (test_grab_boot.sh's shape) and stages the CA, a
# token for adele and an account file for steven into the image under
# /etc/standin. tools/adele_session.py then starts ADELE_ROOMS adele agents
# in the background and chats every room ADELE_ROUNDS times; each turn's
# steven runs its Bash tool and answers over TLS. It checks every turn is
# answered in time, that the shell can still start a program and a pipeline
# after each round, and that no process outlives its turn.
#
#   bash projects/indium/tools/test_adele_boot.sh
#   KEEP_WORK=DIR ...         keep the serial, stand-in and openssl logs there
#   ADELE_ROOMS=N ADELE_ROUNDS=N ADELE_TURN_S=S   the session's size
#   STANDIN_ARGS=--realistic  long streamed replies and an MCP call per turn
#   SMP=N                     the guest's CPUs (default 4)
#   STANDIN_HOST=NAME         a name for 10.0.2.2 the guest looks up (default the address)
#   ADELE_SCENARIO=live       one room's life (adele_session.py's header): an
#                             edit and a compound command, a killed steven,
#                             a killed adele, one session throughout
#   ADELE_SCENARIO=answer|dead-api|silent-api|kill-tool|kill-steven   what each turn meets
#                             (adele_session.py's header); the failure ones
#                             restart steven every turn, and check no kernel
#                             pool (/sys/pool) grows and a fresh room answers
#   ADELE_HUNG_LIMIT_S=S      how long adele lets a silent steven run (8)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECTS_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
HARLAND_DIR="$PROJECTS_DIR/harland"
EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v openssl >/dev/null || setup_error "openssl not found (the stand-in's CA and leaf)"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done
. "$HARLAND_DIR/tools/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-900}")
ADELE_SCENARIO="${ADELE_SCENARIO:-answer}"
export ADELE_SCENARIO
# A Bash call that outlasts the turn: a shell, two children and a pipe.
HANGING_TOOL="sleep 600 | cat"
# The name the guest dials the stand-in by: its address, or a name a DNS
# server maps to it, so resolvd is on the path too.
STANDIN_HOST="${STANDIN_HOST:-10.0.2.2}"
export STANDIN_HOST

# The kernel, loader and staged initramfs are the gate's one OS build,
# consumed read-only.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
STANDIN="$PROJECTS_DIR/adele/tools/standin.py"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/rzsh.elf" \
         "$INITRAMFS_BIN/adele.elf" "$INITRAMFS_BIN/steven.elf" "$STANDIN"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
STANDIN_PID=""
cleanup() {
    [ -n "$STANDIN_PID" ] && kill "$STANDIN_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT

make_pki() {
    openssl genpkey -algorithm ed25519 -out "$WORK/ca.key" &&
    openssl req -new -x509 -key "$WORK/ca.key" -out "$WORK/ca.pem" \
        -days 2 -subj "/CN=Ritz Adele Boot CA" \
        -addext "basicConstraints=critical,CA:TRUE" \
        -addext "keyUsage=critical,keyCertSign,cRLSign" &&
    openssl genpkey -algorithm ed25519 -out "$WORK/leaf.key" &&
    openssl req -new -key "$WORK/leaf.key" -out "$WORK/leaf.csr" -subj "/CN=$STANDIN_HOST" &&
    openssl x509 -req -in "$WORK/leaf.csr" -CA "$WORK/ca.pem" -CAkey "$WORK/ca.key" \
        -set_serial 1 -out "$WORK/leaf.pem" -days 2
}
make_pki >"$WORK/openssl.log" 2>&1 \
    || { echo "FAIL: openssl could not make the CA and leaf"; cat "$WORK/openssl.log"; exit 1; }
printf '%s\n' "standin-adele-token" > "$WORK/adele-token"
printf '%s\n' "CLAUDE_CODE_OAUTH_TOKEN=standin-steven-token" > "$WORK/account.env"

services=()
if [ "$ADELE_SCENARIO" = live ]; then
    mkdir -p "$WORK/services"
    cp "$PROJECTS_DIR"/indium/services/{netd,resolvd}.toml "$SCRIPT_DIR"/adele_live/*.toml "$WORK/services/" \
        || setup_error "the service manifests are missing"
    services=(--services "$WORK/services")
fi

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$WORK/ca.pem:/etc/standin/ca.pem" \
    --file "$WORK/adele-token:/etc/standin/adele-token" \
    --file "$WORK/account.env:/etc/standin/account.env" \
    "${services[@]}" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "-- mode=shell services-log=console" > "$WORK/esp/harland/cmdline"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

scenario_args=()
case "$ADELE_SCENARIO" in
    live)
        python3 -I "$SCRIPT_DIR/adele_session.py" live-script > "$WORK/live-script.json" \
            || { echo "FAIL: rendering adele_live/script.json"; exit 1; }
        scenario_args=(--script "$WORK/live-script.json") ;;
    silent-api) scenario_args=(--silent-port-file "$WORK/silent-port") ;;
    kill-tool) scenario_args=(--tool-command "$HANGING_TOOL" --tool-timeout-ms 5000) ;;
    kill-steven) scenario_args=(--tool-command "$HANGING_TOOL" --tool-background --stall-after-tool) ;;
esac
python3 -I "$STANDIN" --cert "$WORK/leaf.pem" --key "$WORK/leaf.key" \
    --port-file "$WORK/port" --log "$WORK/standin.log" ${STANDIN_ARGS:-} "${scenario_args[@]}" \
    --lifetime "$((TIMEOUT + 60))" >/dev/null 2>"$WORK/standin-err.log" &
STANDIN_PID=$!
for _ in $(seq 1 100); do
    [ -s "$WORK/port" ] && break
    sleep 0.1
done
PORT="$(cat "$WORK/port" 2>/dev/null)"
case "$PORT" in
    ''|*[!0-9]*) echo "FAIL: the stand-in did not write its port"
                 cat "$WORK/standin-err.log" 2>/dev/null; exit 1 ;;
esac
if [ "$ADELE_SCENARIO" = silent-api ]; then
    STANDIN_SILENT_PORT="$(cat "$WORK/silent-port" 2>/dev/null)"
    export STANDIN_SILENT_PORT
fi

SERIAL="$WORK/serial.log"
: > "$SERIAL"
echo "=== Boot: adele rooms and their stevens against the stand-in on 127.0.0.1:$PORT ($ADELE_SCENARIO)"
timeout "$TIMEOUT" python3 "$SCRIPT_DIR/adele_session.py" \
    "$SERIAL" "$TIMEOUT" "$PORT" "$WORK/ca.pem" -- \
    qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp "${SMP:-4}" -m 4G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -netdev "user,id=net0"
rc=$?

[ "$rc" -eq 3 ] && setup_error "QEMU could not be started"
grep -aq "KERNEL PANIC\|EXCEPTION" "$SERIAL" && rc=1
if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 150 "$SERIAL" 2>/dev/null
    echo "--- stand-in ---"
    tail -n 80 "$WORK/standin.log" 2>/dev/null
    cat "$WORK/standin-err.log" 2>/dev/null
    exit 1
fi
if [ "$ADELE_SCENARIO" = live ]; then
    echo "PASS (live): a room edits a file and runs a compound command, and keeps its session past a killed steven and a killed adele"
    exit 0
fi
echo "PASS ($ADELE_SCENARIO): adele's stevens end every turn on Harland, rooms side by side, leave no kernel pool fuller and the shell able to spawn"
exit 0
