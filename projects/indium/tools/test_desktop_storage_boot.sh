#!/usr/bin/env bash
# Boot a guest on a blank disk made by `make indium-desktop`'s storage rule
# (DESKTOP_STORAGE_SIZE, 20G) and prove, from the serial log, that the
# kernel claims the whole disk for /home and /var:
#
#   cat /sys/storage/state   -> mounted: the pool is on the disk
#   df -P /home, df -P /var  -> 1024-blocks is the disk's size, exactly
#   echo ... > /home/..., /var/...; cat -> both persistent trees take writes
#
# Then README.md's way to grow an existing disk: a STORAGE_SIZE (512M) disk
# takes a file in /home and in /var, `qemu-img resize` grows it to the
# desktop's size, and the next boot's df reports the new size with both
# files still there.
#
# The machine is `make shell`'s (print-shell-qemu, booting the OS image in
# out/<compiler>/<profile>/ in shell mode) with the disk in place of
# SHELL_STORAGE: the claim and the space df reports are the kernel's, the
# same on every mode, and this one needs no host GPU.
#
# Usage: tools/test_desktop_storage_boot.sh
#        SKIP_BUILD=1      consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N    seconds to wait for each prompt (default 180;
#                          TCG: x4)
#        KEEP_WORK=DIR     copy the serial transcripts (desktop-*.log) into DIR
#        OVMF_CODE=F       OVMF firmware (default: search the usual paths)
#        DESKTOP_STORAGE_SIZE=S  the disk's size (default the Makefile's)
#
# Exit: 0 = every check passed; 1 = a check or the build failed; 3 = a
# required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"
HARLAND_TOOLS="$HARLAND_DIR/tools"
TIMEOUT="${BOOT_TIMEOUT:-180}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

for tool in qemu-system-x86_64 qemu-img python3 make; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
. "$HARLAND_TOOLS/qemu_epoll.sh"
. "$HARLAND_TOOLS/os_out.sh"
os_out_build

SHELL_CMDLINE="$(make -s --no-print-directory -C "$INDIUM_DIR" print-shell-cmdline)"
[ -n "$SHELL_CMDLINE" ] || setup_error "make print-shell-cmdline gave no command line"

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$ESP/harland/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "$SHELL_CMDLINE" > "$ESP/harland/cmdline"

virtual_size() {
    qemu-img info --output=json "$1" | python3 -c 'import json, sys; print(json.load(sys.stdin)["virtual-size"])'
}

# The disk, made by the rule `make indium-desktop` makes its own with.
DISK="$WORK/desktop-home.qcow2"
make -s --no-print-directory -C "$INDIUM_DIR" "$DISK" DESKTOP_STORAGE="$DISK" \
    || { echo "FAIL: make could not create the desktop disk"; exit 1; }
DISK_BYTES=$(virtual_size "$DISK") || { echo "FAIL: qemu-img info $DISK failed"; exit 1; }
echo "desktop disk: $DISK_BYTES bytes, $(stat -c %s "$DISK") bytes on the host"

# A disk made at STORAGE_SIZE by the same rule, for the grow check.
SMALL="$WORK/small-home.qcow2"
make -s --no-print-directory -C "$INDIUM_DIR" "$SMALL" PRISM_STORAGE="$SMALL" \
    || { echo "FAIL: make could not create the small disk"; exit 1; }
echo "small disk: $(virtual_size "$SMALL") bytes"

