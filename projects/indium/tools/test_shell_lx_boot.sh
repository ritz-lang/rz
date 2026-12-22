#!/usr/bin/env bash
# lx on the machine `make shell` boots: the CPU it gets, and the one it
# used to get.
#
# Two boots of `make print-shell-qemu`'s own argv, with the image carrying
# the pinned Alpine minirootfs (as test_linux_boot.sh packs it):
#
#   shell machine   KVM with the host's CPU where QEMU starts under it, else
#                   TCG on the Makefile's SVM CPU. /sys/vm/backend names
#                   the backend (vmx or svm), and `linux uname -a` prints
#                   the Alpine guest's `Linux ...` line.
#   Haswell-v1      the CPU `make shell` gave before, under TCG: no VMX and
#                   no SVM. /sys/vm/backend is `none`, and both `linux` and
#                   `lx` say the machine has no hardware virtualisation,
#                   with no hint to rebuild the image.
#
# Usage: tools/test_shell_lx_boot.sh
#        SKIP_BUILD=1     consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N   seconds to wait for each prompt (default 300; TCG: x4)
#        ACCEL=kvm|tcg    the shell machine's accelerator, not accel.sh's probe
#        KEEP_WORK=DIR    copy the serial transcripts (shell_lx_*.log) into DIR
#        OVMF_CODE=F      OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v make >/dev/null || setup_error "make not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

# The accelerator is the Makefile's (tools/qemu_accel.sh), so this script
# only puts QEMU's main loop on epoll.
. "$HARLAND_DIR/tools/qemu_epoll.sh"

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in init rzsh linux lx lxk.elf; do
    [ -f "$INITRAMFS_BIN/$f.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/$f.elf"; exit 1; }
done

SHELL_CMDLINE="$(make -s --no-print-directory -C "$INDIUM_DIR" print-shell-cmdline)"
[ -n "$SHELL_CMDLINE" ] || setup_error "make print-shell-cmdline gave no command line"
read -r -a ALPINE_FILE < <(make -s --no-print-directory -C "$INDIUM_DIR" print-alpine-file) \
    || { echo "FAIL: make print-alpine-file: the pinned minirootfs was not fetched or did not match"; exit 1; }

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    "${ALPINE_FILE[@]}" --output "$ESP/harland/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "$SHELL_CMDLINE" > "$ESP/harland/cmdline"
# print-shell-qemu's machine boots SHELL_BOOT.img.
python3 "$HARLAND_DIR/inventory/esp_image.py" build "$ESP.img" --no-readme --label HARLAND --dir "$ESP" >/dev/null \
    || { echo "FAIL: building the boot volume failed"; exit 1; }

# shell_argv ACCEL STORAGE: print-shell-qemu's words for a machine on
# ACCEL, booting this ESP with STORAGE as its disk, into SHELL_ARGV.
shell_argv() {
    qemu-img create -q -f qcow2 "$2" 512M || { echo "FAIL: qemu-img create failed"; exit 1; }
    mapfile -t SHELL_ARGV < <(ACCEL="$1" make -s --no-print-directory -C "$INDIUM_DIR" print-shell-qemu \
        OVMF_CODE="$OVMF_CODE" SHELL_BOOT="$ESP" SHELL_STORAGE="$2") \
        || { echo "FAIL: make print-shell-qemu failed"; exit 1; }
    [ "${#SHELL_ARGV[@]}" -gt 0 ] || { echo "FAIL: make print-shell-qemu printed nothing"; exit 1; }
    SHELL_ARGV+=(-display none)
}

# The machine `make shell` boots, on the accelerator it picks.
shell_argv "${ACCEL:-}" "$WORK/shell.qcow2"
MODE=tcg
for word in "${SHELL_ARGV[@]}"; do
    if [ "$word" = kvm ]; then MODE=kvm; fi
