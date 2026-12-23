#!/bin/bash
# Boot the machine and image `make shell` boots and, from its rzsh prompt,
# make a key with the shipped /bin/ssh-keygen and log in to a host with the
# shipped /bin/ssh.
#
# The machine is `make print-shell-qemu`'s, with a blank storage disk, so
# the console shell has its HOME, /home/harland. The server is a hermetic
# OpenSSH sshd on the host's loopback (test/harness/harness.py serve), which
# QEMU's user network maps to the guest's 10.0.2.2. The image holds no key
# and no known_hosts: tools/ssh_shell_session.py types the commands, hands
# the public key the guest made to the server, and checks each result.
#
#   bash projects/ssh/tools/test_ssh_shell_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial and sshd logs there
#   BOOT_TIMEOUT=N            seconds to wait for each prompt (default 300; TCG: x4)
#   OVMF_CODE=F               OVMF firmware (default: search the usual paths)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR); 77 = OpenSSH is absent (a SKIP, never a pass).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SSH_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$SSH_DIR")"
INDIUM_DIR="$PROJECTS_DIR/indium"
HARLAND_DIR="$PROJECTS_DIR/harland"
HARNESS="$SSH_DIR/test/harness/harness.py"

EXIT_SETUP=3
EXIT_SKIP=77
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

for tool in qemu-system-x86_64 qemu-img python3 make; do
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
. "$HARLAND_DIR/tools/qemu_epoll.sh"

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in init rzsh ssh ssh-keygen; do
    [ -f "$INITRAMFS_BIN/$f.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/$f.elf"; exit 1; }
done

WORK="$(mktemp -d)"
SSHD_PID=""
cleanup() {
    [ -n "$SSHD_PID" ] && kill "$SSHD_PID" 2>/dev/null && wait "$SSHD_PID" 2>/dev/null
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null
        cp "$WORK/sshd/sshd.log" "$KEEP_WORK/ssh_shell_sshd.log" 2>/dev/null
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

# `serve` prints PORT/USER/READY once sshd listens; exit 77 is OpenSSH absent.
mkdir -p "$WORK/sshd"
python3 -I "$HARNESS" serve --workdir "$WORK/sshd" >"$WORK/sshd.out" 2>"$WORK/sshd.err" &
SSHD_PID=$!
for _ in $(seq 1 200); do
    grep -q '^READY' "$WORK/sshd.out" 2>/dev/null && break
    if ! kill -0 "$SSHD_PID" 2>/dev/null; then
        wait "$SSHD_PID"
        rc=$?
        SSHD_PID=""
        if [ "$rc" -eq "$EXIT_SKIP" ]; then
            sed 's/^/SKIP: /' "$WORK/sshd.out"
            exit "$EXIT_SKIP"
        fi
        echo "FAIL: the hermetic sshd did not start"
        cat "$WORK/sshd.out" "$WORK/sshd.err"
        exit 1
    fi
    sleep 0.1
done
grep -q '^READY' "$WORK/sshd.out" || { echo "FAIL: the hermetic sshd did not report READY"; exit 1; }
SSH_PORT="$(awk '/^PORT /{print $2; exit}' "$WORK/sshd.out")"
SSH_USER="$(awk '/^USER /{print $2; exit}' "$WORK/sshd.out")"

# The boot volume. services-log=console puts netd's lease line, which the
# session waits for, on the serial console.
SHELL_CMDLINE="$(make -s --no-print-directory -C "$INDIUM_DIR" print-shell-cmdline)"
[ -n "$SHELL_CMDLINE" ] || setup_error "make print-shell-cmdline gave no command line"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$ESP/harland/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "$SHELL_CMDLINE services-log=console" > "$ESP/harland/cmdline"
python3 "$HARLAND_DIR/inventory/esp_image.py" build "$ESP.img" --no-readme --label HARLAND --dir "$ESP" >/dev/null \
    || { echo "FAIL: building the boot volume failed"; exit 1; }

qemu-img create -q -f qcow2 "$WORK/storage.qcow2" 512M || { echo "FAIL: qemu-img create failed"; exit 1; }
mapfile -t QEMU_ARGV < <(make -s --no-print-directory -C "$INDIUM_DIR" print-shell-qemu \
    OVMF_CODE="$OVMF_CODE" SHELL_BOOT="$ESP" SHELL_STORAGE="$WORK/storage.qcow2")
[ "${#QEMU_ARGV[@]}" -gt 0 ] || { echo "FAIL: make print-shell-qemu printed nothing"; exit 1; }
MODE=tcg
for word in "${QEMU_ARGV[@]}"; do
    if [ "$word" = kvm ]; then MODE=kvm; fi
done
TIMEOUT="${BOOT_TIMEOUT:-300}"
if [ "$MODE" = tcg ]; then
    TIMEOUT=$((TIMEOUT * 4))
fi

SERIAL="$WORK/ssh_shell.log"
echo "=== Boot ($MODE): ssh-keygen and ssh from make shell's prompt, to $SSH_USER@10.0.2.2:$SSH_PORT"
python3 "$SCRIPT_DIR/ssh_shell_session.py" "$SERIAL" "$TIMEOUT" "$SSH_PORT" "$SSH_USER" "$WORK/sshd" -- \
    "${QEMU_ARGV[@]}" -display none -no-reboot
rc=$?

[ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
bash "$HARLAND_DIR/tools/kernel_complaints.sh" "$SERIAL" || rc=1
if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 80 "$SERIAL" 2>/dev/null | tr -d '\r'
    echo "--- sshd ---"
    tail -n 40 "$WORK/sshd/sshd.log" 2>/dev/null
    exit 1
fi
echo "PASS: from the shell image's prompt, ssh-keygen makes a key and ssh logs in with it, records a new host key and refuses an unknown or changed one"
exit 0
