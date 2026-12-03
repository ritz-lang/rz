#!/bin/bash
# Boot the `make -C projects/indium prism` image headless and prove the
# Indium session: splash, a compositor-drawn login under the Indium wordmark
# for harland, then an interactive shell on a pseudo-terminal (AGAST #5115,
# #5303). There is no serial console.
#
# The image is the real one: every Harland [[bin]] (tools/indium_build.py) with
# indium's /bin/init, packed on the ESP as harland/initramfs.tar so
# BOOTX64.EFI hands it to the kernel in BootInfo (AGAST #4253). The ESP's
# harland/cmdline is `make prism`'s, `-- mode=prism`: the loader passes it in
# BootInfo, and init, reading it at /sys/boot/cmdline, starts
# /bin/prism_session and stays alive. The session starts one interactive /bin/rzsh on a pseudo-terminal:
# each key is forwarded as it arrives, so the shell echoes it before Enter,
# `clear` clears the screen, and a full-screen program (buddhafinger) draws
# into the session.
#
# QEMU runs the translating machine of `make prism` / AGAST #5086 (q35, an
# Intel IOMMU, the VirtIO NIC behind it, so netd starts) with `-display none
# -serial none`: no COM1 is exactly what the target asks for, and the screen
# is read back with QMP screendumps through tools/prism_session.py. The VGA
# device advertises a 1600x900 EDID mode (GOP_WIDTH/GOP_HEIGHT); the loader
# walks the firmware's modes and sets the largest direct-colour one within
# 1920x1080 (AGAST #5304), and the session draws its font 1:1 at whatever
# size that is, so the grid is the frame's and not a doubled small grid.
# The driver refuses a frame under 1400x900 (AGAST #5459). A second
# boot attaches `-serial file:...`: Prism mode runs `/bin/rz --version` there,
# so that transcript is the Prism image's rz check (AGAST #5126), and both
# boots print their time-to-first-frame, so the cost of driving COM1 is
# measured, not guessed. A third boot runs the guest-surface scenario:
# `vkcube` splits the screen, `Ctrl-T` swaps the split and resizes the cube,
# and the cube keeps spinning (AGAST #5465). A fourth drives the M3 chord
# set (AGAST #5571): Alt+Enter opens four panes, Alt+Space cycles vsplit ->
# hsplit -> bento -> full -> vsplit, Alt+Tab and Alt+Shift+Tab move the
# accent rim, Alt+0 and Alt+1 switch to desktop 10 and back, and a held
# Alt+Space advances exactly one step. Every chord is proven by reading
# the screendump, not by the boot's exit code.
#
# The M1.5 stage (AGAST #5559) is where the split session lands: `prismd`
# and one fullscreen `prismterm`. Its harness is prism_m1.py — ready-line
# parsing from the serial log, a PPM framebuffer readback decoded to text,
# echo/clear/tab/colour assertions and the second-connection verdict — and
# its selftest runs on every boot. The live phases need #5557's prismterm
# and #5558's init_prism; until those binaries are in the image the boot
# prints `SKIP: waiting on #5557/#5558` rather than passing silently.
#
# Usage: tools/test_prism_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds each boot may take (default 300)
#        KEEP_WORK=DIR   copy each boot's frame (prism-*.ppm) and decoded
#                        screen (prism-*.txt) into DIR
#        PRISM_CMDLINE=S the boot command line (default `-- mode=prism`)
#        OVMF_CODE=F     OVMF firmware to use (default: search the usual paths)
#        GOP_WIDTH=W GOP_HEIGHT=H  the VGA EDID mode (default 1600x900)
#
# Exit: 0 = the session passed; 1 = a phase failed, an unexpected exit, or
#       a build failed; 3 = a required tool is missing: a SETUP ERROR, as
#       test_fbcon_boot.sh.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
TIMEOUT="${BOOT_TIMEOUT:-300}"
PRISM_CMDLINE="${PRISM_CMDLINE:--- mode=prism}"
# The GOP mode QEMU advertises in EDID, the Makefile's default (AGAST #5459).
GOP_WIDTH="${GOP_WIDTH:-1600}"
GOP_HEIGHT="${GOP_HEIGHT:-900}"
# The driver's floor: a smaller frame means firmware's default mode, not
# this boot's requested mode.
GOP_MIN_WIDTH=1400
GOP_MIN_HEIGHT=900

