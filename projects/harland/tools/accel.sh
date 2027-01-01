# accel.sh: the QEMU accelerator a harland boot test runs under.
#
# Sourced (bash) by every tools/test_*boot*.sh. A boot script calls exactly
# one of:
#
#   accel_setup [TCG_CPU]   KVM where QEMU can start under it, else TCG
#   accel_tcg REASON        TCG on purpose, REASON saying why
#   accel_vmx               KVM on a host CPU with VMX, for a guest of
#                           harland's VMX backend; else SKIP and exit 0
#   accel_svm               KVM on a host CPU with SVM, for a guest of
#                           harland's SVM backend; else SKIP and exit 0
#   accel_lx BACKEND [FLAGS]
#                           what a boot whose guest runs in a VM of harland's
#                           needs for BACKEND, which it takes from LX_BACKEND:
#                             svm      the SVM backend under TCG, on
#                                      HARLAND_SVM_CPU with FLAGS (+rdrand)
#                             svm-kvm  accel_svm
#                             vmx      accel_vmx
#
# Each sets ACCEL (kvm|tcg) and ACCEL_ARGS (the QEMU arguments: `-accel kvm
# -cpu host`, or `-accel tcg -cpu TCG_CPU`, default Haswell-v1) and prints
# the mode up front as `boot: KVM` or `boot: TCG (<why>)`. An explicit ACCEL
# in the environment wins over the probe; REQUIRE_KVM=1 turns a TCG
# accel_setup into `SKIP: KVM unavailable (REQUIRE_KVM=1)` and exit 0.
# accel_timeout scales a boot cap for the chosen mode. Sourcing it also
# sources qemu_epoll.sh: QEMU's main loop runs on epoll, not io_uring.
#
# HARLAND_SVM_CPU is the TCG CPU of a boot whose guest runs under SVM: TCG
# has no host CPU with SVM to lend, so it is qemu64 with svm and npt, plus
# every feature of the x86-64-v2 baseline harland binaries compile for
# (build_pipeline.HARLAND_MARCH). TCG raises #UD on an instruction whose
# CPUID bit the vCPU lacks, so a CPU short of the baseline stops the guest
# at its first SSE4.1 instruction. accel_lx passes it.
#
# tools/test_harland_accel_probe.py (projects/ritz/tools) holds every boot
# script to this.

. "$(dirname "${BASH_SOURCE[0]}")/qemu_epoll.sh"

HARLAND_SVM_CPU="qemu64,+svm,+npt,+cx16,+lahf-lm,+popcnt,+pni,+ssse3,+sse4.1,+sse4.2"

# detect_accel: ACCEL=kvm if QEMU really starts under KVM, else ACCEL=tcg
# and ACCEL_WHY saying what stopped it.
#
# [ -r ]/[ -w ] on /dev/kvm prove nothing: as root in a user namespace they
# pass on a node owned by an unmapped nobody:nogroup that open() refuses, and
# WSL2 can expose the node with no kernel module behind it, where QEMU
# connects its serial port and exits with "Could not access KVM kernel
# module", which a test reading only the guest's console takes for a dead
# guest.  So open the device read-write, then have QEMU itself start its KVM
# accelerator.  KVM_DEV stands in for /dev/kvm in tests.
detect_accel() {
    local dev="${KVM_DEV:-/dev/kvm}" probe
    ACCEL=tcg
    if [ ! -e "$dev" ]; then
        ACCEL_WHY="$dev is absent"
    elif ! ( exec 3<>"$dev" ) 2>/dev/null; then
        ACCEL_WHY="$dev can't be opened read-write"
    elif ! probe=$(printf 'quit\n' | timeout 60 qemu-system-x86_64 -accel kvm -machine none \
            -display none -nodefaults -monitor stdio 2>&1 >/dev/null); then
        ACCEL_WHY="QEMU's KVM accelerator failed to start ($(printf '%s' "$probe" | tr '\n' ' ' | cut -c1-200))"
    else
        ACCEL=kvm
        ACCEL_WHY=""
    fi
}

# accel_setup [TCG_CPU]: KVM where it works, else TCG on TCG_CPU.
accel_setup() {
    local why
    if [ -n "${ACCEL:-}" ]; then
        why="ACCEL=$ACCEL"
    else
        detect_accel
        why="$ACCEL_WHY"
    fi
    if [ "$ACCEL" = kvm ]; then
        ACCEL_ARGS=(-accel kvm -cpu host)
        echo "boot: KVM"
        return
    fi
    if [ "${REQUIRE_KVM:-0}" = 1 ]; then
        echo "SKIP: KVM unavailable (REQUIRE_KVM=1)"
        exit 0
    fi
    ACCEL=tcg
    ACCEL_ARGS=(-accel tcg -cpu "${1:-Haswell-v1}")
    echo "boot: TCG ($why)"
}

# accel_tcg REASON [TCG_CPU]: TCG whatever the host offers, because the
# test needs something KVM does not give it.
accel_tcg() {
    ACCEL=tcg
    ACCEL_ARGS=(-accel tcg -cpu "${2:-Haswell-v1}")
    echo "boot: TCG ($1)"
}

# accel_vmx: KVM with the host CPU, so harland finds VMX and runs its
# guests on its VMX backend. TCG implements no VMX.
accel_vmx() {
    accel_nested "the vmx backend" vmx
}

# accel_svm: KVM with the host CPU, so harland finds SVM and runs its guests
# on its SVM backend, on the hardware instead of TCG's model of it.
accel_svm() {
    accel_nested "the svm backend on KVM" svm
}

# accel_nested WHO FLAG: KVM on a host CPU with FLAG in its cpuinfo flags
# (CPUINFO stands in for /proc/cpuinfo in tests), or WHO's boot is skipped.
accel_nested() {
    if [ -z "${ACCEL:-}" ]; then
        detect_accel
    fi
    if [ "$ACCEL" != kvm ]; then
        echo "SKIP: $1 needs KVM (${ACCEL_WHY:-ACCEL=$ACCEL})"
        exit 0
    fi
    if ! grep -qw "$2" "${CPUINFO:-/proc/cpuinfo}"; then
        echo "SKIP: $1 needs a host CPU with ${2^^}"
        exit 0
    fi
    accel_setup
}

# accel_lx BACKEND [FLAGS]: the accelerator of a guest on harland's BACKEND.
accel_lx() {
    case "$1" in
        svm) accel_tcg "the svm backend is emulated; svm-kvm runs it on a host CPU with SVM" \
                 "$HARLAND_SVM_CPU${2:+,$2}" ;;
        svm-kvm) accel_svm ;;
        vmx) accel_vmx ;;
        *) echo "FAIL: the lx backend is svm, svm-kvm or vmx, not '$1'" >&2; exit 1 ;;
    esac
}

# accel_timeout SECONDS: the boot cap for the chosen ACCEL.  A gate sizes
# BOOT_TIMEOUT for KVM; TCG runs the same boot several times slower, so it
# gets four times the cap.
accel_timeout() {
    if [ "${ACCEL:-}" = tcg ]; then
        echo $(($1 * 4))
    else
        echo "$1"
    fi
}
