#!/bin/bash
# Boot an interactive initramfs and drive a scripted rzsh session over its
# serial console: the first interactive Indium prompt.
#
# This uses the same userspace as `make -C projects/indium shell`: every Harland
# [[bin]] (indium/tools/indium_build.py) with indium's /bin/init, on a virtio-blk disk, and
# `make shell`'s command line, `-- mode=shell`, in the ESP's harland/cmdline:
# init reads it at /sys/boot/cmdline and starts rzsh. harland's own
# BOOTX64.EFI under OVMF. It also carries what a guest build reads at fixed paths:
# /lib/ritz_start.o, /lib/linker_pie.ld and /share/ritzlib, so the session's
# `rz build hello` runs the guest's own toolchain. tools/shell_session.py
# connects COM1 to a unix socket and plays:
#
#   wait for rzsh's prompt (`/> `), then type
#     echo hi          -> hi
#     pwd              -> /
#     cd /bin; ls      -> lists rzsh, cat and init in columns
#     ls -1            -> lists /bin one name per line in sorted order
#     cat /etc/motd    -> Welcome to Harland! (a spawned program)
#     relative paths   -> `cat etc/hostname`, `cd etc`, `cd ..`, `cat ./motd`,
#                         `cat ../etc/hostname` from /bin, `mkdir x; cd x;
#                         pwd` and more: shell_session.py's PATH_SESSION
#                         (userspace resolves, the kernel takes absolute
#                         paths only)
#     echo $HOME $USER $LOGNAME $SHELL
#                      -> /home/harland harland harland /bin/rzsh; `cd`,
#                         ssh-keygen and `deckard status` then find ~ with no
#                         export: shell_session.py's HOME_SESSION
#     echo after-cat   -> after-cat (the shell survives a child's exit)
#     rz --version     -> rz 0.1.0
#     rz --help        -> the usage text
#     cd /test/rz-workspace; rz list
#                      -> the fixture workspace staged there: "Projects (3):",
#                         then alpha, beta and hello (rz0's table layout)
#     rz build hello   -> the guest's ritz1_bootstrap -> rllvm -> rld builds
#                         projects/hello/build/debug/hello, exit 0
#     rz run hello     -> Hello, world!, exit 0
#     exit             -> Goodbye!, "[init] Shell exited", "[exit] init
#                         exited with code 0, powering off", "[keys] home
#                         keys wiped before poweroff", "[fde] block keys
#                         wiped before poweroff", in that order, and QEMU
#                         exits by itself with status 0.
#
# A second boot of the same image types only `reboot` at the first prompt
# (shell_session.py --reboot): init seeds its POWER capability into the
# console rzsh, so the kernel takes the request, logs "[keys] home keys
# wiped before reboot", "[fde] block keys wiped before reboot" and then
# "[reboot] resetting ...", and with
# -no-reboot QEMU exits by itself with status 0.
#
# rzsh is init's child, so its exit wakes init's sys_wait (the per-process
# table); init's shell mode reports it and returns, and init's own exit is
# an ACPI power-off. A kernel that takes rzsh's exit as init's never shows
# "[init] Shell exited", and the test fails.
#
# Usage: tools/test_shell_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds to wait for each prompt (default 300: OVMF
#                        and the boot come first; TCG: x4)
#        ACCEL=kvm|tcg   the accelerator (default: KVM where it works, else
#                        TCG; tools/accel.sh)
#        KEEP_WORK=DIR   write the serial transcripts (shell.log, reboot.log)
#                        into DIR
#        OVMF_CODE=F     OVMF firmware to use (default: search the usual paths)
#        SHELL_CMDLINE=S the boot command line (default `-- mode=shell`; an
#                        empty one boots the Tier-1 suite, which never
#                        prompts: the test then fails, as it did before
#                        `make shell` existed)
#
# Exit: 0 = pass; 1 = a check failed (no prompt, wrong output, a panic, no
#       power-off) or a build failed; 3 = a required tool is missing: a
#       SETUP ERROR, as test_tier1_boot.sh.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
SHELL_CMDLINE="${SHELL_CMDLINE:--- mode=shell}"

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
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

# The OS image in out/<compiler>/<profile>/, built once per
# compiler per gate by indium/tools/build_os.sh and consumed read-only here.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/rzsh.elf" "$INITRAMFS_BIN/rz.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

# What a guest build reads at fixed image paths: the
# Harland runtime shim, the PIE linker script, and ritzlib's sources. `make
# shell` stages the same three for the same reason.
SHIM="$ROOT_DIR/projects/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$ROOT_DIR/projects/ritz/runtime/harland/linker_pie.ld"
RITZLIB="$ROOT_DIR/projects/ritz/ritzlib"
for f in "$SHIM" "$LINK_SCRIPT"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
[ -d "$RITZLIB" ] || { echo "FAIL: not found: $RITZLIB"; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# The transcript is written straight into KEEP_WORK, not copied there on
# exit: the gate SIGKILLs a step at its timeout, and no trap runs then.
SHELL_LOG="$WORK/shell.log"
REBOOT_LOG="$WORK/reboot.log"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    SHELL_LOG="$KEEP_WORK/shell.log"
    REBOOT_LOG="$KEEP_WORK/reboot.log"
fi
mkdir -p "$WORK/bin" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$SHIM:/lib/ritz_start.o" \
    --file "$LINK_SCRIPT:/lib/linker_pie.ld" \
    --dir "$RITZLIB:/share/ritzlib" \
    --dir "$ROOT_DIR/projects/rz/testdata/fixtures/harland-workspace:test/rz-workspace" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "$SHELL_CMDLINE" > "$WORK/esp/harland/cmdline"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

# shell_session.py adds the serial port (a unix socket it listens on).
QEMU=(qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G
    -display none -no-reboot -monitor none
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}"
    -drive "format=raw,file=fat:rw:$WORK/esp"
    -device virtio-blk-pci,drive=initramfs
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs")

# One boot: shell_session.py with the mode in $1 (empty for the scripted
# session) and the transcript $2. Prints the serial tail on failure; returns
# 0 when the boot passed.
boot() {
    local mode="$1" log="$2" brc
    python3 "$SCRIPT_DIR/shell_session.py" $mode "$log" "$TIMEOUT" -- "${QEMU[@]}"
    brc=$?
    [ "$brc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$log" 2>/dev/null; then
        sed -n '/EXCEPTION/,/CR2/p' "$log" | head -20
        echo "FAIL: kernel exception or panic on the serial console"
        brc=1
    fi
    bash "$SCRIPT_DIR/kernel_complaints.sh" "$log" || brc=1
    if [ "$brc" -ne 0 ]; then
        echo "----- serial tail -----"
        tail -c 1500 "$log" 2>/dev/null | tr -d '\r'
        echo
        echo "-----------------------"
    fi
    return "$brc"
}

rc=0
boot "" "$SHELL_LOG" || rc=1
[ "$rc" -eq 0 ] && echo "PASS: scripted rzsh session on the serial console"
boot --reboot "$REBOOT_LOG" || rc=1
exit "$rc"
