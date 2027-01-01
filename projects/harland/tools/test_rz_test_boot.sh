#!/bin/bash
# `rz test` on Harland: boots of the dev-box image in which init runs the
# guest's own rz on a package's tests, built from the monorepo with the image's
# ritz1 -> rllvm -> rld and run in the guest.
#
#   tools/test_rz_test_boot.sh PACKAGE [PATTERN...] [-k EXPR]
#   tools/test_rz_test_boot.sh --set [LIST]
#   tools/test_rz_test_boot.sh --plan [LIST]
#   tools/test_rz_test_boot.sh --ends
#
# PACKAGE is a directory of the monorepo (projects/ssh); the rest is rz test's
# own: the test files PATTERN names and the tests EXPR selects. With no
# arguments it runs `projects/ssh test_connection`.
#
# --set boots once for each package LIST names, each with a fresh copy of the
# storage disk, and passes when every one does. LIST defaults to
# projects/indium/rz_test_native.list, the packages whose tests pass on
# Harland (projects/indium/docs/ROOM_HOST.md, "The native-passing set"): one
# package a line, `PACKAGE SECS`, SECS the boot's timeout; `#` starts a
# comment. Then it makes the --ends boot too, its row `ends-check`, so the
# gate that runs --set holds rz test's limit and end. --plan checks LIST and
# prints `PACKAGE SECS` a line, booting nothing.
#
# --ends boots once with `-- run=/test/rz_end_check PACKAGE` on the
# work tree's projects/rz/testdata/fixtures/harland-spin, whose one test file
# never returns (tier1/src/rz_end_check.ritz): rz test ends it at
# RITZ_TEST_TIMEOUT, names it failed and runs the next file, and once rz is
# killed while it runs, it ends too. It passes as a PACKAGE boot does, on
# "[init] run /test/rz_end_check exited 0".
#
# The image is the dev box's, as test_selfbuild_boot.sh assembles it: /bin
# and /test from out/<compiler>/<profile>, the runtime's link inputs in /lib,
# and the monorepo at /src/rz (projects/indium/tools/src_layer.py), which is
# read-only. The guest builds in a copy of it on its storage disk, at
# /home/harland/rz (tools/work_tree.sh).
# \harland\cmdline is `-- run=/bin/rz test /home/harland/rz/PACKAGE PATTERN...`, so
# init starts rz, prints "[init] run /bin/rz exited N" and powers off.
#
# A boot passes when rz exits 0, the machine powers off, and no kernel
# exception, panic or fault is on the serial console. The guest's test
# output, rz's per-file lines included, is printed after each boot, and
# --set ends with a line per package, `PASS|FAIL PACKAGE SECONDS`. A guest
# that reset instead (a triple fault logs nothing) fails as that, with its
# registers and scheduler state (reset_watch.py).
#
# KVM where QEMU can start under it (tools/accel.sh), else TCG at four
# times the cap; REQUIRE_KVM=1 makes TCG a SKIP (exit 0) instead.
#
# Environment:
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds a PACKAGE boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log (rz_test.log; under --set,
#                        rz_test.<package>.log each, and rz_test.tsv, a
#                        `package verdict seconds` row each) into DIR; a
#                        guest that reset adds its log's name + .reset.log
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass (or the REQUIRE_KVM skip); 1 a check or a build failed; 2 a
# usage error or a bad LIST; 3 a required tool or input is missing (SETUP
# ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
NATIVE_LIST="$PROJECTS_DIR/indium/rz_test_native.list"
# The package --ends has rz_end_check test, below the work tree.
ENDS_FIXTURE=projects/rz/testdata/fixtures/harland-spin

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
usage() {
    echo "usage: $0 PACKAGE [PATTERN...] [-k EXPR] | --set [LIST] | --plan [LIST] | --ends" >&2
    exit 2
}

# read_list LIST: PACKAGES and TIMEOUTS from LIST, or exit 2 naming the
# first bad line.
PACKAGES=()
TIMEOUTS=()
read_list() {
    local list="$1" n=0 line pkg secs extra
    [ -f "$list" ] || { echo "FAIL: no such list: $list" >&2; exit 2; }
    while IFS= read -r line || [ -n "$line" ]; do
        n=$((n + 1))
        line="${line%%#*}"
        read -r pkg secs extra <<<"$line"
        [ -z "${pkg:-}" ] && continue
        if [ -n "${extra:-}" ] || ! [[ "${secs:-}" =~ ^[1-9][0-9]*$ ]]; then
            echo "FAIL: $list:$n: want \`PACKAGE SECS\`, got: $line" >&2
            exit 2
        fi
        [ -f "$ROOT_DIR/$pkg/ritz.toml" ] \
            || { echo "FAIL: $list:$n: $pkg has no ritz.toml" >&2; exit 2; }
        PACKAGES+=("$pkg")
        TIMEOUTS+=("$secs")
    done <"$list"
    [ "${#PACKAGES[@]}" -gt 0 ] || { echo "FAIL: $list names no package" >&2; exit 2; }
}

MODE=one
case "${1:-}" in
    --set|--plan)
        MODE="${1#--}"
        [ "$#" -le 2 ] || usage
        read_list "${2:-$NATIVE_LIST}"
        set --
        ;;
    --ends)
        MODE=ends
        [ "$#" -eq 1 ] || usage
        set --
        ;;
    -*) usage ;;
    "") set -- projects/ssh test_connection ;;
