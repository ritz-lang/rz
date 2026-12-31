#!/usr/bin/env bash
# Boot a sealed pool whose key is in the machine's TPM (`goliath2 tpm on`,
# harland docs/FULL_DISK_ENCRYPTION.md, "Unlock by TPM"), into Prism, with
# QEMU's tpm-crb and swtpm as the TPM. Serial and QMP prove each boot
# (tools/fde_session.py):
#
#   enrol             nothing is sealed yet: the passphrase is typed, and the
#                     key is sealed to this boot
#   unattended        the same machine again: the greeter's login with no
#                     prompt and nobody typing
#   changed-kernel    kernel.elf with one byte changed and its size the same:
#                     the TPM keeps the key, the passphrase opens the pool, and the key is sealed to
#                     the new kernel
#   updated-kernel    that kernel again: unattended, as after an update
#   changed-system    the first kernel, and a root pool with the first one's
#                     id and one file more: the TPM keeps the key
#   other-tpm         the first machine's disks beside another TPM: that TPM
#                     refuses, and the passphrase opens the pool
#
# Usage: tools/test_tpm_boot.sh     (or `make -C projects/indium tpm-boot-test`)
#        SKIP_BUILD=1      consume the existing out/<compiler>/<profile>/
#                          image and goliath build
#        BOOT_TIMEOUT=N    seconds to wait for each step (default 120; TCG: x4)
#        KEEP_WORK=DIR     write the serial transcripts (tpm-*.log) into DIR
#        OVMF_CODE=F       OVMF firmware with a TPM 2.0 driver (default: search
#                          the usual paths)
#        SWTPM=F           the TPM emulator (default: swtpm on PATH)
#        GOLIATH2=F        the pool formatter (default goliath's build)
#
# Exit: 0 = every check passed, or a SKIP line that says the boots did not run
# (no swtpm, or a QEMU with no tpm-crb); 1 = a check or the build failed; 3 = a
# required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
HARLAND_TOOLS="$(dirname "$INDIUM_DIR")/harland/tools"
TIMEOUT="${BOOT_TIMEOUT:-120}"
SWTPM="${SWTPM:-swtpm}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
fail() { echo "FAIL: $*"; exit 1; }
skip() { echo "SKIP (tpm): $*; the TPM unlock boots did not run"; exit 0; }

for tool in qemu-system-x86_64 python3 make tar; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
command -v "$SWTPM" >/dev/null || skip "no swtpm on this machine"
qemu-system-x86_64 -device help 2>&1 | grep -q '"tpm-crb"' || skip "this QEMU has no tpm-crb"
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
if [ "${SKIP_BUILD:-0}" != 1 ]; then
    (cd "$ROOT_DIR" && ./rz build goliath) || fail "building goliath2 failed"
fi
GOLIATH2="${GOLIATH2:-$ROOT_DIR/projects/goliath/build/debug/goliath2}"
[ -x "$GOLIATH2" ] || setup_error "goliath2 not built: $GOLIATH2"

WORK="$(mktemp -d)"
# Under /tmp, not $TMPDIR: a gate's TMPDIR overruns a unix socket's 107 bytes.
SOCKS="$(mktemp -d "${SOCK_DIR:-/tmp}/rz_tpm_XXXXXX")"
SWTPM_PID=
stop_tpm() {
    [ -n "$SWTPM_PID" ] || return 0
    kill "$SWTPM_PID" 2>/dev/null
    wait "$SWTPM_PID" 2>/dev/null
    SWTPM_PID=
}
trap 'stop_tpm; rm -rf "$WORK" "$SOCKS"' EXIT
# The transcripts are written straight into KEEP_WORK: the gate SIGKILLs a
# step at its timeout, and no trap runs then. Each verdict is kept beside them
# as tpm*.verdict, which the boot pool prints (projects/ritz/tools/boot_pool.py).
LOGS="${KEEP_WORK:-$WORK}"
mkdir -p "$LOGS"
rm -f "$LOGS"/tpm*.verdict
setup_error() { echo "SETUP ERROR: $*" | tee -a "$LOGS/tpm.verdict" >&2; exit "$EXIT_SETUP"; }
fail() { echo "FAIL: $*" | tee -a "$LOGS/tpm.verdict"; exit 1; }

# The first machine's boot volume, and two that differ from it in one thing.
python3 "$SCRIPT_DIR/prism_art.py" xrgb "$INDIUM_DIR/assets/indium.png" "$WORK/indium.xrgb" >/dev/null \
    || fail "converting the greeter's art failed"
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$WORK/indium.xrgb:/share/indium/indium.xrgb" \
    --file "$INDIUM_DIR/assets/indium-wallpaper.png:/share/indium/indium-wallpaper.png" \
    --output "$WORK/system.tar" >/dev/null || fail "mkinitramfs failed"
WORDS="$(make -s --no-print-directory -C "$INDIUM_DIR" print-unlock-cmdline)"
[ -n "$WORDS" ] || fail "make print-unlock-cmdline failed"
FIRST="$WORK/first"
root_volume "$FIRST" "$WORDS" "$WORK/system.tar" && root_volume_image "$FIRST" || exit 1

# The last byte of an ELF's e_ident is padding, so the kernel runs as before.
KERNEL_CHANGED="$WORK/kernel-changed"
cp -r "$FIRST" "$KERNEL_CHANGED" && ln -s "$FIRST.goliath" "$KERNEL_CHANGED.goliath" \
    && printf 'x' | dd of="$KERNEL_CHANGED/harland/kernel.elf" bs=1 seek=15 conv=notrunc status=none \
    && root_volume_image "$KERNEL_CHANGED" || fail "changing the kernel failed"

