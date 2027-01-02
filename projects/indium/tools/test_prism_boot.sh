#!/bin/bash
# Boot the `make -C projects/indium prism` image headless and prove the
# Indium session: the splash art with its translucent progress bar, one
# login field under the wordmark for harland, then an interactive shell on a
# pseudo-terminal over the wallpaper. There is no serial console.
#
# The image is the real one: every Harland [[bin]] (tools/indium_build.py) with
# indium's /bin/init, packed as the root pool on a read-only disk beside the
# ESP, as the Makefile's boot volumes are (tools/root_volume.sh). The session
# boots run the command line `make prism` boots, read from the Makefile
# (`print-prism-cmdline`, `-- mode=prism`), so the desktop and the chords are
# proved on the mode a person gets: init runs the v1
# desktop, /bin/prism_session. The login opens an empty desktop, desktop 1's
# dot lit, no tile and the clock at the right of the top margin;
# every boot then types Alt+Enter for its terminal, which must be one
# tile inside the margin, its rim drawn, with the wallpaper around it: a
# fullscreen terminal fails. The M1.5 stage below is the one that boots the
# split session (`-- mode=prism-v2`). The session starts one interactive
# /bin/rzsh on a pseudo-terminal:
# each key is forwarded as it arrives, so the shell echoes it before Enter,
# `clear` clears the screen, a command three rows long typed on the bottom
# row shows every letter, and again after an X inserted in its first row,
# and a full-screen program (buddhafinger) draws
# into the session.
#
# QEMU runs the translating machine of `make prism` (q35, an
# Intel IOMMU, the VirtIO NIC behind it, so netd starts) with `-display none
# -serial none`: no COM1 is exactly what the target asks for, and the screen
# is read back with QMP screendumps through tools/prism_session.py. The
# display is `make prism`'s virtio-gpu (print-prism-video), at a 1600x900
# EDID mode (GOP_WIDTH/GOP_HEIGHT): the firmware's GOP and the kernel's
# scanout are that mode, and the session draws its font 1:1 at it, so the
# grid is the frame's and not a doubled small grid.
# The driver refuses a frame under 1400x900. A second
# boot attaches `-serial file:...`: init starts the session and runs no
# other program, so no tool's output may reach that transcript, and both
# boots print their time-to-first-frame, so the cost of driving COM1 is
# measured, not guessed. The tools the image ships (rz, ssh, ssh-keygen,
# deckard, grab) must be in the initramfs, and the first boot's shell runs
# `deckard --help`, `grab --help` and `ssh-keygen -h`. A third boot runs the guest-surface scenario:
# `vkcube` splits the screen, `Ctrl-T` swaps the split and resizes the cube,
# the cube keeps spinning, and `Ctrl-Q` and `vkcube --off` close it. A DOOM boot runs `doom` from
# the terminal: the session types the keyboard into its pty while it holds
# the frame, Enter picks NEW GAME, frames advance, and Ctrl-C returns to a
# prompt no DOOM key reached; held forward walks 35 tics a second of clock,
# not one tic a frame, and Up held with one key-down and one key-up walks
# the whole hold: the pane reports the release, so there is no
# keyboard-repeat gap. A panda boot
# runs /bin/panda from the terminal on a machine with `make prism`'s ivshmem
# window, its own image carrying the src layer every Indium image ships,
# where panda opens its assets: one src.exclude drops fails this boot.
# prism_session.py's fake renderer answers each
# request with a solid frame (no host Vulkan): the frame must fill the
# centered third, a pointer drag across it must leave at most three rows of
# text on the terminal (panda reads its pty raw, so the session's `P x y b`
# lines are not echoed), and `q` must take the window down, the region as it
# was before panda, after panda counted the drag's pointer lines. Another
# boot runs `-- mode=prismd`:
# init starts /bin/prismd and /bin/prism_client, the client creates two
# surfaces on buffers prismd grants, prismd composites them and logs a frame
# time, a virtio tablet walks the pointer across both (each entered and left
# in turn, a drag held by the surface it pressed), the client
# disconnects, and init's exit powers the machine off. Its transcript
# is the prismd serial log. Two more boots prove /home persists across a
# reboot: on a fresh qcow2 disk attached as the machine's second
# virtio-blk-pci drive, one boot logs in and redirects a
# token into a file under /home/harland, then a second boot of the SAME
# disk logs in and cats it back. The write boot also times the /home saves:
# copying 1 MiB into /home saves it within a second on the
# kernel's clock (/sys/storage), and keys typed while a small copy into
# /home saves in the background reach the screen within the key budget.
# `PRISM_STAGES=home` runs these alone. Each session
# boot also logs out: `exit` in the last pane must leave the empty desktop up
# and the session running, then Alt+Shift+Q must bring the login back, which
# must deny a wrong password and open a new terminal, and the serial boot's COM1 must
# show both logins announced by the same process id. Each key of both wrong
# passwords is timed from send-key to the screendump that shows it in the
# field (KEYLAG login, KEYLAG relogin): all but the slowest under 250 ms on TCG, 100 ms on KVM.
#
# The session boots also type the WM chords: Alt+Enter twice
# tiles three columns, Alt+Space cycles them through rows, bento, full and
# back to tiled, a held Alt+Space whose key is made again before its break
# cycles once (columns, never rows), Alt+Tab and Alt+Shift+Tab move the
# accent rim from the last row to the first and back, Alt+2..Alt+9 and Alt+0
# each show their empty desktop (the indicator's dot is read off the frame),
# on a machine with the tablet the pointer is moved across the empty desktop
# 10 by QMP input-send-event and must leave no trail, its old place the
# desktop again, Alt+Enter on desktop 10 fills it, Alt+1 brings desktop 1's
# rows back as they were; there the pointer turns into the resize arrow over
# the first rows' gap, and a left drag moves that border with it, growing the
# first row and shrinking the second, and back. Then `exit` empties desktop
# 10, where three more terminals are split, selected, swapped and resized by
# their chords, and retiles desktop 1 to two rows, then one pane. Alt+\` then shows the launcher: `term` and Enter run the
# Terminal app in a new tiled pane, whose `exit` retiles, and Escape puts
# the launcher away.
#
# A PS/2 boot repeats the first one's session on a machine with no virtio
# keyboard, so the login, the shell and the chords are typed on the i8042
# keyboard alone.
#
# Every boot's screendumps are the virtio-gpu's scanout: the kernel's
# driver shows each frame the session presents by flipping between two
# resources over its frame (TRANSFER_TO_HOST_2D into the one off the
# screen, SET_SCANOUT, RESOURCE_FLUSH), and the serial boot proves the
# kernel brought the device up at the GOP mode with the flip. A VGA boot repeats the session on the std VGA, the
# GOP-only fallback (`make prism GPU=vga`): no virtio-gpu, the frame the
# firmware's GOP set up, which the loader makes the largest mode within
# 1920x1080.
#
# The M1.5 stage boots the split session, `-- mode=prism-v2`: `prismd`
# and `prism-session`, which runs `prism-greeter` and, after the login, one
# fullscreen `prismterm`, all on the display protocol. Its harness is
# prism_m1.py: prismd's ready line from the serial log, the greeter's splash
# and login, each key of a wrong password timed from send-key to the frame
# that shows it (KEYLAG: all but the slowest under 250 ms on TCG, 100 ms on KVM), the password
# denied, a PPM framebuffer readback decoded to
# text, tab/echo/clear/colour assertions, prismterm's blank cells the
# glass over the wallpaper and a coloured cell opaque, a second terminal typed at the shell and closed,
# then `exit` back to the greeter under the same prismd and a second login.
# Before DOOM the session is locked from the shell: a wrong password leaves
# it locked, the login password unlocks it, and nothing typed while locked
# reaches the terminal. DOOM is started by `prism-open` of its WAD typed at
# the prompt.
# init must not have fallen back to the v1 session: a fallback there means
# the split session failed.
#
# The apps stage boots the split session once and runs its app checks in
# that one login (prism_m1.py apps), each from the terminal's prompt:
#   gpu     /bin/gpu-probe under its two registry entries: with no GPU at
#           spawn, the one whose entry lists `gpu` asks the session for it
#           and its submit reaches the device; the one whose entry does not
#           is refused by name and stays EPERM. Then `vulkan-samples run
#           hello_triangle` typed at the shell asks through prismterm, and
#           the session grants the program in the pane the GPU under the
#           terminal's entry (GPUPANE); without Venus the sample then fails.
#   edit    `prism-open` of a text file at the prompt opens buddhafinger in
#           its own window, which takes `:wq` and saves; then a note opened
#           there from prism-wm's launcher is edited with the tablet and the
#           keyboard: a click moves the cursor to a cell, a drag selects,
#           the wheel scrolls, F5 and Shift+arrows arrive, `:w` writes what
#           was typed, and the cursor is hollow while the terminal has the
#           keyboard; then one terminal's text is pasted at another's
#           prompt, unrun, and put in buddhafinger with "+p.
#   music   Music from prism-wm's launcher takes its opens, a WAV from the
#           launcher's file rows plays in that Music, the HD Audio capture
#           holding it sample for sample, and /bin/jamz in the terminal is
#           refused the output.
#   richtext Alt+` and `richtext` in prism-wm's launcher open the editor on
#           an untitled document; a note typed and styled there by its keys
#           and saved with Ctrl+S is the expected Markdown, byte for byte,
#           in ~/Documents.
#   tile    Alt+Enter and Alt+Shift+Enter make three terminals, Alt+V, Down
#           and Alt+Down move the border between two, and a pointer drag
#           moves it back; `exit` closes two of them.
#   launch  `imgview /share/imgview/gatea.png` at the shell has the session
#           show a PNG in imgview, Right a JPEG, = zooms, Right a BMP and an
#           animated GIF that plays, Left the BMP, r turns it, 1 and the
#           arrows pan it, 0 fits it, the tablet clicks Next, zooms with
#           the wheel about the pointer, drags the picture and fits it with
#           a double-click, and Escape quits; Alt+` and `calc` in
#           prism-wm's launcher start calc floating, framed under its title
#           strip, the two centred at its fixed size, and 12*3 shows 36,
#           typed and then clicked on its buttons, a click on the terminal
#           takes the keyboard back, the strip reads Calculator and its
#           close button ends calc and takes the frame away; each M3 chord
#           reaches prism-wm once and tiles, focuses, moves or switches
#           desktops, Alt+2's carousel turn losing no more than a frame
#           period or so between composites (SWITCH; INCONCLUSIVE when the
#           composites alone fill the turn); last, from Alt+`: `doom` starts DOOM, Ctrl+Enter on
#           hello.txt opens it in Buddhafinger from the "Open with"
#           chooser, `e1m1` lists DOOM's WAD from prism-wm's file index and
#           Enter opens it in DOOM, and `echo m6-ok` runs in a terminal pane
#           that keeps its output.
#   shell   in a terminal alone on desktop 2, the name of every Prism app on
#           the image, typed at the shell, opens its window, and each but
#           tempest is closed again; two started at once each get one; an
#           app started without the session's line gets no display, and no
#           program can plant a line of its own.
#   logout  Alt+Shift+Q with the windows those parts left open ends the
#           login's job, the greeter comes back and logs in again.
# A failed part ends the boot; PRISM_APPS=<part> boots it alone.
#
# The elevate stage boots the split session with /bin/elevate-probe in its
# app registry, swaps authd under the login, locks and unlocks the session,
# and runs commands under `sudo` (prism_m1.py elevate): the request raises
# prism-prompt on prismd's secure layer, Ctrl+Alt+Del raises it again, the login's password grants the command POWER, the program that
# command starts has none, and the grant is revoked when the command exits
# or its lease runs out. A wrong password grants nothing, no key typed at
# the prompt reaches the terminal, a DISPLAY is refused, and a client that
# opens a surface over the whole screen stays under the scrim. `phrase`
# changes the account's personal phrase, and the prompt shows the new one
# after the next login. The last elevated command powers the machine off.
#
# The update stage boots the split session with a test service and packages
# of it (prism_m1.py update). `update` without the prompt is refused; so is a
# tampered package, before any prompt. Approved there, a package's build of
# the service replaces the running one, a second install is refused until
# the reboot, and the next boot runs the updated system.
#
# The rzinstall stage boots one root pool and one storage disk four times
# (prism_m1.py rz-install). In the first, `rz install hailer` builds the
# service of test/fixtures/hailer in a workspace in the home, signs it with
# the key there and has the updater install it, past the trusted prompt:
# svcd swaps the running service to the new build at once. The second boots
# the new system, where `rz uninstall rzsh` is refused, since no package
# installed the image's own, and installs the program hailcat:
# the next `hailcat` typed is the new build and not the image's. The third
# runs hailcat again, starts the two apps its package registers from the
# launcher, and uninstalls it, which brings the image's hailcat back at once;
# the fourth has that one and neither app.
#
# The develop stage is a person's whole round on Indium (prism_m1.py develop):
# four boots of one root pool and one storage disk, whose home holds a git
# clone of this commit. In the first, rzsh's version is edited in
# Buddhafinger, built, run from the build directory, installed with
# `rz install rzsh`, run from the path, committed and pushed to the host with
# deckard. The second boot's shell is the new one, and `rz uninstall rzsh` is
# approved there, which brings the image's back at once; the third boot's
# shell is the image's, and `update rollback` is approved there; the fourth
# boot's is the new one again. The host then checks the pushed commit.
#
# The trust stage makes two developers' keys with `rz key init` and a package
# from each (prism_m1.py trust). The machine refuses both until one root is
# trusted through the prompt and booted into; then that one's installs.
#
# Usage: tools/test_prism_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds each boot may take on KVM (default 120;
#                        four times that on TCG, accel_timeout)
#        KEEP_WORK=DIR   copy each boot's frame (prism-*.ppm) and decoded
#                        screen (prism-*.txt) into DIR
#        PRISM_CMDLINE=S the session boots' command line (default
#                        `make prism`'s, `-- mode=prism`; the M1.5 stage
#                        always boots `-- mode=prism-v2`)
#        OVMF_CODE=F     OVMF firmware to use (default: search the usual paths)
#        GOP_WIDTH=W GOP_HEIGHT=H  the display's EDID mode (default 1600x900)
#        PRISM_APPS=S    the apps stage's parts, in order (default
#                        "gpu edit music richtext tile launch shell logout")
#        PRISMD_BOOTS=N  boot `-- mode=prismd` N times, each checked (default 1)
#        PRISM_STAGES=S  run only these stages, in this order (default all):
#                        session (no serial port), serial (COM1 on a file),
#                        ps2, vga (the std VGA's GOP fallback), resize
#                        (the window resized live, smaller then larger,
#                        under the v1 session and under the greeter),
#                        vkcube, doom, dash, idle (dash and sysrate
#                        in two panes: every idle process under its
#                        syscall budget), panda
#                        (/bin/panda's window over ivshmem), steven (a
#                        scripted steven session makes, builds and runs
#                        the weather app with the guest's rz), build (the
#                        pointer flicked while the guest's rz builds
#                        steven: the arrow keeps its pace), split (`-- mode=
#                        prism-v2`), elevate (the split session: `sudo`
#                        in the terminal through the trusted prompt,
#                        granted, run, revoked), trust (a developer's
#                        root through the trusted prompt), rzinstall (`rz install`
#                        and `rz uninstall` of a service and a program,
#                        four boots of one root disk), develop (rzsh edited,
#                        built, installed, pushed, uninstalled and rolled
#                        back in a clone in the home, four boots of one
#                        root disk), apps (the split session's
#                        app checks in one login, PRISM_APPS),
#                        a11y (`iris-mcp --prism` opens calc and works it
#                        by role and name, over ssh: prism_a11y.py),
#                        prismd (`-- mode=prismd`, the stress
#                        run with PRISMD_BOOTS), home (a write and a
#                        read-back across a reboot of one /home disk),
#                        home-move (a login onto a storage disk's large
#                        plain home moves it into its dataset well within
#                        the greeter's patience) and
#                        home-rebuild (rebuilding prism-image
#                        must not touch PRISM_STORAGE). Not in the
#                        default list: vulkan (`vulkan-samples sweep` from
#                        the terminal on a Venus virtio-gpu), vkcube-gpu
#                        (`vkcube --gpu`: the host GPU's cube in the guest
#                        tile, on the same machine) and vkcube-window (the
#                        same command in the split session: the cube in a
#                        prismd window of its own), pools (the kernel's
#                        system-wide pools read at rest, below) and vkmem
#                        (`vulkan-samples memprobe` from the terminal, on
#                        the vulkan stage's machine: every host-visible
#                        memory type reads back, through the guest's
#                        mapping of its blob, every word a vkCmdFillBuffer
#                        wrote; each type's `VKMEM` line, with the map_info
#                        the host gave its blob, is echoed); the Venus
#                        stages need a host like bangerang
#                        (VENUS_RENDER_NODE). `PRISM_STAGES=pools` alone
#                        boots the desktop as a person leaves it: an
#                        interactive steven idle at its prompt in each of
#                        two terminals (a stand-in account file, no turn
#                        taken), a third terminal opened, and after a few
#                        seconds at rest every /sys/pool file catted and
#                        read off its tile. It prints `POOL-BASE <pool>
#                        <in use> <cap>` for the first terminal before the
#                        Stevens, `POOL <pool> <in use> <cap>` at rest, and
#                        the processes as `POOLS PS` rows: the count of
#                        each pool a leak starts from (PIPE_MAX pipes in
#                        use is "every spawn fails").
#        VENUS_RENDER_NODE=F the Venus stages' host render node (default
#                        /dev/dri/renderD128, bangerang's Intel ANV;
#                        /dev/dri/renderD129 is its NVIDIA;
#                        projects/prism/docs/GPU.md)
#        VENUS_VK_DRIVER=G the host Vulkan driver virgl_render_server runs
#                        Venus on, as a VK_LOADER_DRIVERS_SELECT glob
#                        (default: the render node's vendor, '*intel*'
#                        for Intel, '*nvidia*' for NVIDIA). The render
#                        node steers only QEMU's EGL display: without
#                        this the loader picks the first Vulkan device
#        VENUS_DISPLAY=D the vkcube-gpu stage's QEMU display (default
#                        egl-headless on VENUS_RENDER_NODE); gtk,gl=on
#                        runs it on `make prism GPU=venus`'s window
#        VENUS_QEMU=Q    the QEMU every Venus stage runs (default: the build
#                        of tools/venus_qemu/build.sh, which a Venus stage
#                        needs). Under KVM it runs with the guest's PAT
#                        honoured (tools/venus_qemu.sh)
#        ACCEL=kvm|tcg  the accelerator (default: KVM where QEMU can start
#                        under it, else TCG; harland's tools/accel.sh). A
#                        login key's budget is 100 ms on KVM, 250 ms on TCG
#        PRISM_DASH_NET=0 the dash stage skips its network half: by default
#                        it runs the host's rperf server
#                        (projects/rperf/build/debug/rperf, which `./rz
#                        build --all` builds, as CI does), starts the
#                        guest's rperf sending to it before dash, and
#                        requires rperf's NET cell to show traffic
#
# Each session boot prints a TIMELINE line, its slowest phases and the
# screendumps' cost (the whole breakdown is timeline.txt among its frames);
# each boot with a serial log prints a BOOT line, the firmware and loader's
# seconds and then the kernel's, from the kernel's timestamps; and the run
# ends with a TIME line, the seconds of each stage.
#
# Exit: 0 = the session passed; 1 = a phase failed, an unexpected exit, or
#       a build failed; 3 = a required tool is missing: a SETUP ERROR, as
#       test_fbcon_boot.sh.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INDIUM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$INDIUM_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
PRISMD_BOOTS="${PRISMD_BOOTS:-1}"
PRISM_CMDLINE="${PRISM_CMDLINE:-$(make -s --no-print-directory -C "$INDIUM_DIR" print-prism-cmdline)}"
if [ -z "$PRISM_CMDLINE" ]; then
    echo "SETUP ERROR: make print-prism-cmdline gave no command line" >&2
    exit 3
