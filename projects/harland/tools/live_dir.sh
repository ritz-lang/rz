# shellcheck shell=bash
# live_dir.sh: a directory in RAM for the files written while a guest runs.
#
# Sourced by a boot script that judges how long something waited. QEMU
# writes `-serial file:` and its own stderr from a vCPU's thread, holding its
# global lock: while a disk holds such a write up, the whole guest stands
# still, and no steal time shows it. ext4 with a busy journal holds a
# 100-byte append for up to half a second.

# live_dir FALLBACK: set LIVE to a new directory on LIVE_RAM (default
# /dev/shm), for the caller's EXIT trap to remove. Where that is no tmpfs or
# can't be written, LIVE is FALLBACK, and a line says so.
# shellcheck disable=SC2034  # LIVE is the caller's
live_dir() {
    local ram="${LIVE_RAM:-/dev/shm}"
    if [ "$(stat -f -c %T "$ram" 2>/dev/null)" = tmpfs ] \
        && LIVE="$(mktemp -d "$ram/rz-live.XXXXXXXX" 2>/dev/null)"; then
        return
    fi
    LIVE="$1"
    echo "live files on disk: no tmpfs at $ram to write; a wait can be the host's disk"
}
