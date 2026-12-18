#!/bin/bash
# One boot, many tests: boot Harland once with `-- mode=test suite=SUITES`
# and report every test of every suite on its own.
#
# init runs each suite in turn (projects/indium/src/boot_suite.ritz): tier1 is
# its built-in suite, any other name the image's /etc/suites/NAME.suite
# (projects/indium/suites/). Each manifest test runs alone, from cwd / with an
# empty /tmp, stopped at its own timeout. tools/boot_suite.py splits the
# serial log into one verdict, time and log excerpt per test, and prints the
# boot's overhead: kernel entry to the first test, read from
# /sys/boot/entry_ns.
#
# Shared fixtures start once, before the boot, and stop after it: each
# FIXTURE word is a command run in the background with the work directory as
# its cwd (BOOT_SUITE_WORK in its environment).
#
# Usage: tools/boot_suite.sh [SUITES]   (default: smoke,core)
#        EXPECT_FAIL="SUITE/TEST ..."  tests that must FAIL (the smoke suite's
#                                      deliberate one: smoke/fail)
#        BOOT_SUITE_SHARD=K/N          boot only shard K of N: the suites'
#                                      tests dealt across N boots by their
#                                      seconds in boot_costs.toml's [tests]
#                                      (boot_suite.py plan; default 1/1, all).
#                                      A shard dealt no test boots nothing
#        FIXTURE="CMD"                 a shared fixture for the boot
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N seconds the boot may take (default 300; TCG: x4)
#        KEEP_WORK=DIR  copy the serial log (boot-suite.log), each test's
#                       excerpt (SUITE.TEST.log) and suite-results.tsv, the
#                       rows ci_local.py reports as a step each, into DIR
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#        ACCEL=kvm|tcg  the accelerator (default: KVM where it works)
#
# Exit: 0 every test did what it should; 1 a test or a suite did not, the
# boot failed or a build failed; 3 a required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
SUITES="${1:-smoke,core}"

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

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

WORK="$(mktemp -d)"
FIXTURE_PID=""
cleanup() {
    [ -n "$FIXTURE_PID" ] && kill "$FIXTURE_PID" 2>/dev/null
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$WORK"/*.log "$WORK"/out/* "$KEEP_WORK"/ 2>/dev/null
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

SHARD="${BOOT_SUITE_SHARD:-1/1}"
expect=()
for t in ${EXPECT_FAIL:-}; do expect+=(--expect-fail "$t"); done
python3 "$SCRIPT_DIR/boot_suite.py" plan --suites "$SUITES" --shard "$SHARD" "${expect[@]}" \
    --out "$WORK/suites" >"$WORK/plan" || { echo "FAIL: planning shard $SHARD failed"; exit 1; }
{ read -r SUITES; read -r EXPECT_FAIL; } <"$WORK/plan"
if [ -z "$SUITES" ]; then
    echo "--- shard $SHARD: no test of ${1:-smoke,core} is dealt to it; nothing to boot"
    exit 0
fi

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --suites-dir "$WORK/suites" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "-- mode=test suite=$SUITES" > "$ESP/harland/cmdline"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

if [ -n "${FIXTURE:-}" ]; then
    echo "--- fixture: $FIXTURE"
    (cd "$WORK" && BOOT_SUITE_WORK="$WORK" exec bash -c "$FIXTURE") >"$WORK/fixture.log" 2>&1 &
    FIXTURE_PID=$!
fi

LOG="$WORK/boot-suite.log"
echo "--- boot: suite=$SUITES ($ACCEL, timeout ${TIMEOUT}s)"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 2 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs"
qrc=$?

expect=()
for t in ${EXPECT_FAIL:-}; do expect+=(--expect-fail "$t"); done
python3 "$SCRIPT_DIR/boot_suite.py" split "$LOG" --suites "$SUITES" "${expect[@]}" --out "$WORK/out"
rc=$?

if [ "$qrc" -eq 124 ]; then
    echo "FAIL: the boot did not power off within ${TIMEOUT}s"
    rc=1
fi
if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG"; then
    echo "FAIL: kernel exception or panic on the serial console"
    rc=1
fi
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
exit 0
