#!/bin/sh
# One phase of the LTP benchmark: build the pinned LTP release in WORK and
# run kirk's syscalls suite there. The same script runs under `linux` on
# Indium and in an Alpine container on Linux (harland/tools/lx_ltp_bench.py),
# so the two runs differ only in the system beneath them.
# Usage: ltpbench.sh PHASE WORK JOBS [PATTERN]
# PATTERN, kirk's --run-pattern, runs only the programs it matches.
# The last line is `ltpbench: PHASE ok` or `ltpbench: PHASE failed STATUS`,
# and the exit status is the phase's.
set -eu

PHASES="setup configure make-j1 clean make-jN install run"
VERSION=20260930
SHA256=b9837481134fa6eabce91c2fba57d96695f81360468f83e11e6982584ad4d29d
ARCHIVE=ltp-full-$VERSION.tar.xz
URL=https://github.com/linux-test-project/ltp/releases/download/$VERSION/$ARCHIVE
# LTP's own Alpine CI set (ci/alpine.sh) without the clang, git and jq it
# does not need here and the SELinux libraries its tests skip without; python3
# runs kirk and xz unpacks the release.
PACKAGES="acl-dev autoconf automake curl e2fsprogs-extra gcc keyutils-dev
libaio-dev libcap-dev libtirpc-dev linux-headers make musl-dev numactl-dev
openssl-dev pkgconfig python3 xz"
# The tests ci/alpine.sh removes: they do not build against musl.
UNSUPPORTED="testcases/kernel/syscalls/fmtmsg/fmtmsg01.c
testcases/kernel/syscalls/timer_create/timer_create01.c
testcases/kernel/syscalls/timer_create/timer_create03.c"

usage() {
    echo "usage: ltpbench.sh PHASE WORK JOBS [PATTERN] (PHASE: $PHASES)" >&2
    exit 2
}

[ $# -eq 3 ] || [ $# -eq 4 ] || usage
PHASE=$1
WORK=$2
JOBS=$3
PATTERN=${4:-}
# kirk stops a suite after an hour unless told otherwise; the whole set
# takes longer than that in a guest.
SUITE_TIMEOUT=12h
case " $PHASES " in *" $PHASE "*) ;; *) usage ;; esac
case $WORK in /*) ;; *) usage ;; esac
case $JOBS in '' | *[!0-9]* | 0*) usage ;; esac
SRC=$WORK/src
PREFIX=$WORK/opt/ltp

setup() {
    # shellcheck disable=SC2086 # one word per package
    apk add --no-progress $PACKAGES
    cd "$WORK"
    if [ ! -f "$ARCHIVE" ]; then
        curl -fLSs -o "$ARCHIVE.part" "$URL"
        mv "$ARCHIVE.part" "$ARCHIVE"
    fi
    if ! printf '%s  %s\n' "$SHA256" "$ARCHIVE" | sha256sum -c -; then
        rm -f "$ARCHIVE"
        echo "ltpbench: $ARCHIVE is not the pinned release; removed it" >&2
        return 1
    fi
    rm -rf "$SRC" "$SRC.new"
    mkdir "$SRC.new"
    xz -dc "$ARCHIVE" | tar -x -C "$SRC.new"
    mv "$SRC.new/ltp-full-$VERSION" "$SRC"
    rmdir "$SRC.new"
    for file in $UNSUPPORTED; do
        rm "$SRC/$file"
    done
    mkdir -p "$WORK/tmp"
    chmod 1777 "$WORK/tmp"
}

configure() {
    cd "$SRC"
    CFLAGS="-O2 -march=x86-64" ./configure --prefix="$PREFIX"
}

run() {
    # kirk refuses to overwrite a report, and exits nonzero when any test
    # fails: the phase is done when the report is written.
    rm -f "$WORK/results.json"
    set -- --run-suite syscalls --suite-timeout "$SUITE_TIMEOUT" --json-report "$WORK/results.json"
    if [ -n "$PATTERN" ]; then
        set -- "$@" --run-pattern "$PATTERN"
    fi
    LTPROOT=$PREFIX TMPDIR=$WORK/tmp "$PREFIX/kirk" "$@" || true
    [ -f "$WORK/results.json" ]
}

phase() {
    case $PHASE in
        setup) setup ;;
        configure) configure ;;
        make-j1) cd "$SRC" && make -j1 ;;
        clean) cd "$SRC" && make clean ;;
        make-jN) cd "$SRC" && make -j"$JOBS" ;;
        install) cd "$SRC" && make -j"$JOBS" install ;;
        run) run ;;
    esac
}

# The subshell keeps -e for the phase, so its first failing command ends it,
# and lets the status reach the last line.
set +e
(
    set -e
    phase
)
status=$?
set -e
if [ "$status" -eq 0 ]; then
    echo "ltpbench: $PHASE ok"
else
    echo "ltpbench: $PHASE failed $status"
fi
exit "$status"
