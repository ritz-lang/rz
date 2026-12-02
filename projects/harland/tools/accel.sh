#!/bin/sh
# detect_accel: choose the QEMU accelerator a boot test runs under.
#
# A readable, writable /dev/kvm is not proof KVM works: WSL2 can expose the
# node with no kernel module behind it.  QEMU then connects its serial port
# and exits with "Could not access KVM kernel module: No such device", which
# a test that reads only the guest's console reports as a dead guest.  Probe
# QEMU itself, as test_selfhost_boot.sh does, and fall back to TCG; an
# explicit ACCEL in the environment still wins at every call site.
detect_accel() {
    if ( exec 3<>/dev/kvm ) 2>/dev/null \
        && printf 'quit\n' | timeout 60 qemu-system-x86_64 -accel kvm -machine none \
            -display none -nodefaults -monitor stdio >/dev/null 2>&1; then
        ACCEL=kvm
    else
        ACCEL=tcg
    fi
}
