#!/usr/bin/env bash
# hda_qemu.sh: the HD Audio devices every QEMU machine that plays Harland's
# output carries: `make shell` and `make prism` (projects/indium/Makefile),
# the gate's boots of those machines (devbox_smoke.sh, test_prism_boot.sh)
# and the HDA boot test (tools/test_hda_boot.sh).
#
#   hda_qemu.sh AUDIODEV [CONTROLLER_OPTS]
#
# Prints the QEMU arguments one per line: ICH9 HD Audio (with
# CONTROLLER_OPTS, e.g. `msi=off`, appended to its device) and the
# hda-output codec on the audiodev AUDIODEV.
#
# use-timer=off: the codec takes each chunk from the stream's DMA as the
# audio backend asks for it. QEMU's default timer mode instead feeds an
# 8 KiB codec buffer at exactly the guest clock's rate, starting empty, so
# a real-time backend (pipewire, pa) underflows from the first chunk until
# the buffer catches up, and jamz's tone stutters (hw/audio/hda-codec.c,
# hda_audio_output_timer). The driver keeps the stream's ring well ahead
# of the device, so the backend is never short.
set -euo pipefail

if [ $# -lt 1 ] || [ $# -gt 2 ] || [ -z "$1" ]; then
    echo "usage: $0 AUDIODEV [CONTROLLER_OPTS]" >&2
    exit 2
fi
controller="ich9-intel-hda,id=hda"
if [ -n "${2:-}" ]; then
    controller="$controller,$2"
fi
printf '%s\n' -device "$controller" -device "hda-output,audiodev=$1,bus=hda.0,use-timer=off"
