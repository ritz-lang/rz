#!/bin/bash
# The same package bytes from Linux and from Indium
# (projects/indium/docs/PACKAGES.md section 8): `rz package` runs on this
# checkout and, in one boot of the dev-box image, on the guest, and every
# package's index and files must be the same but for `built_on`.
#
#   tools/test_package_bytes_boot.sh [PACKAGE...]
#
# The packages are those of projects/indium/reproducible.toml, the list the
# publisher signs Linux builds of; name others to see what differs in them.
# The guest builds each from two trees, a clone at /home/harland/rz
# (tools/work_tree.sh) and a copy of /src/rz under /var, and starts each tree
# with an empty object cache, so a path that gets into the bytes shows.
# projects/indium/tools/package_bytes.py writes the guest's script and
# compares; the packages come off the storage disk with the host's goliath2
# after the power-off.
#
# KVM where QEMU can start under it (tools/accel.sh), else TCG at four times
# the cap; REQUIRE_KVM=1 makes TCG a SKIP (exit 0) instead.
#
# Environment:
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds the boot may take (default 1500; TCG: x4)
#        SMP=N           the guest's CPUs, and its rz's build steps at once
#                        (default 4)
#        KEEP_WORK=DIR   copy the serial log (package_bytes.log) and, when
#                        they differ, every package into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass (or the REQUIRE_KVM skip); 1 a build failed or the bytes
# differ; 2 a usage error; 3 a required tool or input is missing (SETUP
# ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
PACKAGE_BYTES="$PROJECTS_DIR/indium/tools/package_bytes.py"
GUEST_SCRIPT=/etc/package-bytes.rzsh
GUEST_OUT=/var/package-bytes/out

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
case "${1:-}" in -*) echo "usage: $0 [PACKAGE...]" >&2; exit 2 ;; esac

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
PACKAGE_DIRS="$(python3 "$PACKAGE_BYTES" list "$@")" || exit 2

# shellcheck source=SCRIPTDIR/accel.sh
. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT="$(accel_timeout "${BOOT_TIMEOUT:-1500}")"
SMP="${SMP:-4}"
# As test_rz_test_boot.sh: the dev box's memory, for rz's parallel ritz1 steps.
GUEST_MEM=2G

# shellcheck source=SCRIPTDIR/os_out.sh
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# shellcheck source=SCRIPTDIR/work_tree.sh
. "$HARLAND_DIR/tools/work_tree.sh"
work_tree_need_goliath2
# shellcheck source=SCRIPTDIR/guest_reference.sh
. "$HARLAND_DIR/tools/guest_reference.sh"
guest_reference_need

