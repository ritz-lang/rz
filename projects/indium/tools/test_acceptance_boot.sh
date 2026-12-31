#!/usr/bin/env bash
# The v1 acceptance gate: install a release disk and use it for a day, as its
# owner would, on the machine dist/indium-run gives it.
#
# One release disk, one data disk, three boots, sixteen named stages
# (tools/acceptance_session.py drives each boot and describes its stages):
#
#   setup    a blank data disk and an answer file
#   walk     unlock, log in, a terminal, ping, ssh, calc, imgview, jamz, lx,
#            a container, files in /home and /var, `reboot`
#   again    the files are still there
#
# Each stage prints `STAGE <name> PASS|FAIL|SKIP <what>`. The gate passes when
# every stage passed; only the lx stages may skip, on a host with no VMX or
# SVM to lend.
#
# The disk is the release's own, booted as shipped: what the walk needs (a
# track, a static Linux binary) the guest copies from the host over ssh. The
# container's image comes from Docker Hub, so the host needs the internet: a
# release install has no way to name another registry (/etc is the image's,
# and no login may write /var/etc).
#
# Usage: tools/test_acceptance_boot.sh [DIST_DIR]
#        DIST_DIR         a dist/indium-<ver>/ directory (default: the newest
#                         under projects/indium/dist)
#        STAGE_TIMEOUT=N  seconds a stage may take (default 120; TCG: x4)
#        ACCEL=kvm|tcg    the accelerator (default: KVM where it works)
#        KEEP_WORK=DIR    write the serial logs (acceptance-*.log) and the last
#                         screens into DIR
#        OVMF_CODE=F      OVMF firmware (default: indium-run's search)
#
# Exit: 0 = every stage passed; 1 = one did not; 2 = bad usage; 3 = a required
# tool, fixture or the release is missing: a SETUP ERROR.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"
HARLAND_TOOLS="$HARLAND_DIR/tools"
SESSION="$SCRIPT_DIR/acceptance_session.py"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
fail() { echo "FAIL: $*"; exit 1; }

[ $# -le 1 ] || { echo "usage: $0 [DIST_DIR]" >&2; exit 2; }
DIST="${1:-}"
if [ -z "$DIST" ]; then
    for d in "$INDIUM_DIR"/dist/indium-*/; do
        [ -d "$d" ] || continue
        if [ -z "$DIST" ] || [ "$d" -nt "$DIST" ]; then DIST="$d"; fi
    done
fi
[ -n "$DIST" ] && [ -f "$DIST/manifest.json" ] \
    || setup_error "no release: run make -C projects/indium release (or pass DIST_DIR)"
DIST="$(cd "$DIST" && pwd)"
for tool in qemu-system-x86_64 qemu-img python3 mcopy sha256sum; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
IMGS=("$DIST"/indium-*-x86_64.img)
[ -f "${IMGS[0]}" ] || setup_error "no indium-<ver>-x86_64.img in $DIST"
IMG="${IMGS[0]}"

# shellcheck source=SCRIPTDIR/../../harland/tools/accel.sh
. "$HARLAND_TOOLS/accel.sh"
accel_setup
export ACCEL
TIMEOUT=$(accel_timeout "${STAGE_TIMEOUT:-120}")

WORK="$(mktemp -d)"
# Under /tmp, not $TMPDIR: a gate's TMPDIR overruns a unix socket's 107 bytes.
SOCKS="$(mktemp -d "${SOCK_DIR:-/tmp}/rz_accept_XXXXXX")"
HOST_SSHD=""
cleanup() {
    [ -z "$HOST_SSHD" ] || { kill "$HOST_SSHD"; wait "$HOST_SSHD"; } 2>/dev/null
    rm -rf "$WORK" "$SOCKS"
}
trap cleanup EXIT
trap 'exit 1' TERM INT
# Straight into KEEP_WORK: CI kills a step at its timeout, and no trap runs then.
LOGS="${KEEP_WORK:-$WORK}"
mkdir -p "$LOGS"
umask 077
STAGES="$WORK/stages.log"

(cd "$DIST" && sha256sum --quiet -c SHA256SUMS) || fail "the release does not match its SHA256SUMS"
echo "release: $(basename "$DIST")"

# --- the host's side ------------------------------------------------------

# In the short directory: the guest types these paths.
FILES="$SOCKS/files"
mkdir "$FILES"
cp "$PROJECTS_DIR/lx/guest/hello-musl" "$FILES/" || fail "no static musl binary"
# Two seconds at the codec's own rate, so the capture holds the track itself.
python3 "$HARLAND_TOOLS/jamz_reference.py" signal "$FILES/walktrack.wav" --rate 48000 --frames 96000 >/dev/null \
    || fail "jamz_reference.py signal failed"
python3 "$HARLAND_TOOLS/jamz_reference.py" resample "$WORK/walktrack.s16" "$FILES/walktrack.wav" >/dev/null \
    || fail "jamz_reference.py resample failed"

coproc SSHD { exec python3 -I "$PROJECTS_DIR/ssh/test/harness/harness.py" serve --workdir "$WORK/sshd"; }
# Not SSHD_PID, which bash unsets when the coprocess exits.
HOST_SSHD=$!
SSH_PORT="" SSH_USER=""
while read -r -t 30 word value <&"${SSHD[0]}"; do
    case $word in
        PORT) SSH_PORT=$value ;;
        USER) SSH_USER=$value ;;
        SKIP:) setup_error "no OpenSSH server for the guest to reach: $value" ;;
        READY) break ;;
    esac
