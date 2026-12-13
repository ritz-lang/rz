#!/bin/bash
# Buddhafinger's Harland acceptance test (AGAST #4833, #4835; docs/
# BUDDHAFINGER_PROPOSAL.md, "Harland acceptance"): the editor, built by
# ritz1, run from rzsh on the serial console under QEMU.
#
# The image is the packaged Indium image (AGAST #4834): every Harland
# [[bin]] of the workspace, built and staged by indium/tools/indium_build.py
# as indium's Makefile stages them, with init in its shell mode (`-- mode=shell`
# in harland/cmdline, as tools/test_shell_boot.sh in harland). Buddhafinger's
# ritz.toml pins it to ritz1 (`[indium] compiler`, AGAST #5039), and its
# Harland ELFs are /bin/buddhafinger and /bin/bf-save-contract
# (the save contract, platform/save_contract.ritz). tools/harland_console.py plays
# one session per boot; the storage disk (the second virtio-blk: /var's
# goliath image) is the same qcow2 throughout, so each boot is a reboot of
# the one before:
#
#   first          edit, bare Escape, :w, :q, the shell's terminal state,
#                  reopen, an empty save, kills before and after the write
#   reboot         every file persisted; `:Files` lists the working
#                  directory's files from / and from /var (AGAST #4947);
#                  the save contract `run plain` and the old files `prepare
#                  persist` / `prepare sync` write for the fault boots
#                  (the former `contract` boot, folded in: AGAST #5058)
#   fault-persist  \harland\fault-persist: the persistent update fails; `:w`
#                  says "not written", the buffer stays dirty and the old
#                  file is what the running system reads; `bf-save-contract
#                  fault persist` likewise
#   fault-sync     \harland\fault-sync: the save to storage fails; the same,
#                  and `fault sync`
#   after-faults   the files are what they were before the failed saves
#                  (`bf-save-contract check persist`, `check sync`)
#   ram-only       no storage disk: RAM-only and /var saves
#
# A /var save's O_SYNC close is all or nothing (harland/kernel/src/fs/
# REPLACEMENT.md): after a failed one, old everywhere.
#
# Boots use KVM where /dev/kvm opens and QEMU's KVM accelerator starts
# (the probe is test_tier1_boot.sh's), else TCG, said once up front.
#
# Usage: tools/test_harland_console.sh [SESSION]
#        With no SESSION, the six boots below. With one, only that boot.
#        `sense` checks highlighting and completion on /tmp/sense.py and
#        uses no storage disk.
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#                        editor's build/builder) without building
#        BOOT_TIMEOUT=N  seconds to wait for each prompt or frame (default 120)
#        KEEP_WORK=DIR   copy the serial transcripts (*.log) into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 = pass; 1 = a check failed or a build failed; 3 = a required tool
# is missing (SETUP ERROR, as test_shell_boot.sh).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$PKG_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"
TIMEOUT="${BOOT_TIMEOUT:-120}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
. "$HARLAND_DIR/tools/qemu_epoll.sh"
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

ACCEL=(-cpu Haswell-v1)
if ( exec 3<>/dev/kvm ) 2>/dev/null \
    && printf 'quit\n' | timeout 60 qemu-system-x86_64 -accel kvm -machine none \
        -display none -nodefaults -monitor stdio >/dev/null 2>&1; then
    ACCEL=(-accel kvm -cpu host)
    echo "boots: KVM"
else
    echo "boots: TCG (KVM unavailable)"
fi

# The OS image in out/<compiler>/<profile>/ (AGAST #5062), built once per
# compiler per gate by indium/tools/build_os.sh and consumed read-only here.
# Its staged initramfs holds the editor (built by ritz1, #4813, #5039) and
# the save contract among every Harland bin the image ships.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
EDITOR_ELF="$INITRAMFS_BIN/buddhafinger.elf"
CONTRACT_ELF="$INITRAMFS_BIN/bf-save-contract.elf"
for f in "$EDITOR_ELF" "$CONTRACT_ELF" "$INITRAMFS_BIN/rzsh.elf" "$INITRAMFS_BIN/init.elf"; do
    [ -f "$f" ] || { echo "FAIL: not in the packaged image: /bin/$(basename "$f" .elf)"; exit 1; }
done
# ritz0 can't build the editor (#4813): the stager hands it to ritz1
# under ritz0, and a ritz1 compiler builds it as itself. This says so in the
# log, and fails if buddhafinger's ritz.toml ever drops the pin.
for f in "$EDITOR_ELF" "$CONTRACT_ELF"; do
    grep -Eq '"compiler": *"ritz1(_bootstrap)?"' "$f.manifest.json" \
        || { echo "FAIL: the packaged /bin/$(basename "$f" .elf) was not built by ritz1"; exit 1; }
