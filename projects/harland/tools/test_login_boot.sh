#!/bin/bash
# Boot Harland in mode=login and log in on the serial console
# (projects/harland/docs/USERS.md, part 2, "Login"): init has
# svcd run authd and runs /bin/login; a login starts a session whose rzsh runs
# on the console in the session's job, and its logout brings the prompt back.
#
# The image carries four accounts made on the host by authd's adduser into
# /etc/authd: operator, an administrator, harland (password harland), jimmy
# (password jimmy), and stray (password stray), whose stored home is
# /srv/stray, outside the view its session gets.
#
# Eight boots; the first five and the last share a storage disk, blank at the first
# (docs/PERSISTENT_TREE.md). In boot 1 harland logs in from the image's
# defaults. tools/login_session.py drives the console:
#
#   - `login: ` appears;
#   - a wrong password is refused with `Login incorrect`, no sooner than
#     authd's one-second refusal delay, without echoing it;
#   - harland/harland reaches rzsh's prompt (`~> `) with the kernel holding
#     /home/harland's key for the session's job; login and the session name one job,
#     rzsh is the shell the session started, `cat /sys/proc/<pid>/job` is
#     that job, and `ps` and dash list every process, the machine's too;
#   - dash draws the machine's CPU, memory and network counters and each
#     process's CPU and network use;
#   - the shell starts in the home, and has the account's HOME, USER,
#     LOGNAME and SHELL;
#   - /dev/null is listed in /dev, reads empty and takes a `>` redirection;
#   - `phrase` refuses a wrong password and changes the account's personal
#     phrase with the right one;
#   - the session reads its owner record in /run/authd/owners, sees no other
#     and cannot write it;
#   - `ls` of `/`, /home, /sys, /sys/net, /run and /var lists only the names
#     that lead to the session's mounts, and what is beside them is refused,
#     as is a write to the /sys files in the view;
#   - the login builds a package in its home with the image's toolchain
#     (/bin, /lib, /share and /src/rz, the dev box's) and runs it, then
#     builds rzsh in a copy of a /src/rz workspace from the same object store;
#   - one `rm -rf` removes a tree of over a thousand files from its home;
#   - the home is a dataset of the storage disk under the account's key, made
#     at the login, where ~/keepsake is written, and locked at its logout;
#   - $TMPDIR is a directory of the home, empty at login, and the shared /tmp
#     is out of the session's reach;
#   - `exit` ends the session with a `sleep` left running in the
#     background: its job's end, which waits for every process in it, wipes
#     the home key, authd reports `authd: session job J ended` and `login: `
#     comes back;
#   - jimmy's home is a second dataset of the same disk: he and harland log
#     in by turns, and each reads the other's home as locked;
#   - stray, whose home cannot be entered, is told so and gets a shell in /.
#
# Then, on the same disk:
#
#   - boot 2 logs harland and jimmy in again by turns: each key opens its
#     home's dataset, and ~/keepsake and ~/diary read back. Before he logs
#     out, harland stops the system service elevate_probe with `sudo`, which
#     has authd ask for his password on the console (projects/prism/docs/
#     ELEVATION.md, "On the text console"): `svc stop` alone is refused, a
#     wrong password is refused and logged, a grant for elevate_probe does not
#     stop netd, the right password stops the service, and a `cat` of the
#     session reading the console all the while gets nothing typed at the
#     prompt. Then, with harland logged in, svcd swaps authd for another
#     build, which `sudo` has start the service again, refuses one that never
#     becomes ready, and rolls back; his shell runs on through all three, and
#     his logout under the last authd still wipes his key
#     (tools/authd_swap_files.sh). Then svcd is killed under his login:
#     init starts it again, and his shell runs on, logs out and logs in;
#   - boot 3 runs /test/etc_layers_check: /etc refuses writes, /run/etc and
#     /var/etc override it in that order, both are left holding a hostname,
#     and the account newcomer is added to the store in /var/lib/authd;
#   - boot 4 logs newcomer in, as boot 1 does harland. The session reads the
#     /var/etc hostname, and /run/etc's is gone;
#   - boot 5, `mode=shell`, holds the whole tree and no key: harland's and
#     jimmy's homes are listed and read as locked;
#   - boot 6, `mode=login` on a blank disk of its own, stalls that disk for
#     over 5 s under each of harland's two logins, as his home is made and as
#     it is opened: both get their shell, and svcd never takes authd for hung;
#   - boot 7, `mode=login` on another blank disk, starves the machine of CPU
#     until one password hash takes 6 s, past the 3 s svcd waits: a wrong
#     password is refused and harland logs in, and svcd never takes authd for
#     hung;
#   - boot 8, `mode=login` on the disk of the first five boots, stalls it as
#     boot 6 does. Services write to a disk they have used before, so a login
#     finds one of them waiting on it, and no lookup of the storage gets by;
#   - boot 9, `mode=login` on a blank disk of its own, has a service that saves
#     to it without end, and stalls it once the kernel holds the home's key for
#     the session: the key for the account's services then waits behind that
#     save, and both logins get their shell;
#   - the disk holds neither the kept file's name nor its text in the clear,
#     and `goliath2 check` finds nothing wrong with it without the keys.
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
SECOND=jimmy
ADMIN=operator
HOMELESS=stray
LAYERS_CHECK=/test/etc_layers_check
ELEVATE_PROBE=elevate_probe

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
. "$SCRIPT_DIR/authd_swap_files.sh"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/authd.elf" \
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/svc.elf" "$INITRAMFS_TEST/authd_swap_check.elf" \
         "$INITRAMFS_BIN/login.elf" "$INITRAMFS_BIN/session.elf" "$INITRAMFS_BIN/rzsh.elf" \
         "$INITRAMFS_BIN/rz.elf" "$INITRAMFS_BIN/ritz1.elf" "$INITRAMFS_BIN/rllvm.elf" \
         "$INITRAMFS_BIN/rld.elf" "$START_OBJECT" "$LINK_SCRIPT" "$ADDUSER" "$GOLIATH2"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# Written straight into KEEP_WORK: the gate SIGKILLs a step at its timeout,
