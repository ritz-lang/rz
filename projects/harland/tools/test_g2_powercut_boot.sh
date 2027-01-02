#!/bin/bash
# The Goliath 2 power-cut soak: /var under writes, fsyncs, renames and
# unlinks, the machine killed at random instants, and after every cut a
# mount, a check of every file and `goliath2 check` of the disk; then a
# flipped block the background scrub repairs.
#
# /var is a pool on the second virtio-blk disk, 36 MiB: the size whose one
# chunk keeps two copies of everything, file data too. The image is the
# Indium shell image (`-- mode=shell`, rzsh on COM1);
# tools/powercut_session.py plays each boot, and /test/powercut
# (tier1/src/powercut.ritz) works and checks:
#
#   cut-N      `powercut check` must find /var in the state some number of
#              its operations left, no fewer than were acknowledged by an
#              fsync before the last cut; the workload goes on from there and
#              QEMU gets SIGKILL a random time in, up to past the 5 s group
#              commit. Every MOUNT_EVERY-th cut falls in the mount instead,
#              around its log replay.
#   idle-K     a file written with no fsync, then 15 s with no input and the
#              cut: the group commits with no syscall to ask it, and a machine
#              that owes no commit writes nothing. On 4 CPUs, then on 1.
#   final      the check again, the idle boots' files too, and an orderly
#              power-off.
#   scrub      copy 1 of a file record is flipped on the disk between boots:
#              the first scrub pass repairs it.
#
# Each boot that gets as far must mount /var read-write, and after each cut
# `goliath2 check` must find the pool clean, or uberblock copies short of the
# newest commit: a cut between the commit's four copy writes leaves that,
# and the next mount rewrites the ring. tools/powercut_ring.py judges such a
# disk (everything else clean, and a scrub of a copy checks clean);
# tools/test_powercut_ring.sh, run first, proves its verdicts.
#
# A SIGKILLed QEMU keeps every write the guest issued, flushed or not. A
# device that loses, reorders or tears unflushed writes, lies about a flush
# or comes back stale is the part of projects/goliath/test/test_crash_paths_*.ritz.
#
# The long run, by hand (>= 500 cuts; 5 lanes of 1 GiB guests):
#   CUTS=100 LANES=5 MEM=1G KEEP_WORK=/tmp/powercut tools/test_g2_powercut_boot.sh
#
# Usage: tools/test_g2_powercut_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image read-only
#        CUTS=N          cuts a lane makes (default 8)
#        LANES=N         lanes at once, each a disk of its own (default 1)
#        SEED=S          seed of the cut times (default: random, printed);
#                        lane L uses S + L
#        CUT_MAX=MS      latest cut after the workload starts (default 6500)
#        MEM=SIZE        the guest's memory (default 2G)
#        BOOT_TIMEOUT=N  seconds to wait for each prompt (default 300; TCG: x4)
#        ACCEL=kvm|tcg   the accelerator (default: KVM where it works; tools/accel.sh)
#        KEEP_WORK=DIR   keep each lane's serial transcripts and storage disk
#                        in DIR/powercut-<lane>
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 = pass; 1 = a check failed or a build failed; 3 = a required tool
#       is missing: a SETUP ERROR, as test_tier1_boot.sh.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
STORAGE_SIZE=36M
CUTS="${CUTS:-8}"
LANES="${LANES:-1}"
MEM="${MEM:-2G}"
SEED="${SEED:-$(( $(od -An -N2 -tu2 /dev/urandom) ))}"
CUT_MIN=100
CUT_MAX="${CUT_MAX:-6500}"
MOUNT_EVERY=4
# A mount with a log to replay takes 300 to 700 ms.
MOUNT_CUT_MAX=800
# The file with several records, and where in one of them a byte is flipped.
RECORDS_FILE=/var/pc/f7
FLIP_AT=40
SCRUB_S=5
# The CPUs of each idle boot.
IDLE_CPUS=(4 1)

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

