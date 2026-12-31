#!/usr/bin/env bash
# ltpbench, or the timing of lxk's syscall counter, at the prompt of the
# machine `make shell` boots, typed by harland/tools/ltpbench_session.py.
# This is how the numbers in harland/tools/lx_suites.md ("LTP inside
# `linux`") are taken; no gate runs it.
#
#   tools/ltpbench_boot.sh counter [N] [REPEATS]
#       `linux ~/sysloop N` (default 10000000) REPEATS times (default 3)
#       under the image's lxk and under LXK_BASELINE, an lxk.elf built
#       without the counter, packed as /bin/lxk-nocount.elf.
#   tools/ltpbench_boot.sh bench [LTPBENCH_WORD...]
#       `ltpbench WORD...`, e.g. `--quick`, or none for the whole run.
#
# The machine has SMP CPUs (default 5: CPU 0 and one per guest vCPU) and RAM
# (default 5G: ltpbench's 2048 MiB guest with room for Indium), under KVM.
# /home is HOME_DISK, a qcow2 made at HOME_SIZE (default 20G) when it does
# not exist and kept, so a later `bench --from PHASE` resumes on it.
#
#        SKIP_BUILD=1     consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N   seconds the case may take (default 21600)
#        KEEP_WORK=DIR    serial log, results and argv go there (required)
#        HOME_DISK=F      default KEEP_WORK/home.qcow2
#        OVMF_CODE=F      OVMF firmware (default: search the usual paths)
#        DRY_RUN=1        build the volume and write the argv, boot nothing
#
# Exit: 0 pass; 1 a check or a build failed; 2 usage; 3 a tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"
SYSLOOP="$PROJECTS_DIR/lx/guest/sysloop"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
usage() { echo "usage: $0 counter [N] [REPEATS] | bench [LTPBENCH_WORD...]" >&2; exit 2; }

CASE="${1:-}"
[ $# -gt 0 ] && shift
case "$CASE" in
    counter) WORDS=("${1:-10000000}" "${2:-3}") ;;
    bench) WORDS=("$@") ;;
    *) usage ;;
esac
[ -n "${KEEP_WORK:-}" ] || usage
mkdir -p "$KEEP_WORK" || setup_error "cannot make $KEEP_WORK"
KEEP_WORK="$(cd "$KEEP_WORK" && pwd)"
HOME_DISK="${HOME_DISK:-$KEEP_WORK/home.qcow2}"
SMP="${SMP:-5}"
RAM="${RAM:-5G}"

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
[ -w /dev/kvm ] || setup_error "no KVM: the guest's lx needs the host's VMX or SVM"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
EXTRA=(--file "$SYSLOOP:/share/lx/sysloop")
if [ "$CASE" = counter ]; then
    [ -f "${LXK_BASELINE:-}" ] || setup_error "counter needs LXK_BASELINE, an lxk.elf built without count_syscall"
    EXTRA+=(--file "$LXK_BASELINE:/bin/lxk-nocount.elf")
fi

. "$HARLAND_DIR/tools/qemu_epoll.sh"
. "$HARLAND_DIR/tools/os_out.sh"
. "$SCRIPT_DIR/root_volume.sh"
os_out_build
for f in rzsh linux lx lxk.elf ltpbench; do
    [ -f "$INITRAMFS_BIN/$f.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/$f.elf"; exit 1; }
done
SHELL_CMDLINE="$(make -s --no-print-directory -C "$INDIUM_DIR" print-shell-cmdline)"
[ -n "$SHELL_CMDLINE" ] || setup_error "make print-shell-cmdline gave no command line"
# The minirootfs and /share/linux/ltpbench, as the image carries them.
read -r -a ALPINE_FILE < <(make -s --no-print-directory -C "$INDIUM_DIR" print-alpine-file) \
    || { echo "FAIL: make print-alpine-file: the pinned minirootfs was not fetched or did not match"; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
ESP="$WORK/esp"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    "${ALPINE_FILE[@]}" "${EXTRA[@]}" --output "$ESP.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
root_volume "$ESP" "$SHELL_CMDLINE" "$ESP.tar" && root_volume_image "$ESP" || exit 1
rm -f "$ESP.tar"

if [ ! -f "$HOME_DISK" ]; then
    qemu-img create -q -f qcow2 "$HOME_DISK" "${HOME_SIZE:-20G}" || { echo "FAIL: qemu-img create failed"; exit 1; }
fi
mapfile -t ARGV < <(ACCEL=kvm make -s --no-print-directory -C "$INDIUM_DIR" print-shell-qemu \
    OVMF_CODE="$OVMF_CODE" SHELL_BOOT="$ESP" SHELL_STORAGE="$HOME_DISK" SHELL_RAM="$RAM") \
    || { echo "FAIL: make print-shell-qemu failed"; exit 1; }
[ "${#ARGV[@]}" -gt 0 ] || { echo "FAIL: make print-shell-qemu printed nothing"; exit 1; }
for i in "${!ARGV[@]}"; do
    if [ "${ARGV[$i]}" = "-smp" ]; then ARGV[$((i + 1))]="$SMP"; fi
done
ARGV+=(-display none)
printf '%s\n' "${ARGV[@]}" > "$KEEP_WORK/$CASE.argv"
[ "${DRY_RUN:-0}" = 1 ] && { echo "dry run: $KEEP_WORK/$CASE.argv"; exit 0; }

python3 "$HARLAND_DIR/tools/ltpbench_session.py" "$KEEP_WORK/$CASE.log" "${BOOT_TIMEOUT:-21600}" \
    "$KEEP_WORK/$CASE.json" "$CASE" "${WORDS[@]}" -- "${ARGV[@]}"
