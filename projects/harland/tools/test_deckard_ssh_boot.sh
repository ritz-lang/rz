#!/bin/bash
# Boot Harland with a slirp user network and run /bin/deckard in rzsh against
# git over ssh: clone with an ssh:// URL and an scp-like one, commit and push,
# fetch, and an unknown host key refused.
#
# The server is the ssh package's hermetic OpenSSH sshd
# (projects/ssh/test/harness/harness.py serve) on the host's loopback; QEMU's
# user network maps the guest's 10.0.2.2 to it. It authorizes one generated
# key and logs in as the user running this script, whose shell runs
# git-upload-pack and git-receive-pack on a bare repository in this run's
# scratch directory: a slice of this monorepo with a delta, an executable and
# two symlinks, as test_deckard_boot.sh serves over http. The image carries
# the key at /keys/id_ed25519 and the server's host key in the guest's
# known_hosts. tools/deckard_ssh_session.py types the deckard commands and
# checks each against git: the checkouts' SHA-256s and symlinks against git's
# clone, the push by host `git fsck --strict` and the pushed commit's
# diff, modes and author, the fetch by the commit the host made after the
# clone, and the unknown key by ssh's refusal and git's exit code.
#
#   bash projects/harland/tools/test_deckard_ssh_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial and sshd logs there
#   NIC=virtio|e1000e         the NIC (default virtio)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR); 77 = OpenSSH is absent (a SKIP, never a pass).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"
NIC="${NIC:-virtio}"
HARNESS="$PROJECTS_DIR/ssh/test/harness/harness.py"

EXIT_SETUP=3
EXIT_SKIP=77
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v git >/dev/null || setup_error "git not found (the served repository and the reference clone)"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done
. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

# The kernel, loader and staged initramfs are the gate's one OS build,
# consumed read-only.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/deckard.elf" \
         "$INITRAMFS_BIN/sha256sum.elf" "$INITRAMFS_BIN/stat.elf" "$INITRAMFS_BIN/rzsh.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
SSHD_PID=""
cleanup() {
    [ -n "$SSHD_PID" ] && kill "$SSHD_PID" 2>/dev/null && wait "$SSHD_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$WORK"/sshd/sshd.log "$KEEP_WORK"/ 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland" "$WORK/served" "$WORK/sshd"

# The hermetic sshd. `serve` prints PORT/KEY/USER/READY once it listens;
# exit 77 is OpenSSH absent.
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
SSH_KEY="$(awk '/^KEY /{print $2; exit}' "$WORK/sshd.out")"
SSH_USER="$(awk '/^USER /{print $2; exit}' "$WORK/sshd.out")"
[ -f "$SSH_KEY" ] || { echo "FAIL: sshd named no key file: '$SSH_KEY'"; exit 1; }
HOST_PUB="$WORK/sshd/host_ed25519.pub"
[ -f "$HOST_PUB" ] || { echo "FAIL: sshd's host key has no public half: $HOST_PUB"; exit 1; }
awk -v host="[10.0.2.2]:$SSH_PORT" '{print host, $1, $2}' "$HOST_PUB" > "$WORK/known_hosts"

# The served repository, as test_deckard_boot.sh makes it: two commits over
# a slice of this tree, so the pack carries deltas, a mode and two symlinks.
make_repo() {
    export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
    export GIT_AUTHOR_NAME=Boot GIT_AUTHOR_EMAIL=boot@example.com
    export GIT_COMMITTER_NAME=Boot GIT_COMMITTER_EMAIL=boot@example.com
    local src="$WORK/src"
    mkdir -p "$src" &&
    git -C "$ROOT_DIR" archive HEAD projects/deckard/lib/object projects/deckard/docs projects/grab/lib \
        | tar -x -C "$src" &&
    printf '# Agents\n\nThe file CLAUDE.md links to.\n' > "$src/AGENTS.md" &&
    ln -s AGENTS.md "$src/CLAUDE.md" &&
    ln -s projects/grab/lib "$src/grablib" &&
    git -C "$src" init -q -b main &&
    git -C "$src" add -A && git -C "$src" commit -q -m "slice of the monorepo" &&
    printf '\n# edited by the second commit\n' >> "$src/projects/deckard/docs/DESIGN.md" &&
    printf '#!/bin/sh\necho hello\n' > "$src/run.sh" && chmod 755 "$src/run.sh" &&
    git -C "$src" add -A && git -C "$src" commit -q -m "edit a file, add a script" &&
    git clone -q --bare "$src" "$WORK/served/repo.git"
}
make_repo >"$WORK/repo.log" 2>&1 || { echo "FAIL: could not build the served repository"; cat "$WORK/repo.log"; exit 1; }

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$SSH_KEY:/keys/id_ed25519" \
    --file "$WORK/known_hosts:/home/guest/.ssh/known_hosts" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# services-log=console: svcd's netd's lines on the serial log, where the
# session waits for its `[netd] configured` lease line.
printf '%s\n' "-- mode=shell services-log=console" > "$WORK/esp/harland/cmdline"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

case "$NIC" in
    virtio) NIC_DEV="virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" ;;
    e1000e) NIC_DEV="e1000e,netdev=net0,romfile=" ;;
    *) setup_error "NIC must be virtio or e1000e, not '$NIC'" ;;
esac

SERIAL="$WORK/serial.log"
: > "$SERIAL"
echo "=== Boot ($NIC): /bin/deckard against git over ssh at 10.0.2.2:$SSH_PORT as $SSH_USER"
timeout "$TIMEOUT" python3 "$SCRIPT_DIR/deckard_ssh_session.py" \
    "$SERIAL" "$TIMEOUT" "$SSH_PORT" "$SSH_USER" "$WORK/served/repo.git" "$WORK/src" -- \
    qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device "$NIC_DEV" \
    -netdev "user,id=net0"
rc=$?

[ "$rc" -eq 3 ] && setup_error "QEMU could not be started"
grep -aq "KERNEL PANIC\|EXCEPTION" "$SERIAL" && rc=1
# The guest logged in with the key it was given.
grep -q "Accepted publickey" "$WORK/sshd/sshd.log" 2>/dev/null \
    || { echo "FAIL: sshd logged no publickey login"; rc=1; }
if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 100 "$SERIAL" 2>/dev/null
    echo "--- sshd ---"
    tail -n 60 "$WORK/sshd/sshd.log" 2>/dev/null
    exit 1
fi
echo "PASS: /bin/deckard clones (ssh:// and scp-like), fetches, commits and pushes over ssh on Harland, and refuses an unknown host key; host git agrees with every result"
exit 0