# and no trap runs then.
LOGS="${KEEP_WORK:-$WORK}"
mkdir -p "$LOGS"

mkdir -p "$WORK/authd"
printf '%s\n' "$ADMIN-pw" | "$ADDUSER" --store "$WORK/authd" --admin "$ADMIN" >/dev/null \
    || { echo "FAIL: adduser could not make the $ADMIN account"; exit 1; }
printf '%s\n' "$ACCOUNT" "$ADMIN-pw" \
    | "$ADDUSER" --store "$WORK/authd" --as "$ADMIN" "$ACCOUNT" >/dev/null \
    || { echo "FAIL: adduser could not make the $ACCOUNT account"; exit 1; }
printf '%s\n' "$SECOND" "$ADMIN-pw" \
    | "$ADDUSER" --store "$WORK/authd" --as "$ADMIN" "$SECOND" >/dev/null \
    || { echo "FAIL: adduser could not make the $SECOND account"; exit 1; }
printf '%s\n' "$HOMELESS" "$ADMIN-pw" \
    | "$ADDUSER" --store "$WORK/authd" --as "$ADMIN" "$HOMELESS" >/dev/null \
    || { echo "FAIL: adduser could not make the $HOMELESS account"; exit 1; }
# The third field of an account's line is its home (projects/authd/lib/store.ritz).
sed -i "s|^\($HOMELESS\t[0-9]*\t\)/home/$HOMELESS\t|\1/srv/$HOMELESS\t|" "$WORK/authd/accounts"
grep -q "/srv/$HOMELESS" "$WORK/authd/accounts" \
    || { echo "FAIL: the $HOMELESS account's home could not be moved"; exit 1; }
