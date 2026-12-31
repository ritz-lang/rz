#!/usr/bin/env bash
# Boot Indium for the first time and set it up (docs/FIRST_BOOT.md), three
# ways, each from a blank data disk, and boot it again.
#
# From an answer file (tools/setup_session.py drives each boot):
#
#   answers    \harland\setup on the boot volume: the disk is encrypted, the
#              account logs in to its own home, the machine has its name. The
#              file is gone from the boot volume, and neither secret is
#              anywhere on it or on the data disk
#   reopen     no setup; the passphrase unlocks the disk and the account and
#              its file are there
#   refuse     three wrong passphrases halt with the named error, and leave
#              the disk byte for byte as it was
#
# By a person:
#
#   interrupt  answered at the keyboard, and the machine killed with the
#              recovery codes on the screen, unconfirmed
#   ask        the same disk, without the `first-boot` word: setup starts
#              over, answered on the serial console
#
# On EC2 (tools/imds_fixture.py behind slirp's guestfwd at 169.254.169.254):
#
#   cloud      setup=ec2 on a plain disk: the launch key logs in over ssh as
#              indium, the machine has the instance's name, another key does
#              not log in, and indium may not make virtual machines
#   cloud2     the same disk with no metadata service: the key still logs in
#   cloud3     the same disk on a machine with no IOMMU, as an EC2 instance
#              is: /bin/netd owns the NIC with trusted DMA, /sys/boot/dma
#              says `trusted` (`isolated` on the first two), and the key
#              still logs in
#
# Usage: tools/test_setup_boot.sh   (or `make -C projects/indium setup-boot-test`)
#        SKIP_BUILD=1      consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N    seconds to wait for each step (default 120; TCG: x4)
#        KEEP_WORK=DIR     write the serial transcripts (setup-*.log) into DIR
#        OVMF_CODE=F       OVMF firmware (default: search the usual paths)
#
# Exit: 0 = every check passed; 1 = a check or the build failed; 3 = a
# required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
HARLAND_DIR="$(dirname "$INDIUM_DIR")/harland"
HARLAND_TOOLS="$HARLAND_DIR/tools"
ESP_IMAGE="$HARLAND_DIR/inventory/esp_image.py"
TIMEOUT="${BOOT_TIMEOUT:-120}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
fail() { echo "FAIL: $*"; exit 1; }

for tool in qemu-system-x86_64 python3 make cmp ssh ssh-keygen; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
. "$HARLAND_TOOLS/qemu_epoll.sh"
. "$HARLAND_TOOLS/os_out.sh"
. "$SCRIPT_DIR/root_volume.sh"
os_out_build

indium_make() { make -s --no-print-directory -C "$INDIUM_DIR" "$@"; }

WORK="$(mktemp -d)"
# Under /tmp, not $TMPDIR: a gate's TMPDIR overruns a unix socket's 107 bytes.
SOCKS="$(mktemp -d "${SOCK_DIR:-/tmp}/rz_setup_XXXXXX")"
QEMU_PID=""
stop_qemu() {
    [ -n "$QEMU_PID" ] || return 0
    kill "$QEMU_PID" 2>/dev/null
    wait "$QEMU_PID" 2>/dev/null
    QEMU_PID=""
}
trap 'stop_qemu; rm -rf "$WORK" "$SOCKS"' EXIT
trap 'exit 1' TERM INT
# Straight into KEEP_WORK: the gate SIGKILLs a step at its timeout, and no
# trap runs then.
LOGS="${KEEP_WORK:-$WORK}"
mkdir -p "$LOGS"
umask 077

ESP="$WORK/esp"
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/system.tar" >/dev/null || fail "mkinitramfs failed"
root_volume "$ESP" "first-boot -- mode=login" "$WORK/system.tar" || exit 1
rm -f "$WORK/system.tar"

ANSWERS="$WORK/answers"
PASSWORD=adapassword7
PASSPHRASE=correcthorse9
printf '%s\n' "# Indium first-boot answers" "hostname = lab1" "user = ada" \
    "password = $PASSWORD" "passphrase = $PASSPHRASE" > "$ANSWERS"

VOLUME="$WORK/data.raw"
QMP="$SOCKS/qmp"
mapfile -t MACHINE < <(indium_make print-fde-qemu OVMF_CODE="$OVMF_CODE" \
    FDE_BOOT="$ESP" FDE_VOLUME="$VOLUME" FDE_QMP="$QMP")