fi
# The GOP mode QEMU advertises in EDID, the Makefile's default.
GOP_WIDTH="${GOP_WIDTH:-1600}"
GOP_HEIGHT="${GOP_HEIGHT:-900}"
# The driver's floor: a smaller frame means firmware's default mode, not
# this boot's requested mode.
GOP_MIN_WIDTH=1400
GOP_MIN_HEIGHT=900

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

# Each stage boots its own machine and shares nothing with another but the
# image and this run's ESP, so PRISM_STAGES can run any of them alone, and
# the gate runs them as several steps its boot pool overlaps. The pool is
# one wide without KVM: two TCG Prism guests at once slow DOOM under its
# pace and login keys toward their budget.
ALL_STAGES="session serial ps2 vga resize vkcube doom dash idle panda steven build split elevate update trust channel rzinstall develop a11y apps prismd home home-move home-rebuild"
# Stages a host must be able to run, so PRISM_STAGES names them: a Venus
# virtio-gpu needs a render node, udmabuf and a host Vulkan driver.
HOST_STAGES="vulkan vkcube-gpu vkcube-window vkmem"
# Stages that measure rather than gate, run only when PRISM_STAGES names them.
NAMED_STAGES="pools"
stages="${PRISM_STAGES:-$ALL_STAGES}"
# The apps stage's parts, in the order its one login runs them.
PRISM_APPS="${PRISM_APPS:-gpu edit music richtext tile launch shell logout}"
for stage in $stages; do
    case " $ALL_STAGES $HOST_STAGES $NAMED_STAGES " in
        *" $stage "*) ;;
        *) echo "FAIL: PRISM_STAGES names an unknown stage '$stage' (stages: $ALL_STAGES $HOST_STAGES $NAMED_STAGES)" >&2
           exit 1 ;;
    esac
done
case " $stages " in
    *" vulkan "*|*" vkcube-gpu "*|*" vkcube-window "*|*" vkmem "*)
        VENUS_RENDER_NODE="${VENUS_RENDER_NODE:-/dev/dri/renderD128}"
        [ -r "$VENUS_RENDER_NODE" ] && [ -w "$VENUS_RENDER_NODE" ] \
            || setup_error "a Venus stage needs the render node $VENUS_RENDER_NODE (VENUS_RENDER_NODE)"
        [ -w /dev/udmabuf ] || setup_error "a Venus stage needs /dev/udmabuf"
        if [ -z "${VENUS_VK_DRIVER:-}" ]; then
            vendor_file="/sys/class/drm/$(basename "$VENUS_RENDER_NODE")/device/vendor"
            case "$(cat "$vendor_file" 2>/dev/null)" in
                0x8086) VENUS_VK_DRIVER='*intel*' ;;
                0x10de) VENUS_VK_DRIVER='*nvidia*' ;;
                *) setup_error "no Vulkan driver is known for $VENUS_RENDER_NODE's vendor ($vendor_file): set VENUS_VK_DRIVER" ;;
            esac
        fi
        # QEMU starts virgl_render_server, which inherits the filter.
        export VK_LOADER_DRIVERS_SELECT="$VENUS_VK_DRIVER" ;;
esac

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
. "$PROJECTS_DIR/harland/tools/accel.sh"
accel_setup
TIMEOUT="$(accel_timeout "${BOOT_TIMEOUT:-120}")"
VENUS_ACCEL_ARGS=("${ACCEL_ARGS[@]}")
for stage in $HOST_STAGES; do
    case " $stages " in
        *" $stage "*)
            . "$SCRIPT_DIR/venus_qemu.sh"
            venus_qemu_setup || setup_error "a Venus stage needs a QEMU that honours the guest's PAT"
            break ;;
    esac
done
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

# The OS image in out/<compiler>/<profile>/, built once per
# compiler per gate by indium/tools/build_os.sh and consumed read-only here.
. "$PROJECTS_DIR/harland/tools/os_out.sh"
. "$PROJECTS_DIR/harland/tools/authd_swap_files.sh"
. "$SCRIPT_DIR/root_volume.sh"
. "$ROOT_DIR/projects/ritz/tools/sock_dir.sh"
. "$PROJECTS_DIR/deckard/tools/monorepo_mirror.sh"
os_out_build

# The NIC line, exactly the Makefile's NET_DEV and test_msix_boot.sh's NIC:
# the device behind the IOMMU.
NIC_DEV="virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on"

# The user's tools: each must reach the initramfs as /bin/<tool>.
SHIPPED_TOOLS="rz ssh scp ssh-keygen deckard grab"

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/prism_demo.elf" "$INITRAMFS_BIN/prism_session.elf" \
         "$INITRAMFS_BIN/prismd.elf" "$INITRAMFS_BIN/prism_client.elf" \
         "$INITRAMFS_BIN/rz.elf" "$INITRAMFS_BIN/ssh.elf" "$INITRAMFS_BIN/scp.elf" "$INITRAMFS_BIN/ssh-keygen.elf" \
         "$INITRAMFS_BIN/deckard.elf" "$INITRAMFS_BIN/grab.elf" \
         "$INITRAMFS_BIN/prismterm.elf" "$INITRAMFS_BIN/prism-session.elf" \
         "$INITRAMFS_BIN/prism-greeter.elf" "$INITRAMFS_BIN/gpu-probe.elf" \
         "$INITRAMFS_BIN/elevate-probe.elf" "$INITRAMFS_BIN/sudo.elf" "$INITRAMFS_BIN/prism-prompt.elf" \
         "$INITRAMFS_BIN/updated.elf" "$INITRAMFS_BIN/update.elf" "$INITRAMFS_BIN/updatefetch.elf" "$INITRAMFS_TEST/fetch_confined_check.elf" "$INITRAMFS_TEST/name_echo_a.elf" "$INITRAMFS_TEST/name_echo_b.elf" \
         "$INITRAMFS_BIN/prism-wm.elf" "$INITRAMFS_BIN/prism-open.elf" "$INITRAMFS_BIN/calc.elf" \
         "$INITRAMFS_BIN/richtext.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
# The stages' QMP and VNC sockets, as STAGE-qmp.sock. Not under $WORK: a
# gate's TMPDIR is deep enough to put a long stage's path past the 107 bytes
# a socket's may have.
SOCK_DIR="$(sock_dir rz_prism. rzinstall-uninstall-qmp.sock)" || { rm -rf "$WORK"; exit 1; }
cleanup() {
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        # A boot that failed early leaves some of these unwritten: keep
        # whatever exists, and let a real cp error show.
        for b in no-serial ps2 serial vga resize vkcube doom dash idle pools panda steven build vulkan vkcube-gpu vkcube-window vkmem m1 elevate update channel-install channel-apply rzinstall-install rzinstall-kept rzinstall-uninstall rzinstall-gone develop-edit develop-installed develop-removed develop-restored a11y apps home-write home-read home-move; do
            mkdir -p "$KEEP_WORK/$b"
            for f in "$WORK/$b/"*.ppm "$WORK/$b/"*.txt "$WORK/$b/qemu.out" "$WORK/$b/serial.log"; do
                if [ -e "$f" ]; then cp "$f" "$KEEP_WORK/$b/"; fi
            done
        done
        if [ -e "$WORK/serial.log" ]; then
            cp "$WORK/serial.log" "$KEEP_WORK/prism-serial.log"
        fi
        if [ -e "$WORK/build-serial.log" ]; then
            cp "$WORK/build-serial.log" "$KEEP_WORK/prism-build-serial.log"
        fi
        if [ -e "$WORK/vga-serial.log" ]; then
            cp "$WORK/vga-serial.log" "$KEEP_WORK/prism-vga-serial.log"
        fi
        if [ -e "$WORK/resize-greeter/serial.log" ]; then
            cp "$WORK/resize-greeter/serial.log" "$KEEP_WORK/prism-resize-greeter-serial.log"
        fi
        if [ -e "$WORK/resize/serial.log" ]; then
            cp "$WORK/resize/serial.log" "$KEEP_WORK/prism-resize-serial.log"
        fi
        if [ -e "$WORK/m1-serial.log" ]; then
            cp "$WORK/m1-serial.log" "$KEEP_WORK/prism-m1-serial.log"
        fi
        if [ -e "$WORK/elevate-serial.log" ]; then
            cp "$WORK/elevate-serial.log" "$KEEP_WORK/prism-elevate-serial.log"
        fi
        if [ -e "$WORK/update-serial.log" ]; then
            cp "$WORK/update-serial.log" "$KEEP_WORK/prism-update-serial.log"
            cp "$WORK/update/prompt.ppm" "$KEEP_WORK/prism-update-prompt.ppm" 2>/dev/null
        fi
        if [ -e "$WORK/trust-serial.log" ]; then
            cp "$WORK/trust-serial.log" "$KEEP_WORK/prism-trust-serial.log"
            cp "$WORK/trust/prompt.ppm" "$KEEP_WORK/prism-trust-prompt.ppm" 2>/dev/null
        fi
        if [ -e "$WORK/vkcube-window-serial.log" ]; then
            cp "$WORK/vkcube-window-serial.log" "$KEEP_WORK/prism-vkcube-window-serial.log"
        fi
        if [ -e "$WORK/apps-serial.log" ]; then
            cp "$WORK/apps-serial.log" "$KEEP_WORK/prism-apps-serial.log"
            cp "$WORK/apps/out.wav" "$KEEP_WORK/apps/" 2>/dev/null
        fi
        if [ -e "$WORK/prismd/serial.log" ]; then
            cp "$WORK/prismd/serial.log" "$KEEP_WORK/prismd-serial.log"
        fi
    fi
    monorepo_stop
    rm -rf "$WORK" "$SOCK_DIR"
}
trap cleanup EXIT

# The splash ships pre-decoded, as the image build writes it.
python3 "$INDIUM_DIR/tools/prism_art.py" xrgb "$INDIUM_DIR/assets/indium.png" "$WORK/indium.xrgb" \
    || { echo "FAIL: the splash art did not convert"; exit 1; }
# The account the split session's greeter logs in: harland, password
# harland, in an authd store at /etc/authd. authd's host adduser makes it;
# the gate's build-all step builds that tool. prism_session.py types the
# same name and password. The account comes with its personal phrase, as a
# scripted image's does: the greeter asks a first login without one for
# it, and prism_session.py types no phrase.
LOGIN_NAME=harland
LOGIN_PASSWORD=harland
LOGIN_PHRASE="harland was here"
ADDUSER="$PROJECTS_DIR/authd/build/debug/adduser"
[ -x "$ADDUSER" ] || { echo "FAIL: $ADDUSER is not built (the authd package's host tools)"; exit 1; }
mkdir -p "$WORK/authd"
printf '%s\n' "$LOGIN_PASSWORD" | "$ADDUSER" --store "$WORK/authd" --phrase "$LOGIN_PHRASE" "$LOGIN_NAME" >/dev/null \
    || { echo "FAIL: adduser could not make the $LOGIN_NAME account"; exit 1; }
# The image every boot packs: the staged /bin and /test, DOOM's map, the
# splash, the wallpaper and the account store. $1 is the tar to write; the
# rest are more mkinitramfs arguments.
pack_image() {
    local out="$1"
    shift
    python3 "$PROJECTS_DIR/harland/tools/mkinitramfs.py" \
        --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
        --dir "$WORK/authd:/etc/authd" \
        --file "$PROJECTS_DIR/doom/test/fixtures/e1m1.wad:/share/doom/e1m1.wad" \
        --dir "$PROJECTS_DIR/vulkan-samples/shaders/hello_triangle:/share/vulkan-samples/shaders/hello_triangle" \
        --file "$WORK/indium.xrgb:/share/indium/indium.xrgb" \
        --file "$INDIUM_DIR/assets/indium-wallpaper.png:/share/indium/indium-wallpaper.png" \
        --dir "$PROJECTS_DIR/imgview/test/gate:/share/imgview" \
        --dir "$INDIUM_DIR/test/fixtures/m6:/share/m6" \
        --file "$INDIUM_DIR/test/fixtures/gatenote.txt:/share/buddhafinger/gatenote.txt" \
        --file "$WORK/jamzgate.wav:/share/jamz/jamzgate.wav" \
        --file "$PROJECTS_DIR/vidz/test/fixtures/clip4.avi:/share/vidz/clip4.avi" \
        "$@" --output "$out" >/dev/null
}
# image_volume DIR WORDS [MKINITRAMFS_ARG...]: the boot volume DIR and its
# root pool DIR.goliath, booted with the command line WORDS.
image_volume() {
    local dir="$1" words="$2"
    shift 2
    pack_image "$dir.tar" "$@" || { echo "FAIL: mkinitramfs failed for $dir" >&2; return 1; }
    root_volume "$dir" "$words" "$dir.tar" && root_volume_image "$dir" || return 1
    rm -f "$dir.tar"
}
# volume_words DIR WORDS: the boot volume DIR boots with WORDS from now on.
volume_words() {
    root_volume_cmdline "$1" "$2" && root_volume_image "$1"
}
# The music part's track: two seconds of jamz_reference.py's signal, and
# the PCM the HD Audio capture must hold for it, resampled to 48 kHz.
JAMZ_FRAMES=$((44100 * 2))
python3 "$PROJECTS_DIR/harland/tools/jamz_reference.py" signal "$WORK/jamzgate.wav" --rate 44100 --frames "$JAMZ_FRAMES" >/dev/null \
    || { echo "FAIL: jamz_reference.py signal failed"; exit 1; }
