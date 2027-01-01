# guest_fit.sh: whether the cgroup a boot test runs in has room for its guest.
#
# Sourced (bash) by test_tier1_boot.sh, whose pager_test fills the guest's
# RAM. Past memory.high the host stalls the vCPU threads on each page the
# guest touches first, and the guest's tests run out of time as if its kernel
# hung; past memory.max it kills QEMU. Neither says so in the guest's log.
#
# Functions:
#   mem_mib SIZE    QEMU's -m SIZE in MiB
#   guest_fit SIZE  fails, saying what there is room for, when a guest of SIZE
#                   and QEMU itself exceed a memory limit of this cgroup or of
#                   one above it. What else runs in the cgroup is not counted.
#
# CGROUP_ROOT and CGROUP_SELF stand in for /sys/fs/cgroup and
# /proc/self/cgroup in tests (projects/ritz/tools/test_guest_fit.py).

# QEMU's own memory, the firmware's and the host's page tables for the guest.
QEMU_OWN_MIB=256

# mem_mib SIZE: QEMU's -m SIZE (e.g. 512M, 6G, 6144) in MiB.
mem_mib() {
    case "$1" in
        *[gG]) echo $(( ${1%[gG]} * 1024 )) ;;
        *[mM]) echo "${1%[mM]}" ;;
        *) echo "$1" ;;
    esac
}

guest_fit() {
    local root="${CGROUP_ROOT:-/sys/fs/cgroup}" at file limit need
    need=$(( $(mem_mib "$1") + QEMU_OWN_MIB ))
    at="$(sed -n 's/^0:://p' "${CGROUP_SELF:-/proc/self/cgroup}" 2>/dev/null)"
    while [ -n "$at" ] && [ "$at" != / ]; do
        for file in memory.high memory.max; do
            limit="$(cat "$root$at/$file" 2>/dev/null)" || continue
            [ "$limit" = max ] && continue
            limit=$(( limit / 1048576 ))
            if [ "$limit" -lt "$need" ]; then
                echo "$file of $at is $limit MiB, and it needs $need MiB with QEMU's own"
                return 1
            fi
        done
        at="$(dirname "$at")"
    done
}