[ "${#MACHINE[@]}" -gt 0 ] || fail "make print-fde-qemu gave no machine"
# The loader wipes the answer file, so the boot volume is writable.
MACHINE=("${MACHINE[@]/%id=boot,readonly=on/id=boot}")

MODE=TCG
for word in "${MACHINE[@]}"; do
    if [ "$word" = kvm ]; then MODE=KVM; fi
done
if [ "$MODE" = TCG ]; then TIMEOUT=$((TIMEOUT * 4)); fi
echo "boot: $MODE"

# checked LOG RC: end the test unless the boot passed and its kernel ran clean.
checked() {
    local log="$1" rc="$2"
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    bash "$HARLAND_TOOLS/kernel_complaints.sh" "$log" || rc=1
    root_volume_booted "$log" || rc=1
    [ "$rc" -eq 0 ] && return
    if [ -s "$WORK/qemu.err" ]; then
        echo "----- QEMU stderr -----"
        cat "$WORK/qemu.err"
    fi
    echo "----- serial tail ($log) -----"
    tail -c 3000 "$log" 2>/dev/null | tr -d '\r'
    echo
    exit 1
}

# boot SESSION: one setup_session.py boot, logged to setup-SESSION.log.
boot() {
    local log="$LOGS/setup-$1.log"
    echo "--- boot: $1"
    python3 "$SCRIPT_DIR/setup_session.py" "$1" --log "$log" --serial "$SOCKS/con" \
        --qmp "$QMP" --timeout "$TIMEOUT" --answers "$ANSWERS" \
        -- "${MACHINE[@]}" -display none -no-reboot
    checked "$log" "$?"
}

# no_secret FILE WHAT: neither secret is in FILE.
no_secret() {
    for secret in "$PASSWORD" "$PASSPHRASE"; do
        if grep -aqF "$secret" "$1"; then fail "a secret is readable on $2"; fi
    done
    echo "PASS: neither secret is readable on $2"
}

root_volume_image "$ESP" || exit 1
python3 "$ESP_IMAGE" put "$ESP.img" harland/setup "$ANSWERS" >/dev/null || fail "no answer file on the boot volume"
grep -aqF "$PASSPHRASE" "$ESP.img" || fail "the answer file's text is not on the boot volume: the wipe check proves nothing"
truncate -s 256M "$VOLUME"
boot answers
if python3 "$ESP_IMAGE" read "$ESP.img" harland/setup >/dev/null 2>&1; then
    fail "the answer file is still on the boot volume"
fi
no_secret "$ESP.img" "the boot volume, whose answer file is gone"
no_secret "$VOLUME" "the data disk"

boot reopen
cp --sparse=always "$VOLUME" "$WORK/before.raw" || fail "could not copy the data disk"
boot refuse
cmp "$WORK/before.raw" "$VOLUME" || fail "a refused boot changed the data disk"
echo "PASS: the refused boot left the data disk as it was"

rm -f "$VOLUME"
truncate -s 256M "$VOLUME"
boot interrupt
root_volume_cmdline "$ESP" "-- mode=login" && root_volume_image "$ESP" || exit 1
boot ask

# --- EC2 ---------------------------------------------------------------
ssh-keygen -q -t ed25519 -N "" -C launch -f "$WORK/launch" || setup_error "ssh-keygen failed"
ssh-keygen -q -t ed25519 -N "" -C other -f "$WORK/other" || setup_error "ssh-keygen failed"
NOT_GRANTED="this login may not make virtual machines, which Linux runs in"
CLOUD_NAME=ip-169-254-169-15.ec2.internal
IMDS_LOG="$WORK/imds.log"
# slirp runs the command itself (searching PATH, parsing it as a shell
# would) rather than a script of ours, which /tmp mounted noexec refuses.
IMDS_CMD="python3 -I '$SCRIPT_DIR/imds_fixture.py' --key '$WORK/launch.pub' --hostname $CLOUD_NAME --log '$IMDS_LOG'"
CLOUD_DISK="$WORK/cloud.qcow2"
indium_make "$CLOUD_DISK" SHELL_STORAGE="$CLOUD_DISK" || fail "make could not create the plain disk"
root_volume_cmdline "$ESP" "-- mode=shell sshd=on setup=ec2" && root_volume_image "$ESP" || exit 1
# slirp forwards only addresses of its own network.
CLOUD_NET="user,id=net0,net=169.254.169.0/24"

SSH=(ssh -F /dev/null -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null
     -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=60 -o LogLevel=ERROR)

