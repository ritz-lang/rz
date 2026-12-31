#!/bin/bash
# One boot, many tests: boot Harland with `-- mode=test suite=SUITES` and
# report every test of every suite on its own.
#
# init runs each suite in turn (projects/indium/src/boot_suite.ritz): tier1 is
# its built-in suite, any other name the image's /etc/suites/NAME.suite
# (projects/indium/suites/). Each manifest test runs from cwd / with an
# empty /tmp, stopped at its own timeout. tools/boot_suite.py runs the boots
# and splits the serial log into one verdict, time and log excerpt per test,
# and prints the boot's overhead: kernel entry to the first test, read from
# /sys/boot/entry_ns. A test that kills the guest (a panic, a triple fault,
# a serial log silent for IDLE_SECS) is a CRASH, and the guest boots again
# to resume at the next test; each test that failed runs again alone in a
# fresh boot. boot_suite.py's header has the order, the reset between tests
# and how the reruns are reported.
#
# The suites of one boot share one machine: tools/suite_machine.sh names each
# suite's and the files it needs in the image. Tests that boot alone, and
# why each does, are in tools/boot_suites.md.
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
#                                      A shard dealt no test boots nothing;
#                                      crashes resume and failures rerun
#                                      inside the shard
#        EXPECT_CRASH="SUITE/TEST ..." tests that must kill the guest (the
#                                      crash suite's: crash/panic)
#        KERNEL_WORDS="..."            the kernel's words, before `--`, in
#                                      place of the machine's
#                                      (the crash suite needs panic-on-request)
#        IDLE_SECS=N    seconds of serial silence that are a dead guest
#                       (default 60; TCG: x4). Longer than any test's timeout.
#        FIXTURE="CMD"                 a shared fixture for the boot
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N seconds each boot may take (default 300; TCG: x4),
#                       or more where the shard's tests need it by their
#                       seconds in boot_costs.toml (boot_suite.py
#                       boot_limit_secs)
#        KEEP_WORK=DIR  copy the serial log (boot-suite.log), each test's
#                       excerpt (SUITE.TEST.log), its sound when the machine
#                       records it (sound.SUITE.TEST.wav) and suite-results.tsv, the
#                       rows ci_local.py reports as a step each, into DIR
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#        ACCEL=kvm|tcg  the accelerator (default: the machine's, else KVM
#                       where it works)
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
. "$HARLAND_DIR/tools/os_out.sh"
. "$SCRIPT_DIR/suite_machine.sh"
suite_machine "$SUITES"
suite_machine_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")
IDLE=$(accel_timeout "${IDLE_SECS:-60}")

os_out_build

WORK="$(mktemp -d)"
FIXTURE_PID=""
cleanup() {
    [ -n "$FIXTURE_PID" ] && kill "$FIXTURE_PID" 2>/dev/null
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$WORK"/sound*.wav "$WORK"/*.log "$WORK"/out/* "$KEEP_WORK"/ 2>/dev/null
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

SHARD="${BOOT_SUITE_SHARD:-1/1}"
expect=()
for t in ${EXPECT_FAIL:-}; do expect+=(--expect-fail "$t"); done
for t in ${EXPECT_CRASH:-}; do expect+=(--expect-crash "$t"); done
python3 "$SCRIPT_DIR/boot_suite.py" plan --suites "$SUITES" --shard "$SHARD" "${expect[@]}" \
    --out "$WORK/suites" >"$WORK/plan" || { echo "FAIL: planning shard $SHARD failed"; exit 1; }
{ read -r SUITES; read -r EXPECT_FAIL; read -r EXPECT_CRASH; read -r COST_LIMIT; } <"$WORK/plan"
[ "$COST_LIMIT" -gt "$TIMEOUT" ] && TIMEOUT=$COST_LIMIT
if [ -z "$SUITES" ]; then
    echo "--- shard $SHARD: no test of ${1:-smoke,core} is dealt to it; nothing to boot"
    exit 0
fi

suite_machine_args "$WORK"
suite_image "$SUITES" "$WORK"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --suites-dir "$WORK/suites" "${IMAGE_ARGS[@]}" \
    --output "$WORK/initramfs.pristine.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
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

expect=()
for t in ${EXPECT_FAIL:-}; do expect+=(--expect-fail "$t"); done
for t in ${EXPECT_CRASH:-}; do expect+=(--expect-crash "$t"); done
echo "--- shard $SHARD: suite=$SUITES (machine $MACHINE, $ACCEL, ${TIMEOUT}s a boot, dead after ${IDLE}s of silence)"
python3 "$SCRIPT_DIR/boot_suite.py" run --suites "$SUITES" "${expect[@]}" \
    --kernel-words "${KERNEL_WORDS:-$MACHINE_WORDS}" --cmdline "$ESP/harland/cmdline" \
    --fresh "$WORK/initramfs.pristine.qcow2" "$WORK/initramfs.qcow2" \
    --logs "$WORK" --out "$WORK/out" --idle-secs "$IDLE" --boot-timeout "$TIMEOUT" -- \
    qemu-system-x86_64 -name harland,debug-threads=on -audio none "${ACCEL_ARGS[@]}" "${MACHINE_ARGS[@]}" \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs"
rc=$?

if [ "$rc" -ne 0 ]; then
    echo "----- serial tail of the last boot -----"
    tail -c 3000 "$(ls -t "$WORK"/boot-suite*.log | head -1)" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
exit 0
