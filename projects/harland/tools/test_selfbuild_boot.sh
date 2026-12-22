#!/bin/bash
# Harland builds its own programs: one boot of the dev-box image in which the
# guest's own rz builds one [[bin]] of the monorepo with the image's
# ritz1 -> rllvm -> rld, and the binary it makes is the one the
# Linux toolchain makes from the same tree, byte for byte. The TARGET is
#
#   ritz1   `rz build projects/ritz/ritz1 --bin ritz1.harland`: the compiler
#           builds itself (M1.6)
#   netd    `rz build projects/harland/system --bin netd`: the network
#           service, the first step to swapping in a netd built on the guest
#           (docs/NETD_LIVE_SWAP.md section 7, N1)
#   netd-release
#           the same with `--release`: the optimised netd the host ships,
#           which N2/N3 swap in (NETD_LIVE_SWAP.md section 7)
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
# /home/harland/rz/PACKAGE BIN [release]`, so init starts the program, prints "[init] run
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
# The reference is built on the host before the boot: the same
# monorepo, unpacked at the same path, built by the Linux rz with `build --image-root`, which
# runs the guest's own build plan (projects/rz/src/guest_build.ritz) with
# the Linux ritz1, rllvm and rld laid out as the image lays out
# its toolchain. The two sha256s must be equal; a mismatch names both and
# the first byte where the guest's copy differs from the reference.
#
# What it measures, printed on the last lines: the guest's build time, the
# time to save the ELF to /var, the ELF's size and both sha256s, the boot's
# wall time, and where the step's own wall time went (staging the monorepo, the
# host's reference build, the image, the boot, the copy-out and checks).
#
# KVM where QEMU can start under it (tools/accel.sh), else TCG at four
# times the cap; REQUIRE_KVM=1 makes TCG a SKIP (exit 0) instead, for the
# gate.
#
# Usage: tools/test_selfbuild_boot.sh [ritz1|netd|netd-release]   (default ritz1)
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log (selfbuild.log), the host's
#                        reference (BIN.reference) and the guest's BIN into
#                        DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass (or the REQUIRE_KVM skip); 1 a check or a build failed; 3 a
# required tool or input is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

# PACKAGE (in the monorepo), BIN, its build PROFILE, and the known-failures/
# unit of its hash.
TARGET="${1:-ritz1}"
PROFILE=debug
case "$TARGET" in
    ritz1) PACKAGE=projects/ritz/ritz1; BIN=ritz1.harland; SHA_CHECK=selfbuild-sha256 ;;
    netd) PACKAGE=projects/harland/system; BIN=netd; SHA_CHECK=netd-sha256 ;;
    netd-release) PACKAGE=projects/harland/system; BIN=netd; PROFILE=release
        SHA_CHECK=netd-release-sha256 ;;
    *) echo "usage: $0 [ritz1|netd|netd-release]" >&2; exit 2 ;;
esac
# The release profile's words: rz's flag, and selfbuild_check's argument.
RZ_PROFILE=()
GUEST_PROFILE=""
if [ "$PROFILE" = release ]; then
    RZ_PROFILE=(--release)
    GUEST_PROFILE=" release"
fi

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
GUEST_MEM=2G
PEAK_BUDGET_MIB=640

# The OS image in out/<compiler>/<profile>/, built once per compiler per
# gate by indium/tools/build_os.sh and consumed read-only here.
# shellcheck source=SCRIPTDIR/os_out.sh
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# shellcheck source=SCRIPTDIR/work_tree.sh
. "$HARLAND_DIR/tools/work_tree.sh"
work_tree_need_goliath2

for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
for name in rz ritz1 rllvm rld; do
    [ -f "$INITRAMFS_BIN/$name.elf" ] || { echo "FAIL: not in the packaged image: /bin/$name"; exit 1; }
done
[ -f "$INITRAMFS_TEST/selfbuild_check.elf" ] \
    || { echo "FAIL: not in the packaged image: /test/selfbuild_check"; exit 1; }
