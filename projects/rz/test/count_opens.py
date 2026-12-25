"""Run a command and count how often it opens one file.

    python3 count_opens.py FILE -- CMD [ARG...]

Prints the count and exits with the command's status. Every process the
command starts counts, since the kernel reports the opens (inotify).
"""

from __future__ import annotations

import ctypes
import os
import struct
import subprocess
import sys

# The kernel merges an event into an equal one queued just before it. A close
# between two opens keeps them apart, so opens are counted right as long as
# the command's processes don't hold the file open at the same time.
IN_OPEN = 0x20
IN_CLOSE = 0x18
IN_Q_OVERFLOW = 0x4000
EVENT = struct.Struct("iIII")
BUF = 1 << 16


def watch(path: str) -> int:
    """An inotify descriptor that reports each open of `path`."""
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_NONBLOCK)
    if fd < 0 or libc.inotify_add_watch(fd, os.fsencode(path), IN_OPEN | IN_CLOSE) < 0:
        raise OSError(ctypes.get_errno(), "inotify", path)
    return fd


def drain(fd: int) -> int:
    """How many opens are queued on `fd`."""
    opens = 0
    while True:
        try:
            data = os.read(fd, BUF)
        except BlockingIOError:
            return opens
        at = 0
        while at < len(data):
            _, mask, _, name_len = EVENT.unpack_from(data, at)
            if mask & IN_Q_OVERFLOW:
                raise SystemExit("count_opens: the inotify queue overflowed")
            opens += bool(mask & IN_OPEN)
            at += EVENT.size + name_len


def main() -> int:
    if len(sys.argv) < 4 or sys.argv[2] != "--":
        raise SystemExit(__doc__)
    fd = watch(sys.argv[1])
    child = subprocess.Popen(sys.argv[3:], stdout=sys.stderr)
    opens = 0
    while child.poll() is None:
        opens += drain(fd)
        try:
            child.wait(0.05)
        except subprocess.TimeoutExpired:
            pass
    print(opens + drain(fd))
    return child.returncode


if __name__ == "__main__":
    sys.exit(main())
