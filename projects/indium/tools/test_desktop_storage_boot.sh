#!/usr/bin/env bash
# Boot a guest on a blank disk made by `make indium-desktop`'s storage rule
# (DESKTOP_STORAGE_SIZE, 20G) and prove, from the serial log, that the
# kernel claims the disk for /home and /var and df tells the truth about it:
#
#   cat /sys/storage/state   -> mounted: the pool is on the disk
#   df -P /home, df -P /var  -> 1024-blocks is the pool's size, the same for
#                               both: near the disk's size and never more
#                               (labels and the metadata's second copy)
#   echo ... > /home/..., /var/...; cat -> both persistent trees take writes
#   55 MB to /home, df -P / /home -> the pool's used moves with /home
#   55 MB to /tmp, df -P /tmp /home -> /tmp's used (its cap's count, on
#                               the row for memory at /) moves, and the
#                               pool's does not
#
# Then README.md's grown disk: a STORAGE_SIZE (512M) disk takes a file in
# /home and in /var, `qemu-img resize` grows it to the desktop's size, and
# the next boot keeps both files, with df reporting a pool grown with the
# disk: the mount adds a chunk for each region the disk gained.
#
# The machine is `make shell`'s (print-shell-qemu, booting the OS image in
# out/<compiler>/<profile>/ in shell mode) with the disk in place of
# SHELL_STORAGE: the claim and the space df reports are the kernel's, the
# same on every mode, and this one needs no host GPU.
#
# Usage: tools/test_desktop_storage_boot.sh
#        SKIP_BUILD=1      consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N    seconds to wait for each prompt (default 180;
#                          TCG: x4) but the 55 MB /home write's, which
#                          waits HOME_WRITE_TIMEOUT (420 s; TCG: x4)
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
# The wait for the 55 MB `cat > /home/big` alone; every other prompt waits TIMEOUT.
# open #6979: 2-3 min per 55 MB on the current goliath write path; back to 180 s when it lands
HOME_WRITE_TIMEOUT=420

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
# print-shell-qemu's machine boots SHELL_BOOT.img.
python3 "$HARLAND_DIR/inventory/esp_image.py" build "$ESP.img" --no-readme --label HARLAND --dir "$ESP" >/dev/null \
    || { echo "FAIL: building the boot volume failed"; exit 1; }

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
    local disk=$1 session=$2 argv log rc disk_bytes
    disk_bytes=$(virtual_size "$disk") || { echo "FAIL: qemu-img info $disk failed"; return 1; }
    mapfile -t argv < <(make -s --no-print-directory -C "$INDIUM_DIR" print-shell-qemu \
        OVMF_CODE="$OVMF_CODE" SHELL_BOOT="$ESP" SHELL_STORAGE="$disk") \
        || { echo "FAIL: make print-shell-qemu failed"; return 1; }
    if [ -z "$MODE" ]; then
        MODE=TCG
        for word in "${argv[@]}"; do
            if [ "$word" = kvm ]; then MODE=KVM; fi
        done
        if [ "$MODE" = TCG ]; then
            TIMEOUT=$((TIMEOUT * 4))
            HOME_WRITE_TIMEOUT=$((HOME_WRITE_TIMEOUT * 4))
        fi
        echo "boot: $MODE"
    fi
    argv+=("-display" "none")
    log="$WORK/desktop-$session.log"
    printf '%s\n' "${argv[@]}" > "$WORK/$session.argv"
    echo "--- boot: $session"
    python3 - "$log" "$TIMEOUT" "$WORK/$session.argv" "$HARLAND_TOOLS" "$disk_bytes" "$session" "$WORK/pool-kib" "$HOME_WRITE_TIMEOUT" <<'PY'
import re
import sys

log, timeout, argv_file, tools_dir = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4]
disk_kib = int(sys.argv[5]) // 1024
session = sys.argv[6]
pool_kib_file = sys.argv[7]     # the pool size the last session's df showed
write_wait = float(sys.argv[8])  # the 55 MB /home write's own wait (HOME_WRITE_TIMEOUT)
NEAR = 0.9                      # the least of the disk a pool covers
sys.path.insert(0, tools_dir)
import shell_session as ss

qemu = open(argv_file).read().splitlines()
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def plain(lines):
    return [p for p in (ANSI.sub("", line).strip() for line in lines) if p]


def only(want):
    return lambda ls: plain(ls) == [want]


