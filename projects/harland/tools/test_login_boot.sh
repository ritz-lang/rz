#!/bin/bash
# Boot Harland in mode=login and log in on the serial console
# (projects/harland/docs/USERS.md, part 2, "Login"): init starts authd
# --console and /bin/login; a login starts a session whose rzsh runs on the
# console in the session's job, and its logout brings the prompt back.
#
# The image carries two accounts, harland and jimmy (each one's password is
# his name), made on the host by authd's adduser into /etc/authd. tools/login_session.py drives the
# console:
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
#   - `ls /`, `ls /home` and `ls /sys` list only the names that lead to the
#     session's mounts, and what is beside them is refused;
#   - the home is a dataset of the storage disk under the account's key:
#     made at the first boot's login, where ~/keepsake is written, locked at
#     its logout, and opened at a second boot's login, which reads the file
#     back and counts two boots in /var/boots. The disk holds neither the
#     file's name nor its text in the clear, and `goliath2 check` finds
#     nothing wrong with it without the key;
#   - $TMPDIR is a directory of the home, empty at login, and the shared
#     /tmp is out of the session's reach;
#   - jimmy's home is a second dataset of the same disk: he and harland log
#     in by turns, in both boots, and neither reaches the other's;
#   - a third boot, `mode=shell`, holds the whole tree and no key: both homes
#     read as locked;
#   - `exit` ends the session, its job's end wipes the home key, authd
#     reports `authd: session job J ended` and `login: ` comes back.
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
GOLIATH2="$PROJECTS_DIR/goliath/build/debug/goliath2"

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
         "$ADDUSER" "$GOLIATH2"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# Written straight into KEEP_WORK: the gate SIGKILLs a step at its timeout,
# and no trap runs then.
LOGS="$WORK"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOGS="$KEEP_WORK"
fi

mkdir -p "$WORK/authd" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
# The first account is the administrator, who then adds the second.
printf '%s\n' harland | "$ADDUSER" --store "$WORK/authd" --admin harland >/dev/null \
    || { echo "FAIL: adduser could not make the harland account"; exit 1; }
printf '%s\n' jimmy harland | "$ADDUSER" --store "$WORK/authd" --as harland jimmy >/dev/null \
    || { echo "FAIL: adduser could not make the jimmy account"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --dir "$WORK/authd:/etc/authd" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

# The storage disk, raw so its bytes can be searched. Blank: the first boot
# formats it.
STORAGE="$WORK/storage.img"
truncate -s 64M "$STORAGE"

# login_session.py adds the serial port (a unix socket it listens on).
QEMU=(qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G
    -display none -no-reboot -monitor none
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}"
    -drive "format=raw,file=fat:rw:$WORK/esp"
    -device virtio-blk-pci,drive=initramfs
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs"
    -device virtio-blk-pci,drive=storage
    -drive "file=$STORAGE,format=raw,if=none,id=storage")

MODES=([1]=login [2]=login [3]=shell)
for boot in 1 2 3; do
    LOG="$LOGS/login$boot.log"
    echo "=== Boot $boot: mode=${MODES[boot]}"
    printf '%s\n' "-- mode=${MODES[boot]}" > "$WORK/esp/harland/cmdline"
    python3 "$SCRIPT_DIR/login_session.py" "$LOG" "$TIMEOUT" "$boot" -- "${QEMU[@]}"
    rc=$?
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" 2>/dev/null; then
        sed -n '/EXCEPTION/,/CR2/p' "$LOG" | head -20
        echo "FAIL: kernel exception or panic on the serial console"
        rc=1
    fi
    bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || rc=1
    if [ "$rc" -ne 0 ]; then
        echo "--- serial (authd, login, session, init) ---"
        tr -d '\r' <"$LOG" | grep -aE "^(\[init\]|authd:|login:|session:|kfs:)" | tail -n 40
        echo "--- serial (tail) ---"
        tail -c 1500 "$LOG" | tr -d '\r'
        echo
        exit 1
    fi
done

echo "=== The storage disk, without the key"
"$GOLIATH2" check "$STORAGE" || { echo "FAIL: goliath2 check of the storage disk"; exit 1; }
for text in keepsake still-here-after-the-reboot jimmys-own-words scratch-under-the-users-key; do
    if grep -aq "$text" "$STORAGE"; then
        echo "FAIL: the storage disk holds \`$text\` in the clear"
        exit 1
    fi
done
echo "PASS: log in on the console through authd with the home key held for the session's job, run rzsh in it with the account's environment and /dev/null, list only the way to its mounts, log out to the prompt with the key wiped and the home locked, and find the home's file again after a reboot; a second user's home and each login's TMPDIR are under their own keys, and both homes read as locked with no one logged in"
exit 0
