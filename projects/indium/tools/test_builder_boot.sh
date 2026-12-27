#!/bin/bash
# The builder image's boot gate (docs/DISTRIBUTION.md section 5.5): build it
# with `make builder-image`, boot it on the machine `make builder` boots, log
# in at the console as harland, and `rz new`, `rz build` and `rz test` a
# package in the home with the image's own toolchain
# (tools/builder_session.py drives the session). It passes when every step
# does and no kernel exception, panic or process fault is on the console.
#
#   tools/test_builder_boot.sh
#
# Environment:
#   SKIP_BUILD=1     boot the builder image already built
#   BOOT_TIMEOUT=N   seconds each step may take (default 600; TCG: x4)
#   ACCEL=kvm|tcg    the accelerator (default: KVM where it works, else TCG;
#                    tools/qemu_accel.sh)
#   REQUIRE_KVM=1    a machine without KVM is a SKIP (exit 0), not a TCG boot
#   KEEP_WORK=DIR    write the serial transcript, builder.log, into DIR
#   OVMF_CODE=F      OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass (or the REQUIRE_KVM skip); 1 a check or the build failed;
# 3 a required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"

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

if [ "${SKIP_BUILD:-0}" != 1 ]; then
    make -C "$INDIUM_DIR" builder-image || { echo "FAIL: make builder-image failed"; exit 1; }
fi
[ -f "$INDIUM_DIR/build/boot/builder.img" ] || { echo "FAIL: not built: build/boot/builder.img"; exit 1; }

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
trap 'rm -rf "$WORK"' EXIT
LOG="$WORK/builder.log"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOG="$KEEP_WORK/builder.log"
fi

# A blank storage disk of the boot's own: the login makes its home there.
qemu-img create -q -f qcow2 "$WORK/storage.qcow2" 2G || { echo "FAIL: qemu-img create failed"; exit 1; }
mapfile -t ARGV < <(make -s --no-print-directory -C "$INDIUM_DIR" print-builder-qemu \
    OVMF_CODE="$OVMF_CODE" BUILDER_BOOT="$INDIUM_DIR/build/boot/builder" \
    BUILDER_STORAGE="$WORK/storage.qcow2") \
    || { echo "FAIL: make print-builder-qemu failed"; exit 1; }
[ "${#ARGV[@]}" -gt 0 ] || { echo "FAIL: make print-builder-qemu printed nothing"; exit 1; }

ACCEL_USED=tcg
for word in "${ARGV[@]}"; do
    [ "$word" = kvm ] && ACCEL_USED=kvm
done
if [ "$ACCEL_USED" = tcg ] && [ "${REQUIRE_KVM:-0}" = 1 ]; then
    echo "SKIP: no KVM on this machine (REQUIRE_KVM=1)"
    exit 0
fi
TIMEOUT="${BOOT_TIMEOUT:-600}"
[ "$ACCEL_USED" = tcg ] && TIMEOUT=$((TIMEOUT * 4))

echo "--- boot: the builder image under $ACCEL_USED (timeout ${TIMEOUT}s a step)"
started=$(date +%s)
python3 "$SCRIPT_DIR/builder_session.py" "$LOG" "$TIMEOUT" -- \
    "${ARGV[@]}" -display none -no-reboot -monitor none
rc=$?
echo "--- the session took $(( $(date +%s) - started ))s"
if [ "$rc" -ne 0 ]; then
    echo "--- serial tail:"
    tail -n 40 "$LOG"
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    echo "FAIL: the builder image's session"
    exit 1
fi
if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG"; then
    echo "FAIL: kernel exception or panic on the serial console"
    exit 1
fi
if grep -aqF "[fault]" "$LOG"; then
    echo "FAIL: a process faulted: $(grep -aF "[fault]" "$LOG" | head -1 | tr -d '\r')"
    exit 1
fi
echo "PASS: the builder image boots, logs in, and builds and tests a package"
