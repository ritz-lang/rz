#!/bin/sh
# Static musl hello: one unknown syscall, a write, then exit.
# musl-gcc -static -no-pie -O2 -s -o hello-musl hello.c
#
# busybox-musl is BusyBox 1.36.1, statically linked with musl-gcc and
# -no-pie (the loader refuses a dynamic interpreter and a zero load
# address). The config is allnoconfig plus STATIC, STATIC_LIBGCC, ASH,
# SH_IS_ASH, ASH_OPTIMIZE_FOR_SIZE, ASH_INTERNAL_GLOB, ASH_ECHO,
# FEATURE_SH_NOFORK, ECHO, LS, CAT, WC and UNAME. ASH_JOB_CONTROL and
# FEATURE_SH_STANDALONE stay off: the shell must not fork and must not
# re-exec /proc/self/exe. `make -j8 CC='musl-gcc' HOSTCC='gcc'`.
#
# iperf3-musl is iperf 3.17.1 (iperf-3.17.1.tar.gz from downloads.es.net,
# sha256 84404ca8431b595e86c473d8f23d8bb102810001f15feaf610effd3b318788aa)
# built in alpine:3.20 with gcc, musl-dev, make and linux-headers:
#   ./configure --enable-static --disable-shared --without-openssl --without-sctp \
#       CFLAGS='-O2 -no-pie -fno-pie' LDFLAGS='-static -no-pie --static'
#   make -C src iperf3 LDFLAGS='-all-static -no-pie' && strip src/iperf3
#
# captest uses no libc: plain gcc builds it with the command below.
set -eu
cd "$(dirname "$0")"
musl-gcc -static -no-pie -O2 -s -o hello-musl hello.c
gcc -static -nostdlib -no-pie -fno-pic -fno-stack-protector -fno-asynchronous-unwind-tables \
    -march=x86-64 -fno-builtin -ffreestanding -O2 -s -Wall -Wextra -o captest captest.c
# c6test needs no libc: its calls are raw syscalls. -march=x86-64: the
# guest CPU has no AVX, and a newer gcc targets it by default.
gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 -fno-stack-protector -ffreestanding -o c6test c6test.c
# forkstorm is raw syscalls too: harland's test_lx_l9_boot.sh runs it.
gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 -fno-stack-protector -ffreestanding -Wall -Wextra -s \
    -o forkstorm forkstorm.c
musl-gcc -Wall -Wextra -Werror -static -no-pie -O2 -s -pthread -o l4test l4test.c
# smptest needs linux-headers too (linux/futex.h): harland's
# test_lx_smp_boot.sh runs it.
musl-gcc -Wall -Wextra -Werror -static -no-pie -O2 -s -pthread -o smptest smptest.c
# nettest is raw syscalls too: harland's test_lx_linux_boot.sh runs it.
gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 -fno-stack-protector -ffreestanding -Wall -Wextra -s \
    -o nettest nettest.c