EXIT_SETUP=3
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

# The OS image in out/<compiler>/<profile>/ (AGAST #5062), built once per
# compiler per gate by indium/tools/build_os.sh and consumed read-only here.
. "$PROJECTS_DIR/harland/tools/os_out.sh"
os_out_build

# The NIC line, exactly the Makefile's NET_DEV and test_msix_boot.sh's NIC
# (AGAST #5086): the device behind the IOMMU.
NIC_DEV="virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on"

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/prism_demo.elf" "$INITRAMFS_BIN/prism_session.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
cleanup() {
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        # A boot that failed early leaves some of these unwritten: keep
        # whatever exists, and let a real cp error show.
        for b in no-serial serial vkcube m1 chords; do
            mkdir -p "$KEEP_WORK/$b"
            for f in "$WORK/$b/"*.ppm "$WORK/$b/"*.txt; do
                if [ -e "$f" ]; then cp "$f" "$KEEP_WORK/$b/"; fi
            done
        done
        if [ -e "$WORK/serial.log" ]; then
            cp "$WORK/serial.log" "$KEEP_WORK/prism-serial.log"
        fi
        if [ -e "$WORK/m1-serial.log" ]; then
            cp "$WORK/m1-serial.log" "$KEEP_WORK/prism-m1-serial.log"
        fi
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$PROJECTS_DIR/harland/tools/mkinitramfs.py" \
    --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$WORK/initramfs.tar" "$WORK/esp/harland/initramfs.tar"
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "$PRISM_CMDLINE" > "$WORK/esp/harland/cmdline"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

# The machine under test, shared by every boot: q35 with an IOMMU
# (-device intel-iommu,intremap=on,eim=on) in front of the VirtIO NIC, the
# large VGA EDID mode, the keyboard the display server reads, and the ESP.
# A boot adds its own serial and display flags.
qemu_machine=(
    -cpu Haswell-v1 -smp 4 -m 2G
    "-machine" "q35,kernel-irqchip=split"
    -device "intel-iommu,intremap=on,eim=on"
    -device "$NIC_DEV" -netdev "user,id=net0"
    -device "VGA,edid=on,xres=$GOP_WIDTH,yres=$GOP_HEIGHT"
    -device "virtio-keyboard-pci,romfile="
    -no-reboot -monitor none
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE"
    -drive "format=raw,file=fat:rw:$WORK/esp"
)
if [ ${#vars[@]} -gt 0 ]; then qemu_machine+=("${vars[@]}"); fi

# One boot: name, then the -serial argument. Prints prism_session.py's
# `FRAME <seconds>` when the splash is up, `LOGIN compositor surface,
# Indium wordmark` when the login is up, and PASS when the shell has echoed
# `echo` before Enter, `clear` left only a prompt, /test/numbered filled the
# screen, and Shift+PgUp shows an earlier line.
boot() {
    local name="$1" serial="$2" scenario="${3:-}"
    local dir="$WORK/$name"
    mkdir -p "$dir"
    local extra=()
    case "$scenario" in
        vkcube) extra=(--vkcube) ;;
        chords) extra=(--chords) ;;
    esac
    python3 "$SCRIPT_DIR/prism_session.py" watch --qmp "$dir/qmp.sock" \
        --shots "$dir" --timeout "$TIMEOUT" ${extra[@]+"${extra[@]}"} -- \
        qemu-system-x86_64 "${qemu_machine[@]}" -serial "$serial" -display none
}

# M1.5: the split session (prismd + one fullscreen prismterm). prism_m1.py
# starts QEMU, attaches the serial log init's ready message arrives on, and
# drives the terminal through QMP.
boot_split() {
    local dir="$WORK/m1"
    mkdir -p "$dir"
    python3 "$SCRIPT_DIR/prism_m1.py" watch --qmp "$dir/qmp.sock" \
        --serial "$WORK/m1-serial.log" --shots "$dir" --timeout "$TIMEOUT" -- \
        qemu-system-x86_64 "${qemu_machine[@]}" -display none
}

frame_time() { printf '%s\n' "$1" | awk '/^FRAME /{print $2}'; }
# The GOP mode prism_session.py prints for the first frame, WxH.
resolution() { printf '%s\n' "$1" | awk '/^RESOLUTION /{print $2; exit}'; }

rc=0
out_none="$(boot no-serial none)" || rc=1
printf '%s\n' "$out_none"
t_none="$(frame_time "$out_none")"

# Always the serial-file boot: Prism mode's `/bin/rz --version` writes there,
# and the version line is the Prism image's evidence that /bin/rz runs.
out_file="$(boot serial "file:$WORK/serial.log")" || rc=1
printf '%s\n' "$out_file"
t_file="$(frame_time "$out_file")"

# The shell on the pty must echo a key before Enter, the line editor must
# insert at the caret, `clear` must leave only a prompt, and one Ctrl-C must
# stop a running ping: prism_session.py reports each phase on its stdout.
if [ "$rc" -eq 0 ]; then
    for marker in "ECHO before Enter" "MIDLINE insert at the caret" "CLEAR" "CTRL-C stopped ping" "TILING both tiles" "TILING closed, one pane fills the screen"; do
        if ! printf '%s\n' "$out_none" | grep -qF "$marker"; then
            echo "FAIL: the Prism terminal did not report '$marker' (AGAST #5474)" >&2
            rc=1
        fi
    done
fi

# The guest-surface boot: `vkcube` splits the screen into the terminal and
# the spinning cube, the resize key swaps the split and resizes the cube,
# and the cube keeps turning. The screendump is read back through the same
# QMP path, so this is a picture of the session, not a claim about it.
out_vk="$(boot vkcube none vkcube)" || rc=1
printf '%s\n' "$out_vk"
if [ "$rc" -eq 0 ]; then
    for marker in "VK SPLIT" "VK RESIZED" "VK SPIN turned"; do
        if ! printf '%s\n' "$out_vk" | grep -qF "$marker"; then
            echo "FAIL: the guest-surface boot did not report '$marker' (AGAST #5465)" >&2
            rc=1
        fi
    done
fi

# The M3 chord boot: four panes, all four layouts, both focus directions,
# desktops 10 and 1, and a held chord that must fire once. Each marker is
# printed only after the driver has read the framebuffer, so a marker is a
# picture of the screen and not a claim about the exit code (AGAST #5571).
out_chords="$(boot chords none chords)" || rc=1
printf '%s\n' "$out_chords"
if [ "$rc" -eq 0 ]; then
    for marker in \
        "CHORD Alt+Enter opened pane 4" \
        "CHORD Alt+Space -> hsplit" \
        "CHORD Alt+Space -> bento" \
        "CHORD Alt+Space -> full" \
        "CHORD Alt+Space -> vsplit" \
        "CHORD Alt+Tab focus moved" \
        "CHORD Alt+Shift+Tab focus reversed" \
        "CHORD Alt+0 desktop switched" \
        "CHORD Alt+1 desktop restored" \
        "CHORD held Alt+Space fired once"; do
        if ! printf '%s\n' "$out_chords" | grep -qF "$marker"; then
            echo "FAIL: the chord boot did not report '$marker' (AGAST #5571)" >&2
            rc=1
        fi
    done
fi

if [ "$rc" -eq 0 ]; then
    if [ ! -f "$WORK/serial.log" ] || ! grep -q 'rz 0\.1\.0' "$WORK/serial.log"; then
        echo "FAIL: /bin/rz --version did not run in the Indium image: no 'rz 0.1.0' in the serial log" >&2
        if [ -f "$WORK/serial.log" ]; then
            sed 's/^/  serial: /' "$WORK/serial.log" >&2
        fi
        rc=1
    fi
fi

# M1.5 (AGAST #5559): a live shell in a prismterm surface. prism_m1.py's
# harness is real and is exercised by its selftest on every boot; the live
# phases need #5557's prismterm and #5558's init_prism, which are not in
# this base image, so they print an explicit SKIP instead of passing
# silently. Once those binaries are in the image the same script runs them.
if ! python3 "$SCRIPT_DIR/prism_m1.py" selftest; then
    echo "FAIL: the M1.5 gate harness selftest failed (AGAST #5559)" >&2
    rc=1
fi
# The split session is a separate image run, so its result does not depend
# on the legacy session phases above: once #5558 makes `mode=prism` the
# split boot, this stage still runs even while the old checks are retuned.
m1_rc=0
if [ -f "$INITRAMFS_BIN/prismd.elf" ] && [ -f "$INITRAMFS_BIN/prismterm.elf" ]; then
    out_m1="$(boot_split)" || m1_rc=1
    printf '%s\n' "$out_m1"
    if [ "$m1_rc" -eq 0 ]; then
        for marker in "READY " "TERM " "TAB " "ECHO " "CLEAR " "COLOUR " "SECOND " \
                      "PASS: make prism boots to a live shell"; do
            if ! printf '%s\n' "$out_m1" | grep -qF "$marker"; then
                echo "FAIL: the split Prism boot did not report '$marker' (AGAST #5559)" >&2
                m1_rc=1
            fi
        done
    fi
else
    echo "SKIP: waiting on #5557/#5558: prismd ready line (no prismd.elf in the image)"
    echo "SKIP: waiting on #5557/#5558: prismterm echo, clear, tab and colour in the framebuffer readback"
    echo "SKIP: waiting on #5557/#5558: second client refused or queued"
fi
[ "$m1_rc" -eq 0 ] || rc=1

# The screendump's size is the GOP mode (AGAST #5459): a frame under
# 1400x900 is the firmware's default mode, not the one this boot asked for.
size_none="$(resolution "$out_none")"
size_file="$(resolution "$out_file")"
if [ "$rc" -eq 0 ]; then
    for entry in "no serial:$size_none" "serial file:$size_file"; do
        label="${entry%%:*}"
        size="${entry#*:}"
        w="${size%x*}"
        h="${size#*x}"
        if [ -z "$size" ] || [ "$w" -lt "$GOP_MIN_WIDTH" ] || [ "$h" -lt "$GOP_MIN_HEIGHT" ]; then
            echo "FAIL: the ${label} boot's frame is '${size}', under ${GOP_MIN_WIDTH}x${GOP_MIN_HEIGHT}" >&2
            rc=1
        fi
    done
fi

if [ "$rc" -eq 0 ]; then
    echo "PASS: make prism boots the Indium session, no serial console"
    echo "PASS: the login is compositor-drawn under the Indium wordmark, not a terminal tile"
    echo "PASS: the shell echoed keys before Enter, the editor inserted at the caret, and clear left only a prompt"
    echo "PASS: one Ctrl-C stopped a running ping and returned the prompt"
    echo "PASS: vkcube splits the screen, resizes with the layout, and spins"
    echo "PASS: every M3 chord works once, read back from the framebuffer"
    echo "PASS: /bin/rz --version ran in the Indium image (serial log)"
    echo "PASS: Indium renders at ${size_none} (min ${GOP_MIN_WIDTH}x${GOP_MIN_HEIGHT})"
    if [ ! -f "$INITRAMFS_BIN/prismd.elf" ] || [ ! -f "$INITRAMFS_BIN/prismterm.elf" ]; then
        echo "M1.5 split-session gate staged: harness selftest green, live phases SKIP pending #5557/#5558"
    fi
    echo "Indium first frame: no serial ${t_none}s; serial file ${t_file}s"
fi
exit "$rc"
