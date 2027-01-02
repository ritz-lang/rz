#!/bin/bash
# /var's intent log under hard kills: fsynced files survive, unsynced ones
# fall back no further than the last committed group, and the pool on the
# storage disk checks clean after every kill.
#
# /var is a Goliath 2 pool on the second virtio-blk disk. Every /var change
# goes into the pool's intent log as it happens; fsync(fd) on a /var file
# is one log write and a flush; the open group commits on a timer, on the
# dirty limit, on Sync and at power-off; and the boot's mount replays the
# log before /var opens ("kfs: intent log replayed N operations").
#
# The image is the Indium shell image (tools/test_shell_boot.sh: `--
# mode=shell`, rzsh on COM1), the storage disk a raw image the host's
# goliath2 reads. tools/intent_log_session.py plays one boot each, all of
# them on that one disk, with /test/zil_stress (tier1/src/zil_stress.ritz)
# doing the writing and checking:
#
#   run 1..N  `zil_stress check LAST` (from run 2) must find every file up
#             to the highest one fsynced so far intact: its last fsynced
#             state or a later one, never an earlier one, never torn. Then
#             `zil_stress run LAST+1 COUNT` writes, fsyncs and rewrites
#             files, and QEMU gets SIGKILL a random time in: no shutdown, no
#             power-off commit. The highest `zil synced k` seen is the new
#             LAST, and `goliath2 check` of the disk must pass.
#   fault     \harland\fault-sync on the ESP: every save and every fsync
#             fails EIO before writing. `check LAST`, then `zil_stress fault
#             LAST` rewrites f<LAST> and its fsync must report EIO; then
#             `exit`.
#   final     no options: `check LAST` must find f<LAST> as it was before
#             the failed fsync (zil_stress refuses the faulted contents),
#             then `exit` powers off cleanly and `goliath2 check` passes.
#
# Every boot must mount /var ("Persistent storage" on the serial console,
# [OK] on every boot but the fault one), and at least one boot after a kill
# must replay the intent log.
#
# A SIGKILLed QEMU loses nothing it has written to the image file: every
# write the guest issued before the kill is in it, flushed or not. So this
# tests what survives a crash of the machine at any instant, not a device
# that drops or reorders writes it never acknowledged as flushed.
#
# Usage: tools/test_intent_log_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds to wait for each prompt (default 300; TCG: x4)
#        ACCEL=kvm|tcg   the accelerator (default: KVM where it works; tools/accel.sh)
#        KEEP_WORK=DIR   write the serial transcripts (run-N.log, fault.log,
#                        final.log) and the storage disk into DIR
#        ZIL_RUNS=N      kill runs (default 6)
#        ZIL_SEED=S      seed for the kill times (default: random, printed)
#        ZIL_KILL_MAX=MS longest time from `run` to the kill (default 9000:
#                        past the 5 s group commit)
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 = pass; 1 = a check failed or a build failed; 3 = a required tool
#       is missing: a SETUP ERROR, as test_tier1_boot.sh.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
RUNS="${ZIL_RUNS:-6}"
SEED="${ZIL_SEED:-$(( $(od -An -N2 -tu2 /dev/urandom) ))}"
KILL_MIN=300
KILL_MAX="${ZIL_KILL_MAX:-9000}"
# Files one run may write: more than a run reaches before KILL_MAX, few
# enough that N runs fit the disk.
RUN_FILES=20000
STORAGE_SIZE=512M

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
         "$INITRAMFS_BIN/rzsh.elf" "$INITRAMFS_TEST/zil_stress.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
