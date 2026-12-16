# shellcheck shell=bash
# server_ready.sh: the start-up handshake of a boot test's local server
# (alpine_mirror.py, lx_net_fixture.py). Sourced, not run.

# await_ready PID FD SECONDS: status 0 once server PID's first line on FD
# starts with `ready`. Otherwise the server is reaped, with a SIGTERM if it
# is still running SECONDS after the call, or READY_GRACE seconds (default
# 10) after it closed FD or wrote another line. The status is then its exit
# status (143 for the SIGTERM), or 1 if it exited 0.
await_ready() {
    local pid="$1" fd="$2" seconds="$3" line="" rc waited
    read -r -t "$seconds" line <&"$fd"
    rc=$?
    case "$rc:$line" in
        0:ready*) return 0 ;;
    esac
    if [ "$rc" -le 128 ]; then
        for ((waited = 0; waited < ${READY_GRACE:-10}; waited++)); do
            kill -0 "$pid" 2>/dev/null || break
            sleep 1
        done
    fi
    kill "$pid" 2>/dev/null
    wait "$pid"
    rc=$?
    [ "$rc" -eq 0 ] && rc=1
    return "$rc"
}
