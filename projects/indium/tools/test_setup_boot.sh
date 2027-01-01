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
#              not log in, and indium may not make virtual machines. Of an
#              agent's keys, the launch key alone approves a sudo
#   cloud2     the same disk with no metadata service: the key still logs in
#   cloud3     the same disk on a machine with no IOMMU, as an EC2 instance
#              is: /bin/netd owns the NIC with trusted DMA, /sys/boot/dma
#              says `trusted` (`isolated` on the first two), and the key
#              still logs in
#   password   the same disk with the console driven (tools/
#              console_password_session.py): nobody can log in there until the
#              launch key gives the account a password over ssh; then it logs
#              in and elevates there. Another account's, and a second one, are
#              refused
#   password2  the same disk: the key logs in before anybody is on the
#              console, the home is a plain directory, and the password works
#   userdata   setup=ec2 on another plain disk, with two keys in the user
#              data: they log in beside the launch key, another does not, and
#              the launch key and the marked one alone approve a sudo
#   userdata2  the same disk, its user data replaced by one naming another
#              key: it is not read, and the same keys log in and approve
#   nokeypair  a third disk, launched with no key pair: the user data's keys
#              make the account and log in, and the marked one approves a sudo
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

for tool in qemu-system-x86_64 python3 make cmp ssh ssh-add ssh-agent ssh-keygen; do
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
for key in launch login elevate other; do
    ssh-keygen -q -t ed25519 -N "" -C "$key" -f "$WORK/$key" || setup_error "ssh-keygen failed"
done
NOT_GRANTED="this login may not make virtual machines, which Linux runs in"
CLOUD_NAME=ip-169-254-169-15.ec2.internal
IMDS_LOG="$WORK/imds.log"
# slirp runs the command itself (searching PATH, parsing it as a shell
# would) rather than a script of ours, which /tmp mounted noexec refuses.
IMDS_CMD="python3 -I '$SCRIPT_DIR/imds_fixture.py' --hostname $CLOUD_NAME --log '$IMDS_LOG'"
KEY_PAIR="--key '$WORK/launch.pub'"
USER_DATA="$WORK/user-data"

# cloud_disk NAME: the next boots' data disk, a new plain one.
cloud_disk() {
    CLOUD_DISK="$WORK/$1.qcow2"
    indium_make "$CLOUD_DISK" SHELL_STORAGE="$CLOUD_DISK" || fail "make could not create the plain disk"
}

# metadata [OPTION...]: the -netdev option that puts a metadata service with
# the fixture's OPTIONs at its address.
metadata() { echo ",guestfwd=tcp:169.254.169.254:80-cmd:$IMDS_CMD $*"; }
# The image's own line, so its console is the one these boots have.
EC2_CMDLINE="$(indium_make print-ec2-cmdline)"
[ -n "$EC2_CMDLINE" ] || fail "make print-ec2-cmdline gave no command line"
root_volume_cmdline "$ESP" "$EC2_CMDLINE" && root_volume_image "$ESP" || exit 1
# slirp forwards only addresses of its own network.
CLOUD_NET="user,id=net0,net=169.254.169.0/24"

SSH=(ssh -F /dev/null -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null
     -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=60 -o LogLevel=ERROR)

# elevations PORT LOGIN_KEY KEY...: with the login's agent holding one key, a
# sudo is approved for each KEY and refused for every other.
elevations() {
    local port="$1" login="$2" key said got sudo="sudo --service netd -- svc status netd"
    for key in launch login elevate other; do
        said=$(TMPDIR="$SOCKS" ssh-agent bash -c 'ssh-add -q "$1" && shift && exec "$@"' _ "$WORK/$key" \
            timeout 120 "${SSH[@]}" -A -p "$port" -i "$WORK/$login" indium@127.0.0.1 "$sudo" 2>&1)
        got=$?
        case " ${*:3} " in
            *" $key "*) [ "$got" -eq 0 ] ;;
            *) [ "$got" -eq 1 ] && [[ "$said" == *"refused: key-not-allowed"* ]] ;;
        esac || { echo "FAIL: a sudo with the $key key exited $got: $said"; return 1; }
    done
    echo "PASS: the keys that approve a sudo: ${*:3}"
}

# cloud_machine NETDEV_OPTIONS IOMMU: MACHINE, the EC2 disk's, its -netdev
# ending with NETDEV_OPTIONS (",opt=..."), with an IOMMU or without one (on|off),
# and PORT, the host port that reaches its sshd.
cloud_machine() {
    local netdev i
    PORT=$(python3 -I -c 'import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')
    netdev="$CLOUD_NET,hostfwd=tcp:127.0.0.1:$PORT-:22"
    mapfile -t MACHINE < <(indium_make print-shell-qemu OVMF_CODE="$OVMF_CODE" SHELL_BOOT="$ESP" \
        SHELL_STORAGE="$CLOUD_DISK" NETDEV="$netdev" IOMMU="$2")
    [ "${#MACHINE[@]}" -gt 0 ] || fail "make print-shell-qemu gave no machine"
    # Added after make, which splits words on the command's spaces.
    for i in "${!MACHINE[@]}"; do
        [ "${MACHINE[$i]}" = "$netdev" ] && { MACHINE[$i]="$netdev$1"; netdev=""; }
    done
    [ -z "$netdev" ] || fail "make print-shell-qemu gave no -netdev $netdev"
}

