#!/bin/bash
# Boot the Indium image with `-- mode=shell sshd=on` and log in to the
# shipped /bin/sshd from the host's OpenSSH client through QEMU's hostfwd.
#
# The image is the real one (projects/indium/tools/indium_build.py ships
# ssh's `sshd.harland` bin as /bin/sshd, and mkinitramfs ships its manifest
# at /etc/sshd/sshd.toml). sshd=on makes init start a svcd on /etc/sshd,
# which starts sshd. The image carries one authd account, indium, made on
# the host by authd's adduser, and /home/indium/.ssh/authorized_keys holding
# a key this script generates. The host forwards a free loopback port to the
# guest's port 22, and once the serial console says sshd listens:
#
#   home       `ssh indium@ pwd` prints /home/indium, and so does `pwd` on a pty
#   exec       `ssh indium@ uname -a` prints the guest's uname and exits 0;
#              `ssh indium@ exit 3` exits 3 (the command's status comes back)
#   store      `ssh indium@ cat /etc/authd/accounts` fails and prints nothing
#              of authd's account store
#   pty        `ssh -tt` with `echo hello-pty` and `exit` typed: the shell on
#              the session's pty prints hello-pty on a line of its own
#   wrong key  a key that is not in authorized_keys: exit 255 and
#              `Permission denied`
#   root       the right key for root: exit 255, `Permission denied`
#
# and the console names the session's start and end and each refusal.
#
#   bash projects/ssh/tools/test_sshd_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial log and the clients' output
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#   BOOT_TIMEOUT=N            seconds sshd may take to listen (default 300)
#
# The host adduser is authd's own build, which the gate makes with every
# other package before its boots.
#
# Exit: 0 every check passed; 1 a check failed; 3 a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SSH_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$SSH_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"
ADDUSER="$PROJECTS_DIR/authd/build/debug/adduser"
ACCOUNT=indium
NIC_DEV="virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

for tool in qemu-system-x86_64 python3 ssh ssh-keygen; do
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
. "$HARLAND_DIR/tools/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
. "$HARLAND_DIR/tools/esp_disk.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/svcd.elf" \
         "$INITRAMFS_BIN/sshd.elf" "$INITRAMFS_BIN/rzsh.elf" "$ADDUSER"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