# cloud_boot SESSION NETDEV_OPTIONS IOMMU: boot the EC2 disk, its -netdev
# ending with NETDEV_OPTIONS (",opt=..."), on the machine with an IOMMU or
# without one (IOMMU on|off), and log in with the launch key.
cloud_boot() {
    local log="$LOGS/setup-$1.log" port got name vm netdev i dma want_dma=isolated
    [ "$3" = off ] && want_dma=trusted
    echo "--- boot: $1"
    port=$(python3 -I -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')
    netdev="$CLOUD_NET,hostfwd=tcp:127.0.0.1:$port-:22"
    mapfile -t MACHINE < <(indium_make print-shell-qemu OVMF_CODE="$OVMF_CODE" SHELL_BOOT="$ESP" \
        SHELL_STORAGE="$CLOUD_DISK" NETDEV="$netdev" IOMMU="$3")
    [ "${#MACHINE[@]}" -gt 0 ] || fail "make print-shell-qemu gave no machine"
    # Added after make, which splits words on the command's spaces.
    for i in "${!MACHINE[@]}"; do
        [ "${MACHINE[$i]}" = "$netdev" ] && { MACHINE[$i]="$netdev$2"; netdev=""; }
    done
    [ -z "$netdev" ] || fail "make print-shell-qemu gave no -netdev $netdev"
    : > "$log"
    "${MACHINE[@]}" -display none -no-reboot -serial "file:$log" </dev/null >/dev/null 2>"$WORK/qemu.err" &
    QEMU_PID=$!
    for _ in $(seq 1 "$TIMEOUT"); do
        grep -aqF "sshd: listening on port 22" "$log" && break
        kill -0 "$QEMU_PID" 2>/dev/null || { cat "$WORK/qemu.err"; break; }
        sleep 1
    done
    grep -aqF "sshd: listening on port 22" "$log" || { echo "FAIL: sshd did not listen"; checked "$log" 1; }
    name=$(timeout 120 "${SSH[@]}" -p "$port" -i "$WORK/launch" indium@127.0.0.1 uname -n)
    got=$?
    [ "$got" -eq 0 ] && [ "$name" = "$CLOUD_NAME" ] \
        || { echo "FAIL: the launch key's login exited $got and named the machine '$name'"; checked "$log" 1; }
    echo "PASS: the launch key logs in as indium to $name"
    dma=$(timeout 120 "${SSH[@]}" -p "$port" -i "$WORK/launch" indium@127.0.0.1 cat /sys/boot/dma)
    [ "$dma" = "$want_dma" ] || { echo "FAIL: /sys/boot/dma says '$dma', not $want_dma"; checked "$log" 1; }
    grep -aqF "[nic-dma] ring-1 owner $( [ "$want_dma" = trusted ] && echo trusted || echo allowed)" "$log" \
        || { echo "FAIL: the NIC was not given to /bin/netd $want_dma"; checked "$log" 1; }
    echo "PASS: /bin/netd owns the NIC, its DMA $want_dma"
    timeout 120 "${SSH[@]}" -p "$port" -i "$WORK/other" indium@127.0.0.1 true 2>/dev/null
    [ "$?" -eq 255 ] || { echo "FAIL: another key logged in"; checked "$log" 1; }
    echo "PASS: another key does not"
    vm=$(timeout 120 "${SSH[@]}" -p "$port" -i "$WORK/launch" indium@127.0.0.1 linux uname -a 2>&1)
    got=$?
    [ "$got" -eq 125 ] && [[ $vm == *"$NOT_GRANTED"* ]] \
        || { echo "FAIL: indium's \`linux\` exited $got and said '$vm', not '$NOT_GRANTED'"; checked "$log" 1; }
    echo "PASS: indium has no HYPERVISOR"
    stop_qemu
    checked "$log" 0
}

cloud_boot cloud ",guestfwd=tcp:169.254.169.254:80-cmd:$IMDS_CMD" on
cat > "$WORK/imds.want" <<EOF
PUT /latest/api/token 200
GET /latest/meta-data/public-keys/0/openssh-key 200
GET /latest/meta-data/local-hostname 200
EOF
cmp "$WORK/imds.want" "$IMDS_LOG" || fail "setup did not make the three IMDSv2 requests"
echo "PASS: setup made the three IMDSv2 requests"
cloud_boot cloud2 "" on
cloud_boot cloud3 "" off

echo "PASS: first-boot setup from an answer file, by a person after an interruption, and on EC2 ($MODE)"