for name in rz rzsh cp rm mkdir ritz1 rllvm rld; do
    [ -f "$INITRAMFS_BIN/$name.elf" ] || { echo "FAIL: not in the packaged image: /bin/$name"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
LOG="$WORK/package_bytes.log"
linux_pid=""
keep() {
    [ -n "${KEEP_WORK:-}" ] || return 0
    mkdir -p "$KEEP_WORK" && cp "$LOG" "$WORK/linux.log" "$KEEP_WORK"/ 2>/dev/null
    [ -d "$WORK/differ" ] && cp -r "$WORK/differ/." "$KEEP_WORK"/
}
trap '[ -n "$linux_pid" ] && kill "$linux_pid" 2>/dev/null && wait "$linux_pid" 2>/dev/null
keep; rm -rf "$WORK"' EXIT

python3 "$PROJECTS_DIR/indium/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/layer" \
    > "$WORK/layer.log" 2>&1
src_rc=$?
if [ "$src_rc" -ne 0 ]; then
    cat "$WORK/layer.log"
    [ "$src_rc" -eq "$EXIT_SETUP" ] && setup_error "src_layer.py could not stage /src/rz"
    echo "FAIL: staging /src/rz failed"
    exit 1
fi

# Linux's packages, from this checkout and an empty object cache, beside the
# boot.
linux_packages() {
    local began=$SECONDS dir
    for dir in $PACKAGE_DIRS; do
        (cd "$ROOT_DIR" && RITZ_CACHE_DIR="$WORK/cache" "$HOST_RZ" package "$dir" -o "$WORK/linux") \
            || { echo "rz package $dir failed"; return 1; }
    done
    echo "built in $(( SECONDS - began )) s"
}
linux_packages > "$WORK/linux.log" 2>&1 &
linux_pid=$!

python3 "$PACKAGE_BYTES" script "$@" > "$WORK/package-bytes.rzsh" || exit 1
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$SHIM:/lib/ritz_start.o" \
    --file "$LINK_SCRIPT:/lib/linker_pie.ld" \
    --file "$WORK/package-bytes.rzsh:$GUEST_SCRIPT" \
    --layer "$WORK/layer/src.tar" \
    --output "$WORK/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
# kfs keeps /var and /home on virtio-blk device 1; device 0 is the ESP the
# firmware boots.
work_tree_disk "$WORK/layer/src.tar" "$WORK/data.img" 4G || exit 1

printf '%s\n' "-- run=/bin/rzsh $GUEST_SCRIPT" > "$WORK/cmdline"
python3 "$HARLAND_DIR/inventory/esp_image.py" build "$WORK/esp.img" --no-readme --label HARLAND \
    --file "EFI/BOOT/BOOTX64.EFI=$LOADER_EFI" \
    --file "harland/kernel.elf=$KERNEL_ELF" \
    --file "harland/initramfs.tar=$WORK/initramfs.tar" \
    --file "harland/cmdline=$WORK/cmdline" >/dev/null || { echo "FAIL: building the ESP image failed"; exit 1; }
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

echo "--- boot: rz package of" $PACKAGE_DIRS "(timeout ${TIMEOUT}s)"
started=$(date +%s)
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp "$SMP" -m "$GUEST_MEM" \
    -display none -vga none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "file=$WORK/esp.img,format=raw,if=none,id=esp" \
    -device virtio-blk-pci,drive=esp,disable-legacy=on,bootindex=0 \
    -drive "file=$WORK/data.img,format=raw,if=none,id=data" \
    -device virtio-blk-pci,drive=data,disable-legacy=on
qrc=$?
echo "boot wall $(( $(date +%s) - started ))s ($ACCEL)"

rc=0
wait "$linux_pid" || { cat "$WORK/linux.log"; echo "FAIL: Linux's rz package failed"; rc=1; }
linux_pid=""
echo "Linux's packages: $(tail -1 "$WORK/linux.log")"
if [ "$qrc" -eq 124 ]; then
    echo "FAIL: the boot did not power off within ${TIMEOUT}s"
    rc=1
elif [ "$qrc" -ne 0 ]; then
    echo "FAIL: QEMU exited $qrc"
    rc=1
fi
if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG"; then
    echo "FAIL: kernel exception or panic on the serial console"
    rc=1
fi
if grep -aqE "\[fault\]|\[oom\]" "$LOG"; then
    echo "FAIL: a process died: $(grep -aE "\[fault\]|\[oom\]" "$LOG" | head -1 | tr -d '\r')"
    rc=1
fi
grep -aqF "[init] run /bin/rzsh exited 0" "$LOG" \
    || { echo "FAIL: init's run mode did not report rzsh's exit 0"; rc=1; }
# An `rz package` that failed is named here; the comparison then finds no
# package of it.
grep -aoE "\[package-bytes\] [a-z]+ [a-z0-9_-]+ [0-9]+" "$LOG"
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 4000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi

"$GOLIATH2" ls "$WORK/data.img" > "$WORK/pool.list" \
    || { echo "FAIL: the storage disk's pool does not list"; exit 1; }
for tree in home src; do
    mkdir -p "$WORK/$tree"
    while read -r path; do
        "$GOLIATH2" cat "$WORK/data.img" "$path" > "$WORK/$tree/$(basename "$path")" \
            || { echo "FAIL: $path does not read from the storage disk"; exit 1; }
    done < <(tr -d ' ' < "$WORK/pool.list" | grep "^$GUEST_OUT/$tree/.*\.rzpkg$")
done

if ! python3 "$PACKAGE_BYTES" compare --linux "$WORK/linux" --guest "$WORK/home" \
        --guest "$WORK/src" "$@"; then
    mkdir -p "$WORK/differ" && cp -r "$WORK/linux" "$WORK/home" "$WORK/src" "$WORK/differ"/
    exit 1
fi
(cd "$WORK/linux" && sha256sum -- *.rzpkg)
echo "PASS: Linux and Indium package the same bytes:" $PACKAGE_DIRS "($ACCEL)"
exit 0