QEMU_PID=""
cleanup() {
    if [ -n "$QEMU_PID" ]; then
        kill "$QEMU_PID" 2>/dev/null
        wait "$QEMU_PID" 2>/dev/null
    fi
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$WORK"/*.log "$WORK"/*.out "$WORK"/*.err "$KEEP_WORK"/ 2>/dev/null
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT
trap 'exit 1' TERM INT
LOG="$WORK/serial.log"

# The account, its authorized key and a key nobody authorized.
mkdir -p "$WORK/authd" "$WORK/home/$ACCOUNT/.ssh" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
printf '%s\n' "$ACCOUNT" | "$ADDUSER" --store "$WORK/authd" "$ACCOUNT" >/dev/null \
    || { echo "FAIL: adduser could not make the $ACCOUNT account"; exit 1; }
ssh-keygen -q -t ed25519 -N "" -C good -f "$WORK/good" || setup_error "ssh-keygen failed"
ssh-keygen -q -t ed25519 -N "" -C bad -f "$WORK/bad" || setup_error "ssh-keygen failed"
cp "$WORK/good.pub" "$WORK/home/$ACCOUNT/.ssh/authorized_keys"

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --dir "$WORK/authd:/etc/authd" --dir "$WORK/home:/home" \
    --output "$WORK/esp/harland/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "-- mode=shell sshd=on" > "$WORK/esp/harland/cmdline"
esp_disk "$WORK/esp" || exit 1
vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

PORT=$(python3 -I -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')

echo "=== Boot: -- mode=shell sshd=on, guest port 22 at 127.0.0.1:$PORT"
# The console is the serial port, which carries no input, so rzsh on it
# waits at its prompt and the machine stays up.
qemu-system-x86_64 -audio none -smp 4 -m 2G \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -device intel-iommu,intremap=on,eim=on \
    -device "$NIC_DEV" -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:$PORT-:22" \
    -display none -no-reboot -monitor none \
    -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    "${ESP_DISK[@]}" </dev/null >"$WORK/qemu.err" 2>&1 &
QEMU_PID=$!

listening=0
for _ in $(seq 1 "$TIMEOUT"); do
    if grep -aqF "sshd: listening on port 22" "$LOG" 2>/dev/null; then listening=1; break; fi
    kill -0 "$QEMU_PID" 2>/dev/null || break
    sleep 1
done

rc=0
fail() { echo "FAIL: $*"; rc=1; }

SSH=(ssh -F /dev/null -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null
     -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=60 -o LogLevel=ERROR
     -p "$PORT")
if [ "$listening" -ne 1 ]; then
    fail "sshd did not listen within ${TIMEOUT}s"
else
    timeout 120 "${SSH[@]}" -i "$WORK/good" "$ACCOUNT@127.0.0.1" uname -a \
        >"$WORK/uname.out" 2>"$WORK/uname.err"
    got=$?
    [ "$got" -eq 0 ] || fail "uname -a exited $got"
    [ -s "$WORK/uname.out" ] || fail "uname -a printed nothing"

    timeout 120 "${SSH[@]}" -i "$WORK/good" "$ACCOUNT@127.0.0.1" pwd \
        >"$WORK/pwd.out" 2>"$WORK/pwd.err"
    got=$?
    [ "$got" -eq 0 ] || fail "pwd exited $got"
    [ "$(cat "$WORK/pwd.out")" = "/home/$ACCOUNT" ] \
        || fail "a command starts in '$(cat "$WORK/pwd.out")', not /home/$ACCOUNT"

    # Peers that connect and say nothing must not keep anyone else out:
    # while eight hold a connection each, as many as sshd serves, a login
    # still completes.
    python3 -I -c 'import socket, sys, time
held = []
for _ in range(8):
    held.append(socket.create_connection(("127.0.0.1", int(sys.argv[1]))))
    time.sleep(0.2)
time.sleep(90)' "$PORT" &
    STALL_PID=$!
    sleep 3
    timeout 20 "${SSH[@]}" -i "$WORK/good" "$ACCOUNT@127.0.0.1" true \
        >"$WORK/stall.out" 2>"$WORK/stall.err"
    got=$?
    kill "$STALL_PID" 2>/dev/null
    wait "$STALL_PID" 2>/dev/null
    [ "$got" -eq 0 ] || fail "a login behind a silent connection exited $got"

    timeout 120 "${SSH[@]}" -i "$WORK/good" "$ACCOUNT@127.0.0.1" exit 3 \
        >"$WORK/status.out" 2>"$WORK/status.err"
    got=$?
    [ "$got" -eq 3 ] || fail "exit 3 came back as $got"

    timeout 120 "${SSH[@]}" -i "$WORK/good" "$ACCOUNT@127.0.0.1" cat /etc/authd/accounts \
        >"$WORK/store.out" 2>"$WORK/store.err"
    got=$?
    [ "$got" -ne 0 ] || fail "a session read authd's account store"
    ! grep -q argon2 "$WORK/store.out" || fail "a session was given an account's password hash"

    printf 'echo hello-pty\npwd\nexit\n' | timeout 120 "${SSH[@]}" -tt -i "$WORK/good" \
        "$ACCOUNT@127.0.0.1" >"$WORK/pty.out" 2>"$WORK/pty.err"
    got=$?
    [ "$got" -eq 0 ] || fail "the pty session exited $got"
    tr -d '\r' <"$WORK/pty.out" | grep -qx 'hello-pty' \
        || fail "the shell on the pty did not print hello-pty"
    tr -d '\r' <"$WORK/pty.out" | grep -qx "/home/$ACCOUNT" \
        || fail "the shell on the pty did not start in /home/$ACCOUNT"

    timeout 120 "${SSH[@]}" -i "$WORK/bad" "$ACCOUNT@127.0.0.1" true \
        >"$WORK/badkey.out" 2>"$WORK/badkey.err"
    got=$?
    [ "$got" -eq 255 ] || fail "a key not in authorized_keys exited $got, not 255"
    grep -q "Permission denied" "$WORK/badkey.err" || fail "a wrong key was not refused"

    timeout 120 "${SSH[@]}" -i "$WORK/good" "root@127.0.0.1" true \
        >"$WORK/root.out" 2>"$WORK/root.err"
    got=$?
    [ "$got" -eq 255 ] || fail "root exited $got, not 255"
    grep -q "Permission denied" "$WORK/root.err" || fail "root was not refused"
fi
sleep 1

grep -aqF "sshd: session start user=$ACCOUNT" "$LOG" || fail "the console names no session start"
grep -aqF "sshd: session end user=$ACCOUNT" "$LOG" || fail "the console names no session end"
grep -aqF "sshd: refused user=$ACCOUNT" "$LOG" || fail "the console names no refusal of the wrong key"
grep -aqF "sshd: refused user=root" "$LOG" || fail "the console names no refusal of root"
grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic on the serial console"
grep -aqF "[fault]" "$LOG" && fail "a process faulted"

if [ "$rc" -ne 0 ]; then
    for f in uname pwd stall status pty badkey root; do
        [ -e "$WORK/$f.err" ] && { echo "--- $f: stderr"; cat "$WORK/$f.err"; echo "--- $f: stdout"; tr -d '\r' <"$WORK/$f.out" | tail -n 20; }
    done
    echo "--- serial (init, svcd, sshd) ---"
    tr -d '\r' <"$LOG" | grep -aE "^(\[init\]|\[svcd\]|sshd:)" | tail -n 40
    echo "--- serial (tail) ---"
    tail -c 2000 "$LOG" | tr -d '\r'
    echo
    exit 1
fi
echo "PASS: sshd on Harland: key login into the home, uname -a, exit status, a pty shell, wrong key and root refused"
exit 0
