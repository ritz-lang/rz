#!/usr/bin/env bash
# Boot the shell image on an encrypted volume, on a plain one and on a pool
# sealed under a machine key, and prove from the serial console and QMP
# (tools/fde_session.py):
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
#   sealed   a pool `goliath2 format --passphrase-file` made: `write` and
#            `refuse` as above, then two boots into Prism, one with the
#            passphrase and one with the recovery code the format printed,
#            each to the greeter's login
#
# Every boot's system tree is its root pool, on a disk beside the volume.
#
# The machines are print-fde-qemu's and print-shell-qemu's, headless, booting
# the OS image in out/<compiler>/<profile>/ in shell mode. The volume and its
# passphrase are made fresh in a scratch directory by `make fde-test`.
#
# Usage: tools/test_fde_boot.sh     (or `make -C projects/indium fde-boot-test`)
#        SKIP_BUILD=1      consume the existing out/<compiler>/<profile>/
#                          image and cryptosec and goliath builds
#        BOOT_TIMEOUT=N    seconds to wait for each step (default 120; TCG: x4)
#        KEEP_WORK=DIR     write the serial transcripts (fde-*.log) into DIR
#        OVMF_CODE=F       OVMF firmware (default: search the usual paths)
#        FDE_FORMAT=F      the formatter (default the Makefile's)
#        GOLIATH2=F        the pool formatter (default goliath's build)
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
. "$SCRIPT_DIR/root_volume.sh"
os_out_build
if [ "${SKIP_BUILD:-0}" != 1 ]; then
    (cd "$ROOT_DIR" && ./rz build cryptosec) || fail "building cryptosec's fde_format failed"
    (cd "$ROOT_DIR" && ./rz build goliath) || fail "building goliath2 failed"
fi
GOLIATH2="${GOLIATH2:-$ROOT_DIR/projects/goliath/build/debug/goliath2}"
[ -x "$GOLIATH2" ] || setup_error "goliath2 not built: $GOLIATH2"

indium_make() { make -s --no-print-directory -C "$INDIUM_DIR" "$@"; }

WORK="$(mktemp -d)"
# Under /tmp, not $TMPDIR: a gate's TMPDIR overruns a unix socket's 107 bytes.
SOCKS="$(mktemp -d "${SOCK_DIR:-/tmp}/rz_fde_XXXXXX")"
trap 'rm -rf "$WORK" "$SOCKS"' EXIT
# The transcripts are written straight into KEEP_WORK: the gate SIGKILLs a
# step at its timeout, and no trap runs then.
LOGS="${KEEP_WORK:-$WORK}"
mkdir -p "$LOGS"
# Each verdict this run prints is kept in LOGS too, as fde*.verdict: in a
# gate, where every boot's stdout interleaves, the boot pool prints the ones
# that failed beside its FAILED line (projects/ritz/tools/boot_pool.py).
rm -f "$LOGS"/fde*.verdict
setup_error() { echo "SETUP ERROR: $*" | tee -a "$LOGS/fde.verdict" >&2; exit "$EXIT_SETUP"; }
fail() { echo "FAIL: $*" | tee -a "$LOGS/fde.verdict"; exit 1; }

# The greeter's art, which the driver tells its login by.
python3 "$SCRIPT_DIR/prism_art.py" xrgb "$INDIUM_DIR/assets/indium.png" "$WORK/indium.xrgb" >/dev/null \
    || fail "converting the greeter's art failed"
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$WORK/indium.xrgb:/share/indium/indium.xrgb" \
    --file "$INDIUM_DIR/assets/indium-wallpaper.png:/share/indium/indium-wallpaper.png" \
    --output "$WORK/system.tar" >/dev/null || fail "mkinitramfs failed"

# boot_volume DIR MODE: the system tree booted with print-MODE-cmdline's
# command line, as DIR.img and DIR.goliath.
boot_volume() {
    local words
    words="$(indium_make "print-$2-cmdline")"
    [ -n "$words" ] || fail "make print-$2-cmdline failed"
    root_volume "$1" "$words" "$WORK/system.tar" && root_volume_image "$1" || exit 1
}
ESP="$WORK/esp"
boot_volume "$ESP" shell
boot_volume "$WORK/unlock" unlock
rm -f "$WORK/system.tar"

PASSPHRASE="$WORK/fde/passphrase"
VOLUME="$WORK/fde/storage-test.raw"
indium_make fde-test FDE_DIR="$WORK/fde" FDE_TEST_PASSPHRASE="$PASSPHRASE" \
    ${FDE_FORMAT:+FDE_FORMAT="$FDE_FORMAT"} || fail "make fde-test failed"
PLAIN="$WORK/plain.qcow2"
indium_make "$PLAIN" SHELL_STORAGE="$PLAIN" || fail "make could not create the plain disk"

MARKER="$(cd "$SCRIPT_DIR" && python3 -c 'import fde_session; print(fde_session.MARKER)')"
[ -n "$MARKER" ] || fail "fde_session.py names no marker"

