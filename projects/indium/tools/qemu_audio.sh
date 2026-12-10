#!/usr/bin/env bash
# qemu_audio.sh: the QEMU audio backend `make shell` and `make prism` play
# their HD Audio output through, so /bin/jamz is heard on the host.
#
#   qemu_audio.sh QEMU [BACKEND]
#
# Prints one word, the -audiodev driver: BACKEND when given (the Makefile's
# AUDIO; AUDIO=none silences the guest), else the first of pipewire, pa and
# alsa that QEMU (the binary make boots) was built with and this host is
# serving, else none.
# A driver QEMU lists is not enough: QEMU refuses to start when its server
# is not there, so each needs its own sign of a running server.
#
#   pipewire  the socket $PIPEWIRE_RUNTIME_DIR (else $XDG_RUNTIME_DIR)/
#             $PIPEWIRE_REMOTE (else pipewire-0)
#   pa        $PULSE_SERVER, or the socket $XDG_RUNTIME_DIR/pulse/native
#             (PipeWire's pulse server too)
#   alsa      a playback device, $QEMU_AUDIO_SND_DIR (else /dev/snd)/pcmC*p
#
# Says which backend it chose, and why, on stderr.
set -euo pipefail

qemu=$1
if [ -n "${2:-}" ]; then
    echo "audio: $2 (AUDIO=$2)" >&2
    echo "$2"
    exit 0
fi
if ! command -v "$qemu" >/dev/null; then
    echo "audio: none ($qemu not found)" >&2
    echo none
    exit 0
fi

drivers=$("$qemu" -audiodev help)
has_driver() { grep -qx "$1" <<<"$drivers"; }

runtime=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
pw_socket=${PIPEWIRE_RUNTIME_DIR:-$runtime}/${PIPEWIRE_REMOTE:-pipewire-0}
snd_dir=${QEMU_AUDIO_SND_DIR:-/dev/snd}

pick() {
    echo "audio: $1 ($2; AUDIO=none silences it)" >&2
    echo "$1"
    exit 0
}

if has_driver pipewire && [ -S "$pw_socket" ]; then
    pick pipewire "$pw_socket"
fi
if has_driver pa && [ -n "${PULSE_SERVER:-}" ]; then
    pick pa "PULSE_SERVER=$PULSE_SERVER"
fi
if has_driver pa && [ -S "$runtime/pulse/native" ]; then
    pick pa "$runtime/pulse/native"
fi
if has_driver alsa && compgen -G "$snd_dir/pcmC*p" >/dev/null; then
    pick alsa "$snd_dir"
fi
echo "audio: none (no pipewire, pa or alsa server found; the guest is silent)" >&2
echo none
