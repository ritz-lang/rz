#!/bin/bash
# Load for lx on a real CPU: terraform and its random provider, Go programs
# of many threads that fork, talk gRPC over a unix socket and fetch over
# HTTPS, applying and destroying eight random_pet again and again. A
# backend's rare faults (an instruction it gets wrong, a lost wakeup, a
# stale translation) show here and not in the suites' single runs. No gate
# runs it: the provider comes from HashiCorp's registry.
#
# Each VM boots Indium's shell with a NIC, and runs GUESTS `linux`
# containers one after the other. Each makes a fresh directory and runs
# `init` once, then `apply` and `destroy` CYCLES times. Every step must exit
# 0, with no SIGILL in what it printed.
#
# Usage: tools/lx_terraform.sh OUT
#        VMS=N          VMs at once, 2 GiB each (default 3)
#        GUESTS=N       containers a VM runs (default 8)
#        CYCLES=N       applies and destroys in each (default 6)
#        LX_BACKEND=B   svm (TCG, the default), svm-kvm or vmx (accel.sh)
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        STEP_TIMEOUT=N seconds a container may take (default 900; TCG: x4)
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#
# OUT gets each VM's serial log and session. The last line is the total:
# `terraform: N of M steps exit 0, S SIGILL lines`.
#
# Exit: 0 pass; 1 a step or a build failed; 2 usage; 3 a tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

[ $# -eq 1 ] || { echo "usage: $0 OUT" >&2; exit 2; }
mkdir -p "$1" || exit 2
rm -f "$1"/vm*.log "$1"/vm*.out     # the total counts every log here
OUT="$(cd "$1" && pwd)"
VMS="${VMS:-3}" GUESTS="${GUESTS:-8}" CYCLES="${CYCLES:-6}"

setup_error() { echo "SETUP ERROR: $*" >&2; exit 3; }
for tool in qemu-system-x86_64 qemu-img python3; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
for p in "${OVMF_CODE:-}" /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
    if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
done
[ -f "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"

. "$SCRIPT_DIR/accel.sh"
accel_lx "${LX_BACKEND:-svm}" +rdrand
TIMEOUT=$(accel_timeout "${STEP_TIMEOUT:-900}")
. "$SCRIPT_DIR/os_out.sh"
. "$SCRIPT_DIR/esp_disk.sh"
os_out_build
INDIUM_DIR="$PROJECTS_DIR/indium"

WORK="$(mktemp -d)"
SERVER=""
cleanup() {
    [ -n "$SERVER" ] && kill "$SERVER" 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT

# What the guests fetch from the host: terraform, and the load itself.
mkdir "$WORK/www"
python3 "$SCRIPT_DIR/alpine_tree.py" terraform "$WORK/www/terraform" >/dev/null || { echo "FAIL: terraform was not fetched"; exit 1; }
cat > "$WORK/www/load.sh" <<'SH'
dir=/root/pets-$1
rm -rf "$dir"; mkdir -p "$dir"; cd "$dir" || exit 1
cat > main.tf <<'TF'
terraform {
  required_providers {
    random = { source = "hashicorp/random" }
  }
}
resource "random_pet" "pet" {
  count = 8
}
TF
ok=0 bad=0
step() {
    /root/terraform "$@" -no-color > step.log 2>&1
    rc=$?
    cat step.log >> all.log
    if [ "$rc" -eq 0 ]; then ok=$((ok + 1)); return; fi
    bad=$((bad + 1))
    echo "step-failed $1 exit $rc"
    tail -n 40 step.log
}
step init
i=0
while [ "$i" -lt "$2" ]; do
    step apply -auto-approve
    step destroy -auto-approve
    i=$((i + 1))
done
echo "batch-done $1 ok=$ok bad=$bad sigill=$(grep -c SIGILL all.log)"
SH
python3 -I - "$WORK/www" "$WORK/port" <<'PY' &
import http.server
import os
import pathlib
import sys


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


root, port = sys.argv[1:3]
os.chdir(root)
with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet) as server:
    pathlib.Path(port).write_text(str(server.server_address[1]))
    server.serve_forever()
PY
SERVER=$!
for _ in $(seq 100); do [ -s "$WORK/port" ] && break; sleep 0.1; done
[ -s "$WORK/port" ] || { echo "FAIL: the file server did not start"; exit 1; }
PORT="$(cat "$WORK/port")"

read -r -a ALPINE_FILE < <(make -s --no-print-directory -C "$INDIUM_DIR" print-alpine-file) \
    || { echo "FAIL: the pinned minirootfs was not fetched"; exit 1; }
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$SCRIPT_DIR/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    "${ALPINE_FILE[@]}" --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
make -s --no-print-directory -C "$INDIUM_DIR" print-shell-cmdline > "$ESP/harland/cmdline"

# vm N: one VM's whole load, its session in OUT/vmN.out.
vm() {
    local disk="$WORK/home$1.qcow2"
    cp -r "$ESP" "$ESP$1"
    esp_disk "$ESP$1" || return 1
    qemu-img create -q -f qcow2 "$disk" 8G || return 1
    python3 - "$SCRIPT_DIR" "$OUT/vm$1.log" "$TIMEOUT" "$PORT" "$GUESTS" "$CYCLES" \
        qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
        -machine q35,kernel-irqchip=split -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${ESP_DISK[@]}" \
        -drive "file=$disk,format=qcow2,if=none,id=storage" -device virtio-blk-pci,drive=storage \
        -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on \
        -netdev user,id=net0 > "$OUT/vm$1.out" 2>&1 <<'PY'
import sys

tools, log, timeout, port, guests, cycles, *qemu = sys.argv[1:]
sys.path.insert(0, tools)
import shell_session as ss

host = f"http://10.0.2.2:{port}"


def ends(lines, want):
    # The terminal's own marks (OSC 5465) may precede what a program prints.
    return any(line.endswith(want) for line in lines)


def batch(n):
    want = f"batch-done {n} ok={1 + 2 * int(cycles)} bad=0 sigill=0"
    return (f"linux --root sh /root/load.sh {n} {cycles}", want, lambda ls: ends(ls, want))


ss.SESSION = [
    (f"linux --root sh -c 'cd /root && wget -q {host}/load.sh {host}/terraform && chmod +x terraform && echo fetched'",
     "the guest has terraform", lambda ls: ends(ls, "fetched")),
    *(batch(n) for n in range(1, int(guests) + 1)),
]


def session(con, wait, services=2):
    fails, answered = ss.play_steps(con, ss.SESSION, wait)
    return fails if answered else None


ss.scripted_session = session
sys.exit(ss.main([log, timeout, "--", *qemu]))
PY
}

echo "--- terraform: $VMS VMs x $GUESTS guests x (1 init + $CYCLES applies + $CYCLES destroys), ${ACCEL_ARGS[*]}"
pids=()
for n in $(seq "$VMS"); do vm "$n" & pids+=($!); done
wait "${pids[@]}"

total=$((VMS * GUESTS * (1 + 2 * CYCLES)))
read -r ok sigill < <(cat "$OUT"/vm*.log | tr -d '\r' \
    | awk '/batch-done [0-9]/ { split($3, o, "="); split($5, s, "="); ok += o[2]; ill += s[2] } END { print ok + 0, ill + 0 }')
echo "terraform: $ok of $total steps exit 0, $sigill SIGILL lines"
[ "$ok" -eq "$total" ] && [ "$sigill" -eq 0 ]
