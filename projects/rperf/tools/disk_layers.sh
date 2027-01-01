#!/usr/bin/env bash
# Measure Indium's disk a layer at a time: boot the shell image once per
# layer, run /bin/diskperf on the storage pool (/var) from rzsh, and print
# its lines, a workload each with MB/s and ops/s and, under it, what the
# block driver was asked for and how long it took (/sys/storage/io).
#
#   pool        a Goliath pool on a plain disk, virtio-blk
#   fde         the same pool on an encrypted volume (ChaCha20 under it),
#               unlocked with its passphrase, virtio-blk
#   pool-nvme   the plain disk as an NVMe namespace
#   fde-nvme    the encrypted volume as an NVMe namespace
#   home        an account's home on the plain disk: a dataset whose records
#               Goliath seals under the account's key (ChaCha20-Poly1305), measured
#               from a login's session, which also builds a package there
#               with the image's toolchain and reports the seconds it took.
#               A session does not see /sys/storage/io: no device lines.
#   service     the pool on a plain virtio-blk disk served by goliathd, a
#               process, through the kernel's proxy: test_goliathd_boot.sh's
#               machine, with diskperf and storeprobe run by its checker.
#               The device lines are goliathd's /sys/storage/goliathd/io.
#   linux       the Linux diskperf on this host, in the directory the disk
#               images are in: the same workloads on a file system that is
#               not ours, for scale. It is the host's kernel, not a guest's.
#
# A layer's `device` lines are the block driver's share: bytes over seconds
# is the raw device's MB/s, calls over seconds its requests a second. What
# is left of a workload's time is Goliath, and on `fde` the crypt layer.
#
# The machines are print-shell-qemu's and print-fde-qemu's, the ones the
# boot tests use, with the storage disk replaced by a raw image of DISK_SIZE
# in WORK_DIR; `home` boots test_login_boot.sh's image and machine. Each
# layer starts from a fresh image.
#
#   bash projects/rperf/tools/disk_layers.sh [LAYER...]     (default: all)
#   SKIP_BUILD=1          consume the existing out/<compiler>/<profile>/ image
#                         and the cryptosec, rperf and authd builds
#   BENCH="ARGS"          diskperf's arguments (default "--size 256M --files 500
#                         --sync-ops 64"; `diskperf --help` lists them)
#   PROFILE=1             run diskperf under /bin/prof: each transcript then
#                         holds the kernel's samples, for
#                         `rprof out/<compiler>/<profile>/harland.elf LOG --base 0`
#                         (harland docs/PROFILING.md). The run is slower.
#   DISK_SIZE=N           the storage disk (default 2G)
#   DISK_MEM=N            the guest's memory (default the machine's)
#   WORK_DIR=DIR          where the images go (default `mktemp -d`'s directory,
#                         removed afterwards): a tmpfs takes the host's disk
#                         out of the numbers
#   KEEP_WORK=DIR         write the serial transcripts (disk-LAYER.log) there
#   BOOT_TIMEOUT=N        seconds each boot step may take (default 120; TCG: x4)
#   BENCH_TIMEOUT=N       seconds diskperf may take (default 1800)
#
# Exit: 0 = every layer ran; 1 = a layer or the build failed; 2 = usage;
# 3 = a required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RPERF_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS="$(dirname "$RPERF_DIR")"
INDIUM_DIR="$PROJECTS/indium"
HARLAND_TOOLS="$PROJECTS/harland/tools"
TIMEOUT="${BOOT_TIMEOUT:-120}"
BENCH="${BENCH:---size 256M --files 500 --sync-ops 64}"
DISK_SIZE="${DISK_SIZE:-2G}"
ALL_LAYERS=(pool fde pool-nvme fde-nvme home service linux)

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
fail() { echo "FAIL: $*"; exit 1; }