python3 "$PROJECTS_DIR/harland/tools/jamz_reference.py" resample "$WORK/jamzgate.s16" "$WORK/jamzgate.wav" >/dev/null \
    || { echo "FAIL: jamz_reference.py resample failed"; exit 1; }
pack_image "$WORK/image.tar" || { echo "FAIL: mkinitramfs failed"; exit 1; }
image_files="$(tar -tf "$WORK/image.tar")" \
    || { echo "FAIL: cannot list the image"; exit 1; }
for tool in $SHIPPED_TOOLS; do
    if ! printf '%s\n' "$image_files" | grep -qxF "./bin/$tool"; then
        echo "FAIL: /bin/$tool is not in the Indium image"
        exit 1
    fi
done
root_volume "$WORK/esp" "$PRISM_CMDLINE" "$WORK/image.tar" && root_volume_image "$WORK/esp" || exit 1
rm -f "$WORK/image.tar"
root_volume_drive "$WORK/esp"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        # The home-persistence machine's own copy: every other
        # phase shares $WORK/vars.fd read-write across its whole run, so by
        # the time this phase boots its UEFI NVRAM (the BootOrder variable
        # OVMF persists across boots in the same vars.fd) may have settled
        # on a boot entry from an earlier phase's machine shape. A fresh
        # copy means this phase's two boots see pristine firmware NVRAM,
        # same as running it standalone.
        cp "$p" "$WORK/home-vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

