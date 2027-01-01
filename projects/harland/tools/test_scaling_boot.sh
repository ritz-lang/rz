#!/bin/bash
# The scaling ratchet (docs/SMP_SCALE.md section 4.9): the guest builds ritz1
# with `rz build -j 16`, the same work at every CPU count, once each on 16,
# 8, 4, 2 and 1 CPUs, and the boots' counters are held to the limits stored
# in tools/scaling_ratchet.toml:
#
#   - forwards per system call, CPU 0's share of all busy time and the
#     longest non-preemptible stretch, on 16 CPUs;
#   - the speedup over the 1-CPU build at each CPU count.
#
# Each boot is tools/test_selfbuild_boot.sh with REFERENCE=0, so a build that
# fails, a panic, a fault or stretches over their budget on a quiet host fail
# here too. tools/scaling_ratchet.py judges.
# When a figure misses its limit, or the host took too much CPU time to tell,
# the boots behind it run again, up to ROUNDS times in all, and the best of
# each is judged: a busy host only adds to a time. When it was only the host,
# no round starts after RETELL_S seconds: a host that busy stays busy.
#
# The guest's disks are files in RAM (/dev/shm): on a disk other work keeps
# busy, a build waits for its writes, and no counter in the guest says so.
#
# What the host kept it from judging is on the last lines, `scaling
# INCONCLUSIVE:`, with the reason. The figures need KVM and a host CPU for
# each of the guest's: without KVM it is a SKIP, and with fewer CPUs nothing
# boots and that line says so. The speedups also need 16 equal full cores: on
# a host with slower cores or threads among its 16, they are printed and not
# judged, and the other figures are.
#
# Usage: tools/test_scaling_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds each boot may take (default 600)
#        ROUNDS=N        how often a boot may run (default 3)
#        KEEP_WORK=DIR   keep each boot's output (smp<CPUs>-<round>.txt) and
#                        serial log, and the host's lscpu.txt, there
#
# Exit: 0 pass, inconclusive or the skip; 1 a figure past its limit, a boot or
# a build failed; 3 a required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EXIT_SETUP=3
EXIT_INCONCLUSIVE=4
CPUS=16
COUNTS=("$CPUS" 8 4 2 1)
ROUNDS="${ROUNDS:-3}"
RETELL_S=600
RAM_DIR=/dev/shm
export REQUIRE_KVM=1

# shellcheck source=SCRIPTDIR/accel.sh
. "$SCRIPT_DIR/accel.sh"
accel_setup
export ACCEL

if [ "$(nproc)" -lt "$CPUS" ]; then
    echo "PASS: nothing booted"
    echo "scaling INCONCLUSIVE: this host has $(nproc) CPUs, fewer than the guest's $CPUS"
    exit 0
fi

[ -w "$RAM_DIR" ] || { echo "SETUP ERROR: $RAM_DIR is not writable" >&2; exit "$EXIT_SETUP"; }
WORK="$(mktemp -d -p "$RAM_DIR")" || { echo "SETUP ERROR: mktemp -d failed" >&2; exit "$EXIT_SETUP"; }
trap 'rm -rf "$WORK"' EXIT
KEEP="${KEEP_WORK:-$WORK/keep}"
mkdir -p "$KEEP"
HOST="$KEEP/lscpu.txt"
LC_ALL=C lscpu -e=CPU,CORE,MAXMHZ > "$HOST" || { echo "SETUP ERROR: lscpu failed" >&2; exit "$EXIT_SETUP"; }

LOGS=()
# boot CPUS ROUND: one build on CPUS CPUs, its output added to LOGS.
boot() {
    local out="$KEEP/smp$1-$2.txt" rc
    echo "--- $1 CPUs, round $2; host load $(cut -d' ' -f1-3 /proc/loadavg)"
    # -j 16 holds 737 MiB at its peak on 16 CPUs.
    TMPDIR="$WORK" SMP="$1" JOBS="$CPUS" REFERENCE=0 LOAD="" GUEST_MEM=4G PEAK_BUDGET_MIB=1536 \
        KEEP_WORK="$WORK/boot" bash "$SCRIPT_DIR/test_selfbuild_boot.sh" ritz1 > "$out" 2>&1
    rc=$?
    [ -f "$WORK/boot/selfbuild.log" ] && mv "$WORK/boot/selfbuild.log" "$KEEP/smp$1-$2.log"
    if [ "$rc" -ne 0 ]; then
        tail -n 60 "$out"
        # The reasons come before the serial tail, which can fill those lines.
        grep -aE "^(FAIL|SETUP ERROR)" "$out"
        echo "FAIL: the $1-CPU boot exited $rc"
        [ "$rc" -eq "$EXIT_SETUP" ] && exit "$EXIT_SETUP"
        exit 1
    fi
    export SKIP_BUILD=1
    LOGS+=("$out")
}

VERDICT="$KEEP/scaling.verdict"
for round in $(seq 1 "$ROUNDS"); do
    for n in "${COUNTS[@]}"; do
        boot "$n" "$round"
    done
    python3 "$SCRIPT_DIR/scaling_ratchet.py" --host "$HOST" "${LOGS[@]}" > "$VERDICT"
    rc=$?
    read -r -a COUNTS <<< "$(sed -n 's/^boots to repeat: //p' "$VERDICT")"
    [ "${#COUNTS[@]}" -gt 0 ] || break
    if [ "$rc" -eq "$EXIT_INCONCLUSIVE" ] && [ "$SECONDS" -gt "$RETELL_S" ]; then
        break
    fi
done
grep -v "^boots to repeat: \|^scaling INCONCLUSIVE: " "$VERDICT"
case "$rc" in
    0) echo "PASS: the build scales as recorded" ;;
    "$EXIT_INCONCLUSIVE")
        echo "PASS: no figure this host could judge is past its limit"
        grep "^scaling INCONCLUSIVE: " "$VERDICT" ;;
    *) grep "^scaling INCONCLUSIVE: " "$VERDICT"; exit 1 ;;
esac
exit 0
