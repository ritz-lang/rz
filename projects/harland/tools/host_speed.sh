# shellcheck shell=bash
# host_speed.sh — the host's speed reading for the live-swap blackout judge.
#
# Sourced by the boot scripts that run blackout_judge.py. The host times
# ritzlib.speed's workload with rperf's cpuperf, the same workload svcd
# times inside the guest; host_speed.py gives the floor: the median of the
# host's CPUs, or the quietest its per-machine cache agrees on.
#
# Needs PROJECTS_DIR, ROOT_DIR and SCRIPT_DIR. Defines:
#   HOST_CPUPERF       rperf's cpuperf
#   host_speed_build   build cpuperf (unless SKIP_BUILD=1 and it is built);
#                      exit 1 when it does not build
#   HOST_TICKS         set by host_speed_read: the host's floor, in ticks
#   HOST_NOTE          set by host_speed_read: where the floor came from
#   host_speed_read    take the reading (each CPU's goes to stderr) and
#                      print the note; exit 1 when it fails

HOST_CPUPERF="$PROJECTS_DIR/rperf/build/debug/cpuperf"

host_speed_build() {
    if [ "${SKIP_BUILD:-0}" != "1" ] || [ ! -x "$HOST_CPUPERF" ]; then
        ( cd "$ROOT_DIR" && ./rz build rperf --bin cpuperf ) >/dev/null \
            || { echo "FAIL: rperf's cpuperf did not build"; exit 1; }
    fi
}

# shellcheck disable=SC2034  # read by the sourcing script
host_speed_read() {
    local said
    said=$(python3 "$SCRIPT_DIR/host_speed.py" "$HOST_CPUPERF") \
        || { echo "FAIL: the host's speed reading failed"; exit 1; }
    HOST_TICKS=${said%%$'\t'*}
    HOST_NOTE=${said#*$'\t'}
    echo "$HOST_NOTE"
}