MODE=
# boot DISK SESSION: one shell boot on DISK playing SESSION (fresh,
# before-grow or after-grow), logged to $WORK/desktop-SESSION.log. Returns
# the session's status (3: QEMU did not start), or 1 for a kernel complaint.
boot() {
    local disk=$1 session=$2 argv log rc
    mapfile -t argv < <(make -s --no-print-directory -C "$INDIUM_DIR" print-shell-qemu \
        OVMF_CODE="$OVMF_CODE" SHELL_BOOT="$ESP" SHELL_STORAGE="$disk") \
        || { echo "FAIL: make print-shell-qemu failed"; return 1; }
    if [ -z "$MODE" ]; then
        MODE=TCG
        for word in "${argv[@]}"; do
            if [ "$word" = kvm ]; then MODE=KVM; fi
        done
        if [ "$MODE" = TCG ]; then TIMEOUT=$((TIMEOUT * 4)); fi
        echo "boot: $MODE"
    fi
    argv+=("-display" "none")
    log="$WORK/desktop-$session.log"
    printf '%s\n' "${argv[@]}" > "$WORK/$session.argv"
    echo "--- boot: $session"
    python3 - "$log" "$TIMEOUT" "$WORK/$session.argv" "$HARLAND_TOOLS" "$DISK_BYTES" "$session" <<'PY'
import re
import sys

log, timeout, argv_file, tools_dir = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4]
disk_kib = int(sys.argv[5]) // 1024
session = sys.argv[6]
sys.path.insert(0, tools_dir)
import shell_session as ss

qemu = open(argv_file).read().splitlines()
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def plain(lines):
    return [p for p in (ANSI.sub("", line).strip() for line in lines) if p]


def only(want):
    return lambda ls: plain(ls) == [want]


# df -P's one row under its header: the 1024-blocks column is the disk's
# size. Harland has no mount table, so the row names `/` whatever the path.
def df_reports_the_disk(ls):
    out = plain(ls)
    rows = [line.split() for line in out[1:]]
    return (len(out) == 2 and out[0].startswith("Filesystem")
            and len(rows[0]) > 1 and rows[0][1] == str(disk_kib))


CLAIMED = ("cat /sys/storage/state", "the kernel claims the disk", only("mounted"))
DF = [
    ("df -P /home", f"df on /home reports the disk's {disk_kib} KiB", df_reports_the_disk),
    ("df -P /var", f"df on /var reports the disk's {disk_kib} KiB", df_reports_the_disk),
]
WRITES = [
    ("echo home-ok > /home/desktop-check", "/home takes a write", ss._no_error("rzsh:")),
    ("cat /home/desktop-check", "/home reads it back", only("home-ok")),
    ("echo var-ok > /var/desktop-check", "/var takes a write", ss._no_error("rzsh:")),
    ("cat /var/desktop-check", "/var reads it back", only("var-ok")),
]
KEPT = [
    ("cat /home/desktop-check", "/home kept its file through the resize", only("home-ok")),
    ("cat /var/desktop-check", "/var kept its file through the resize", only("var-ok")),
]
ss.SESSION = {
    "fresh": [CLAIMED, *DF, *WRITES],
    "before-grow": [CLAIMED, *WRITES],
    "after-grow": [CLAIMED, *DF, *KEPT],
}[session]
ss.tty_session = lambda con, t: 0
ss.paste_session = lambda con, t: 0
ss.cmdline_session = lambda con, t: 0
sys.exit(ss.main([log, str(timeout), "--", *qemu]))
PY
    rc=$?
    if [ "$rc" -eq "$EXIT_SETUP" ]; then return "$rc"; fi
    bash "$HARLAND_TOOLS/kernel_complaints.sh" "$log" || rc=1
    if [ "$rc" -ne 0 ]; then
        echo "----- serial tail ($session) -----"
        tail -c 2000 "$log" 2>/dev/null | tr -d '\r'
        echo
        echo "-----------------------"
    fi
    return "$rc"
}

rc=0
boot "$DISK" fresh || rc=$?
if [ "$rc" -eq 0 ]; then
    boot "$SMALL" before-grow || rc=$?
fi
if [ "$rc" -eq 0 ]; then
    qemu-img resize -q "$SMALL" "$DISK_BYTES" || { echo "FAIL: qemu-img resize failed"; exit 1; }
    echo "small disk grown to $(virtual_size "$SMALL") bytes"
    boot "$SMALL" after-grow || rc=$?
fi
if [ "$rc" -eq "$EXIT_SETUP" ]; then
    echo "SETUP ERROR: QEMU could not be started" >&2
    exit "$EXIT_SETUP"
fi
[ "$rc" -eq 0 ] || exit 1
echo "PASS: a ${DISK_BYTES}-byte desktop disk is claimed whole for /home and /var, and a grown one keeps its files ($MODE)"
exit 0