# The host's reader of the pool, built with the OS by build_os.sh.
GOLIATH2="$PROJECTS_DIR/goliath/build/debug/goliath2"
[ -x "$GOLIATH2" ] || setup_error "goliath2 not built: $GOLIATH2 (indium/tools/build_os.sh builds it)"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# Logs and the disk go straight into KEEP_WORK: a gate's timeout SIGKILLs
# the step, and no trap runs then.
LOGS="$WORK"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOGS="$KEEP_WORK"
fi
DISK="$LOGS/storage.raw"
rm -f "$DISK"
qemu-img create -q -f raw "$DISK" "$STORAGE_SIZE" || { echo "FAIL: qemu-img create failed"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

# esp OPTION: an ESP with the shell command line and, unless OPTION is
# empty, the boot option file \harland\OPTION.
esp() {
    local dir="$WORK/esp-${1:-plain}"
    if [ ! -d "$dir" ]; then
        mkdir -p "$dir/EFI/BOOT" "$dir/harland"
        cp "$LOADER_EFI" "$dir/EFI/BOOT/BOOTX64.EFI"
        cp "$KERNEL_ELF" "$dir/harland/kernel.elf"
        printf '%s\n' "-- mode=shell" > "$dir/harland/cmdline"
        [ -n "$1" ] && : > "$dir/harland/$1"
    fi
    echo "$dir"
}

VARS_SRC=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then VARS_SRC="$p"; break; fi
done

# boot NAME OPTION MODE: one boot of the shared disk, the session MODE
# (intent_log_session.py's) on it. Sets RESULT to what the session left in
# its result file. Returns 0 when the boot passed.
RESULT=""
boot() {
    local name="$1" dir log="$LOGS/$1.log" vars=() brc
    dir="$(esp "$2")"
    esp_disk "$dir" ide-hd || return 1
    if [ -n "$VARS_SRC" ]; then
        cp "$VARS_SRC" "$WORK/vars-$name.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars-$name.fd")
    fi
    # A fresh overlay of the initramfs per boot; the storage disk is shared.
    qemu-img create -q -f qcow2 -F qcow2 -b "$WORK/initramfs.qcow2" "$WORK/initramfs-$name.qcow2"
    : > "$WORK/result"
    python3 "$SCRIPT_DIR/intent_log_session.py" "$3" "$log" "$TIMEOUT" "$WORK/result" -- \
        qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        "${ESP_DISK[@]}" \
        -device virtio-blk-pci,drive=initramfs \
        -drive "file=$WORK/initramfs-$name.qcow2,format=qcow2,if=none,id=initramfs" \
        -device virtio-blk-pci,drive=storage \
        -drive "file=$DISK,format=raw,if=none,id=storage" \
        | sed "s/^/  ($name) /"
    brc=${PIPESTATUS[0]}
    RESULT="$(cat "$WORK/result")"
    [ "$brc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$log" 2>/dev/null; then
        sed -n '/EXCEPTION/,/CR2/p' "$log" | head -20
        echo "FAIL ($name): kernel exception or panic on the serial console"
        brc=1
    fi
    if grep -aqF "[fault]" "$log" 2>/dev/null; then
        echo "FAIL ($name): a process faulted: $(grep -aF "[fault]" "$log" | head -1 | tr -d '\r')"
        brc=1
    fi
    bash "$SCRIPT_DIR/kernel_complaints.sh" "$log" || brc=1
    local mounted
    mounted="$(grep -aoE '\[(OK|!!)\] Persistent storage[^\r]*' "$log" | tail -1)"
    if [ "$2" = fault-sync ] && [ -n "$mounted" ]; then
        echo "PASS ($name): /var line under fault-sync: $mounted"
    elif printf '%s' "$mounted" | grep -q '^\[OK\]'; then
        echo "PASS ($name): /var mounted: $mounted"
    else
        grep -aE "Persistent storage|kfs:" "$log" | tr -d '\r' | head -5
        echo "FAIL ($name): /var did not mount"
        brc=1
    fi
    local replayed
    replayed="$(grep -aoE 'kfs: intent log replayed [0-9]+ operations' "$log" | head -1)"
    if [ -n "$replayed" ]; then
        echo "      ($name) $replayed"
        REPLAYS=$((REPLAYS + 1))
    fi
    if [ "$brc" -ne 0 ]; then
        echo "----- ($name) serial tail -----"
        tail -c 1500 "$log" 2>/dev/null | tr -d '\r'
        echo
        echo "-----------------------"
    fi
    return "$brc"
}

# pool_clean NAME: goliath2 check of the storage disk finds nothing wrong.
pool_clean() {
    local out rc
    out="$("$GOLIATH2" check "$DISK" 2>&1)"
    rc=$?
    if [ "$rc" -eq 0 ]; then
        echo "PASS ($1): goliath2 check of the storage disk is clean"
        return 0
    fi
    echo "$out" | head -30 | sed "s/^/  ($1) /"
    echo "FAIL ($1): goliath2 check of the storage disk exited $rc"
    return 1
}

echo "intent log: $RUNS kill runs, ZIL_SEED=$SEED, kills ${KILL_MIN}..${KILL_MAX} ms after \`run\`"
RANDOM=$SEED
REPLAYS=0
rc=0
last=-1
started=$SECONDS
for i in $(seq 1 "$RUNS"); do
    kill_ms=$(( KILL_MIN + (RANDOM * 32768 + RANDOM) % (KILL_MAX - KILL_MIN + 1) ))
    boot "run-$i" "" "stress:$last:$((last + 1)):$RUN_FILES:$kill_ms" || { rc=1; break; }
    [ -n "$RESULT" ] && last="$RESULT"
    pool_clean "run-$i" || { rc=1; break; }
done
if [ "$rc" -eq 0 ] && [ "$last" -lt 0 ]; then
    echo "FAIL: no run fsynced a file before its kill"
    rc=1
fi
if [ "$rc" -eq 0 ]; then
    boot fault fault-sync "fault:$last" || rc=1
fi
if [ "$rc" -eq 0 ]; then
    boot final "" "final:$last" || rc=1
    pool_clean final || rc=1
fi
if [ "$rc" -eq 0 ] && [ "$REPLAYS" -eq 0 ]; then
    echo "FAIL: no boot after a kill replayed the intent log"
    rc=1
fi
echo "intent log: $((SECONDS - started)) s, files f0..f$last, $REPLAYS boots replayed the log, ZIL_SEED=$SEED"
[ "$rc" -eq 0 ] && echo "PASS: /var's intent log survives $RUNS hard kills, and a failed fsync reports EIO"
exit "$rc"