# The loader reads nothing of the root pool: only the kernel can tell.
SYSTEM_CHANGED="$WORK/system-changed"
POOL_ID="$(sed -n 's/.*root=\([0-9a-f]*\).*/\1/p' "$FIRST/harland/cmdline")"
[ -n "$POOL_ID" ] || fail "the boot volume's command line names no root pool"
echo planted > "$WORK/planted"
cp "$WORK/system.tar" "$WORK/changed.tar" && tar -C "$WORK" -rf "$WORK/changed.tar" ./planted \
    && cp "$FIRST.img" "$SYSTEM_CHANGED.img" \
    && "$GOLIATH2" pack "$SYSTEM_CHANGED.goliath" --size 4G --pool-id "$POOL_ID" "$WORK/changed.tar" >/dev/null \
    || fail "changing the system failed"
rm -f "$WORK/system.tar" "$WORK/changed.tar"

# At the small fixed Argon2id cost `make fde-test` uses, so the guest's unlock
# does not depend on this host.
PASSPHRASE="$WORK/passphrase"
python3 -c 'import secrets; print(secrets.token_hex(8))' > "$PASSPHRASE" || fail "no passphrase"
SEALED="$WORK/sealed.raw"
"$GOLIATH2" --passphrase-file "$PASSPHRASE" --kdf-memory-kib 8192 --kdf-passes 1 --kdf-lanes 1 \
    format "$SEALED" --size 512M >/dev/null || fail "goliath2 could not format the sealed pool"
"$GOLIATH2" tpm on "$SEALED" --passphrase-file "$PASSPHRASE" || fail "goliath2 could not turn the TPM on"

# start_tpm DIR: a TPM whose state is DIR, powered on for one boot.
start_tpm() {
    mkdir -p "$1"
    rm -f "$SOCKS/tpm"
    "$SWTPM" socket --tpm2 --tpmstate "dir=$1" --ctrl "type=unixio,path=$SOCKS/tpm" \
        > "$LOGS/tpm-swtpm.log" 2>&1 &
    SWTPM_PID=$!
    for _ in $(seq 100); do
        [ -S "$SOCKS/tpm" ] && return 0
        kill -0 "$SWTPM_PID" 2>/dev/null || break
        sleep 0.1
    done
    setup_error "swtpm did not start: $(tail -n 2 "$LOGS/tpm-swtpm.log")"
}

# boot NAME SESSION VOLUME POOL [TPM]: one fde_session.py boot of VOLUME and
# the sealed pool POOL beside the TPM whose state is TPM, logged to
# tpm-NAME.log, its verdicts to tpm-NAME.verdict. A failure prints the serial
# tail and ends the test.
boot() {
    local name="$1" session="$2" log="$LOGS/tpm-$1.log" verdict="$LOGS/tpm-$1.verdict" wait="$TIMEOUT" rc
    mapfile -t MACHINE < <(make -s --no-print-directory -C "$INDIUM_DIR" print-fde-qemu \
        OVMF_CODE="$OVMF_CODE" FDE_BOOT="$3" FDE_VOLUME="$4" FDE_QMP="$SOCKS/qmp")
    [ "${#MACHINE[@]}" -gt 0 ] || fail "make print-fde-qemu gave no machine"
    MODE=TCG
    for word in "${MACHINE[@]}"; do
        if [ "$word" = kvm ]; then MODE=KVM; fi
    done
    [ "$MODE" = KVM ] || wait=$((TIMEOUT * 4))
    echo "--- boot: $name ($MODE)"
    start_tpm "${5:-$WORK/tpm}"
    python3 -u "$SCRIPT_DIR/fde_session.py" "$session" --sealed --log "$log" \
        --serial "$SOCKS/con" --qmp "$SOCKS/qmp" --timeout "$wait" \
        --passphrase-file "$PASSPHRASE" --kernel-elf "$KERNEL_ELF" -- "${MACHINE[@]}" \
        -chardev "socket,id=tpm-link,path=$SOCKS/tpm" -tpmdev emulator,id=tpm,chardev=tpm-link \
        -device tpm-crb,tpmdev=tpm -display none -no-reboot 2>&1 | tee "$verdict"
    rc=${PIPESTATUS[0]}
    stop_tpm
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    bash "$HARLAND_TOOLS/kernel_complaints.sh" "$log" 2>&1 | tee -a "$verdict"
    [ "${PIPESTATUS[0]}" -eq 0 ] || rc=1
    root_volume_booted "$log" 2>&1 | tee -a "$verdict"
    [ "${PIPESTATUS[0]}" -eq 0 ] || rc=1
    if [ "$rc" -ne 0 ]; then
        echo "----- serial tail ($name) -----"
        tail -c 2000 "$log" 2>/dev/null | tr -d '\r'
        echo
        echo "-----------------------"
        exit 1
    fi
}

boot enrol enrol "$FIRST" "$SEALED"
# A refused boot seals the key to itself, so each starts from this copy.
cp --sparse=always "$SEALED" "$WORK/enrolled.raw" || fail "could not copy the sealed pool"
boot unattended unattended "$FIRST" "$SEALED"
boot changed-kernel changed "$KERNEL_CHANGED" "$SEALED"
boot updated-kernel unattended "$KERNEL_CHANGED" "$SEALED"
cp --sparse=always "$WORK/enrolled.raw" "$SEALED" || fail "could not copy the sealed pool"
boot changed-system changed "$SYSTEM_CHANGED" "$SEALED"
boot other-tpm stolen "$FIRST" "$WORK/enrolled.raw" "$WORK/other-tpm"

echo "PASS: a sealed pool boots to the greeter with nobody typing, and a changed kernel, a changed system or another TPM asks for the passphrase ($MODE)"