LAYERS=("$@")
[ "${#LAYERS[@]}" -gt 0 ] || LAYERS=("${ALL_LAYERS[@]}")
for layer in "${LAYERS[@]}"; do
    case "$layer" in
        pool|fde|pool-nvme|fde-nvme|home|service|linux) ;;
        *) echo "usage: disk_layers.sh [${ALL_LAYERS[*]}]" >&2; exit 2 ;;
    esac
done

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
. "$HARLAND_TOOLS/qemu_epoll.sh"
. "$HARLAND_TOOLS/os_out.sh"
. "$INDIUM_DIR/tools/root_volume.sh"
os_out_build
if [ "${SKIP_BUILD:-0}" != 1 ]; then
    (cd "$ROOT_DIR" && ./rz build cryptosec && ./rz build rperf && ./rz build authd) \
        || fail "building cryptosec's fde_format, rperf's diskperf and authd's adduser failed"
fi

indium_make() { make -s --no-print-directory -C "$INDIUM_DIR" "$@"; }

if [ -n "${WORK_DIR:-}" ]; then
    mkdir -p "$WORK_DIR" || fail "cannot make $WORK_DIR"
    WORK="$(mktemp -d "$WORK_DIR/disk_layers_XXXXXX")"
else
    WORK="$(mktemp -d)"
fi
# Under /tmp, not $TMPDIR: a gate's TMPDIR overruns a unix socket's 107 bytes.
SOCKS="$(mktemp -d "${SOCK_DIR:-/tmp}/rz_dsk_XXXXXX")"
trap 'rm -rf "$WORK" "$SOCKS"' EXIT
LOGS="${KEEP_WORK:-$WORK}"
mkdir -p "$LOGS"

ESP="$WORK/esp"
SHELL_CMDLINE="$(indium_make print-shell-cmdline)"
[ -n "$SHELL_CMDLINE" ] || fail "make print-shell-cmdline failed"
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/system.tar" >/dev/null || fail "mkinitramfs failed"
root_volume "$ESP" "$SHELL_CMDLINE" "$WORK/system.tar" && root_volume_image "$ESP" || exit 1
rm -f "$WORK/system.tar"

PASSPHRASE="$WORK/fde/passphrase"
SEALED="$WORK/fde/storage-test.raw"
DISK="$WORK/storage.raw"
QMP="$SOCKS/qmp"

# machine KIND BUS: QEMU, the gate's machine of KIND (shell or fde) with
# $DISK as its storage disk on BUS (virtio or nvme).
machine() {
    local kind="$1" bus="$2" word
    local -a words
    if [ "$kind" = fde ]; then
        mapfile -t words < <(indium_make print-fde-qemu OVMF_CODE="$OVMF_CODE" \
            FDE_BOOT="$ESP" FDE_VOLUME="$DISK" FDE_QMP="$QMP")
    else
        mapfile -t words < <(indium_make print-shell-qemu OVMF_CODE="$OVMF_CODE" \
            SHELL_BOOT="$ESP" SHELL_STORAGE="$DISK")
        words+=(-qmp "unix:$QMP,server=on,wait=off")
    fi
    [ "${#words[@]}" -gt 0 ] || fail "make print-$kind-qemu gave no machine"
    QEMU=()
    for word in "${words[@]}"; do
        case "$word" in
            file=*,id=storage) word="file=$DISK,format=raw,if=none,id=storage" ;;
            virtio-blk-pci,drive=storage)
                if [ "$bus" = nvme ]; then word="nvme,drive=storage,serial=diskperf"; fi ;;
        esac
        QEMU+=("$word")
    done
    if [ -n "${DISK_MEM:-}" ]; then QEMU+=(-m "$DISK_MEM"); fi
    QEMU+=(-display none -no-reboot)
}

