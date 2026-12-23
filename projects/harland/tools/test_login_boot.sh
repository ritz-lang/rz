#!/bin/bash
# Boot Harland in mode=login and log in on the serial console
# (projects/harland/docs/USERS.md, part 2, "Login"): init starts authd
# --console and /bin/login; a login starts a session whose rzsh runs on the
# console in the session's job, and its logout brings the prompt back.
#
# The image carries one account, harland (password harland), made on the
# host by authd's adduser into /etc/authd. tools/login_session.py drives the
# console:
#
#   - `login: ` appears;
#   - a wrong password is refused with `Login incorrect`, no sooner than
#     authd's one-second refusal delay, without echoing it;
#   - harland/harland reaches `rzsh> ` with the kernel holding
#     /home/harland's key for the session's job; login and the session name one job,
#     rzsh is the shell the session started, `cat /sys/proc/<pid>/job` is
#     that job, and `ps` and dash list every process, the machine's too;
#   - the shell has the account's HOME, USER, LOGNAME and SHELL;
#   - /dev/null is listed in /dev, reads empty and takes a `>` redirection;
#   - `ls /`, `ls /home` and `ls /sys` list only the names that lead to the
#     session's mounts, and what is beside them is refused;
#   - the login builds a package in its home with the image's toolchain
#     (/bin, /lib, /share and /src/rz, the dev box's) and runs it;
#   - the home is a dataset of the storage disk under the account's key:
#     made at the first boot's login, where ~/keepsake is written, locked at
#     its logout, and opened at a second boot's login, which reads the file
#     back and counts two boots in /var/boots. The disk holds neither the
#     file's name nor its text in the clear, and `goliath2 check` finds
#     nothing wrong with it without the key;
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
START_OBJECT="$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld"
ACCOUNT=harland

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v git >/dev/null || setup_error "git not found (src_layer.py lists the tracked files)"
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
         "$INITRAMFS_BIN/rz.elf" "$INITRAMFS_BIN/ritz1.elf" "$INITRAMFS_BIN/rllvm.elf" \
         "$INITRAMFS_BIN/rld.elf" "$START_OBJECT" "$LINK_SCRIPT" "$ADDUSER" "$GOLIATH2"; do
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

mkdir -p "$WORK/authd"
printf '%s\n' "$ACCOUNT" | "$ADDUSER" --store "$WORK/authd" "$ACCOUNT" >/dev/null \
    || { echo "FAIL: adduser could not make the $ACCOUNT account"; exit 1; }
python3 "$PROJECTS_DIR/indium/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/src" \
    > "$WORK/src.log" 2>&1
src_rc=$?
if [ "$src_rc" -ne 0 ]; then
    cat "$WORK/src.log"
    [ "$src_rc" -eq "$EXIT_SETUP" ] && setup_error "src_layer.py could not stage /src/rz"
    echo "FAIL: staging /src/rz failed"
    exit 1
fi
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --dir "$WORK/authd:/etc/authd" \
    --file "$START_OBJECT:/lib/ritz_start.o" \
    --file "$LINK_SCRIPT:/lib/linker_pie.ld" \
    --layer "$WORK/src/src.tar" \
    --output "$WORK/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
printf '%s\n' "-- mode=login" > "$WORK/cmdline"
python3 "$HARLAND_DIR/inventory/esp_image.py" build "$WORK/esp.img" --no-readme --label HARLAND \
    --file "EFI/BOOT/BOOTX64.EFI=$LOADER_EFI" \
    --file "harland/kernel.elf=$KERNEL_ELF" \
    --file "harland/initramfs.tar=$WORK/initramfs.tar" \
    --file "harland/cmdline=$WORK/cmdline" >/dev/null \
    || { echo "FAIL: building the ESP image failed"; exit 1; }
rm -rf "$WORK/initramfs.tar" "$WORK/src"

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
truncate -s 256M "$STORAGE"

# login_session.py adds the serial port (a unix socket it listens on).
QEMU=(qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G
    -display none -no-reboot -monitor none
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}"
    -drive "file=$WORK/esp.img,format=raw,if=none,id=esp"
    -device virtio-blk-pci,drive=esp,disable-legacy=on,bootindex=0
    -device virtio-blk-pci,drive=storage
    -drive "file=$STORAGE,format=raw,if=none,id=storage")

for boot in 1 2; do
    LOG="$LOGS/login$boot.log"
    echo "=== Boot $boot: mode=login, authd and /bin/login on the console"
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
for text in keepsake still-here-after-the-reboot; do
    if grep -aq "$text" "$STORAGE"; then
        echo "FAIL: the storage disk holds \`$text\` in the clear"
        exit 1
    fi
done
echo "PASS: log in on the console through authd with the home key held for the session's job, run rzsh in it with the account's environment and /dev/null, list only the way to its mounts, build and run a package in the home, log out to the prompt with the key wiped and the home locked, and find the home's file again after a reboot"
exit 0
