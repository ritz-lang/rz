#!/bin/bash
# Boot the Indium image on Harland and prove the shipped `/bin/ssh`: a
# handshake and a command round-trip against a hermetic sshd over TCP, and a
# prismterm running the same binary.
#
# The image is the real one (projects/indium/tools/indium_build.py): every
# package's `target_os = "harland"` bin ships at /bin/<name>, so ssh's
# `ssh.harland` bin is /bin/ssh. A throwaway OpenSSH sshd runs on the host
# (the harness's own hermetic server: loopback only, generated keys, no PAM),
# reached from the guest at QEMU's slirp gateway 10.0.2.2. The user key whose
# public half sshd authorizes is packed at /keys/id_ed25519: it is the
# client's `-i` path (docs/DESIGN.md section 2). The known_hosts of
# /home/guest (the run= boots' HOME) and of /home/harland (the Prism
# session's) names the server's host key for [10.0.2.2]:PORT, and
# /home/guest/.ssh/known_hosts_changed names another key (the user key's
# public half) for the same host.
#
# Five boots share that image and server:
#
#   run    the ESP's harland/cmdline is
#          `-- run=/bin/env HOME=/home/guest /bin/ssh -i /keys/id_ed25519
#          -p PORT -l USER 10.0.2.2 id`: init's run= gives no HOME, and
#          ssh reads its known_hosts there. The remote `id` prints a `uid=`
#          line on COM1 and init reports `[init] run /bin/env exited 0`,
#          which is ssh's own status. This is the transport, userauth
#          and connection layers end to end against a real server.
#
#   exec   `-- run=/test/ssh_exec PORT USER` (harland/tier1's ssh_exec): a
#          program opens ssh.harland.exec channels with `~` at /home/guest.
#          A command given GIT_PROTOCOL echoes it and its stdin and exits 7,
#          and both must round-trip; the same login against an empty
#          known_hosts and against known_hosts_changed must each be refused
#          for the host key. init reports `[init] run /test/ssh_exec exited 0`
#          after its `[ssh_exec] PASS`.
#
#   scp    `-- run=/test/scp_roundtrip PORT USER REMOTE` (harland/tier1's
#          scp_roundtrip): the shipped /bin/scp, with HOME=/home/guest so
#          the host key is checked against its known_hosts, uploads /keys/id_ed25519 to a
#          file on the host, downloads it back and compares the bytes, and a
#          download of a path the host lacks exits 1. The host compares the
#          uploaded file with the key. init reports
#          `[init] run /test/scp_roundtrip exited 0` after its
#          `[scp_roundtrip] PASS`.
#
#   idle   `-- run=/test/ssh_idle PORT USER` (harland/tier1's ssh_idle):
#          /bin/ssh on a pty, idle at the password prompt and then idle in
#          an interactive shell, must each time run under a tenth of a
#          5 s stretch by its /sys/proc/<pid>/cpu_ns. A client that polls
#          instead of parking until the socket or the keyboard has input
#          pins a CPU there. init reports `[init] run /test/ssh_idle exited 0`
#          after its `[ssh_idle] PASS`.
#
#   prism  `-- mode=prism`, driven by indium's tools/prism_session.py --ssh:
#          the login, then a prismterm pipes `echo piped42` into /bin/ssh
#          running `tr a-z A-Z; id`, and the screen must show `PIPED42` (the
#          remote command read ssh's stdin), the remote `uid=` line and
#          `SSHOK=0`; the same
#          login with no command is an interactive shell on a pty: a typed
#          `echo SHELL$((6*7)) $(tty)` must show `SHELL42 /dev/pts/N`
#          (`SHELL42 not a tty` where the harness reports `PTY no`: a
#          non-root sshd that cannot give a pty away refuses pty-req), and
#          `exit` must return to rzsh with `SSHSHELL=0`; a login with no key reaches the
#          password prompt, two wrong passwords are refused and Ctrl-C
#          cancels the third, ending
#          `Permission denied (...)` and `SSHFAIL=255`. The Ctrl-C is a byte
#          to the client's raw-mode prompt, as a prismterm delivers it.
#
# Usage: tools/test_ssh_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds a boot may take (default 600)
#        KEEP_WORK=DIR   copy each boot's serial log, screens and sshd log
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing;
#       77 OpenSSH is absent (SKIP: the reason is printed, never a pass).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SSH_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$SSH_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
HARNESS="$SSH_DIR/test/harness/harness.py"
TIMEOUT="${BOOT_TIMEOUT:-600}"
GOP_WIDTH="${GOP_WIDTH:-1600}"
GOP_HEIGHT="${GOP_HEIGHT:-900}"
# The NIC line of test_prism_boot.sh / test_msix_boot.sh: the device behind
# the IOMMU, which is what makes the kernel give the frame seat to /bin/netd.
NIC_DEV="virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on"