SHIM="$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld"
[ -f "$SHIM" ] || setup_error "runtime shim not built: $SHIM (build the ritz1 Harland ELF first)"
[ -f "$LINK_SCRIPT" ] || setup_error "linker script not found: $LINK_SCRIPT"
# The Linux toolchain the reference is built with: rz runs the guest's plan,
# the others are the image's /bin tools built for Linux.
HOST_RZ="$PROJECTS_DIR/rz/build/debug/rz"
HOST_COMPILER="$PROJECTS_DIR/ritz/ritz1/build/ritz1"
HOST_RLLVM="$PROJECTS_DIR/rllvm/build/debug/rllvm"
HOST_RLD="$PROJECTS_DIR/rld/build/debug/rld"
for f in "$HOST_RZ" "$HOST_COMPILER" "$HOST_RLLVM" "$HOST_RLD"; do
    [ -x "$f" ] || setup_error "the reference build's tool is not built: $f"
done

# Seconds since the step started, at each phase's end.
PHASES=()
phase() { PHASES+=("$1=${SECONDS}s"); }

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
# An early exit stops the reference build (below) before its directory goes.
ref_pid=""
trap '[ -n "$ref_pid" ] && kill "$ref_pid" 2>/dev/null && wait "$ref_pid" 2>/dev/null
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

# The reference: the layer the guest boots with, unpacked under $REF as the
# image has it (/src/rz, /share/ritzlib) and at WORK_TREE as the storage disk
# has it, with the Linux tools at the image's /bin and /lib paths, built by
# the guest's plan. It runs while the
# image is assembled and the guest boots, and is waited for after the boot;
# $WORK/ref.log holds its output and why it failed.
REF="$WORK/ref"
REFERENCE="$WORK/$BIN.reference"
build_reference() {
    local began=$SECONDS
    mkdir -p "$REF/bin" "$REF/lib"
    tar -xf "$WORK/src/src.tar" -C "$REF" || { echo "unpacking the /src/rz layer failed"; return 1; }
    work_tree_unpack "$WORK/src/src.tar" "$REF" || { echo "unpacking $WORK_TREE failed"; return 1; }
    ln -s "$HOST_COMPILER" "$REF/bin/ritz1"
    ln -s "$HOST_RLLVM" "$REF/bin/rllvm"
    ln -s "$HOST_RLD" "$REF/bin/rld"
    ln -s "$SHIM" "$REF/lib/ritz_start.o"
    ln -s "$LINK_SCRIPT" "$REF/lib/linker_pie.ld"
    (cd "$REF$WORK_TREE" && "$HOST_RZ" build --image-root "$REF" "$PACKAGE" --bin "$BIN" "${RZ_PROFILE[@]}") \
        || { echo "the host's reference build of $BIN failed"; return 1; }
    cp "$REF$WORK_TREE/$PACKAGE/build/$PROFILE/$BIN" "$REFERENCE" || return 1
    rm -rf "$REF"
    echo "built in $(( SECONDS - began )) s"
}
build_reference > "$WORK/ref.log" 2>&1 &
ref_pid=$!

INITRAMFS="$WORK/initramfs.tar"
printf '%s\n' "-- run=/test/selfbuild_check $WORK_TREE/$PACKAGE $BIN$GUEST_PROFILE" > "$WORK/cmdline"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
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
work_tree_disk "$WORK/src/src.tar" "$WORK/data.img" 1G || exit 1
phase image

LOG="$WORK/selfbuild.log"
echo "--- boot: selfbuild_check $PACKAGE $BIN $PROFILE (timeout ${TIMEOUT}s)"
started=$(date +%s)
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m "$GUEST_MEM" \
    -display none -vga none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "file=$ESP_IMG,format=raw,if=none,id=esp" \
    -device virtio-blk-pci,drive=esp,disable-legacy=on,bootindex=0 \
    -drive "file=$WORK/data.img,format=raw,if=none,id=data" \
    -device virtio-blk-pci,drive=data,disable-legacy=on
qrc=$?
wall=$(( $(date +%s) - started ))
phase boot

wait "$ref_pid"
ref_rc=$?
ref_pid=""
if [ "$ref_rc" -ne 0 ]; then
    cat "$WORK/ref.log"
    echo "FAIL: the host's reference build of $BIN failed"
    exit 1
fi
phase reference
REF_SHA="$(sha256sum "$REFERENCE" | cut -d' ' -f1)"
echo "reference: $BIN ($PROFILE) $(stat -c %s "$REFERENCE") bytes sha256 $REF_SHA (host, the guest's plan, $(tail -1 "$WORK/ref.log"), beside the boot)"

