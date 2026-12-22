#!/usr/bin/env bash
# Boot the shell image on an encrypted volume and on a plain one, and prove
# from the serial console and QMP (tools/fde_session.py):
#
#   write    `make fde-test`'s volume and its passphrase, typed at the unlock
#            prompt: the volume mounts, rzsh prompts, /home takes a file, and
#            `exit` powers off with the volume's key wiped. The file's text
#            is nowhere on the raw disk.
#   refuse   the same volume and three wrong passphrases: `fde_unlock: wrong
#            passphrase 3 times; halting`, no rzsh, `[fde] block keys wiped
#            before poweroff`, and a power-off, not a panic or a reset. The
#            disk is byte for byte what it was.
#   read     the right passphrase again: the file reads back
#   plain    `make shell`'s disk, not encrypted: rzsh with no unlock stage.
#            The same file's text is on this raw disk, so the check that it
#            is not on the encrypted one can fail.
#
# The machines are print-fde-qemu's and print-shell-qemu's, headless, booting
# the OS image in out/<compiler>/<profile>/ in shell mode. The volume and its
# passphrase are made fresh in a scratch directory by `make fde-test`.
#
# Usage: tools/test_fde_boot.sh     (or `make -C projects/indium fde-boot-test`)
#        SKIP_BUILD=1      consume the existing out/<compiler>/<profile>/
#                          image and cryptosec build
#        BOOT_TIMEOUT=N    seconds to wait for each step (default 120; TCG: x4)
#        KEEP_WORK=DIR     write the serial transcripts (fde-*.log) into DIR
#        OVMF_CODE=F       OVMF firmware (default: search the usual paths)
#        FDE_FORMAT=F      the formatter (default the Makefile's)
#
# Exit: 0 = every check passed; 1 = a check or the build failed; 3 = a
# required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
HARLAND_TOOLS="$(dirname "$INDIUM_DIR")/harland/tools"
TIMEOUT="${BOOT_TIMEOUT:-120}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
fail() { echo "FAIL: $*"; exit 1; }

for tool in qemu-system-x86_64 qemu-img python3 make cmp; do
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
if [ "${SKIP_BUILD:-0}" != 1 ]; then
    (cd "$ROOT_DIR" && ./rz build cryptosec) || fail "building cryptosec's fde_format failed"
fi

indium_make() { make -s --no-print-directory -C "$INDIUM_DIR" "$@"; }

WORK="$(mktemp -d)"
# Under /tmp, not $TMPDIR: a gate's TMPDIR overruns a unix socket's 107 bytes.
SOCKS="$(mktemp -d "${SOCK_DIR:-/tmp}/rz_fde_XXXXXX")"
trap 'rm -rf "$WORK" "$SOCKS"' EXIT
# The transcripts are written straight into KEEP_WORK: the gate SIGKILLs a
# step at its timeout, and no trap runs then.
LOGS="${KEEP_WORK:-$WORK}"
mkdir -p "$LOGS"

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || fail "mkinitramfs failed"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
indium_make print-shell-cmdline > "$ESP/harland/cmdline" || fail "make print-shell-cmdline failed"
# print-fde-qemu's and print-shell-qemu's machines boot <volume>.img.
python3 "$HARLAND_DIR/inventory/esp_image.py" build "$ESP.img" --no-readme --label HARLAND --dir "$ESP" >/dev/null \
    || fail "building the boot volume failed"

PASSPHRASE="$WORK/fde/passphrase"
VOLUME="$WORK/fde/storage-test.raw"
indium_make fde-test FDE_DIR="$WORK/fde" FDE_TEST_PASSPHRASE="$PASSPHRASE" \
    ${FDE_FORMAT:+FDE_FORMAT="$FDE_FORMAT"} || fail "make fde-test failed"
PLAIN="$WORK/plain.qcow2"
indium_make "$PLAIN" SHELL_STORAGE="$PLAIN" || fail "make could not create the plain disk"

MARKER="$(cd "$SCRIPT_DIR" && python3 -c 'import fde_session; print(fde_session.MARKER)')"
[ -n "$MARKER" ] || fail "fde_session.py names no marker"

QMP="$SOCKS/qmp"
mapfile -t FDE_QEMU < <(indium_make print-fde-qemu OVMF_CODE="$OVMF_CODE" \
    FDE_BOOT="$ESP" FDE_VOLUME="$VOLUME" FDE_QMP="$QMP")
[ "${#FDE_QEMU[@]}" -gt 0 ] || fail "make print-fde-qemu gave no machine"
mapfile -t PLAIN_QEMU < <(indium_make print-shell-qemu OVMF_CODE="$OVMF_CODE" \
    SHELL_BOOT="$ESP" SHELL_STORAGE="$PLAIN")
[ "${#PLAIN_QEMU[@]}" -gt 0 ] || fail "make print-shell-qemu gave no machine"
PLAIN_QEMU+=(-qmp "unix:$QMP,server=on,wait=off")

MODE=TCG
for word in "${FDE_QEMU[@]}"; do
    if [ "$word" = kvm ]; then MODE=KVM; fi
done
if [ "$MODE" = TCG ]; then TIMEOUT=$((TIMEOUT * 4)); fi
echo "boot: $MODE"

# boot SESSION QEMU_ARGV...: one fde_session.py boot, logged to
# fde-SESSION.log. A failure prints the serial tail and ends the test.
boot() {
    local session="$1" log="$LOGS/fde-$1.log" rc
    shift
    echo "--- boot: $session"
    python3 "$SCRIPT_DIR/fde_session.py" "$session" --log "$log" --serial "$SOCKS/con" \
        --qmp "$QMP" --timeout "$TIMEOUT" --passphrase-file "$PASSPHRASE" \
        -- "$@" -display none -no-reboot
    rc=$?
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    bash "$HARLAND_TOOLS/kernel_complaints.sh" "$log" || rc=1
    if [ "$rc" -ne 0 ]; then
        echo "----- serial tail ($session) -----"
        tail -c 2000 "$log" 2>/dev/null | tr -d '\r'
        echo
        echo "-----------------------"
        exit 1
    fi
}

boot write "${FDE_QEMU[@]}"
if grep -aqF "$MARKER" "$VOLUME"; then
    fail "the text written to /home is readable on the encrypted volume"
fi
echo "PASS: the text written to /home is not readable on the raw volume"

cp --sparse=always "$VOLUME" "$WORK/before.raw" || fail "could not copy the volume"
boot refuse "${FDE_QEMU[@]}"
cmp "$WORK/before.raw" "$VOLUME" || fail "a refused boot changed the volume"
echo "PASS: the refused boot left the volume as it was"

boot read "${FDE_QEMU[@]}"

boot plain "${PLAIN_QEMU[@]}"
qemu-img convert -O raw "$PLAIN" "$WORK/plain.raw" || fail "qemu-img convert failed"
grep -aqF "$MARKER" "$WORK/plain.raw" \
    || fail "the text written to /home is not on the plain disk either: the encrypted volume's check proves nothing"
echo "PASS: the same text is readable on the plain disk"

echo "PASS: the encrypted volume opens with its passphrase and halts on three wrong ones, and a plain disk boots without the unlock stage ($MODE)"
