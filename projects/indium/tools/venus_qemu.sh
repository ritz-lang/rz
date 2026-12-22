# venus_qemu.sh: the QEMU a Venus machine runs on, and its accelerator.
#
# Sourced (bash) by test_prism_boot.sh for its Venus stages, after harland's
# tools/accel.sh has chosen ACCEL and ACCEL_ARGS. Call
#
#   venus_qemu_setup    sets VENUS_QEMU and VENUS_ACCEL_ARGS, or prints why
#                       it can't and returns 1
#
# VENUS_QEMU is the binary: the environment's VENUS_QEMU, else the build of
# venus_qemu/build.sh. VENUS_ACCEL_ARGS is ACCEL_ARGS with, under KVM, the
# accelerator `kvm,honor-guest-pat=on`, so the guest's PAT decides a page's
# memory type and a WC or UC map of a Venus blob is not WB, which NVIDIA's
# unsnooped host-visible memory reads back stale (venus_qemu/build.sh says
# why only QEMU can ask). KVM refuses it on a CPU without self-snoop; setup
# probes that the QEMU starts with it.

VENUS_HONOURED_KVM="kvm,honor-guest-pat=on"

venus_qemu_setup() {
    local build probe word
    build="$(dirname "${BASH_SOURCE[0]}")/venus_qemu/build.sh"
    if [ -z "${VENUS_QEMU:-}" ]; then
        VENUS_QEMU="$(bash "$build" --path)" || {
            echo "a Venus machine needs the QEMU of $build: run it (or set VENUS_QEMU)" >&2
            return 1
        }
    fi
    [ -x "$VENUS_QEMU" ] || { echo "VENUS_QEMU is not an executable: $VENUS_QEMU" >&2; return 1; }
    VENUS_ACCEL_ARGS=("${ACCEL_ARGS[@]}")
    [ "$ACCEL" = kvm ] || return 0
    VENUS_ACCEL_ARGS=()
    for word in "${ACCEL_ARGS[@]}"; do
        [ "$word" = kvm ] && word="$VENUS_HONOURED_KVM"
        VENUS_ACCEL_ARGS+=("$word")
    done
    probe="$(printf 'quit\n' | timeout 60 "$VENUS_QEMU" -accel "$VENUS_HONOURED_KVM" -machine none \
        -display none -nodefaults -monitor stdio 2>&1 >/dev/null)" || {
        echo "$VENUS_QEMU can't run a guest under KVM with its PAT honoured: $(printf '%s' "$probe" | tr '\n' ' ' | cut -c1-200)" >&2
        return 1
    }
}