# guest LAYER KIND BUS: one boot, diskperf's lines on stdout.
guest() {
    local layer="$1" kind="$2" bus="$3" log="$LOGS/disk-$1.log" rc
    local -a unlock=() profile=()
    if [ "${PROFILE:-0}" = 1 ]; then profile=(--profile); fi
    rm -f "$DISK"
    if [ "$kind" = fde ]; then
        rm -rf "$WORK/fde"
        indium_make fde-test FDE_DIR="$WORK/fde" FDE_TEST_PASSPHRASE="$PASSPHRASE" \
            FDE_SIZE="$DISK_SIZE" ${FDE_FORMAT:+FDE_FORMAT="$FDE_FORMAT"} >/dev/null \
            || fail "make fde-test failed"
        mv "$SEALED" "$DISK" || fail "no encrypted volume at $SEALED"
        unlock=(--passphrase-file "$PASSPHRASE")
    else
        qemu-img create -q -f raw "$DISK" "$DISK_SIZE" || fail "qemu-img create failed"
    fi
    machine "$kind" "$bus"
    python3 "$SCRIPT_DIR/disk_session.py" "$layer" --log "$log" --serial "$SOCKS/con" \
        --qmp "$QMP" --timeout "$TIMEOUT" --bench-timeout "${BENCH_TIMEOUT:-1800}" \
        --bench "$BENCH" "${profile[@]}" "${unlock[@]}" -- "${QEMU[@]}" | grep -v '^PASS: '
    rc="${PIPESTATUS[0]}"
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    bash "$HARLAND_TOOLS/kernel_complaints.sh" "$log" || rc=1
    if [ "$rc" -ne 0 ]; then
        echo "----- serial tail ($layer) -----"
        tail -c 2000 "$log" 2>/dev/null | tr -d '\r'
        echo
        fail "the $layer layer did not finish"
    fi
}

# The account `home` logs in as, its password its name: test_login_boot.sh's.
ACCOUNT=harland
ADMIN=operator

# login_image: $WORK/login.img, an ESP that boots to `login: ` with
# $ACCOUNT's account, the dev box's toolchain and /src/rz.
login_image() {
    local adduser="$PROJECTS/authd/build/debug/adduser"
    local start="$PROJECTS/ritz/runtime/ritz_start.harland.x86_64.o"
    local script="$PROJECTS/ritz/runtime/harland/linker_pie.ld"
    [ -x "$adduser" ] || fail "not built: $adduser (./rz build authd)"
    mkdir -p "$WORK/authd"
    printf '%s\n' "$ADMIN-pw" | "$adduser" --store "$WORK/authd" --admin "$ADMIN" >/dev/null \
        || fail "adduser could not make the $ADMIN account"
    printf '%s\n' "$ACCOUNT" "$ADMIN-pw" \
        | "$adduser" --store "$WORK/authd" --as "$ADMIN" "$ACCOUNT" >/dev/null \
        || fail "adduser could not make the $ACCOUNT account"
    python3 "$INDIUM_DIR/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/src" \
        > "$WORK/src.log" 2>&1 || { cat "$WORK/src.log"; fail "staging /src/rz failed"; }
    python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
        --dir "$WORK/authd:/etc/authd" \
        --file "$start:/lib/ritz_start.o" \
        --file "$script:/lib/linker_pie.ld" \
        --layer "$WORK/src/src.tar" \
        --output "$WORK/login.tar" >/dev/null || fail "mkinitramfs failed"
    printf '%s\n' "-- mode=login" > "$WORK/login.cmdline"
    python3 "$PROJECTS/harland/inventory/esp_image.py" build "$WORK/login.img" --no-readme \
        --label HARLAND \
        --file "EFI/BOOT/BOOTX64.EFI=$LOADER_EFI" \
        --file "harland/kernel.elf=$KERNEL_ELF" \
        --file "harland/initramfs.tar=$WORK/login.tar" \
        --file "harland/cmdline=$WORK/login.cmdline" >/dev/null \
        || fail "building the login ESP image failed"
    rm -rf "$WORK/login.tar" "$WORK/src"
}

