#!/bin/bash
# Harland builds its own programs: one boot of the dev-box image in which the
# guest's own rz builds one [[bin]] of the monorepo with the image's
# ritz1 -> rllvm -> rld, and the binary it makes is the one the
# Linux toolchain makes from the same tree, byte for byte. The TARGET is
#
#   ritz1   `rz build projects/ritz/ritz1 --bin ritz1.harland`: the compiler
#           builds itself (M1.6)
#   netd-release
#           `rz build projects/harland/system --bin netd --release`: the
#           optimised netd the host ships, which N2/N3 swap in
#           (docs/NETD_LIVE_SWAP.md section 7). The debug netd is checked by
#           test_netd_restart_boot.sh, which builds it to restart netd.
#
# The image is the dev box's (projects/indium/Makefile, DEVBOX_INITRAMFS),
# assembled from the gate's OS build like every boot step:
#
#   /bin, /test          out/<compiler>/<profile>'s staged ELFs (rz,
#                        ritz1, rllvm, rld, /test/selfbuild_check)
#   /lib/ritz_start.o    the runtime's _start and the PIE linker script, the
#   /lib/linker_pie.ld   link inputs the guest's rz reads
#   /src/rz              the monorepo, every tracked file, and /share/ritzlib
#                        linked into it (projects/indium/tools/src_layer.py);
#                        read-only
#
# The guest builds in a writable copy of the monorepo on its storage disk, at
# /home/harland/rz (tools/work_tree.sh).
#
# The TAR is \harland\initramfs.tar on the ESP, as `make shell` boots it: the
# loader keeps it in boot memory and the kernel adopts its files in place.
# The ESP is a GPT/FAT32 disk image (inventory/esp_image.py) on virtio-blk
# device 0, never a vvfat directory on IDE: OVMF reads the ~400 MB TAR
# through virtio in under a second, through IDE in most of a minute.
# \harland\cmdline is `-- run=/test/selfbuild_check
# /home/harland/rz/PACKAGE BIN [release] [jobs=N]`, so init starts the program, prints "[init] run
# /test/selfbuild_check exited N" and powers off.
#
# selfbuild_check (projects/harland/tier1/src/selfbuild_check.ritz) checks that
# a change under /src/rz is refused EROFS, runs
# `rz build /home/harland/rz/PACKAGE --bin BIN [--release]`, prints the linked ELF's size and
# sha256 (the sha256 again alone, as "SELFBUILD_SHA256 <hex>"), writes it to
# /var/BIN and syncs /var. While rz runs it samples /sys/proc: rz starts its
# build steps as batch work (SPAWN_BATCH, docs/SMP_USER.md §5), so it fails
# unless it saw one and no ritz1, rllvm or rld is homed on the BSP
# (/sys/proc/<pid>/home; "[selfbuild] placement N build steps sampled, M
# homed on the BSP"). kfs keeps /var and /home on
# virtio-blk device 1, the disk with the copy (device 0 is the ESP, which kfs
# leaves alone). After power-off
# tools/selfbuild_copyout.py takes the file out of the disk's Goliath 2 pool
# with the host goliath2 tool and refuses a copy whose size or sha256 is not
# the guest's. COM1 carries the log only: 12 MB over a 16550 cost one VM
# exit per byte, 414 s of a 739 s boot.
#
# The reference is built on the host beside the boot, from the same monorepo at
# the same path (tools/guest_reference.sh). The two sha256s must be equal; a
# mismatch names both and the first byte where the guest's copy differs from
# the reference.
#
# What it measures, printed on the last lines: the guest's build time, the
# time to save the ELF to /var, the ELF's size and both sha256s, the boot's
# wall time, and where the step's own wall time went (staging the monorepo, the
# host's reference build, the image, the boot, the copy-out and checks).
#
# Under KVM the ritz1 build also holds the kernel to its limit on stretches
# over 100 us without a switch point (tools/stretch_budget.py and .toml). A
# boot over it that lost too much CPU time to the host to tell prints
# `stretch INCONCLUSIVE:` and passes its other checks.
#
# KVM where QEMU can start under it (tools/accel.sh), else TCG at four
# times the cap; REQUIRE_KVM=1 makes TCG a SKIP (exit 0) instead, for the
# gate.
#
# Usage: tools/test_selfbuild_boot.sh [ritz1|netd-release]   (default ritz1)
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log (selfbuild.log), the host's
#                        reference (BIN.reference) and the guest's BIN into
#                        DIR
#        SMP=N           the guest's CPUs (default 4); the guest's rz runs
#                        as many build steps at once unless JOBS is set
#        JOBS=N          rz's -j on the guest (default: the guest's CPUs)
#        FRAMES=1        an interactive process paints 60 frames a second
#                        beside the build: a `[selfbuild] frames` line says
#                        how late they started, and one that changed CPU is
#                        a FAIL
#        GUEST_MEM=M     the guest's memory (default 2G)
#        PEAK_BUDGET_MIB=N  the most the boot may use at once (default 640)
#        REFERENCE=0     no host reference build and no hash check: a
#                        measurement boot (SMP_SCALE.md section 1) whose
#                        numbers are the `[selfbuild] counters` lines, with
#                        no host build beside it to skew them
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#        LOAD=JOBFILE    the load mode instead of the build (SMP_SCALE.md
#                        section 1): JOBFILE's lines are `/home/harland/rz-K
#                        RZARGS...`, the disk carries one copy of the
#                        monorepo per job (rz-1 .. rz-N, LOAD_DISK, default
#                        4G), and the guest runs every job at once
#                        (`selfbuild_check load`). TARGET is ignored; there
#                        is no ELF, reference or memory budget. A job that
#                        exits non-zero, or an `[oom]`, out-of-memory,
#                        `[mbox]` or panic line makes it a FAIL: an invalid
#                        run, not a result
#
# Exit: 0 pass (or the REQUIRE_KVM skip); 1 a check or a build failed; 3 a
# required tool or input is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