# The display: `make prism`'s (print-prism-video), a virtio-gpu at the GOP
# mode. The kernel's virtio-gpu driver puts scanout 0 on a guest frame and
# shows it with TRANSFER_TO_HOST_2D and RESOURCE_FLUSH, so a screendump that
# holds the session proves that path. -vga none: QEMU adds its standard VGA
# beside a virtio-gpu-pci, and a screendump would read that one. The vga
# stage boots the std VGA instead, the GOP-only fallback (GPU=vga).
prism_video() {
    make -s --no-print-directory -C "$INDIUM_DIR" print-prism-video \
        GOP_WIDTH="$GOP_WIDTH" GOP_HEIGHT="$GOP_HEIGHT" "$@"
}
read -r -a VGPU_VIDEO <<< "$(prism_video)"
read -r -a VGA_VIDEO <<< "$(prism_video GPU=vga)"
read -r -a VENUS_VIDEO <<< "$(prism_video GPU=venus)"
[ ${#VGPU_VIDEO[@]} -gt 0 ] && [ ${#VGA_VIDEO[@]} -gt 0 ] && [ ${#VENUS_VIDEO[@]} -gt 0 ] \
    || setup_error "make print-prism-video gave no display device"
# The host-visible region the Makefile gives the virtio-gpu, which the
# kernel finds through its capability and reports.
[[ "${VGPU_VIDEO[*]}" =~ hostmem=([0-9]+)M ]] \
    || setup_error "make print-prism-video gave the virtio-gpu no hostmem"
VGPU_HOSTMEM_MIB="${BASH_REMATCH[1]}"

# The machine under test, shared by every boot: q35 with an IOMMU
# (-device intel-iommu,intremap=on,eim=on) in front of the VirtIO NIC, the
# display, the keyboard the display server reads, `make prism`'s
# HD Audio (harland/tools/hda_qemu.sh) on a silent audiodev, the ESP and its
# root pool.
# A boot adds its own serial and display flags; a machine below swaps the
# display by putting other words between machine_head and machine_tail.
mapfile -t hda_devices < <(bash "$ROOT_DIR/projects/harland/tools/hda_qemu.sh" snd0)
machine_head=(
    "${ACCEL_ARGS[@]}" -smp 4 -m 2G
    "-machine" "q35,kernel-irqchip=split"
    -device "intel-iommu,intremap=on,eim=on"
    -device "$NIC_DEV" -netdev "user,id=net0"
)
# The ESP. The loader appends its log to it, which snapshot=on discards.
ESP_DRIVE="format=raw,file=$WORK/esp.img,snapshot=on"
machine_tail=(
    -device "virtio-keyboard-pci,romfile="
    -device "virtio-tablet-pci"
    "${hda_devices[@]}"
    -audiodev "none,id=snd0"
    -no-reboot -monitor none
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE"
    -drive "$ESP_DRIVE"
    "${ROOT_DRIVE[@]}"
)
if [ ${#vars[@]} -gt 0 ]; then machine_tail+=("${vars[@]}"); fi
qemu_machine=("${machine_head[@]}" "${VGPU_VIDEO[@]}" "${machine_tail[@]}")

# on_volume DIR WORD...: ON_VOLUME, the machine WORD... booting the volume DIR
# and its root pool in place of the shared ones.
on_volume() {
    local dir="$1" word
    shift
    ON_VOLUME=()
    for word in "$@"; do
        ON_VOLUME+=("${word//"$WORK/esp"/"$dir"}")
    done
}

# The same machine on the std VGA: the linear framebuffer the firmware's GOP
# set up, which the display scans out by itself. The kernel finds no
# virtio-gpu and the session draws on the GOP frame, as on real hardware.
qemu_vga=("${machine_head[@]}" "${VGA_VIDEO[@]}" "${machine_tail[@]}")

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

# The vulkan boot: its own volume, whose image adds the samples' SPIR-V where
# /bin/vulkan-samples reads it, on a machine whose display is a Venus
# virtio-gpu (projects/prism/docs/GPU.md, "The gate").
# Guest RAM is not fd-backed: with a memfd behind it, QEMU 10.2.1 crashes
# freeing a blob the kernel unmapped (qemu_ram_free -> cpr_delete_fd on the
# blob's nameless region), and the kernel unmaps every blob of a GPU process
# that exits. The kernel presents with 2D commands, not SET_SCANOUT_BLOB,
# so no guest-memory blob needs a dma-buf.
# It runs on the Venus QEMU (boot), on VENUS_ACCEL_ARGS in place of the
# ACCEL_ARGS machine_head opens with: under KVM the guest's PAT holds, so a
# blob the kernel maps WC or UC is not WB.
VULKAN_ESP="$WORK/vulkan-esp"
on_volume "$VULKAN_ESP" "${VENUS_ACCEL_ARGS[@]}" "${machine_head[@]:${#ACCEL_ARGS[@]}}" \
    "${VENUS_VIDEO[@]}" "${machine_tail[@]}"
qemu_venus=("${ON_VOLUME[@]}")

# The same machine with a second virtio-blk-pci disk for /home, the
# Makefile's PRISM_QEMU shape. The boot volume moves off the
# plain `-drive` of ESP_DRIVE every other phase uses
# (which q35 defaults to AHCI/SATA) onto an explicit virtio-blk-pci drive:
# the kernel's STORAGE_BLK_INDEX numbers block devices across every driver
# together (main.ritz's `virtio_blk_init_nth`, kfs.ritz's "block device 1"),
# so with the boot volume left on AHCI, "block device 1" is the AHCI boot
# disk itself, not this phase's storage disk (the root pool's disk is not
# counted) — kfs then (correctly) refuses it as foreign, non-blank data.
# `make prism`'s real PRISM_QEMU never hits
# this because its boot drive is virtio-blk-pci too; this mirrors that.
# The pflash vars drive points at this phase's own vars.fd copy, not the one
# every other phase shares read-write across the whole run: OVMF persists
# its BootOrder NVRAM variable into vars.fd across boots, and this phase's
# differently-wired boot drive should see pristine firmware NVRAM, the same
# as running it standalone, not a stale BootOrder settled by an earlier
# phase's AHCI-attached boot drive.
HOME_QCOW2="$WORK/prism-home.qcow2"
qemu_home=()
for ((i = 0; i < ${#qemu_machine[@]}; i++)); do
    if [ "${qemu_machine[$i]}" = "-drive" ] \
            && [ "${qemu_machine[$((i + 1))]:-}" = "$ESP_DRIVE" ]; then
        qemu_home+=(
            -drive "file=$WORK/esp.img,format=raw,if=none,id=boot,readonly=on"
            -device "virtio-blk-pci,drive=boot,bootindex=1"
        )
        i=$((i + 1))
        continue
    fi
    if [ "${qemu_machine[$i]}" = "-drive" ] \
            && [ "${qemu_machine[$((i + 1))]:-}" = "if=pflash,format=raw,file=$WORK/vars.fd" ]; then
        qemu_home+=(-drive "if=pflash,format=raw,file=$WORK/home-vars.fd")
        i=$((i + 1))
        continue
    fi
    qemu_home+=("${qemu_machine[$i]}")
done
qemu_home+=(
    -drive "file=$HOME_QCOW2,format=qcow2,if=none,id=storage"
    -device "virtio-blk-pci,drive=storage"
)

# The panda machine: `make prism`'s ivshmem window, a 64 MiB
# host file the fake renderer in prism_session.py fills, and its own boot
# volume. /bin/panda opens its assets under /src/rz, the src layer `make
# prism`'s image carries and this run's shared image does not. The panda
# image adds that layer as src_layer.py ships it, so an asset missing from
# the real image is missing here.
PANDA_ESP="$WORK/panda-esp"
PANDA_SHM="$WORK/panda-shm"
on_volume "$PANDA_ESP" "${qemu_machine[@]}"
qemu_panda=("${ON_VOLUME[@]}")
qemu_panda+=(
    -object "memory-backend-file,id=panda-mb,size=64M,mem-path=$PANDA_SHM,share=on"
    -device "ivshmem-plain,memdev=panda-mb"
)

# The steven boot: its image is the dev box's (the
# toolchain's /lib inputs and the monorepo at /src/rz) with steven's share
# directory and the scripted weather session, and its network forwards
# 10.0.2.100:80 to weather_responder.py on the host, one run per connection.
STEVEN_ESP="$WORK/steven-esp"
STEVEN_FORWARD="guestfwd=tcp:10.0.2.100:80-cmd:python3 $SCRIPT_DIR/weather_responder.py"
# The session compiles the app and the libraries it imports (grab, http,
# cryptosec, libnet) on the guest: about a minute under KVM, a quarter of an
# hour under TCG, so the session's budget is ACCEL's; stage_steven sets it.
STEVEN_SESSION_S=0
on_volume "$STEVEN_ESP" "${qemu_machine[@]}"
qemu_steven=()
for word in "${ON_VOLUME[@]}"; do
    [ "$word" = "user,id=net0" ] && word="user,id=net0,$STEVEN_FORWARD"
    qemu_steven+=("$word")
done

# The session boot types a command three rows long, a key every 0.1 s
# (fbcon_screen KEY_GAP_S): about 40 s of keys at 1600x900.
LONG_LINE_S=60

# The build boot: the dev box's image with steven as a package of its own.
BUILD_ESP="$WORK/build-esp"
on_volume "$BUILD_ESP" "${qemu_machine[@]}"
qemu_build=("${ON_VOLUME[@]}")
# How long the guest's cold build of steven may take, the flicks included.
BUILD_SESSION_S=0

# The split and the elevate stage's roots carry what swaps authd while a login
# runs (projects/harland/tools/authd_swap_files.sh); its checker polls, so no
# other stage has it.
SPLIT_ESP="$WORK/split-esp"
on_volume "$SPLIT_ESP" "${qemu_machine[@]}"
qemu_split=("${ON_VOLUME[@]}")

# The elevate boot: its image adds an app registry whose elevate-probe
# may ask for power, which no shipped registry allows a program but the
# terminal.
ELEVATE_ESP="$WORK/elevate-esp"
on_volume "$ELEVATE_ESP" "${qemu_machine[@]}"
qemu_elevate=("${ON_VOLUME[@]}")

# ON_VOLUME for a boot whose root disk takes writes and that may reboot.
on_writable_volume() {
    local word words=()
    on_volume "$@"
    for word in "${ON_VOLUME[@]}"; do
        [ "$word" = "-no-reboot" ] || words+=("${word/id=root,readonly=on/id=root}")
    done
    ON_VOLUME=("${words[@]}")
}
UPDATE_ESP="$WORK/update-esp"
on_writable_volume "$UPDATE_ESP" "${qemu_machine[@]}"
qemu_update=("${ON_VOLUME[@]}")
TRUST_ESP="$WORK/trust-esp"
on_writable_volume "$TRUST_ESP" "${qemu_machine[@]}"
qemu_trust=("${ON_VOLUME[@]}")
# The a11y boot: its image is a developer's, with the program that asks for
# the windows' trees and a key to log in with, and its sshd is forwarded.
A11Y_ESP="$WORK/a11y-esp"
A11Y_PORT="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
on_volume "$A11Y_ESP" "${qemu_machine[@]}"
qemu_a11y=()
for word in "${ON_VOLUME[@]}"; do
    [ "$word" = "user,id=net0" ] && word="user,id=net0,hostfwd=tcp:127.0.0.1:$A11Y_PORT-:22"
    qemu_a11y+=("$word")
done
IRIS_MCP="$PROJECTS_DIR/iris-preview/build/debug/iris-mcp"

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
    [ "$scenario" = "vga" ] && machine=("${qemu_vga[@]}")
    [ "$scenario" = "doom" ] && vk=(--doom)
    [ "$scenario" = "idle" ] && vk=(--idle)
    [ "$scenario" = "pools" ] && vk=(--pools)
    [ "$scenario" = "dash" ] && vk=(--dash --kernel-elf "$KERNEL_ELF")
    [ "$scenario" = "dash" ] && [ "${PRISM_DASH_NET:-1}" = "1" ] \
        && vk+=(--dash-net "$PROJECTS_DIR/rperf/build/debug/rperf")
    if [ "$scenario" = "panda" ]; then
        vk=(--panda "$PANDA_SHM")
        machine=("${qemu_panda[@]}")
    fi
    local timeout="$TIMEOUT"
    if [ "$scenario" = "session" ]; then
        vk=(--long-line)
        timeout=$((TIMEOUT + LONG_LINE_S))
    fi
    # Two Stevens start and the desktop rests before the pools are read.
    [ "$scenario" = "pools" ] && timeout=$((TIMEOUT + POOLS_SESSION_S))
    local display=(-display none)
    if [ "$scenario" = "vulkan" ]; then
        vk=(--vulkan-sweep)
        machine=("${qemu_venus[@]}")
        display=(-display "egl-headless,rendernode=$VENUS_RENDER_NODE")
        timeout=$((TIMEOUT + VULKAN_SWEEP_S))
    fi
    if [ "$scenario" = "vkmem" ]; then
        vk=(--vulkan-memprobe)
        machine=("${qemu_venus[@]}")
        display=(-display "egl-headless,rendernode=$VENUS_RENDER_NODE")
    fi
    if [ "$scenario" = "vkcube-gpu" ]; then
        # The display's own picture is read over VNC: guest memory is the
        # session's back buffer.
        vk=(--vkcube-gpu --vnc "$SOCK_DIR/$name-vnc.sock")
        machine=("${qemu_venus[@]}")
        display=(-display "${VENUS_DISPLAY:-egl-headless,rendernode=$VENUS_RENDER_NODE}"
                 -vnc "unix:$SOCK_DIR/$name-vnc.sock")
    fi
    if [ "$scenario" = "steven" ]; then
        vk=(--steven --steven-session-s "$STEVEN_SESSION_S")
        machine=("${qemu_steven[@]}")
        timeout=$((TIMEOUT + STEVEN_SESSION_S))
    fi
    if [ "$scenario" = "build" ]; then
        vk=(--build)
        machine=("${qemu_build[@]}")
        timeout=$((TIMEOUT + BUILD_SESSION_S))
    fi
    local qemu=(qemu-system-x86_64 -audio none) esp="$WORK/esp"
    if [ "${machine[*]}" = "${qemu_venus[*]}" ]; then
        qemu=("$VENUS_QEMU" -audio none)
        esp="$VULKAN_ESP"
    fi
    [ "$scenario" = "build" ] && esp="$BUILD_ESP"
    # The M1.5 and prismd stages rewrite the ESP's cmdline. With a serial log,
    # prism_session.py times the splash keys by the kernel's log-input lines.
    local words="$PRISM_CMDLINE"
    [ "$serial" = none ] || words="log-input $PRISM_CMDLINE"
    volume_words "$esp" "$words" || return 1
    python3 "$SCRIPT_DIR/prism_session.py" watch --qmp "$SOCK_DIR/$name-qmp.sock" \
        --shots "$dir" --timeout "$timeout" ${vk[@]+"${vk[@]}"} -- \
        "${qemu[@]}" "${machine[@]}" -serial "$serial" "${display[@]}"
}

# One boot of the /home-persistence machine (qemu_home): `write` logs in and
# redirects a token into a file under /home/harland, `read` logs in and cats
# it back. Both boot the same HOME_QCOW2, built fresh by
# run_home_persist_stage before the write boot and left alone for the read
# boot, so the read boot proves a reboot of the same disk, not a reformat.
# The M1.5 and prismd stages rewrite the shared ESP's cmdline, so this boot
# writes `make prism`'s own before it starts: under `-- mode=prismd` init
# powers off after one client, before the login.
boot_home() {
    local name="$1" home_persist="$2"
    local dir="$WORK/$name"
    mkdir -p "$dir"
    volume_words "$WORK/esp" "$PRISM_CMDLINE" || return 1
    python3 "$SCRIPT_DIR/prism_session.py" watch --qmp "$SOCK_DIR/$name-qmp.sock" \
        --shots "$dir" --timeout "$TIMEOUT" --home-persist "$home_persist" -- \
        qemu-system-x86_64 -audio none "${qemu_home[@]}" -serial none -display none
}

# The /home-persistence gate: a fresh
# qcow2 disk, a boot that writes a token under /home/harland, a second boot
# of the SAME disk that reads it back. Without a persistent /home (or
# without init's mkdir of the home) the write boot's /home/harland does not
# exist on the mounted pool, so nothing survives to the second
# boot; a disk that was wrongly reformatted on the second boot would lose it
# the same way. Either failure shows up as the read boot's `cat` printing
# nothing back.
run_home_persist_stage() {
    local hp_rc=0
    rm -f "$HOME_QCOW2"
    qemu-img create -f qcow2 "$HOME_QCOW2" 512M >/dev/null \
        || { echo "FAIL: could not create the scratch /home disk" >&2; return 1; }

    local out_write
    out_write="$(boot_home home-write write)" || hp_rc=1
    printf '%s\n' "$out_write"
    if ! printf '%s\n' "$out_write" | grep -qF "PASS"; then
        echo "FAIL: boot 1 (fresh /home disk) did not write the persist file, or a /home save was slow or stalled the session (AGAST #6083, #6089)" >&2
        hp_rc=1
    fi
    for marker in "HOME SAVE 1 MiB" "KEYLAG home-save"; do
        if ! printf '%s\n' "$out_write" | grep -qF "$marker"; then
            echo "FAIL: boot 1 did not report '$marker' (AGAST #6089)" >&2
            hp_rc=1
        fi
    done

    if [ "$hp_rc" -eq 0 ]; then
        local out_read
        out_read="$(boot_home home-read read)" || hp_rc=1
        printf '%s\n' "$out_read"
        if ! printf '%s\n' "$out_read" | grep -qF "HOME READ prism-home-persists"; then
            echo "FAIL: boot 2 (same /home disk) did not read back boot 1's write (AGAST #6083)" >&2
            hp_rc=1
        fi
    fi

    [ "$hp_rc" -eq 0 ] && echo "PASS: /home persists across a reboot of the same disk (AGAST #6083)"
    return "$hp_rc"
}

# The Makefile side of the /home-persistence gate: `make prism-image`
# must never touch PRISM_STORAGE. A separate script (it needs its own
# `make` invocations, not QEMU) that this gate runs too. It builds with the
# OS layer's compiler, so its first build reuses the objects build_os.sh left
# in the tree instead of recompiling the kernel and every package.
run_home_rebuild_check() {
    COMPILER="$OS_COMPILER" bash "$SCRIPT_DIR/test_prism_home_rebuild.sh"
}

# M1.5: the split session (prismd + one fullscreen prismterm). prism_m1.py
# starts QEMU, attaches the serial log init's ready message arrives on, and
# drives the terminal through QMP.
boot_split() {
    local dir="$WORK/m1"
    mkdir -p "$dir"
    authd_swap_files "$WORK/swap" || { echo "FAIL: signing the authd builds failed" >&2; return 1; }
    image_volume "$SPLIT_ESP" "-- mode=prism-v2" "${AUTHD_SWAP_ARGS[@]}" || return 1
    python3 "$SCRIPT_DIR/prism_m1.py" watch --qmp "$SOCK_DIR/m1-qmp.sock" \
        --serial "$WORK/m1-serial.log" --shots "$dir" --timeout "$TIMEOUT" -- \
        qemu-system-x86_64 -audio none "${qemu_split[@]}" -display none
}

# The split session to its first prompt, then commands elevated with `sudo`
# (prism_m1.py elevate), with a second login in it, so it has half another
# boot's time more.
boot_elevate() {
    local dir="$WORK/elevate"
    mkdir -p "$dir"
    authd_swap_files "$WORK/elevate-swap" || { echo "FAIL: signing the authd builds failed" >&2; return 1; }
    image_volume "$ELEVATE_ESP" "-- mode=prism-v2" "${AUTHD_SWAP_ARGS[@]}" \
        --file "$SCRIPT_DIR/elevate_apps.conf:/etc/prism/apps.conf" || return 1
    python3 "$SCRIPT_DIR/prism_m1.py" elevate --qmp "$SOCK_DIR/elevate-qmp.sock" \
        --serial "$WORK/elevate-serial.log" --shots "$dir" --timeout "$((TIMEOUT * 3 / 2))" -- \
        qemu-system-x86_64 -audio none "${qemu_elevate[@]}" -display none
}

# The volume at $1 for a boot that updates its system: a system dataset with
# the echo service, the development keys in $2 and the packages in $3. The
# services log to the console.
update_volume() {
    pack_image "$1.tar" --dev-keys "$2" \
        --file "$INDIUM_DIR/test/fixtures/update/echo.toml:/etc/services/echo.toml" \
        --dir "$3:/share/update" \
        && root_volume "$1" "-- mode=prism-v2 services-log=console" "$1.tar" base \
        && root_volume_image "$1" \
        || { echo "FAIL: building the volume $1 failed"; return 1; }
    rm -f "$1.tar"
}

# The split session to its first prompt, then a package installed through
# the trusted prompt (prism_m1.py update). The services log to the console.
boot_update() {
    local dir="$WORK/update" pkgs="$WORK/update/packages" keys="$WORK/update/keys" release
    mkdir -p "$pkgs"
    for release in 2 3; do
        python3 "$PROJECTS_DIR/harland/tools/make_rzpkg.py" --keys "$keys" \
            --name echo --version "$release.0" --sequence "$release" \
            --file "$INITRAMFS_TEST/name_echo_b.elf:/test/name_echo_a" -o "$pkgs/echo-$release.rzpkg" \
            || { echo "FAIL: packing echo release $release failed"; return 1; }
    done
    # Another release number in the signed index
    sed 's/^sequence = 2$/sequence = 9/' "$pkgs/echo-2.rzpkg" > "$pkgs/bad.rzpkg"
    update_volume "$UPDATE_ESP" "$keys" "$pkgs" || return 1
    python3 "$SCRIPT_DIR/prism_m1.py" update --qmp "$SOCK_DIR/update-qmp.sock" \
        --serial "$WORK/update-serial.log" --shots "$dir" --timeout "$((TIMEOUT * 2))" -- \
        qemu-system-x86_64 -audio none "${qemu_update[@]}" -display none
}

# The split session with its accessibility endpoint on, worked by the host's
# iris-mcp on a QMP socket of its own.
boot_a11y() {
    local dir="$WORK/a11y"
    mkdir -p "$dir/keys"
    ssh-keygen -q -t ed25519 -N "" -C a11y -f "$dir/key" || return 1
    cp "$dir/key.pub" "$dir/keys/$LOGIN_NAME"
    image_volume "$A11Y_ESP" "-- mode=prism-v2 sshd=on a11y=on" \
        --file "$INITRAMFS_TEST/prism-a11y.elf:/bin/prism-a11y" \
        --dir "$dir/keys:/etc/sshd/authorized_keys" || return 1
    python3 "$SCRIPT_DIR/prism_a11y.py" --iris-mcp "$IRIS_MCP" --iris-qmp "$SOCK_DIR/a11y-iris.sock" \
        --guest "ssh -F /dev/null -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=yes -o IdentitiesOnly=yes -o LogLevel=ERROR -i $dir/key -p $A11Y_PORT $LOGIN_NAME@127.0.0.1" \
        --qmp "$SOCK_DIR/a11y-qmp.sock" --serial "$WORK/a11y-serial.log" --shots "$dir" --timeout "$TIMEOUT" -- \
        qemu-system-x86_64 -audio none "${qemu_a11y[@]}" -display none \
        -qmp "unix:$SOCK_DIR/a11y-iris.sock,server=on,wait=off"
}

# `rz key` as a developer whose home is $1, with this account's build cache.
key_of() {
    XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}" HOME="$1" "$PROJECTS_DIR/../rz" key "$2"
}

# The split session to its first prompt, then a developer's root trusted
# through the trusted prompt and a package of theirs installed (prism_m1.py
# trust).
boot_trust() {
    local dir="$WORK/trust" pkgs="$WORK/trust/packages" who fingerprint
    mkdir -p "$pkgs" "$dir/mine" "$dir/other"
    for who in mine other; do
        key_of "$dir/$who" init || { echo "FAIL: rz key init failed for $who"; return 1; }
        python3 "$PROJECTS_DIR/harland/tools/make_rzpkg.py" --keys "$dir/$who/.config/rz/keys" \
            --name echo --version 2.0 --sequence 2 \
            --file "$INITRAMFS_TEST/name_echo_b.elf:/test/name_echo_a" -o "$pkgs/$who.rzpkg" \
            || { echo "FAIL: packing $who's echo failed"; return 1; }
    done
    cp "$dir/mine/.config/rz/keys/root.pub" "$pkgs/mine.pub"
    fingerprint="$(key_of "$dir/mine" show)" || { echo "FAIL: rz key show failed"; return 1; }
    update_volume "$TRUST_ESP" "$dir/dev" "$pkgs" || return 1
    python3 "$SCRIPT_DIR/prism_m1.py" trust --qmp "$SOCK_DIR/trust-qmp.sock" --fingerprint "$fingerprint" \
        --serial "$WORK/trust-serial.log" --shots "$dir" --timeout "$((TIMEOUT * 2))" -- \
        qemu-system-x86_64 -audio none "${qemu_trust[@]}" -display none
}

# The split session to its first prompt, then the parts PRISM_APPS names, in
# that one login (prism_m1.py apps), so it has two and a half times another
# boot's time. The HD Audio output is captured to apps/out.wav.
boot_apps() {
    local dir="$WORK/apps"
    mkdir -p "$dir"
    volume_words "$WORK/esp" "-- mode=prism-v2" || return 1
    local machine=() word
    for word in "${qemu_machine[@]}"; do
        if [ "$word" = "none,id=snd0" ]; then
            word="wav,id=snd0,path=$dir/out.wav,out.frequency=48000"
        fi
        machine+=("$word")
    done
    python3 "$SCRIPT_DIR/prism_m1.py" apps --parts "$PRISM_APPS" --bin-dir "$INITRAMFS_BIN" --qmp "$SOCK_DIR/apps-qmp.sock" \
        --serial "$WORK/apps-serial.log" --shots "$dir" --timeout "$((TIMEOUT * 5 / 2))" -- \
        qemu-system-x86_64 -audio none "${machine[@]}" -display none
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

# What the chord phases print, in order.
CHORD_MARKERS=(
    "CHORD Alt+Enter split the right pane"
    "CHORD Alt+Space three columns"
    "CHORD Alt+Space three rows"
    "CHORD Alt+Space bento"
    "CHORD Alt+Space full"
    "CHORD Alt+Space back to tiled"
    "CHORD held Alt+Space fired once"
    "CHORD Alt+Tab moved the focus"
    "CHORD Alt+Shift+Tab moved the focus back"
    "CHORD Alt+2..Alt+9, Alt+0 each showed its empty desktop"
    "CHORD Alt+Enter on desktop 10, one pane fills it"
    "CHORD Alt+1 showed desktop 1's three rows, desktop 10 occupied"
    "CHORD Alt+0 showed desktop 10's pane as it was"
    "CHORD exit closed desktop 10's last pane, the desktop is empty"
    "CHORD Alt+Shift+Enter split the pane, the new one below it"
    "CHORD Alt+Enter split the lower pane, the new one beside it"
    "CHORD Alt+[ selected the pane before, no tile moved"
    "CHORD Alt+] selected the pane after, no tile moved"
    "CHORD Alt+] wrapped to the first pane, no tile moved"
    "CHORD Alt+Down selected the lower-left tile, no tile moved"
    "CHORD Alt+Right selected the tile to its right, no tile moved"
    "CHORD Alt+Up selected the top tile, no tile moved"
    "CHORD Alt+Shift+Down swapped the top tile with the lower-left one"
    "CHORD Alt+Shift+Up swapped them back"
    "CHORD Alt+Shift+] moved the selected pane one place later"
    "CHORD Alt+V selected the lower-left pane's top border"
    "CHORD Up moved the border one step up"
    "CHORD Alt+V again selected its right border"
    "CHORD Right moved the border one step right"
    "CHORD Enter left resize mode, the sizes kept"
    "CHORD Alt+Space showed columns, the overlay named it"
    "CHORD Alt+Backslash showed rows, the overlay named it"
    "CHORD exit closed desktop 10's three panes"
    "CHORD exit retiled two rows"
    "CHORD exit retiled one pane filling the screen"
    "LAUNCHER Alt+\` showed the launcher"
    "LAUNCHER term + Enter ran Terminal in a new tiled pane"
    "LAUNCHER Escape put it away, the pane is whole"
    "FIND e1m1 listed DOOM's WAD in the launcher"
    "OPEN Enter on e1m1.wad started DOOM"
    "OPEN DOOM plays the WAD it was given: STBAR under the view"
    "OPEN Ctrl-C ended DOOM and closed its pane"
)

frame_time() { printf '%s\n' "$1" | awk '/^FRAME /{print $2}'; }
# The GOP mode prism_session.py prints for the first frame, WxH.
resolution() { printf '%s\n' "$1" | awk '/^RESOLUTION /{print $2; exit}'; }

# One boot of `-- mode=prismd`: no screen reader, because init's exit powers
# the machine off and the serial log carries what prismd and its client
# printed. It needs no NIC: init starts no network service in this mode. A
# virtio tablet on QMP walks the pointer across the client's two surfaces
# (prismd_pointer.py walk) while the machine runs. The cmdline is rewritten
# in the shared ESP; a later boot writes its own.
boot_prismd() {
    local dir="$WORK/prismd"
    local serial="$dir/serial.log"
    mkdir -p "$dir"
    volume_words "$WORK/esp" "-- mode=prismd" || return 1
    local pvars=()
    for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
        if [ -f "$p" ]; then
            cp "$p" "$WORK/prismd-vars.fd"
            pvars=(-drive "if=pflash,format=raw,file=$WORK/prismd-vars.fd")
            break
        fi
    done
    rm -f "$SOCK_DIR/prismd-qmp.sock"
    python3 "$SCRIPT_DIR/prismd_pointer.py" walk --serial "$serial" \
        --qmp "$SOCK_DIR/prismd-qmp.sock" --timeout "$TIMEOUT" 2>"$dir/walk.log" &
    local walker=$! rc=0
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
        -machine q35 \
        "${VGPU_VIDEO[@]}" \
        -device "virtio-keyboard-pci,romfile=" \
        -device "virtio-tablet-pci" \
        -qmp "unix:$SOCK_DIR/prismd-qmp.sock,server=on,wait=off" \
        -serial "file:$serial" -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${pvars[@]}" \
        -drive "$ESP_DRIVE" "${ROOT_DRIVE[@]}" >/dev/null 2>&1 || rc=$?
    wait "$walker" || cat "$dir/walk.log" >&2
    return "$rc"
}

# PRISMD_BOOTS boots of `-- mode=prismd`, each checked in full: init hands
# each child its endpoint at spawn, so no boot depends on where a grant
# lands. A boot's log is kept as prismd/serial.log for the tail below.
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
                      "prismd: surface 2 320x192" \
                      "prismd: frame 1 composite" "prismd: sample at" "rgb 255 0 0" \
                      "prism_client: filled 64x48" "prism_client: frame 1 for surface 1" \
                      "prism_client: filled 320x192" "prism_client: frame 1 for surface 2" \
                      "[init_prismd] client exited 0" "[init_prismd] prismd exited 0"; do
            if ! grep -aqF "$marker" "$WORK/prismd/serial.log" 2>/dev/null; then
                echo "FAIL: mode=prismd boot $n/$PRISMD_BOOTS did not report '$marker' (AGAST #5555)" >&2
                boot_failed=1
            fi
        done
        if ! python3 "$SCRIPT_DIR/prismd_pointer.py" check --serial "$WORK/prismd/serial.log"; then
            echo "FAIL: mode=prismd boot $n/$PRISMD_BOOTS: the pointer did not enter and leave each surface in its own coordinates (AGAST #5892)" >&2
            boot_failed=1
        fi
        if [ "$boot_failed" -ne 0 ]; then
            echo "----- mode=prismd boot $n serial log (tail) -----" >&2
            tail -40 "$WORK/prismd/serial.log" 2>/dev/null | sed 's/^/  prismd: /' >&2
            failed=1
        fi
        n=$((n + 1))
    done
    [ "$failed" -eq 0 ] && echo "PASS: $PRISMD_BOOTS mode=prismd boot(s): prismd took a client, composited its two surfaces, logged a frame time, routed the pointer's enter, leave and grab to each, and stopped"
    return "$failed"
}

# M1.5/M2: the greeter, a login and a live shell in a prismterm surface on
# prismd, then the greeter again, under `-- mode=prism-v2`. The
# harness selftest runs first, so a broken decoder is reported as itself
# rather than as a failed boot.
run_split_stage() {
    if ! python3 "$SCRIPT_DIR/prism_m1.py" selftest; then
        echo "FAIL: the M1.5 gate harness selftest failed (AGAST #5559)" >&2
        return 1
    fi
    local m1_rc=0 out_m1
    out_m1="$(boot_split)" || m1_rc=1
    printf '%s\n' "$out_m1"
    if [ "$m1_rc" -eq 0 ]; then
        for marker in "READY " "SPLASH " "GREETER " "KEYLAG greeter" "DENIED greeter" "TERM " "JOB login 1" "JOB login 2" "TAB " "ECHO " \
                      "MOUNTS " "CLEAR " "COLOUR " "GLASS " "SWAP swap" "LOCK " "WRONG " "UNLOCK " "NOLEAK " "SWAP unhealthy" "SWAP rollback" "DOOM " "NEWGAME " "WALK " "QUIT " "BACK " "SECOND " "LOGOUT " "KEYLAG logout" "DENIED logout" "GONE " "SAMEPID " "RELOGIN " \
                      "PASS: make prism boots splash, greeter, a live shell"; do
            if ! printf '%s\n' "$out_m1" | grep -qF "$marker"; then
                echo "FAIL: the split Prism boot did not report '$marker' (AGAST #5717)" >&2
                m1_rc=1
            fi
        done
    fi
    if grep -aqF "running the v1 session" "$WORK/m1-serial.log" 2>/dev/null; then
        echo "FAIL: -- mode=prism-v2 fell back to the v1 session (AGAST #5652)" >&2
        m1_rc=1
    fi
    # prismd presents each frame it composites; the kernel flips to it.
    if grep -aqF "prismd: present failed" "$WORK/m1-serial.log" 2>/dev/null; then
        echo "FAIL: the kernel refused prismd's present (AGAST #5591):" >&2
        grep -aF "present failed" "$WORK/m1-serial.log" | sed 's/^/  m1: /' >&2
        m1_rc=1
    fi
    if [ "$m1_rc" -ne 0 ] && [ -f "$WORK/m1-serial.log" ]; then
        echo "----- mode=prism-v2 serial log (tail) -----" >&2
        tail -40 "$WORK/m1-serial.log" | sed 's/^/  m1: /' >&2
    fi
    return "$m1_rc"
}

# The fullscreen-client boot: `doom` from the terminal maps the frame, gets
# the keys (Enter picks NEW GAME, Up walks, Left turns), draws frame after
# frame, and Ctrl-C returns to a prompt no DOOM key reached. DOOM PACE: its
# game ran 35 tics a second of play and the walk covered what 35 tics a
# second of held forward do, each within 10%, at whatever frame rate it drew.
run_doom_boot() {
    local doom_rc=0 out_doom marker
    out_doom="$(boot doom none doom)" || doom_rc=1
    printf '%s\n' "$out_doom"
    for marker in "DOOM MENU" "DOOM WALK" "DOOM BAR" "DOOM FRAMES" "DOOM EXIT" "DOOM PACE"; do
        if ! printf '%s\n' "$out_doom" | grep -qF "$marker"; then
            echo "FAIL: the DOOM boot did not report '$marker' (AGAST #5661, #5818)" >&2
            doom_rc=1
        fi
    done
    return "$doom_rc"
}

# The size check: a session boot's first frame is the GOP
# mode, and one under 1400x900 is the firmware's default mode, not the one
# this boot asked for. $1 names the boot, $2 is its output.
frame_large_enough() {
    local size w h
    size="$(resolution "$2")"
    w="${size%x*}"
    h="${size#*x}"
    if [ -z "$size" ] || [ "$w" -lt "$GOP_MIN_WIDTH" ] || [ "$h" -lt "$GOP_MIN_HEIGHT" ]; then
        echo "FAIL: the $1 boot's frame is '${size}', under ${GOP_MIN_WIDTH}x${GOP_MIN_HEIGHT}" >&2
        return 1
    fi
}

# The display check of a boot on `make prism`'s virtio-gpu: the kernel
# brought the device up at the GOP mode and found its host-visible memory,
# and the session's frame is that mode, read back from the device's
# scanout. $1 is the boot's serial log, $2 its output.
vgpu_up() {
    if [ "$(resolution "$2")" != "${GOP_WIDTH}x${GOP_HEIGHT}" ]; then
        echo "FAIL: the virtio-gpu session's frame is $(resolution "$2"), not ${GOP_WIDTH}x${GOP_HEIGHT} (AGAST #5961)" >&2
        return 1
    fi
    if ! grep -aqF "[OK] VirtIO GPU" "$1" \
            || ! grep -aqF "Scanout 0: ${GOP_WIDTH}x${GOP_HEIGHT}" "$1" \
            || ! grep -aqE "Host-visible memory: 0x[0-9A-Fa-f]+, ${VGPU_HOSTMEM_MIB} MiB" "$1"; then
        echo "FAIL: the kernel did not bring the virtio-gpu up at ${GOP_WIDTH}x${GOP_HEIGHT} (AGAST #5821):" >&2
        grep -aE "VirtIO GPU|Scanout 0|Features:|Host-visible" "$1" | sed 's/^/  serial: /' >&2
        return 1
    fi
    # Presents flip between two resources over the frame, so a screendump
    # (the resource on the scanout) never holds a half-copied frame.
    if ! grep -aqF "Page flip: resources 1 and 2" "$1"; then
        echo "FAIL: the kernel's virtio-gpu does not flip pages (AGAST #5591):" >&2
        grep -aE "Page flip" "$1" | sed 's/^/  serial: /' >&2
        return 1
    fi
}

# The firmware, loader and kernel's share of a boot, from the kernel's own
# timestamps in its serial log.
boot_times() {
    printf '%s: ' "$1"
    python3 "$SCRIPT_DIR/prism_session.py" boot-times "$2"
}

# The session with no serial port: the login, the shell on its pty, the
# tools, the WM chords and the logout, all read off the screen.
stage_session() {
    local rc=0 out marker
    out="$(boot no-serial none session)" || rc=1
    printf '%s\n' "$out"
    if [ "$rc" -eq 0 ]; then
        for marker in "TILE one terminal tile inside the margin" \
                      "ECHO before Enter" "MIDLINE insert at the caret" "CLEAR" \
                      'TOOL echo $HOME $USER $LOGNAME $SHELL' "TOOL ssh-keygen -l" \
                      "TOOL /bin/deckard --help" "TOOL /bin/grab --help" "TOOL /bin/ssh-keygen -h" \
                      "CTRL-C stopped ping" "TILING both tiles" "TILING closed, one pane fills the screen" \
                      "LONG LINE every letter on the rows it wraps to" \
                      "LONG LINE an insert in its first row redraws every row" "LONG LINE echoed" \
                      "${CHORD_MARKERS[@]}" \
                      "KEYLAG login" "KEYLAG relogin" \
                      "DENIED" "DESKTOP empty with the clock, no terminal" \
                      "SESSION exit closed the last terminal, the desktop stays" \
                      "QUIT Alt+Shift+Q logged out" "LOGOUT the login came back" \
                      "RELOGIN denied a wrong password" "RELOGIN terminal"; do
            if ! printf '%s\n' "$out" | grep -qF "$marker"; then
                echo "FAIL: the Prism terminal did not report '$marker' (AGAST #5474)" >&2
                rc=1
            fi
        done
        frame_large_enough "no serial" "$out" || rc=1
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: make prism boots the Indium session, no serial console"
    echo "PASS: the splash is the Indium art with a translucent bar, the login one field under it"
    echo "PASS: the terminal sits on the Indium wallpaper"
    echo "PASS: each key of both wrong passwords reached the login field within the key budget"
    echo "PASS: the shell echoed keys before Enter, the editor inserted at the caret, and clear left only a prompt"
    echo "PASS: one Ctrl-C stopped a running ping and returned the prompt"
    echo "PASS: the login opens an empty desktop with its clock, the last terminal's exit keeps the session, and Alt+Shift+Q logs out"
    echo "PASS: Alt+Enter tiles terminals, Alt+Space cycles the layout, Alt+1..Alt+0 switch among ten desktops, exit retiles, and Alt+\` launches into a tile"
    echo "PASS: the terminal has the default account's HOME, USER, LOGNAME and SHELL, and ssh-keygen finds ~/.ssh"
    echo "PASS: deckard --help, grab --help and ssh-keygen -h ran from the shell"
    echo "PASS: Indium renders at $(resolution "$out") (min ${GOP_MIN_WIDTH}x${GOP_MIN_HEIGHT})"
    echo "Indium first frame, no serial: $(frame_time "$out")s"
}

# The same session with COM1 on a file: COM1 is where a program init ran at
# boot would write, so its transcript proves init runs none, and it carries
# what the session logs about the logout and the focus changes.
# The splash followed /sys/boot/progress: the steps the session read only
# rise, and the last is the total.
boot_progress_reached_total() {
    local steps last
    steps="$(grep -aoE 'prism: boot step [0-9]+ of [0-9]+' "$1" | head -n 200)"
    if [ -z "$steps" ]; then
        echo "FAIL: the session logged no boot progress" >&2
        return 1
    fi
    if ! printf '%s\n' "$steps" | awk '{ if ($4 + 0 < prev) bad = 1; prev = $4 + 0; last = $4 + 0; total = $6 + 0 }
            END { exit (bad || last != total) }'; then
        echo "FAIL: boot progress fell or did not reach its total:" >&2
        printf '%s\n' "$steps" | sed 's/^/  /' >&2
        return 1
    fi
    echo "PASS: /sys/boot/progress rose to its total ($(printf '%s\n' "$steps" | tail -n 1 | cut -d' ' -f3-))"
}

stage_serial() {
    local rc=0 out log="$WORK/serial.log" pids rims px screen_px
    out="$(boot serial "file:$WORK/serial.log")" || rc=1
    printf '%s\n' "$out"
    boot_times serial "$log"
    root_volume_booted "$log" || return 1
    if [ "$rc" -eq 0 ]; then
        # A logout returns to the login in the same session process: both
        # logins announce the same pid on COM1, with the logout between them.
        pids="$(login_pids "$log")"
        if ! same_session_pid "$pids" || ! grep -aqF 'prism: logged out' "$log"; then
            echo "FAIL: logout did not return to the login in the same session process (pids: ${pids:-none})" >&2
            rc=1
        fi
        # Alt+Tab recolours the two panes' rims and nothing else: the
        # session's two Alt+Tabs each log a rims-only frame, `prism: frame
        # rims <n>px`, a sliver of the screen, never a whole repaint.
        rims="$(grep -aoE 'prism: frame rims [0-9]+px' "$log" | grep -oE '[0-9]+')"
        screen_px=$((GOP_WIDTH * GOP_HEIGHT))
        if [ "$(printf '%s\n' "$rims" | grep -c .)" -lt 2 ]; then
            echo "FAIL: two Alt+Tabs logged fewer than two rims-only frames (AGAST #5743)" >&2
            rc=1
        fi
        for px in $rims; do
            if [ "$px" -ge $((screen_px / 10)) ]; then
                echo "FAIL: a focus change repainted ${px}px of ${screen_px}px, not the rims (AGAST #5743)" >&2
                rc=1
            fi
        done
        # The flick: 100 pointer moves between two panes at 20 Hz, each
        # crossing moving the focus. The session's report of it is on COM1
        # and prism_session.py has held it to the pointer's budget.
        if ! printf '%s\n' "$out" | grep -qE '^FLICK [0-9]+ moves, '; then
            echo "FAIL: the session did not report the pointer flick on COM1 (AGAST #6357)" >&2
            rc=1
        fi
        frame_large_enough "serial file" "$out" || rc=1
        vgpu_up "$log" "$out" || rc=1
        boot_progress_reached_total "$log" || rc=1
    fi
    # init starts the session and nothing else: no tool's version or usage
    # line, and no line of init's about running one, is on COM1.
    if [ ! -f "$log" ]; then
        echo "FAIL: the serial-file boot wrote no serial log" >&2
        rc=1
    elif grep -aqE 'rz 0\.1\.0|[Uu]sage: (ssh|scp|ssh-keygen|deckard|grab)\b|\[init_prism\] /bin/(rz|ssh|scp|ssh-keygen|deckard|grab) ' "$log"; then
        echo "FAIL: init ran a program besides the session at boot:" >&2
        grep -aE 'rz 0\.1\.0|[Uu]sage: (ssh|scp|ssh-keygen|deckard|grab)\b|\[init_prism\] /bin/(rz|ssh|scp|ssh-keygen|deckard|grab) ' "$log" \
            | sed 's/^/  serial: /' >&2
        rc=1
    fi
    bash "$SCRIPT_DIR/../../harland/tools/kernel_complaints.sh" "$log" || rc=1
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: a wrong password was denied, harland logged in, exit logged out, and the login came back in the same process (pid $(login_pids "$log" | head -1))"
    echo "PASS: Alt+Tab repaints only the two rims"
    if printf '%s\n' "$out" | grep -q '^pointer flick INCONCLUSIVE: '; then
        echo "PASS: the focus followed a 20 Hz pointer flick between two panes; the arrow's pace was not judged (pointer flick INCONCLUSIVE above says why)"
    else
        echo "PASS: the arrow kept up with a 20 Hz pointer flick between two panes"
    fi
    echo "PASS: rz, ssh, scp, ssh-keygen, deckard and grab are in the initramfs; init ran none at boot"
    echo "PASS: the kernel scanned the session out on the virtio-gpu at ${GOP_WIDTH}x${GOP_HEIGHT}"
    echo "Indium first frame, serial file: $(frame_time "$out")s"
}

# The PS/2 boot: the same session with no virtio keyboard. The login, the
# shell and both chords are typed on the i8042 keyboard alone.
stage_ps2() {
    local rc=0 out marker
    out="$(boot ps2 none ps2)" || rc=1
    printf '%s\n' "$out"
    if [ "$rc" -eq 0 ]; then
        for marker in "DESKTOP empty with the clock, no terminal" "TILE one terminal tile inside the margin" \
                      "KEYLAG login" "ECHO before Enter" "CLEAR" "CTRL-C stopped ping" "TILING both tiles" "TILING closed, one pane fills the screen" \
                      "${CHORD_MARKERS[@]}"; do
            if ! printf '%s\n' "$out" | grep -qF "$marker"; then
                echo "FAIL: the PS/2-only boot did not report '$marker' (AGAST #5653)" >&2
                rc=1
            fi
        done
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: over PS/2 alone, with no virtio keyboard, the login, the shell and Super+Space / Alt+Tab work"
}

# The GOP fallback: the same session on the std VGA, a machine with no
# virtio-gpu. The kernel must not have found one, and the whole session
# (login, shell, chords) must reach the screen on the frame the firmware's
# GOP set up.
stage_vga() {
    local rc=0 out marker log="$WORK/vga-serial.log"
    out="$(boot vga "file:$log" vga)" || rc=1
    printf '%s\n' "$out"
    boot_times vga "$log"
    if [ "$rc" -eq 0 ]; then
        for marker in "DESKTOP empty with the clock, no terminal" "TILE one terminal tile inside the margin" \
                      "KEYLAG login" "ECHO before Enter" "CLEAR" "TILING both tiles" "${CHORD_MARKERS[@]}"; do
            if ! printf '%s\n' "$out" | grep -qF "$marker"; then
                echo "FAIL: the VGA boot did not report '$marker' (AGAST #5961)" >&2
                rc=1
            fi
        done
        frame_large_enough "VGA" "$out" || rc=1
        if grep -aqF "[OK] VirtIO GPU" "$log"; then
            echo "FAIL: the kernel brought up a virtio-gpu on a machine with none (AGAST #5961)" >&2
            rc=1
        fi
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: on the std VGA alone, the session reaches the GOP frame at $(resolution "$out")"
    echo "Indium first frame, VGA: $(frame_time "$out")s"
}

# The live-resize boot: the virtio-gpu machine on QEMU's D-Bus display, its
# window resized as GTK resizes it (SetUIInfo, the same ui_info) to a
# smaller mode, which keeps the frame, then a larger one, which needs a new
# frame. Each time the kernel must rescan and re-scanout, the display server
# must read the change, and the session must paint the new mode
# (tools/vgpu_resize.py; prism/docs/DISPLAY_RESIZE.md). A second boot,
# `-- mode=prism-v2`, resizes under the greeter, smaller then larger and
# back: each screendump must be the greeter laid out at the new size, not
# left at the old one in a corner (--greeter); the larger mode outgrows its
# buffers, so prismd must grant it bigger ones.
RESIZE_SIZES="1280x720,1920x1200"
GREETER_RESIZE_SIZES="1280x720,1920x1200,1600x900"
resize_boot() {
    local dir="$1" cmdline="$2" sizes="$3"
    shift 3
    mkdir -p "$dir"
    volume_words "$WORK/esp" "$cmdline" || return 1
    python3 "$SCRIPT_DIR/vgpu_resize.py" --serial "$dir/serial.log" --qmp "$SOCK_DIR/${dir##*/}-qmp.sock" \
        --shots "$dir" --sizes "$sizes" --timeout "$TIMEOUT" "$@" -- \
        qemu-system-x86_64 -audio none ${accel[@]+"${accel[@]}"} "${qemu_machine[@]}" \
        -serial "file:$dir/serial.log"
}
stage_resize() {
    local rc=0 out dir="$WORK/resize" greeter="$WORK/resize-greeter"
    out="$(resize_boot "$dir" "$PRISM_CMDLINE" "$RESIZE_SIZES")" || rc=$?
    printf '%s\n' "$out"
    [ "$rc" -eq 3 ] && setup_error "the resize stage needs dbus-daemon and gdbus"
    if [ "$rc" -ne 0 ]; then
        grep -aE "virtio-gpu|\[display\]|Scanout 0" "$dir/serial.log" | sed 's/^/  serial: /' >&2
        return 1
    fi
    echo "PASS: the virtio-gpu window resized live to $RESIZE_SIZES: rescanned, re-scanned out, followed by the session"
    out="$(resize_boot "$greeter" "-- mode=prism-v2" "$GREETER_RESIZE_SIZES" --greeter)" || rc=$?
    printf '%s\n' "$out"
    if [ "$rc" -ne 0 ]; then
        grep -aE "virtio-gpu|\[display\]|prismd: (the display|surface|buffer|refused)" "$greeter/serial.log" \
            | sed 's/^/  greeter serial: /' >&2
        return 1
    fi
    echo "PASS: under -- mode=prism-v2 the greeter followed the window to $GREETER_RESIZE_SIZES, laid out at each size"
}

# The guest-surface boot: `vkcube` splits the screen into the terminal and
# the spinning cube, the resize key swaps the split and resizes the cube,
# the cube keeps turning, and the close key and `vkcube --off` each give the
# pane back to the terminal alone. The screendump is read back through the same
# QMP path, so this is a picture of the session, not a claim about it.
stage_vkcube() {
    local rc=0 out marker
    out="$(boot vkcube none vkcube)" || rc=1
    printf '%s\n' "$out"
    if [ "$rc" -eq 0 ]; then
        for marker in "VK SPLIT" "VK RESIZED" "VK SPIN turned" "VK CLOSED" "VK REOPENED" "VK OFF"; do
            if ! printf '%s\n' "$out" | grep -qF "$marker"; then
                echo "FAIL: the guest-surface boot did not report '$marker' (AGAST #5465)" >&2
                rc=1
            fi
        done
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: vkcube splits the screen, resizes with the layout, spins, and closes by Ctrl-Q and by vkcube --off"
}

stage_doom() {
    run_doom_boot || return 1
    echo "PASS: doom runs from the terminal, walks at 35 tics a second, and Ctrl-C returns a clean prompt"
}

# dash from the terminal: its process table, read across two refreshes,
# has one state word in each STATE cell, well-formed CPU, MEM, I/O, NET and
# (in a table wide enough) CALLS/s cells under their headings and every command readable from the COMMAND
# column; /test/spin, started in the background first,
# shows CPU above 0%, and the guest's rperf, sending to the host's, shows
# NET (unless PRISM_DASH_NET=0); and `q` returns to the prompt. A table
# that stays dash's first frame prints DASH STALL lines: the vCPUs and the
# kernel's state at KERNEL_ELF's symbols (harland tools/stall_dump.py).
stage_dash() {
    local rc=0 out marker markers=("DASH CPU" "DASH TABLE" "DASH QUIT")
    if [ "${PRISM_DASH_NET:-1}" = "1" ]; then
        [ -x "$PROJECTS_DIR/rperf/build/debug/rperf" ] \
            || { echo "FAIL: the dash stage needs the host rperf at projects/rperf/build/debug/rperf (built with every package), or PRISM_DASH_NET=0" >&2; return 1; }
        markers+=("DASH NET")
    fi
    out="$(boot dash none dash)" || rc=1
    printf '%s\n' "$out"
    if [ "$rc" -eq 0 ]; then
        for marker in "${markers[@]}"; do
            if ! printf '%s\n' "$out" | grep -qF "$marker"; then
                echo "FAIL: the dash boot did not report '$marker' (AGAST #6139, #6261)" >&2
                rc=1
            fi
        done
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: dash draws its measured columns and each process's command at the COMMAND column, refresh after refresh, a busy process shows CPU, rperf shows NET (unless PRISM_DASH_NET=0), and q returns to the prompt"
}

# The idle desktop: dash in one pane and /bin/sysrate in a second, over a
# window in which nothing is typed. Every process (prism_session, the
# shells, dash, netd and the services) stays under prism_session.py's
# IDLE_BUDGET syscalls a second, or its allowance there: an idle process
# parks in a blocking wait to its next real deadline.
stage_idle() {
    local rc=0 out marker
    out="$(boot idle none idle)" || rc=1
    printf '%s\n' "$out"
    if [ "$rc" -eq 0 ]; then
        for marker in "IDLE WINDOW" "IDLE BUDGET"; do
            if ! printf '%s\n' "$out" | grep -qF "$marker"; then
                echo "FAIL: the idle boot did not report '$marker'" >&2
                rc=1
            fi
        done
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: the idle desktop, dash and netd each stay under their syscall budget"
}

# The pools at rest (prism_session.py --pools): an idle interactive steven
# in each of two terminals, a third terminal, and /sys/pool read in it
# after a few seconds of rest. Each pool's `POOL <pool> <in use> <cap>`
# line must be there; the counts are measured, not judged.
POOLS_SESSION_S=120
stage_pools() {
    local rc=0 out name
    [ -f "$INITRAMFS_BIN/steven.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/steven.elf" >&2; return 1; }
    out="$(boot pools none pools)" || rc=1
    printf '%s\n' "$out"
    if [ "$rc" -eq 0 ]; then
        for name in pipes procs jobs exchanges shm channels; do
            if ! printf '%s\n' "$out" | grep -qE "^POOL $name [0-9]+ [0-9]+\$"; then
                echo "FAIL: the pools boot did not report the $name pool" >&2
                rc=1
            fi
        done
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: the kernel's pools read at rest with two idle Stevens on the desktop"
}

# The panda boot: its image also carries the src layer, and its ivshmem
# window starts empty, so no request is acked before panda publishes one.
stage_panda() {
    local rc=0 out marker
    [ -f "$INITRAMFS_BIN/panda.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/panda.elf" >&2; return 1; }
    python3 "$INDIUM_DIR/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/panda-src" >/dev/null \
        || { echo "FAIL: the /src/rz layer did not stage" >&2; return 1; }
    image_volume "$PANDA_ESP" "$PRISM_CMDLINE" --layer "$WORK/panda-src/src.tar" || return 1
    rm -f "$PANDA_SHM"
    truncate -s 64M "$PANDA_SHM"
    out="$(boot panda none panda)" || rc=1
    printf '%s\n' "$out"
    for marker in "PANDA UP" "PANDA QUIET" "PANDA CLOSED"; do
        if ! printf '%s\n' "$out" | grep -qF "$marker"; then
            echo "FAIL: the panda boot did not report '$marker' (AGAST #6141)" >&2
            rc=1
        fi
    done
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: panda's window shows its frame, a drag over it leaves its terminal quiet, and q takes it down"
}

# steven from the terminal: a scripted session, fed the
# replies projects/steven/tools/weather_session.py writes, fetches the
# harland-app skill from /share/steven, makes the weather app with
# `rz new`, writes it with a Rust habit the compiler refuses, builds and
# fails, fixes it with `edit`, builds it with the guest's own toolchain and
# runs it; the app, run again from the shell, prints the forwarded server's
# line.
stage_steven() {
    local rc=0 out marker
    local build_timeout=600
    [ -f "$INITRAMFS_BIN/steven.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/steven.elf" >&2; return 1; }
    if [ "$ACCEL" = kvm ]; then
        STEVEN_SESSION_S=900
    else
        STEVEN_SESSION_S=3600
        build_timeout=1800
    fi
    mkdir -p "$WORK/steven-weather"
    python3 "$PROJECTS_DIR/steven/tools/stage_share.py" --out "$WORK/steven-share" \
        || { echo "FAIL: steven's share directory did not stage" >&2; return 1; }
    python3 "$PROJECTS_DIR/steven/tools/weather_session.py" --out "$WORK/steven-weather" \
            --build-timeout "$build_timeout" \
        || { echo "FAIL: the scripted weather session was not written" >&2; return 1; }
    python3 "$INDIUM_DIR/tools/src_layer.py" stage --root "$PROJECTS_DIR/.." --out "$WORK/steven-src" >/dev/null \
        || { echo "FAIL: the /src/rz layer did not stage" >&2; return 1; }
    image_volume "$STEVEN_ESP" "$PRISM_CMDLINE" \
            --file "$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o:/lib/ritz_start.o" \
            --file "$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld:/lib/linker_pie.ld" \
            --dir "$WORK/steven-share:/share/steven" \
            --dir "$WORK/steven-weather:/test/steven-weather" \
            --layer "$WORK/steven-src/src.tar" \
        || return 1
    out="$(boot steven none steven)" || rc=1
    printf '%s\n' "$out"
    for marker in "STEVEN SESSION" "STEVEN WEATHER"; do
        if ! printf '%s\n' "$out" | grep -qF "$marker"; then
            echo "FAIL: the steven boot did not report '$marker' (AGAST #6270)" >&2
            rc=1
        fi
    done
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: a scripted steven session in the Prism terminal made, built (after a failed build and an edit) and ran the weather app with the guest's toolchain, and the app printed the weather"
}

# stage_package PROJECT DIR: PROJECT's tracked files in DIR, its manifest's
# paths to the projects beside it leading to theirs in the image's /src/rz.
stage_package() {
    local project="$1" dir="$2" file
    while IFS= read -r file; do
        mkdir -p "$dir/$(dirname "$file")"
        cp "$PROJECTS_DIR/$project/$file" "$dir/$file" || return 1
    done < <(git -C "$PROJECTS_DIR/$project" ls-files -- ritz.toml lib src)
    sed -i 's|"\.\./|"/src/rz/projects/|' "$dir/ritz.toml"
}

# The pointer while the guest builds: `rz build -j 4` of steven in one
# terminal and up to five flicks to the other and back while it runs. Its compilers are batch
# work, so the session's arrow keeps its pace, and no CPU's mailbox fills.
stage_build() {
    local rc=0 out log="$WORK/build-serial.log"
    BUILD_SESSION_S=900
    [ "$ACCEL" = kvm ] || BUILD_SESSION_S=3600
    stage_package steven "$WORK/build-steven" \
        || { echo "FAIL: steven's sources did not stage" >&2; return 1; }
    python3 "$INDIUM_DIR/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/build-src" >/dev/null \
        || { echo "FAIL: the /src/rz layer did not stage" >&2; return 1; }
    image_volume "$BUILD_ESP" "$PRISM_CMDLINE" \
            --file "$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o:/lib/ritz_start.o" \
            --file "$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld:/lib/linker_pie.ld" \
            --dir "$WORK/build-steven:/test/build-steven" \
            --layer "$WORK/build-src/src.tar" \
        || return 1
    out="$(boot build "file:$log" build)" || rc=1
    printf '%s\n' "$out"
    if ! printf '%s\n' "$out" | grep -qE '^BUILD FLICKS [0-9]+ late of [0-9]+ placements$'; then
        echo "FAIL: the build boot did not report its flicks" >&2
        rc=1
    fi
    if grep -aqF '[mbox] full' "$log"; then
        echo "FAIL: a CPU's mailbox filled during the build:" >&2
        grep -aF '[mbox] full' "$log" | head -20 | sed 's/^/  serial: /' >&2
        rc=1
    fi
    bash "$SCRIPT_DIR/../../harland/tools/kernel_complaints.sh" "$log" || rc=1
    [ "$rc" -eq 0 ] || return 1
    if printf '%s\n' "$out" | grep -qx 'BUILD PACE judged'; then
        echo "PASS: the arrow kept its pace while the guest built steven, and no mailbox filled"
    else
        echo "PASS: no mailbox filled while the guest built steven; the arrow's pace was not judged (BUILD PACE above says why)"
    fi
}

# vulkan-samples from the terminal: the session's shell inherits the GPU
# capability init seeds into the session, so `vulkan-samples sweep` typed
# in the Prism terminal opens the Venus device, passes hello_triangle and
# runs the catalog to its tally. The screen is read out of guest memory:
# a GL display's screendump has no surface (prism_session.py).
VULKAN_SWEEP_S=600
stage_vulkan() {
    local rc=0 out marker
    [ -f "$INITRAMFS_BIN/vulkan-samples.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/vulkan-samples.elf" >&2; return 1; }
    image_volume "$VULKAN_ESP" "$PRISM_CMDLINE" \
            --dir "$PROJECTS_DIR/vulkan-samples/shaders:/src/rz/projects/vulkan-samples/shaders" \
        || return 1
    out="$(boot vulkan "file:$WORK/vulkan/serial.log" vulkan)" || rc=1
    printf '%s\n' "$out"
    for marker in "VULKAN TERMINAL" "VULKAN SWEEP"; do
        if ! printf '%s\n' "$out" | grep -qF "$marker"; then
            echo "FAIL: the vulkan boot did not report '$marker' (AGAST #6352)" >&2
            rc=1
        fi
    done
    if [ "$rc" -ne 0 ]; then
        grep -aE "virtio-gpu|\[gpu\]|Scanout 0|venus" "$WORK/vulkan/serial.log" 2>/dev/null | tail -n 20 | sed 's/^/  serial: /' >&2
        return 1
    fi
    echo "PASS: vulkan-samples sweep in the Prism terminal ran the catalog through the session's GPU: $(printf '%s\n' "$out" | grep -F 'VULKAN SWEEP' | head -n 1)"
}

# `vulkan-samples memprobe` from the terminal, on the vulkan stage's Venus
# machine: for each host-visible memory type the device reports, the CPU
# writes a sentinel through the guest's mapping of the memory's blob, a
# vkCmdFillBuffer overwrites it, and after the fence every word must read
# back the fill. Every `VKMEM` line is echoed: per type its flags, the
# map_info the host gave its blob and the words that read back. Passes
# only on `VKMEM PASS`.
stage_vkmem() {
    local rc=0 out
    [ -f "$INITRAMFS_BIN/vulkan-samples.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/vulkan-samples.elf" >&2; return 1; }
    image_volume "$VULKAN_ESP" "$PRISM_CMDLINE" \
        || return 1
    out="$(boot vkmem "file:$WORK/vkmem/serial.log" vkmem)" || rc=1
    printf '%s\n' "$out" | grep -F "VKMEM" | sed "s|^|$VENUS_RENDER_NODE: |"
    if ! printf '%s\n' "$out" | grep -qF "VKMEM PASS"; then
        printf '%s\n' "$out" | grep -vF "VKMEM" >&2
        echo "FAIL: the vkmem boot on $VENUS_RENDER_NODE did not report 'VKMEM PASS'" >&2
        rc=1
    fi
    if [ "$rc" -ne 0 ]; then
        grep -aE "virtio-gpu|\[gpu\]|venus" "$WORK/vkmem/serial.log" 2>/dev/null | tail -n 20 | sed 's/^/  serial: /' >&2
        return 1
    fi
    echo "PASS: every host-visible memory type of $VENUS_RENDER_NODE read back the device's fill through the guest mapping: $(printf '%s\n' "$out" | grep -F 'VKMEM PASS' | head -n 1)"
}

# `vkcube --gpu` from the terminal, on the vulkan stage's Venus machine:
# vulkan-samples cube opens the Venus device and shares each frame the host
# GPU draws with the session's guest tile. The tile is read out of guest
# memory (a GL display's screendump has no surface) and must show Venus's
# clear colour and a shaded face the session's flat rasterizer cannot draw,
# change between frames, and stay the GPU's after the resize key. The
# renderer is then ended every way it can end (Ctrl-C, `--frames N`, `kill`
# of a background job), and after each the session must still draw.
stage_vkcube_gpu() {
    local rc=0 out marker
    [ -f "$INITRAMFS_BIN/vulkan-samples.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/vulkan-samples.elf" >&2; return 1; }
    image_volume "$VULKAN_ESP" "$PRISM_CMDLINE" \
            --dir "$PROJECTS_DIR/vulkan-samples/shaders:/src/rz/projects/vulkan-samples/shaders" \
        || return 1
    mkdir -p "$WORK/vkcube-gpu"
    out="$(boot vkcube-gpu "file:$WORK/vkcube-gpu/serial.log" vkcube-gpu)" || rc=1
    printf '%s\n' "$out"
    for marker in "VKGPU DEVICE" "VKGPU SPLIT" "VKGPU SPIN turned" "VKGPU SHARP" "VKGPU RATE" "VKGPU FRAMES" "VKGPU RESIZED" "VKGPU CLOSED" "VKGPU KILLED" "VKGPU ALIVE"; do
        if ! printf '%s\n' "$out" | grep -qF "$marker"; then
            echo "FAIL: the vkcube-gpu boot did not report '$marker' (AGAST #6359)" >&2
            rc=1
        fi
    done
    if [ "$rc" -ne 0 ]; then
        grep -aE "virtio-gpu|\[gpu\]|Scanout 0|venus" "$WORK/vkcube-gpu/serial.log" 2>/dev/null | tail -n 20 | sed 's/^/  serial: /' >&2
        return 1
    fi
    echo "PASS: vkcube --gpu in the Prism terminal shows the host GPU's cube in the guest tile, turning and resized: $(printf '%s\n' "$out" | grep -F 'VKGPU SPLIT' | head -n 1)"
}

# `vkcube --gpu` in the split session, on the vulkan stage's Venus machine:
# the session launches /bin/vkcube as a prismd client, which presents each
# Venus frame through its surface's buffers (prism_m1.py vkcube-gpu). The
# screen is read over VNC, as the vkcube-gpu stage's.
stage_vkcube_window() {
    local rc=0 out marker dir="$WORK/vkcube-window"
    [ -f "$INITRAMFS_BIN/vkcube.elf" ] || { echo "FAIL: not built: $INITRAMFS_BIN/vkcube.elf" >&2; return 1; }
    mkdir -p "$dir"
    # The standard image: the cube's shaders are in its /share.
    image_volume "$VULKAN_ESP" "-- mode=prism-v2" \
        || return 1
    out="$(python3 "$SCRIPT_DIR/prism_m1.py" vkcube-gpu --qmp "$SOCK_DIR/vkcube-window-qmp.sock" --vnc "$SOCK_DIR/vkcube-window-vnc.sock" \
        --serial "$WORK/vkcube-window-serial.log" --shots "$dir" --timeout "$TIMEOUT" -- \
        "$VENUS_QEMU" -audio none "${qemu_venus[@]}" \
        -display "${VENUS_DISPLAY:-egl-headless,rendernode=$VENUS_RENDER_NODE}" \
        -vnc "unix:$SOCK_DIR/vkcube-window-vnc.sock")" || rc=1
    printf '%s\n' "$out"
    for marker in "VKWIN DEVICE" "VKWIN PLACED" "VKWIN DRAWN" "VKWIN SPIN turned" "VKWIN SHARP" \
                  "VKWIN FRAMES" "VKWIN RATE" "VKWIN CLOSED"; do
        if ! printf '%s\n' "$out" | grep -qF "$marker"; then
            echo "FAIL: the vkcube-window boot did not report '$marker' (AGAST #6441)" >&2
            rc=1
        fi
    done
    if [ "$rc" -ne 0 ]; then
        grep -aE "vkcube|virtio-gpu|venus" "$WORK/vkcube-window-serial.log" 2>/dev/null | tail -n 20 | sed 's/^/  serial: /' >&2
        return 1
    fi
    echo "PASS: vkcube --gpu in the split session draws the host GPU's cube in its own prismd window at full size: $(printf '%s\n' "$out" | grep -F 'VKWIN RATE' | head -n 1)"
}

stage_split() {
    run_split_stage || return 1
    boot_times m1 "$WORK/m1-serial.log"
    root_volume_booted "$WORK/m1-serial.log" || return 1
    echo "PASS: -- mode=prism-v2 runs the greeter then prismterm on prismd: tab, echo, clear and colour in the readback, exit back to the greeter under the same prismd, no v1 fallback"
    echo "PASS: prismterm's translucent background shows the wallpaper"
}

# What each part of the apps stage prints when it has done its checks.
app_markers() {
    case "$1" in
        gpu) printf '%s\n' "GPUGRANT gpu-probe " "GPUREFUSE gpu-probe-plain " "GPUPANE vulkan-samples " ;;
        edit) printf '%s\n' "OPEN prism-open " "WINDOW " "SAVED " "NOTE " "CLICK " "DRAG " "WHEEL " "FKEY " \
            "ARROWS " "TYPED " "HOLLOW " "FOCUSED " "READ " "COPY " "PASTE " "PUT " ;;
        tile) printf '%s\n' "SPLIT " "MODE " "RESIZE " "ARROW " "LEAVE " "CURSOR " "DRAG a left drag " "ONCE " ;;
        logout) printf '%s\n' "CHORD Alt+Shift+Q " "LOGOUT " "GONE " "SAMEPID " "RELOGIN " ;;
        music) printf '%s\n' "MUSIC " "TRACK " "REFUSED " ;;
        richtext) printf '%s\n' "RICHTEXT launched " "RICHTEXT closed " "RICHTEXT read back" ;;
        launch) printf '%s\n' "WM " "LAUNCHER " "FLOAT " "CALC " "CLICK " "FOCUS " "TITLE " "CLOSE " "BACK " \
            "VIEW " "VIEW BMP " "VIEW GIF " "VIEW PREVIOUS " "VIEW ROTATE " "VIEW PAN " "VIEW FIT " \
            "VIEW CLICK " "VIEW WHEEL " "VIEW DRAG " "VIEW DOUBLE " \
            "CHORD Alt+Enter" "OVERLAY Alt+Space " "OVERLAY Alt+\\ " "CHORD Alt+2 changed" "SWITCH Alt+2: " "CHORD Alt+1 changed" "CHORD 24 chords" \
            "DOOM DOOM's game is up" "DOOM Escape and the menu's QUIT ended DOOM" \
            "FIND hello.txt " "CHOOSE Ctrl+Enter " "CHOOSE Enter " "CHOOSE buddhafinger " "CHOOSE :q " \
            "FIND e1m1 " "OPEN Enter " "OPEN DOOM's game is up" "OPEN Escape and the menu's QUIT ended DOOM" \
            "RUN Enter " "RUN the new terminal pane shows m6-ok" "RUN a key closed " ;;
        shell) printf '%s\n' "OUTSIDE " "FORGE " "PAIR " "APP \`calc\`" "APP \`richtext\`" "APPS all " ;;
    esac
}

