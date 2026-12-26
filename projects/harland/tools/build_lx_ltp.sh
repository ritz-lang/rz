#!/bin/bash
# Build LTP's syscall programs in the tree build_lx_posix.sh unpacked, for
# lx_ltp.py. Run it in the glibc release lx_posix.py pins (lx_suites.md).
# Usage: build_lx_ltp.sh LTP
set -eu
cd "${1:?the unpacked LTP tree}"
# -march=x86-64: the guest CPU is qemu64, and a newer gcc targets
# x86-64-v3 by default.
CFLAGS="-O2 -march=x86-64" ./configure --prefix=/opt/ltp
make -C lib -j"${JOBS:-4}"
make -C testcases/kernel/syscalls -j"${JOBS:-4}"