EXIT_SETUP=3
EXIT_INCONCLUSIVE=4
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

# PACKAGE (in the monorepo), BIN, its build PROFILE, and the known-failures/
# unit of its hash.
TARGET="${1:-ritz1}"
PROFILE=debug
case "$TARGET" in
    ritz1) PACKAGE=projects/ritz/ritz1; BIN=ritz1.harland; SHA_CHECK=selfbuild-sha256 ;;
    netd-release) PACKAGE=projects/harland/system; BIN=netd; PROFILE=release
        SHA_CHECK=netd-release-sha256 ;;
    *) echo "usage: $0 [ritz1|netd-release]" >&2; exit 2 ;;
esac
# selfbuild_check's argument for the release profile.
GUEST_PROFILE=""
[ "$PROFILE" = release ] && GUEST_PROFILE=" release"
GUEST_JOBS="${JOBS:+ jobs=$JOBS}"
GUEST_FRAMES=""
[ "${FRAMES:-0}" = 1 ] && GUEST_FRAMES=" frames"

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v git >/dev/null || setup_error "git not found (src_layer.py lists the tracked files)"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

# shellcheck source=SCRIPTDIR/accel.sh
. "$SCRIPT_DIR/accel.sh"
accel_setup
# On an idle host a KVM boot builds ritz1 in 51-72 s and saves it to /var
# in seconds; a loaded gate stretches that several times, so 600 s stays.
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