# One login boot on a blank disk: diskperf in $ACCOUNT's home, then a build.
home() {
    local log="$LOGS/disk-home.log" rc
    local -a profile=()
    if [ "${PROFILE:-0}" = 1 ]; then profile=(--profile); fi
    login_image
    rm -f "$DISK"
    qemu-img create -q -f raw "$DISK" "$DISK_SIZE" || fail "qemu-img create failed"
    . "$HARLAND_TOOLS/accel.sh"
    accel_setup >/dev/null
    QEMU=(qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m "${DISK_MEM:-2G}"
        -display none -no-reboot -monitor none
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE"
        -drive "file=$WORK/login.img,format=raw,if=none,id=esp"
        -device virtio-blk-pci,drive=esp,disable-legacy=on,bootindex=0
        -device virtio-blk-pci,drive=storage
        -drive "file=$DISK,format=raw,if=none,id=storage")
    python3 "$SCRIPT_DIR/disk_session.py" home --log "$log" --serial "$SOCKS/con" \
        --timeout "$TIMEOUT" --bench-timeout "${BENCH_TIMEOUT:-1800}" --bench "$BENCH" \
        --login "$ACCOUNT:$ACCOUNT" --build "${profile[@]}" -- "${QEMU[@]}"
    rc=$?
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    bash "$HARLAND_TOOLS/kernel_complaints.sh" "$log" || rc=1
    if [ "$rc" -ne 0 ]; then
        echo "----- serial tail (home) -----"
        tail -c 2000 "$log" 2>/dev/null | tr -d '\r'
        echo
        fail "the home layer did not finish"
    fi
}

# One boot of test_goliathd_boot.sh: the pool served by goliathd, with
# BENCH as diskperf's arguments and DISK_SIZE as the service disk.
service() {
    local mib
    mib="$(python3 -c 'import sys; n = sys.argv[1]; u = {"K": 1 / 1024, "M": 1, "G": 1024, "T": 1 << 20}; print(int(float(n[:-1]) * u[n[-1].upper()]) if n[-1].isalpha() else int(n) >> 20)' "$DISK_SIZE")" \
        || fail "DISK_SIZE $DISK_SIZE is not a size"
    BENCH="$BENCH" DISK_MIB="$mib" SKIP_BUILD=1 KEEP_WORK="$LOGS" WORK_DIR="$WORK" \
        BOOT_TIMEOUT="$((TIMEOUT + ${BENCH_TIMEOUT:-1800}))" \
        bash "$HARLAND_TOOLS/test_goliathd_boot.sh" | grep -v '^PASS: '
    case "${PIPESTATUS[0]}" in
        0) ;;
        "$EXIT_SETUP") setup_error "the goliathd boot could not start" ;;
        *) fail "the service layer did not finish" ;;
    esac
}

# The Linux diskperf beside the images.
host() {
    local tool="$RPERF_DIR/build/debug/diskperf"
    [ -x "$tool" ] || fail "not built: $tool (./rz build rperf)"
    mkdir -p "$WORK/host"
    # shellcheck disable=SC2086 # BENCH is words
    "$tool" "$WORK/host" --label linux $BENCH || fail "the Linux diskperf failed"
}

MODE=TCG
machine shell virtio
for word in "${QEMU[@]}"; do
    if [ "$word" = kvm ]; then MODE=KVM; fi
done
if [ "$MODE" = TCG ]; then TIMEOUT=$((TIMEOUT * 4)); fi
echo "boot: $MODE, disk $DISK_SIZE in $WORK, diskperf $BENCH"

for layer in "${LAYERS[@]}"; do
    echo "--- $layer"
    case "$layer" in
        pool) guest pool shell virtio ;;
        fde) guest fde fde virtio ;;
        pool-nvme) guest pool-nvme shell nvme ;;
        fde-nvme) guest fde-nvme fde nvme ;;
        home) home ;;
        service) service ;;
        linux) host ;;
    esac
done
echo "PASS: diskperf ran on every layer asked for: ${LAYERS[*]} ($MODE)"