stage_apps() {
    local rc=0 out part marker
    if ! python3 "$SCRIPT_DIR/prism_m1.py" selftest; then
        echo "FAIL: the apps stage's harness selftest failed" >&2
        return 1
    fi
    out="$(boot_apps)" || rc=1
    printf '%s\n' "$out"
    boot_times apps "$WORK/apps-serial.log"
    if [ "$rc" -eq 0 ]; then
        for part in $PRISM_APPS; do
            while IFS= read -r marker; do
                if ! printf '%s\n' "$out" | grep -qF "$marker"; then
                    echo "FAIL: the $part part did not report '$marker'" >&2
                    rc=1
                fi
            done < <(app_markers "$part")
        done
        case " $PRISM_APPS " in
            *" music "*)
                python3 "$PROJECTS_DIR/harland/tools/wav_continuity.py" match "$WORK/apps/out.wav" \
                    --reference "$WORK/jamzgate.s16" --max-diff 0 || rc=1 ;;
        esac
    fi
    if [ "$rc" -ne 0 ] && [ -f "$WORK/apps-serial.log" ]; then
        echo "----- apps boot serial log (tail) -----" >&2
        grep -aE "prism-wm|calc:|doom:|jamz|buddhafinger|prism-session|prismd: (placed|chord|surface|refused|FocusSurface|Assign|connection|focus)|session: (launched|control)" \
            "$WORK/apps-serial.log" | tail -40 | sed 's/^/  apps: /' >&2
        tail -40 "$WORK/apps-serial.log" | sed 's/^/  apps: /' >&2
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: one login of the split session ran its app checks: $PRISM_APPS"
}