esac
if [ "$MODE" = plan ]; then
    for i in "${!PACKAGES[@]}"; do echo "${PACKAGES[$i]} ${TIMEOUTS[$i]}"; done
    exit 0
fi
if [ "$MODE" = one ]; then
    PACKAGES=("$1")
    shift
    [ -f "$ROOT_DIR/${PACKAGES[0]}/ritz.toml" ] || usage
fi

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

# shellcheck source=SCRIPTDIR/accel.sh
. "$SCRIPT_DIR/accel.sh"
accel_setup
# As test_selfbuild_boot.sh: the dev box's memory, for rz's parallel ritz1
# steps.
GUEST_MEM=2G

# shellcheck source=SCRIPTDIR/os_out.sh
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# shellcheck source=SCRIPTDIR/work_tree.sh
. "$HARLAND_DIR/tools/work_tree.sh"
work_tree_need_goliath2

for name in rz ritz1 rllvm rld; do
    [ -f "$INITRAMFS_BIN/$name.elf" ] || { echo "FAIL: not in the packaged image: /bin/$name"; exit 1; }
done
if [ "$MODE" = ends ] || [ "$MODE" = set ]; then
    ls "$INITRAMFS_TEST"/rz_end_check* >/dev/null 2>&1 \
        || { echo "FAIL: not in the packaged image: /test/rz_end_check"; exit 1; }
fi
SHIM="$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld"
[ -f "$SHIM" ] || setup_error "runtime shim not built: $SHIM (build the ritz1 Harland ELF first)"
[ -f "$LINK_SCRIPT" ] || setup_error "linker script not found: $LINK_SCRIPT"

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/rz_test*.log "$WORK"/rz_test.tsv "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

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
    --file "$SHIM:/lib/ritz_start.o" \
    --file "$LINK_SCRIPT:/lib/linker_pie.ld" \
    --layer "$WORK/src/src.tar" \
    --output "$WORK/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
VARS_SRC=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then VARS_SRC="$p"; break; fi
done
# kfs keeps /var and /home on virtio-blk device 1, as test_selfbuild_boot.sh
# lays the disks out; device 0 is the ESP the firmware boots. Packed once;
# each boot writes to a copy of its own.
work_tree_disk "$WORK/src/src.tar" "$WORK/data.pristine.img" 1G || exit 1

# ends_boot LOG: the --ends boot, its serial log in LOG; 0 when it passed.
ends_boot() {
    boot_one "rz_end_check" "$(accel_timeout "${BOOT_TIMEOUT:-600}")" "$1" \
        /test/rz_end_check "$WORK_TREE/$ENDS_FIXTURE"
}