. "$SCRIPT_DIR/accel.sh"
. "$SCRIPT_DIR/esp_disk.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/rzsh.elf" "$INITRAMFS_TEST/powercut.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
# The host's reader of the pool, built with the OS by build_os.sh.
GOLIATH2="$PROJECTS_DIR/goliath/build/debug/goliath2"
[ -x "$GOLIATH2" ] || setup_error "goliath2 not built: $GOLIATH2 (indium/tools/build_os.sh builds it)"
bash "$SCRIPT_DIR/test_powercut_ring.sh" "$GOLIATH2" || exit 1

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

VARS_SRC=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then VARS_SRC="$p"; break; fi
done

# The functions below run in a lane's subshell: LANE_DIR holds its scratch
# files, LOGS its transcripts, DISK its storage, STATE the operations
# acknowledged so far.

# boot NAME MODE WORDS [CPUS]: one boot of the lane's disk with kernel words
# WORDS on CPUS CPUs (4), on which powercut_session.py plays MODE. Ends the
# lane when it fails.
boot() {
    local name="$1" log="$LOGS/$1.log" esp="$LANE_DIR/esp" vars=() brc
    mkdir -p "$esp/EFI/BOOT" "$esp/harland"
    cp "$LOADER_EFI" "$esp/EFI/BOOT/BOOTX64.EFI"
    cp "$KERNEL_ELF" "$esp/harland/kernel.elf"
    printf '%s\n' "$3 -- mode=shell" > "$esp/harland/cmdline"
    esp_disk "$esp" ide-hd || exit 1
    if [ -n "$VARS_SRC" ]; then
        cp "$VARS_SRC" "$LANE_DIR/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$LANE_DIR/vars.fd")
    fi
    qemu-img create -q -f qcow2 -F qcow2 -b "$WORK/initramfs.qcow2" "$LANE_DIR/initramfs.qcow2"
    python3 "$SCRIPT_DIR/powercut_session.py" "$2" "$STATE" "$log" "$TIMEOUT" -- \
        qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp "${4:-4}" -m "$MEM" \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        "${ESP_DISK[@]}" \
        -device virtio-blk-pci,drive=initramfs \
        -drive "file=$LANE_DIR/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        -device virtio-blk-pci,drive=storage \
        -drive "file=$DISK,format=raw,if=none,id=storage" \
        | sed "s/^/  ($name) /"
    brc=${PIPESTATUS[0]}
    [ "$brc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$log"; then
        echo "FAIL ($name): kernel exception or panic on the serial console"
        brc=1
    fi
    if grep -aqF "[fault]" "$log"; then
        echo "FAIL ($name): a process faulted: $(grep -aF "[fault]" "$log" | head -1 | tr -d '\r')"
        brc=1
    fi
    bash "$SCRIPT_DIR/kernel_complaints.sh" "$log" || brc=1
    local mounted
    mounted="$(tr -d '\r' < "$log" | grep -aoE '\[(OK|!!)\] Persistent storage.*' | tail -1)"
    # A cut in the mount may come before the line; it may not be a bad one.
    if ! grep -qE '^\[OK\]' <<<"$mounted" && ! { [ "${2%%:*}" = mount ] && [ -z "$mounted" ]; }; then
        echo "FAIL ($name): /var did not mount read-write: ${mounted:-no storage line}"
        brc=1
    fi
    if [ "$brc" -ne 0 ]; then
        echo "----- ($name) serial tail -----"
        tail -c 2500 "$log" 2>/dev/null | tr -d '\r'
        echo
        echo "-----------------------"
        exit 1
    fi
}

# pool NAME clean|damaged: goliath2 check of the storage disk says so. A
# disk uberblock copies short counts as clean when powercut_ring.py accepts
# it. Any failure prints the per-label txgs.
pool() {
    local out got=clean
    out="$("$GOLIATH2" check "$DISK" 2>&1)" || got=damaged
    if [ "$got" = damaged ] && [ "$2" = clean ]; then
        if out="$(python3 "$SCRIPT_DIR/powercut_ring.py" judge "$GOLIATH2" "$DISK" 2>&1)"; then
            echo "$out" | sed "s/^/  ($1) /"
            echo "PASS ($1): goliath2 check finds the storage disk uberblock copies short, which the next mount rewrites"
            return
        fi
        echo "$out" | sed "s/^/  ($1) /"
        echo "FAIL ($1): goliath2 check finds the storage disk damaged, want clean"
        exit 1
    fi
    if [ "$got" != "$2" ]; then
        echo "$out" | head -30 | sed "s/^/  ($1) /"
        python3 "$SCRIPT_DIR/powercut_ring.py" txgs "$GOLIATH2" "$DISK" 2>&1 | sed "s/^/  ($1) /"
        echo "FAIL ($1): goliath2 check finds the storage disk $got, want $2"
        exit 1
    fi
    echo "PASS ($1): goliath2 check finds the storage disk $got"
}

