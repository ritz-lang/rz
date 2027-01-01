#!/bin/bash
# Boot Harland in mode=login twice on one storage disk and have an account run
# services of its own (projects/harland/docs/SUPERVISOR.md section 22):
# tools/user_services_session.py, which drives both boots, says what each
# checks. The image carries two accounts made on the host by authd's adduser,
# harland and jimmy (each password the name), and an administrator; and in
# /share a system service for harland to install, web, signed by a development
# chain made for this run (tools/pkgkeys.py), which install_approver approves
# as an authority would.
#
#   bash projects/harland/tools/test_user_services_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         write the serial transcripts there
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ADDUSER="$PROJECTS_DIR/authd/build/debug/adduser"
START_OBJECT="$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld"
ACCOUNT=harland
SECOND=jimmy
ADMIN=operator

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
         "$INITRAMFS_BIN/rld.elf" "$INITRAMFS_BIN/sleep.elf" "$INITRAMFS_TEST/install_approver.elf" \
         "$START_OBJECT" "$LINK_SCRIPT" "$ADDUSER"; do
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
python3 "$PROJECTS_DIR/indium/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/src" \
    > "$WORK/src.log" 2>&1
src_rc=$?
if [ "$src_rc" -ne 0 ]; then
    cat "$WORK/src.log"
    [ "$src_rc" -eq "$EXIT_SETUP" ] && setup_error "src_layer.py could not stage /src/rz"
    echo "FAIL: staging /src/rz failed"
    exit 1
fi
INSTALL="$HARLAND_DIR/svc/test/fixtures/services_install"
sha256() { sha256sum "$1" | cut -d' ' -f1; }
python3 "$HARLAND_DIR/tools/pkgkeys.py" dev-root --dir "$WORK/keys" >/dev/null \
    || { echo "FAIL: pkgkeys.py dev-root failed"; exit 1; }
printf 'service = "web"\nsha256 = "%s"\nmanifest = "%s"\n' \
    "$(sha256 "$INITRAMFS_BIN/sleep.elf")" "$(sha256 "$INSTALL/web.toml")" > "$WORK/web.index"
python3 "$HARLAND_DIR/tools/pkgkeys.py" sign-index --cert "$WORK/keys/release.cert" \
    --signer "file:$WORK/keys/release.key" --index "$WORK/web.index" --out "$WORK/web.sig" >/dev/null \
    || { echo "FAIL: pkgkeys.py sign-index failed"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --dir "$WORK/authd:/etc/authd" \
    --file "$START_OBJECT:/lib/ritz_start.o" \
    --file "$LINK_SCRIPT:/lib/linker_pie.ld" \
    --dev-keys "$WORK/keys" \
    --file "$INSTALL/install_approver.toml:/etc/services/install_approver.toml" \
    --file "$INSTALL/web.toml:/share/web.toml" \
    --file "$INITRAMFS_BIN/sleep.elf:/share/web" \
    --file "$WORK/web.sig:/share/web.sig" \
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
    echo "--- serial (svcd, authd, login, session, init) ---"
    tr -d '\r' <"$log" | grep -aE "^(\[init\]|\[svcd\]|authd:|login:|session:|kfs:)" | tail -n 40
    echo "--- serial (tail) ---"
    tail -c 1500 "$log" | tr -d '\r'
    echo
    exit 1
}

for boot in 1 2; do
    echo "=== Boot $boot"
    log="$LOGS/user_services$boot.log"
    python3 "$SCRIPT_DIR/user_services_session.py" "$log" "$TIMEOUT" "$boot" -- "${QEMU[@]}"
    finish "$log" "$?"
done
echo "PASS: an account's own services run on after its logout and start again after a reboot, hold nothing its session does not, and are no other account's to see or stop; and a signed system service runs once its install is approved"