stage_elevate() {
    local rc=0 out marker
    if ! python3 "$SCRIPT_DIR/prism_m1.py" selftest; then
        echo "FAIL: the elevate stage's harness selftest failed" >&2
        return 1
    fi
    out="$(boot_elevate)" || rc=1
    printf '%s\n' "$out"
    boot_times elevate "$WORK/elevate-serial.log"
    if [ "$rc" -eq 0 ]; then
        for marker in "SWAP " "LOCK " "UNLOCK " "PLAIN " "PROMPT " "WRONG " "GRANT " "NOPASS " \
                "REVOKE " "NOLEAK " "EXPIRE " "REFUSE " "COVER " "LOG " "RELOGIN " "PHRASE " "POWEROFF "; do
            if ! printf '%s\n' "$out" | grep -q "^$marker"; then
                echo "FAIL: the elevate boot did not report '$marker'" >&2
                rc=1
            fi
        done
    fi
    if [ "$rc" -ne 0 ] && [ -f "$WORK/elevate-serial.log" ]; then
        echo "----- elevate boot serial log (tail) -----" >&2
        tail -60 "$WORK/elevate-serial.log" | sed 's/^/  elevate: /' >&2
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: sudo in the Prism terminal went through the trusted prompt: granted, run and revoked; no client drew above it or saw its keys; a phrase changed in the session shows on it after the next login"
}