# ritz1 reserves far more address space than it touches: compiling
# ritz1's main.ritz with no interface cache (the guest's first step) maps
# 2606 MiB at its peak (a parser arena per source, then the 1 GiB IR arena)
# with an RSS of 225 MiB. Harland's anonymous mmap is demand-paged, so the
# guest pays for the touched pages only, and the dev box's 2G is enough.
# The kernel logs the fewest free pages it had; the most the boot used at
# once, against the free pages at boot, must stay under PEAK_BUDGET_MIB.
# The guest's processes have no HOME, so ritz1 keeps its imports' interface
# texts in /var/cache/ritz/cas; without that store every step parses every
# import whole (up to 400 MiB a step). With it the boot peaks at 425-459 MiB
# (KVM, -smp 4); the budget leaves the run-to-run spread, about 180 MiB.
GUEST_MEM="${GUEST_MEM:-2G}"
PEAK_BUDGET_MIB="${PEAK_BUDGET_MIB:-640}"
SMP="${SMP:-4}"
REFERENCE="${REFERENCE:-1}"
LOAD="${LOAD:-}"
LOAD_JOBS=0
if [ -n "$LOAD" ]; then
    [ -f "$LOAD" ] || setup_error "no job file: $LOAD"
    REFERENCE=0
    LOAD_JOBS=$(grep -cvE '^[[:space:]]*(#|$)' "$LOAD")
    [ "$LOAD_JOBS" -gt 0 ] || setup_error "$LOAD names no job"
fi

# The OS image in out/<compiler>/<profile>/, built once per compiler per
# gate by indium/tools/build_os.sh and consumed read-only here.
# shellcheck source=SCRIPTDIR/os_out.sh
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# shellcheck source=SCRIPTDIR/work_tree.sh
. "$HARLAND_DIR/tools/work_tree.sh"
work_tree_need_goliath2
# shellcheck source=SCRIPTDIR/guest_reference.sh
. "$HARLAND_DIR/tools/guest_reference.sh"

for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
for name in rz ritz1 rllvm rld; do
    [ -f "$INITRAMFS_BIN/$name.elf" ] || { echo "FAIL: not in the packaged image: /bin/$name"; exit 1; }
done
[ -f "$INITRAMFS_TEST/selfbuild_check.elf" ] \
    || { echo "FAIL: not in the packaged image: /test/selfbuild_check"; exit 1; }
[ "$REFERENCE" = 0 ] || guest_reference_need

