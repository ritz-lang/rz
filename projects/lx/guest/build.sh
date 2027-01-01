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
# busybox-job is the same release (busybox-1.36.1.tar.bz2, sha256
# b8cc24c9574d809e7279c3be349795c5d5ceb6fdf19ca709f80cde50e47de314), built in
# alpine:3.20 with gcc, musl-dev, make and linux-headers: allnoconfig plus
# STATIC, LFS, ASH, SH_IS_ASH, ASH_OPTIMIZE_FOR_SIZE, ASH_INTERNAL_GLOB,
# ASH_ECHO, ASH_PRINTF, ASH_TEST, ASH_JOB_CONTROL, FEATURE_SH_STANDALONE,
# FEATURE_PREFER_APPLETS, CAT, CUT, ECHO, ENV, FALSE, GREP, HEAD, KILL, LN,
# LS, MKDIR, PRINTF, SETSID, SLEEP, TEST, TOUCH, TRUE, UNAME and WC.
#   make CFLAGS_busybox='-static -no-pie' EXTRA_CFLAGS=-fno-pie LDFLAGS=-no-pie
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
musl-gcc -static -no-pie -march=x86-64 -O2 -s -o hello-musl hello.c
gcc -static -nostdlib -no-pie -fno-pic -fno-stack-protector -fno-asynchronous-unwind-tables \
    -march=x86-64 -fno-builtin -ffreestanding -O2 -s -Wall -Wextra -o captest captest.c
# c6test needs no libc: its calls are raw syscalls. -march=x86-64, here and above: the
# guest CPU has no AVX, and a newer gcc targets it by default.
# musl-gcc links musl-dev's libc.a: use Ubuntu's amd64 package, not the amd64v3 one.
gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 -fno-stack-protector -ffreestanding -o c6test c6test.c
# forkstorm is raw syscalls too: harland's test_lx_l9_boot.sh runs it.
gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 -fno-stack-protector -ffreestanding -Wall -Wextra -s \
    -o forkstorm forkstorm.c
musl-gcc -Wall -Wextra -Werror -static -no-pie -march=x86-64 -O2 -s -pthread -o l4test l4test.c
# smptest needs linux-headers too (linux/futex.h): suite lx's
# smp runs it.
musl-gcc -Wall -Wextra -Werror -static -no-pie -march=x86-64 -O2 -s -pthread -o smptest smptest.c
# ptracetest is raw syscalls too: suite lx's ptrace runs it.
gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 -fno-stack-protector -ffreestanding -Wall -Wextra -s \
    -o ptracetest ptracetest.c
# gdbtest is raw syscalls too: suite lx's debug runs it.
gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 -fno-stack-protector -ffreestanding -Wall -Wextra -s \
    -o gdbtest gdbtest.c
# avxtest is raw syscalls too: suite lx's avx runs it.
gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 -fno-stack-protector -ffreestanding -Wall -Wextra -s \
    -o avxtest avxtest.c
# nettest is raw syscalls too: harland's test_lx_linux_boot.sh runs it.
gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 -fno-stack-protector -ffreestanding -Wall -Wextra -s \
    -o nettest nettest.c
# speedtest is run by harland's lx_speed.sh, in the guest and on the host.
musl-gcc -Wall -Wextra -Werror -static -no-pie -march=x86-64 -O2 -s -o speedtest speedtest.c
# sysloop is raw syscalls too: it times lxk's syscall path.
gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 -fno-stack-protector -ffreestanding -Wall -Wextra -s \
    -o sysloop sysloop.c
