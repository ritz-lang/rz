#!/bin/bash
# Boot Harland in mode=login and log in on the serial console
# (projects/harland/docs/USERS.md, part 2, "Login"): init starts authd
# --console and /bin/login; a login starts a session whose rzsh runs on the
# console in the session's job, and its logout brings the prompt back.
#
# The image carries two accounts made on the host by authd's adduser into
# /etc/authd: operator, an administrator, and harland (password harland).
#
# Boot 1 has no storage disk: harland logs in from the image's defaults.
# tools/login_session.py drives the console:
#
#   - `login: ` appears;
#   - a wrong password is refused with `Login incorrect`, no sooner than
#     authd's one-second refusal delay, without echoing it;
#   - harland/harland reaches `rzsh> ` with the kernel holding
#     /home/harland's key for the session's job; login and the session name one job,
#     rzsh is the shell the session started, and the session's view has no
#     /sys/proc (`cat /sys/proc/<pid>/job` is refused);
#   - the shell has the account's HOME, USER, LOGNAME and SHELL;
#   - /dev/null is listed in /dev, reads empty and takes a `>` redirection;
#   - `ls` of `/`, /home, /sys, /run and /var lists only the names that lead
#     to the session's mounts, and what is beside them is refused;
#   - `exit` ends the session, its job's end wipes the home key, authd
#     reports `authd: session job J ended` and `login: ` comes back.
#
# Boots 2 and 3 share a storage disk (docs/PERSISTENT_TREE.md):
#
#   - boot 2 runs /test/etc_layers_check: /etc refuses writes, /run/etc and
#     /var/etc override it in that order, both are left holding a hostname,
#     and the account newcomer is added to the store in /var/lib/authd;
#   - boot 3 logs newcomer in, as boot 1 does harland. The session reads the
#     /var/etc hostname, and /run/etc's is gone.
#
#   bash projects/harland/tools/test_login_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         write the serial transcript there
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#
# The host adduser is authd's own build, which the gate makes with every
# other package before its boots; this script builds nothing itself.
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ADDUSER="$PROJECTS_DIR/authd/build/debug/adduser"
ACCOUNT=harland
ADMIN=operator
LAYERS_CHECK=/test/etc_layers_check
STORAGE_SIZE=1G

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/authd.elf" \
         "$INITRAMFS_BIN/login.elf" "$INITRAMFS_BIN/session.elf" "$INITRAMFS_BIN/rzsh.elf" \
         "$ADDUSER"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# Written straight into KEEP_WORK: the gate SIGKILLs a step at its timeout,
# and no trap runs then.
LOGS="${KEEP_WORK:-$WORK}"
mkdir -p "$LOGS"

mkdir -p "$WORK/authd" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
printf '%s\n' "$ADMIN-pw" | "$ADDUSER" --store "$WORK/authd" --admin "$ADMIN" >/dev/null \
    || { echo "FAIL: adduser could not make the $ADMIN account"; exit 1; }
printf '%s\n' "$ACCOUNT" "$ADMIN-pw" \
    | "$ADDUSER" --store "$WORK/authd" --as "$ADMIN" "$ACCOUNT" >/dev/null \
    || { echo "FAIL: adduser could not make the $ACCOUNT account"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --dir "$WORK/authd:/etc/authd" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
qemu-img create -q -f raw "$WORK/storage.raw" "$STORAGE_SIZE" || { echo "FAIL: qemu-img create failed"; exit 1; }

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

QEMU=(qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G
    -display none -no-reboot -monitor none
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}"
    -drive "format=raw,file=fat:rw:$WORK/esp"
    -device virtio-blk-pci,drive=initramfs
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs")

STORAGE=(-device virtio-blk-pci,drive=storage
    -drive "file=$WORK/storage.raw,format=raw,if=none,id=storage")

boot_words() { printf '%s\n' "-- $1" > "$WORK/esp/harland/cmdline"; }

# finish LOG RC: end the test unless the boot passed and its kernel ran clean.
finish() {
    local log="$1" rc="$2"
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$log" 2>/dev/null; then
        sed -n '/EXCEPTION/,/CR2/p' "$log" | head -20
        echo "FAIL: kernel exception or panic on the serial console"
        rc=1
    fi
    bash "$SCRIPT_DIR/kernel_complaints.sh" "$log" || rc=1
    [ "$rc" -eq 0 ] && return
    echo "--- serial (authd, login, session, init) ---"
    tr -d '\r' <"$log" | grep -aE "^(\[init\]|authd:|login:|session:|etc_layers_check:)" | tail -n 40
    echo "--- serial (tail) ---"
    tail -c 1500 "$log" | tr -d '\r'
    echo
    exit 1
}

# login LOG WORDS...: one mode=login boot driven by login_session.py, which
# adds the serial port (a unix socket it listens on).
login() {
    local log="$1"
    shift
    boot_words "mode=login"
    python3 "$SCRIPT_DIR/login_session.py" "$log" "$TIMEOUT" "$@"
    finish "$log" "$?"
}

echo "=== Boot 1: mode=login, no storage disk, the image's accounts"
login "$LOGS/login.log" -- "${QEMU[@]}"

echo "=== Boot 2: $LAYERS_CHECK on a blank storage disk"
boot_words "run=$LAYERS_CHECK"
timeout "$TIMEOUT" "${QEMU[@]}" "${STORAGE[@]}" -serial "file:$LOGS/layers.log"
qrc=$?
rc=1
if [ "$qrc" -ne 0 ]; then
    echo "FAIL: QEMU exited $qrc (124: no power off within ${TIMEOUT}s)"
elif ! grep -aq "\[init\] run $LAYERS_CHECK exited 0" "$LOGS/layers.log"; then
    echo "FAIL: $LAYERS_CHECK did not exit 0"
elif ! grep -aq "\[OK\] Persistent storage" "$LOGS/layers.log"; then
    echo "FAIL: the storage disk did not mount"
else
    grep -aoE "\[etc_layers_check\] PASS[^[:cntrl:]]*" "$LOGS/layers.log" | head -1
    rc=0
fi
finish "$LOGS/layers.log" "$rc"

echo "=== Boot 3: mode=login on the same disk, the account boot 2 added"
login "$LOGS/relogin.log" --user newcomer --password newcomer-pw --node persistent-node \
    -- "${QEMU[@]}" "${STORAGE[@]}"

echo "PASS: log in on the console through authd with the home key held for the session's job, run rzsh in it with the account's environment and /dev/null, list only the way to its mounts, log out to the prompt with the key wiped; an account added at run time and a /var/etc override outlive a reboot, a /run/etc override does not"
exit 0
