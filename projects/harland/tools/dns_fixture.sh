# dns_fixture.sh: start projects/dns's hermetic DNS fixture for a boot test.
#
# Sourced (bash) by the tools/test_*boot*.sh that resolve against it, after
# accel.sh sets the boot cap. One function:
#
#   fixture_start LOG [ADDRESS]
#
# runs "$FIXTURE" 0 [ADDRESS] in the background, its output in LOG. Port 0
# makes the fixture take a port the kernel picks, free over UDP and TCP, so
# nothing can take it between choosing and binding it; its listening line
# names the port. fixture_start returns 0 once that line is in LOG, with
# FIXTURE_PID set to the fixture and FIXTURE_PORT to its port (slirp keeps
# the port on the guest's 10.0.2.2). It returns 1, saying why and printing
# LOG, when the fixture exits first (with its exit status) or is still silent
# after FIXTURE_START_TIMEOUT seconds, default the boot cap $TIMEOUT: a
# loaded host can be slow to start a process, and a fixture that is merely
# slow should not fail a boot that has that long anyway.

FIXTURE_READY='^fixture: listening on 127\.0\.0\.1:\([0-9][0-9]*\),.*'

fixture_start() {
    local log="$1"
    shift
    local cap="${FIXTURE_START_TIMEOUT:-${TIMEOUT:-300}}"
    FIXTURE_PID=""
    FIXTURE_PORT=""
    "$FIXTURE" 0 "$@" >"$log" 2>&1 &
    local pid=$!
    local deadline=$((SECONDS + cap)) port rc
    while :; do
        port=$(sed -n "s/$FIXTURE_READY/\1/p" "$log" 2>/dev/null | head -n 1)
        if [ -n "$port" ]; then
            FIXTURE_PID=$pid
            FIXTURE_PORT=$port
            return 0
        fi
        if ! kill -0 "$pid" 2>/dev/null; then
            wait "$pid"
            rc=$?
            echo "FAIL: the DNS fixture exited with status $rc before it listened"
            cat "$log" 2>/dev/null
            return 1
        fi
        if [ "$SECONDS" -ge "$deadline" ]; then
            kill "$pid" 2>/dev/null
            wait "$pid" 2>/dev/null
            echo "FAIL: the DNS fixture did not listen within ${cap}s"
            cat "$log" 2>/dev/null
            return 1
        fi
        sleep 0.1
    done
}