# password_boot SESSION BOOT: one console_password_session.py boot of the EC2
# disk, logged to setup-SESSION.log.
password_boot() {
    local log="$LOGS/setup-$1.log"
    echo "--- boot: $1"
    cloud_machine "" on
    python3 "$SCRIPT_DIR/console_password_session.py" "$2" --log "$log" --port "$PORT" \
        --key "$WORK/launch" --timeout "$TIMEOUT" -- "${MACHINE[@]}" -display none -no-reboot
    checked "$log" "$?"
}

# cloud_boot SESSION NETDEV_OPTIONS IOMMU ELEVATE_KEYS KEY...: boot the EC2 disk, its
# -netdev ending with NETDEV_OPTIONS (",opt=..."), on the machine with an
# IOMMU or without one (IOMMU on|off). Each KEY logs in and the key `other`
# does not; those of ELEVATE_KEYS ("a b") alone approve a sudo.
cloud_boot() {
    local log="$LOGS/setup-$1.log" port got name vm dma key want_dma=isolated
    local keys=("${@:5}")
    [ "$3" = off ] && want_dma=trusted
    echo "--- boot: $1"
    cloud_machine "$2" "$3"
    port="$PORT"
    : > "$log"
    "${MACHINE[@]}" -display none -no-reboot -serial "file:$log" </dev/null >/dev/null 2>"$WORK/qemu.err" &
    QEMU_PID=$!
    for _ in $(seq 1 "$TIMEOUT"); do
        grep -aqF "sshd: listening on port 22" "$log" && break
        kill -0 "$QEMU_PID" 2>/dev/null || { cat "$WORK/qemu.err"; break; }
        sleep 1
    done
    grep -aqF "sshd: listening on port 22" "$log" || { echo "FAIL: sshd did not listen"; checked "$log" 1; }
    for key in "${keys[@]}"; do
        name=$(timeout 120 "${SSH[@]}" -p "$port" -i "$WORK/$key" indium@127.0.0.1 uname -n)
        got=$?
        [ "$got" -eq 0 ] && [ "$name" = "$CLOUD_NAME" ] \
            || { echo "FAIL: the $key key's login exited $got and named the machine '$name'"; checked "$log" 1; }
        echo "PASS: the $key key logs in as indium to $name"
    done
    dma=$(timeout 120 "${SSH[@]}" -p "$port" -i "$WORK/${keys[0]}" indium@127.0.0.1 cat /sys/boot/dma)
    [ "$dma" = "$want_dma" ] || { echo "FAIL: /sys/boot/dma says '$dma', not $want_dma"; checked "$log" 1; }
    grep -aqF "[nic-dma] ring-1 owner $( [ "$want_dma" = trusted ] && echo trusted || echo allowed)" "$log" \
        || { echo "FAIL: the NIC was not given to /bin/netd $want_dma"; checked "$log" 1; }
    echo "PASS: /bin/netd owns the NIC, its DMA $want_dma"
    timeout 120 "${SSH[@]}" -p "$port" -i "$WORK/other" indium@127.0.0.1 true 2>/dev/null
    [ "$?" -eq 255 ] || { echo "FAIL: another key logged in"; checked "$log" 1; }
    echo "PASS: another key does not"
    vm=$(timeout 120 "${SSH[@]}" -p "$port" -i "$WORK/${keys[0]}" indium@127.0.0.1 linux uname -a 2>&1)
    got=$?
    [ "$got" -eq 125 ] && [[ $vm == *"$NOT_GRANTED"* ]] \
        || { echo "FAIL: indium's \`linux\` exited $got and said '$vm', not '$NOT_GRANTED'"; checked "$log" 1; }
    echo "PASS: indium has no HYPERVISOR"
    # shellcheck disable=SC2086  # a list of names
    elevations "$port" "${keys[0]}" $4 || checked "$log" 1
    stop_qemu
    checked "$log" 0
}

# asked USER_DATA_STATUS KEY_STATUS: the requests since the last boot are the
# setup's four, answered so.
asked() {
    cat > "$WORK/imds.want" <<EOF
PUT /latest/api/token 200
GET /latest/meta-data/public-keys/0/openssh-key $2
GET /latest/meta-data/local-hostname 200
GET /latest/user-data $1
EOF
    cmp "$WORK/imds.want" "$IMDS_LOG" || fail "setup did not make its four IMDSv2 requests"
    echo "PASS: setup made its four IMDSv2 requests"
    rm -f "$IMDS_LOG"
}

cloud_disk cloud
cloud_boot cloud "$(metadata "$KEY_PAIR")" on launch launch
asked 404 200
cloud_boot cloud2 "" on launch launch
cloud_boot cloud3 "" off launch launch
password_boot password set
password_boot password2 again

{
    echo "# more keys, set at launch"
    echo "login-key   = $(cat "$WORK/login.pub")"
    echo "elevate-key = $(cat "$WORK/elevate.pub")"
} > "$USER_DATA"
cloud_disk userdata
cloud_boot userdata "$(metadata "$KEY_PAIR" --user-data "'$USER_DATA'")" on "launch elevate" launch login elevate
asked 200 200
echo "elevate-key = $(cat "$WORK/other.pub")" > "$WORK/user-data2"
cloud_boot userdata2 "$(metadata "$KEY_PAIR" --user-data "'$WORK/user-data2'")" on "launch elevate" launch login elevate
[ ! -e "$IMDS_LOG" ] || fail "a machine with an account asked the metadata service again"
echo "PASS: user data changed after the first setup is not read"

cloud_disk nokeypair
cloud_boot nokeypair "$(metadata --user-data "'$USER_DATA'")" on elevate login elevate
asked 200 404

echo "PASS: first-boot setup from an answer file, by a person after an interruption, and on EC2 ($MODE)"