done
echo "packaged: /bin/buddhafinger and /bin/bf-save-contract built by ritz1"
# Harland never sets CR4.OSXSAVE/XCR0, so a VEX or EVEX instruction is #UD
# in any process (AGAST #4912, #4965: the builder's editor copied structs
# with %ymm on an AVX-512 build host and died at startup). Every packaged
# ELF, whichever compiler built it: no %ymm/%zmm/%k register, no v-prefixed
# SSE-register op.
command -v objdump >/dev/null || setup_error "objdump not found (binutils)"
vex=0
# /bin's programs and /test's fixtures alike (AGAST #5092): both run in ring
# 3, where a VEX/EVEX instruction is #UD.
for f in "$INITRAMFS_BIN"/*.elf "$INITRAMFS_TEST"/*.elf; do
    hits="$(objdump -d --no-show-raw-insn "$f" \
        | grep -E $'\tv[a-z0-9]+ .*%[xyz]mm|%[yz]mm[0-9]|%k[0-7]\\b' | head -3)"
    if [ -n "$hits" ]; then
        echo "FAIL: ${f#"$OUT_DIR"/} has AVX (VEX/EVEX) instructions, #UD on Harland:"
        echo "$hits"
        vex=1
    fi
done
[ "$vex" -eq 0 ] || exit 1
echo "packaged: no /bin or /test ELF has an AVX instruction"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
qemu-img create -q -f qcow2 "$WORK/storage.qcow2" 64M || { echo "FAIL: qemu-img create failed"; exit 1; }

# An ESP per boot option set: "" (none), fault-persist, fault-sync.
esp() {
    local dir="$WORK/esp-${1:-plain}"
    mkdir -p "$dir/EFI/BOOT" "$dir/harland"
    cp "$LOADER_EFI" "$dir/EFI/BOOT/BOOTX64.EFI"
    cp "$KERNEL_ELF" "$dir/harland/kernel.elf"
    printf '%s\n' "-- mode=shell" > "$dir/harland/cmdline"
    [ -n "$1" ] && : > "$dir/harland/$1"
    echo "$dir"
}

# boot SESSION ESP_OPTION STORAGE(yes|no)
rc=0
boot() {
    local session="$1" dir vars=() storage=()
    dir="$(esp "$2")"
    for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
        if [ -f "$p" ]; then
            cp "$p" "$WORK/vars-$session.fd"
            vars=(-drive "if=pflash,format=raw,file=$WORK/vars-$session.fd")
            break
        fi
    done
    # Each boot gets a fresh overlay of the initramfs; the storage disk is shared.
    qemu-img create -q -f qcow2 -F qcow2 -b "$WORK/initramfs.qcow2" "$WORK/initramfs-$session.qcow2"
    [ "$3" = yes ] && storage=(-drive "file=$WORK/storage.qcow2,format=qcow2,if=none,id=storage"
                               -device virtio-blk-pci,drive=storage)
    echo "--- boot: $session"
    python3 "$SCRIPT_DIR/harland_console.py" "$session" "$WORK/$session.log" "$TIMEOUT" -- \
        qemu-system-x86_64 -audio none "${ACCEL[@]}" -smp 4 -m 2G \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$dir" \
        -device virtio-blk-pci,drive=initramfs \
        -drive "file=$WORK/initramfs-$session.qcow2,format=qcow2,if=none,id=initramfs" \
        "${storage[@]}"
    local brc=$?
    [ "$brc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$WORK/$session.log" 2>/dev/null; then
        echo "FAIL: [$session] kernel exception or panic on the serial console"
        brc=1
    fi
    # A process the kernel killed for a fault (AGAST #4921): the editor died.
    if grep -aqF "[fault]" "$WORK/$session.log" 2>/dev/null; then
        echo "FAIL: [$session] a process faulted: $(grep -aF "[fault]" "$WORK/$session.log" | head -1 | tr -d '\r')"
        brc=1
    fi
    if [ "$brc" -ne 0 ]; then
        echo "----- [$session] serial tail -----"
        tail -c 1500 "$WORK/$session.log" 2>/dev/null | tr -d '\r'
        echo
        echo "-----------------------"
        rc=1
    fi
}

run_one() {
    case "$1" in
        sense|ram-only) boot "$1" "" no ;;
        fault-persist) boot fault-persist fault-persist yes ;;
        fault-sync) boot fault-sync fault-sync yes ;;
        first|reboot|after-faults) boot "$1" "" yes ;;
        *) echo "FAIL: unknown session: $1"; exit 1 ;;
    esac
}

if [ $# -eq 0 ]; then
    boot first "" yes
    boot reboot "" yes
    boot fault-persist fault-persist yes
    boot fault-sync fault-sync yes
    boot after-faults "" yes
    boot ram-only "" no
elif [ $# -eq 1 ]; then
    run_one "$1"
else
    echo "usage: $0 [SESSION]" >&2
    exit 2
fi

[ "$rc" -eq 0 ] && echo "PASS: Buddhafinger's Harland console acceptance"
exit "$rc"
