# qemu_epoll.sh: every qemu-system-x86_64 a boot test starts runs its main
# loop on epoll, not io_uring.
#
# Sourced (bash) by tools/accel.sh, and so by every boot script, and by the
# boot scripts that choose their accelerator themselves. It puts
# tools/qemu_epoll/ first on PATH. That directory's qemu-system-x86_64
# refuses io_uring_setup and execs the real QEMU; the shim's docstring says
# why (QEMU 10.2 loses block completions on io_uring, which OVMF under KVM
# sees as a missing boot disk). Nothing changes where no qemu-system-x86_64
# is on PATH, so a script's "qemu-system-x86_64 not found" check still holds.
#
# tools/test_qemu_epoll.py (projects/ritz) holds every QEMU launcher to it.

qemu_epoll_dir="${BASH_SOURCE[0]%/*}"
[ "$qemu_epoll_dir" = "${BASH_SOURCE[0]}" ] && qemu_epoll_dir=.
qemu_epoll_dir="$(cd "$qemu_epoll_dir" && pwd)/qemu_epoll"
case ":$PATH:" in
    *":$qemu_epoll_dir:"*) ;;
    *) command -v qemu-system-x86_64 >/dev/null 2>&1 && PATH="$qemu_epoll_dir:$PATH" ;;
esac
unset qemu_epoll_dir