# Invert a byte of copy 1 of the first record of RECORDS_FILE.
flip() {
    local at
    at="$("$GOLIATH2" locate "$DISK" "$RECORDS_FILE" | sed -n "s/^record 0 copy 1 device 0 byte //p")"
    [ -n "$at" ] || { echo "FAIL: goliath2 locate names no copy 1 of record 0 of $RECORDS_FILE"; exit 1; }
    python3 - "$DISK" $((at + FLIP_AT)) <<'PY' || { echo "FAIL: could not flip a byte"; exit 1; }
import sys
with open(sys.argv[1], "r+b") as disk:
    disk.seek(int(sys.argv[2]))
    byte = disk.read(1)[0]
    disk.seek(-1, 1)
    disk.write(bytes([byte ^ 0xFF]))
PY
}

# random_ms LOW HIGH: sets MS. Not in a subshell: RANDOM must advance.
random_ms() { MS=$(( $1 + (RANDOM * 32768 + RANDOM) % ($2 - $1 + 1) )); }

lane() {
    local i
    RANDOM=$((SEED + $1))
    LANE_DIR="$WORK/lane-$1"
    LOGS="$LANE_DIR"
    # A gate's timeout SIGKILLs the step, and no trap runs then.
    [ -n "${KEEP_WORK:-}" ] && LOGS="$KEEP_WORK/powercut-$1"
    mkdir -p "$LANE_DIR" "$LOGS"
    DISK="$LOGS/storage.raw"
    STATE="$LANE_DIR/acknowledged"
    echo 0 > "$STATE"
    rm -f "$DISK"
    qemu-img create -q -f raw "$DISK" "$STORAGE_SIZE" || { echo "FAIL: qemu-img create failed"; exit 1; }
    for i in $(seq 1 "$CUTS"); do
        if [ $((i % MOUNT_EVERY)) -eq 0 ]; then
            random_ms 0 "$MOUNT_CUT_MAX"
            boot "cut-$i" "mount:$MS" ""
        else
            random_ms "$CUT_MIN" "$CUT_MAX"
            boot "cut-$i" "cut:$MS" ""
        fi
        pool "cut-$i" clean
    done
    for i in "${!IDLE_CPUS[@]}"; do
        boot "idle-$((i + 1))" "idle:$((i + 1))" "" "${IDLE_CPUS[$i]}"
        pool "idle-$((i + 1))" clean
    done
    boot final "final:${#IDLE_CPUS[@]}" ""
    pool final clean
    flip
    pool "before the scrub" damaged
    boot scrub scrub "scrub-pass=$SCRUB_S"
    pool scrub clean
    echo "PASS: lane $1: $CUTS cuts, ${#IDLE_CPUS[@]} after an idle spell, $(cat "$STATE") operations acknowledged, and the scrub repaired a flipped block"
}

echo "power cuts: $LANES lanes of $CUTS, SEED=$SEED"
started=$SECONDS
rc=0
pids=()
for l in $(seq 0 $((LANES - 1))); do
    ( lane "$l" ) > >(sed -u "s/^/[$l] /") 2>&1 &
    pids+=($!)
done
for pid in "${pids[@]}"; do
    wait "$pid"
    lrc=$?
    [ "$lrc" -gt "$rc" ] && rc=$lrc
done
if [ "$rc" -ne 0 ]; then
    echo "FAIL: a lane failed; SEED=$SEED"
    exit "$rc"
fi
echo "PASS: /var survives $((LANES * CUTS)) power cuts and a flipped block ($((SECONDS - started)) s)"