# df -P's one row under its header: the 1024-blocks column is the pool's
# size, near the disk's and no more. After the disk grows, it is larger
# than the pool was before: the pool grows with the disk.
def df_reports_the_pool(ls):
    out = plain(ls)
    rows = [line.split() for line in out[1:]]
    if len(out) != 2 or not out[0].startswith("Filesystem") or len(rows[0]) < 2:
        return False
    if not rows[0][1].isdigit():
        return False
    size = int(rows[0][1])
    ok = NEAR * disk_kib <= size <= disk_kib
    print(f"pool KiB {size} on a disk of {disk_kib} KiB")
    if session == "after-grow":
        before = int(open(pool_kib_file).read())
        print(f"pool KiB before the disk grew {before}, after {size}")
        ok = ok and size > before
    else:
        open(pool_kib_file, "w").write(str(size))
    return ok


CLAIMED = ("cat /sys/storage/state", "the kernel claims the disk", only("mounted"))
DF = [
    ("df -P /home", "df on /home reports the pool's size, not the disk's", df_reports_the_pool),
    ("df -P /var", "df on /var reports the same pool", df_reports_the_pool),
]
WRITES = [
    ("echo home-ok > /home/desktop-check", "/home takes a write", ss._no_error("rzsh:")),
    ("cat /home/desktop-check", "/home reads it back", only("home-ok")),
    ("echo var-ok > /var/desktop-check", "/var takes a write", ss._no_error("rzsh:")),
    ("cat /var/desktop-check", "/var reads it back", only("var-ok")),
]
# df -P's used KiB by mount point, for each row under its header.
def df_used(ls):
    rows = [line.split() for line in plain(ls)[1:]]
    return {r[-1]: int(r[2]) for r in rows if len(r) == 6 and r[2].isdigit()}


# The used KiB the last df -P showed.
seen = {}
MOVED_KIB = 50 * 1024       # what 55 MB written must move, at least
STILL_KIB = 5 * 1024        # what a tree not written to may drift


# df -P / /home (or /tmp /home): one row each, memory's at / and the
# pool's at /home. df -P /tmp puts /tmp's own space, its cap and what its
# files hold, on the row for /: an exact count, where / is all of RAM and
# moves with whatever the kernel frees or allocates meanwhile.
def remember(ls):
    used = df_used(ls)
    seen.clear()
    seen.update(used)
    return set(used) == {"/", "/home"}


# df -P after a write to `grew`: its used is up MOVED_KIB or more,
# and `still`'s (when given) has stayed within STILL_KIB.
def moved(grew, still):
    def check(ls):
        used = df_used(ls)
        ok = (set(used) == {"/", "/home"} and set(seen) == {"/", "/home"}
              and used[grew] - seen[grew] >= MOVED_KIB
              and (still is None or abs(used[still] - seen[still]) <= STILL_KIB))
        print(f"df used KiB before {seen} after {used}")
        seen.clear()
        seen.update(used)
        return ok
    return check


EIGHT_CHUNKS = " ".join(["/tmp/chunk"] * 8)
SPACE = [
    ("seq 1 1000000 > /tmp/chunk", "seq writes a 6.9 MB chunk to /tmp", ss._no_error("rzsh:")),
    ("df -P / /home", "df shows memory at / and the pool at /home", remember),
    (f"cat {EIGHT_CHUNKS} > /home/big", "/home takes 55 MB", ss._no_error("cat:"), None, write_wait),
    ("df -P / /home", "55 MB written to /home moves the pool's used", moved("/home", None)),
    ("df -P /tmp /home", "df shows /tmp's count and the pool", remember),
    (f"cat {EIGHT_CHUNKS} > /tmp/big", "/tmp takes 55 MB", ss._no_error("cat:")),
    ("df -P /tmp /home", "55 MB written to /tmp moves /tmp's used and not the pool's",
     moved("/", "/home")),
    ("rm /tmp/big /tmp/chunk /home/big", "rm removes the big files", ss._no_error("rm:")),
]
KEPT = [
    ("cat /home/desktop-check", "/home kept its file through the resize", only("home-ok")),
    ("cat /var/desktop-check", "/var kept its file through the resize", only("var-ok")),
]
ss.SESSION = {
    "fresh": [CLAIMED, *DF, *WRITES, *SPACE],
    "before-grow": [CLAIMED, *DF, *WRITES],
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
echo "PASS: a ${DISK_BYTES}-byte desktop disk holds the pool for /home and /var, df reports the pool and each tree's use, and a grown disk keeps its files and grows its pool ($MODE)"
exit 0
