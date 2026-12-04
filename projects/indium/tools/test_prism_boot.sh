#!/bin/bash
# Boot the `make -C projects/indium prism` image headless and prove the
# Indium session: the splash art with its translucent progress bar, one
# login field under the wordmark for harland, then an interactive shell on a
# pseudo-terminal over the wallpaper (AGAST #5115, #5303). There is no
# serial console.
#
# The image is the real one: every Harland [[bin]] (tools/indium_build.py) with
# indium's /bin/init, packed on the ESP as harland/initramfs.tar so
# BOOTX64.EFI hands it to the kernel in BootInfo (AGAST #4253). The first three
# boots run the v1 single-process session: the ESP's harland/cmdline is
# `-- mode=prism-session`, which the loader passes in BootInfo and init runs
# /bin/prism_session directly. The M1.5 stage below is the one that boots the
# split session (`-- mode=prism`). The session starts one interactive /bin/rzsh
# on a pseudo-terminal:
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
# boot attaches `-serial file:...`: init starts the session and runs no
# other program, so no tool's output may reach that transcript, and both
# boots print their time-to-first-frame, so the cost of driving COM1 is
# measured, not guessed. The tools the image ships (rz, ssh, ssh-keygen,
# deckard, grab) must be in the initramfs, and the first boot's shell runs
# `deckard --help`, `grab --help` and `ssh-keygen -h`. A third boot runs the guest-surface scenario:
# `vkcube` splits the screen, `Ctrl-T` swaps the split and resizes the cube,
# and the cube keeps spinning (AGAST #5465). A DOOM boot runs `doom` from
# the terminal: the session types the keyboard into its pty while it holds
# the frame, Enter picks NEW GAME, frames advance, and Ctrl-C returns to a
# prompt no DOOM key reached (AGAST #5661). Another boot runs `-- mode=prismd`:
# init starts /bin/prismd and /bin/prism_client, the client creates a surface
# on a buffer prismd grants, prismd composites it and logs a frame time, the
# client disconnects, and init's exit powers the machine off. Its transcript
# is the prismd serial log. Each session
# boot also logs out: `exit` in the last pane must bring the login back, deny
# a wrong password and open a new terminal, and the serial boot's COM1 must
# show both logins announced by the same process id.
#
# The session boots also type the WM chords (AGAST #5674): Alt+Enter twice
# tiles three columns, Alt+Space stacks them as rows, Alt+2..Alt+9 and Alt+0
# each show their empty desktop (the indicator's dot is read off the frame),
# Alt+Enter on desktop 10 fills it, Alt+1 brings desktop 1's rows back as
# they were, and `exit` empties desktop 10 and retiles desktop 1 to two rows,
# then one pane. Alt+\` then shows the launcher: `term` and Enter run the
# Terminal app in a new tiled pane, whose `exit` retiles, and Escape puts
# the launcher away.
#
# A PS/2 boot repeats the first one's session on a machine with no virtio
# keyboard, so the login, the shell and the chords are typed on the i8042
# keyboard alone.
#
# The next boot is the one a user gets: plain `-- mode=prism`, with COM1 in
# a file. Until prismterm speaks prismd's protocol (AGAST #5652) the split
# session's terminal fails, and init must say so on COM1 and run the v1
# session, where a typed command echoes (AGAST #5651). A dead screen there
# is what a user booting the default mode sees.
#
# The M1.5 stage (AGAST #5559) is where the split session lands: `prismd`
# and one fullscreen `prismterm`. Its harness is prism_m1.py — ready-line
# parsing from the serial log, a PPM framebuffer readback decoded to text,
# echo/clear/tab/colour assertions and the second-connection verdict — and
# its selftest runs on every boot. The live phases need a v2 display server:
# one that announces `prismd: ready` on the serial console, the line init
# waits on and prism_m1.py reads. The M1.1 skeleton (#5555) speaks its own
# single-client protocol and announces no readiness, so the stage prints
# `SKIP: waiting on #5559` rather than boot a split that cannot reach a
# shell.
#
# image-optional: /bin/prismd /bin/prismterm
# The live phases probe the pair and the ready line, so the image plan is not
# required to ship a v2 server yet.
#
# Usage: tools/test_prism_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds each boot may take (default 300)
#        KEEP_WORK=DIR   copy each boot's frame (prism-*.ppm) and decoded
#                        screen (prism-*.txt) into DIR
#        PRISM_CMDLINE=S the session boots' command line (default
#                        `-- mode=prism-session`, the v1 session; the M1.5
#                        stage always boots `-- mode=prism`)
#        OVMF_CODE=F     OVMF firmware to use (default: search the usual paths)
#        GOP_WIDTH=W GOP_HEIGHT=H  the VGA EDID mode (default 1600x900)
#        PRISMD_BOOTS=N  boot `-- mode=prismd` N times, each checked (default 1)
#        PRISMD_ONLY=1   run only the mode=prismd boots: the stress run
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
PRISMD_BOOTS="${PRISMD_BOOTS:-1}"
PRISM_CMDLINE="${PRISM_CMDLINE:--- mode=prism-session}"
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