# The sealed pool, at the small fixed Argon2id cost `make fde-test` uses, so
# the guest's unlock does not depend on this host.
SEALED="$WORK/sealed.raw"
CODE="$WORK/recovery-code"
"$GOLIATH2" --passphrase-file "$PASSPHRASE" --kdf-memory-kib 8192 --kdf-passes 1 --kdf-lanes 1 \
    format "$SEALED" --size 512M > "$WORK/format.log" || fail "goliath2 could not format the sealed pool"
# The prompt takes a code in either case, with or without its dashes; the
# session types lower-case letters and digits.
sed -n 's/^recovery code: //p' "$WORK/format.log" | tr -d '-' | tr 'A-Z' 'a-z' > "$CODE"
[ -s "$CODE" ] || fail "goliath2 format printed no recovery code"

QMP="$SOCKS/qmp"
# fde_machine BOOT DISK: print-fde-qemu's argv into MACHINE.
fde_machine() {
    mapfile -t MACHINE < <(indium_make print-fde-qemu OVMF_CODE="$OVMF_CODE" \
        FDE_BOOT="$1" FDE_VOLUME="$2" FDE_QMP="$QMP")
    [ "${#MACHINE[@]}" -gt 0 ] || fail "make print-fde-qemu gave no machine"
}
fde_machine "$ESP" "$VOLUME"
FDE_QEMU=("${MACHINE[@]}")
fde_machine "$ESP" "$SEALED"
SEALED_QEMU=("${MACHINE[@]}")
fde_machine "$WORK/unlock" "$SEALED"
GREETER_QEMU=("${MACHINE[@]}")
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

# boot NAME SESSION SECRET_FILE [--sealed] QEMU_ARGV...: one fde_session.py
# boot, logged to fde-NAME.log, its verdicts to fde-NAME.verdict. A failure
# prints the serial tail and ends the test.
boot() {
    local name="$1" session="$2" secret="$3" log="$LOGS/fde-$1.log" sealed=() rc
    local verdict="$LOGS/fde-$1.verdict"
    shift 3
    if [ "$1" = --sealed ]; then sealed=(--sealed); shift; fi
    echo "--- boot: $name"
    python3 -u "$SCRIPT_DIR/fde_session.py" "$session" "${sealed[@]}" --log "$log" \
        --serial "$SOCKS/con" --qmp "$QMP" --timeout "$TIMEOUT" --passphrase-file "$secret" \
        --kernel-elf "$KERNEL_ELF" -- "$@" -display none -no-reboot 2>&1 | tee "$verdict"
    rc=${PIPESTATUS[0]}
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    bash "$HARLAND_TOOLS/kernel_complaints.sh" "$log" 2>&1 | tee -a "$verdict"
    [ "${PIPESTATUS[0]}" -eq 0 ] || rc=1
    root_volume_booted "$log" 2>&1 | tee -a "$verdict"
    [ "${PIPESTATUS[0]}" -eq 0 ] || rc=1
    if [ "$rc" -ne 0 ]; then
        echo "----- serial tail ($name) -----"
        tail -c 2000 "$log" 2>/dev/null | tr -d '\r'
        echo
        echo "-----------------------"
        exit 1
    fi
}

boot write write "$PASSPHRASE" "${FDE_QEMU[@]}"
if grep -aqF "$MARKER" "$VOLUME"; then
    fail "the text written to /home is readable on the encrypted volume"
fi
echo "PASS: the text written to /home is not readable on the raw volume"

cp --sparse=always "$VOLUME" "$WORK/before.raw" || fail "could not copy the volume"
boot refuse refuse "$PASSPHRASE" "${FDE_QEMU[@]}"
cmp "$WORK/before.raw" "$VOLUME" || fail "a refused boot changed the volume"
echo "PASS: the refused boot left the volume as it was"

boot read read "$PASSPHRASE" "${FDE_QEMU[@]}"

boot plain plain "$PASSPHRASE" "${PLAIN_QEMU[@]}"
qemu-img convert -O raw "$PLAIN" "$WORK/plain.raw" || fail "qemu-img convert failed"
grep -aqF "$MARKER" "$WORK/plain.raw" \
    || fail "the text written to /home is not on the plain disk either: the encrypted volume's check proves nothing"
echo "PASS: the same text is readable on the plain disk"

boot sealed-write write "$PASSPHRASE" --sealed "${SEALED_QEMU[@]}"
if grep -aqF "$MARKER" "$SEALED"; then
    fail "the text written to /home is readable on the sealed pool"
fi
cp --sparse=always "$SEALED" "$WORK/before.raw" || fail "could not copy the sealed pool"
boot sealed-refuse refuse "$PASSPHRASE" --sealed "${SEALED_QEMU[@]}"
cmp "$WORK/before.raw" "$SEALED" || fail "a refused boot changed the sealed pool"
echo "PASS: the refused boot left the sealed pool as it was"
boot sealed-greeter greeter "$PASSPHRASE" --sealed "${GREETER_QEMU[@]}"
boot sealed-recovery greeter "$CODE" --sealed "${GREETER_QEMU[@]}"
boot sealed-read read "$CODE" --sealed "${SEALED_QEMU[@]}"

echo "PASS: a sealed pool boots to the greeter with its passphrase or its recovery code, and halts on three wrong passphrases ($MODE)"
echo "PASS: the encrypted volume opens with its passphrase and halts on three wrong ones, and a plain disk boots without the unlock stage ($MODE)"