stage_update() {
    local rc=0 out marker
    out="$(boot_update)" || rc=1
    printf '%s\n' "$out"
    if [ "$rc" -eq 0 ]; then
        for marker in "UNASKED " "TAMPERED " "CANCEL " "SWAP " "INSTALL " "SECOND " "BOOT "; do
            if ! printf '%s\n' "$out" | grep -q "^$marker"; then
                echo "FAIL: the update boot did not report '$marker'" >&2
                rc=1
            fi
        done
    fi
    if [ "$rc" -ne 0 ] && [ -f "$WORK/update-serial.log" ]; then
        echo "----- update boot serial log (tail) -----" >&2
        tail -60 "$WORK/update-serial.log" | sed 's/^/  update: /' >&2
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: a package approved on the trusted prompt was installed and swapped in, and outlived the reboot"
}

# on_writable_volume DIR DISK: ON_VOLUME, the machine with the raw storage
# disk DISK, on the volume DIR and its root pool, which the updater writes.
on_writable_volume() {
    local machine=() word
    on_volume "$1" "${qemu_home[@]}"
    for word in "${ON_VOLUME[@]}"; do
        word="${word/file=$HOME_QCOW2,format=qcow2,/file=$2,format=raw,}"
        [[ "$word" == *"id=root,readonly=on" ]] && word="${word%,readonly=on}"
        machine+=("$word")
    done
    ON_VOLUME=("${machine[@]}")
}

# The storage disk of the rzinstall stage: in the account's home, a workspace
# with hailer and hailcat in it and the key `rz key init` would have made.
RZINSTALL_POOL_ID=727a2d696e7374616c6c2d2d2d2d2d2d
rzinstall_disk() {
    local disk="$1" src="$2" keys="$3" root="$1.root"
    local home="$root/home/$LOGIN_NAME" fixtures="$INDIUM_DIR/test/fixtures"
    [ -x "$ROOT_GOLIATH2" ] || { echo "FAIL: $ROOT_GOLIATH2 is not built (build_os.sh builds it)" >&2; return 1; }
    mkdir -p "$home/hail/projects" "$home/.config/rz/keys" \
        && cp -r "$fixtures/hailer" "$fixtures/hailcat" "$home/hail/projects/" \
        && printf '[workspace]\nname = "hail"\nmembers = ["projects/*"]\n' > "$home/hail/rz.toml" \
        && tar -xf "$src" -C "$home/hail" --strip-components=3 ./src/rz/SOURCE_COMMIT ./src/rz/MANIFEST.sha256 \
        && cp "$keys/release.key" "$keys/release.cert" "$home/.config/rz/keys/" \
        && "$ROOT_GOLIATH2" pack "$disk" --size 1G --pool-id "$RZINSTALL_POOL_ID" "$root" >/dev/null \
        || { echo "FAIL: could not pack the rzinstall storage disk" >&2; return 1; }
    rm -rf "$root"
}

stage_rzinstall() {
    local vol="$WORK/rzinstall" disk="$WORK/rzinstall-home.raw" leg dir out timeout
    local services="$WORK/rzinstall-services"
    # The guest builds hailer and what it imports of ritzlib in the first boot.
    timeout=$((TIMEOUT + 300))
    [ "$ACCEL" = kvm ] || timeout=$((TIMEOUT + 1800))
    mkdir -p "$services"
    cp "$INDIUM_DIR"/services/*.toml "$INDIUM_DIR/test/fixtures/hailer/hailer.toml" "$services/" || return 1
    python3 "$SCRIPT_DIR/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/rzinstall-src" >/dev/null \
        || { echo "FAIL: the /src/rz layer did not stage" >&2; return 1; }
    pack_image "$vol.tar" \
            --services "$services" --dev-keys "$WORK/rzinstall-keys" \
            --file "$INITRAMFS_BIN/sleep.elf:/bin/hailer" \
            --file "$INITRAMFS_BIN/false.elf:/bin/hailcat" \
            --file "$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o:/lib/ritz_start.o" \
            --file "$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld:/lib/linker_pie.ld" \
            --layer "$WORK/rzinstall-src/src.tar" \
        && root_volume "$vol" "-- mode=prism-v2 services-log=console" "$vol.tar" base \
        && root_volume_image "$vol" \
        || { echo "FAIL: building the rzinstall stage's volume failed" >&2; return 1; }
    rm -f "$vol.tar"
    rzinstall_disk "$disk" "$WORK/rzinstall-src/src.tar" "$WORK/rzinstall-keys" || return 1
    on_writable_volume "$vol" "$disk"
    for leg in install kept uninstall gone; do
        dir="$WORK/rzinstall-$leg"
        mkdir -p "$dir"
        if ! python3 "$SCRIPT_DIR/prism_m1.py" rz-install --leg "$leg" --qmp "$SOCK_DIR/rzinstall-$leg-qmp.sock" \
                --serial "$dir/serial.log" --shots "$dir" --timeout "$timeout" -- \
                qemu-system-x86_64 -audio none "${ON_VOLUME[@]}" -display none; then
            echo "----- rzinstall \`$leg\` boot serial log -----" >&2
            grep -aE "hailer|updated|\[(svcd|root|init)\]|elevation" "$dir/serial.log" | tail -40 | sed 's/^/  rzinstall: /' >&2
            return 1
        fi
        bash "$PROJECTS_DIR/harland/tools/kernel_complaints.sh" "$dir/serial.log" || return 1
    done
    rm -f "$disk" "$vol.goliath"
    echo "PASS: rz install built a service on Indium and svcd swapped to it, the next boot kept it, and a program it installed ran at once and after the reboot, and from the launcher, until rz uninstall brought the image's back"
}

# The storage disk of the channel stage: a home, and the download directory,
# which svcd has to find when it starts fetch_confined_check.
CHANNEL_POOL_ID=6368616e6e656c2d2d2d2d2d2d2d2d2d
channel_disk() {
    local disk="$1" root="$1.root"
    [ -x "$ROOT_GOLIATH2" ] || { echo "FAIL: $ROOT_GOLIATH2 is not built (build_os.sh builds it)" >&2; return 1; }
    mkdir -p "$root/home/$LOGIN_NAME" "$root/var/lib/updated/cache" \
        && "$ROOT_GOLIATH2" pack "$disk" --size 512M --pool-id "$CHANNEL_POOL_ID" "$root" >/dev/null \
        || { echo "FAIL: could not pack the channel storage disk" >&2; return 1; }
    rm -rf "$root"
}

# channel_services DIR: the image's services in DIR, the channel checked at
# once, with the echo service and the fetcher's manifest over a program that
# tries to get out of it.
channel_services() {
    local services="$1"
    mkdir -p "$services"
    cp "$INDIUM_DIR"/services/*.toml "$INDIUM_DIR/test/fixtures/update/echo.toml" "$services/" \
        && sed -i 's/^after_boot = .*/after_boot = "10s"/' "$services/update-check.toml" \
        && sed -e 's/^name = .*/name = "fetch-confined-check"/' \
               -e 's|^exec = .*|exec = "/test/fetch_confined_check"|' \
               -e 's/^start = .*/restart = "never"/' -e '/^serves = /d' -e '/^restart = "on-failure"/d' \
               "$services/updatefetch.toml" > "$services/fetch-confined-check.toml"
}