done
# The backend harland picks: SVM first, so a KVM guest of an AMD host has
# SVM and one of an Intel host VMX; TCG's CPU has SVM.
EXPECT_BACKEND=svm
if [ "$MODE" = kvm ] && ! grep -qw svm /proc/cpuinfo; then
    EXPECT_BACKEND=vmx
fi
TIMEOUT="${BOOT_TIMEOUT:-300}"
if [ "$MODE" = tcg ]; then
    TIMEOUT=$((TIMEOUT * 4))
fi
printf '%s\n' "${SHELL_ARGV[@]}" > "$WORK/shell.argv"

# The same machine on the CPU `make shell` gave before: TCG's Haswell-v1.
shell_argv tcg "$WORK/haswell.qcow2"
for i in "${!SHELL_ARGV[@]}"; do
    if [ "${SHELL_ARGV[$i]}" = "-cpu" ]; then
        SHELL_ARGV[$((i + 1))]=Haswell-v1
    fi
done
printf '%s\n' "${SHELL_ARGV[@]}" > "$WORK/haswell.argv"

NO_VIRT="this machine has no hardware virtualisation (VMX or SVM); lx needs one"

# session LOG TIMEOUT ARGV_FILE CASE: one boot under shell_session.py.
session() {
    python3 - "$@" "$HARLAND_DIR/tools" "$EXPECT_BACKEND" "$NO_VIRT" <<'PY'
import re
import sys

log, timeout, argv_file, case, tools_dir, backend, no_virt = sys.argv[1:8]
sys.path.insert(0, tools_dir)
import shell_session as ss


# `linux` tints the terminal with an OSC sequence around the guest's output.
OSC = re.compile("\x1b\\][^\x07]*\x07")


def says(ls, text):
    return any(text in line for line in ls)


def plain(ls):
    return [OSC.sub("", line) for line in ls]


if case == "shell":
    ss.SESSION = [
        ("cat /sys/vm/backend", f"/sys/vm/backend is {backend}",
         lambda ls: any(line.strip() == backend for line in ls)),
        ("linux uname -a", "linux runs Alpine's uname under lx",
         lambda ls: any(line.startswith("Linux ") for line in plain(ls))
         and not any(line.startswith(("linux:", "lx:")) and "making" not in line for line in ls)),
    ]
else:
    ss.SESSION = [
        ("cat /sys/vm/backend", "/sys/vm/backend is none",
         lambda ls: any(line.strip() == "none" for line in ls)),
        ("linux uname -a", "linux names the missing VMX or SVM",
         lambda ls: says(ls, f"linux: {no_virt}") and not says(ls, "rebuild")
         and not says(ls, "Cannot allocate memory")),
        ("lx /home/.linux/alpine/bin/busybox true", "lx names it too",
         lambda ls: says(ls, f"lx: {no_virt}") and not says(ls, "rebuild")),
    ]
ss.cmdline_session = lambda con, t: 0
ss.tty_session = lambda con, t: 0
ss.paste_session = lambda con, t: 0
sys.exit(ss.main([log, timeout, "--", *open(argv_file).read().splitlines()]))
PY
}

rc=0
echo "--- boot: make shell's machine ($MODE, backend $EXPECT_BACKEND; timeout ${TIMEOUT}s per prompt)"
if ! session "$WORK/shell_lx_shell.log" "$TIMEOUT" "$WORK/shell.argv" shell; then
    echo "----- serial (tail) -----"
    tail -n 60 "$WORK/shell_lx_shell.log" 2>/dev/null
    rc=1
fi
HASWELL_TIMEOUT=$((${BOOT_TIMEOUT:-300} * 4))
echo "--- boot: make shell's machine on Haswell-v1 (TCG; timeout ${HASWELL_TIMEOUT}s per prompt)"
if ! session "$WORK/shell_lx_haswell.log" "$HASWELL_TIMEOUT" "$WORK/haswell.argv" haswell; then
    echo "----- serial (tail) -----"
    tail -n 60 "$WORK/shell_lx_haswell.log" 2>/dev/null
    rc=1
fi
exit "$rc"