done
[ "${word:-}" = READY ] || setup_error "the sshd fixture did not start"

# --- the machine ----------------------------------------------------------

ANSWERS="$WORK/answers"
# New each run: the release disk ships this source, and a secret written here
# would be found on it by the check below.
PASSWORD="pw$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
PASSPHRASE="pp$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
printf '%s\n' "# Indium first-boot answers" "hostname = acceptance" "user = ada" \
    "password = $PASSWORD" "passphrase = $PASSPHRASE" > "$ANSWERS"
DATA="$WORK/data.qcow2"
qemu-img create -q -f qcow2 "$DATA" 8G || fail "could not make the data disk"
CAPTURE="$WORK/walk.wav"

ovmf=()
[ -z "${OVMF_CODE:-}" ] || ovmf=(--ovmf "$OVMF_CODE")

# boot SESSION [INDIUM_RUN_ARG...]: one boot of the release disk with
# indium-run's own words for a windowed machine, but its display and serial
# port, which the session reads, and its sound, which goes to $CAPTURE.
boot() {
    local session=$1 log="$LOGS/acceptance-$1.log" rc i
    shift
    mapfile -t MACHINE < <(AUDIO=none "$DIST/indium-run" --dry-run --data "$DATA" "${ovmf[@]}" "$@" "$IMG")
    [ "${#MACHINE[@]}" -gt 0 ] || fail "indium-run --dry-run gave no machine"
    [ "${MACHINE[*]: -2}" = "-serial none" ] || fail "indium-run's words no longer end with its serial port"
    unset 'MACHINE[-1]' 'MACHINE[-1]'
    for i in "${!MACHINE[@]}"; do
        if [ "$session" = walk ] && [ "${MACHINE[i]}" = "none,id=snd0" ]; then
            MACHINE[i]="wav,id=snd0,path=$CAPTURE,out.frequency=48000"
        fi
    done
    echo "--- boot: $session"
    python3 "$SESSION" "$session" --answers "$ANSWERS" --qmp "$SOCKS/qmp" --serial "$log" \
        --shots "$LOGS/acceptance-$session" --timeout "$TIMEOUT" --ssh-port "$SSH_PORT" \
        --ssh-user "$SSH_USER" --authorized-keys "$WORK/sshd/authorized_keys" --files "$FILES" \
        -- "${MACHINE[@]}" -display none -no-reboot | tee -a "$STAGES"
    rc=${PIPESTATUS[0]}
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    bash "$HARLAND_TOOLS/kernel_complaints.sh" "$log" || rc=1
    if [ "$rc" -ne 0 ]; then
        echo "----- serial tail ($session) -----"
        tail -c 3000 "$log" 2>/dev/null | tr -d '\r'
        echo
        echo "----- the stages so far -----"
        python3 "$SESSION" verdict "$STAGES"
        exit 1
    fi
}

# What indium-run does with an answer file, on the copy it names.
cp "$IMG" "$DATA.boot.img" || fail "could not copy the release disk"
python3 "$HARLAND_DIR/inventory/esp_image.py" put "$DATA.boot.img" harland/setup "$ANSWERS" >/dev/null \
    || fail "could not put the answer file on the boot disk"
boot setup --answers "$ANSWERS"
if grep -aqF -e "$PASSWORD" -e "$PASSPHRASE" "$DATA.boot.img" "$DATA"; then
    fail "a secret of the answer file is readable on a disk"
fi
rm -f "$DATA.boot.img"

boot walk
if heard=$(python3 "$HARLAND_TOOLS/wav_continuity.py" match "$CAPTURE" \
        --reference "$WORK/walktrack.s16" --max-diff 0); then
    echo "STAGE audio PASS the sound card was handed every frame of the track, once and in order"
else
    echo "STAGE audio FAIL ${heard//$'\n'/; }"
fi | tee -a "$STAGES"

boot again

(cd "$DIST" && sha256sum --quiet -c SHA256SUMS) || fail "the walk changed the release"
python3 "$SESSION" verdict "$STAGES" || exit 1
echo "PASS: $(basename "$DIST") installs, and its owner's day on it survives a reboot ($ACCEL)"
