#!/usr/bin/env bash
# `linux` on a booted Indium: the image carries Alpine, so a user at the
# shell gets an Alpine shell with no step on the build host.
#
# The image is the OS build's /bin and /test plus the pinned Alpine
# minirootfs, packed by the Makefile's own mkinitramfs argument (`make
# print-alpine-file`, which fetches it once and checks its sha256). Then:
#
#   alpine_tree.py check-image     the packed image has the minirootfs at
#                                  lx's path, with the pinned digest
#   linux --root                   the first run makes the Alpine root from
#                                  it and opens ash, as the island's root,
#                                  at `alpine:...# `
#   cat /etc/alpine-release        the pinned release
#   stat /etc/shadow               lxk's owner table, seeded from the layer:
#                                  root:shadow 0640
#   su to uid 1000: cat, chown     the session user (lxk's /etc/passwd has
#                                  root and the session's accounts) may not
#                                  read /etc/shadow or chown /etc/motd
#   su to uid 1000: set -C; : >    an exclusive create is refused in /etc,
#                                  leaving no file, and owned by the user in
#                                  /tmp
#   chown 70:70 /etc/motd         the island's root may
#   ls -a /, cat and ln -s on      the table is out of the guest's sight
#   /.lx-owners
#   exit                           back at rzsh's prompt
#   linux stat /etc/motd           the next container sees 70:70; rzsh's
#                                  exit powers the machine off
#
# Shell mode (`make print-shell-cmdline`), on q35 behind the IOMMU as `make
# shell` boots it, with a fresh storage disk. lx runs its guest under
# SVM emulated by TCG, or with LX_BACKEND=svm-kvm or vmx on the host's own.
#
# Usage: tools/test_linux_boot.sh
#        SKIP_BUILD=1     consume the existing out/<compiler>/<profile>/ image
#        LX_BACKEND=B     svm (TCG, the default), svm-kvm or vmx (accel.sh)
#        BOOT_TIMEOUT=N   seconds to wait for each prompt (default 300; TCG: x4)
#        KEEP_WORK=DIR    copy the serial transcript (linux.log) into DIR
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

. "$PROJECTS_DIR/harland/tools/accel.sh"
# qemu64 does not advertise RDRAND; apk's libcrypto asks getrandom for it.
accel_lx "${LX_BACKEND:-svm}" +rdrand
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
. "$HARLAND_DIR/tools/esp_disk.sh"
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
if python3 "$HARLAND_DIR/tools/alpine_tree.py" check-image "$ESP/harland/initramfs.tar"; then
    echo "PASS: the image carries the pinned Alpine minirootfs at lx's path"
else
    echo "FAIL: the image does not carry the pinned Alpine minirootfs"
    exit 1
fi
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "$SHELL_CMDLINE" > "$ESP/harland/cmdline"
esp_disk "$ESP" || exit 1
qemu-img create -q -f qcow2 "$WORK/storage.qcow2" 512M || { echo "FAIL: qemu-img create failed"; exit 1; }
VERSION="$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import alpine_tree; print(alpine_tree.MINIROOTFS_VERSION)' "$HARLAND_DIR/tools")"

ARGV_FILE="$WORK/qemu.argv"
printf '%s\n' qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 2 -m 2G \
    -machine q35,kernel-irqchip=split -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" \
    "${ESP_DISK[@]}" \
    -drive "file=$WORK/storage.qcow2,format=qcow2,if=none,id=storage" \
    -device virtio-blk-pci,drive=storage > "$ARGV_FILE"

echo "--- boot: Indium shell, linux (timeout ${TIMEOUT}s per prompt)"
python3 - "$WORK/linux.log" "$TIMEOUT" "$ARGV_FILE" "$HARLAND_DIR/tools" "$VERSION" <<'PY'
import sys

log, timeout, argv_file, tools_dir, version = sys.argv[1:6]
sys.path.insert(0, tools_dir)
import shell_session as ss

# ash's prompt is PS1 `alpine:\w\$ `, `#` for root; the directory varies,
# so a step ends at `alpine:` and the rest of the prompt leads the next step's echoed line,
# which no check reads.
ALPINE = b"alpine:"
# A shell as the session's user: uid 1000, the login's line in the root's
# /etc/passwd.
SESSION_USER = 'su -s /bin/sh "$(awk -F: ' + "'$3 == 1000 { print $1; exit }'" + ' /etc/passwd)"'

ss.SESSION = [
    ("linux --root", "linux --root makes the Alpine root from the image's minirootfs and opens ash",
     lambda ls: any("making the Alpine root" in line for line in ls)
     and not any(line.startswith("linux:") and "making" not in line for line in ls),
     ALPINE),
    ("cat /etc/alpine-release", f"the root is the pinned Alpine {version}",
     lambda ls: any(line.endswith(version) for line in ls)
     and not any("No such file" in line for line in ls), ALPINE),
    ("stat -c shadow=%u:%g/%a /etc/shadow", "/etc/shadow is root:shadow 0640, as the layer gave it",
     lambda ls: any(line.endswith("shadow=0:42/640") for line in ls), ALPINE),
    (SESSION_USER + ' -c "cat /etc/shadow"', "the session user may not read it",
     lambda ls: any("Permission denied" in line for line in ls)
     and not any(line.startswith("root:") for line in ls), ALPINE),
    (SESSION_USER + ' -c "chown 1000 /etc/motd"', "nor give itself root's file",
     lambda ls: any("Operation not permitted" in line for line in ls), ALPINE),
    # Under noclobber ash creates with O_CREAT|O_EXCL.
    (SESSION_USER + ' -c "set -C; : > /etc/excl"; ls /etc/excl',
     "nor create a file exclusively in root's /etc, which keeps no file of it",
     lambda ls: any("Permission denied" in line for line in ls)
     and any("No such file" in line for line in ls), ALPINE),
    (SESSION_USER + ' -c "set -C; : > /tmp/excl; stat -c excl=%u /tmp/excl"',
     "an exclusive create in /tmp is the session user's file",
     lambda ls: any(line.startswith("excl=") and line[5:].isdigit() and int(line[5:]) >= 1000
                    for line in ls), ALPINE),
    ("chown 70:70 /etc/motd", "root may",
     lambda ls: not any("chown:" in line for line in ls), ALPINE),
    ("ls -a / | grep -c lx-owners", "the owner table is not listed in the guest's root",
     lambda ls: any(line.strip() == "0" for line in ls), ALPINE),
    ("cat /.lx-owners", "nor opened by its name",
     lambda ls: any("No such file" in line for line in ls), ALPINE),
    ("ln -s /.lx-owners/. /srv/peek", "nor linked to, through a dot",
     lambda ls: any("Permission denied" in line for line in ls), ALPINE),
    ("exit", "ash exits back to rzsh",
     lambda ls: not any(line.startswith("linux:") for line in ls)),
    ("linux stat -c motd=%u:%g /etc/motd", "the next container sees the chown",
     lambda ls: any(line.endswith("motd=70:70") for line in ls)),
]
ss.cmdline_session = lambda con, t: 0
ss.tty_session = lambda con, t: 0
ss.paste_session = lambda con, t: 0
sys.exit(ss.main([log, timeout, "--", *open(argv_file).read().splitlines()]))
PY
rc=$?
if [ "$rc" -ne 0 ]; then
    echo "----- serial (tail) -----"
    tail -n 60 "$WORK/linux.log" 2>/dev/null
fi
exit "$rc"
