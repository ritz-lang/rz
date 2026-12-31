#!/usr/bin/env bash
# The gold builder image's gate (docs/RELEASE.md, "The gold builder image"):
# boot a `make builder-release` dist the way a fleet host does, with its
# dist/indium-builder and nothing else. The script runs alone, from an empty
# home, and fetches the release from a directory that stands in for GitHub
# (INDIUM_RELEASES). Where bwrap works, this checkout is out of its sight.
# tools/gold_session.py drives three runs on the serial console:
#
#   first  fetch, set up from an answer file, log in, read the version and
#          commit on the guest, and `rz new`, `rz build` and `rz test` a package
#   keep   --keep: the image from the cache and the same storage disk
#   reset  --reset: a new storage disk, a machine with its own host key
#
# Each prints `TIME <run> <seconds>`, from the command to `login: `.
#
# Usage: tools/test_gold_boot.sh [DIST]
#        DIST              a builder release's directory (default: the newest
#                          under projects/indium/dist/builder)
#        BOOT_TIMEOUT=N    seconds to wait for each step (default 300; TCG: x4)
#        KEEP_WORK=DIR     write the serial transcripts (gold-*.log) into DIR
#        OVMF_CODE=F       OVMF firmware (default: indium-run's search)
#
# Exit: 0 = every check passed; 1 = a check failed; 2 = bad usage; 3 = a
# required tool or the release is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
HARLAND_TOOLS="$INDIUM_DIR/../harland/tools"
REPO="$(cd "$INDIUM_DIR/../.." && pwd)"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
fail() { echo "FAIL: $*"; exit 1; }

[ $# -le 1 ] || { echo "usage: $0 [DIST]" >&2; exit 2; }
DIST="${1:-}"
if [ -z "$DIST" ]; then
    for d in "$INDIUM_DIR"/dist/builder/indium-*/; do
        [ -d "$d" ] || continue
        if [ -z "$DIST" ] || [ "$d" -nt "$DIST" ]; then DIST="$d"; fi
    done
fi
[ -n "$DIST" ] && [ -f "$DIST/manifest.json" ] \
    || setup_error "no builder release: run make -C projects/indium builder-release (or pass DIST)"
DIST="$(cd "$DIST" && pwd)"
for tool in qemu-system-x86_64 qemu-img python3 curl zstd mcopy; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
# shellcheck source=SCRIPTDIR/../../harland/tools/accel.sh
. "$HARLAND_TOOLS/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

VERSION="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["version"])' \
    "$DIST/manifest.json")" || fail "$DIST/manifest.json does not read"

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
trap 'rm -rf "$WORK"' EXIT
LOGS="${KEEP_WORK:-$WORK}"
mkdir -p "$LOGS" "$WORK/home" "$WORK/releases/indium-v$VERSION"
for name in "indium-$VERSION-x86_64.img.zst" indium-run indium-builder manifest.json SHA256SUMS; do
    cp "$DIST/$name" "$WORK/releases/indium-v$VERSION/" || fail "$DIST has no $name"
done
cp "$DIST/indium-builder" "$WORK/home/"
ANSWERS="$WORK/home/answers"
printf '%s\n' "hostname = gold1" "user = ada" "password = adapassword7" > "$ANSWERS"

hide=()
if command -v bwrap >/dev/null && bwrap --dev-bind / / --tmpfs "$REPO" true 2>/dev/null; then
    hide=(bwrap --dev-bind / / --tmpfs "$REPO")
    # TMPDIR may be inside the checkout.
    case "$WORK/" in "$REPO"/*) hide+=(--bind "$WORK" "$WORK") ;; esac
    echo "--- the checkout is hidden from indium-builder"
else
    echo "--- bwrap does not work here: indium-builder could see the checkout"
fi
PORT=$(python3 -I -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')
ovmf=()
[ -z "${OVMF_CODE:-}" ] || ovmf=(--ovmf "$OVMF_CODE")

# run SESSION [OPTION...]: one indium-builder, logged to gold-SESSION.log.
run() {
    local session=$1 log="$LOGS/gold-$1.log" rc
    shift
    echo "--- run: $session"
    python3 "$SCRIPT_DIR/gold_session.py" "$session" --log "$log" --timeout "$TIMEOUT" \
        --answers "$ANSWERS" --state "$WORK/host-key" --manifest "$DIST/manifest.json" -- \
        env -i -C "$WORK/home" PATH="$PATH" HOME="$WORK/home" ACCEL="$ACCEL" AUDIO=none \
        INDIUM_RELEASES="file://$WORK/releases" "${hide[@]}" \
        sh "$WORK/home/indium-builder" "$VERSION" --ssh-port "$PORT" "${ovmf[@]}" "$@"
    rc=$?
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "indium-builder could not be started"
    bash "$HARLAND_TOOLS/kernel_complaints.sh" "$log" || rc=1
    if [ "$rc" -ne 0 ]; then
        echo "----- serial tail ($session) -----"
        tail -c 3000 "$log" | tr -d '\r'
        echo
        exit 1
    fi
}

run first --answers "$ANSWERS"
rm -rf "$WORK/releases"
run keep --keep
run reset --reset --answers "$ANSWERS"
echo "PASS: indium-builder fetched and booted the builder image $VERSION ($ACCEL)"