# Seconds since the step started, at each phase's end.
PHASES=()
phase() { PHASES+=("$1=${SECONDS}s"); }

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
# An early exit stops the reference build before its directory goes.
trap 'guest_reference_stop
[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/selfbuild.log "$WORK/$BIN.reference" "$WORK/$BIN" "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

python3 "$PROJECTS_DIR/indium/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/src" \
    > "$WORK/src.log" 2>&1
src_rc=$?
if [ "$src_rc" -ne 0 ]; then
    cat "$WORK/src.log"
    [ "$src_rc" -eq "$EXIT_SETUP" ] && setup_error "src_layer.py could not stage /src/rz"
    echo "FAIL: staging /src/rz failed"
    exit 1
fi
phase stage

[ "$REFERENCE" = 0 ] || guest_reference_start "$WORK/src/src.tar" "$WORK" "$PACKAGE" "$BIN" "$PROFILE"

INITRAMFS="$WORK/initramfs.tar"
LOAD_FILES=()
if [ -n "$LOAD" ]; then
    printf '%s\n' "-- run=/test/selfbuild_check load /etc/load_jobs" > "$WORK/cmdline"
    LOAD_FILES=(--file "$LOAD:/etc/load_jobs")
else
    printf '%s\n' "-- run=/test/selfbuild_check $WORK_TREE/$PACKAGE $BIN$GUEST_PROFILE$GUEST_JOBS$GUEST_FRAMES" > "$WORK/cmdline"
fi
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    "${LOAD_FILES[@]}" \
    --file "$SHIM:/lib/ritz_start.o" \
    --file "$LINK_SCRIPT:/lib/linker_pie.ld" \
    --layer "$WORK/src/src.tar" \
    --output "$INITRAMFS" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
echo "image: $(stat -c %s "$INITRAMFS") bytes, /src/rz layer $(stat -c %s "$WORK/src/src.tar") bytes"
ESP_IMG="$WORK/esp.img"
python3 "$HARLAND_DIR/inventory/esp_image.py" build "$ESP_IMG" --no-readme --label HARLAND \
    --file "EFI/BOOT/BOOTX64.EFI=$LOADER_EFI" \
    --file "harland/kernel.elf=$KERNEL_ELF" \
    --file "harland/initramfs.tar=$INITRAMFS" \
    --file "harland/cmdline=$WORK/cmdline" >/dev/null || { echo "FAIL: building the ESP image failed"; exit 1; }
rm -f "$INITRAMFS"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

# kfs keeps /var and /home on virtio-blk device 1, a sparse disk; device 0 is
# the ESP the firmware boots.
if [ -n "$LOAD" ]; then
    work_tree_disk_copies "$WORK/src/src.tar" "$WORK/data.img" "${LOAD_DISK:-4G}" "$LOAD_JOBS" || exit 1
else
    work_tree_disk "$WORK/src/src.tar" "$WORK/data.img" 1G || exit 1
fi
phase image

LOG="$WORK/selfbuild.log"
if [ -n "$LOAD" ]; then
    echo "--- boot: selfbuild_check load, $LOAD_JOBS jobs from $LOAD (timeout ${TIMEOUT}s)"
else
    echo "--- boot: selfbuild_check $PACKAGE $BIN $PROFILE (timeout ${TIMEOUT}s)"
fi
started=$(date +%s)
# Under KVM the guest's memory is allocated before it starts. Found on demand
# instead, the host's search for a page stops the CPU that touched it, and the
# guest counts that as its own stretch without a switch point: 59-143 ms on a
# host short of free memory, 4-5 ms with it allocated. It is no steal time.
PREALLOC=()
[ "$ACCEL" = kvm ] && PREALLOC=(-mem-prealloc)
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp "$SMP" -m "$GUEST_MEM" "${PREALLOC[@]}" \
    -display none -vga none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "file=$ESP_IMG,format=raw,if=none,id=esp" \
    -device virtio-blk-pci,drive=esp,disable-legacy=on,bootindex=0 \
    -drive "file=$WORK/data.img,format=raw,if=none,id=data" \
    -device virtio-blk-pci,drive=data,disable-legacy=on
qrc=$?
wall=$(( $(date +%s) - started ))
phase boot

if [ "$REFERENCE" != 0 ]; then
    guest_reference_wait || exit 1
    phase reference
fi

rc=0
echo "guest: -smp $SMP -m $GUEST_MEM; the kernel's PMM at boot:"
grep -aE "Total pages:|Free pages:" "$LOG" | head -2 | tr -d '\r'
boot_free=$(grep -aoE "Free pages: +[0-9]+" "$LOG" | head -1 | grep -oE "[0-9]+$")
low_water=$(grep -aoE "\[exit\] free pages low water [0-9]+" "$LOG" | head -1 | grep -oE "[0-9]+$")
if grep -aqF "[steal] KVM steal time counted" "$LOG"; then
    echo "steal: KVM counts it (steal_ns in the counters is real)"
else
    echo "steal: not offered to the guest (every steal_ns reads 0)"
fi
grep -a '\[selfbuild\]' "$LOG" | tr -d '\r'
if [ "$qrc" -eq 124 ]; then
    echo "FAIL: the boot did not power off within ${TIMEOUT}s"
    rc=1
elif [ "$qrc" -ne 0 ]; then
    echo "FAIL: QEMU exited $qrc"
    rc=1
fi
if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG"; then
    echo "FAIL: kernel exception or panic on the serial console"
    rc=1
fi
if grep -aqF "[fault]" "$LOG"; then
    echo "FAIL: a process faulted: $(grep -aF "[fault]" "$LOG" | head -1 | tr -d '\r')"
    rc=1
fi
if [ -n "$boot_free" ] && [ -n "$low_water" ]; then
    peak_mib=$(( (boot_free - low_water) * 4 / 1024 ))
    if [ -n "$LOAD" ]; then
        echo "peak use: ${peak_mib} MiB of $(( boot_free * 4 / 1024 )) MiB free at boot (no budget: the load mode measures it)"
    else
        echo "peak use: ${peak_mib} MiB of $(( boot_free * 4 / 1024 )) MiB free at boot (budget ${PEAK_BUDGET_MIB} MiB)"
    fi
    if [ -z "$LOAD" ] && [ "$peak_mib" -ge "$PEAK_BUDGET_MIB" ]; then
        echo "FAIL: the boot used ${peak_mib} MiB at its peak, over the ${PEAK_BUDGET_MIB} MiB budget"
        rc=1
    fi
else
    echo "FAIL: no \"Free pages:\" or \"[exit] free pages low water\" line on the serial console"
    rc=1
fi
if [ -n "$LOAD" ]; then
    # The boot's own `[mbox] round trip OK` self-test line is health, not a fault.
    bad=$(grep -aE '\[oom\]|out of memory|\[mbox\]' "$LOG" | grep -av '^\[ *[0-9.]*\] \[mbox\] round trip OK: ' | head -1 | tr -d '\r')
    if [ -n "$bad" ]; then
        echo "FAIL: an invalid run: $bad"
        rc=1
    fi
else
    grep -aqF "[selfbuild] /src is read-only" "$LOG" || { echo "FAIL: a change under /src was not refused EROFS"; rc=1; }
fi
grep -aqF "[selfbuild] ALL PASSED" "$LOG" || { echo "FAIL: selfbuild_check did not report ALL PASSED"; rc=1; }
grep -aqF "[init] run /test/selfbuild_check exited 0" "$LOG" \
    || { echo "FAIL: init's run mode did not report selfbuild_check's exit 0"; rc=1; }
GUEST_ELF="$WORK/$BIN"
if [ -z "$LOAD" ]; then
    python3 "$SCRIPT_DIR/selfbuild_copyout.py" "$LOG" "$WORK/data.img" "$GUEST_ELF" \
        --goliath2 "$GOLIATH2" --name "$BIN" || rc=1
    if [ "$rc" -eq 0 ] && [ "$(head -c 4 "$GUEST_ELF" | od -An -tx1 | tr -d ' ')" != "7f454c46" ]; then
        echo "FAIL: the copied $BIN is not an ELF"
        rc=1
    fi
fi
if [ -n "$LOAD" ]; then
    IDENTICAL="no ELF (the load mode)"
elif [ "$REFERENCE" = 0 ]; then
    IDENTICAL="its hash unchecked (REFERENCE=0)"
else
    guest_reference_verdict "harland/tools/test_selfbuild_boot.sh $SHA_CHECK" "$LOG" "$GUEST_ELF" || rc=1
fi
# The kernel's longest non-preemptible stretches, against their stored limit
# (SMP_SCALE.md section 4.7). TCG's are not a CPU's times.
if [ "$TARGET" = ritz1 ] && [ -z "$LOAD" ] && [ "$ACCEL" = kvm ]; then
    python3 "$SCRIPT_DIR/stretch_budget.py" "$LOG" ritz1
    case $? in 0|"$EXIT_INCONCLUSIVE") ;; *) rc=1 ;; esac
fi
phase checks
WHAT="$BIN"
[ -n "$LOAD" ] && WHAT="load of $LOAD_JOBS jobs"
echo "selfbuild: $WHAT boot wall ${wall}s ($ACCEL)"
echo "selfbuild: phases (seconds since the start, at each end): ${PHASES[*]}"
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
if [ -n "$LOAD" ]; then
    echo "PASS: the guest ran $LOAD_JOBS rz jobs at once, every one exited 0 ($ACCEL)"
    exit 0
fi
echo "PASS: the guest built $BIN ($PROFILE) with ritz1 -> rllvm -> rld, $IDENTICAL ($ACCEL)"
exit 0
