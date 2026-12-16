#!/usr/bin/env bash
# qemu_accel.sh: the accelerator and CPU words of the machines a person
# boots (`make shell`, `make run`, print-shell-qemu), one per line.
#
#   qemu_accel.sh TCG_CPU
#
# harland's tools/accel.sh chooses: KVM with `-cpu host` where QEMU starts
# under it, else TCG on TCG_CPU; an ACCEL=kvm|tcg in the environment wins
# over its probe. Either CPU offers lx a guest backend, VMX or SVM. The
# `boot: KVM` or `boot: TCG (<why>)` line goes to stderr, so stdout is the
# argv alone.
set -euo pipefail
. "$(dirname "$0")/../../harland/tools/accel.sh"
# A caller that needs KVM says so itself, from the words.
REQUIRE_KVM=0 accel_setup "$1" >&2
printf '%s\n' "${ACCEL_ARGS[@]}"