EXIT_SETUP=3
EXIT_SKIP=77
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
if [ -z "${ACCEL:-}" ]; then
    . "$PROJECTS_DIR/harland/tools/accel.sh"
    detect_accel
fi

WORK="$(mktemp -d)"
SSHD_PID=""
cleanup() {
    if [ -n "$SSHD_PID" ]; then
        kill -TERM "$SSHD_PID" 2>/dev/null
        wait "$SSHD_PID" 2>/dev/null
    fi
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        for f in "$WORK"/*.log "$WORK"/*.out "$WORK"/*.err; do
            [ -e "$f" ] && cp "$f" "$KEEP_WORK"/
        done
        for d in run prism; do
            [ -d "$WORK/$d" ] && cp -r "$WORK/$d" "$KEEP_WORK"/
        done
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

# The hermetic sshd. `serve` prints PORT/KEY/USER/READY once it listens;
# exit 77 is OpenSSH absent, which is a SKIP and never a pass.
mkdir -p "$WORK/sshd"
python3 -I "$HARNESS" serve --workdir "$WORK/sshd" \
    >"$WORK/sshd.out" 2>"$WORK/sshd.err" &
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
        echo "FAIL: the hermetic sshd did not start" >&2
        cat "$WORK/sshd.out" "$WORK/sshd.err" >&2
        exit 1
    fi
    sleep 0.1
done
if ! grep -q '^READY' "$WORK/sshd.out" 2>/dev/null; then
    echo "FAIL: the hermetic sshd did not report READY" >&2
    cat "$WORK/sshd.out" "$WORK/sshd.err" >&2
    exit 1
fi
SSH_PORT="$(awk '/^PORT /{print $2; exit}' "$WORK/sshd.out")"
SSH_KEY="$(awk '/^KEY /{print $2; exit}' "$WORK/sshd.out")"
SSH_USER="$(awk '/^USER /{print $2; exit}' "$WORK/sshd.out")"
# Whether this host lets the non-root sshd give a session a pty; where it
# cannot, the server refuses pty-req and the shell runs on a pipe.
SSH_PTY="$(awk '/^PTY /{print $2; exit}' "$WORK/sshd.out")"
[ -f "$SSH_KEY" ] || { echo "FAIL: sshd named no key file: '$SSH_KEY'"; exit 1; }

# The OS image in out/<compiler>/<profile>/, built once per compiler per
# gate by indium/tools/build_os.sh and consumed read-only here.
. "$PROJECTS_DIR/harland/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/ssh.elf" "$INITRAMFS_BIN/scp.elf" "$INITRAMFS_BIN/prism_session.elf" \
         "$INITRAMFS_TEST/ssh_idle.elf" "$INITRAMFS_TEST/scp_roundtrip.elf" \
         "$INITRAMFS_TEST/ssh_exec.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

# The guest's known_hosts: the server's host key, and for the refusal the
# user key's public half under the same host name.
HOST_PUB="$WORK/sshd/host_ed25519.pub"
[ -f "$HOST_PUB" ] || { echo "FAIL: sshd's host key has no public half: $HOST_PUB"; exit 1; }
awk -v host="[10.0.2.2]:$SSH_PORT" '{print host, $1, $2}' "$HOST_PUB" > "$WORK/known_hosts"
awk -v host="[10.0.2.2]:$SSH_PORT" '{print host, $1, $2}' "$SSH_KEY.pub" > "$WORK/known_hosts_changed"

# The image with the identity key at /keys/id_ed25519, the guest's
# known_hosts, and the splash the prism session draws (test_prism_boot.sh
# packs it the same way).
INDIUM_DIR="$PROJECTS_DIR/indium"
python3 "$INDIUM_DIR/tools/prism_art.py" xrgb "$INDIUM_DIR/assets/indium.png" "$WORK/indium.xrgb" \
    || { echo "FAIL: the splash art did not convert"; exit 1; }
python3 "$PROJECTS_DIR/harland/tools/mkinitramfs.py" \
    --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$SSH_KEY:/keys/id_ed25519" \
    --file "$WORK/known_hosts:/home/guest/.ssh/known_hosts" \
    --file "$WORK/known_hosts:/home/harland/.ssh/known_hosts" \
    --file "$WORK/known_hosts_changed:/home/guest/.ssh/known_hosts_changed" \
    --file "$WORK/indium.xrgb:/usr/share/indium/indium.xrgb" \
    --output "$WORK/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
cp "$WORK/initramfs.tar" "$WORK/esp/harland/initramfs.tar"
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

SSH_COMMAND="-i /keys/id_ed25519 -p $SSH_PORT -l $SSH_USER 10.0.2.2 id"
rc=0

# --- boot 1: init runs /bin/ssh as the boot's one job ---------------------
printf '%s\n' "-- run=/bin/env HOME=/home/guest /bin/ssh $SSH_COMMAND" > "$WORK/esp/harland/cmdline"
RUN_LOG="$WORK/run.log"
echo "--- boot: run /bin/ssh $SSH_COMMAND"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none -cpu Haswell-v1 -smp 4 -m 2G \
    -machine q35,kernel-irqchip=split -accel "$ACCEL" \
    -device intel-iommu,intremap=on,eim=on \
    -device "$NIC_DEV" -netdev user,id=net0 \
    -display none -no-reboot -monitor none \
    -serial "file:$RUN_LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" >"$WORK/qemu-run.err" 2>&1
qrc=$?
run_fail() { echo "FAIL (run): $*" >&2; rc=1; }
grep -aqF '[init] run /bin/env exited 0' "$RUN_LOG" \
    || run_fail "init did not report /bin/ssh's exit 0"
grep -aq 'uid=' "$RUN_LOG" \
    || run_fail "the remote command printed no uid= (no command round-trip)"
grep -aqE 'KERNEL PANIC|!!! EXCEPTION !!!' "$RUN_LOG" \
    && run_fail "kernel exception or panic on the serial console"
grep -aqF '[fault]' "$RUN_LOG" && run_fail "a process faulted"
if [ "$qrc" -eq 124 ]; then run_fail "the boot did not power off within ${TIMEOUT}s"; fi
if [ "$qrc" -ne 0 ]; then run_fail "QEMU exited $qrc"; fi
if [ "$rc" -eq 0 ]; then
    echo "PASS (run): /bin/ssh handshake and command round-trip at 10.0.2.2:$SSH_PORT"
fi

# --- boot 2: a program runs remote commands through ssh.harland.exec -----
if [ "$rc" -eq 0 ]; then
    printf '%s\n' "-- run=/test/ssh_exec $SSH_PORT $SSH_USER" > "$WORK/esp/harland/cmdline"
    EXEC_LOG="$WORK/exec.log"
    echo "--- boot: run /test/ssh_exec $SSH_PORT $SSH_USER"
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none -cpu Haswell-v1 -smp 4 -m 2G \
        -machine q35,kernel-irqchip=split -accel "$ACCEL" \
        -device intel-iommu,intremap=on,eim=on \
        -device "$NIC_DEV" -netdev user,id=net0 \
        -display none -no-reboot -monitor none \
        -serial "file:$EXEC_LOG" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" >"$WORK/qemu-exec.err" 2>&1
    qrc=$?
    exec_fail() { echo "FAIL (exec): $*" >&2; rc=1; }
    grep -a '^\[ssh_exec\]' "$EXEC_LOG" | tr -d '\r'
    grep -aqF '[ssh_exec] PASS' "$EXEC_LOG" \
        || exec_fail "ssh_exec did not pass"
    grep -aqF '[init] run /test/ssh_exec exited 0' "$EXEC_LOG" \
        || exec_fail "init did not report /test/ssh_exec's exit 0"
    grep -aqE 'KERNEL PANIC|!!! EXCEPTION !!!' "$EXEC_LOG" \
        && exec_fail "kernel exception or panic on the serial console"
    grep -aqF '[fault]' "$EXEC_LOG" && exec_fail "a process faulted"
    if [ "$qrc" -eq 124 ]; then exec_fail "the boot did not power off within ${TIMEOUT}s"; fi
    if [ "$qrc" -ne 0 ]; then exec_fail "QEMU exited $qrc"; fi
    if [ "$rc" -eq 0 ]; then
        echo "PASS (exec): a remote command's environment, stdin, stdout and exit status round-tripped through ssh.harland.exec, and an unknown and a changed host key were refused"
    else
        echo "----- serial tail (exec) -----"
        tail -c 3000 "$EXEC_LOG" 2>/dev/null | tr -d '\r'
        echo
    fi
fi

# --- boot 3: /bin/scp copies a file each way ------------------------------
if [ "$rc" -eq 0 ]; then
    SCP_REMOTE="$WORK/sshd/scp_uploaded"
    printf '%s\n' "-- run=/test/scp_roundtrip $SSH_PORT $SSH_USER $SCP_REMOTE" > "$WORK/esp/harland/cmdline"
    SCP_LOG="$WORK/scp.log"
    echo "--- boot: run /test/scp_roundtrip $SSH_PORT $SSH_USER $SCP_REMOTE"
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none -cpu Haswell-v1 -smp 4 -m 2G \
        -machine q35,kernel-irqchip=split -accel "$ACCEL" \
        -device intel-iommu,intremap=on,eim=on \
        -device "$NIC_DEV" -netdev user,id=net0 \
        -display none -no-reboot -monitor none \
        -serial "file:$SCP_LOG" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" >"$WORK/qemu-scp.err" 2>&1
    qrc=$?
    scp_fail() { echo "FAIL (scp): $*" >&2; rc=1; }
    grep -a '^\[scp_roundtrip\]' "$SCP_LOG" | tr -d '\r'
    grep -aqF '[scp_roundtrip] PASS' "$SCP_LOG" \
        || scp_fail "scp_roundtrip did not pass"
    grep -aqF '[init] run /test/scp_roundtrip exited 0' "$SCP_LOG" \
        || scp_fail "init did not report /test/scp_roundtrip's exit 0"
    cmp -s "$SSH_KEY" "$SCP_REMOTE" \
        || scp_fail "the file on the host is not the key the guest uploaded"
    grep -aqE 'KERNEL PANIC|!!! EXCEPTION !!!' "$SCP_LOG" \
        && scp_fail "kernel exception or panic on the serial console"
    grep -aqF '[fault]' "$SCP_LOG" && scp_fail "a process faulted"
    if [ "$qrc" -eq 124 ]; then scp_fail "the boot did not power off within ${TIMEOUT}s"; fi
    if [ "$qrc" -ne 0 ]; then scp_fail "QEMU exited $qrc"; fi
    if [ "$rc" -eq 0 ]; then
        echo "PASS (scp): /bin/scp uploaded and downloaded a file at 10.0.2.2:$SSH_PORT and refused a missing one"
    else
        echo "----- serial tail (scp) -----"
        tail -c 3000 "$SCP_LOG" 2>/dev/null | tr -d '\r'
        echo
    fi
fi

# --- boot 4: /bin/ssh idles on a pty without spinning ---------------------
if [ "$rc" -eq 0 ]; then
    printf '%s\n' "-- run=/test/ssh_idle $SSH_PORT $SSH_USER" > "$WORK/esp/harland/cmdline"
    IDLE_LOG="$WORK/idle.log"
    echo "--- boot: run /test/ssh_idle $SSH_PORT $SSH_USER"
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none -cpu Haswell-v1 -smp 4 -m 2G \
        -machine q35,kernel-irqchip=split -accel "$ACCEL" \
        -device intel-iommu,intremap=on,eim=on \
        -device "$NIC_DEV" -netdev user,id=net0 \
        -display none -no-reboot -monitor none \
        -serial "file:$IDLE_LOG" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" >"$WORK/qemu-idle.err" 2>&1
    qrc=$?
    idle_fail() { echo "FAIL (idle): $*" >&2; rc=1; }
    grep -a '^\[ssh_idle\]' "$IDLE_LOG" | tr -d '\r'
    grep -aqF '[ssh_idle] PASS' "$IDLE_LOG" \
        || idle_fail "ssh_idle did not pass"
    grep -aqF '[init] run /test/ssh_idle exited 0' "$IDLE_LOG" \
        || idle_fail "init did not report /test/ssh_idle's exit 0"
    grep -aqE 'KERNEL PANIC|!!! EXCEPTION !!!' "$IDLE_LOG" \
        && idle_fail "kernel exception or panic on the serial console"
    grep -aqF '[fault]' "$IDLE_LOG" && idle_fail "a process faulted"
    if [ "$qrc" -eq 124 ]; then idle_fail "the boot did not power off within ${TIMEOUT}s"; fi
    if [ "$qrc" -ne 0 ]; then idle_fail "QEMU exited $qrc"; fi
    if [ "$rc" -eq 0 ]; then
        echo "PASS (idle): /bin/ssh parked at the password prompt and in an idle shell"
    else
        echo "----- serial tail (idle) -----"
        tail -c 3000 "$IDLE_LOG" 2>/dev/null | tr -d '\r'
        echo
    fi
fi

# --- boot 5: a prismterm runs the same binary ----------------------------
if [ "$rc" -eq 0 ]; then
    printf '%s\n' "-- mode=prism" > "$WORK/esp/harland/cmdline"
    echo "--- boot: prism session, /bin/ssh in the terminal"
    python3 "$PROJECTS_DIR/indium/tools/prism_session.py" watch \
        --qmp "$WORK/prism/qmp.sock" --shots "$WORK/prism" \
        --timeout "$TIMEOUT" --ssh "$SSH_PORT" "$SSH_USER" --ssh-pty "$SSH_PTY" -- \
        qemu-system-x86_64 -audio none -cpu Haswell-v1 -smp 4 -m 2G \
        -machine q35,kernel-irqchip=split -accel "$ACCEL" \
        -device intel-iommu,intremap=on,eim=on \
        -device "$NIC_DEV" -netdev user,id=net0 \
        -device "VGA,edid=on,xres=$GOP_WIDTH,yres=$GOP_HEIGHT" \
        -device "virtio-keyboard-pci,romfile=" \
        -serial none -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        >"$WORK/prism.out" 2>"$WORK/prism.err"
    brc=$?
    cat "$WORK/prism.out"
    [ -s "$WORK/prism.err" ] && cat "$WORK/prism.err" >&2
    for marker in "SSH TERMINAL" "SSH ROUNDTRIP" "SSH SHELL typed" "SSH SHELL exit" "SSH DENIED"; do
        grep -qF "$marker" "$WORK/prism.out" \
            || { echo "FAIL (prism): the session did not report '$marker'" >&2; rc=1; }
    done
    if [ "$brc" -ne 0 ]; then
        echo "FAIL (prism): prism_session.py exited $brc" >&2
        rc=1
    fi
    if [ "$rc" -eq 0 ]; then
        echo "PASS (prism): a prismterm ran /bin/ssh, the piped stdin and a command round-tripped, an interactive shell (remote pty: $SSH_PTY) ran a typed line and exited, and Ctrl-C cancelled a refused login"
    fi
fi

# The server saw exactly the two logins the boots claim.
grep -aq 'Accepted publickey' "$WORK/sshd/sshd.log" \
    || { echo "FAIL: sshd logged no publickey login" >&2; rc=1; }
grep -aq 'Failed password' "$WORK/sshd/sshd.log" \
    || { echo "FAIL: sshd logged no refused password" >&2; rc=1; }

if [ "$rc" -ne 0 ]; then
    echo "----- serial tail (run) -----"
    tail -c 3000 "$RUN_LOG" 2>/dev/null | tr -d '\r'
    echo
    echo "----- sshd log tail -----"
    tail -n 40 "$WORK/sshd/sshd.log" 2>/dev/null
    echo "----------------------------"
fi
exit "$rc"
