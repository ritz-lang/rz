#!/usr/bin/env bash
# prism_qemu.sh: run `make prism`'s QEMU under KVM where QEMU starts under
# it, else TCG, as harland's boot tests do (../harland/tools/accel.sh).
#
#   prism_qemu.sh TCG_CPU QEMU [ARG...]
#
# accel_setup chooses, and prints `boot: KVM` or `boot: TCG (<why>)`; an
# ACCEL=kvm|tcg in the environment wins over its probe. Its `-accel ...
# -cpu ...` follows the given arguments, so the line names no CPU of its own.
set -euo pipefail
. "$(dirname "$0")/../../harland/tools/accel.sh"
tcg_cpu=$1
shift
accel_setup "$tcg_cpu"
exec "$@" "${ACCEL_ARGS[@]}"