# boot_one LABEL TIMEOUT LOG PROGRAM [ARGS...]: one boot in which init runs
# PROGRAM ARGS..., its serial log in LOG. Prints the guest's output and the
# boot's verdict; returns 0 when it passed.
boot_one() {
    local label="$1" timeout="$2" log="$3" program="$4"
    shift 4
    local run="$program${*:+ $*}"
    local vars=() watched=() qrc started watcher ended reset="${log%.log}.reset.log" rc=0
    printf '%s\n' "-- run=$run" > "$WORK/cmdline"
    rm -f "$WORK/esp.img"
    python3 "$HARLAND_DIR/inventory/esp_image.py" build "$WORK/esp.img" --no-readme --label HARLAND \
        --file "EFI/BOOT/BOOTX64.EFI=$LOADER_EFI" \
        --file "harland/kernel.elf=$KERNEL_ELF" \
        --file "harland/initramfs.tar=$WORK/initramfs.tar" \
        --file "harland/cmdline=$WORK/cmdline" >/dev/null || { echo "FAIL: building the ESP image failed"; return 1; }
    if [ -n "$VARS_SRC" ]; then
        cp "$VARS_SRC" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
    fi
    cp --sparse=always "$WORK/data.pristine.img" "$WORK/data.img" \
        || { echo "FAIL: copying the storage disk failed"; return 1; }

    mapfile -t watched < <(python3 "$SCRIPT_DIR/reset_watch.py" --args "$WORK/qmp.sock")
    rm -f "$WORK/qmp.sock"

    echo "--- boot: $run (timeout ${timeout}s)"
    started=$(date +%s)
    python3 "$SCRIPT_DIR/reset_watch.py" "$KERNEL_ELF" "$WORK/qmp.sock" --cpus 4 > "$reset" &
    watcher=$!
    timeout "$timeout" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m "$GUEST_MEM" \
        -display none -vga none "${watched[@]}" -monitor none -serial "file:$log" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "file=$WORK/esp.img,format=raw,if=none,id=esp" \
        -device virtio-blk-pci,drive=esp,disable-legacy=on,bootindex=0 \
        -drive "file=$WORK/data.img,format=raw,if=none,id=data" \
        -device virtio-blk-pci,drive=data,disable-legacy=on
    qrc=$?
    # A QEMU that never started leaves it waiting for the socket.
    [ "$qrc" -eq 0 ] || kill "$watcher" 2>/dev/null
    wait "$watcher" 2>/dev/null
    ended=$?
    [ -s "$reset" ] || rm -f "$reset"
    WALL=$(( $(date +%s) - started ))
    rm -f "$WORK/data.img"

    echo "----- the guest's $label -----"
    sed -n "/\[init\] run ${program//\//\\/}/,\$p" "$log" | tr -d '\r' | grep -av "^\[\(kfs\|exit\|sched\|smp\)\]"
    echo "-------------------------------"

    if [ "$qrc" -eq 124 ]; then
        echo "FAIL: the boot did not power off within ${timeout}s"
        rc=1
    elif [ "$qrc" -ne 0 ]; then
        echo "FAIL: QEMU exited $qrc"
        rc=1
    elif [ "$ended" -eq 1 ]; then
        echo "FAIL: $(cat "$reset")"
        rc=1
    elif [ "$ended" -ne 0 ]; then
        echo "FAIL: QEMU exited 0 with no word that the guest powered off (reset_watch.py exit $ended)"
        rc=1
    fi
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$log"; then
        echo "FAIL: kernel exception or panic on the serial console"
        rc=1
    fi
    if grep -aqF "[fault]" "$log"; then
        echo "FAIL: a process faulted: $(grep -aF "[fault]" "$log" | head -1 | tr -d '\r')"
        rc=1
    fi
    grep -aqF "[init] run $program exited 0" "$log" \
        || { echo "FAIL: init's run mode did not report $program's exit 0"; rc=1; }
    echo "$label: boot wall ${WALL}s ($ACCEL)"
    if [ "$rc" -ne 0 ]; then
        echo "----- serial tail -----"
        tail -c 3000 "$log" | tr -d '\r'
        echo
        echo "-----------------------"
    fi
    return "$rc"
}

if [ "$MODE" = ends ]; then
    ends_boot "$WORK/rz_test.log" || exit 1
    echo "PASS: the guest's rz test ends a spinning test at its limit and when rz is killed ($ACCEL)"
    exit 0
fi

if [ "$MODE" = one ]; then
    boot_one "rz test ${PACKAGES[0]}" "$(accel_timeout "${BOOT_TIMEOUT:-600}")" "$WORK/rz_test.log" \
        /bin/rz test "$WORK_TREE/${PACKAGES[0]}" "$@" || exit 1
    echo "PASS: the guest ran rz test $WORK_TREE/${PACKAGES[0]}${*:+ $*} ($ACCEL)"
    exit 0
fi

failed=0
: > "$WORK/rz_test.tsv"
for i in "${!PACKAGES[@]}"; do
    pkg="${PACKAGES[$i]}"
    verdict=PASS
    boot_one "rz test $pkg" "$(accel_timeout "${TIMEOUTS[$i]}")" "$WORK/rz_test.${pkg//\//_}.log" \
        /bin/rz test "$WORK_TREE/$pkg" || { verdict=FAIL; failed=$((failed + 1)); }
    printf '%s\t%s\t%s\n' "$pkg" "$verdict" "$WALL" >> "$WORK/rz_test.tsv"
done
verdict=PASS
ends_boot "$WORK/rz_test.ends-check.log" || { verdict=FAIL; failed=$((failed + 1)); }
printf '%s\t%s\t%s\n' ends-check "$verdict" "$WALL" >> "$WORK/rz_test.tsv"
echo "----- rz test on Harland, ${#PACKAGES[@]} package(s) ($ACCEL) -----"
while IFS=$'\t' read -r pkg verdict wall; do
    echo "$verdict $pkg ${wall}s"
done < "$WORK/rz_test.tsv"
if [ "$failed" -ne 0 ]; then
    echo "FAIL: $failed of ${#PACKAGES[@]} package(s) and the ends check failed rz test on Harland"
    exit 1
fi
echo "PASS: the guest's rz test passed in all ${#PACKAGES[@]} package(s) and ended a spinning test ($ACCEL)"
exit 0
