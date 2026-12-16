#!/bin/bash
# Boot a release disk (`make release`'s dist/indium-<ver>/) as a user would
# and check it reaches its default mode.
#
# The disk is the only drive: the image file itself, read-only (QEMU writes
# to a snapshot), on NVMe as on EC2 Nitro and a laptop, under OVMF with no
# vvfat directory, no -kernel and no command line from the host. What boots
# is what the ESP holds: BOOTX64.EFI at the removable-media path, the
# kernel, the initramfs and harland/cmdline.
#
# Passes only if:
#   - SHA256SUMS checks: every file is the one the release recorded;
#   - the kernel's banner names the release's version and build id
#     (manifest.json), so the disk booted this release's kernel;
#   - init reached the default mode, the split Prism session
#     (`[init_prism] the split session is up`), and did not fall back;
#   - the kernel took no exception and did not panic.
#
# Usage: tools/test_release_boot.sh [DIST_DIR]
#        DIST_DIR       a dist/indium-<ver>/ directory (default: the newest
#                       under projects/indium/dist)
#        BOOT_TIMEOUT=N seconds for the boot (default 180; TCG: x4)
#        ACCEL=kvm|tcg  the accelerator (default: KVM where it works)
#        KEEP_WORK=DIR  copy the serial log (release-serial.log) into DIR
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#
# Exit: 0 = pass; 1 = the boot or a check failed; 2 = bad usage;
#       3 = a required tool or the release is missing: a SETUP ERROR.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
HARLAND_TOOLS="$INDIUM_DIR/../harland/tools"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

[ $# -le 1 ] || { echo "usage: $0 [DIST_DIR]" >&2; exit 2; }
DIST="${1:-}"
if [ -z "$DIST" ]; then
    for d in "$INDIUM_DIR"/dist/indium-*/; do
        [ -d "$d" ] || continue
        if [ -z "$DIST" ] || [ "$d" -nt "$DIST" ]; then DIST="$d"; fi
    done
fi
[ -n "$DIST" ] && [ -f "$DIST/manifest.json" ] \
    || setup_error "no release: run make -C projects/indium release (or pass DIST_DIR)"
DIST="${DIST%/}"

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v sha256sum >/dev/null || setup_error "sha256sum not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done

# shellcheck source=SCRIPTDIR/../../harland/tools/accel.sh
. "$HARLAND_TOOLS/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-180}")

(cd "$DIST" && sha256sum --quiet -c SHA256SUMS) || { echo "FAIL: $DIST/SHA256SUMS does not check"; exit 1; }
echo "PASS: SHA256SUMS checks"

read -r VERSION BUILD_ID IMAGE < <(python3 -c '
import json, sys
m = json.load(open(sys.argv[1]))
print(m["version"], m["build_id"], m["files"][0]["name"])' "$DIST/manifest.json") \
    || { echo "FAIL: $DIST/manifest.json does not read"; exit 1; }

read -r -a VIDEO <<< "$(make -s --no-print-directory -C "$INDIUM_DIR" print-prism-video)"
[ ${#VIDEO[@]} -gt 0 ] || setup_error "make print-prism-video gave no display device"

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi
SERIAL="$WORK/release-serial.log"
: > "$SERIAL"

UP="[init_prism] the split session is up"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
    -machine q35 -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "if=none,id=disk,format=raw,file=$DIST/$IMAGE,snapshot=on" \
    -device "nvme,serial=indium,drive=disk" \
    "${VIDEO[@]}" -device "virtio-keyboard-pci,romfile=" -device virtio-tablet-pci \
    -serial "file:$SERIAL" >/dev/null 2>&1 &
pid=$!
timed_out=1
for _ in $(seq 1 "$TIMEOUT"); do
    sleep 1
    grep -aqF -e "$UP" -e "KERNEL PANIC" -e "the split session failed" "$SERIAL" \
        && { timed_out=0; break; }
    grep -aqE "^FATAL: " "$SERIAL" && { timed_out=0; break; }
    kill -0 "$pid" 2>/dev/null || { timed_out=0; break; }
done
kill "$pid" 2>/dev/null
wait "$pid" 2>/dev/null

rc=0
fail() { echo "FAIL: $*"; rc=1; }
[ "$timed_out" -eq 0 ] || fail "no verdict within ${TIMEOUT}s"
grep -aqF "Harland $VERSION ($BUILD_ID)" "$SERIAL" \
    || fail "the kernel banner does not name Harland $VERSION ($BUILD_ID)"
grep -aqE "EXCEPTION|KERNEL PANIC" "$SERIAL" && fail "the kernel took an exception or panicked"
grep -aqF "the split session failed" "$SERIAL" && fail "init fell back from the split session"
grep -aqF "$UP" "$SERIAL" || fail "init never reported the split session up"
if [ "$rc" -ne 0 ]; then
    echo "----- serial log (tail) -----"
    tail -40 "$SERIAL"
    exit 1
fi
echo "PASS: $IMAGE booted Harland $VERSION ($BUILD_ID) to the split Prism session"