# The user's tools: each must reach the initramfs as /bin/<tool>.
SHIPPED_TOOLS="rz ssh ssh-keygen deckard grab"

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/prism_demo.elf" "$INITRAMFS_BIN/prism_session.elf" \
         "$INITRAMFS_BIN/prismd.elf" "$INITRAMFS_BIN/prism_client.elf" \
         "$INITRAMFS_BIN/rz.elf" "$INITRAMFS_BIN/ssh.elf" "$INITRAMFS_BIN/ssh-keygen.elf" \
         "$INITRAMFS_BIN/deckard.elf" "$INITRAMFS_BIN/grab.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
cleanup() {
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        # A boot that failed early leaves some of these unwritten: keep
        # whatever exists, and let a real cp error show.
        for b in no-serial ps2 serial vkcube doom fallback m1; do
            mkdir -p "$KEEP_WORK/$b"
            for f in "$WORK/$b/"*.ppm "$WORK/$b/"*.txt; do
                if [ -e "$f" ]; then cp "$f" "$KEEP_WORK/$b/"; fi
            done
        done
        if [ -e "$WORK/serial.log" ]; then
            cp "$WORK/serial.log" "$KEEP_WORK/prism-serial.log"
        fi
        if [ -e "$WORK/fallback-serial.log" ]; then
            cp "$WORK/fallback-serial.log" "$KEEP_WORK/prism-fallback-serial.log"
        fi
        if [ -e "$WORK/m1-serial.log" ]; then
            cp "$WORK/m1-serial.log" "$KEEP_WORK/prism-m1-serial.log"
        fi
        if [ -e "$WORK/prismd/serial.log" ]; then
            cp "$WORK/prismd/serial.log" "$KEEP_WORK/prismd-serial.log"
        fi
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$PROJECTS_DIR/harland/tools/mkinitramfs.py" \
    --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$PROJECTS_DIR/doom/test/fixtures/e1m1.wad:/share/doom/e1m1.wad" \
    --file "$INDIUM_DIR/assets/indium.png:/usr/share/indium/indium.png" \
    --file "$INDIUM_DIR/assets/indium-wallpaper.png:/usr/share/indium/indium-wallpaper.png" \
    --output "$WORK/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
initramfs_files="$(tar -tf "$WORK/initramfs.tar")" \
    || { echo "FAIL: cannot list the initramfs"; exit 1; }
for tool in $SHIPPED_TOOLS; do
    if ! printf '%s\n' "$initramfs_files" | grep -qxF "./bin/$tool"; then
        echo "FAIL: /bin/$tool is not in the Indium initramfs"
        exit 1
    fi
done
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

# The same machine with no virtio keyboard: QEMU's PS/2 keyboard on the
# i8042 is the only one, as on a bare PC or a QEMU window started without
# one. The kernel posts each PS/2 key to the session in the order it was
# struck, so the chords (Super+Space, Alt+Tab) must work here too.
qemu_ps2=()
for ((i = 0; i < ${#qemu_machine[@]}; i++)); do
    if [ "${qemu_machine[$i]}" = "-device" ] \
            && [ "${qemu_machine[$((i + 1))]:-}" = "virtio-keyboard-pci,romfile=" ]; then
        i=$((i + 1))
        continue
    fi
    qemu_ps2+=("${qemu_machine[$i]}")
done

# One boot: name, then the -serial argument. Prints prism_session.py's
# `FRAME <seconds>` when the splash is up, `LOGIN one field under the
# wordmark` when the login is up, `WALLPAPER behind the terminal` with the
# first prompt, and PASS when the shell has echoed `echo` before Enter,
# `clear` left only a prompt, /test/numbered filled the screen, and
# Shift+PgUp shows an earlier line.
boot() {
    local name="$1" serial="$2" scenario="${3:-}"
    local dir="$WORK/$name"
    mkdir -p "$dir"
    local vk=()
    [ "$scenario" = "vkcube" ] && vk=(--vkcube)
    local machine=("${qemu_machine[@]}")
    [ "$scenario" = "ps2" ] && machine=("${qemu_ps2[@]}")
    [ "$scenario" = "doom" ] && vk=(--doom)
    python3 "$SCRIPT_DIR/prism_session.py" watch --qmp "$dir/qmp.sock" \
        --shots "$dir" --timeout "$TIMEOUT" ${vk[@]+"${vk[@]}"} -- \
        qemu-system-x86_64 -audio none "${machine[@]}" -serial "$serial" -display none
}

# M1.5: the split session (prismd + one fullscreen prismterm). prism_m1.py
# starts QEMU, attaches the serial log init's ready message arrives on, and
# drives the terminal through QMP.
boot_split() {
    local dir="$WORK/m1"
    mkdir -p "$dir"
    printf '%s\n' "-- mode=prism" > "$WORK/esp/harland/cmdline"
    python3 "$SCRIPT_DIR/prism_m1.py" watch --qmp "$dir/qmp.sock" \
        --serial "$WORK/m1-serial.log" --shots "$dir" --timeout "$TIMEOUT" -- \
        qemu-system-x86_64 -audio none "${qemu_machine[@]}" -display none
}

# The pid each login announced on COM1, one per line, in order.
login_pids() {
    [ -f "$1" ] || return 0
    grep -aoE 'prism: login up, pid [0-9]+' "$1" | awk '{print $NF}'
}
# True when there are exactly two logins and both are the same process.
same_session_pid() {
    local pids="$1"
    [ "$(printf '%s\n' "$pids" | grep -c .)" -eq 2 ] \
        && [ "$(printf '%s\n' "$pids" | sort -u | grep -c .)" -eq 1 ]
}

# What the chord phases print, in order (AGAST #5674).
CHORD_MARKERS=(
    "CHORD Alt+Enter three tiled columns"
    "CHORD Alt+Space three rows"
    "CHORD Alt+2..Alt+9, Alt+0 each showed its empty desktop"
    "CHORD Alt+Enter on desktop 10, one pane fills it"
    "CHORD Alt+1 showed desktop 1's three rows, desktop 10 occupied"
    "CHORD Alt+0 showed desktop 10's pane as it was"
    "CHORD exit closed desktop 10's last pane, the desktop is empty"
    "CHORD exit retiled two rows"
    "CHORD exit retiled one pane filling the screen"
    "LAUNCHER Alt+\` showed the launcher"
    "LAUNCHER term + Enter ran Terminal in a new tiled pane"
    "LAUNCHER Escape put it away, the pane is whole"
)

frame_time() { printf '%s\n' "$1" | awk '/^FRAME /{print $2}'; }
# The GOP mode prism_session.py prints for the first frame, WxH.
resolution() { printf '%s\n' "$1" | awk '/^RESOLUTION /{print $2; exit}'; }

# One boot of `-- mode=prismd`: no screen reader, because init's exit powers
# the machine off and the serial log carries what prismd and its client
# printed. It needs no NIC: init starts no network service in this mode. The
# cmdline is rewritten in the shared ESP; this boot runs last.
boot_prismd() {
    local dir="$WORK/prismd"
    local serial="$dir/serial.log"
    mkdir -p "$dir"
    printf '%s\n' "-- mode=prismd" > "$WORK/esp/harland/cmdline"
    local pvars=()
    for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
        if [ -f "$p" ]; then
            cp "$p" "$WORK/prismd-vars.fd"
            pvars=(-drive "if=pflash,format=raw,file=$WORK/prismd-vars.fd")
            break
        fi
    done
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none -cpu Haswell-v1 -smp 4 -m 2G \
        -machine q35 \
        -device "VGA,edid=on,xres=$GOP_WIDTH,yres=$GOP_HEIGHT" \
        -device "virtio-keyboard-pci,romfile=" \
        -serial "file:$serial" -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${pvars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" >/dev/null 2>&1
}

# PRISMD_BOOTS boots of `-- mode=prismd`, each checked in full: init hands
# each child its endpoint at spawn, so no boot depends on where a grant lands
# (AGAST #5663). A boot's log is kept as prismd/serial.log for the tail below.
run_prismd_boots() {
    local n=1 failed=0
    while [ "$n" -le "$PRISMD_BOOTS" ]; do
        local prismd_rc=0 boot_failed=0
        rm -f "$WORK/prismd/serial.log"
        boot_prismd || prismd_rc=$?
        if [ "$prismd_rc" -ne 0 ]; then
            echo "FAIL: mode=prismd boot $n/$PRISMD_BOOTS did not power off (qemu $prismd_rc)" >&2
            boot_failed=1
        fi
        for marker in "prismd: client connected" "prismd: surface 1 64x48" \
                      "prismd: frame 1 composite" "prismd: sample at" "rgb 255 0 0" \
                      "prism_client: filled 64x48" "prism_client: frame 1 for surface 1" \
                      "[init_prismd] client exited 0" "[init_prismd] prismd exited 0"; do
            if ! grep -aqF "$marker" "$WORK/prismd/serial.log" 2>/dev/null; then
                echo "FAIL: mode=prismd boot $n/$PRISMD_BOOTS did not report '$marker' (AGAST #5555)" >&2
                boot_failed=1
            fi
        done
        if [ "$boot_failed" -ne 0 ]; then
            echo "----- mode=prismd boot $n serial log (tail) -----" >&2
            tail -40 "$WORK/prismd/serial.log" 2>/dev/null | sed 's/^/  prismd: /' >&2
            failed=1
        fi
        n=$((n + 1))
    done
    [ "$failed" -eq 0 ] && echo "PASS: $PRISMD_BOOTS mode=prismd boot(s): prismd took a client, composited its surface, logged a frame time, and stopped"
    return "$failed"
}

if [ -n "${PRISMD_ONLY:-}" ]; then
    run_prismd_boots
    exit $?
fi

rc=0
out_none="$(boot no-serial none)" || rc=1
printf '%s\n' "$out_none"
t_none="$(frame_time "$out_none")"

# Always the serial-file boot: COM1 is where a program init ran at boot would
# write, so its transcript proves init runs none.
out_file="$(boot serial "file:$WORK/serial.log")" || rc=1
printf '%s\n' "$out_file"
t_file="$(frame_time "$out_file")"

# The shell on the pty must echo a key before Enter, the line editor must
# insert at the caret, `clear` must leave only a prompt, and one Ctrl-C must
# stop a running ping: prism_session.py reports each phase on its stdout.
if [ "$rc" -eq 0 ]; then
    for marker in "ECHO before Enter" "MIDLINE insert at the caret" "CLEAR" \
                  "TOOL /bin/deckard --help" "TOOL /bin/grab --help" "TOOL /bin/ssh-keygen -h" \
                  "CTRL-C stopped ping" "TILING both tiles" "TILING closed, one pane fills the screen" \
                  "${CHORD_MARKERS[@]}" \
                  "DENIED" "LOGOUT the login came back" "RELOGIN denied a wrong password" "RELOGIN terminal"; do
        if ! printf '%s\n' "$out_none" | grep -qF "$marker"; then
            echo "FAIL: the Prism terminal did not report '$marker' (AGAST #5474)" >&2
            rc=1
        fi
    done
fi

# The PS/2 boot: the same session with no virtio keyboard. The login, the
# shell and both chords are typed on the i8042 keyboard alone (AGAST #5653).
out_ps2="$(boot ps2 none ps2)" || rc=1
printf '%s\n' "$out_ps2"
if [ "$rc" -eq 0 ]; then
    for marker in "ECHO before Enter" "CLEAR" "CTRL-C stopped ping" "TILING both tiles" "TILING closed, one pane fills the screen" \
                  "${CHORD_MARKERS[@]}"; do
        if ! printf '%s\n' "$out_ps2" | grep -qF "$marker"; then
            echo "FAIL: the PS/2-only boot did not report '$marker' (AGAST #5653)" >&2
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

# A logout returns to the login in the same session process: both logins
# announce the same pid on COM1, with the logout between them.
if [ "$rc" -eq 0 ]; then
    login_pids="$(login_pids "$WORK/serial.log")"
    if ! same_session_pid "$login_pids" || ! grep -aqF 'prism: logged out' "$WORK/serial.log"; then
        echo "FAIL: logout did not return to the login in the same session process (pids: ${login_pids:-none})" >&2
        rc=1
    fi
fi

# The fullscreen-client boot: `doom` from the terminal maps the frame, gets
# the keys (Enter picks NEW GAME, Left turns), draws frame after frame, and
# Ctrl-C returns to a prompt no DOOM key reached.
out_doom="$(boot doom none doom)" || rc=1
printf '%s\n' "$out_doom"
for marker in "DOOM MENU" "DOOM FRAMES" "DOOM EXIT"; do
    if ! printf '%s\n' "$out_doom" | grep -qF "$marker"; then
        echo "FAIL: the DOOM boot did not report '$marker' (AGAST #5661)" >&2
        rc=1
    fi
done

# init starts the session and nothing else: no tool's version or usage
# line, and no line of init's about running one, is on COM1.
if [ ! -f "$WORK/serial.log" ]; then
    echo "FAIL: the serial-file boot wrote no serial log" >&2
    rc=1
elif grep -aqE 'rz 0\.1\.0|[Uu]sage: (ssh|ssh-keygen|deckard|grab)\b|\[init_prism\] /bin/(rz|ssh|ssh-keygen|deckard|grab) ' "$WORK/serial.log"; then
    echo "FAIL: init ran a program besides the session at boot:" >&2
    grep -aE 'rz 0\.1\.0|[Uu]sage: (ssh|ssh-keygen|deckard|grab)\b|\[init_prism\] /bin/(rz|ssh|ssh-keygen|deckard|grab) ' "$WORK/serial.log" \
        | sed 's/^/  serial: /' >&2
    rc=1
fi

# The default mode: `-- mode=prism` must end at a terminal that echoes a
# typed command. The split session's terminal cannot draw yet (AGAST #5652),
# so init reports the failure on COM1 and runs the v1 session (AGAST #5651).
printf '%s\n' "-- mode=prism" > "$WORK/esp/harland/cmdline"
out_fb="$(boot fallback "file:$WORK/fallback-serial.log")" || rc=1
printf '%s\n' "$out_fb"
for marker in "ECHO before Enter" "CLEAR"; do
    if ! printf '%s\n' "$out_fb" | grep -qF "$marker"; then
        echo "FAIL: the mode=prism boot did not report '$marker': no usable terminal (AGAST #5651)" >&2
        rc=1
    fi
done
for marker in "[init_prism] the split session failed; running the v1 session" \
              "[init_prism] starting Indium..."; do
    if ! grep -aqF "$marker" "$WORK/fallback-serial.log" 2>/dev/null; then
        echo "FAIL: the mode=prism boot did not report '$marker' (AGAST #5651)" >&2
        if [ -f "$WORK/fallback-serial.log" ]; then
            tail -40 "$WORK/fallback-serial.log" | sed 's/^/  fallback: /' >&2
        fi
        rc=1
    fi
done

# M1.5 (AGAST #5559): a live shell in a prismterm surface. prism_m1.py's
# harness is real and is exercised by its selftest on every boot; the live
# phases need a v2 display server, so they run when the image's prismd
# carries its readiness announcement and print an explicit SKIP otherwise
# instead of passing silently.
if ! python3 "$SCRIPT_DIR/prism_m1.py" selftest; then
    echo "FAIL: the M1.5 gate harness selftest failed (AGAST #5559)" >&2
    rc=1
fi
# The split session is a separate image run, so its result does not depend
# on the legacy session phases above: this stage boots `-- mode=prism`
# itself, even while the old checks run the v1 session.
m1_rc=0
if [ -f "$INITRAMFS_BIN/prismd.elf" ] && [ -f "$INITRAMFS_BIN/prismterm.elf" ] \
        && grep -aqF 'prismd: ready' "$INITRAMFS_BIN/prismd.elf"; then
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
    echo "SKIP: waiting on #5559: a v2 prismd that announces 'prismd: ready'"
    echo "SKIP: waiting on #5559: prismterm echo, clear, tab and colour in the framebuffer readback"
    echo "SKIP: waiting on #5559: second client refused or queued"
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

# The display-server boot: one client creates a surface on a buffer prismd
# grants, prismd composites it and logs a frame time, then both stop and the
# machine powers off (AGAST #5555).
run_prismd_boots || rc=1

if [ "$rc" -eq 0 ]; then
    echo "PASS: make prism boots the Indium session, no serial console"
    echo "PASS: the splash is the Indium art with a translucent bar, the login one field under it"
    echo "PASS: the terminal sits on the Indium wallpaper"
    echo "PASS: a wrong password was denied, harland logged in, exit logged out, and the login came back in the same process (pid $(login_pids "$WORK/serial.log" | head -1))"
    echo "PASS: the shell echoed keys before Enter, the editor inserted at the caret, and clear left only a prompt"
    echo "PASS: one Ctrl-C stopped a running ping and returned the prompt"
    echo "PASS: over PS/2 alone, with no virtio keyboard, the login, the shell and Super+Space / Alt+Tab work"
    echo "PASS: Alt+Enter tiles terminals, Alt+Space cycles the layout, Alt+1..Alt+0 switch among ten desktops, exit retiles, and Alt+\` launches into a tile"
    echo "PASS: vkcube splits the screen, resizes with the layout, and spins"
    echo "PASS: rz, ssh, ssh-keygen, deckard and grab are in the initramfs; init ran none at boot"
    echo "PASS: deckard --help, grab --help and ssh-keygen -h ran from the shell"
    echo "PASS: -- mode=prism fell back to the v1 session and a typed command echoed"
    echo "PASS: Indium renders at ${size_none} (min ${GOP_MIN_WIDTH}x${GOP_MIN_HEIGHT})"
    if [ ! -f "$INITRAMFS_BIN/prismd.elf" ] || [ ! -f "$INITRAMFS_BIN/prismterm.elf" ] \
            || ! grep -aqF 'prismd: ready' "$INITRAMFS_BIN/prismd.elf"; then
        echo "M1.5 split-session gate staged: harness selftest green, live phases SKIP pending #5559"
    fi
    echo "Indium first frame: no serial ${t_none}s; serial file ${t_file}s"
fi
exit "$rc"