# The image's own services, and one to stop.
mkdir -p "$WORK/services"
cp "$PROJECTS_DIR"/indium/services/*.toml "$WORK/services/"
cat > "$WORK/services/$ELEVATE_PROBE.toml" <<TOML
name = "$ELEVATE_PROBE"
exec = "/test/order_probe"
args = ["hold"]
restart = "always"
TOML
python3 "$PROJECTS_DIR/indium/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/src" \
    > "$WORK/src.log" 2>&1
src_rc=$?
if [ "$src_rc" -ne 0 ]; then
    cat "$WORK/src.log"
    [ "$src_rc" -eq "$EXIT_SETUP" ] && setup_error "src_layer.py could not stage /src/rz"
    echo "FAIL: staging /src/rz failed"
    exit 1
fi
authd_swap_files "$WORK/swap" || { echo "FAIL: signing the authd builds failed"; exit 1; }
# initramfs ARG...: the image's initramfs, with the accounts and $WORK/services.
initramfs() {
    python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
        --services "$WORK/services" --dir "$WORK/authd:/etc/authd" "$@" \
        --output "$WORK/initramfs.tar" >/dev/null \
        || { echo "FAIL: mkinitramfs failed"; exit 1; }
}
initramfs "${AUTHD_SWAP_ARGS[@]}" \
    --file "$START_OBJECT:/lib/ritz_start.o" \
    --file "$LINK_SCRIPT:/lib/linker_pie.ld" \
    --layer "$WORK/src/src.tar"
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
# formats it. Sparse, with room for the login's builds.
STORAGE="$WORK/storage.img"
truncate -s 512M "$STORAGE"

# netd drives a NIC behind an IOMMU only.
QEMU=(qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" -smp 4 -m 2G
    -device intel-iommu,intremap=on,eim=on
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on
    -netdev user,id=net0
    -display none -no-reboot -monitor none
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}"
    -drive "file=$WORK/esp.img,format=raw,if=none,id=esp"
    -device virtio-blk-pci,drive=esp,disable-legacy=on,bootindex=0
    -device virtio-blk-pci,drive=storage
    -drive "file=$STORAGE,format=raw,if=none,id=storage")

# boot_words WORDS: the kernel command line of the next boot.
boot_words() {
    printf '%s\n' "-- $1" > "$WORK/cmdline"
    python3 "$HARLAND_DIR/inventory/esp_image.py" put "$WORK/esp.img" harland/cmdline "$WORK/cmdline" \
        >/dev/null || { echo "FAIL: writing the boot's command line to the ESP failed"; exit 1; }
}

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
    tr -d '\r' <"$log" | grep -aE "^(\[init\]|\[svcd\]|\[authd_swap_check\]|authd:|login:|session:|kfs:|etc_layers_check:)" | tail -n 40
    echo "--- serial (tail) ---"
    tail -c 1500 "$log" | tr -d '\r'
    echo
    exit 1
}

# login LOG BOOT WORDS...: one mode=login boot, LOGIN_WORDS after the mode on
# its command line, driven by login_session.py,
# which adds the serial port (a unix socket it listens on).
login() {
    local log="$1"
    shift
    boot_words "mode=login${LOGIN_WORDS:+ $LOGIN_WORDS}"
    python3 "$SCRIPT_DIR/login_session.py" "$log" "$TIMEOUT" "$@" -- "${QEMU[@]}"
    finish "$log" "$?"
}

echo "=== Boot 1: mode=login on a blank storage disk, the image's accounts"
login "$LOGS/login1.log" 1 --second "$SECOND" --homeless "$HOMELESS"

echo "=== Boot 2: mode=login, the homes boot 1 made, sudo, and authd swapped under a login"
login "$LOGS/login2.log" 2 --home kept --second "$SECOND" --swap --elevate "$ELEVATE_PROBE"

echo "=== Boot 3: $LAYERS_CHECK"
boot_words "run=$LAYERS_CHECK"
timeout "$TIMEOUT" "${QEMU[@]}" -serial "file:$LOGS/layers.log"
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

echo "=== Boot 4: mode=login, the account boot 3 added"
login "$LOGS/login4.log" 4 --user newcomer --password newcomer-pw --node persistent-node

echo "=== Boot 5: mode=shell, the whole tree and no key"
boot_words "mode=shell"
python3 "$SCRIPT_DIR/login_session.py" "$LOGS/shell5.log" "$TIMEOUT" 5 \
    --locked "$ACCOUNT" --locked "$SECOND" -- "${QEMU[@]}"
finish "$LOGS/shell5.log" "$?"

echo "=== Boot 6: mode=login, the disk stalled under each login"
# Whether svcd took authd for hung is in its log.
LOGIN_WORDS="services-log=console"
STALLED="$WORK/stalled.img"
truncate -s 512M "$STALLED"
QEMU=("${QEMU[@]/"file=$STORAGE,"/"file=$STALLED,"}")
login "$LOGS/login6.log" 1 --stall storage

echo "=== Boot 7: mode=login, the machine starved of CPU under a refusal and a login"
STARVED="$WORK/starved.img"
truncate -s 512M "$STARVED"
QEMU=("${QEMU[@]/"file=$STALLED,"/"file=$STARVED,"}")
login "$LOGS/login7.log" 1 --starve

echo "=== Boot 8: mode=login, the disk of the first five boots stalled under each login"
QEMU=("${QEMU[@]/"file=$STARVED,"/"file=$STORAGE,"}")
login "$LOGS/login8.log" 6 --home kept --stall storage

echo "=== Boot 9: mode=login, a busy disk stalled as the services' key is due"
# What the writer says goes to its log, or nothing else could be read.
LOGIN_WORDS=""
cat > "$WORK/services/disk_writer.toml" <<'TOML'
name = "disk_writer"
exec = "/test/powercut"
args = ["run", "0"]
restart = "always"

[[cap]]
kind = "namespace"
path = "/"
rights = ["read", "write", "create", "delete", "list"]
TOML
initramfs
python3 "$HARLAND_DIR/inventory/esp_image.py" put "$WORK/esp.img" harland/initramfs.tar "$WORK/initramfs.tar" \
    >/dev/null || { echo "FAIL: writing boot 9's initramfs to the ESP failed"; exit 1; }
BUSY="$WORK/busy.img"
truncate -s 512M "$BUSY"
QEMU=("${QEMU[@]/"file=$STORAGE,"/"file=$BUSY,"}")
login "$LOGS/login9.log" 1 --stall storage --stall-at key

echo "=== The storage disk, without the keys"
"$GOLIATH2" check "$STORAGE" || { echo "FAIL: goliath2 check of the storage disk"; exit 1; }
for text in keepsake still-here-after-the-reboot jimmys-own-words scratch-under-the-users-key; do
    if grep -aq "$text" "$STORAGE"; then
        echo "FAIL: the storage disk holds \`$text\` in the clear"
        exit 1
    fi
done
echo "PASS: stop a system service from a console session with sudo, the password read by authd alone, and start it again through the authd swapped in; log in on the console through authd with the home key held for the session's job, run rzsh in it, in the home, with the account's environment and /dev/null, list only the way to its mounts, build and run a package in the home, build rzsh in a copy of a /src/rz workspace, remove a big tree from the home, log out to the prompt with the key wiped and the home locked, and find the home's file again after a reboot; an account added at run time and a /var/etc override outlive a reboot, a /run/etc override does not; a second user's home and each login's TMPDIR are under their own keys, and both homes read as locked with no one logged in; authd swapped and rolled back with a session logged in leaves it running, and a build that never becomes healthy is never given its names; a login on a disk stalled for over 5 s gets its shell, and so does one on a machine so short of CPU that a password hash takes 6 s, with authd never taken for hung"
exit 0
