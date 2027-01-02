#!/bin/bash
# Boot the OS image once per suite and type its tests at the guest's shell
# from the host, one result each. tools/session_suite.py has the suites and
# how a test that fails or kills the guest is handled.
#
#   bash projects/harland/tools/session_suite.sh SUITE[/TEST]...
#
#   console     no network: the shell, svcd, ritz1, the toolchain, reboot
#   net         virtio-net on QEMU's user network: DNS, HTTP, git, ssh, rperf
#   net-e1000e  DNS on an e1000e, and a traced program no debugger answers for
#   lan         fakelan, a hermetic LAN with DHCP and DNS
#   lan-e1000e  the same on an e1000e
#   shutdown    a poweroff and a reboot, and the order the services stop in
#   shutdown-busy  a poweroff under a login, a check for updates and a write
#
#   SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#   BOOT_TIMEOUT=N  seconds a boot or one command may take (default 300)
#   KEEP_WORK=DIR   leave each boot's serial log (SUITE.log), each test's
#                   excerpt (SUITE.TEST.log), the servers' logs (SUITE-SERVER.log) and
#                   suite-results.tsv in DIR
#   NIC=virtio|e1000e  the NIC of a suite that has one
#   OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#   ACCEL=kvm|tcg   the accelerator (default: KVM where it works)
#
#   ALLOW_TCG=1     without KVM, run the tests too slow for it as well (ritz1,
#                   toolchain, selfhost), which are SKIPped otherwise
#
# Exit: 0 every test passed; 1 one did not, or a boot or a build failed; 3 a
# required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

for tool in qemu-system-x86_64 qemu-img python3 git openssl ssh ssh-keygen; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
qemu-system-x86_64 -netdev help 2>/dev/null | grep -qx dgram \
    || setup_error "this QEMU has no dgram netdev (QEMU 7.2 or later)"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then vars=(--ovmf-vars "$p"); break; fi
done

. "$SCRIPT_DIR/accel.sh"
accel_setup
export ACCEL
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

python3 "$SCRIPT_DIR/session_suite.py" "$@" \
    --work "$WORK" --out "${KEEP_WORK:-$WORK/out}" --timeout "$TIMEOUT" \
    --kernel "$KERNEL_ELF" --loader "$LOADER_EFI" \
    --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --ovmf "$OVMF_CODE" "${vars[@]}" -- "${ACCEL_ARGS[@]}"