# A machine that follows a channel this host signs and serves over HTTPS:
# the first boot installs a package by its name, and the next runs it, lists
# what is newer, refuses an old index and applies the update.
stage_channel() {
    local vol="$WORK/channel" disk="$WORK/channel-home.raw" served="$WORK/channel-served"
    local services="$WORK/channel-services" leg dir timeout="$((TIMEOUT * 2))"
    mkdir -p "$served"
    channel_services "$services" || { echo "FAIL: the channel stage's services" >&2; return 1; }
    channel_serve "$served" "$((timeout * 3))" || return 1
    printf 'url = "https://10.0.2.2:%s"\nchannel = "main"\n' "$CHANNEL_PORT" > "$WORK/channel-repo.toml"
    pack_image "$vol.tar" --services "$services" --ca-bundle "$served/ca.pem" \
            --file "$WORK/channel-repo.toml:/etc/packages/repo.toml" \
            --file "$served/keys/repository-root.pub:/etc/keys/root/repository-root.pub" \
        && root_volume "$vol" "-- mode=prism-v2 services-log=console" "$vol.tar" base \
        && root_volume_image "$vol" \
        || { echo "FAIL: building the channel stage's volume failed" >&2; return 1; }
    rm -f "$vol.tar"
    channel_disk "$disk" || return 1
    on_writable_volume "$vol" "$disk"
    for leg in install apply; do
        dir="$WORK/channel-$leg"
        mkdir -p "$dir"
        if ! python3 "$SCRIPT_DIR/prism_m1.py" channel --leg "$leg" --served "$served" \
                --url "https://10.0.2.2:$CHANNEL_PORT" --test-dir "$INITRAMFS_TEST" \
                --qmp "$SOCK_DIR/channel-$leg-qmp.sock" \
                --serial "$dir/serial.log" --shots "$dir" --timeout "$timeout" -- \
                qemu-system-x86_64 -audio none "${ON_VOLUME[@]}" -display none; then
            echo "----- channel \`$leg\` boot serial log -----" >&2
            grep -aE "updat|fetch|name_echo|\[(svcd|root|init)\]|elevation" "$dir/serial.log" | tail -60 | sed 's/^/  channel: /' >&2
            echo "----- what the guest asked the channel for -----" >&2
            sed 's/^/  channel: /' "$served/server.log" >&2
            return 1
        fi
        bash "$PROJECTS_DIR/harland/tools/kernel_complaints.sh" "$dir/serial.log" || return 1
    done
    rm -f "$disk" "$vol.goliath"
    echo "PASS: a package installed by its name from a signed channel over HTTPS ran after the reboot too; an old and an expired index were refused, and a newer release was listed and applied"
}

# channel_serve DIR SECONDS: serve the channel in DIR; sets CHANNEL_PORT.
channel_serve() {
    local fd port=""
    exec {fd}< <(exec python3 "$SCRIPT_DIR/channel_fixture.py" serve "$1" --lifetime "$2" 2>"$1/server.log")
    MIRROR_PIDS+=("$!")
    read -r -t 30 port <&"$fd"
    case "$port" in
        ''|*[!0-9]*) echo "FAIL: the channel's server did not start" >&2; cat "$1/server.log" >&2; return 1 ;;
    esac
    CHANNEL_PORT="$port"
}

# The commit the develop stage's clone is of: HEAD, or in a shallow checkout,
# which has no history to clone, a commit of HEAD's tree with no parent.
develop_commit() {
    if [ "$(git -C "$ROOT_DIR" rev-parse --is-shallow-repository)" = false ]; then
        git -C "$ROOT_DIR" rev-parse HEAD
        return
    fi
    git -C "$ROOT_DIR" -c user.name=indium -c user.email=indium@localhost \
        commit-tree -m "the tree under test" "HEAD^{tree}"
}

# The storage disk of the develop stage: in the account's home, rz, a clone of
# the repository served on the host's port PORT, and the key `rz key init`
# would have made.
DEVELOP_POOL_ID=646576656c6f702d2d2d2d2d2d2d2d2d
DEVELOP_BRANCH=from-indium
develop_disk() {
    local disk="$1" served="$2" port="$3" keys="$4" root="$1.root"
    local home="$root/home/$LOGIN_NAME"
    [ -x "$ROOT_GOLIATH2" ] || { echo "FAIL: $ROOT_GOLIATH2 is not built (build_os.sh builds it)" >&2; return 1; }
    mkdir -p "$home/.config/rz/keys" \
        && cp "$keys/release.key" "$keys/release.cert" "$home/.config/rz/keys/" \
        && git clone -q "$served/rz.git" "$home/rz" \
        && git -C "$home/rz" remote set-url origin "http://10.0.2.2:$port/rz.git" \
        && git -C "$home/rz" config user.name "Harland" \
        && git -C "$home/rz" config user.email "harland@indium.test" \
        && "$ROOT_GOLIATH2" pack "$disk" --size 2G --pool-id "$DEVELOP_POOL_ID" "$root" >/dev/null \
        || { echo "FAIL: could not pack the develop storage disk" >&2; return 1; }
    rm -rf "$root"
}

# develop_pushed GIT_DIR COMMIT: whether the guest's push put one commit on
# COMMIT that changes rzsh's source and nothing else.
develop_pushed() {
    local repo="$1" commit="$2" parent changed
    parent="$(git -C "$repo" rev-parse --verify -q "refs/heads/$DEVELOP_BRANCH^")"
    changed="$(git -C "$repo" diff --name-only "$commit" "refs/heads/$DEVELOP_BRANCH" --)"
    if [ "$parent" != "$commit" ] || [ "$changed" != projects/rzsh/src/main.ritz ]; then
        echo "FAIL: the guest's push is on '$parent', not $commit, or changed: $changed" >&2
        return 1
    fi
    git -C "$repo" fsck --strict --no-dangling >/dev/null 2>&1 \
        || { echo "FAIL: git fsck refuses what the guest pushed" >&2; return 1; }
    echo "PUSHED the host has the guest's commit on $DEVELOP_BRANCH, one edit to rzsh"
}

stage_develop() {
    local vol="$WORK/develop" disk="$WORK/develop-home.raw" served="$WORK/develop-served"
    local leg dir timeout commit
    timeout=$((TIMEOUT + 600))
    [ "$ACCEL" = kvm ] || timeout=$((TIMEOUT + 3600))
    python3 "$SCRIPT_DIR/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/develop-src" >/dev/null \
        || { echo "FAIL: the /src/rz layer did not stage" >&2; return 1; }
    pack_image "$vol.tar" --dev-keys "$WORK/develop-keys" \
            --file "$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o:/lib/ritz_start.o" \
            --file "$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld:/lib/linker_pie.ld" \
            --layer "$WORK/develop-src/src.tar" \
        && root_volume "$vol" "-- mode=prism-v2 services-log=console" "$vol.tar" base \
        && root_volume_image "$vol" \
        || { echo "FAIL: building the develop stage's volume failed" >&2; return 1; }
    rm -rf "$vol.tar" "$WORK/develop-src"
    commit="$(develop_commit)" \
        && monorepo_mirror "$served" "$ROOT_DIR" "$commit" \
        && monorepo_serve "$served" $((timeout * 3)) \
        || { echo "FAIL: could not serve this commit to the guest" >&2; return 1; }
    develop_disk "$disk" "$served" "$MIRROR_PORT" "$WORK/develop-keys" || return 1
    on_writable_volume "$vol" "$disk"
    for leg in edit installed removed restored; do
        dir="$WORK/develop-$leg"
        mkdir -p "$dir"
        if ! python3 "$SCRIPT_DIR/prism_m1.py" develop --leg "$leg" --commit "$commit" \
                --branch "$DEVELOP_BRANCH" --qmp "$SOCK_DIR/develop-$leg-qmp.sock" \
                --serial "$dir/serial.log" --shots "$dir" --timeout "$timeout" -- \
                qemu-system-x86_64 -audio none "${ON_VOLUME[@]}" -display none; then
            echo "----- develop \`$leg\` boot serial log -----" >&2
            grep -aE "updated|\[(svcd|root|init|netd)\]|elevation" "$dir/serial.log" | tail -40 | sed 's/^/  develop: /' >&2
            return 1
        fi
        bash "$PROJECTS_DIR/harland/tools/kernel_complaints.sh" "$dir/serial.log" || return 1
    done
    develop_pushed "$served/rz.git" "$commit" || return 1
    monorepo_stop
    rm -rf "$disk" "$vol.goliath" "$served"
    echo "PASS: in a clone in the home, rzsh was edited, built, installed and pushed on Indium; the next boot ran it, its uninstall brought the image's back, and a rollback undid that"
}

stage_a11y() {
    local rc=0 out marker
    [ -x "$IRIS_MCP" ] || { echo "FAIL: $IRIS_MCP is not built (the iris-preview package)" >&2; return 1; }
    out="$(boot_a11y)" || rc=1
    printf '%s\n' "$out"
    boot_times a11y "$WORK/a11y-serial.log"
    if [ "$rc" -eq 0 ]; then
        for marker in "NOSESSION " "UNGRANTED " "OPEN " "CLICK " "KEYS " "HAND " "PICTURE " "CHECK " \
                "NEAREST " "PREVIEW " "LOGOUT "; do
            if ! printf '%s\n' "$out" | grep -q "^$marker"; then
                echo "FAIL: the a11y boot did not report '$marker'" >&2
                rc=1
            fi
        done
    fi
    if [ "$rc" -ne 0 ] && [ -f "$WORK/a11y-serial.log" ]; then
        echo "----- a11y boot serial log (tail) -----" >&2
        tail -60 "$WORK/a11y-serial.log" | sed 's/^/  a11y: /' >&2
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: an agent's tools opened calc on the running desktop and worked it by role and name"
}

stage_trust() {
    local rc=0 out marker
    out="$(boot_trust)" || rc=1
    printf '%s\n' "$out"
    if [ "$rc" -eq 0 ]; then
        for marker in "STRANGER " "TRUST " "BOOT " "OTHER " "SWAP " "LOCAL "; do
            if ! printf '%s\n' "$out" | grep -q "^$marker"; then
                echo "FAIL: the trust boot did not report '$marker'" >&2
                rc=1
            fi
        done
    fi
    if [ "$rc" -ne 0 ] && [ -f "$WORK/trust-serial.log" ]; then
        echo "----- trust boot serial log (tail) -----" >&2
        tail -60 "$WORK/trust-serial.log" | sed 's/^/  trust: /' >&2
    fi
    [ "$rc" -eq 0 ] || return 1
    echo "PASS: a developer's root approved on the trusted prompt was trusted from the next boot, and only its package installed"
}

stage_prismd() {
    run_prismd_boots || return 1
    boot_times prismd "$WORK/prismd/serial.log"
    root_volume_booted "$WORK/prismd/serial.log"
}

stage_home() {
    run_home_persist_stage
}

# The home-move gate: a login onto a storage disk whose plain
# /home/harland holds more than the greeter can wait for a copy of (a
# HOME_MOVE_BIG random file, random because a record of zeros is not
# stored, and HOME_MOVE_FILES small ones). The login makes the home its own
# keyed dataset, which must move it, not copy it: kfs says every file moved
# within a quarter of the greeter's patience, the prompt comes within two
# thirds of it, and a file of the home reads back from the dataset
# (prism_m1.py home-move). The split stage's
# machine has no storage disk, so its homes stay plain and nothing moves.
HOME_MOVE_POOL_ID=686f6d652d6d6f76652d2d2d2d2d2d2d
HOME_MOVE_BIG=320M
HOME_MOVE_FILES=2000
HOME_MOVE_PROBE=/home/harland/probe
run_home_move_stage() {
    local goliath2="$PROJECTS_DIR/goliath/build/debug/goliath2"
    local root="$WORK/home-move.root" raw="$WORK/home-move.raw" disk="$WORK/home-move.qcow2"
    local dir="$WORK/home-move" sha out rc=0
    [ -x "$goliath2" ] || { echo "FAIL: $goliath2 is not built (build_os.sh builds it)" >&2; return 1; }
    rm -rf "$root" "$raw" "$disk"
    mkdir -p "$root/home/harland/many" "$dir"
    head -c "$HOME_MOVE_BIG" /dev/urandom > "$root/home/harland/big" \
        && head -c 4M /dev/urandom > "$root$HOME_MOVE_PROBE" \
        && python3 -c 'import sys; [open(f"{sys.argv[1]}/f{i}", "w").write(f"small {i}\n") for i in range(int(sys.argv[2]))]' \
            "$root/home/harland/many" "$HOME_MOVE_FILES" \
        || { echo "FAIL: could not stage the plain home" >&2; return 1; }
    sha="$(sha256sum "$root$HOME_MOVE_PROBE" | cut -d' ' -f1)"
    "$goliath2" pack "$raw" --size 1G --pool-id "$HOME_MOVE_POOL_ID" "$root" >/dev/null \
        && qemu-img convert -q -f raw -O qcow2 "$raw" "$disk" \
        || { echo "FAIL: could not pack the plain home into the storage disk" >&2; return 1; }
    rm -rf "$root" "$raw"
    local machine=() word
    for word in "${qemu_home[@]}"; do
        machine+=("${word/file=$HOME_QCOW2,/file=$disk,}")
    done
    volume_words "$WORK/esp" "-- mode=prism-v2" || return 1
    out="$(python3 "$SCRIPT_DIR/prism_m1.py" home-move --qmp "$SOCK_DIR/home-move-qmp.sock" \
        --serial "$dir/serial.log" --shots "$dir" --timeout "$TIMEOUT" \
        --home /home/harland --files "$HOME_MOVE_FILES" \
        --probe "$HOME_MOVE_PROBE" --probe-sha256 "$sha" -- \
        qemu-system-x86_64 -audio none "${machine[@]}" -display none)" || rc=1
    printf '%s\n' "$out"
    if [ "$rc" -ne 0 ] && [ -f "$dir/serial.log" ]; then
        echo "----- home-move serial log (kfs and the greeter) -----" >&2
        grep -aE "kfs:|greeter|authd" "$dir/serial.log" | tail -40 | sed 's/^/  home-move: /' >&2
    fi
    rm -f "$disk"
    return "$rc"
}

stage_home_move() {
    run_home_move_stage || return 1
    echo "PASS: a login onto a large plain home moves it into its dataset within the greeter's patience"
}

stage_home_rebuild() {
    run_home_rebuild_check || return 1
    echo "PASS: rebuilding prism-image left PRISM_STORAGE untouched (AGAST #6083)"
}

rc=0
times=()
for stage in $stages; do
    began=$SECONDS
    "stage_${stage//-/_}" || { rc=1; echo "FAIL: the $stage stage" >&2; }
    times+=("$stage $((SECONDS - began))s")
done
# Where the step's time went, stage by stage, beside each boot's TIMELINE.
echo "TIME $(IFS=,; echo "${times[*]}" | sed 's/,/, /g'); total ${SECONDS}s"
[ "$rc" -eq 0 ] && echo "PASS: Prism stages: $stages"
exit "$rc"
