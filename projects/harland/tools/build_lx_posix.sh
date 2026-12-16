#!/bin/bash
# Build Open POSIX from the release tarball, which includes configure.
# Usage: build_lx_posix.sh DEST (a new directory)
set -eu
dest=${1:?provide a fresh build directory}
version=20260930
archive="ltp-full-$version.tar.xz"
sha=b9837481134fa6eabce91c2fba57d96695f81360468f83e11e6982584ad4d29d
mkdir "$dest"
cd "$dest"
curl -fLSs "https://github.com/linux-test-project/ltp/releases/download/$version/$archive" -o "$archive"
printf '%s  %s\n' "$sha" "$archive" | sha256sum -c -
tar -xf "$archive" --strip-components=1
cd testcases/open_posix_testsuite
# This stress case stores the clock ID but its child record lacks the field.
# Restore the declaration without changing the scenario or its assertions.
sed -i '/^static struct childdata {$/a\    clockid_t cid;' stress/threads/pthread_cond_wait/stress1.c
# -march=x86-64: the guest CPU is qemu64, and a newer gcc targets
# x86-64-v3 by default.
CC=gcc CFLAGS="-Os -march=x86-64" LDFLAGS=-s ./configure
make -j"${JOBS:-4}" all
# The recursive rules visit only immediate children with a Makefile.
# The generator also emits leaves beneath parents without one.
for dir in conformance/definitions/sys/* stress/threads/*; do
    if [ -f "$dir/Makefile" ]; then
        make -C "$dir" -j"${JOBS:-4}" all LDLIBS="-lcommon -pthread -lrt -lm"
    fi
done
