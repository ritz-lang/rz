#!/usr/bin/env bash
# Install Indium on QEMU the way docs/INSTALL.md says, through dist/indium-run:
# a release disk, compressed as it is published, a blank data disk, an
# answer file, a reboot and a second run (tools/indium_run_session.py drives
# each run on indium-run's serial console).
#
#   setup  indium-run --serial --answers F on a blank data disk: it unpacks
#          the .img.zst and makes the data disk; setup takes the answer file
#          and sshd listens (indium-run's serial boot line); a file written
#          in /home, and in /var the machine's name and sshd's host key,
#          survive the guest's reboot
#   again  indium-run --serial again, no answer file: no setup, and the
#          same are there
#
# After each run the boot copy indium-run made is gone, the release disk is
# byte for byte as shipped, and the password is on neither disk.
#
# The release disk is `make release`'s, built in a minute rather than the
# release build's hour: mkec2disk.build_release packs the OS image's /bin
# (no /test) with the release's boot line, `make print-release-cmdline`.
#
# Usage: tools/test_indium_run_boot.sh
#        SKIP_BUILD=1      consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N    seconds to wait for each step (default 120; TCG: x4)
#        KEEP_WORK=DIR     write the serial transcripts (indium-run-*.log) into DIR
#        OVMF_CODE=F       OVMF firmware (default: indium-run's search)
#
# Exit: 0 = every check passed; 1 = a check or the build failed; 3 = a
# required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
HARLAND_DIR="$(dirname "$INDIUM_DIR")/harland"
RUN="$INDIUM_DIR/dist/indium-run"
TIMEOUT="${BOOT_TIMEOUT:-120}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
fail() { echo "FAIL: $*"; exit 1; }

for tool in qemu-system-x86_64 qemu-img python3 make zstd mcopy cmp; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
# shellcheck source=SCRIPTDIR/../../harland/tools/os_out.sh
. "$HARLAND_DIR/tools/os_out.sh"
# shellcheck source=SCRIPTDIR/../../harland/tools/accel.sh
. "$HARLAND_DIR/tools/accel.sh"
os_out_build
accel_setup
TIMEOUT=$(accel_timeout "$TIMEOUT")
export ACCEL AUDIO=none

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
LOGS="${KEEP_WORK:-$WORK}"
mkdir -p "$LOGS"
umask 077

# --- the release disk ----------------------------------------------------
LINE="$(make -s --no-print-directory -C "$INDIUM_DIR" print-release-cmdline)"
[ -n "$LINE" ] || fail "make print-release-cmdline gave no line"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" \
    --output "$WORK/release.tar" >/dev/null || fail "mkinitramfs failed"
IMG="$WORK/indium-0.0.0-x86_64.img"
python3 -I - "$INDIUM_DIR/tools" "$HARLAND_DIR/inventory" "$IMG" "$LOADER_EFI" "$KERNEL_ELF" \
    "$WORK/release.tar" "$LINE" <<'EOF' || fail "could not pack the release disk"
import sys
from pathlib import Path
sys.path[:0] = sys.argv[1:3]
import mkec2disk
out, efi, kernel, tar, line = sys.argv[3:8]
mkec2disk.build_release(Path(out), Path(efi), Path(kernel), Path(tar), line, "0.0.0")
EOF
rm -f "$WORK/release.tar"
zstd -q --rm "$IMG" || fail "zstd failed"
echo "PASS: a release disk with the line '$LINE', as $(basename "$IMG").zst"

ANSWERS="$WORK/answers"
printf '%s\n' "# Indium first-boot answers" "hostname = lab1" "user = ada" \
    "password = adapassword7" > "$ANSWERS"
DATA="$WORK/home/data.qcow2"
PORT=$(python3 -I -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')
ovmf=()
[ -z "${OVMF_CODE:-}" ] || ovmf=(--ovmf "$OVMF_CODE")

# run SESSION [ARG...]: one indium-run, logged to indium-run-SESSION.log.
run() {
    local session=$1 rc
    shift
    echo "--- run: $session"
    python3 "$SCRIPT_DIR/indium_run_session.py" "$session" --log "$LOGS/indium-run-$session.log" \
        --timeout "$TIMEOUT" --answers "$ANSWERS" --state "$WORK/host-key" \
        -- "$RUN" --serial --data "$DATA" --ssh-port "$PORT" --mem 2G "${ovmf[@]}" "$@" "$IMG.zst"
    rc=$?
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "indium-run could not be started"
    bash "$HARLAND_DIR/tools/kernel_complaints.sh" "$LOGS/indium-run-$session.log" || rc=1
    if [ "$rc" -ne 0 ]; then
        echo "----- serial tail ($session) -----"
        tail -c 3000 "$LOGS/indium-run-$session.log" | tr -d '\r'
        echo
        exit 1
    fi
    [ ! -e "$DATA.boot.img" ] || fail "indium-run left its boot copy $DATA.boot.img"
    cmp -s "$IMG.unpacked" "$IMG" || fail "the release disk changed"
    if grep -aqF adapassword7 "$DATA" "$IMG"; then fail "the password is readable on a disk"; fi
    echo "PASS: the boot copy is gone, the release disk is as shipped, no disk holds the password"
}

# The disk indium-run unpacks, as the release's zstd holds it.
zstd -q -d -c "$IMG.zst" > "$IMG.unpacked" || fail "zstd -d failed"
run setup --answers "$ANSWERS"
[ -f "$DATA" ] && [ -f "$IMG" ] || fail "indium-run made no data disk, or did not unpack the image"
run again

echo "PASS: Indium installed through indium-run: answer file, reboot, a second run ($ACCEL)"