rc=0
echo "guest memory: -m $GUEST_MEM; the kernel's PMM at boot:"
grep -aE "Total pages:|Free pages:" "$LOG" | head -2 | tr -d '\r'
boot_free=$(grep -aoE "Free pages: +[0-9]+" "$LOG" | head -1 | grep -oE "[0-9]+$")
low_water=$(grep -aoE "\[exit\] free pages low water [0-9]+" "$LOG" | head -1 | grep -oE "[0-9]+$")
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
    echo "peak use: ${peak_mib} MiB of $(( boot_free * 4 / 1024 )) MiB free at boot (budget ${PEAK_BUDGET_MIB} MiB)"
    if [ "$peak_mib" -ge "$PEAK_BUDGET_MIB" ]; then
        echo "FAIL: the boot used ${peak_mib} MiB at its peak, over the ${PEAK_BUDGET_MIB} MiB budget"
        rc=1
    fi
else
    echo "FAIL: no \"Free pages:\" or \"[exit] free pages low water\" line on the serial console"
    rc=1
fi
grep -aqF "[selfbuild] /src is read-only" "$LOG" || { echo "FAIL: a change under /src was not refused EROFS"; rc=1; }
grep -aqF "[selfbuild] ALL PASSED" "$LOG" || { echo "FAIL: selfbuild_check did not report ALL PASSED"; rc=1; }
grep -aqF "[init] run /test/selfbuild_check exited 0" "$LOG" \
    || { echo "FAIL: init's run mode did not report selfbuild_check's exit 0"; rc=1; }
GUEST_ELF="$WORK/$BIN"
python3 "$SCRIPT_DIR/selfbuild_copyout.py" "$LOG" "$WORK/data.img" "$GUEST_ELF" \
    --goliath2 "$GOLIATH2" --name "$BIN" || rc=1
if [ "$rc" -eq 0 ] && [ "$(head -c 4 "$GUEST_ELF" | od -An -tx1 | tr -d ' ')" != "7f454c46" ]; then
    echo "FAIL: the copied $BIN is not an ELF"
    rc=1
fi
# The hash comparison is the check known-failures/ may excuse: a mismatch
# it lists is advisory, and a match while it is listed fails (strict xpass).
SHA_UNIT="harland/tools/test_selfbuild_boot.sh $SHA_CHECK"
identical="not yet byte-identical to the host's build (known failure)"
guest_sha="$(grep -aoE "SELFBUILD_SHA256 [0-9a-f]{64}" "$LOG" | head -1 | cut -d' ' -f2)"
if [ -z "$guest_sha" ]; then
    echo "FAIL: no \"SELFBUILD_SHA256 <hex>\" line on the serial console"
    rc=1
else
    status=pass
    [ "$guest_sha" = "$REF_SHA" ] || status=fail
    verdict="$(python3 "$PROJECTS_DIR/ritz/tools/known_failures.py" verdict --gate boot \
        --compiler "$OS_COMPILER" "$SHA_UNIT" "$status")"
    case "$verdict" in
        pass)
            echo "byte-identical: guest sha256 $guest_sha = host sha256 $REF_SHA"
            identical="byte-identical to the host's build" ;;
        known*)
            echo "KNOWN: the guest's $BIN is not the host's: guest sha256 $guest_sha, host sha256 $REF_SHA"
            echo "  excused by ${verdict#known	}" ;;
        xpass*)
            echo "FAIL: byte-identical (sha256 $guest_sha), but known-failures/ still excuses it: delete the entry"
            echo "  ${verdict#xpass	}"
            rc=1 ;;
        *)
            echo "FAIL: the guest's $BIN is not the host's: guest sha256 $guest_sha, host sha256 $REF_SHA"
            rc=1 ;;
    esac
    if [ "$status" = fail ] && [ -f "$GUEST_ELF" ]; then
        echo "first difference (byte offset, guest, host): $(cmp -l "$GUEST_ELF" "$REFERENCE" 2>&1 | head -1)"
    fi
fi
phase checks
echo "selfbuild: $BIN boot wall ${wall}s ($ACCEL)"
echo "selfbuild: phases (seconds since the start, at each end): ${PHASES[*]}"
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: the guest built $BIN ($PROFILE) with ritz1 -> rllvm -> rld, $identical ($ACCEL)"
exit 0
