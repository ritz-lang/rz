#!/usr/bin/env python3
"""Drive the Prism session through QMP screendumps.

The session paints JetBrains Mono NL (projects/angelo/src/mono.ritz)
at 1:1, rasterized at one of two sizes, the larger above 1280 pixels wide. This
is not the kernel 8x16 console: that decoder reads a Prism frame as blank.

  prism_session.py watch --qmp SOCK --shots DIR --timeout S -- QEMU ARGV...

What the screen must show is computed from the art the image ships,
projects/indium/assets (prism_art.py).

Polls screendumps and, in order, requires the splash art covering the screen
with a translucent progress bar (no pixel of it opaque or black; keys typed
into it are dropped: no session owns the console yet, so the login that
follows must be clean), a login that is that art with one field under the bar
asking for harland's password, a wrong password that the field refuses, each
of its keys timed from send-key to the screendump that shows it (`KEYLAG
login`: all but the slowest under 250 ms on TCG, 100 ms on KVM, `--key-budget-ms` overrides,
less the time the host held QEMU off its CPUs meanwhile), the
password harland, then the empty desktop on the wallpaper (desktop 1's dot
lit, no tile, the clock's panel at the right end of the top margin: `DESKTOP`)
and, once Alt+Enter asks for one, a terminal: the interactive rzsh on its pty completes `ec<TAB>` to `echo` and `cat /et<TAB>`
to `/etc/`, echoes `echo` before Enter is typed (live echo), a completed
`echo hi` shows a line `hi` and a prompt, `echo xyz` with two Lefts and an
inserted `a` runs as `echo xayz` (the editor edits at the caret, not only at
the end), and `clear` leaves the screen blank but for the prompt. Then
`/bin/prism_demo` owns the frame: its triangle must stay untouched until the
next key, when the session restores the terminal, then buddhafinger drawing
its NORMAL status line (a full-screen program, which works only because the
shell runs on a pseudo-terminal) and `:q` returning to the prompt, then
`sleep 100` stopped by Ctrl-C (0x03 reaches the command's pty) and Up
recalling that line (ESC [ A reaches the shell's editor), then `ping 1.1.1.1`
stopped by one Ctrl-C once its first probe line shows (a program parked on
the network service, not in a sleep, still dies), then /test/numbered
printing `line 1` to `line 200`, then Shift+PgUp, typed as the tty's escape
sequence, showing an earlier line and not the last. Then `exit` in that
last terminal must leave the empty desktop up, not log out (`SESSION`), and
Alt+Shift+Q logs out (`QUIT`): the same login must come back and stay clean for the settle the first login
has, deny a wrong password again (its keys timed as `KEYLAG relogin`) and
open a fresh terminal for harland, again on an empty desktop first. Every
scenario's login goes through that empty desktop and its Alt+Enter.
The splash's screendump also has to be at least 1400x900 (AGAST #5459):
below that the frame is the firmware's small default mode, which the loader
did not raise. The terminal's caret is checked on the screendump too: the
cursor is a solid ink block one cell past the prompt, so a screen without it
fails rather than passing on text alone. Prints `FRAME <seconds>` when the
splash is first seen (`FRAME <seconds> on `prism: art loaded`` when only
the screendump the serial reader takes on that line caught it: with the
boot done, the splash is up just its 250 ms fade, which a loaded host's
screendump loop can miss; a login up with the splash on no screendump
fails at once, naming how long it showed), `RESOLUTION WxH` with it,
`CARET (row, col)` when checked, `LOGOUT` and `RELOGIN` for the second login, and `PASS` when the
terminal is back after it. Every boot ends with a `TIMELINE` line, its
slowest phases and what its screendumps cost, and keeps every phase's
seconds as timeline.txt among its frames; `prism_session.py boot-times LOG`
prints a serial log's firmware-and-loader and kernel seconds. Exit 0
pass; 1 a phase failed; 3 QEMU could not be started.

`--laptop` runs the laptop stick's scenario instead (harland's
test_laptop_prism_boot.sh): the splash and the login as above, then the
right password, the empty desktop and Alt+Enter's one terminal tile on the
wallpaper, where `echo hi` must print `hi` and a prompt. Every key is the
USB keyboard's, the only one the Acer has. Prints `LAPTOP TERMINAL`,
`LAPTOP ECHO` and `PASS`.

`--vkcube` runs the guest-surface scenario instead. Its login takes the
right password first, so a splash key that reached the field fails it as a
denial (the main scenario's wrong password would hide one). After login, typing
`vkcube` at the shell prompt makes rzsh ask the session for a guest tile;
the tile is read back by its face colours, `Ctrl-T` swaps the split and
must move and shrink the cube into the new pane, and two screendumps a
second apart must differ, so the cube is turning. `Ctrl-Q` then closes the
tile, `vkcube` opens it again and `vkcube --off` closes it: each close must
leave one terminal tile with the prompt and no cube on the screen. Prints
`VK SPLIT`, `VK RESIZED`, `VK SPIN turned`, `VK CLOSED`, `VK OFF` and `PASS`.

`--doom` runs the fullscreen-client scenario instead: after the login,
`doom` at the prompt maps the frame. Once its menu is up (not the solid
frame it shows while loading), Enter picks NEW GAME, Up goes down once and
comes up DOOM_WALK_S later, and Left keeps turning; DOOM_FRAMES distinct
pictures after the menu prove the game runs and is drawn. Ctrl-C must then
return to a prompt with nothing between `doom`'s prompt line and it but DOOM's own
`doom:` lines: a key echoed there is one DOOM did not get. DOOM's quit line
must then show 35 tics a second of play, and a vanilla walk's distance for
the tics it walked, each within 10%: the pane reports the release, so the
walk has no repeat gap. Prints `DOOM MENU`, `DOOM WALK`, `DOOM FRAMES`,
`DOOM EXIT`, `DOOM PACE`, `DOOM FPS` and `PASS`.

`--vkcube-gpu` runs the GPU guest-tile scenario, on the same Venus machine:
`vkcube --gpu` at the prompt runs `vulkan-samples cube`, which names its
Venus device on the terminal and shares the frames the host GPU draws with
the session's guest tile. The tile must hold the GPU's clear colour and a
face shaded across many colours (the session's own rasterizer draws six
flat ones), and two frames a second apart must differ, the second drawn
at the tile's own side, not scaled up (its colour changes at
VKGPU_SHARP_SHARE of the cube's columns and rows). For VKGPU_RATE_S
every screen read off the display (`--vnc`) must show the cube (none
blank) from one frame (none torn: the renderer stamps its frame number into
the square's top-left and bottom-right pixels, and the two must agree), and
the session's own
`prism: guest tile ... fps` lines must show at least VKGPU_MIN_FPS. After
the resize key the stacked tile must still show the GPU's cube, and after
`Ctrl-C` stops the renderer the tile must close. The renderer then runs
again once per way it can end (VKGPU_ENDS): Ctrl-C while it opens the
device and at three points in the stream, `--frames N`, and `kill` of it
as a background job, whose tile keeps its last frame until `vkcube --off`.
After each the session must still draw: an `echo` comes back under a fresh
prompt. Prints `VKGPU DEVICE`, `VKGPU SPLIT`, `VKGPU SPIN`, `VKGPU SHARP`,
`VKGPU RATE`, `VKGPU FRAMES`, `VKGPU RESIZED`, a `VKGPU CLOSED` per end,
`VKGPU KILLED`, `VKGPU ALIVE` and `PASS`.

`--vulkan-sweep` runs the GPU scenario instead, on a machine with a Venus
virtio-gpu (test_prism_boot.sh's vulkan stage): after the login,
`vulkan-samples sweep` at the prompt runs the samples catalog through the
GPU capability the session's shell inherits. It must open the Venus
device, pass hello_triangle and reach its tally; a refused open or a
capability the kernel denies is the failure. Samples the host's GPU cannot
run fail on their own and are counted, not judged. Prints `VULKAN
TERMINAL`, `VULKAN SWEEP` and `PASS`.

`--vulkan-memprobe` runs `vulkan-samples memprobe` at the prompt on the
same machine instead. It prints every `VKMEM` line the probe showed and
passes only on `VKMEM PASS`: every host-visible memory type read back
every word the device wrote. Prints `VKMEM TERMINAL`, the `VKMEM` lines
and `PASS`.

`--build` flicks the pointer while the guest builds: after the login the
terminal starts BUILD_COMMAND, cold debug builds of two copies of steven with
the image's toolchain and then a release one, about twice as long as the
fewest flicks need, and a second terminal opens beside it. The
pointer is flicked between the two up to BUILD_FLICKS times, while the build
runs: a flick it ended under is not counted, and BUILD_FLICKS_LEAST must be.
At most BUILD_LATE_PERCENT of all the arrow's placements may be over the
session's budget by its own time. On
TCG, which shares one host thread's pace with the build, and on a host that
held QEMU off its CPUs for more than HOST_HELD_PERCENT of the flicks,
they are printed and not judged. The build must exit 0. Prints `BUILD FLICK`
per flick, `BUILD FLICKS`, `BUILD PACE judged` or `BUILD PACE not judged:
<why>`, `BUILD took` and `PASS`.

`--panda SHM` runs the panda-window scenario instead, on a machine whose
ivshmem window is the host file SHM: a fake renderer here answers each
request /bin/panda publishes with a solid PANDA_RGB frame, acked the way
panic-panda's vkrender daemon acks one, so no host Vulkan is needed. After
the login `panda` at the prompt must put that colour up in the centered
third of the screen; a pointer drag across it (QMP abs events on the
virtio tablet, which the session writes to panda's pty as `P x y buttons`
lines) must leave at most PANDA_QUIET_ROWS new rows of text on the
terminal after panda's start line, since panda reads its pty raw and
nothing echoes the lines; then `q` must take the window down, the region
showing what it showed before panda ran, and panda's closing line must
count the pointer lines it read. Prints `PANDA UP`, `PANDA QUIET <rows>`,
`PANDA CLOSED` and `PASS`.

`--pools` reads the kernel's system-wide pools at rest, on the desktop a
person leaves up: after the login the first terminal cats POOLS_COMMAND
(each /sys/pool file is `<in use> <cap>`), writes a stand-in account file
and starts an interactive steven, idle at its prompt; Alt+Enter opens a
second terminal with a second steven, and Alt+Enter a third, which waits
POOLS_REST_S and cats the pools again. Both Stevens must still be up when
the pools are read. Then `clear ; ps` lists the processes, if they fit
the pane. Prints `POOL-BASE <pool> <in use> <cap>` per pool before the
Stevens, `POOLS STEVEN` per steven, `POOL <pool> <in use> <cap>` per pool
at rest, `POOLS PS` per process (or a `NOTE`) and `PASS`.

`--ssh PORT USER` runs the ssh scenario instead: after the login, the
terminal pipes a line into the shipped `/bin/ssh -i /keys/id_ed25519 ...
'tr a-z A-Z; id'`, whose screen must show the line the remote `tr` read
from ssh's stdin (`PIPED42`), the remote `uid=` line and `SSHOK=0`; then the same
login with no command must give a remote shell on a pty that runs a typed
line (`SHELL42`) and returns to rzsh with `SSHSHELL=0` on `exit`; a third login
with no key is answered with two wrong passwords and Ctrl-C at the third
prompt, and must end `Permission denied` and `SSHFAIL=255`. It proves the
handshake and command round-trip against the boot test's hermetic sshd on
10.0.2.2 and the prompt's raw-mode Ctrl-C, as a prismterm delivers them.

`--ping NAME ADDR --serial LOG` runs the lookup scenario instead: after the
login it waits for resolvd's line taking the DHCP lease's DNS servers in the
boot's serial LOG, types `ping -c 1 NAME` and requires the reply line from
ADDR on screen. test_prism_ping_boot.sh runs it on fakelan, so the name
resolves through resolvd in the desktop `make prism` boots. Prints
`PING TERMINAL`, `RESOLVD` (or a `NOTE` when the lease line never came),
`PING`, `GRAB` and `PASS`. The `GRAB` step then types `grab --max-time N
http://NAME/`: fakelan serves no HTTP, so grab must fail, but past the
lookup, which proves the session's shell hands grab its resolver capability.
"""

from __future__ import annotations

import argparse
import bisect
import contextlib
import mmap
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FBCON_TOOLS = HERE.parents[1] / "harland" / "tools"
FONT_SRC = ROOT / "projects" / "angelo" / "src" / "mono.ritz"
# The faces' cell sizes (FONT_CELL_W_LARGE, ...).
FONT_DATA_SRC = ROOT / "projects" / "angelo" / "src" / "mono_data.ritz"
# The face prism rasterizes, and angelo's tool that rasterizes it the same way.
MONO_TTF = ROOT / "projects" / "angelo" / "fonts" / "JetBrainsMonoNL-Regular.ttf"
MONO_FACE_BIN = ROOT / "projects" / "angelo" / "build" / "debug" / "mono-face"
TILE_SRC = ROOT / "projects" / "prism" / "src" / "session" / "tile.ritz"
PALETTE_SRC = ROOT / "projects" / "ritz" / "ritzlib" / "term_palette.ritz"
THEME_SRC = ROOT / "projects" / "iris" / "lib" / "core" / "theme.ritz"
sys.path.insert(0, str(FBCON_TOOLS))

import fbcon_screen  # noqa: E402
import prism_art  # noqa: E402  (what the session draws from the art)
import prism_frame  # noqa: E402  (the demo's grey background and triangle)
import vnc_screen  # noqa: E402  (a GL display's screen, read over VNC)
from stall_dump import smp_cpus, stall_report  # noqa: E402  (the kernel's state when a guest stops)

# The focused pane's rim.
ACCENT = (0x7E, 0xC8, 0xE3)
# Super+Space opens the second pane; Alt+Tab moves focus.
SUPER_SPACE = "meta_l-spc"
ALT_TAB = "alt-tab"
# The WM chords the session's grab table takes: Alt+Enter
# tiles another terminal, Alt+Space cycles the layout (columns, rows, ...),
# and Alt+1..Alt+9, Alt+0 show desktops 1..10.
ALT_ENTER = "alt-ret"
ALT_SPACE = "alt-spc"
ALT_SHIFT_TAB = "alt-shift-tab"
# wm/layout.ritz MASTER_WEIGHT: bento's master beside one equal column.
BENTO_MASTER_WEIGHT = 2.0
# How long a held chord's layout must stay put: a second firing lands
# well inside it, since every edge of the hold is sent at once.
HELD_SETTLE_S = 1.5
DESKTOP_COUNT = 10
# The M9 chords: split below, select and move a tile, resize its borders,
# and the second layout chord.
ALT_SHIFT_ENTER = "alt-shift-ret"
ALT_BRACKET_LEFT = "alt-bracket_left"
ALT_BRACKET_RIGHT = "alt-bracket_right"
ALT_SHIFT_BRACKET_RIGHT = "alt-shift-bracket_right"
ALT_DOWN = "alt-down"
ALT_RIGHT = "alt-right"
ALT_UP = "alt-up"
ALT_SHIFT_DOWN = "alt-shift-down"
ALT_SHIFT_UP = "alt-shift-up"
ALT_BACKSLASH = "alt-backslash"
ALT_V = "alt-v"
RESIZE_UP = "up"
RESIZE_RIGHT = "right"
RESIZE_DONE = "ret"
LAYOUT_SRC = ROOT / "projects" / "prism" / "src" / "wm" / "layout.ritz"
OSD_SRC = ROOT / "projects" / "prism" / "src" / "wm" / "layout_osd.ritz"
# Each preset's name, as wm/layout.ritz Preset.name gives it.
PRESET_NAMES = tuple(re.findall(r'=> "([a-z]+)"', LAYOUT_SRC.read_text()))
# How long the layout overlay may take to show after its chord.
OSD_CATCH_S = 5.0
# What the M9 gate prints, each a line test_prism_boot.sh requires.
M9_SPLIT_BELOW = "CHORD Alt+Shift+Enter split the pane, the new one below it"
M9_SPLIT_BESIDE = "CHORD Alt+Enter split the lower pane, the new one beside it"
M9_SELECT_PREV = "CHORD Alt+[ selected the pane before, no tile moved"
M9_SELECT_NEXT = "CHORD Alt+] selected the pane after, no tile moved"
M9_SELECT_WRAP = "CHORD Alt+] wrapped to the first pane, no tile moved"
M9_ARROW_DOWN = "CHORD Alt+Down selected the lower-left tile, no tile moved"
M9_ARROW_RIGHT = "CHORD Alt+Right selected the tile to its right, no tile moved"
M9_ARROW_UP = "CHORD Alt+Up selected the top tile, no tile moved"
M9_SWAP_DOWN = "CHORD Alt+Shift+Down swapped the top tile with the lower-left one"
M9_SWAP_UP = "CHORD Alt+Shift+Up swapped them back"
M9_MOVE_LATER = "CHORD Alt+Shift+] moved the selected pane one place later"
M9_RESIZE_TOP = "CHORD Alt+V selected the lower-left pane's top border"
M9_RESIZE_UP = "CHORD Up moved the border one step up"
M9_RESIZE_SIDE = "CHORD Alt+V again selected its right border"
M9_RESIZE_RIGHT = "CHORD Right moved the border one step right"
M9_RESIZE_DONE = "CHORD Enter left resize mode, the sizes kept"
M9_CYCLE_SPACE = "CHORD Alt+Space showed columns, the overlay named it"
M9_CYCLE_BACKSLASH = "CHORD Alt+Backslash showed rows, the overlay named it"
M9_CLOSED = "CHORD exit closed desktop 10's three panes"
M9_MARKERS = (
    M9_SPLIT_BELOW, M9_SPLIT_BESIDE, M9_SELECT_PREV, M9_SELECT_NEXT, M9_SELECT_WRAP,
    M9_ARROW_DOWN, M9_ARROW_RIGHT, M9_ARROW_UP, M9_SWAP_DOWN, M9_SWAP_UP,
    M9_MOVE_LATER, M9_RESIZE_TOP, M9_RESIZE_UP, M9_RESIZE_SIDE, M9_RESIZE_RIGHT,
    M9_RESIZE_DONE, M9_CYCLE_SPACE, M9_CYCLE_BACKSLASH, M9_CLOSED,
)
ECHO_TEN = "e c h o spc t e n ret"
# Alt+` shows the launcher over the tiles; `term` then Enter launches the
# Terminal app in a new tiled pane, and Escape puts the launcher away.
ALT_GRAVE = "alt-grave_accent"
# The desktop clock's panel (prism/src/session/clock.ritz).
CLOCK_SRC = ROOT / "projects" / "prism" / "src" / "session" / "clock.ritz"
# The pointer's arrow as prism/src/compositor/cursor.ritz draws it, and the
# tablet positions the trail check moves it to, in QEMU's 0..32767 scale:
# two far apart on the empty desktop 10, then the bottom-right corner, where
# only its tip shows and no later check looks.
CURSOR_W, CURSOR_H = 12, 19
POINTER_A = (8000, 8000)
POINTER_B = (24000, 22000)
POINTER_PARK = (32767, 32767)
# The border drag (prism/src/wm/resize.ritz): after the flick the pointer
# goes to the gap between desktop 1's first two rows, a quarter of the way
# across, clear of the tile checks at the middle, and must turn into the
# up-down resize arrow (compositor/cursor.ritz: its hotspot on the shaft's
# white, the black tip RESIZE_LONG // 2 above). A left drag of DRAG_PX
# down, in DRAG_STEPS moves, must give the first row that much and take
# it from the second; the drag back gives three equal rows again.
RESIZE_LONG = 17
CURSOR_FILL_RGB = (0xFF, 0xFF, 0xFF)
CURSOR_OUTLINE_RGB = (0, 0, 0)
DRAG_PX = 48
DRAG_STEPS = 12
DRAG_GAP_S = 0.03
DRAG_TIMEOUT_S = 30
# The flick: the pointer thrown between the top and bottom of three rows at
# FLICK_HZ for FLICK_S, each crossing moving the focus. The session reports
# it on COM1 once the pointer rests (prism/src/session/pointer_lag.ritz).
FLICK_HZ = 20
FLICK_S = 5
FLICK_MIN_MOVES = FLICK_HZ * FLICK_S // 2
FLICK_REPORT = re.compile(
    r"prism: pointer flick (\d+) moves, (\d+) frames, mean (\d+)us, slowest (\d+)us, "
    r"(\d+) over (\d+)us")
# Before it the session lists each motion's read and each late placement
# (`since+lag`), in microseconds from the flick's first motion.
FLICK_READS = re.compile(r"prism: pointer flick reads((?: -?\d+)+)$")
FLICK_LATE = re.compile(r"prism: pointer flick late((?: -?\d+\+\d+)+)$")
# The session counts placements over its budget, one 60 Hz frame. A host
# that deschedules QEMU, or keeps it waiting on a disk, makes placements
# late by any amount, whatever the session does: the harness samples both
# (HostWait) and discounts them from the placement they fell in.
# A session that holds the arrow behind its own work makes most placements
# late with the host idle. The flick passes with at most FLICK_OVER_ALLOWED
# of its 100 over the budget by the session's own time
# (prism/docs/POINTER.md).
FLICK_OVER_ALLOWED = 10
# The --build scenario: the most flicks made while the guest builds steven,
# the fewest it must outlast, and the share of all their placements that may
# be late by the session's own time. test_prism_boot.sh stages the package at
# BUILD_SOURCE.
BUILD_SOURCE = "/test/build-steven"
BUILD_COMMAND = (f"cp -r {BUILD_SOURCE} /tmp/steven ; cp -r {BUILD_SOURCE} /tmp/again ; "
                 "cd /tmp/again ; rz build --target-os harland -j 4 ; "
                 "cd /tmp/steven ; rz build --target-os harland -j 4 ; "
                 "rz build --release --target-os harland -j 4 ; echo BUILT=$?")
BUILD_EXIT = re.compile(r"BUILT=(\d+)")
BUILD_FLICKS = 5
BUILD_FLICKS_LEAST = 3
BUILD_LATE_PERCENT = 10
# Past this share of the flicks' time with QEMU held off its CPUs, the
# guest's CPUs stall one another in ways HostWait cannot take off a
# placement, and the lateness is the host's load (prism/docs/POINTER.md).
# The build's flicks are then not judged, and a flick on an idle desktop
# that fails is INCONCLUSIVE.
HOST_HELD_PERCENT = 40
# From a flick's last move to the end of its report on the console: past
# pointer_lag.ritz's FLICK_QUIET_US.
BUILD_REPORT_S = 1.5
# From the typed command to the first flick: past the copy, into the steps.
BUILD_SETTLE_S = 5.0
# How often QEMU's threads' waits are sampled during the flick.
HOST_SAMPLE_S = 0.001
# QEMU's vCPU threads, by the name it gives them.
VCPU_THREAD = re.compile(r"CPU \d+/(KVM|TCG|HVF|WHPX)")
FLICK_TIMEOUT_S = 30.0
LAUNCH_TERMINAL = "t e r m down up ret"
ESCAPE = "esc"
# Find and open: Alt+` and `e1m1` find DOOM's WAD in the
# launcher's file index, /share/doom/e1m1.wad; Enter opens it in the app the
# registry names for a .wad, DOOM, which takes the frame from the pane the
# desktop runs it in. NEW GAME shows the status bar drawn from the WAD's own
# STBAR lump, so the file DOOM loaded is the one found. Ctrl-C ends DOOM and
# its pane closes. The session prints FIND_LISTED once the index has answered
# the search; without a serial log the index gets FIND_SETTLE_S.
FIND_WAD = "e 1 m 1"
FIND_LISTED = re.compile(r"prism: launcher files for e1m1: [1-9]")
FIND_SETTLE_S = 3.0
FIND_TIMEOUT_S = 30.0
OPEN_TIMEOUT_S = 40.0


def alt_desktop(desktop: int) -> str:
    """The chord that shows `desktop`, 1..10: Alt+0 is desktop 10."""
    return f"alt-{desktop % 10}"
FBCON_BG = (0x10, 0x20, 0x40)
GREY = (0x80, 0x80, 0x80)
SAMPLE_STEP = 4
# The art is checked at every ART_STEP-th pixel in each axis, the bar at
# every BAR_STEP-th pixel of its rows.
ART_STEP = 16
BAR_STEP = 2
# The smallest frame the boot accepts. Under it the screen is
# the firmware's 1280x800 default, not the 1600x900 mode the harness asks
# QEMU's VGA EDID to advertise.
MIN_WIDTH = 1400
MIN_HEIGHT = 900

EXIT_FAIL = 1
EXIT_SETUP = 3

WRONG = "n o p e ret"
PASSWORD = "h a r l a n d ret"
# The account the split session's greeter asks for first (test_prism_boot.sh
# makes it with authd's adduser).
LOGIN_NAME = "h a r l a n d ret"
# Typed while the splash is up. No session owns the console
# yet, so these bytes must be dropped: if they were buffered they would land
# in the login's password field as `*` in place of the placeholder.
SPLASH_KEYS = "s p o i l"
# The evdev code the kernel logs for each splash key, so a verdict names it.
SPLASH_KEY_CODES = {"s": 31, "p": 25, "o": 24, "i": 23, "l": 38}
# With a serial log, the splash keys are typed when the session prints this
# line, as one burst, and judged against the line after its drain. The
# session prints `art loaded` with its splash up and at least its 250 ms fade
# before the drain, however fast the kernel boots; a screendump trigger
# raced that drain once the -O1 kernel shortened the loader's splash.
SPLASH_MARKER = "prism: art loaded"
LOGIN_MARKER = "prism: login up"
# The screendump the reader takes on SPLASH_MARKER, among the boot's frames.
SPLASH_MARKER_SHOT = "splash-marker.ppm"
# One key event as the kernel's virtio-input driver logs it.
KEY_EVENT = re.compile(r"\[virtio-input\] event type=1 code=(\d+) value=(\d+)")
# How long the login must stay clean after it is first seen, so a leak that
# renders just after the phase change is caught rather than raced past.
LOGIN_SETTLE_S = 1.0
# The longest a key typed at the login may take to reach the screen, from
# send-key to the screendump that shows it, by the machine's accelerator.
# The slowest key of a password is spared (`keylag_verdict`).
KEY_BUDGET_TCG_MS = 250.0
KEY_BUDGET_KVM_MS = 100.0
# How long one key may take to show at all before the phase gives up.
KEY_SHOW_TIMEOUT_S = 10.0
# The shell on the pty is already interactive at login, so a TAB reaches its
# editor directly, which completes a command from $PATH (`ec` -> `echo`) and
# a path argument (`/et` -> `/etc/`). The _TEXT constants here and below are
# what the prompt line shows after the prompt (`prompt_command`).
TAB_COMMAND = "e c tab"
TAB_COMMAND_TEXT = "echo"
TAB_PATH = "c a t spc slash e t tab"
TAB_PATH_TEXT = "cat /etc/"
# The tiled desktop: Super+Space opens a second pane with its
# own shell, Alt+Tab moves focus, and each pane's `echo` output is read from
# its own grid. `exit` in the focused pane closes it; the survivor fills the
# screen and the single-pane gate below continues on it.
ECHO_ONE = "e c h o spc o n e ret"
ECHO_TWO = "e c h o spc t w o ret"
EXIT = "e x i t ret"
# `echo` and then ` hi` as two halves: the first must show before Enter is
# typed, the shell echoing each key through the pty as it arrives.
ECHO_PREFIX = "e c h o"
ECHO_REST = "spc h i ret"
# The line editor edits at the caret, not only at the end: `echo xyz`, two
# Lefts, then an `a` between x and y, which runs as `echo xayz`.
MIDLINE = "e c h o spc x y z left left a ret"
MIDLINE_OUTPUT = "xayz"
# `clear` must blank the screen but for a fresh prompt.
CLEAR = "c l e a r ret"
# What the shell runs, each command on a clear screen, with how the first line
# it prints must start: the default account's environment, ssh-keygen finding
# ~/.ssh through it, and the help of the tools the image ships for the user.
# Only the first line of a help is printed: the whole text can be longer than
# the pane, which scrolls that line off the screen.
SHELL_RUNS = (
    ("echo $HOME $USER $LOGNAME $SHELL", "/home/harland harland harland /bin/rzsh"),
    ("ssh-keygen -l", "ssh-keygen: cannot read key file /home/harland/.ssh/id_ed25519"),
    ("/bin/deckard --help | head -n 1", "usage: deckard"),
    ("/bin/grab --help | head -n 1", "grab - fetch an HTTP(S) URL"),
    ("/bin/ssh-keygen -h | head -n 1", "Usage: ssh-keygen"),
)
# The graphics demo, run from the terminal. It maps the frame for itself,
# so its triangle must stay until the next key restores the session. `_` is
# shift-minus on the guest's keyboard.
NESTED = "slash b i n slash p r i s m shift-minus d e m o ret"
# How long the demo's frame must stay untouched before a key brings the
# terminal back.
NESTED_HOLD_S = 2.0
# Any key takes the frame back from a client: an empty line is enough, and
# the shell on the pty answers it with a fresh prompt.
RESTORE = "ret"
# The editor in the terminal: its status line (insert NORMAL) must show, and
# `:q` must return to the prompt. A full-screen program works only because
# the shell runs on a pseudo-terminal.
EDITOR = "slash b i n slash b u d d h a f i n g e r ret"
EDITOR_QUIT = "shift-semicolon q ret"
NUMBERED_COUNT = 200
NUMBERED = "slash t e s t slash n u m b e r e d spc 2 0 0 ret"
# Shift+PgUp as the tty sends it, ESC [ 5 ; 2 ~. The console is raw, so the
# bytes reach the session at once; it scrolls, and the shell ignores the key.
SCROLL_UP = "esc bracket_left 5 semicolon 2 shift-grave_accent"
# Shift+PgDn: back to the live view.
SCROLL_DOWN = "esc bracket_left 6 semicolon 2 shift-grave_accent"
# A command that keeps running until Ctrl-C reaches it, and the two
# keys that must travel the same byte path: Ctrl-C (0x03) to the command's
# pty master, Up (ESC [ A) to the shell's line editor.
SLEEP_LINE = "s l e e p spc 1 0 0"
SLEEP_TEXT = "sleep 100"
CTRL_C = "ctrl-c"
UP = "up"
# The monitor (`--dash`): dash from the terminal, its process table read
# for long enough to span two of its 800 ms refreshes, and `q` back to the
# prompt.
DASH = "d a s h ret"
DASH_QUIT = "q"
DASH_HOLD_S = 2.0
# The table's heading, and the state words /sys/proc/<pid>/state holds
# (harland kernel/src/fs/sys.ritz state_name). USER, between PID and STATE,
# is `system` for the root job and the job's number for any other (dash
# lib/console.ritz job_user). Between STATE and COMMAND sit
# the measured columns (dash lib/proc_usage.ritz UsageColumn),
# each right-aligned in its width and one space; a narrow table drops them
# from the last, so the heading holds a prefix of the five.
DASH_HEADING = re.compile(
    r"^ *PID USER +STATE +"
    r"(?:(?P<cpu>CPU) +(?:(?P<mem>MEM GB) +(?:(?P<io>I/O GB/s) +"
    r"(?:(?P<net>NET GB/s) +(?:(?P<calls>CALLS/s) +)?)?)?)?)?"
    r"COMMAND"
)
DASH_STATES = ("RUNNING", "BLOCKED", "ZOMBIE", "NEW", "FREE")
DASH_USER = re.compile(r"system|\d+")
# Each measured column: its heading group, its heading, its width, and the
# forms of its cells (`-` is no reading yet).
# A GB amount: a number, or `<.01` for a non-zero amount under a hundredth.
DASH_GB = r"(?:\d+(?:\.\d+)?|<\.01)"
DASH_PAIR = rf"(?:{DASH_GB}|-)/(?:{DASH_GB}|-)|-"
# Calls per second in at most three characters, and the forwarded share.
DASH_CALLS = r"(?:\d{1,3}|\d{1,2}[KM]|\.\dM)/(?:100%|\d{1,2}%|-)|-"
DASH_COLUMNS = (
    ("cpu", "CPU", 4, re.compile(r"(?:\d+%|-)"), "a whole percent or -"),
    ("mem", "MEM GB", 6, re.compile(rf"(?:{DASH_GB}|-)"), "GB or -"),
    ("io", "I/O GB/s", 9, re.compile(DASH_PAIR), "read/write GB/s or -"),
    ("net", "NET GB/s", 9, re.compile(DASH_PAIR), "rx/tx GB/s or -"),
    ("calls", "CALLS/s", 8, re.compile(DASH_CALLS), "calls a second/forwarded share or -"),
)
# The dash stage's busy process: started in the background before dash,
# its row must show CPU above 0% within DASH_USAGE_WAIT_S of the first
# table (dash's first frame has no rates). /test/spin computes forever
# without a syscall (harland tier1 src/spin.ritz).
DASH_BUSY = "/test/spin &"
DASH_BUSY_COMMAND = "spin"
DASH_BUSY_STARTED = "spin: running"
DASH_USAGE_WAIT_S = 30.0
# dash's first table, a settled frame of it, within this of typing `dash`.
DASH_DRAW_WAIT_S = 30.0
# A table still dash's first frame after DASH_USAGE_WAIT_S is a stall: the
# vCPUs and (with --kernel-elf) the kernel's state are printed, then `q` is
# typed and the prompt has this long to come back. A prompt is a dash that
# ran and read its keys but drew nothing after its first frame; none is a
# guest, or a terminal, that stopped.
DASH_STALL_PROBE_S = 10.0
# The NET check (`--dash-net HOST_RPERF`, which test_prism_boot.sh passes
# unless PRISM_DASH_NET=0): the guest's rperf sends to a host rperf server
# for long enough to outlast the stage, and its row must show a non-zero NET
# side (`<.01` counts: slirp under TCG moves well under 10 MB/s).
DASH_NET_SECONDS = 120
# The idle scenario (`--idle`): /bin/sysrate in the background, then dash
# in the terminal, nothing typed or drawn but dash's refreshes. sysrate's
# window opens IDLE_AFTER_S after it starts, once dash has drawn, and lasts
# IDLE_WINDOW_S; dash quits IDLE_MARGIN_S after it, and the shell prints
# sysrate's verdict from IDLE_OUT. Every process must stay under IDLE_BUDGET
# syscalls a second, or its allowance.
IDLE_AFTER_S = 4
IDLE_WINDOW_S = 5
IDLE_MARGIN_S = 2
IDLE_BUDGET = 10
# The processes whose idle work is dash's refresh, each allowed its cost
# with room to spare (measured, KVM: dash 38, prism_session 16, netd 10):
# - dash: every 800 ms it reads /sys/cpu/table, /sys/proc/table, two
#   /sys/mem files and netd's /sys/net/procs and /sys/net/links (open,
#   read, read to the end, close), NetInfo, NetAddr and the window size,
#   writes one frame and polls its keys: about 30 calls a refresh.
# - prism_session: one wake per dash frame reads the pty, paints, presents
#   and parks again: about 13 calls a frame.
# - netd: answers dash's two /sys/net reads a refresh (a request page
#   mapped and a wait each), and wakes once a second on DrvIrqWait's
#   quiet-link backstop.
IDLE_ALLOWANCES: tuple[str, ...] = ("dash=45", "prism_session=25", "netd=15")
IDLE_OUT = "/tmp/idle.txt"
IDLE_RESULT_WAIT_S = 30.0
# One process's line, as sysrate prints it: `<pid> <name> <rate>/s`.
IDLE_RATE = re.compile(r"(\d+) (\S+) (\d+\.\d)/s")
# One syscall's line: `<name> <rate>/s`, a number that is no syscall in hex.
IDLE_SYSCALL = re.compile(r"(\S+) (\d+\.\d)/s")


def idle_command() -> str:
    """The background sysrate line the idle scenario types first."""
    words = ["sysrate", "--after", str(IDLE_AFTER_S), "--out", IDLE_OUT,
             str(IDLE_WINDOW_S), str(IDLE_BUDGET), *IDLE_ALLOWANCES, "&"]
    return " ".join(words)


def idle_verdict(lines: list[str]) -> str | None:
    """`OK` or `OVER` once sysrate printed its verdict, else None."""
    for line in lines:
        if "SYSRATE OK" in line:
            return "OK"
        if "SYSRATE OVER" in line:
            return "OVER"
    return None


def idle_sections(lines: list[str]) -> tuple[list[str], list[str]]:
    """sysrate's rate lines on the screen, split at its SYSCALLS heading:
    the processes' `<pid> <name> <rate>/s` above it and the syscalls'
    `<name> <rate>/s` below, up to the verdict (an OVER verdict lists
    processes again)."""
    at = next((i for i, line in enumerate(lines) if line.strip() == "SYSCALLS"), len(lines))
    end = next((i for i in range(at, len(lines)) if lines[i].startswith("SYSRATE")), len(lines))
    return lines[:at], lines[at:end]


def idle_rates(lines: list[str]) -> list[str]:
    """Each process's `<pid> <name> <rate>`, from sysrate's process section."""
    procs, _ = idle_sections(lines)
    return [" ".join(m.groups()) for line in procs for m in IDLE_RATE.finditer(line)]


def idle_syscalls(lines: list[str]) -> list[str]:
    """Each busiest syscall's `<name> <rate>`, from sysrate's SYSCALLS section."""
    _, calls = idle_sections(lines)
    return [" ".join(m.groups()) for line in calls for m in IDLE_SYSCALL.finditer(line)]


# The pools scenario (`--pools`): the kernel's fixed-size pools, each
# /sys/pool file one `<in use> <cap>` line, catted in POOL_NAMES' order.
# A pool at its cap fails the next create of its kind: PIPE_MAX pipes in
# use is "every spawn fails".
POOL_NAMES: tuple[str, ...] = ("pipes", "procs", "jobs", "exchanges", "shm", "channels")
POOLS_COMMAND = "cat " + " ".join(f"/sys/pool/{name}" for name in POOL_NAMES)
POOL_LINE = re.compile(r"(\d+) (\d+)")
# steven reads its bearer from $STEVEN_ACCOUNT before its session starts,
# and exits without one. The image has no account, so the first terminal
# writes a stand-in: no turn is taken, so nothing is ever sent with it.
POOLS_ACCOUNT = "/tmp/pools-account.env"
POOLS_STEVEN = f"export STEVEN_ACCOUNT={POOLS_ACCOUNT} ; steven"
POOLS_FIRST_STEVEN = f"echo CLAUDE_CODE_OAUTH_TOKEN=pools > {POOLS_ACCOUNT} ; {POOLS_STEVEN}"
# steven's status line at its idle prompt (steven lib/screen READY).
STEVEN_READY = "steven: ready"
# Its status line is index-0 ink (the terminal's own background) on green:
# too little contrast for cell_glyph to read every letter, so it decodes
# as `?te?e?? ?e???`. Each `?` there stands for the letter it could not read.
STEVEN_READY_KNOWN_MIN = 3


def shows_status(line: str, want: str) -> bool:
    """Whether `line` holds `want`, each undecoded `?` standing for one of its
    letters, with at least STEVEN_READY_KNOWN_MIN of them read as themselves."""
    for at in range(len(line) - len(want) + 1):
        window = line[at : at + len(want)]
        if all(c == w or c == "?" for c, w in zip(window, want)) and \
                sum(c == w and w != " " for c, w in zip(window, want)) >= STEVEN_READY_KNOWN_MIN:
            return True
    return False
STEVEN_UP_WAIT_S = 90.0
# How long a new tile, or a command's output, may take to show.
POOLS_SHOW_WAIT_S = 30.0
# How long the desktop rests, the third terminal up, before the read.
POOLS_REST_S = 5.0
POOLS_PS = "clear ; ps"
# One ps row: PID, PPID, STATE and NAME, its tabs shown as spaces.
PS_ROW = re.compile(r"(\d+)\s+(\d+)\s+([A-Z]+)\s+(\S.*)")


def pool_readings(lines: list[str]) -> list[tuple[str, int, int]] | str | None:
    """The pools POOLS_COMMAND printed, as (name, in use, cap) in
    POOL_NAMES' order, once the prompt is back under its output; why, when
    the output is not one `<in use> <cap>` line per pool; None while the
    command has not run or not finished. A narrow pane wraps the command:
    its tail's lines are pieces of POOLS_COMMAND, not output."""
    at = max((i for i, line in enumerate(lines)
              if (prompt_command(line) or "").startswith("cat /sys/pool/")), default=None)
    if at is None:
        return None
    after = lines[at + 1:]
    end = next((i for i, line in enumerate(after) if starts_with_prompt(line)), None)
    if end is None:
        return None
    counts: list[tuple[int, int]] = []
    other: list[str] = []
    for line in after[:end]:
        text = line.strip()
        m = POOL_LINE.fullmatch(text)
        if m is not None:
            counts.append((int(m.group(1)), int(m.group(2))))
        elif text and text not in POOLS_COMMAND:
            other.append(text)
    if len(counts) != len(POOL_NAMES) or other:
        shown = " | ".join(other) if other else "nothing else"
        return (f"{len(counts)} `<in use> <cap>` lines for the {len(POOL_NAMES)} pools "
                f"({', '.join(POOL_NAMES)}); the pane also shows: {shown}")
    return [(name, used, cap) for name, (used, cap) in zip(POOL_NAMES, counts)]


def steven_problem(lines: list[str]) -> str | None:
    """Why the steven POOLS_STEVEN started has gone, or None while it may
    still be starting or up: the shell's empty prompt is back under the
    line that started it, with steven's last words if it said any. A steven
    that is up holds the pane's screen, so no prompt shows at all."""
    if not job_prompt_back(lines, POOLS_STEVEN):
        return None
    said = [line.strip() for line in lines if line.startswith("steven:")]
    shown = " | ".join(line for line in lines[-4:] if line.strip())
    return f"steven exited: {said[-1]}" if said else f"steven exited; the pane ends {shown}"


def ps_rows(lines: list[str]) -> list[str] | None:
    """`PID PPID STATE NAME` for each row `ps` printed under its heading,
    once the prompt is back under them; None while ps runs, or when its
    heading is not on the pane (the list ran off it)."""
    at = max((i for i, line in enumerate(lines) if line.split()[:2] == ["PID", "PPID"]), default=None)
    if at is None:
        return None
    after = lines[at + 1:]
    end = next((i for i, line in enumerate(after) if starts_with_prompt(line)), None)
    if end is None:
        return None
    return [" ".join(m.groups()) for line in after[:end]
            if (m := PS_ROW.fullmatch(line.strip())) is not None]


DASH_NET_COMMAND = "rperf"
# The guest surface (`--vkcube`): the line that splits the screen, the
# resize key that swaps the split, and how long the spin must be seen over.
VKCUBE = "v k c u b e ret"
VK_RESIZE = "ctrl-t"
# The key that closes the tile, and the line that closes it from the shell.
VK_CLOSE = "ctrl-q"
VKCUBE_OFF = "v k c u b e spc minus minus o f f ret"
VK_SPIN_HOLD_S = 1.2
# The stacked pane's cube is under this fraction of the side-by-side one's.
# (The cube's silhouette grows up to sqrt(2) as it turns, so the two frames
# are not exactly half.)
VK_EXTENT_RATIO = 0.85
# The GPU guest tile (`--vkcube-gpu`): the line that runs the renderer, the
# line it prints once its Venus device is open, the colour Venus clears its
# frame to (vulkan-samples venus_draw CLEAR_R/CLEAR_B, R8G8B8A8_UNORM), and
# how many colours a shaded face must show at least. The session's own cube
# is six flat colours on black.
VKGPU = "vkcube --gpu"
VKGPU_DEVICE = "vkcube: drawing on Virtio-GPU Venus"
VKGPU_CLEAR = (0x03, 0x03, 0x08)
VKGPU_MIN_COLOURS = 16
# The clear colour must fill at least this many scanned pixels of the tile.
VKGPU_MIN_CLEAR = 200
VKGPU_TIMEOUT_S = 60.0
# How long the rate and the shown frames are watched, the rate the
# session's guest-tile lines must reach, and the line itself.
VKGPU_RATE_S = 6.0
# An idle Venus host shows 57 fps, so the floor is not at 60 Hz: it leaves
# room for host load and for the start-up frame in the first window, and
# still fails a tile that misses every second refresh (30 fps).
VKGPU_MIN_FPS = 45.0
VKGPU_RATE_LINE = re.compile(
    r"prism: guest tile ([0-9.]+) fps, worst gap ([0-9.]+) ms, renderer ([0-9.]+) ms, "
    r"show ([0-9.]+) ms a frame")
# After the first close the renderer runs again once per way it can end:
# Ctrl-C while it opens the Venus device (that long after Enter) and that
# long after its first frame is on the screen; `--frames N`, after which it
# exits by itself; and as a background job that `kill` ends, whose tile
# keeps its last frame until `vkcube --off`. After each, the session must
# still draw: the `echo` after it must come back.
VKGPU_ENDS = (
    ("interrupt", "opening", 0.1),
    ("interrupt", "shown", 0.0),
    ("interrupt", "shown", 0.3),
    ("interrupt", "shown", 2.0),
    ("frames",),
    ("kill",),
)
VKGPU_FRAMES = 90
VKGPU_FRAMES_LINE = f"vkcube: {VKGPU_FRAMES} frames"
VKGPU_JOB = "vulkan-samples cube &"
VKGPU_JOB_NOTICE = re.compile(r"\[\d+\] (\d+)$")
VKCUBE_OFF_LINE = "vkcube --off"
VKGPU_ALIVE = "echo vkalive"
VKGPU_ALIVE_MARK = "vkalive"


def vkgpu_end_name(end: tuple | None) -> str:
    """How the renderer ended, for a VKGPU CLOSED line or a failure."""
    if end is None:
        return "with its renderer (Ctrl-C after the resize)"
    if end[0] == "frames":
        return f"with its renderer (--frames {VKGPU_FRAMES}, a normal exit)"
    if end[0] == "kill":
        return "by `vkcube --off` after `kill` ended the renderer's job"
    if end[1] == "opening":
        return f"with its renderer (Ctrl-C {end[2]:.1f} s after Enter, opening the device)"
    return f"with its renderer (Ctrl-C {end[2]:.1f} s into the stream)"


# The blue of a stamped corner: the clear colour's, plus the frame number
# mod 4 (vulkan-samples cube_run stamp_frame).
VKGPU_STAMPS = range(VKGPU_CLEAR[2], VKGPU_CLEAR[2] + 4)
# The share of the cube's columns and rows whose colour must change for the
# tile to be a frame drawn at its side: the lit cube's shade changes at
# nearly every pixel, and a frame scaled up by 4/3 or more changes at no
# more than 3/4 of them.
VKGPU_SHARP_SHARE = 0.75
# The DOOM scenario (`--doom`): a fullscreen program run from the terminal
# takes the frame and must get the keyboard. Enter picks NEW GAME; Left
# turns the player, so each turn is a new picture.
DOOM = "d o o m ret"
DOOM_NEW_GAME = "ret"
DOOM_TURN = "left"
# How long DOOM's menu must stay up before Enter, so the key reaches the
# game and not the shell still starting it.
DOOM_MENU_SETTLE_S = 1.5
# Distinct pictures after NEW GAME that prove the game runs and is drawn.
DOOM_FRAMES = 4
DOOM_PLAY_TIMEOUT_S = 40.0
# How long the shell must stay clean after Ctrl-C ends DOOM: a key DOOM did
# not consume would land in the shell's editor after it.
DOOM_EXIT_SETTLE_S = 1.5
# Downsampling for the whole-frame signature: coarse enough to be quick,
# fine enough that a quarter turn changes it.
FRAME_STEP = 16
# How long Ctrl-C may take to end DOOM and redraw the prompt.
DOOM_EXIT_TIMEOUT_S = 10.0
# The walk: after NEW GAME, Up goes down once and comes up DOOM_WALK_S
# later, as a person holds it: no press in between. DOOM asks its pane for
# each key's press and release (the kitty keyboard protocol), so it must
# walk every tic of the hold, from the first, with no keyboard-repeat gap.
# DOOM runs 35 tics a second of clock however fast it draws, so its quit
# line must show that pace, to within DOOM_WALK_TOLERANCE. A frame reads the
# keys once and runs all its tics with them, so the tics that walked depend
# on the frame rate; DOOM counts them. Each walk tic thrusts the player
# 25 * 2048 and friction keeps 0xE800 / 65536 of the momentum a tic, so once
# the player has coasted to a stop each walk tic has carried them a settled
# step, 8.33 map units: the move must be that many steps, to within
# DOOM_WALK_TOLERANCE. At least half the hold's tics must have walked, or
# the keys did not get through. The start faces a run clear of walls and of
# waking monsters for a hold stretched to 2 s by a frame at each end (doom's
# test_pace.ritz walks it).
DOOM_WALK = "up"
DOOM_WALK_S = 1.0
DOOM_TICRATE = 35
DOOM_FRICTION = 0xE800 / 65536
DOOM_WALK_UNITS_PER_TIC = 25 * 2048 / 65536 / (1 - DOOM_FRICTION)   # a settled walk tic, in map units
DOOM_WALK_TOLERANCE = 0.10
DOOM_REPORT = re.compile(
    r"doom: played (\d+) ms, (\d+) tics, dropped (\d+), walked (\d+) tics, moved (-?\d+) (-?\d+)")
DOOM_FPS = re.compile(r"doom: showed (\d+) frames, (\d+) fps")
# The status bar: a game frame must show STBAR from the wad DOOM boots with
# along the bottom 32 of its 320 by 200 rows, scaled and centred as
# doom/lib/screen.ritz fits the view. The probes are the AMMO and HEALTH
# labels, which no number, face, key or arms panel covers; most must match.
DOOM_WAD = ROOT / "projects" / "doom" / "test" / "fixtures" / "e1m1.wad"
DOOM_VIEW_W = 320
DOOM_VIEW_H = 200
DOOM_BAR_TOP = 168
DOOM_BAR_PROBES = [(x, y) for x in range(2, 102, 4) for y in range(26, 32)]
DOOM_BAR_MATCH = 0.9
DOOM_BAR_TOLERANCE = 4
# How long to wait after Enter before the first Ctrl-C, so the command is
# running on its pty rather than still queued for the shell.
CTRL_C_DELAY_S = 0.7
# A program that runs until Ctrl-C and spends that time parked on the
# network service, not in a sleep: one Ctrl-C, typed once its first probe
# line shows, must end it and return the prompt within PING_STOP_S.
PING_LINE = "p i n g spc 1 dot 1 dot 1 dot 1 ret"
PING_PROBE = "icmp_seq="
PING_STOP_S = 5.0
NUMBERED_LINE = re.compile(r"line (\d+)")

# The panda scenario (`--panda SHM`). /bin/panda asks the session for the
# centered third of the screen and publishes a render request into the
# ivshmem window (panic-panda lib/wire.ritz): magic, version 1, seq at 8,
# ack at 12, width and height at 16 and 20, RGBA8 pixels at byte 4096.
PANDA = "p a n d a ret"
PANDA_QUIT = "q"
PANDA_MAGIC = 0x50414E44
PANDA_VERSION = 1
PANDA_OFF_SEQ = 8
PANDA_OFF_ACK = 12
PANDA_OFF_SIZE = 16
PANDA_PIXEL_OFF = 4096
PANDA_MAX_EDGE = 4096
# The fake renderer's fill: magenta is in neither the wallpaper nor the
# terminal's palette, so a region of it is the panda frame and nothing else.
PANDA_RGB = (0xFF, 0x00, 0xFF)
# How the window region is sampled, and how much of it must be the frame
# while panda runs, or match the screen before panda once it has quit (the
# pointer's cross is painted there once the window is down).
PANDA_STEP = 4
PANDA_SHOWN_PERCENT = 98
PANDA_RESTORED_PERCENT = 99
# The drag: left button down inside the window, PANDA_DRAG_STEPS moves
# across its middle, button up. Each step is a pointer line on panda's pty.
PANDA_DRAG_STEPS = 24
PANDA_DRAG_GAP_S = 0.03
# The rows of text panda's terminal may gain after its start line while the
# drag runs: a cooked pty echoes every pointer line as a row.
PANDA_QUIET_ROWS = 3
PANDA_SETTLE_S = 1.5
PANDA_UP_TIMEOUT_S = 60.0
PANDA_CLOSE_TIMEOUT_S = 15.0
PANDA_START = "panda pid "
PANDA_END = re.compile(r"panda: (\d+) pointer lines, (\d+) frames")
# The virtio tablet's absolute axes, as QMP's input-send-event takes them.
TABLET_MAX = 0x7FFF

# The --ssh scenario: the shipped /bin/ssh in a prismterm, against a hermetic
# sshd the boot test started on the host (10.0.2.2 through netd). The private
# key is in the image at a fixed path; the public half is authorized by that
# server.
SSH_KEY_PATH = "/keys/id_ed25519"
SSH_PASSWORD_TRIES = 3
SSH_RESULT_TIMEOUT_S = 90.0
SSH_HOST = "10.0.2.2"
# The line piped into the remote `tr a-z A-Z`: only a remote command that
# read ssh's stdin shows it upper-cased, which the typed line never does.
SSH_PIPED_TEXT = "piped42"
SSH_PIPED_MARK = "PIPED42"
# The --ping scenario: ping's reply line (nettools net_tool.ritz
# print_ping_reply), resolvd's line when it takes the DHCP lease's DNS
# servers, and how long the terminal waits for that line. The session needs
# no resolver, so the login can beat resolvd to the lease; without the line
# ping still runs, and the failure is ping's own report.
PING_REPLY_RE = re.compile(r"^\d+ bytes from (\S+): icmp_seq=1 time=\d+\.\d{3} ms$")
LEASE_SERVERS = "[resolvd] lease servers:"
PING_LEASE_WAIT_S = 60.0
# The --ping scenario's grab: bounded, since fakelan answers no TCP, and the
# prefix of the one diagnostic that means the lookup itself failed.
GRAB_MAX_TIME_S = 3
GRAB_UNRESOLVED = "grab: cannot resolve"
GRAB_RESULT_TIMEOUT_S = 30.0
# The --steven scenario: a scripted steven session (the replies in the
# image at STEVEN_FIXTURE, projects/steven/tools/weather_session.py) builds
# the weather app with the guest's own rz, against the canned weather server
# test_prism_boot.sh forwards STEVEN_SERVICE to. The session's tool cards,
# in order, prove each step ran and the first build failed; the app, run
# again from the shell, prints the server's line.
STEVEN_FIXTURE = "/test/steven-weather"
STEVEN_SERVICE = "http://10.0.2.100/"
STEVEN_PLACE = "Ritzville"
STEVEN_SESSION = (f"cd /tmp ; steven --scripted {STEVEN_FIXTURE}/replies.json "
                  f"< {STEVEN_FIXTURE}/input.txt")
STEVEN_DONE = "WEATHER_SESSION_DONE"
# A card is `tool [failed ]NAME DETAIL`: the SDK's tool name, then the
# file, or a Bash call's description, else its command (steven lib/detail).
STEVEN_CARDS = (
    "tool Skill harland-app",
    "tool Bash Make the project",
    "tool Read weather/src/main.ritz",
    "tool Write weather/src/main.ritz",
    "tool failed Bash cd weather; rz build",
    "tool Edit weather/src/main.ritz",
    "tool Bash cd weather; rz build",
    f"tool Bash cd weather; rz run -- {STEVEN_PLACE} {STEVEN_SERVICE}",
)
STEVEN_RUN = f"/tmp/weather/build/debug/weather {STEVEN_PLACE} {STEVEN_SERVICE}"
STEVEN_WEATHER = f"{STEVEN_PLACE}: sunny +21C"
# How long the app, run again, may take to print.
STEVEN_RUN_TIMEOUT_S = 60.0
# The --vulkan-sweep scenario: the samples catalog from the terminal. The
# sweep prints `device NAME` once the device is open, `sample ID pass`,
# `sample ID skip REASON` (the device lacks what the sample needs) or
# `sample ID fail REASON` for each sample (a refused open is `sample sweep
# fail ...`), then `P samples passed, S skipped` or `F samples failed, P
# passed, S skipped`.
VULKAN_SWEEP = "vulkan-samples sweep"
VULKAN_DEVICE = "device Virtio-GPU Venus"
VULKAN_FIRST_SAMPLE = "sample hello_triangle pass"
VULKAN_TALLY_RE = re.compile(r"^\d+ samples (passed|failed)(, \d+ passed)?, \d+ skipped$")
VULKAN_FAILED_RE = re.compile(r"^sample \S+ fail ")
VULKAN_REFUSED = ("sample sweep fail", "no GPU capability", "Operation not permitted")
# How long the whole catalog may take on KVM.
VULKAN_SWEEP_TIMEOUT_S = 600.0
# The --vulkan-memprobe scenario: `vulkan-samples memprobe` from the
# terminal prints `VKMEM DEVICE NAME`, one `VKMEM TYPE ...` line per
# host-visible memory type, then `VKMEM PASS ...`, or a `VKMEM FAIL ...`
# line that ends it.
VKMEM_COMMAND = "vulkan-samples memprobe"
VKMEM_PREFIX = "VKMEM "
VKMEM_PASS = "VKMEM PASS"
VKMEM_FAIL = "VKMEM FAIL"
# How long the probe of every type may take on KVM.
VKMEM_TIMEOUT_S = 120.0
# The qcodes a typed command line needs beyond a-z and 0-9.
QCODES = {
    " ": "spc", "/": "slash", "-": "minus", ".": "dot",
    ";": "semicolon", "=": "equal", "$": "shift-4", "?": "shift-slash",
    "_": "shift-minus", "(": "shift-9", ")": "shift-0", "*": "shift-8",
    ":": "shift-semicolon", ">": "shift-dot", "&": "shift-7", "<": "shift-comma",
    "|": "shift-backslash", "'": "apostrophe",
}
# The interactive session: a line whose output only a remote shell that ran
# it can show (the typed text is `$((6*7))`, never 42, and a remote pty
# echoes it as typed), resent until it shows because keys typed before the
# shell starts are flushed when ssh takes the terminal raw. With a remote
# pty, `tty` names it; where the sshd may not give one (harness.py's PTY no)
# the shell reads a pipe and says `not a tty`. Lines end in LF (Ctrl-J), the
# newline both a pty and a pipe end a line on.
SSH_SHELL_PROBE = "echo SHELL$((6*7)) $(tty)"
SSH_SHELL_MARK = "SHELL42"
SSH_SHELL_PTY_MARK = "SHELL42 /dev/pts/"
SSH_SHELL_RESEND_S = 5.0
LINE_FEED = "ctrl-j"


def typed_line(text: str) -> str:
    """`text` as a key list for parse_keys, Enter included."""
    keys: list[str] = []
    for ch in text:
        if "a" <= ch <= "z" or "0" <= ch <= "9":
            keys.append(ch)
        elif "A" <= ch <= "Z":
            keys.append(f"shift-{ch.lower()}")
        elif ch in QCODES:
            keys.append(QCODES[ch])
        else:
            raise ValueError(f"no qcode for {ch!r} in a typed line")
    keys.append("ret")
    return " ".join(keys)


def typed_lf_line(text: str) -> str:
    """`text` as a key list ending in LF (Ctrl-J) instead of Enter's CR."""
    return typed_line(text).removesuffix("ret") + LINE_FEED


# `exit` in the last pane closes it and leaves the empty desktop up for
# SESSION_KEPT_S; Alt+Shift+Q then logs out, and the login comes back in the
# same process.
LAST_EXIT = typed_line("exit")
# `--long-line`: a command typed on the bottom row, where the numbered lines
# left the prompt, that reaches LONG_INTO_ROW cells into its third row:
# rzsh wraps it as the terminal does, so the rows from the prompt down show
# every letter. Then Home, past `echo `, and an X inserted in the first
# row: the editor must move back across the rows and redraw all three in
# place, and echo's output shows the X and every letter. Each letter is a
# key, so the command is no longer than that.
LONG_ROWS = 3
LONG_INTO_ROW = 10
LONG_INSERT = "X"
LONG_EDIT = "home " + " ".join(["right"] * len("echo ")) + " shift-x"
LONG_RUN = "ret"


def long_letters(cols: int, prompt_cells: int) -> str:
    """The letters `echo` takes so that a prompt `prompt_cells` wide and the
    command reach LONG_INTO_ROW cells into row LONG_ROWS of `cols`."""
    count = (LONG_ROWS - 1) * cols + LONG_INTO_ROW - prompt_cells - len("echo ")
    return "".join(chr(ord("a") + i % 26) for i in range(max(count, 1)))


def long_keys(letters: str) -> str:
    """The keys that type `echo letters`, Enter left out."""
    return typed_line("echo " + letters).removesuffix(" ret")
SESSION_KEPT_S = 2.0
ALT_SHIFT_Q = "alt-shift-q"

# The home-persistence scenario (--home-persist write|read): a
# reboot of the same /home disk must see back what an earlier boot wrote
# there. The write boot's redirect closes the fd on completion, which the
# kernel's save-on-close (fs/kfs.ritz kfs_save_later) commits to the
# storage device before the shell's next prompt, so the read boot only
# needs to see the prompt return.
HOME_PERSIST_FILE = "/home/harland/.persist-test"
HOME_PERSIST_TOKEN = "prism-home-persists"
# Typed without Enter (removesuffix("ret")), so prompt_base is captured once
# the command is on the prompt line and the line is no longer bare, the same
# two-step send the sleep/ping scenarios use.
# Written by its name alone and read back by its path: a pane's shell starts
# in the home.
HOME_PERSIST_NAME = HOME_PERSIST_FILE.rsplit("/", 1)[1]
HOME_WRITE_KEYS = typed_line(f"echo {HOME_PERSIST_TOKEN} > {HOME_PERSIST_NAME}").removesuffix("ret")
HOME_WRITE_TEXT = f"echo {HOME_PERSIST_TOKEN} > {HOME_PERSIST_NAME}"
HOME_READ_KEYS = typed_line(f"cat {HOME_PERSIST_FILE}").removesuffix("ret")
HOME_READ_TEXT = f"cat {HOME_PERSIST_FILE}"

# The /home save checks (--home-persist write, after the token). A close of
# a written /home file saves what changed (at most once per debounce
# window), so a save must neither take long nor stop the rest of the system
# while it runs. `seq` fills /tmp
# with 1,050,895 bytes (just over 1 MiB, no disk involved), and copying it
# into /home must save it: /sys/storage counts one more save, of an image
# at least that big, which took at most HOME_SAVE_BUDGET_S on the kernel's
# clock. (The copy itself takes seconds on a loaded TCG host, so the
# shell's round trip can't time the save; it is printed beside the same
# copy into /tmp.) Then keys are typed and timed twice: once with nothing
# saving, and once just after a small file is copied into /home in the
# background, which saves it. Each key of the second
# run must show within the key budget of the first run's slowest (the
# screendumps' own cost): the shell, the session and the kernel keep
# running while the disk works.
HOME_SAVE_BUDGET_S = 1.0
HOME_BIG_BYTES = 1050895
HOME_SAVE_STATS = "cat /sys/storage/saves /sys/storage/last_save_ns /sys/storage/last_save_bytes"
HOME_BIG_FILL = "seq 1 166000 > /tmp/big"
HOME_BIG_TMP = "cp /tmp/big /tmp/big2"
HOME_BIG_SAVE = "cp /tmp/big /home/harland/big"
HOME_SMALL_FILL = "echo stall-probe > /tmp/small"
HOME_SMALL_SAVE = "cp /tmp/small /home/harland/small &"
HOME_STALL_KEYS = "true"


def uses_kvm(qemu_argv: list[str]) -> bool:
    """Whether a QEMU command line runs on KVM rather than TCG."""
    for i, arg in enumerate(qemu_argv):
        if arg == "-enable-kvm":
            return True
        if arg in ("-accel", "-machine", "-M") and i + 1 < len(qemu_argv):
            opts = qemu_argv[i + 1].split(",")
            if opts[0] == "kvm" or any(o.startswith("accel=kvm") for o in opts):
                return True
    return False


def key_budget_ms(qemu_argv: list[str], override: float | None) -> float:
    """The key-to-frame budget for this machine: `override`, else by accelerator."""
    if override is not None:
        return override
    return KEY_BUDGET_KVM_MS if uses_kvm(qemu_argv) else KEY_BUDGET_TCG_MS


def key_tokens(keys: str) -> list[str]:
    """The keys of a send-key sequence that type into the field: all but Enter."""
    return [k for k in keys.split() if k != "ret"]


def rect_rgb(width: int, rgb: bytes, rect: tuple[int, int, int, int]) -> bytes:
    """The RGB bytes of `rect` (x, y, w, h) in a frame `width` wide, row after row."""
    x, y, w, h = rect
    return b"".join(rgb[(row * width + x) * 3:(row * width + x + w) * 3]
                    for row in range(y, y + h))


def keylag_verdict(tag: str, lags_ms: list[float], budget_ms: float,
                   held_ms: list[float] | None = None) -> tuple[bool, str]:
    """Whether every key but the slowest is within `budget_ms`, and the line
    saying so: the `KEYLAG <tag>` marker when it is, the failure (without
    `FAIL: `) when not. One key may miss, as one host scheduling spike does
    on a loaded TCG host; a guest whose key path is slow misses on more.
    With a single key there is none to spare, and that key is judged.
    `held_ms` is, for each key, how long the host held QEMU or the harness
    off its CPUs while the key was on its way (HostWait): that much of its
    lag is not the guest's, and is taken off before it is judged."""
    held = held_ms if held_ms is not None else [0.0] * len(lags_ms)
    own = [lag - h for lag, h in zip(lags_ms, held)]
    ranked = sorted(own, reverse=True)
    judged = ranked[1] if len(ranked) > 1 else ranked[0]
    shown = ", ".join(f"{ms:.0f}" for ms in lags_ms)
    if held_ms is not None:
        shown += f" ms; the host held QEMU {', '.join(f'{ms:.0f}' for ms in held)}"
        shown += " ms of them"
    else:
        shown += " ms"
    if judged > budget_ms:
        over = sum(1 for ms in own if ms > budget_ms)
        return False, (f"{tag}: key-to-frame {judged:.0f} ms on {over} of "
                       f"{len(lags_ms)} keys over the {budget_ms:.0f} ms budget "
                       f"(keys: {shown})")
    return True, (f"KEYLAG {tag}: key-to-frame {judged:.0f} ms on all but the "
                  f"slowest key (max {ranked[0]:.0f} ms), budget {budget_ms:.0f} ms "
                  f"(keys: {shown})")


def held_codepoints(src_text: str) -> list[int]:
    """The codepoint of each glyph a size holds, in table order: mono.ritz's
    GLYPH_RANGES, then U+FFFD."""
    ranges = re.findall(
        r"GlyphRange \{ first: (0x[0-9A-Fa-f]+), last: (0x[0-9A-Fa-f]+) \}", src_text
    )
    if not ranges:
        raise ValueError("mono.ritz: no GlyphRange entries")
    codes = [cp for lo, hi in ranges for cp in range(int(lo, 16), int(hi, 16) + 1)]
    return codes + [0xFFFD]


def mono_face_dump(px: int) -> str:
    """angelo's `mono-face` output for the face at `px` pixels: the cell on
    the first line, then each glyph's packed coverage in hex. The tool is
    built first, so the decoder reads the face prism paints."""
    built = subprocess.run([str(ROOT / "rz"), "build", "angelo"], cwd=ROOT,
                           capture_output=True, text=True)
    if built.returncode != 0:
        raise RuntimeError(f"rz build angelo failed:\n{built.stdout}{built.stderr}")
    run = subprocess.run([str(MONO_FACE_BIN), str(MONO_TTF), str(px)],
                         capture_output=True, text=True)
    if run.returncode != 0:
        raise RuntimeError(f"mono-face {px} failed: {run.stderr}")
    return run.stdout


# How much of the way from a cell's paper to its darkest pixel is ink. No
# ratio of two of a face's 16 levels is within 1/60 of it, so paper that
# varies a little (glass over the wallpaper) never moves a pixel across it,
# as it does at a half.
INK_FROM = 29 / 60


def load_face(dump: str, codes: list[int]) -> tuple[int, int, dict[int, str]]:
    """(cell width, cell height, glyph point mask -> character) of the face
    `mono-face` printed as `dump`.

    Each glyph's line is its packed coverage, 16 levels, two pixels per byte
    high nibble first, from the byte its first pixel is in. A pixel is ink
    when it is past INK_FROM of the glyph's own darkest level, the threshold
    `cell_glyph` puts between a cell's paper and its darkest pixel, so a
    glyph with no fully inked pixel reads back as itself.
    """
    lines = dump.split()
    width, height = int(lines[0]), int(lines[1])
    glyph_lines = lines[2:]
    if len(glyph_lines) != len(codes):
        raise ValueError(f"mono-face: {len(glyph_lines)} glyphs, mono.ritz names {len(codes)}")
    cell = width * height
    glyphs: dict[int, str] = {}
    for i, line in enumerate(glyph_lines):
        packed = bytes.fromhex(line)
        levels = [level for b in packed for level in (b >> 4, b & 0x0F)]
        first = (i * cell) % 2
        glyph = levels[first : first + cell]
        darkest = max(glyph)
        mask = 0
        for p, level in enumerate(glyph):
            if level > darkest * INK_FROM:
                mask |= 1 << p
        glyphs.setdefault(mask, chr(codes[i]))
    return width, height, glyphs


def load_faces(
    src: Path = FONT_SRC,
) -> tuple[int, dict[str, tuple[int, int, dict[int, str]]]]:
    """(width the large face starts above, the face at each size prism picks).

    The sizes, the switch and the glyph ranges are read from mono.ritz and the
    faces rasterized by angelo itself, so the decoder cannot drift from the
    painter.
    """
    text = src.read_text()
    large_at = int(re.search(r"pub const LARGE_AT: i64 = (\d+)", text).group(1))
    codes = held_codepoints(text)
    faces = {}
    for size in ("SMALL", "LARGE"):
        px = int(re.search(rf"pub const {size}_PX: i64 = (\d+)", text).group(1))
        faces[size] = load_face(mono_face_dump(px), codes)
    return large_at, faces


def _rgb(hex6: str) -> tuple[int, int, int]:
    v = int(hex6, 16)
    return (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF


def colour_const(name: str, text: str, *more: Path) -> tuple[int, int, int]:
    """`pub const <name>: u32` as RGB, whether it is written `0x00RRGGBB` or
    names another colour constant in `text` or one of the `more` sources
    (tile.ritz's TILE_BG is ritzlib.term_palette's TERM_BACKGROUND)."""
    sources = [text, *(path.read_text() for path in more)]
    for _ in range(8):
        for src in sources:
            m = re.search(rf"pub const {name}: u32 = (0x00([0-9A-Fa-f]{{6}})|[A-Z_][A-Z0-9_]*)\b", src)
            if m is not None:
                break
        else:
            raise ValueError(f"no `pub const {name}: u32` in the colour sources")
        if m.group(2) is not None:
            return _rgb(m.group(2))
        name = m.group(1)
    raise ValueError(f"colour constant {name} names itself in a cycle")


def load_tile(
    src: Path = TILE_SRC,
) -> tuple[int, int, int, tuple[int, int, int], tuple[int, int, int]]:
    """The terminal tile's geometry and colours: (MARGIN, PAD, GAP, fill, rim)."""
    text = src.read_text()
    margin = int(re.search(r"pub const MARGIN: i64 = (\d+)", text).group(1))
    pad = int(re.search(r"pub const PAD: i64 = (\d+)", text).group(1))
    gap = int(re.search(r"pub const GAP: i64 = (\d+)", text).group(1))
    tile_bg = colour_const("TILE_BG", text, PALETTE_SRC)
    border = colour_const("TILE_BORDER", text, PALETTE_SRC)
    return margin, pad, gap, tile_bg, border


MARGIN, PAD, GAP, TILE_BG, TILE_BORDER = load_tile()


def load_osd(src: Path = OSD_SRC) -> tuple[int, tuple[int, int, int], tuple[int, int, int]]:
    """The layout overlay's inset (border plus padding) and its border and
    panel colours, from wm/layout_osd.ritz."""
    text = src.read_text()
    border = int(re.search(r"const BORDER: i64 = (\d+)", text).group(1))
    pad = int(re.search(r"const PAD: i64 = (\d+)", text).group(1))
    return border + pad, colour_const("OSD_BORDER", text), colour_const("OSD_PANEL", text)


OSD_INSET, OSD_BORDER, OSD_PANEL = load_osd()
# The pixels one arrow moves a border in resize mode: the theme's medium
# space (wm/tiling.ritz step_px).
RESIZE_STEP = int(float(re.search(
    r"space: SpaceScale \{[^}]*\bm: ([\d.]+)", THEME_SRC.read_text()).group(1)))
# The word each pane of the M9 tree echoes, in tile order [top, lower
# left, lower right], before and after the top pane trades places with the
# lower left.
M9_WORDS = ("one", "two", "ten")
M9_MOVED_WORDS = ("two", "one", "ten")
# The selection and swap steps: phase -> (the tile its chord focused, its
# marker, the next chord, the words the tiles show, the next phase).
M9_SELECTS = {
    "m9-prev": (1, M9_SELECT_PREV, ALT_BRACKET_RIGHT, M9_WORDS, "m9-next"),
    "m9-next": (2, M9_SELECT_NEXT, ALT_BRACKET_RIGHT, M9_WORDS, "m9-wrap"),
    "m9-wrap": (0, M9_SELECT_WRAP, ALT_DOWN, M9_WORDS, "m9-arrow-down"),
    "m9-arrow-down": (1, M9_ARROW_DOWN, ALT_RIGHT, M9_WORDS, "m9-arrow-right"),
    "m9-arrow-right": (2, M9_ARROW_RIGHT, ALT_UP, M9_WORDS, "m9-arrow-up"),
    "m9-arrow-up": (0, M9_ARROW_UP, ALT_SHIFT_DOWN, M9_WORDS, "m9-swap-down"),
    "m9-swap-down": (1, M9_SWAP_DOWN, ALT_SHIFT_UP, M9_MOVED_WORDS, "m9-swap-up"),
    "m9-swap-up": (0, M9_SWAP_UP, ALT_SHIFT_BRACKET_RIGHT, M9_WORDS, "m9-move"),
}
# The resize steps, the lower-left tile focused throughout: phase -> (how
# far the rows' and the columns' borders have moved, the gaps the selected
# border lights, its marker, the next key, the next phase).
M9_ROW_BORDER = frozenset({("above", 1), ("above", 2)})
M9_COLUMN_BORDER = frozenset({("left", 2)})
M9_RESIZES = {
    "m9-resize-top": (0, 0, M9_ROW_BORDER, M9_RESIZE_TOP, RESIZE_UP, "m9-resize-up"),
    "m9-resize-up": (-RESIZE_STEP, 0, M9_ROW_BORDER, M9_RESIZE_UP, ALT_V, "m9-resize-side"),
    "m9-resize-side": (-RESIZE_STEP, 0, M9_COLUMN_BORDER, M9_RESIZE_SIDE, RESIZE_RIGHT,
                       "m9-resize-right"),
    "m9-resize-right": (-RESIZE_STEP, RESIZE_STEP, M9_COLUMN_BORDER, M9_RESIZE_RIGHT, RESIZE_DONE,
                        "m9-resize-done"),
    "m9-resize-done": (-RESIZE_STEP, RESIZE_STEP, frozenset(), M9_RESIZE_DONE, ALT_SPACE, "m9-columns"),
}
# The cursor block's colour (ritzlib/term_palette.ritz TERM_CURSOR, which
# session/desk.ritz paints the cursor cell with).
CURSOR = colour_const("TERM_CURSOR", PALETTE_SRC.read_text())
CLOCK_PANEL = colour_const("CLOCK_PANEL", CLOCK_SRC.read_text())


def clock_width(clock_src: str, cell_w: int) -> int:
    """The clock's panel width in a face `cell_w` wide: CLOCK_CELLS cells and
    CLOCK_PAD each side, as session/clock.ritz clock_rect sizes it."""
    cells = int(re.search(r"const CLOCK_CELLS: i64 = (\d+)", clock_src).group(1))
    pad = int(re.search(r"const CLOCK_PAD: i64 = (\d+)", clock_src).group(1))
    return cells * cell_w + 2 * pad


def clock_max_w(faces: dict[str, tuple[int, int, dict[int, str]]]) -> int:
    """The widest the clock's panel gets: in the larger of load_faces' faces."""
    return clock_width(CLOCK_SRC.read_text(), faces["LARGE"][0])


def load_dots(src: Path = TILE_SRC) -> tuple[int, int, tuple[int, int, int]]:
    """The desktop indicator: (DOT, DOT_STEP, the colour of an occupied dot)."""
    text = src.read_text()
    dot = int(re.search(r"pub const DOT: i64 = (\d+)", text).group(1))
    step = int(re.search(r"pub const DOT_STEP: i64 = (\d+)", text).group(1))
    occupied = colour_const("DOT_OCCUPIED", text, PALETTE_SRC)
    return dot, step, occupied


DOT, DOT_STEP, DOT_OCCUPIED = load_dots()


def load_launcher(src: Path = THEME_SRC) -> tuple[int, int, int]:
    """The launcher's field colour, Iris's Sunken surface, as RGB."""
    n = int(re.search(r"sunken: Color\.hex\(0x([0-9A-Fa-f]{6})\)", src.read_text()).group(1), 16)
    return (n >> 16) & 0xFF, (n >> 8) & 0xFF, n & 0xFF


LAUNCHER_FIELD = load_launcher()


def launcher_shown(width: int, height: int, rgb: bytes) -> bool:
    """Whether the launcher is up: its text field's Sunken fill, an opaque
    colour the wallpaper and the terminals do not use, down the left of the
    card's middle, where Iris lays the field out (a column of the screen's
    middle, between its eighth and its half)."""
    x = width // 2 - 200
    return any(pixel(rgb, width, x, y) == LAUNCHER_FIELD
               for y in range(height // 8, height // 2, 2))


def tile_origin(width: int, height: int) -> tuple[int, int]:
    """Where the tile's text grid starts, as the painter computes it."""
    margin = min(MARGIN, min(width, height) // 4)
    return margin + PAD, margin + PAD


def grid_size(width: int, height: int, cw: int, ch: int) -> tuple[int, int]:
    """The terminal's columns and rows: the tile's inner rect over a cell."""
    margin = min(MARGIN, min(width, height) // 4)
    inner_w = max(width - 2 * margin - 2 * PAD, 0)
    inner_h = max(height - 2 * margin - 2 * PAD, 0)
    return max(inner_w // cw, 1), max(inner_h // ch, 1)


def luma(rgb: bytes, width: int, x: int, y: int) -> int:
    r, g, b = pixel(rgb, width, x, y)
    return (299 * r + 587 * g + 114 * b) // 1000


BLACK = (0, 0, 0)


def pixel(rgb: bytes, width: int, x: int, y: int) -> tuple[int, int, int]:
    i = (y * width + x) * 3
    return rgb[i], rgb[i + 1], rgb[i + 2]


def wad_lumps(path: Path) -> dict[str, bytes]:
    """Each lump of the wad at `path` by name, the last of a name winning."""
    data = Path(path).read_bytes()
    count, diroff = struct.unpack_from("<ii", data, 4)
    lumps = {}
    for i in range(count):
        pos, size = struct.unpack_from("<ii", data, diroff + 16 * i)
        name = data[diroff + 16 * i + 8:diroff + 16 * i + 16].split(b"\0")[0].decode("latin1")
        lumps[name] = data[pos:pos + size]
    return lumps


def patch_texels(blob: bytes) -> dict[tuple[int, int], int]:
    """A column-format patch's opaque texels: (x, y) to palette index."""
    width = struct.unpack_from("<h", blob, 0)[0]
    texels = {}
    for col in range(width):
        at = struct.unpack_from("<i", blob, 8 + 4 * col)[0]
        while blob[at] != 255:
            top, length = blob[at], blob[at + 1]
            for k in range(length):
                texels[(col, top + k)] = blob[at + 3 + k]
            at += length + 4
    return texels


def doom_bar_shown(width: int, height: int, rgb: bytes) -> bool:
    """True when the screen shows DOOM's view over STBAR: most of
    DOOM_BAR_PROBES match the wad's picture through its palette."""
    scale = min(width // DOOM_VIEW_W, height // DOOM_VIEW_H)
    if scale < 1:
        return False
    left = (width - DOOM_VIEW_W * scale) // 2
    top = (height - DOOM_VIEW_H * scale) // 2
    lumps = wad_lumps(DOOM_WAD)
    texels = patch_texels(lumps["STBAR"])
    palette = lumps["PLAYPAL"]
    matched = 0
    for x, y in DOOM_BAR_PROBES:
        want = palette[texels[(x, y)] * 3:texels[(x, y)] * 3 + 3]
        got = pixel(rgb, width, left + x * scale + scale // 2,
                    top + (DOOM_BAR_TOP + y) * scale + scale // 2)
        if all(abs(g - w) <= DOOM_BAR_TOLERANCE for g, w in zip(got, want)):
            matched += 1
    return matched >= DOOM_BAR_MATCH * len(DOOM_BAR_PROBES)


def pane_rect(layout: str, index: int, width: int, height: int) -> tuple[int, int, int, int]:
    """The outer rect of pane `index`, as session/tile.ritz computes it."""
    margin = min(MARGIN, min(width, height) // 4)
    x0, y0 = margin, margin
    area_w = max(width - 2 * margin, 1)
    area_h = max(height - 2 * margin, 1)
    if layout == "single":
        return x0, y0, area_w, area_h
    if layout == "columns":
        usable = max(area_w - GAP, 1)
        # The first pane takes an odd pixel, as split_rect gives it.
        first = (usable + 1) // 2
        second = usable - first
        if index <= 0:
            return x0, y0, first, area_h
        return x0 + first + GAP, y0, second, area_h
    usable = max(area_h - GAP, 1)
    first = (usable + 1) // 2
    second = usable - first
    if index <= 0:
        return x0, y0, area_w, first
    return x0, y0 + first + GAP, area_w, second


def tiled_rects(axis: str, count: int, width: int, height: int) -> list[tuple[int, int, int, int]]:
    """The rects of `count` panes in equal columns or rows of the tile area,
    as wm/tiling.ritz lays them out through wm/layout.ritz's Tree."""
    margin = min(MARGIN, min(width, height) // 4)
    area = (margin, margin, max(width - 2 * margin, 1), max(height - 2 * margin, 1))
    return split_rects(axis, count, area)


def split_rects(
    axis: str, count: int, area: tuple[int, int, int, int],
) -> list[tuple[int, int, int, int]]:
    """The rects of `count` equal children of one split over `area`, as
    wm/layout.ritz's child_rects divides it."""
    return weighted_rects(axis, [1.0] * count, area)


def weighted_rects(
    axis: str, weights: list[float], area: tuple[int, int, int, int],
) -> list[tuple[int, int, int, int]]:
    """The rects of one split's children over `area`, each taking its
    weight's share of the length left after the gaps (wm/arena.ritz's `Fr`)."""
    x0, y0, area_w, area_h = area
    count = len(weights)
    columns = axis == "columns"
    length = area_w if columns else area_h
    gaps = count - 1
    gap = 0 if gaps == 0 else min(GAP, max(length - count, 0) // gaps)
    avail = max(length - gaps * gap, count)
    total = sum(weights)
    rects = []
    used = 0
    share = 0.0
    for i, weight in enumerate(weights):
        share += weight
        end = int(avail * share / total + 0.5)
        start = used + gap * i
        size = end - used
        if columns:
            rects.append((x0 + start, y0, size, area_h))
        else:
            rects.append((x0, y0 + start, area_w, size))
        used = end
    return rects


def bento_rects(width: int, height: int) -> list[tuple[int, int, int, int]]:
    """`bento` over three panes, as wm/layout.ritz builds it: the master
    beside the other two stacked, at two thirds of the width."""
    master, right = weighted_rects(
        "columns", [BENTO_MASTER_WEIGHT, 1.0], tiled_rects("columns", 1, width, height)[0])
    return [master] + split_rects("rows", 2, right)


def full_rects(width: int, height: int) -> list[tuple[int, int, int, int]]:
    """`full`: the focused pane alone over the whole tile area."""
    return tiled_rects("columns", 1, width, height)


def split_right_rects(width: int, height: int) -> list[tuple[int, int, int, int]]:
    """The `tiled` tree two Alt+Enters make from one pane: the first split
    gives two columns, the second splits the selected right column again,
    [A | [B | C]], as wm/splits.ritz edits it."""
    left, right = tiled_rects("columns", 2, width, height)
    return [left] + split_rects("columns", 2, right)


def nudged(
    weights: tuple[float, float], lengths: tuple[int, int], by: int,
) -> tuple[float, float]:
    """Two neighbours' weights after their border moves `by` pixels, as
    wm/resize.ritz nudge hands length from one child to the other: the
    first grows to its length plus `by`, the pair keeps its total weight."""
    shares = weights[0] + weights[1]
    grown = shares * (lengths[0] + by) / (lengths[0] + lengths[1])
    return grown, shares - grown


def shaped_rects(
    width: int, height: int, row_by: int = 0, column_by: int = 0,
) -> list[tuple[int, int, int, int]]:
    """The M9 gate's `tiled` tree, one pane over two columns, [T / [L | R]],
    after the border between the rows moved `row_by` pixels and then the
    border between the columns `column_by` (down and right are positive)."""
    area = tiled_rects("columns", 1, width, height)[0]
    top, bottom = split_rects("rows", 2, area)
    rows = nudged((1.0, 1.0), (top[3], bottom[3]), row_by) if row_by else (1.0, 1.0)
    top, bottom = weighted_rects("rows", list(rows), area)
    left, right = split_rects("columns", 2, bottom)
    columns = nudged((1.0, 1.0), (left[2], right[2]), column_by) if column_by else (1.0, 1.0)
    left, right = weighted_rects("columns", list(columns), bottom)
    return [top, left, right]


def tree_problem(
    width: int, height: int, rgb: bytes,
    rects: list[tuple[int, int, int, int]], focused: int,
    lit: set[tuple[str, int]] = frozenset(),
) -> str | None:
    """Why the frame is not exactly these tiles of a nested tree, or None.
    Each tile's top rim is drawn, the focused one in the accent, within a
    pixel of where it is predicted (the session's weights are f32); the
    wallpaper shows in the gap above and to the left of each tile that has
    a neighbour there, except a gap in `lit`, ("above" | "left", index),
    which must show the resize mode's accent instead."""
    ax, ay = tiled_rects("columns", 1, width, height)[0][:2]
    for i, (x, y, w, h) in enumerate(rects):
        want = ACCENT if i == focused else TILE_BORDER
        rims = [pixel(rgb, width, x + w // 2, y + d) for d in (-1, 0, 1)]
        if want not in rims:
            return f"tile {i} at {x},{y} {w}x{h} has rims {rims}, not {want}"
        gaps = []
        if y > ay:
            gaps.append(("above", (x + w // 2, y - GAP // 2)))
        if x > ax:
            gaps.append(("left", (x - GAP // 2, y + h // 2)))
        for side, at in gaps:
            got = pixel(rgb, width, *at)
            if (side, i) in lit:
                if got != ACCENT:
                    return f"the gap {side} tile {i} at {at} is {got}, not the selected border's accent"
            elif got in (TILE_BG, TILE_BORDER, ACCENT):
                return f"no gap {side} tile {i} at {at}"
    return None


def panes_show(
    width: int, height: int, rgb: bytes,
    faces: dict[str, tuple[int, int, dict[int, str]]], large_at: int,
    rects: list[tuple[int, int, int, int]], words: tuple[str, ...],
) -> bool:
    """Whether each tile shows its word as a line of its own."""
    return all(
        has_line(decode_pane_rect(width, height, rgb, pane_face(faces, large_at, r), r), word)
        for r, word in zip(rects, words))


def osd_rect(
    name: str, face: tuple[int, int, dict[int, str]], width: int, height: int,
) -> tuple[int, int, int, int]:
    """Where wm/layout_osd.ritz puts the panel naming a layout: centred,
    the name's cells plus the border and padding on every side."""
    cell_w, cell_h, _ = face
    w = len(name) * cell_w + 2 * OSD_INSET
    h = cell_h + 2 * OSD_INSET
    return (width - w) // 2, (height - h) // 2, w, h


def osd_name(
    width: int, height: int, rgb: bytes, face: tuple[int, int, dict[int, str]],
) -> str | None:
    """The layout the overlay names on this frame, or None while it is down."""
    for name in PRESET_NAMES:
        x, y, w, h = osd_rect(name, face, width, height)
        if pixel(rgb, width, x, y) != OSD_BORDER or pixel(rgb, width, x + w - 1, y + h - 1) != OSD_BORDER \
                or pixel(rgb, width, x + 1, y + 1) != OSD_PANEL:
            continue
        text = decode(width, height, rgb, face, origin=(x + OSD_INSET, y + OSD_INSET),
                      cols=len(name), rows=1)
        if text and text[0] == name:
            return name
    return None


def catch_osd(
    qmp: fbcon_screen.Qmp, path: Path, face: tuple[int, int, dict[int, str]],
    serial_log: Path | None, timeout_s: float,
) -> str | None:
    """The first layout name the overlay shows within `timeout_s`, read off
    screendumps taken back to back: the overlay is up for OSD_MS only,
    shorter than one turn of the watch loop."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        frame = screendump(qmp, path)
        if frame is None and guest_screendump(qmp, serial_log, path):
            frame = fbcon_screen.read_ppm(path.read_bytes())
        if frame is not None:
            name = osd_name(*frame, face)
            if name is not None:
                return name
    return None


def tiles_problem(
    width: int, height: int, rgb: bytes, axis: str,
    rects: list[tuple[int, int, int, int]], focused: int,
) -> str | None:
    """Why the frame is not exactly these tiles, or None: each tile's top rim
    is drawn (the focused one in the accent) and the wallpaper shows in the
    gap after each tile but the last."""
    for i, (x, y, w, h) in enumerate(rects):
        rim = pixel(rgb, width, x + w // 2, y)
        want = ACCENT if i == focused else TILE_BORDER
        if rim != want:
            return f"tile {i} at {x},{y} {w}x{h} has rim {rim}, not {want}"
        if i + 1 < len(rects):
            if axis == "columns":
                gx, gy = x + w + GAP // 2, y + h // 2
            else:
                gx, gy = x + w // 2, y + h + GAP // 2
            if pixel(rgb, width, gx, gy) in (TILE_BG, TILE_BORDER, ACCENT):
                return f"no gap after tile {i} at {gx},{gy}"
    return None


def describe_rects(rects: list[tuple[int, int, int, int]]) -> str:
    return " ".join(f"{x},{y},{w}x{h}" for x, y, w, h in rects)


def dot_row(width: int, height: int) -> tuple[int, int, int, int]:
    """The desktop indicator's row of dots, (x0, y0, x1, y1) exclusive, as
    session/tile.ritz desktop_dot places them."""
    x0, y0 = dot_centre(1, width, height)
    x1, y1 = dot_centre(DESKTOP_COUNT, width, height)
    return x0 - DOT // 2, y0 - DOT // 2, x1 + DOT // 2, y1 + DOT // 2


def dot_centre(desktop: int, width: int, height: int) -> tuple[int, int]:
    """The centre of the desktop indicator's dot for `desktop`, 1..10, as
    session/tile.ritz desktop_dot places it."""
    margin = min(MARGIN, min(width, height) // 4)
    row = DESKTOP_COUNT * DOT_STEP - (DOT_STEP - DOT)
    x = (width - row) // 2 + (desktop - 1) * DOT_STEP
    y = max((margin - DOT) // 2, 0)
    return x + DOT // 2, y + DOT // 2


def shown_desktop(width: int, height: int, rgb: bytes) -> int | None:
    """The desktop, 1..10, whose dot is the accent; None unless exactly one is."""
    lit = [d for d in range(1, DESKTOP_COUNT + 1)
           if pixel(rgb, width, *dot_centre(d, width, height)) == ACCENT]
    return lit[0] if len(lit) == 1 else None


def changed_box(width: int, before: bytes, after: bytes) -> tuple[int, int, int, int] | None:
    """The smallest box, (x0, y0, x1, y1) exclusive, holding every pixel that
    differs between two frames of the same size; None when none does."""
    stride = width * 3
    rows = [y for y in range(len(after) // stride)
            if before[y * stride:(y + 1) * stride] != after[y * stride:(y + 1) * stride]]
    if not rows:
        return None
    x0, x1 = width, 0
    for y in rows:
        a = before[y * stride:(y + 1) * stride]
        b = after[y * stride:(y + 1) * stride]
        diff = [x for x in range(width) if a[x * 3:x * 3 + 3] != b[x * 3:x * 3 + 3]]
        x0, x1 = min(x0, diff[0]), max(x1, diff[-1] + 1)
    return x0, rows[0], x1, rows[-1] + 1


def arrow_sized(box: tuple[int, int, int, int]) -> bool:
    """Whether a changed box fits inside the pointer's one arrow."""
    x0, y0, x1, y1 = box
    return x1 - x0 <= CURSOR_W and y1 - y0 <= CURSOR_H


def tablet_to(qmp: fbcon_screen.Qmp, at: tuple[int, int]) -> None:
    """Move the virtio tablet to `at`, in QEMU's 0..32767 scale."""
    qmp.call("input-send-event", events=[
        {"type": "abs", "data": {"axis": "x", "value": at[0]}},
        {"type": "abs", "data": {"axis": "y", "value": at[1]}},
    ])


def flick_targets(rects: list[tuple[int, int, int, int]], moves: int) -> list[tuple[int, int]]:
    """The pixel each move of a flick goes to: the centres of the first and
    last of `rects` in turn, starting on the first, so an even count of
    moves ends on the last."""
    def centre(r: tuple[int, int, int, int]) -> tuple[int, int]:
        return r[0] + r[2] // 2, r[1] + r[3] // 2
    ends = (centre(rects[0]), centre(rects[-1]))
    return [ends[i % 2] for i in range(moves)]


def flick(qmp: fbcon_screen.Qmp, width: int, height: int,
          rects: list[tuple[int, int, int, int]]) -> list[float]:
    """Flick the pointer between the first and last of `rects` at FLICK_HZ
    for FLICK_S, each move on its own deadline so a slow QMP reply does not
    stretch the flick. The host's monotonic second each move was sent."""
    targets = flick_targets(rects, FLICK_HZ * FLICK_S)
    start = time.monotonic()
    sends: list[float] = []
    for i, (x, y) in enumerate(targets):
        wait = start + i / FLICK_HZ - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        sends.append(time.monotonic())
        pointer_to(qmp, width, height, x, y)
    return sends


class FlickDetail(NamedTuple):
    """What the session listed of a flick: when each motion was read, and
    each late placement as (when its wait began, how long it was), all in
    microseconds from the flick's first motion."""
    reads_us: list[int]
    late: list[tuple[int, int]]


def flick_parts(lines: list[str]) -> list[tuple[tuple[int, int, int, int, int, int], FlickDetail]]:
    """Every report the session made in `lines`, each with its lists. A
    guest that stalls longer than its flick's quiet, by its own work or
    because QEMU was held, reports one flick of the pointer in several
    parts."""
    parts = []
    reads: list[int] = []
    late: list[tuple[int, int]] = []
    for line in lines:
        if m := FLICK_READS.search(line):
            reads += [int(v) for v in m.group(1).split()]
        elif m := FLICK_LATE.search(line):
            late += [tuple(int(v) for v in item.split("+")) for item in m.group(1).split()]
        elif m := FLICK_REPORT.search(line):
            parts.append((tuple(int(g) for g in m.groups()), FlickDetail(reads, late)))
            reads, late = [], []
    return parts


def flick_done(parts: list[tuple[tuple[int, int, int, int, int, int], FlickDetail]],
               sent: int, waited: float) -> bool:
    """Whether the session has reported the flick of `sent` moves, `waited`
    seconds after its last: every move is in `parts`, or the wait is over
    and at least FLICK_MIN_MOVES are (a guest stalled for a second has no
    buffer left for the tablet's moves, and QEMU drops them)."""
    moves = sum(report[0] for report, _ in parts)
    return moves >= sent or (waited > FLICK_TIMEOUT_S and moves >= FLICK_MIN_MOVES)


def flick_whole(reports: list[tuple[int, int, int, int, int, int]]) -> tuple[int, int, int, int, int, int]:
    """The reports of one flick's parts as the one report of them all."""
    moves = sum(r[0] for r in reports)
    frames = sum(r[1] for r in reports)
    mean = sum(r[1] * r[2] for r in reports) // frames if frames else 0
    return moves, frames, mean, max(r[3] for r in reports), sum(r[4] for r in reports), reports[0][5]


def flick_origin(sends: list[float], reads_us: list[int]) -> float | None:
    """The host's monotonic second of the flick's first motion read, from
    when each move was sent and when the session read it: no read comes
    before its send, so the promptest read bounds it, to within that read's
    own delay. None with nothing to pair."""
    pairs = list(zip(sends, reads_us))
    return max(sent - read / 1e6 for sent, read in pairs) if pairs else None


class HostWait:
    """Samples of how long each of QEMU's threads has waited for the host, in
    nanoseconds, by host monotonic second: runnable with no CPU
    (/proc/PID/task/TID/schedstat), or asleep on a disk."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._at: list[float] = []
        self._waits: list[list[int]] = []

    def add(self, at: float, waits_ns: list[int]) -> None:
        with self._lock:
            self._at.append(at)
            self._waits.append(waits_ns)

    def held(self, t0: float, t1: float) -> float:
        """Seconds between host seconds `t0` and `t1` the host held QEMU off
        its CPUs, waiting for one or for a disk: in each interval between
        samples, the threads' waits summed, at most the interval, and linear
        inside it. One held vCPU stalls the others that wait on it, and the
        main loop holds QEMU's big lock, so any one thread waiting is the
        guest held."""
        with self._lock:
            at, waits = self._at, self._waits
            total = 0.0
            first = max(bisect.bisect_right(at, t0), 1)
            for k in range(first, len(at)):
                lo, hi = at[k - 1], at[k]
                if lo >= t1:
                    break
                span = hi - lo
                if span <= 0:
                    continue
                waited = sum(b - a for a, b in zip(waits[k - 1], waits[k])) / 1e9
                total += min(span, waited) * (min(hi, t1) - max(lo, t0)) / span
            return total


def qemu_threads(pid: int, proc: Path = Path("/proc")) -> list[Path]:
    """The task directories of every thread of each QEMU in the process tree
    under `pid` (QEMU itself, or a wrapper such as `timeout` that started
    it): a process is QEMU when one of its threads is a vCPU's."""
    children: dict[int, list[int]] = {}
    for stat in proc.glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
        except (OSError, IndexError):
            continue
        children.setdefault(int(fields[1]), []).append(int(stat.parent.name))
    found: list[Path] = []
    todo = [pid]
    while todo:
        p = todo.pop()
        todo += children.get(p, [])
        tasks = sorted((proc / str(p) / "task").glob("*"), key=lambda t: int(t.name))
        names = []
        for task in tasks:
            try:
                names.append((task / "comm").read_text().strip())
            except OSError:
                names.append("")
        if any(VCPU_THREAD.fullmatch(n) for n in names):
            found += tasks
    return sorted(found, key=lambda t: int(t.name))


def thread_waits(fds: list[int], last: list[int]) -> list[int]:
    """Each thread's run-queue wait in nanoseconds, the second field of the
    schedstat open at `fds`; a thread that has exited keeps its `last`."""
    waits = []
    for fd, before in zip(fds, last):
        try:
            waits.append(int(os.pread(fd, 128, 0).split()[1]))
        except (OSError, IndexError, ValueError):
            waits.append(before)
    return waits


def guest_holders(tasks: list[Path]) -> list[Path]:
    """Those of QEMU's threads whose sleep stops the guest: its vCPUs, and
    the main loop, which sleeps with QEMU's big lock. A worker asleep on the
    guest's own disk read holds nothing up."""
    holders = []
    for task in tasks:
        with contextlib.suppress(OSError):
            if task.name == task.parent.parent.name \
                    or VCPU_THREAD.fullmatch((task / "comm").read_text().strip()):
                holders.append(task)
    return holders


def asleep_on_disk(fds: list[int]) -> list[bool]:
    """Whether each thread is in uninterruptible sleep, by the state in the
    /proc stat open at `fds`; a thread that has exited is not."""
    asleep = []
    for fd in fds:
        try:
            asleep.append(os.pread(fd, 512, 0).rsplit(b")", 1)[1].split()[0] == b"D")
        except (OSError, IndexError):
            asleep.append(False)
    return asleep


class QemuSampler:
    """Samples the threads of the QEMU under `pid` (or `tasks`), and the task
    directories `also` names, into a HostWait every HOST_SAMPLE_S while it
    runs; one that found no QEMU samples only those."""

    def __init__(self, pid: int, also: list[Path] = (), tasks: list[Path] | None = None):
        self.wait = HostWait()
        self._fds = []
        self._state_fds = []
        found = qemu_threads(pid) if tasks is None else tasks
        for task in found + list(also):
            with contextlib.suppress(OSError):
                self._fds.append(os.open(task / "schedstat", os.O_RDONLY))
        for task in guest_holders(found):
            with contextlib.suppress(OSError):
                self._state_fds.append(os.open(task / "stat", os.O_RDONLY))
        # How many threads it samples, kept past close.
        self.threads = len(self._fds)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        waits = [0] * len(self._fds)
        slept = [0] * len(self._state_fds)
        last = time.monotonic()
        while self._fds and not self._stop.is_set():
            waits = thread_waits(self._fds, waits)
            asleep = asleep_on_disk(self._state_fds)
            now = time.monotonic()
            # A thread found asleep slept since the last sample.
            slept = [s + (round((now - last) * 1e9) if a else 0) for s, a in zip(slept, asleep)]
            last = now
            self.wait.add(now, waits + slept)
            self._stop.wait(HOST_SAMPLE_S)

    def close(self) -> None:
        self._stop.set()
        self._thread.join()
        for fd in self._fds + self._state_fds:
            os.close(fd)
        self._fds = []
        self._state_fds = []


def qemu_argv(qemu: list[str], qmp: str) -> list[str]:
    """The QEMU command line the harness runs: the caller's, with the QMP
    socket and, unless the caller named the machine, thread names, so
    QemuSampler knows QEMU by its vCPU threads (`CPU 0/KVM`, ...)."""
    named = [] if "-name" in qemu else ["-name", "prism,debug-threads=on"]
    return qemu + ["-qmp", f"unix:{qmp},server=on,wait=off"] + named


def flick_host_held(detail: FlickDetail, sends: list[float],
                    wait: HostWait) -> list[tuple[int, int]]:
    """Each late placement the session listed as (its lag, the part of it
    the host held QEMU off its CPUs), in microseconds: the
    placement's wait laid on the host's clock by flick_origin. Nothing is
    held when the moves cannot be paired with the reads."""
    origin = flick_origin(sends, detail.reads_us)
    held: list[tuple[int, int]] = []
    for since, lag in detail.late:
        if origin is None:
            held.append((lag, 0))
            continue
        start = origin + since / 1e6
        held.append((lag, min(lag, round(wait.held(start, start + lag / 1e6) * 1e6))))
    return held


def flick_parts_held(parts: list[tuple[tuple[int, int, int, int, int, int], FlickDetail]],
                     sends: list[float], wait: HostWait) -> list[list[tuple[int, int]]]:
    """flick_host_held of each of a flick's `parts`: a part's reads pair with
    the moves after those of the parts before it."""
    held = []
    first = 0
    for report, detail in parts:
        held.append(flick_host_held(detail, sends[first:], wait))
        first += report[0]
    return held


def flick_verdict(report: tuple[int, int, int, int, int, int],
                  late_held: list[tuple[int, int]] = ()) -> str | None:
    """Why the flick's report fails, or None when the arrow moved and at most
    FLICK_OVER_ALLOWED placements were over the session's budget by the
    session's own time. `late_held` is flick_host_held's: a placement the
    budget covers once the host's hold is taken off was the host's."""
    moves, frames, mean, slowest, over, budget = report
    if frames < 1:
        return f"the arrow never moved in {moves} moves"
    hosts = sum(1 for lag, held in late_held if lag - held <= budget)
    own = over - hosts
    if own > FLICK_OVER_ALLOWED:
        also = f"; {hosts} more were late only by the host's hold on QEMU" if hosts else ""
        return (f"{own} of {frames} arrow placements were over the {budget}us budget "
                f"by the session's own time, more than {FLICK_OVER_ALLOWED} "
                f"(slowest {slowest}us, mean {mean}us{also})")
    return None


def build_flicks_verdict(flicks: list[tuple[tuple[int, int, int, int, int, int],
                                            list[tuple[int, int]]]]) -> str | None:
    """Why the flicks made during a guest build fail, or None when at most
    BUILD_LATE_PERCENT of all their placements were late by the session's own
    time. Each part of a flick is its report and flick_host_held's list, as
    flick_verdict takes them."""
    placed = own = 0
    for (_, frames, _, _, over, budget), late_held in flicks:
        placed += frames
        own += over - sum(1 for lag, held in late_held if lag - held <= budget)
    if placed == 0:
        return "the arrow never moved in the flicks made during the build"
    if own * 100 > placed * BUILD_LATE_PERCENT:
        return (f"{own} of {placed} arrow placements were late by the session's own time "
                f"during the build, more than {BUILD_LATE_PERCENT}%")
    return None


def build_pace_unjudged(kvm: bool, held_s: float, span_s: float) -> str | None:
    """Why build_flicks_verdict would judge the machine and not the guest,
    or None when it judges the guest: `held_s` of the flicks' `span_s`
    seconds the host held QEMU off its CPUs."""
    if not kvm:
        return "TCG shares the build's host thread"
    return host_held_unjudged(held_s, span_s)


def host_held_unjudged(held_s: float, span_s: float) -> str | None:
    """Why a flick's lateness would measure the host and not the guest, or
    None: the host held QEMU off its CPUs for `held_s` of its `span_s`
    seconds."""
    if held_s * 100 > span_s * HOST_HELD_PERCENT:
        return (f"the host held QEMU off its CPUs for {held_s * 100 / span_s:.0f}% of the flicks, "
                f"more than {HOST_HELD_PERCENT}%")
    return None


def build_flicks_more(flicked: int, status: int | None) -> bool:
    """Whether to flick again after `flicked` flicks: `status` is the
    build's exit, None while it runs."""
    return status is None and flicked < BUILD_FLICKS


def build_flicks_short(flicked: int) -> str | None:
    """Why `flicked` flicks are too few to judge a build by, or None."""
    if flicked >= BUILD_FLICKS_LEAST:
        return None
    return (f"the build outlasted only {flicked} of the flicks, "
            f"fewer than {BUILD_FLICKS_LEAST}: it is too short to judge the arrow by")


def build_exit(lines: list[str]) -> int | None:
    """The status BUILD_COMMAND's build exited with, or None before it has."""
    for line in lines:
        if m := BUILD_EXIT.fullmatch(line.strip()):
            return int(m.group(1))
    return None


def flick_host_table(detail: FlickDetail, late_held: list[tuple[int, int]], budget: int) -> str:
    """flick-host.txt: each late placement the session listed, its lag, the
    host's hold inside it and what is left, the session's own, and whose
    lateness the verdict counts it as."""
    rows = ["since_us lag_us held_us own_us whose"]
    for (since, _), (lag, held) in zip(detail.late, late_held):
        whose = "host" if lag - held <= budget else "session"
        rows.append(f"{since} {lag} {held} {lag - held} {whose}")
    return "\n".join(rows) + "\n"


def flick_host_line(sampler: QemuSampler, sends: list[float],
                    late_held: list[tuple[int, int]], budget: int) -> str:
    """The FLICK HOST line: the host's load, how long it held QEMU off its
    CPUs over the flick, and how many late placements that explains."""
    load = Path("/proc/loadavg").read_text().split()[:3] if Path("/proc/loadavg").exists() else ["?"]
    if sampler.threads == 0 or not sends:
        return f"FLICK HOST load {' '.join(load)}, no QEMU thread to sample: no placement discounted"
    span = time.monotonic() - sends[0]
    held_ms = sampler.wait.held(sends[0], sends[0] + span) * 1000
    hosts = sum(1 for lag, held in late_held if lag - held <= budget)
    return (f"FLICK HOST load {' '.join(load)}, the host held QEMU ({sampler.threads} threads) "
            f"off its CPUs {held_ms:.0f} ms of {span:.1f} s; {hosts} of {len(late_held)} "
            f"late placements were inside the budget without it")


def desktop_is_empty(width: int, height: int, rgb: bytes) -> bool:
    """Whether no tile is drawn: the wallpaper shows at the tile area's centre
    and at its top-left rim."""
    margin = min(MARGIN, min(width, height) // 4)
    centre = pixel(rgb, width, width // 2, height // 2)
    corner = pixel(rgb, width, margin + 2 * PAD, margin)
    return all(c not in (TILE_BG, TILE_BORDER, ACCENT) for c in (centre, corner))


def clock_shown(width: int, height: int, rgb: bytes) -> bool:
    """Whether the clock's panel is at the right end of the top margin: its
    right pad, centred in the margin, as session/clock.ritz clock_rect puts
    it."""
    margin = min(MARGIN, min(width, height) // 4)
    return pixel(rgb, width, width - margin - 2, margin // 2) == CLOCK_PANEL


def without_clock(width: int, height: int, rgb: bytes, clock_w: int) -> bytes:
    """The frame with the clock's corner of the top margin, `clock_w` wide
    (clock_max_w), blacked out, so two frames a minute apart compare equal
    there."""
    margin = min(MARGIN, min(width, height) // 4)
    x0 = max(width - margin - clock_w, 0) * 3
    x1 = (width - margin) * 3
    out = bytearray(rgb)
    for y in range(min(margin, height)):
        row = y * width * 3
        out[row + x0:row + x1] = bytes(x1 - x0)
    return bytes(out)


def desktop_up(width: int, height: int, rgb: bytes) -> bool:
    """Whether the frame is desktop 1 with no tile on it and the clock up."""
    return shown_desktop(width, height, rgb) == 1 \
        and desktop_is_empty(width, height, rgb) and clock_shown(width, height, rgb)


def content_rect(rect: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """The pane inset by the tile's PAD, as session/tile.ritz does."""
    x, y, w, h = rect
    return x + PAD, y + PAD, max(w - 2 * PAD, 0), max(h - 2 * PAD, 0)


def screen_is_large_enough(width: int, height: int) -> bool:
    """Whether a screendump is the boot's large GOP mode, not firmware's
    default (AGAST #5459)."""
    return width >= MIN_WIDTH and height >= MIN_HEIGHT


class Art:
    """The art the image ships, and what the session draws from it on a
    screen of a given size."""

    def __init__(self, blend=prism_art.mix):
        """`blend` is how the bar is drawn over the art: the session's
        `mix`, or Iris's `over` for the split session's greeter."""
        self.blend = blend
        self.k = prism_art.load_consts()
        self.splash = prism_art.load_picture(prism_art.SPLASH_PNG)
        self.wallpaper = prism_art.load_picture(prism_art.WALLPAPER_PNG)

    def stage(self, width: int, height: int, face) -> prism_art.Stage:
        font_w, font_h, _ = face
        return prism_art.stage_layout(
            self.k, self.splash.width, self.splash.height, width, height, font_w, font_h)

    def art_shown(self, width: int, height: int, rgb: bytes, stage, skip) -> bool:
        """Every sampled pixel outside the `skip` rects is the splash art."""
        for y in range(0, height, ART_STEP):
            for x in range(0, width, ART_STEP):
                if any(prism_art.inside(r, x, y) for r in skip):
                    continue
                if pixel(rgb, width, x, y) != stage.cover.sample(self.splash, x, y):
                    return False
        return True

    def bar_problem(self, width: int, height: int, rgb: bytes, stage, full: bool) -> str | None:
        """Why the bar is not the translucent bar; None when every sampled
        pixel is the art tinted (filled) or veiled (track), never opaque."""
        k = self.k
        bx, by, bw, bh = stage.bar
        for y in range(by, by + bh):
            for x in range(bx, bx + bw, BAR_STEP):
                under = stage.cover.sample(self.splash, x, y)
                p = pixel(rgb, width, x, y)
                fill = self.blend(under, k.accent, k.bar_alpha)
                track = self.blend(under, k.track, k.track_alpha)
                if p == k.accent or p == (0, 0, 0):
                    return f"the bar is opaque at ({x}, {y})"
                if p != fill and (full or p != track):
                    return f"the bar at ({x}, {y}) is not the art seen through it"
        return None

    def splash_frame(self, width: int, height: int, rgb: bytes, face) -> bool:
        """The splash: the art everywhere but the bar, and the bar see-through."""
        if pixel(rgb, width, 0, 0) in (FBCON_BG, GREY):
            return False
        stage = self.stage(width, height, face)
        return (self.art_shown(width, height, rgb, stage, [stage.bar])
                and self.bar_problem(width, height, rgb, stage, False) is None)

    def bar_reached_total(self, width: int, height: int, rgb: bytes, face) -> bool:
        """The splash with its bar at the boot's total: both ends filled."""
        k = self.k
        stage = self.stage(width, height, face)
        bx, by, bw, _ = stage.bar
        left, right = bx, bx + bw - 1
        under_l = stage.cover.sample(self.splash, left, by)
        under_r = stage.cover.sample(self.splash, right, by)
        return (pixel(rgb, width, left, by) == self.blend(under_l, k.accent, k.bar_alpha)
                and pixel(rgb, width, right, by) == self.blend(under_r, k.accent, k.bar_alpha))

    def login_frame(self, width: int, height: int, rgb: bytes, face) -> bool:
        """The login surface: the art, the full bar, and one field."""
        stage = self.stage(width, height, face)
        return (self.art_shown(width, height, rgb, stage, [stage.bar, stage.field])
                and self.bar_problem(width, height, rgb, stage, True) is None
                and self.field_shown(width, rgb, stage))

    def phrase_frame(self, width: int, height: int, rgb: bytes, face) -> bool:
        """The login asking for a personal phrase: the field says so, and a
        panel explaining it covers the bar and some of the art."""
        return (self.field_shown(width, rgb, self.stage(width, height, face))
                and self.field_line(width, height, rgb, face) == self.k.phrase_prompt)

    def field_shown(self, width: int, rgb: bytes, stage) -> bool:
        """The login field's border and background are where `stage` has them."""
        fx, fy, _, _ = stage.field
        return (pixel(rgb, width, fx, fy) == self.k.field_border
                and pixel(rgb, width, fx + 2, fy + 2) == self.k.field_bg)

    def field_line(self, width: int, height: int, rgb: bytes, face) -> str:
        """The text in the login field, without the caret Iris draws in a
        focused field: before an empty field's prompt, after typed text."""
        stage = self.stage(width, height, face)
        lines = decode(width, height, rgb, face,
                       origin=stage.field_text(self.k.field_pad),
                       cols=self.k.field_cols, rows=1)
        return lines[0].removeprefix(FIELD_CARET).removesuffix(FIELD_CARET)

    def wallpaper_shown(self, width: int, height: int, rgb: bytes, clock_w: int) -> bool:
        """Around the terminal tile the screen is the wallpaper, but for the
        clock's corner, `clock_w` wide (clock_max_w)."""
        cover = prism_art.Cover.new(self.wallpaper.width, self.wallpaper.height, width, height)
        margin = min(MARGIN, min(width, height) // 4)
        dots_x0, dots_y0, dots_x1, dots_y1 = dot_row(width, height)
        clock_x0 = width - margin - clock_w
        seen = 0
        for y in range(0, height, ART_STEP // 2):
            for x in range(0, width, ART_STEP // 2):
                if margin <= x < width - margin and margin <= y < height - margin:
                    continue
                # The desktop indicator and the clock sit in the top margin
                # over the wallpaper.
                if dots_x0 <= x < dots_x1 and dots_y0 <= y < dots_y1:
                    continue
                if y < margin and clock_x0 <= x < width - margin:
                    continue
                seen += 1
                if pixel(rgb, width, x, y) != cover.sample(self.wallpaper, x, y):
                    return False
        return seen > 0


def decode(
    width: int,
    height: int,
    rgb: bytes,
    face: tuple[int, int, dict[int, str]],
    origin: tuple[int, int] | None = None,
    cols: int | None = None,
    rows: int | None = None,
    paper: bytes | None = None,
) -> list[str]:
    """Session text, one glyph pixel per screen pixel.

    A cell's own light and dark extremes set the threshold, so anti-aliased
    edges and reverse video both read cleanly. The grid starts at the
    terminal tile's inner origin unless `origin`, `cols` or `rows` name
    another surface, as the login form does.

    `paper` is the frame's background where it is not one colour (a
    translucent terminal over the wallpaper), RGB pixel for pixel: a cell
    whose every pixel is within PAPER_TOLERANCE of it is blank, whatever the
    wallpaper beneath does inside it. Ink outshines any edge the glass lets
    through, so the other cells read as they always do."""
    font_w, font_h, glyphs = face
    if cols is None or rows is None:
        grid_cols, grid_rows = grid_size(width, height, font_w, font_h)
        cols = grid_cols if cols is None else cols
        rows = grid_rows if rows is None else rows
    ox, oy = tile_origin(width, height) if origin is None else origin
    known = _cell_cache(glyphs) if paper is None else _paper_cache(glyphs)
    stride = width * 3
    span = font_w * 3

    def luma_at(x: int, y: int) -> int:
        if x < 0 or y < 0 or x >= width or y >= height:
            return 0
        return luma(rgb, width, x, y)

    lines = []
    for row in range(rows):
        chars = []
        y0 = oy + row * font_h
        for col in range(cols):
            x0 = ox + col * font_w
            if x0 < 0 or y0 < 0 or x0 + font_w > width or y0 + font_h > height:
                # Off the frame's edge: the slow path reads the missing
                # pixels as black.
                chars.append(cell_glyph(
                    [luma_at(x0 + gx, y0 + gy) for gy in range(font_h) for gx in range(font_w)],
                    font_w * font_h, glyphs))
                continue
            at = y0 * stride + x0 * 3
            cell = b"".join(rgb[at + gy * stride : at + gy * stride + span] for gy in range(font_h))
            under = None if paper is None else \
                b"".join(paper[at + gy * stride : at + gy * stride + span] for gy in range(font_h))
            key = cell if under is None else cell + under
            char = known.get(key)
            if char is None:
                if under is not None and on_paper(cell, under):
                    char = " "
                else:
                    samples = [(299 * cell[i] + 587 * cell[i + 1] + 114 * cell[i + 2]) // 1000
                               for i in range(0, len(cell), 3)]
                    char = cell_glyph(samples, font_w * font_h, glyphs)
                if len(known) < CELL_CACHE_MAX:
                    known[key] = char
            chars.append(char)
        lines.append("".join(chars).rstrip())
    return lines


# Each face's cells already read, keyed by the cell's RGB bytes: a glyph is a
# function of its cell's pixels alone, and most of a frame's cells (the blank
# background above all) repeat within a frame and from frame to frame. Without
# it a 1920x1080 frame takes a second of Python to read, every poll.
# The caret Iris draws in a focused text field (iris.ui.ui CARET).
FIELD_CARET = "|"
CELL_CACHE_MAX = 1 << 16
_CELL_CACHES: dict[int, tuple[dict[int, str], dict[bytes, str]]] = {}


def _cell_cache(glyphs: dict[int, str],
                caches: dict[int, tuple[dict[int, str], dict[bytes, str]]] | None = None,
                ) -> dict[bytes, str]:
    """The cell cache for the face whose glyph table is `glyphs`."""
    caches = _CELL_CACHES if caches is None else caches
    entry = caches.get(id(glyphs))
    if entry is None or entry[0] is not glyphs:
        entry = (glyphs, {})
        caches[id(glyphs)] = entry
    return entry[1]


# Cells read over a paper, keyed by the cell's bytes and the paper's under
# it: the same pixels are a glyph over one paper and background over another.
_PAPER_CACHES: dict[int, tuple[dict[int, str], dict[bytes, str]]] = {}


def _paper_cache(glyphs: dict[int, str]) -> dict[bytes, str]:
    return _cell_cache(glyphs, _PAPER_CACHES)


# How far, per channel, a pixel may be from the paper and still be paper:
# the compositor's rounding.
PAPER_TOLERANCE = 2


def on_paper(cell: bytes, under: bytes) -> bool:
    """Whether every byte of `cell` is within PAPER_TOLERANCE of the
    paper's `under` it."""
    return cell == under or all(abs(a - b) <= PAPER_TOLERANCE for a, b in zip(cell, under))


def cell_glyph(samples: list[int], area: int, glyphs: dict[int, str]) -> str:
    """The glyph of one cell from its pixels' luma, row-major.

    A cell's own light and dark extremes set the threshold, so anti-aliased
    edges and reverse video both read cleanly."""
    lo, hi = min(samples), max(samples)
    mask = 0
    if hi - lo > 6:
        step = (hi - lo) * INK_FROM
        lit = sum(s > lo + step for s in samples)
        # A reverse-video cell (a status line, the editor's mode bar)
        # fills the cell with the light colour and draws the glyph in
        # the dark one: its glyph is the dark pixels, not the light.
        reverse = lit * 2 > area
        for p, s in enumerate(samples):
            if (s < hi - step) if reverse else (s > lo + step):
                mask |= 1 << p
    return glyphs.get(mask, "?")


def decode_pane(
    width: int,
    height: int,
    rgb: bytes,
    face: tuple[int, int, dict[int, str]],
    layout: str,
    index: int,
) -> list[str]:
    """Session text in one pane of a split: the same grid over the pane's
    content rect instead of the whole-screen tile."""
    font_w, font_h, _glyphs = face
    x, y, inner_w, inner_h = content_rect(pane_rect(layout, index, width, height))
    cols = max(inner_w // font_w, 1)
    rows = max(inner_h // font_h, 1)
    return decode(width, height, rgb, face, origin=(x, y), cols=cols, rows=rows)


def caret_cells(
    width: int,
    height: int,
    rgb: bytes,
    face: tuple[int, int, dict[int, str]],
) -> list[tuple[int, int]]:
    """The grid cells the painter filled with the cursor block, in reading
    order. The cursor is the cell with its colours swapped; at a blank insert
    point that is a solid CURSOR fill, so every sampled pixel matches it."""
    font_w, font_h, _ = face
    cols, rows = grid_size(width, height, font_w, font_h)
    ox, oy = tile_origin(width, height)
    found: list[tuple[int, int]] = []
    for row in range(rows):
        for col in range(cols):
            x0, y0 = ox + col * font_w, oy + row * font_h
            if all(
                pixel(rgb, width, x0 + gx, y0 + gy) == CURSOR
                for gy in range(font_h)
                for gx in range(font_w)
            ):
                found.append((row, col))
    return found


def caret_problem(lines: list[str], cells: list[tuple[int, int]]) -> str | None:
    """Why the screen does not show exactly one caret at the live prompt.
    None when a single ink block sits one column past a bare prompt."""
    if len(cells) != 1:
        return f"{len(cells)} caret cells, expected 1"
    row, col = cells[0]
    width = prompt_width(lines[row]) if row < len(lines) else None
    if width is None:
        return f"the caret is on row {row}, not on a prompt"
    if col != width:
        return f"the caret is at column {col}, not {width}"
    return None


def decode_pane_rect(
    width: int,
    height: int,
    rgb: bytes,
    face: tuple[int, int, dict[int, str]],
    rect: tuple[int, int, int, int],
) -> list[str]:
    """One pane's text: the pane's own origin, cell size and grid, inset by
    PAD only (the canvas margin is outside the pane rect)."""
    font_w, font_h, _glyphs = face
    px, py, pw, ph = rect
    ox = px + PAD
    oy = py + PAD
    cols = max((pw - 2 * PAD) // font_w, 1)
    rows = max((ph - 2 * PAD) // font_h, 1)
    return decode(width, height, rgb, face, origin=(ox, oy), cols=cols, rows=rows)


def pane_face(
    faces: dict[str, tuple[int, int, dict[int, str]]], large_at: int,
    rect: tuple[int, int, int, int],
) -> tuple[int, int, dict[int, str]]:
    """The face the painter bakes for a pane of this width."""
    return faces["LARGE" if rect[2] > large_at else "SMALL"]


def two_panes(width: int, height: int, rgb: bytes) -> bool:
    """Whether the frame is split: the wallpaper, not a tile, shows in the
    gap between the two panes, at mid-height."""
    left = pane_rect("columns", 0, width, height)
    gap_x = left[0] + left[2] + GAP // 2
    return pixel(rgb, width, gap_x, height // 2) not in (TILE_BG, TILE_BORDER, ACCENT)


def pane_rim_is_accent(width: int, height: int, rgb: bytes, index: int) -> bool:
    """Whether the pane `index`'s top rim is the focused tile's accent."""
    px, py, pw, _ph = pane_rect("columns", index, width, height)
    return pixel(rgb, width, px + pw // 2, py) == ACCENT


def has_line(lines: list[str], want: str) -> bool:
    return any(line == want for line in lines)


# rzsh's prompt, matched at a line's start: the working directory (`~`,
# `~/sub`, an absolute path, or `?` when getcwd fails), then `> ` and what is
# typed. The decoder drops trailing blanks, so a bare prompt ends at `>`.
# `> ` alone is no prompt: command output holds it, and the directory before
# it changes with `cd`.
PROMPT_RE = re.compile(r"(?P<dir>\?|~(?:/[^\s>]*)?|/[^\s>]*)>(?: |$)")


def prompt_command(line: str) -> str | None:
    """What is typed after the prompt that starts `line` ("" at a bare
    prompt), or None when the line does not start with a prompt."""
    m = PROMPT_RE.match(line)
    return None if m is None else line[m.end():].rstrip()


def starts_with_prompt(line: str) -> bool:
    return prompt_command(line) is not None


def is_prompt(line: str) -> bool:
    """Whether `line` is a bare prompt, nothing typed after it."""
    return prompt_command(line) == ""


def prompt_width(line: str) -> int | None:
    """The column a key typed at the prompt starting `line` lands in, or
    None when the line does not start with a prompt."""
    m = PROMPT_RE.match(line)
    return None if m is None else len(m.group("dir")) + 2


def shows_command(lines: list[str], command: str) -> bool:
    """Whether a prompt line shows `command` typed after the prompt."""
    return any(prompt_command(line) == command for line in lines)


def ends_at_command(lines: list[str], command: str) -> bool:
    """Whether the last line with text is a prompt with `command` typed."""
    shown = [line for line in lines if line]
    return bool(shown) and prompt_command(shown[-1]) == command


def ends_at_bare_prompt(lines: list[str]) -> bool:
    return ends_at_command(lines, "")


def lx_build_command(port: int) -> str:
    """Clone into a fresh directory in the Alpine root linuxinit prepared."""
    return (f"linux sh -c 'git clone -q "
            f"https://10.0.2.2:{port}/repo.git /tmp/prism-build "
            "&& cd /tmp/prism-build && make check'")


def lx_build_done(lines: list[str]) -> bool:
    output = iter(line.strip() for line in lines)
    return all(step in output for step in (
        "ar rcs libcount.a count.o", "tcc -static -o count main.o libcount.a",
        "./count hello.txt > result.json", "python3 verify.py", "lx-count verified 12 1",
    ))


def terminal_ready(lines: list[str]) -> bool:
    return any(starts_with_prompt(line) for line in lines)


def echo_started(lines: list[str]) -> bool:
    """`echo` is on the prompt line before Enter: the shell on the pty
    echoes each key as it arrives."""
    return shows_command(lines, "echo")


def echo_done(lines: list[str]) -> bool:
    return has_line(lines, "hi") and terminal_ready(lines)


def cleared(lines: list[str]) -> bool:
    """The screen is blank but for one fresh prompt: `clear` ran."""
    shown = [line for line in lines if line]
    return len(shown) == 1 and starts_with_prompt(shown[0])


def output_shown(lines: list[str], head: str) -> bool:
    """A program printed a line that starts with `head` and ran to the end:
    the shell's prompt is back below it."""
    return any(line.startswith(head) for line in lines) and lines_end_at_prompt(lines)


def editor_ready(lines: list[str]) -> bool:
    """The editor's reverse-video status line is on the screen: its mode
    label NORMAL, read out of the cell fill."""
    return any("NORMAL" in line for line in lines)


def numbered_lines(lines: list[str]) -> list[int]:
    """The numbers of the `line N` rows on the screen."""
    found = []
    for line in lines:
        m = NUMBERED_LINE.fullmatch(line)
        if m is not None:
            found.append(int(m.group(1)))
    return found


def numbered_done(lines: list[str]) -> bool:
    return NUMBERED_COUNT in numbered_lines(lines) and lines_end_at_prompt(lines)


def typed_rows(lines: list[str]) -> list[str] | None:
    """The rows from the last prompt line to the last line with text."""
    shown = [line for line in lines if line]
    starts = [i for i, line in enumerate(shown) if starts_with_prompt(line)]
    return None if not starts else shown[starts[-1]:]


def long_line_shown(lines: list[str], letters: str) -> bool:
    """Whether the bottom rows show `echo letters` typed at a prompt, wrapped
    over LONG_ROWS rows or more, every row but the last full."""
    rows = typed_rows(lines)
    if rows is None or len(rows) < LONG_ROWS:
        return False
    if any(len(row) != len(rows[0]) for row in rows[:-1]):
        return False
    return prompt_command("".join(rows)) == "echo " + letters


def long_output_shown(lines: list[str], letters: str) -> bool:
    """Whether echo's `letters` fill the rows between the wrapped command
    and a fresh prompt."""
    shown = [line for line in lines if line]
    if not shown or not is_prompt(shown[-1]):
        return False
    starts = [i for i, line in enumerate(shown[:-1]) if starts_with_prompt(line)]
    if not starts:
        return False
    rows = shown[starts[-1]:-1]
    typed = ""
    while rows and prompt_command(typed) != "echo " + letters:
        typed += rows.pop(0)
    return prompt_command(typed) == "echo " + letters and "".join(rows) == letters


def lines_end_at_prompt(lines: list[str]) -> bool:
    shown = [line for line in lines if line]
    return bool(shown) and starts_with_prompt(shown[-1])


def bare_prompt_count(lines: list[str]) -> int:
    """The empty prompts on the screen: a finished command adds one."""
    return sum(1 for line in lines if is_prompt(line))


def ping_probed(lines: list[str]) -> bool:
    """ping has printed a probe: a reply or a lost probe, so it is running
    on the pty and not still being spawned."""
    return any(PING_PROBE in line for line in lines)


def sweep_verdict(seen: list[str]) -> tuple[bool, str] | None:
    """How `vulkan-samples sweep` went, judged on every line the screen
    showed while it ran: (False, the line) when the GPU was refused;
    (True, the tally) once it has opened the Venus device, passed
    hello_triangle and printed a tally with no failed sample, and no
    sample was seen failing; (False, why) for any other tally; None while
    it runs. A skipped sample, one the host's device cannot run, is not a
    failure."""
    for line in seen:
        if any(word in line for word in VULKAN_REFUSED):
            return (False, line)
    match = next((m for m in map(VULKAN_TALLY_RE.match, seen) if m), None)
    if match is None:
        return None
    tally = match.group(0)
    failed = next((line for line in seen if VULKAN_FAILED_RE.match(line)), None)
    if match.group(1) == "failed":
        return (False, f"{tally}: {failed}" if failed else tally)
    if failed is not None:
        return (False, f"{tally}, but {failed}")
    device = next((line for line in seen if line.startswith(VULKAN_DEVICE)), None)
    if device is None:
        return (False, f"{tally}, and no `{VULKAN_DEVICE}` line")
    if VULKAN_FIRST_SAMPLE not in seen:
        return (False, f"{tally}, and no `{VULKAN_FIRST_SAMPLE}` line")
    return (True, f"{device}: {tally}")


def memprobe_verdict(seen: list[str]) -> bool | None:
    """How `vulkan-samples memprobe` ended, judged on its `VKMEM` lines:
    True on `VKMEM PASS`, False on a `VKMEM FAIL` line, None while it
    runs."""
    for line in seen:
        if line.startswith(VKMEM_PASS):
            return True
        if line.startswith(VKMEM_FAIL):
            return False
    return None


def read_serial(path: str | Path) -> str:
    """The boot's serial log so far; empty before QEMU creates it."""
    try:
        return Path(path).read_text(errors="replace")
    except FileNotFoundError:
        return ""


def ping_verdict(lines: list[str], name: str, want: str) -> tuple[bool, str] | None:
    """How `ping -c 1 NAME` ended on screen: (True, the reply line) when the
    reply came from `want`, (False, the line) when ping reported a failure
    or replied from another address; None while neither is on screen."""
    for line in lines:
        m = PING_REPLY_RE.match(line)
        if m:
            return (m.group(1) == want, line)
        if line.startswith(f"ping: {name}:"):
            return (False, line)
    return None


def grab_verdict(lines: list[str]) -> tuple[bool, str] | None:
    """How `grab http://NAME/` ended on screen against a LAN with no HTTP:
    (True, its diagnostic) when grab got past the lookup, (False, the line)
    when the lookup failed; None while grab has printed nothing."""
    for line in lines:
        if line.startswith(GRAB_UNRESOLVED):
            return (False, line)
        if line.startswith("grab: "):
            return (True, line)
    return None


def steven_cards_problem(lines: list[str]) -> str | None:
    """Why the screen's steven transcript is not STEVEN_CARDS in order, or
    None when it is. A card is the whole line, so `tool Bash cd weather; rz build`
    is not satisfied by `tool failed Bash cd weather; rz build`."""
    at = 0
    for want in STEVEN_CARDS:
        while at < len(lines) and lines[at].strip() != want:
            at += 1
        if at == len(lines):
            return f"no `{want}` after the cards before it"
        at += 1
    return None


def scrolled_back(lines: list[str], lowest_live: int) -> int | None:
    """The earlier line the viewport shows once scrolled up: one below the
    lowest the live screen held, with the last line gone. None until then."""
    seen = numbered_lines(lines)
    if not seen or NUMBERED_COUNT in seen or min(seen) >= lowest_live:
        return None
    return min(seen)


# The six flat face colours gpu/cube.ritz gives the cube; anything else in
# the guest pane is the tile behind it.
FACE_COLORS = {
    (0xFF, 0x00, 0x00), (0x00, 0xFF, 0x00), (0xFF, 0xFF, 0x00),
    (0x00, 0x00, 0xFF), (0xFF, 0x00, 0xFF), (0x00, 0xFF, 0xFF),
}
# Scan every other pixel: enough to find a cube's bounding box cheaply.
CUBE_STEP = 2


def cube_bounds(
    rgb: bytes, width: int, rect: tuple[int, int, int, int]
) -> tuple[int, int, int, int, int] | None:
    """(left, top, right, bottom, pixels) of the cube's face colours inside
    `rect`, or None when none are there. Right and bottom are exclusive."""
    x0, y0, w, h = rect
    left, top, right, bottom = x0 + w, y0 + h, -1, -1
    found = 0
    for y in range(y0, y0 + h, CUBE_STEP):
        for x in range(x0, x0 + w, CUBE_STEP):
            if pixel(rgb, width, x, y) in FACE_COLORS:
                found += 1
                left = min(left, x)
                top = min(top, y)
                right = max(right, x)
                bottom = max(bottom, y)
    if found == 0:
        return None
    return left, top, right + 1, bottom + 1, found


def cube_signature(
    rgb: bytes, width: int, rect: tuple[int, int, int, int]
) -> int:
    """A hash of the cube's face pixels in `rect`: a turned cube hashes
    differently."""
    x0, y0, w, h = rect
    hsh = 2166136261
    for y in range(y0, y0 + h, CUBE_STEP):
        for x in range(x0, x0 + w, CUBE_STEP):
            p = pixel(rgb, width, x, y)
            if p in FACE_COLORS:
                hsh = (hsh * 16777619 + x * 7919 + y * 104729 + p[0] * 17 + p[1] * 1907 + p[2] * 27449) & 0xFFFFFFFF
    return hsh


def gpu_tile(
    rgb: bytes, width: int, rect: tuple[int, int, int, int]
) -> tuple[int, int, int]:
    """(clear pixels, colours, signature) of the GPU's square in `rect`:
    how many scanned pixels are Venus's clear colour, how many distinct
    colours lie inside the clear colour's bounding box besides it, and a
    hash of that box's pixels, which a turned cube changes."""
    x0, y0, w, h = rect
    left, top, right, bottom = x0 + w, y0 + h, -1, -1
    clear = 0
    for y in range(y0, y0 + h, CUBE_STEP):
        for x in range(x0, x0 + w, CUBE_STEP):
            if pixel(rgb, width, x, y) == VKGPU_CLEAR:
                clear += 1
                left, top = min(left, x), min(top, y)
                right, bottom = max(right, x), max(bottom, y)
    if clear == 0:
        return 0, 0, 0
    colours = set()
    hsh = 2166136261
    for y in range(top, bottom + 1, CUBE_STEP):
        for x in range(left, right + 1, CUBE_STEP):
            p = pixel(rgb, width, x, y)
            hsh = (hsh * 16777619 + p[0] * 17 + p[1] * 1907 + p[2] * 27449) & 0xFFFFFFFF
            if p != VKGPU_CLEAR:
                colours.add(p)
    return clear, len(colours), hsh


def tile_square(rect: tuple[int, int, int, int]) -> tuple[int, int, int]:
    """(left, top, side) of the square a guest tile's frame fills in
    content `rect`: its short side, centred (prism cube_surface
    square_paint)."""
    x, y, w, h = rect
    side = min(w, h)
    return x + (w - side) // 2, y + (h - side) // 2, side


def frame_stamps(
    rgb: bytes, width: int, rect: tuple[int, int, int, int]
) -> tuple[int, int] | None:
    """The frame numbers (mod 4) stamped in the GPU square's top-left and
    bottom-right pixels, or None when either corner is no stamp."""
    left, top, side = tile_square(rect)
    if side <= 0:
        return None
    stamps = []
    for x, y in ((left, top), (left + side - 1, top + side - 1)):
        r, g, b = pixel(rgb, width, x, y)
        if (r, g) != VKGPU_CLEAR[:2] or b not in VKGPU_STAMPS:
            return None
        stamps.append(b - VKGPU_CLEAR[2])
    return stamps[0], stamps[1]


def change_lines(rgb: bytes, width: int, rect: tuple[int, int, int, int]) -> tuple[int, int]:
    """(columns, rows) of `rect` at which some pixel differs from its left or
    upper neighbour. A frame of side n scaled up changes only on its n - 1
    block edges, so it shows at most n - 1 of each."""
    x, y, w, h = rect
    cols: set[int] = set()
    rows = 0
    above = None
    for row in range(y, y + h):
        at = (row * width + x) * 3
        line = rgb[at:at + w * 3]
        for i in range(3, len(line), 3):
            if line[i:i + 3] != line[i - 3:i]:
                cols.add(i)
        if above is not None and line != above:
            rows += 1
        above = line
    return len(cols), rows


def _behind_cube(p: tuple[int, int, int]) -> bool:
    """Whether `p` is Venus's clear colour or a corner's frame stamp."""
    return p[:2] == VKGPU_CLEAR[:2] and p[2] in VKGPU_STAMPS


def cube_box(
    rgb: bytes, width: int, rect: tuple[int, int, int, int]
) -> tuple[int, int, int, int] | None:
    """(x, y, w, h) bounding every pixel of `rect` that is neither the clear
    colour nor a stamp: the drawn cube. None when there is none."""
    x0, y0, w, h = rect
    left, top, right, bottom = x0 + w, y0 + h, -1, -1
    for y in range(y0, y0 + h):
        for x in range(x0, x0 + w):
            if not _behind_cube(pixel(rgb, width, x, y)):
                left, right = min(left, x), max(right, x)
                top, bottom = min(top, y), max(bottom, y)
    if right < 0:
        return None
    return left, top, right - left + 1, bottom - top + 1


def gpu_sharpness(
    rgb: bytes, width: int, rect: tuple[int, int, int, int]
) -> tuple[int, int, int, int] | None:
    """(columns, rows, box width, box height): the change_lines of the cube's
    box in `rect`, and the box's size. None when no cube is drawn."""
    box = cube_box(rgb, width, rect)
    if box is None:
        return None
    cols, rows = change_lines(rgb, width, box)
    return cols, rows, box[2], box[3]


def gpu_sharp(sharp: tuple[int, int, int, int]) -> bool:
    """Whether a gpu_sharpness reading is a frame drawn at the tile's own
    side: its colour changes at VKGPU_SHARP_SHARE of the cube's columns and
    rows. A frame scaled up by f changes at about 1/f of them."""
    cols, rows, w, h = sharp
    return cols >= VKGPU_SHARP_SHARE * (w - 1) and rows >= VKGPU_SHARP_SHARE * (h - 1)


def gpu_rates(
    lines: list[tuple[float, str]], since: float
) -> list[tuple[float, float, float, float]]:
    """(fps, worst gap ms, renderer ms, show ms) of each `prism: guest tile`
    line read after `since`."""
    rates = []
    for at, text in lines:
        m = VKGPU_RATE_LINE.search(text)
        if at >= since and m:
            rates.append(tuple(float(g) for g in m.groups()))
    return rates


def gpu_drawn(tile: tuple[int, int, int]) -> bool:
    """Whether a gpu_tile reading is the GPU's shaded cube: its clear colour
    and more colours than the session's flat faces."""
    clear, colours, _sig = tile
    return clear >= VKGPU_MIN_CLEAR and colours >= VKGPU_MIN_COLOURS


def cube_inside(bounds: tuple[int, int, int, int, int], rect: tuple[int, int, int, int]) -> bool:
    """Whether every cube pixel lies inside `rect`."""
    left, top, right, bottom, _n = bounds
    x0, y0, w, h = rect
    return left >= x0 and top >= y0 and right <= x0 + w and bottom <= y0 + h


def dash_table(lines: list[str]) -> tuple[str, list[str]] | None:
    """dash's heading and the process rows under it, or None until the
    heading and a process row are drawn."""
    at = next((i for i, line in enumerate(lines) if DASH_HEADING.match(line)), None)
    if at is None:
        return None
    rows = []
    for line in lines[at + 1:]:
        if not re.match(r"^ *\d+ ", line):
            break
        rows.append(line)
    if not rows:
        return None
    return lines[at], rows


def dash_cells(heading: str, row: str) -> tuple[dict[str, str] | None, str]:
    """One row's measured cells by heading, or (None, why) when the USER
    cell is not `system` or a job number, the STATE cell is not one state
    word, a measured cell is not right-aligned under
    its heading in its column's form, or COMMAND does not start, readable,
    at the heading's COMMAND column. The why is "" for a good row."""
    m = DASH_HEADING.match(heading)
    user_col = heading.index("USER")
    state_col = heading.index("STATE")
    user = row[user_col:state_col]
    if not DASH_USER.fullmatch(user.rstrip()) or row[user_col - 1:user_col] != " ":
        return None, f"USER is {user!r}, not system or a job number: {row!r}"
    command_col = m.end() - len("COMMAND")
    shown = [c for c in DASH_COLUMNS if m.group(c[0]) is not None]
    state_end = m.end(shown[0][0]) - shown[0][2] if shown else command_col
    state = row[state_col:state_end].rstrip()
    if state not in DASH_STATES:
        return None, f"STATE is {state!r}, not one state word: {row!r}"
    cells: dict[str, str] = {"USER": user.strip()}
    for group, name, width, form, says in shown:
        end = m.end(group)
        cell = row[end - width:end]
        # The space before the cell is its own: a cell too wide for its
        # column runs into it. The last one's space after is its own too.
        apart = row[end - width - 1:end - width] == " " and (
            group != shown[-1][0] or row[end:end + 1] == " ")
        if not apart or cell != cell.rstrip() or not form.fullmatch(cell.lstrip()):
            return None, f"the {name} cell {cell!r} is not {says}, right-aligned: {row!r}"
        if name == "CPU" and cell.strip() != "-" and int(cell.strip()[:-1]) > 100:
            return None, f"the {name} cell {cell!r} is over 100%: {row!r}"
        cells[name] = cell.strip()
    words = row[command_col:].split()
    if not words or row[command_col] == " ":
        return None, f"no command at column {command_col}: {row!r}"
    if words[0] in DASH_STATES:
        return None, f"a state word covers the command: {row!r}"
    cells["COMMAND"] = row[command_col:].strip()
    return cells, ""


def dash_table_verdict(lines: list[str]) -> tuple[bool, str] | None:
    """dash's process table as the screen shows it: None until the heading
    and a process row are drawn; (False, why) when a row is not one state
    word, its measured cells and its command at the heading's columns (see
    dash_cells); else (True, how many rows were read)."""
    table = dash_table(lines)
    if table is None:
        return None
    heading, rows = table
    for row in rows:
        cells, why = dash_cells(heading, row)
        if cells is None:
            return False, why
    m = DASH_HEADING.match(heading)
    measured = ", ".join(c[1] for c in DASH_COLUMNS if m.group(c[0]) is not None)
    command_col = m.end() - len("COMMAND")
    return True, (f"{len(rows)} processes, each command at column {command_col}"
                  + (f" after {measured}" if measured else ""))


def rperf_host_server(rperf: str) -> tuple[subprocess.Popen, int] | None:
    """`rperf -s -p 0` on the host, which the guest reaches as 10.0.2.2,
    and the port it took (projects/rperf/tools/indium_session.py). Its
    output after the first line goes nowhere: nothing reads it."""
    proc = subprocess.Popen([rperf, "-s", "-p", "0"], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    m = re.match(r"rperf: listening (\d+)", proc.stdout.readline())
    if m is None:
        proc.kill()
        proc.wait()
        return None
    return proc, int(m.group(1))


def dash_use_shown(column: str, cell: str) -> bool:
    """A measured cell that reads above zero: CPU over 0%, any calls a
    second, a pair with either side over 0.00."""
    if column == "CPU":
        return cell != "-" and int(cell[:-1]) > 0
    if column == "CALLS/s":
        return cell.split("/")[0] not in ("-", "0")
    return any(side == "<.01" or (side not in ("", "-") and float(side) > 0)
               for side in cell.split("/"))


def dash_stall_why(why: str, prompt_back_s: float | None) -> str:
    """`why`, a table that never changed after dash's first frame, with what
    typing `q` showed: the prompt back after `prompt_back_s`, or (None) not
    within DASH_STALL_PROBE_S."""
    stalled = f"{why}; the table never changed after dash's first frame, and q"
    if prompt_back_s is None:
        return (f"{stalled} did not bring the prompt back within {DASH_STALL_PROBE_S:.0f} s: "
                f"the guest or its terminal stopped (DASH STALL lines above)")
    return (f"{stalled} brought the prompt back in {prompt_back_s:.1f} s: dash ran and "
            f"read its keys but drew nothing after its first frame (DASH STALL lines above)")


def busy_started(lines: list[str]) -> bool:
    """Whether /test/spin has said it runs. Its line races the shell's next
    prompt, so it may follow the prompt on the prompt's line."""
    return any(DASH_BUSY_STARTED in line for line in lines)


def job_prompt_back(lines: list[str], typed: str) -> bool:
    """Whether the shell is back at an empty prompt after the last line that
    shows `typed`: the background job it started is running and the next
    line typed is read by the shell, not raced with the job's start."""
    at = max((i for i, line in enumerate(lines) if typed in line), default=None)
    return at is not None and any(is_prompt(line) for line in lines[at + 1:])


def dash_usage_row(lines: list[str], command: str, column: str) -> str | None:
    """The first row of dash's table whose command is `command` (its first
    word's last path part) and whose `column` cell shows use, or None while
    no row does (no table, a malformed one, or no such column)."""
    table = dash_table(lines)
    if table is None:
        return None
    heading, rows = table
    for row in rows:
        cells, _why = dash_cells(heading, row)
        if cells is None or column not in cells:
            continue
        if cells["COMMAND"].split()[0].rsplit("/", 1)[-1] != command:
            continue
        if dash_use_shown(column, cells[column]):
            return row
    return None


def doom_leftovers(lines: list[str]) -> list[str]:
    """The lines after the prompt line `doom` was typed on that are neither
    DOOM's own `doom:` output nor a bare prompt: a key DOOM did not take,
    echoed by the terminal."""
    shown = [line for line in lines if line]
    at = next((i for i, line in enumerate(shown) if prompt_command(line) == "doom"), None)
    if at is None:
        return shown
    return [line for line in shown[at + 1:] if not line.startswith("doom:") and not is_prompt(line)]


def doom_walk_want(walk_tics: int) -> float:
    """The map units `walk_tics` tics of held walk carry the player, once
    they have coasted to a stop."""
    return walk_tics * DOOM_WALK_UNITS_PER_TIC


def doom_walk_verdict(lines: list[str], walk_s: float) -> tuple[bool, str] | None:
    """Whether DOOM's quit line shows game time at 35 tics a second of the
    time it was played, and the player moved what its walk tics cover, each
    within DOOM_WALK_TOLERANCE, after at least half of `walk_s` seconds of
    held forward walked. A frame stalled past a second runs a second of tics
    and drops the rest (doom's lib/pace.ritz): the tics it dropped were due
    and are paced, and named. None without the line."""
    report = next((m for m in map(DOOM_REPORT.search, lines) if m), None)
    if report is None:
        return None
    ms, tics, dropped, walk_tics, dx, dy = (int(g) for g in report.groups())
    pace = ms * DOOM_TICRATE / 1000
    stalls = f" and {dropped} dropped in stalls" if dropped else ""
    paced = f"{tics} tics{stalls} in {ms} ms of play, want {pace:.0f}"
    if pace <= 0 or abs(tics + dropped - pace) > DOOM_WALK_TOLERANCE * pace:
        return (False, f"{paced}: game time does not follow the clock")
    held = walk_s * DOOM_TICRATE
    if walk_tics < held / 2:
        return (False, f"walked {walk_tics} tics of {held:.0f} held: the keys did not get "
                       f"through, or a stall dropped their tics ({paced})")
    moved = (dx * dx + dy * dy) ** 0.5
    want = doom_walk_want(walk_tics)
    walked = f"moved {moved:.0f} units in {walk_tics} walk tics, want {want:.0f}"
    if abs(moved - want) > DOOM_WALK_TOLERANCE * want:
        return (False, walked)
    return (True, f"{walked}; {paced}")


def key_edge(qmp: fbcon_screen.Qmp, key: str, down: bool) -> None:
    """Put `key` down or let it go, one edge, as a keyboard reports it."""
    event = {"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": key}}}
    reply = qmp.call("input-send-event", events=[event])
    if "error" in reply:
        raise ConnectionError(f"input-send-event {key} down={down}: {reply['error']}")


def hold_key(qmp: fbcon_screen.Qmp, key: str, seconds: float) -> float:
    """Hold `key` down for `seconds`, then let it go. The seconds it was
    held, from the down edge to the up edge."""
    key_edge(qmp, key, True)
    start = time.monotonic()
    time.sleep(seconds)
    key_edge(qmp, key, False)
    return time.monotonic() - start


def held_chord_edges(chord: str) -> list[tuple[str, bool]]:
    """The key edges of `chord` held while its key repeats: each key down, the
    last made again before any break, as a PS/2 keyboard repeats it, then
    every key up, the last first."""
    keys = chord.split("-")
    return ([(k, True) for k in keys] + [(keys[-1], True)]
            + [(k, False) for k in reversed(keys)])


def hold_chord(qmp: fbcon_screen.Qmp, chord: str) -> None:
    for key, down in held_chord_edges(chord):
        key_edge(qmp, key, down)


def panda_window(width: int, height: int) -> tuple[int, int, int, int]:
    """The panda window, (x, y, w, h): the centered third of the screen, as
    prism's session/panda_frame.ritz frame_window places it."""
    w, h = width // 3, height // 3
    return (width - w) // 2, (height - h) // 2, w, h


def region_percent(width: int, rect: tuple[int, int, int, int], same) -> float:
    """The percentage of `rect`'s PANDA_STEP grid where `same(x, y)` holds."""
    x0, y0, w, h = rect
    total = hits = 0
    for y in range(y0, y0 + h, PANDA_STEP):
        for x in range(x0, x0 + w, PANDA_STEP):
            total += 1
            if same(x, y):
                hits += 1
    return 100.0 * hits / total if total else 0.0


def panda_shown_percent(width: int, height: int, rgb: bytes) -> float:
    """How much of the panda window is the fake renderer's fill."""
    return region_percent(width, panda_window(width, height),
                          lambda x, y: pixel(rgb, width, x, y) == PANDA_RGB)


def panda_restored_percent(width: int, height: int, rgb: bytes, before: bytes) -> float:
    """How much of the panda window shows what the screen `before` showed."""
    return region_percent(width, panda_window(width, height),
                          lambda x, y: pixel(rgb, width, x, y) == pixel(before, width, x, y))


def decode_beside_panda(width: int, height: int, rgb: bytes,
                        face: tuple[int, int, dict[int, str]]) -> list[str]:
    """The terminal's text left of the panda window, every row: the window
    covers the middle columns, and its pixels are not text."""
    font_w = face[0]
    ox, _oy = tile_origin(width, height)
    cols = max((panda_window(width, height)[0] - ox) // font_w, 1)
    return decode(width, height, rgb, face, cols=cols)


def panda_rows_after_start(lines: list[str]) -> int | None:
    """The rows of text after panda's start line, or None before it shows."""
    start = next((i for i, line in enumerate(lines) if line.startswith(PANDA_START)), None)
    if start is None:
        return None
    return sum(1 for line in lines[start + 1:] if line)


def panda_prompt_back(lines: list[str]) -> bool:
    """Whether panda's closing line shows with a fresh prompt after it. The
    pointer's cross, left where the drag ended, may read as a stray cell
    below, so the prompt need not be the last row."""
    end = next((i for i, line in enumerate(lines) if PANDA_END.search(line)), None)
    return end is not None and any(is_prompt(line) for line in lines[end + 1:])


def tablet_event(axis: str, pixel_at: int, extent: int) -> dict:
    """One absolute axis event at pixel `pixel_at` of `extent` pixels."""
    value = round(pixel_at * TABLET_MAX / max(extent - 1, 1))
    return {"type": "abs", "data": {"axis": axis, "value": value}}


def pointer_to(qmp: fbcon_screen.Qmp, width: int, height: int, x: int, y: int,
               button: bool | None = None) -> None:
    """Move the tablet to (x, y), then press (True) or release (False) the
    left button, or leave it."""
    events = [tablet_event("x", x, width), tablet_event("y", y, height)]
    if button is not None:
        events.append({"type": "btn", "data": {"down": button, "button": "left"}})
    reply = qmp.call("input-send-event", events=events)
    if "error" in reply:
        raise ConnectionError(f"input-send-event pointer: {reply['error']}")


def row_gap_grip(width: int, height: int) -> tuple[int, int]:
    """Where the border drag grips the gap between desktop 1's first two
    rows: a quarter of the way across, in the middle of the gap."""
    x, y, w, h = tiled_rects("rows", 3, width, height)[0]
    return x + w // 4, y + h + GAP // 2


def dragged_rows(width: int, height: int, by: int) -> list[tuple[int, int, int, int]]:
    """Three rows after the border between the first two moved `by` pixels
    down: wm/resize.ritz's nudge gives the pair weights in proportion to
    their new heights, keeping their sum, and the layout divides as ever."""
    rows = tiled_rects("rows", 3, width, height)
    pair = rows[0][3] + rows[1][3]
    grown = 2.0 * (rows[0][3] + by) / pair
    area = tiled_rects("rows", 1, width, height)[0]
    return weighted_rects("rows", [grown, 2.0 - grown, 1.0], area)


def resize_arrow_at(rgb: bytes, width: int, x: int, y: int) -> bool:
    """Whether the up-down resize arrow's hotspot is at (x, y)."""
    return pixel(rgb, width, x, y) == CURSOR_FILL_RGB \
        and pixel(rgb, width, x, y - RESIZE_LONG // 2) == CURSOR_OUTLINE_RGB


def drag_border(qmp: fbcon_screen.Qmp, width: int, height: int,
                x: int, y_from: int, y_to: int) -> None:
    """Press the left button at (x, y_from), move to (x, y_to) in
    DRAG_STEPS moves, and release there."""
    pointer_to(qmp, width, height, x, y_from, True)
    for step in range(1, DRAG_STEPS + 1):
        time.sleep(DRAG_GAP_S)
        pointer_to(qmp, width, height, x, y_from + (y_to - y_from) * step // DRAG_STEPS)
    pointer_to(qmp, width, height, x, y_to, False)


def drag_across_panda(qmp: fbcon_screen.Qmp, width: int, height: int) -> int:
    """Drag left to right across the panda window's middle, left button
    held. The input events sent."""
    x0, y0, w, h = panda_window(width, height)
    y = y0 + h // 2
    left, right = x0 + w // 4, x0 + 3 * w // 4
    pointer_to(qmp, width, height, left, y)
    pointer_to(qmp, width, height, left, y, True)
    for step in range(1, PANDA_DRAG_STEPS + 1):
        time.sleep(PANDA_DRAG_GAP_S)
        pointer_to(qmp, width, height, left + (right - left) * step // PANDA_DRAG_STEPS, y)
    pointer_to(qmp, width, height, right, y, False)
    return PANDA_DRAG_STEPS + 3


def fake_render(shm, rgba: bytes) -> bool:
    """Answer one pending request in the shared window `shm` with a solid
    `rgba` frame, the order vkrender.c's daemon keeps: a published seq not
    yet acked, the size read, the pixels written, then ack stored only if
    the guest has not published another meanwhile. False when nothing was
    pending."""
    magic, version, seq, ack = struct.unpack_from("<IIII", shm, 0)
    if seq == 0 or seq == ack or magic != PANDA_MAGIC or version != PANDA_VERSION:
        return False
    w, h = struct.unpack_from("<II", shm, PANDA_OFF_SIZE)
    end = PANDA_PIXEL_OFF + w * h * 4
    if w == 0 or h == 0 or w > PANDA_MAX_EDGE or h > PANDA_MAX_EDGE or end > len(shm):
        return False
    shm[PANDA_PIXEL_OFF:end] = rgba * (w * h)
    if struct.unpack_from("<I", shm, PANDA_OFF_SEQ)[0] == seq:
        struct.pack_into("<I", shm, PANDA_OFF_ACK, seq)
    return True


class FakeRenderer(threading.Thread):
    """The host side of the panda window without Vulkan: polls the ivshmem
    file and fills every request with PANDA_RGB."""

    POLL_S = 0.002

    def __init__(self, path: str):
        super().__init__(daemon=True)
        self.path = path
        self.stopping = threading.Event()
        self.frames = 0

    def run(self) -> None:
        rgba = bytes(PANDA_RGB) + b"\xff"
        with open(self.path, "r+b") as f, mmap.mmap(f.fileno(), 0) as shm:
            while not self.stopping.is_set():
                if fake_render(shm, rgba):
                    self.frames += 1
                else:
                    time.sleep(self.POLL_S)


def frame_is_solid(width: int, height: int, rgb: bytes) -> bool:
    """True when every FRAME_STEP grid pixel is one colour: DOOM's first
    frame, up while it reads the wad and before its menu."""
    first = pixel(rgb, width, 0, 0)
    for y in range(0, height, FRAME_STEP):
        for x in range(0, width, FRAME_STEP):
            if pixel(rgb, width, x, y) != first:
                return False
    return True


def frame_signature(width: int, height: int, rgb: bytes) -> int:
    """A hash of the whole frame on a FRAME_STEP grid: a new picture
    hashes differently."""
    hsh = 2166136261
    for y in range(0, height, FRAME_STEP):
        for x in range(0, width, FRAME_STEP):
            p = pixel(rgb, width, x, y)
            hsh = ((hsh ^ (p[0] << 16 | p[1] << 8 | p[2])) * 16777619) & 0xFFFFFFFF
    return hsh


def sample_text(width: int, height: int, rgb: bytes) -> str:
    c = pixel(rgb, width, 0, 0)
    m = pixel(rgb, width, width // 2, height // 2)
    return f"{width}x{height} corner={c[0]:02X}{c[1]:02X}{c[2]:02X} mid={m[0]:02X}{m[1]:02X}{m[2]:02X}"


# The terminal's first text row sits inside the tile, at the top-left of
# the screen. When a client has the frame, that area is the client's
# background, not the session's text.
DEMO_TOP_W = 200
DEMO_TOP_H = 40
DEMO_TOP_GREY_PERCENT = 95


def top_is_the_client_background(width: int, height: int, rgb: bytes) -> bool:
    """Whether the frame's top-left, where the session's first text row is,
    is the demo's grey background: the session did not paint over it."""
    total = grey = 0
    for y in range(0, min(DEMO_TOP_H, height), 2):
        for x in range(0, min(DEMO_TOP_W, width), 2):
            total += 1
            if pixel(rgb, width, x, y) == GREY:
                grey += 1
    return total > 0 and grey * 100 >= total * DEMO_TOP_GREY_PERCENT


def save(shots: Path, name: str, shot: Path, text: str) -> None:
    dest = shots / f"{name}.ppm"
    dest.write_bytes(shot.read_bytes())
    (shots / f"{name}.txt").write_text(text + "\n")


class Timeline:
    """Where one boot's time goes: the seconds from QEMU's start spent in each
    phase, in the order they ran, and how many of them QEMU spent writing
    screendumps. `report` keeps the breakdown as timeline.txt beside the
    boot's frames and returns its one-line `TIMELINE` summary."""

    def __init__(self, start: float):
        self.start = start
        self.phases: list[tuple[str, float]] = []
        self.dumps = 0
        self.dump_s = 0.0

    def enter(self, phase: str) -> None:
        """Mark `phase` as running from now, unless it already is."""
        if not self.phases or self.phases[-1][0] != phase:
            self.phases.append((phase, time.monotonic()))

    @contextlib.contextmanager
    def dump(self):
        """Time one screendump."""
        began = time.monotonic()
        try:
            yield
        finally:
            self.dumps += 1
            self.dump_s += time.monotonic() - began

    def spans(self, end: float) -> list[tuple[str, float]]:
        """Each phase run and its seconds, in order."""
        ends = [began for _, began in self.phases[1:]] + [end]
        return [(name, stop - began) for (name, began), stop in zip(self.phases, ends)]

    def report(self, shots: Path) -> str:
        end = time.monotonic()
        spans = self.spans(end)
        (shots / "timeline.txt").write_text(
            "".join(f"{secs:8.2f}  {name}\n" for name, secs in spans))
        slowest = sorted(spans, key=lambda span: -span[1])[:TIMELINE_TOP]
        return (f"TIMELINE {end - self.start:.1f}s, slowest phases "
                + ", ".join(f"{name} {secs:.1f}s" for name, secs in slowest)
                + f"; {self.dumps} screendumps took {self.dump_s:.1f}s")


# How many of a boot's slowest phases its TIMELINE line names.
TIMELINE_TOP = 6

# A kernel log line's timestamp: seconds since the CPU's reset, so the first
# one is what the firmware and the loader took.
KERNEL_STAMP = re.compile(r"^\[\s*(\d+\.\d+)\]", re.MULTILINE)
KERNEL_UP = re.compile(r"^\[\s*(\d+\.\d+)\] Kernel initialized successfully", re.MULTILINE)


def boot_times(serial: str) -> tuple[float, float] | None:
    """(seconds to the kernel's first line, seconds the kernel then took to
    initialize) from a boot's serial log; None when it has neither."""
    first = KERNEL_STAMP.search(serial)
    up = KERNEL_UP.search(serial)
    if first is None or up is None:
        return None
    return float(first.group(1)), float(up.group(1)) - float(first.group(1))


def screendump(qmp: fbcon_screen.Qmp, path: Path) -> tuple[int, int, bytes] | None:
    """The screen as (width, height, RGB bytes), or None when QEMU gave none."""
    path.unlink(missing_ok=True)
    reply = qmp.call("screendump", filename=str(path))
    if "error" in reply or not path.exists():
        return None
    return fbcon_screen.read_ppm(path.read_bytes())


# QEMU's std VGA (the bochs display): its BAR 0 is the linear framebuffer
# the GOP mode scans out, 32-bpp XRGB.
STD_VGA_ID = (0x1234, 0x1111)
# How often the probe compares the framebuffer to a screendump before it
# settles for screendumps: a frame drawn between the two reads differs once.
PROBE_PROOFS = 3


def _pci_devices(devices: list[dict]):
    for dev in devices:
        yield dev
        yield from _pci_devices(dev.get("pci_bridge", {}).get("devices", []))


# The kernel's line naming the guest frame a virtio-gpu presents.
GUEST_FRAME = re.compile(r"Frame: 0x([0-9A-Fa-f]+), (\d+) bytes a row")
# And the size of the scanout that frame fills.
GUEST_SCANOUT = re.compile(r"Scanout 0: (\d+)x(\d+)")


def serial_file(qemu_argv: list[str]) -> Path | None:
    """The file a `-serial file:PATH` machine writes COM1 to, or None."""
    for flag, value in zip(qemu_argv, qemu_argv[1:]):
        if flag == "-serial" and value.startswith("file:"):
            return Path(value[len("file:"):])
    return None


# Where a file QEMU writes while it runs is kept until the boot ends. QEMU
# writes COM1's log and a screendump with its big lock held, so a write that
# waits for a busy disk stops every vCPU and the input devices with it. As
# harland's tools/live_dir.sh, which the shell boots use.
MEMORY_DIR = Path(os.environ.get("LIVE_RAM", "/dev/shm"))


def memory_dir() -> Path | None:
    """A new directory in memory, the caller's to remove; None, with a line
    that says so, on a host with no MEMORY_DIR to write."""
    try:
        return Path(tempfile.mkdtemp(prefix="rz-live.", dir=MEMORY_DIR))
    except OSError:
        print(f"live files on disk: cannot write {MEMORY_DIR}; a wait can be the host's disk")
        return None


class SerialTail:
    """COM1's log as the guest writes it, each whole line stamped with the
    host's monotonic second it was read. Removes the log first: QEMU writes
    a new one, and an old boot's lines must not fire anything. Until close,
    which puts it at `path`, the log is in memory (MEMORY_DIR) behind a
    link there."""

    POLL_S = 0.005

    def __init__(self, path: Path):
        self._path = path
        path.unlink(missing_ok=True)
        self._memory = memory_dir()
        if self._memory is not None:
            path.symlink_to(self._memory / path.name)
        self._lines: list[tuple[float, str]] = []
        # Reentrant, so an action fired under it may read the lines.
        self._lock = threading.RLock()
        self._grew = threading.Condition(self._lock)
        self._marker: str | None = None
        self._action: Callable[[], None] | None = None
        self._fired_at: float | None = None
        self._error: BaseException | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        f = None
        partial = b""
        while not self._stop.wait(self.POLL_S):
            if f is None:
                try:
                    f = self._path.open("rb")
                except FileNotFoundError:
                    continue
            chunk = f.read()
            if not chunk:
                continue
            now = time.monotonic()
            *whole, partial = (partial + chunk).split(b"\n")
            if whole:
                with self._grew:
                    for w in whole:
                        text = w.decode(errors="replace").rstrip("\r")
                        self._lines.append((now, text))
                        self._maybe_fire_on(text)
                    self._grew.notify_all()
        if f is not None:
            f.close()

    def fire_on(self, marker: str, action: Callable[[], None]) -> None:
        """Runs `action` once, on the reader, as soon as a line starting with
        `marker` is read and before any line after it is; at once if one
        already has been. A screendump loop that looked for the marker
        itself could miss a deadline the guest keeps from it."""
        with self._lock:
            self._marker, self._action = marker, action
            for _, text in self._lines:
                if self._maybe_fire_on(text):
                    break

    def fired(self) -> float | None:
        """The host's monotonic second the action ran, or None; raises what
        the action raised."""
        with self._lock:
            if self._error is not None:
                raise self._error
            return self._fired_at

    def _maybe_fire_on(self, text: str) -> bool:
        if self._action is None or self._marker is None or not text.startswith(self._marker):
            return False
        action, self._action = self._action, None
        try:
            action()
        except Exception as e:  # the reader must live on; fired() hands it over
            self._error = e
        self._fired_at = time.monotonic()
        return True

    def lines(self) -> list[tuple[float, str]]:
        with self._lock:
            return list(self._lines)

    def wait_for(self, marker: str, timeout: float) -> bool:
        """Whether a line starting with `marker` has been read, waiting up
        to `timeout` seconds for one."""
        until = time.monotonic() + timeout
        with self._grew:
            while not any(text.startswith(marker) for _, text in self._lines):
                left = until - time.monotonic()
                if left <= 0:
                    return False
                self._grew.wait(left)
            return True

    def close(self) -> None:
        self._stop.set()
        self._thread.join()
        if self._memory is not None:
            written = self._memory / self._path.name
            self._path.unlink(missing_ok=True)
            if written.exists():
                shutil.copyfile(written, self._path)
            shutil.rmtree(self._memory, ignore_errors=True)
            self._memory = None


def splash_burst(keys: str) -> list[dict]:
    """`keys` as one input-send-event: each pressed and released in order."""
    return [{"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": k}}}
            for k in keys.split() for down in (True, False)]


def send_splash_keys(qmp: fbcon_screen.Qmp) -> None:
    reply = qmp.call("input-send-event", events=splash_burst(SPLASH_KEYS))
    if "error" in reply:
        raise ConnectionError(f"input-send-event {SPLASH_KEYS}: {reply['error']}")


def splash_marker_action(
    qmp: fbcon_screen.Qmp, shot: Path, serial_log: Path | None
) -> Callable[[], None]:
    """What the reader does on SPLASH_MARKER: type the splash keys, then dump
    the screen to `shot`. With the boot already done the session keeps its
    splash up only its fade past the marker, which a loaded host's
    screendump loop can miss; this dump is taken while it is up. A GL
    display (the Venus machine) has no surface to dump, so the frame is
    read out of guest memory instead."""
    def action() -> None:
        send_splash_keys(qmp)
        reply = qmp.call("screendump", filename=str(shot))
        if "error" in reply and not guest_screendump(qmp, serial_log, shot):
            raise ConnectionError(f"screendump on `{SPLASH_MARKER}`: {reply['error']}")
    return action


def splash_missed(lines: list[tuple[float, str]]) -> str | None:
    """Why the splash can no longer be seen, once `lines` (SerialTail's
    transcript) has the login up: the login replaced it. None before."""
    art_at = next((at for at, text in lines if text.startswith(SPLASH_MARKER)), None)
    login_at = next((at for at, text in lines if text.startswith(LOGIN_MARKER)), None)
    if art_at is None or login_at is None:
        return None
    return (f"the splash was up {(login_at - art_at) * 1000:.0f} ms, from `{SPLASH_MARKER}` to "
            f"`{LOGIN_MARKER}` as the host read them, and no screendump showed it, "
            f"the one taken on `{SPLASH_MARKER}` included")


def splash_key_verdict(lines: list[tuple[float, str]], keys: str, final: bool) -> str | None:
    """Why the splash keys failed, or None. `lines` is SerialTail's
    transcript. Nothing else is typed before the login, so the first key
    events are the splash keys; each must reach the guest before
    `prism: login up`, the session's drain, so the drain drops it. One that
    lands after it is named with how late it was. `final` is the login
    checked: by then every one must have arrived."""
    names = {code: name for name, code in SPLASH_KEY_CODES.items()}
    want = 2 * len(keys.split())
    login_at = None
    before = 0
    late: list[tuple[float, int, int]] = []
    for at, text in lines:
        if login_at is None and text.startswith(LOGIN_MARKER):
            login_at = at
            continue
        m = KEY_EVENT.search(text)
        if m is None or before + len(late) == want:
            continue
        if login_at is None:
            before += 1
        else:
            late.append((at, int(m.group(1)), int(m.group(2))))
    if late:
        at, code, down = late[0]
        key = f"`{names[code]}`" if code in names else f"code {code}"
        return (f"splash key {key} ({'press' if down else 'release'}) reached the guest "
                f"{(at - login_at) * 1000:.0f} ms after `{LOGIN_MARKER}`, past its drain: "
                f"{len(late)} of {want} splash key events were late")
    if final and before < want:
        return (f"only {before} of {want} splash key events reached the guest "
                f"before `{LOGIN_MARKER}`")
    return None


def guest_frame(serial_log: str) -> tuple[int, int] | None:
    """(physical address, bytes a row) of the virtio-gpu's guest frame, as
    the kernel logged it; None when it logged none."""
    m = GUEST_FRAME.search(serial_log)
    return None if m is None else (int(m.group(1), 16), int(m.group(2)))


def guest_screen(serial_log: str) -> tuple[int, int, int, int] | None:
    """(physical address, bytes a row, width, height) of the frame a
    virtio-gpu kernel scans out, as it logged them; None before it has."""
    frame = guest_frame(serial_log)
    size = GUEST_SCANOUT.search(serial_log)
    if frame is None or size is None:
        return None
    return (frame[0], frame[1], int(size.group(1)), int(size.group(2)))


def xrgb_ppm(data: bytes, pitch: int, width: int, height: int) -> bytes:
    """A binary PPM of `height` rows of `width` XRGB pixels, `pitch` bytes
    apart in `data`."""
    row_bytes = width * 4
    xrgb = b"".join(data[y * pitch:y * pitch + row_bytes] for y in range(height))
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = xrgb[2::4], xrgb[1::4], xrgb[0::4]
    return b"P6\n%d %d\n255\n" % (width, height) + bytes(rgb)


def guest_screendump(qmp, serial_log: Path | None, path: Path) -> bool:
    """Write the screen to `path` as a PPM read out of guest memory: the
    virtio-gpu's guest frame, which a GL display (egl-headless, the Venus
    machine) shows as a texture and screendump cannot read (`no surface`).
    False when the kernel has not named the frame yet or QEMU gave nothing."""
    if serial_log is None or not serial_log.exists():
        return False
    screen = guest_screen(serial_log.read_text(errors="replace"))
    if screen is None:
        return False
    base, pitch, width, height = screen
    raw = path.with_suffix(".frame")
    raw.unlink(missing_ok=True)
    reply = qmp.call("pmemsave", val=base, size=pitch * height, filename=str(raw))
    if "error" in reply or not raw.exists():
        return False
    path.write_bytes(xrgb_ppm(raw.read_bytes(), pitch, width, height))
    return True


def vga_lfb_address(qmp) -> int | None:
    """The guest-physical address of the std VGA's framebuffer, from
    query-pci; None on a machine without one (a virtio-gpu display)."""
    reply = qmp.call("query-pci")
    for bus in reply.get("return", []):
        for dev in _pci_devices(bus.get("devices", [])):
            ident = dev.get("id", {})
            if (ident.get("vendor"), ident.get("device")) != STD_VGA_ID:
                continue
            for region in dev.get("regions", []):
                if region.get("bar") == 0 and region.get("type") == "memory":
                    return region["address"]
    return None


# The RAM search for a virtio-gpu's guest frame: how much is read at a time,
# and q35's split of guest RAM around the PCI hole (below 2.75 GiB it is all
# low; above, the low part ends at 2 GiB and the rest starts at 4 GiB).
LOCATE_CHUNK = 64 << 20
Q35_ALL_LOW_BELOW = 0xB0000000
Q35_LOW_END = 0x80000000
HIGH_RAM_START = 1 << 32
# The X bytes a session may leave in its BGRX pixels.
FRAME_PADS = (0x00, 0xFF)
# The fewest colours the searched row may have: a plainer one matches any
# run of RAM that colour (zeroed memory matches a black screen).
LOCATE_MIN_COLOURS = 8


def guest_ram(qmp) -> list[tuple[int, int]]:
    """The (address, size) runs of a q35 guest's RAM, low first; none when
    QEMU does not say how much there is."""
    reply = qmp.call("query-memory-size-summary")
    size = reply.get("return", {}).get("base-memory")
    if not size:
        return []
    low = size if size < Q35_ALL_LOW_BELOW else Q35_LOW_END
    return [(0, low)] + ([(HIGH_RAM_START, size - low)] if size > low else [])


def bgrx_row(width: int, rgb: bytes, y: int, pad: int) -> bytes:
    """Row `y` of a screendump's RGB pixels as a frame holds it: B, G, R, pad."""
    row = rgb[y * width * 3:(y + 1) * width * 3]
    out = bytearray([pad]) * (width * 4)
    out[0::4], out[1::4], out[2::4] = row[2::3], row[1::3], row[0::3]
    return bytes(out)


def locate_guest_frame(qmp, path: Path, chunk: int = LOCATE_CHUNK) -> tuple[int, int] | None:
    """(physical address, bytes a row) of the frame a virtio-gpu scans out,
    found in guest RAM by the screen's own pixels, for a machine with no
    COM1 to name it. The screendump's busiest row is searched for, at each
    X byte a session may write, rows `width * 4` bytes apart; a place counts
    only where rows across the screen match too, so a copy of one row in a
    client's buffer is passed over. None when no place in RAM holds it, or
    the screen is too plain to tell one place from another."""
    shot = screendump(qmp, path)
    if shot is None:
        return None
    width, height, rgb = shot
    pitch = width * 4

    def distinct(y: int) -> int:
        row = rgb[y * width * 3:(y + 1) * width * 3]
        return len({row[i:i + 3] for i in range(0, len(row), 3)})

    key = max(range(height), key=distinct)
    if distinct(key) < LOCATE_MIN_COLOURS:
        return None
    checks = [(key + height * k // 3) % height for k in (1, 2)]
    raw = path.with_suffix(".ram")

    def pmem(addr: int, size: int) -> bytes | None:
        raw.unlink(missing_ok=True)
        reply = qmp.call("pmemsave", val=addr, size=size, filename=str(raw))
        if "error" in reply or not raw.exists():
            return None
        return raw.read_bytes()

    for pad in FRAME_PADS:
        needle = bgrx_row(width, rgb, key, pad)
        for start, size in guest_ram(qmp):
            addr = start
            while addr < start + size:
                span = min(chunk + pitch, start + size - addr)
                data = pmem(addr, span)
                hit = -1 if data is None else data.find(needle)
                while hit >= 0:
                    base = addr + hit - key * pitch
                    if base >= 0 and all(pmem(base + y * pitch, pitch) == bgrx_row(width, rgb, y, pad)
                                         for y in checks):
                        return (base, pitch)
                    hit = data.find(needle, hit + 1)
                addr += chunk
    return None


class FieldProbe:
    """Reads one rectangle of the screen, as RGB rows, for the key timings.

    A key reaches a KVM guest's screen in a few milliseconds, which a
    screendump (the whole frame converted and written, 25-45 ms at 1600x900,
    more on a loaded host) cannot see. So the probe reads the rectangle's
    rows out of guest-visible memory with pmemsave: the std VGA's
    framebuffer, or on a virtio-gpu the guest `frame` (address, bytes a row)
    the device presents, FLUSH_HZ times a second, as COM1 named it or, with
    no COM1, as locate_guest_frame finds it. It does so once those
    bytes match a screendump's pixels; on any other machine, or when they
    never match, it reads screendumps. `how` says which."""

    def __init__(self, qmp, path: Path, rect: tuple[int, int, int, int],
                 frame: tuple[int, int] | None = None):
        self.qmp, self.path, self.rect = qmp, path, rect
        self.raw = path.with_suffix(".field")
        lfb = vga_lfb_address(qmp)
        if lfb is not None:
            self.base, self.pitch, memory = lfb, None, "framebuffer"
        else:
            frame = frame or locate_guest_frame(qmp, path)
            if frame is not None:
                (self.base, self.pitch), memory = frame, "guest frame"
            else:
                self.base, self.pitch, memory = None, None, None
        self.how = "screendump"
        for _ in range(PROBE_PROOFS if self.base is not None else 0):
            shot = screendump(qmp, path)
            if shot is None:
                break
            if self.pitch is None:
                self.pitch = shot[0] * 4
            if self._from_memory() == rect_rgb(shot[0], shot[2], rect):
                self.how = memory
                break

    def _from_memory(self) -> bytes | None:
        x, y, w, h = self.rect
        stride = self.pitch
        self.raw.unlink(missing_ok=True)
        reply = self.qmp.call("pmemsave", val=self.base + y * stride + x * 4,
                              size=(h - 1) * stride + w * 4, filename=str(self.raw))
        if "error" in reply or not self.raw.exists():
            return None
        data = self.raw.read_bytes()
        xrgb = b"".join(data[row * stride:row * stride + w * 4] for row in range(h))
        rgb = bytearray(len(xrgb) // 4 * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = xrgb[2::4], xrgb[1::4], xrgb[0::4]
        return bytes(rgb)

    def read(self) -> bytes | None:
        """The rectangle now; None when QEMU gave nothing."""
        if self.how != "screendump":
            return self._from_memory()
        frame = screendump(self.qmp, self.path)
        return None if frame is None else rect_rgb(frame[0], frame[2], self.rect)


def type_timed(qmp: fbcon_screen.Qmp, shots: Path, art: Art, face, keys: str,
               tag: str, budget_ms: float, deadline: float,
               serial_log: Path | None, qemu_pid: int) -> str | None:
    """Type `keys` into the login field one key at a time, each timed from
    send-key to the first FieldProbe read whose field differs (so the time
    bounds the latency from above), then press Enter. Prints the `KEYLAG <tag>`
    line and returns None; returns why instead when a key misses the budget,
    never shows, or the field does not read one mask per key. `serial_log`
    is COM1's file, where a virtio-gpu kernel names its guest frame. The
    time the host held QEMU (`qemu_pid`), or this thread, off its CPUs
    while a key was on its way is not the guest's (keylag_verdict)."""
    path = shots / "key.ppm"
    first = screendump(qmp, path)
    if first is None:
        return f"{tag}: no screendump before key 1"
    frame = None
    if serial_log is not None and serial_log.exists():
        frame = guest_frame(serial_log.read_text(errors="replace"))
    probe = FieldProbe(qmp, path, art.stage(first[0], first[1], face).field, frame)
    host = QemuSampler(qemu_pid, also=[Path(f"/proc/self/task/{threading.get_native_id()}")])
    try:
        lags: list[float] = []
        held: list[float] = []
        for n, key in enumerate(key_tokens(keys), start=1):
            baseline = probe.read()
            if baseline is None:
                return f"{tag}: no read of the field before key {n}"
            start = time.monotonic()
            reply = qmp.call("send-key", keys=[{"type": "qcode", "data": key}])
            if "error" in reply:
                raise ConnectionError(f"send-key {key}: {reply['error']}")
            give_up = min(deadline, start + KEY_SHOW_TIMEOUT_S)
            lag = None
            while lag is None and time.monotonic() < give_up:
                field = probe.read()
                if field is not None and field != baseline:
                    lag = time.monotonic() - start
            if lag is None:
                return f"{tag}: key {n} ({key}) never reached the login field"
            lags.append(lag * 1000)
            held.append(host.wait.held(start, start + lag) * 1000)
            masks = "*" * n
            shown = ""
            while shown != masks:
                if time.monotonic() >= give_up:
                    return f"{tag}: the field reads {shown!r} after key {n}, not {masks!r}"
                frame = screendump(qmp, path)
                if frame is not None:
                    shown = art.field_line(frame[0], frame[1], frame[2], face)
            # The key's release (send-key's hold time) lands before the next.
            time.sleep(fbcon_screen.KEY_GAP_S)
        ok, line = keylag_verdict(tag, lags, budget_ms, held)
        if not ok:
            return f"{line}, read from the {probe.how}"
        print(f"{line}, read from the {probe.how}")
        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys("ret"))
        return None
    finally:
        host.close()


def screen_lines(qmp: fbcon_screen.Qmp, path: Path, face) -> list[str] | None:
    """The terminal's text lines now, or None when QEMU gave no screendump."""
    frame = screendump(qmp, path)
    if frame is None:
        return None
    return decode(frame[0], frame[1], frame[2], face)


def type_command(qmp: fbcon_screen.Qmp, path: Path, face, command: str,
                 deadline: float) -> list[str] | str:
    """Type `command` at the prompt without Enter and wait until it is the
    screen's last line: the screen's lines then, or why it never showed."""
    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(command).removesuffix("ret")))
    while time.monotonic() < deadline:
        lines = screen_lines(qmp, path, face)
        if lines is not None and ends_at_command(lines, command):
            return lines
        time.sleep(0.05)
    return f"`{command}` never showed on the prompt line"


def run_timed(qmp: fbcon_screen.Qmp, path: Path, face, command: str,
              deadline: float) -> float | str:
    """Type `command`, press Enter, and time it to the next bare prompt:
    seconds (an upper bound, one screendump late at most), or why not."""
    typed = type_command(qmp, path, face, command, deadline)
    if isinstance(typed, str):
        return typed
    base = bare_prompt_count(typed)
    start = time.monotonic()
    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys("ret"))
    while time.monotonic() < deadline:
        lines = screen_lines(qmp, path, face)
        if lines is not None and bare_prompt_count(lines) > base and lines_end_at_prompt(lines):
            return time.monotonic() - start
    return f"`{command}` did not return to the prompt"


def run_output(qmp: fbcon_screen.Qmp, path: Path, face, command: str,
               deadline: float) -> list[str] | str:
    """Run `command` and return the lines it printed (those between its
    prompt line and the next prompt), or why it did not finish."""
    took = run_timed(qmp, path, face, command, deadline)
    if isinstance(took, str):
        return took
    lines = screen_lines(qmp, path, face)
    if lines is None:
        return f"no screendump after `{command}`"
    shown = [line for line in lines if line]
    at = max((i for i, line in enumerate(shown) if prompt_command(line) == command), default=-1)
    if at < 0:
        return f"`{command}` scrolled off the screen"
    return [line for line in shown[at + 1:] if not starts_with_prompt(line)]


def save_stats(qmp: fbcon_screen.Qmp, path: Path, face,
               deadline: float) -> tuple[int, int, int] | str:
    """/sys/storage's (saves, last_save_ns, last_save_bytes), or why not."""
    out = run_output(qmp, path, face, HOME_SAVE_STATS, deadline)
    if isinstance(out, str):
        return out
    if len(out) != 3 or not all(line.isdigit() for line in out):
        return f"/sys/storage read back {out!r}, not three numbers"
    return int(out[0]), int(out[1]), int(out[2])


def stall_lags(qmp: fbcon_screen.Qmp, path: Path, face, keys: str,
               deadline: float) -> list[float] | str:
    """Type `keys` one at a time at the prompt, each timed from send-key to
    the screendump showing it on the prompt line: milliseconds, or why not."""
    lags: list[float] = []
    for n in range(1, len(keys) + 1):
        start = time.monotonic()
        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(keys[n - 1]))
        give_up = min(deadline, start + KEY_SHOW_TIMEOUT_S)
        shown = False
        while not shown and time.monotonic() < give_up:
            lines = screen_lines(qmp, path, face)
            shown = lines is not None and shows_command(lines, keys[:n])
        if not shown:
            return f"key {n} ({keys[n - 1]}) never reached the prompt line"
        lags.append((time.monotonic() - start) * 1000)
    return lags


def home_save_checks(qmp: fbcon_screen.Qmp, shots: Path, face, key_budget: float,
                     deadline: float) -> str | None:
    """The /home save checks (HOME_SAVE_BUDGET_S above): prints the `HOME SAVE`
    and `KEYLAG home-save` lines and returns None, or returns why not."""
    path = shots / "home-save.ppm"
    filled = run_timed(qmp, path, face, HOME_BIG_FILL, deadline)
    if isinstance(filled, str):
        return filled
    before = save_stats(qmp, path, face, deadline)
    if isinstance(before, str):
        return before
    to_tmp = run_timed(qmp, path, face, HOME_BIG_TMP, deadline)
    if isinstance(to_tmp, str):
        return to_tmp
    to_home = run_timed(qmp, path, face, HOME_BIG_SAVE, deadline)
    if isinstance(to_home, str):
        return to_home
    after = save_stats(qmp, path, face, deadline)
    if isinstance(after, str):
        return after
    saves, save_ns, save_bytes = after
    print(f"HOME SAVE 1 MiB: {save_ns / 1e6:.0f} ms for a {save_bytes}-byte image, budget "
          f"{HOME_SAVE_BUDGET_S * 1000:.0f} ms (cp into /home {to_home * 1000:.0f} ms, "
          f"into /tmp {to_tmp * 1000:.0f} ms)")
    if saves <= before[0] or save_bytes < HOME_BIG_BYTES:
        return (f"copying 1 MiB into /home did not save it: /sys/storage went from "
                f"{before[0]} to {saves} saves, the last of {save_bytes} bytes")
    if isinstance(run_timed(qmp, path, face, HOME_SMALL_FILL, deadline), str):
        return f"`{HOME_SMALL_FILL}` did not return to the prompt"
    idle = stall_lags(qmp, path, face, HOME_STALL_KEYS, deadline)
    if isinstance(idle, str):
        return f"with nothing saving, {idle}"
    clear = "".join(" backspace" for _ in HOME_STALL_KEYS).strip()
    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(clear))
    typed = type_command(qmp, path, face, HOME_SMALL_SAVE, deadline)
    if isinstance(typed, str):
        return typed
    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys("ret"))
    lags = stall_lags(qmp, path, face, HOME_STALL_KEYS, deadline)
    if isinstance(lags, str):
        return f"while a /home save ran in the background, {lags}"
    ok, line = keylag_verdict("home-save", lags, max(idle) + key_budget)
    print(f"{line}; with nothing saving: {', '.join(f'{ms:.0f}' for ms in idle)} ms")
    for _ in HOME_STALL_KEYS:
        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys("backspace"))
    last = save_stats(qmp, path, face, deadline)
    if isinstance(last, str):
        return last
    if last[0] <= saves:
        return "the background copy into /home did not save: the stall check timed nothing"
    if save_ns > HOME_SAVE_BUDGET_S * 1e9:
        return (f"saving 1 MiB into /home took {save_ns / 1e6:.0f} ms, over the "
                f"{HOME_SAVE_BUDGET_S * 1000:.0f} ms budget")
    if not ok:
        return f"while a /home save ran in the background, {line}"
    return None


def watch(args: argparse.Namespace) -> int:
    shots = Path(args.shots)
    shots.mkdir(parents=True, exist_ok=True)
    large_at, faces = load_faces()
    clock_w = clock_max_w(faces)
    ssh_ok_line = ""
    ssh_bad_line = ""
    ssh_shell_line = ""
    ssh_prompts = 0
    ssh_at = 0.0
    probe_at = 0.0
    ping_name, ping_want = args.ping if args.ping is not None else ("", "")
    vulkan_seen: list[str] = []
    vkmem_seen: list[str] = []
    lease_by = 0.0
    if args.ssh is not None:
        port, user = args.ssh
        ssh_ok_line = typed_line(
            f"echo {SSH_PIPED_TEXT} | /bin/ssh -i {SSH_KEY_PATH} -p {port} -l {user} "
            f"{SSH_HOST} 'tr a-z A-Z; id' ; echo SSHOK=$?")
        ssh_bad_line = typed_line(
            f"/bin/ssh -p {port} -l {user} {SSH_HOST} id ; echo SSHFAIL=$?")
        ssh_shell_line = typed_line(
            f"/bin/ssh -i {SSH_KEY_PATH} -p {port} -l {user} "
            f"{SSH_HOST} ; echo SSHSHELL=$?")

    art = Art()
    key_budget = key_budget_ms(args.qemu, args.key_budget_ms)
    serial_log = serial_file(args.qemu)
    argv = qemu_argv(args.qemu, args.qmp)
    start = time.monotonic()
    timeline = Timeline(start)
    last_rgb = b""
    # With COM1 on a file, the splash keys are typed from SPLASH_MARKER and
    # judged by the transcript; without one, from the loader's splash on the
    # screen, and judged by the login field alone.
    tail = SerialTail(serial_log) if serial_log is not None else None
    # Where the reader dumps the screen on SPLASH_MARKER; once judged, a
    # path with no file.
    marker_shot = shots / SPLASH_MARKER_SHOT
    marker_shot.unlink(missing_ok=True)
    # Where the loop dumps the screen each turn.
    shot_memory = memory_dir()
    shot = (shot_memory or shots) / "shot.ppm"
    try:
        with open(shots / "qemu.out", "wb") as qemu_out:
            qemu = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=qemu_out,
                stderr=subprocess.STDOUT,
            )
    except OSError as e:
        if tail is not None:
            tail.close()
        if shot_memory is not None:
            shutil.rmtree(shot_memory, ignore_errors=True)
        print(f"SETUP ERROR: QEMU could not be started: {e}", file=sys.stderr)
        return EXIT_SETUP

    deadline = start + args.timeout
    phase = "splash"
    # Where the empty desktop after a login hands over once Alt+Enter is
    # typed, and whether the first one was kept as a screenshot.
    after_desktop = "terminal"
    desktop_seen = False
    empty_since = 0.0
    login_settle_at = 0.0
    splash_keys_sent = False
    progress_saved = False
    lowest_live = 0
    long_text = ""
    nested_at = 0.0
    # Which of SHELL_RUNS the shell is running.
    tool_index = 0
    prompt_base = 0
    ctrl_at = 0.0
    # The DOOM scenario: when its phase began, and the pictures seen.
    phase_at = 0.0
    idle_table_seen = False
    idle_started = 0.0
    # The pools scenario's third pane as last read: the Stevens beside it
    # may repaint, so the pane, not the frame, must have settled.
    pools_pane: list[str] = []
    open_at = 0.0
    doom_sigs: set[int] = set()
    walk_held_s = DOOM_WALK_S
    doom_bar_seen = False
    # The chord phases: the desktops Alt+2..Alt+9 still to step through.
    chord_desktops: list[int] = []
    # When the held chord's layout was first seen, to time how long it holds.
    held_since: float | None = None
    # The vkcube scenario's recorded cube, and the turn it must still show.
    vk_columns_extent = 0
    vk_spin_at = 0.0
    vk_spin_sig = 0
    vk_frames = vk_torn = vk_blank = vk_host = 0
    vk_cycle = 0
    vk_echoes = 0
    vk_end: tuple | None = None
    vk_alive_pane = "single"
    vk_job_pid: int | None = None
    vnc: vnc_screen.VncScreen | None = None
    # The pointer trail check: only a machine with a tablet moves a pointer.
    has_tablet = any("virtio-tablet-pci" in a for a in args.qemu)
    # The flick's moves and the host's hold on the vCPUs while it ran.
    flick_sends: list[float] = []
    host_wait: QemuSampler | None = None
    # The build scenario: when the build began, the serial lines before the
    # flick under way, the flicks the build outlasted, and each one's reports
    # and late placements.
    build_at = 0.0
    flick_from = 0
    flicked = 0
    build_flicks: list[tuple] = []
    flicks_held = flicks_span = 0.0
    pointer_empty = b""
    pointer_box: tuple[int, int, int, int] | None = None
    # The panda scenario: the screen before panda ran, and its host side.
    panda_before = b""
    # The dash scenario: the rows that showed use, and the host rperf.
    dash_cpu_row: str | None = None
    dash_net_row: str | None = None
    # dash's first settled table, and a stall's failure while `q` probes it.
    dash_first: tuple[str, list[str]] | None = None
    stall_why = ""
    rperf_server: subprocess.Popen | None = None
    sender = ""
    dash_typed_at = 0.0
    renderer = None
    if args.panda is not None:
        renderer = FakeRenderer(args.panda)
        renderer.start()
    why = "timeout"
    rc = EXIT_FAIL
    qmp = None
    try:
        qmp = fbcon_screen.Qmp(args.qmp, deadline, qemu, shots / "qemu.out")
        if tail is not None:
            # The reader types them the moment it reads the marker: the
            # session keeps the splash up only SPLASH_FADE_MS after it, less
            # than a screendump of the splash can take under load.
            tail.fire_on(SPLASH_MARKER, splash_marker_action(qmp, marker_shot, serial_log))
        while time.monotonic() < deadline:
            timeline.enter(phase)
            if qemu.poll() is not None:
                why = f"QEMU exited ({qemu.returncode})"
                break
            # Read before the screendump: a login up by then is on it.
            login_was_up = tail is not None and phase == "splash" and tail.wait_for(LOGIN_MARKER, 0)
            shot.unlink(missing_ok=True)
            with timeline.dump():
                from_host = False
                if args.vnc:
                    with contextlib.suppress(OSError, ConnectionError):
                        if vnc is None:
                            vnc = vnc_screen.VncScreen(args.vnc, time.monotonic() + 5)
                        vw, vh, vrgb = vnc.read()
                        shot.write_bytes(b"P6\n%d %d\n255\n" % (vw, vh) + vrgb)
                        from_host = True
                if not from_host:
                    reply = qmp.call("screendump", filename=str(shot))
                    from_host = "error" not in reply and shot.exists()
                if not from_host:
                    if not guest_screendump(qmp, serial_log, shot):
                        time.sleep(0.2)
                        continue
            width, height, rgb = fbcon_screen.read_ppm(shot.read_bytes())
            # A frame the same as the last one has stopped changing. The
            # session paints, and a virtio-gpu flushes, a frame in bands, so
            # a screendump can catch the new screen above the old; a check
            # that fails on a picture judges only a settled one.
            settled = rgb == last_rgb
            last_rgb = rgb
            note = sample_text(width, height, rgb)
            face = faces["LARGE" if width > large_at else "SMALL"]
            if tail is not None and phase in ("splash", "login", "login-settle"):
                # A splash key past the session's drain fails here, named,
                # rather than as a login that never shows its placeholder.
                if not splash_keys_sent:
                    # The login first: the reader fires before it reads a
                    # line past the marker, so a login seen unfired had none.
                    login_seen = tail.wait_for(LOGIN_MARKER, 0)
                    fired_at = tail.fired()
                    if fired_at is not None:
                        splash_keys_sent = True
                        print(f"SPLASH-KEYS typed at {fired_at - start:.2f} on `{SPLASH_MARKER}`")
                    elif login_seen:
                        why = f"`{LOGIN_MARKER}` came with no `{SPLASH_MARKER}` before it to type the splash keys on"
                        break
                late = splash_key_verdict(tail.lines(), SPLASH_KEYS, final=False)
                if late is not None:
                    why = late
                    break
            entered = phase
            if phase == "splash":
                # Without a serial log, the keys that must be dropped are
                # typed as soon as the loader's splash is up at the final
                # size, while the kernel and init still boot. Firmware's own
                # screen has a black corner; the loader's splash fills it.
                if (tail is None and not splash_keys_sent and screen_is_large_enough(width, height)
                        and pixel(rgb, width, 0, 0) != BLACK
                        and pixel(rgb, width, width // 2, height // 2) != BLACK):
                    send_splash_keys(qmp)
                    splash_keys_sent = True
                    print(f"SPLASH-KEYS typed at {time.monotonic() - start:.2f}, {note}")
                splash_at = time.monotonic()
                if not art.splash_frame(width, height, rgb, face) and splash_keys_sent \
                        and marker_shot.exists():
                    # The dump the reader took on the marker, judged once.
                    width, height, rgb = fbcon_screen.read_ppm(marker_shot.read_bytes())
                    face = faces["LARGE" if width > large_at else "SMALL"]
                    note, shot, splash_at = sample_text(width, height, rgb), marker_shot, tail.fired()
                    marker_shot = shots / "splash-marker-judged.ppm"
                if art.splash_frame(width, height, rgb, face):
                    if not screen_is_large_enough(width, height):
                        why = (f"the Prism frame is {width}x{height}, under "
                               f"{MIN_WIDTH}x{MIN_HEIGHT}")
                        break
                    save(shots, "splash", shot, note)
                    on_marker = f" on `{SPLASH_MARKER}`" if shot.name == SPLASH_MARKER_SHOT else ""
                    print(f"FRAME {splash_at - start:.2f}{on_marker}")
                    print(f"SPLASH art with a translucent bar, {note}")
                    print(f"RESOLUTION {width}x{height}")
                    if tail is None and not splash_keys_sent:
                        send_splash_keys(qmp)
                        splash_keys_sent = True
                    phase = "login"
                elif login_was_up and splash_keys_sent and not marker_shot.exists():
                    why = splash_missed(tail.lines()) or "the login replaced the splash unseen"
                    break
            elif phase == "login":
                # The bar at the boot's total, kept as a screenshot of the progress.
                if not progress_saved and art.bar_reached_total(width, height, rgb, face) \
                        and art.splash_frame(width, height, rgb, face):
                    save(shots, "splash-progress", shot, note)
                    progress_saved = True
                if art.field_line(width, height, rgb, face) == art.k.placeholder:
                    login_settle_at = time.monotonic() + LOGIN_SETTLE_S
                    phase = "login-settle"
            if entered in ("splash", "login"):
                time.sleep(0.1)
                continue
            if phase == "login-settle":
                # Keys typed during the splash must never arrive here: a
                # buffered one would replace the field's placeholder with
                # stars.
                field = art.field_line(width, height, rgb, face)
                if field != art.k.placeholder:
                    why = "a keystroke typed during the splash reached the login"
                    break
                if time.monotonic() >= login_settle_at:
                    if not art.login_frame(width, height, rgb, face):
                        why = "the login is not the art with one field under the bar"
                        break
                    save(shots, "login", shot, field)
                    print("LOGIN one field under the wordmark")
                    if tail is not None:
                        # Nothing else has been typed yet, so the transcript's
                        # key events so far are the splash keys alone.
                        missing = splash_key_verdict(tail.lines(), SPLASH_KEYS, final=True)
                        if missing is not None:
                            why = missing
                            break
                        print(f"SPLASH-DROPPED: every key typed during the splash reached the "
                              f"guest before `{LOGIN_MARKER}` and none the field")
                    else:
                        print("SPLASH-DROPPED: every key typed during the splash")
                    if args.ssh is not None:
                        # The ssh scenario takes the right password first:
                        # the terminal, not the login, is what it proves.
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "ssh-terminal"
                        time.sleep(0.1)
                        continue
                    if args.lx_build is not None:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "lx-terminal"
                        time.sleep(0.1)
                        continue
                    if args.ping is not None:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "lookup-terminal"
                        time.sleep(0.1)
                        continue
                    if args.laptop:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "laptop-terminal"
                        time.sleep(0.1)
                        continue
                    if args.vkcube:
                        # The vkcube scenario skips the wrong-password proof.
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "vk-terminal"
                        time.sleep(0.1)
                        continue
                    if args.doom:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "doom-terminal"
                        time.sleep(0.1)
                        continue
                    if args.dash:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "dash-terminal"
                        time.sleep(0.1)
                        continue
                    if args.idle:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "idle-terminal"
                        time.sleep(0.1)
                        continue
                    if args.pools:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "pools-terminal"
                        time.sleep(0.1)
                        continue
                    if args.vkcube_gpu:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "vkgpu-terminal"
                        time.sleep(0.1)
                        continue
                    if args.vulkan_sweep:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "vulkan-terminal"
                        time.sleep(0.1)
                        continue
                    if args.vulkan_memprobe:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "vkmem-terminal"
                        time.sleep(0.1)
                        continue
                    if args.steven:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "steven-terminal"
                        time.sleep(0.1)
                        continue
                    if args.build:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "build-terminal"
                        time.sleep(0.1)
                        continue
                    if args.panda is not None:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase, after_desktop = "desktop", "panda-terminal"
                        time.sleep(0.1)
                        continue
                    late = type_timed(qmp, shots, art, face, WRONG, "login", key_budget, deadline, serial_log, qemu.pid)
                    if late is not None:
                        why = late
                        break
                    phase = "denied"
                time.sleep(0.1)
                continue
            if phase == "denied":
                field = art.field_line(width, height, rgb, face)
                if field == art.k.denied and art.login_frame(width, height, rgb, face):
                    save(shots, "denied", shot, field)
                    print("DENIED")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                    phase, after_desktop = "desktop", "terminal"
                time.sleep(0.1)
                continue
            if phase == "desktop":
                # The login opens an empty desktop with its clock: no
                # terminal until Alt+Enter asks for one.
                if settled and desktop_up(width, height, rgb):
                    if not desktop_seen:
                        save(shots, "desktop", shot, note)
                        print("DESKTOP empty with the clock, no terminal")
                        desktop_seen = True
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_ENTER))
                    phase = after_desktop
                time.sleep(0.1)
                continue
            lines = decode(width, height, rgb, face)
            text = "\n".join(lines)
            if phase == "laptop-terminal":
                if terminal_ready(lines) and settled:
                    if not art.wallpaper_shown(width, height, rgb, clock_w):
                        why = "the laptop's terminal is not on the wallpaper"
                        break
                    problem = tiles_problem(width, height, rgb, "columns",
                                            tiled_rects("columns", 1, width, height), 0)
                    if problem is not None:
                        why = f"the laptop's terminal is not one tile inside the margin: {problem}"
                        break
                    save(shots, phase, shot, text)
                    print("LAPTOP TERMINAL one tile on the wallpaper")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line("echo hi")))
                    phase = "laptop-echo"
                time.sleep(0.1)
                continue
            if phase == "laptop-echo":
                if echo_done(lines) and lines_end_at_prompt(lines):
                    save(shots, phase, shot, text)
                    print("LAPTOP ECHO hi")
                    print("PASS")
                    rc = 0
                    why = "pass"
                    break
                time.sleep(0.1)
                continue
            if phase == "lx-terminal":
                if terminal_ready(lines):
                    save(shots, phase, shot, text)
                    command = lx_build_command(args.lx_build)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(command)))
                    phase = "lx-build"
                time.sleep(0.1)
                continue
            if phase == "lx-build":
                if lx_build_done(lines):
                    save(shots, phase, shot, text)
                    print("PASS: Prism terminal built and verified lx-count")
                    rc = 0
                    why = "pass"
                    break
                time.sleep(1)
                continue
            if phase == "lookup-terminal":
                if terminal_ready(lines):
                    save(shots, "lookup-terminal", shot, text)
                    print("PING TERMINAL")
                    lease_by = time.monotonic() + PING_LEASE_WAIT_S
                    phase = "lookup-lease"
                time.sleep(0.1)
                continue
            if phase == "lookup-lease":
                leased = LEASE_SERVERS in read_serial(args.serial)
                if leased or time.monotonic() >= lease_by:
                    if leased:
                        print("RESOLVD took the DHCP lease's DNS servers")
                    else:
                        print(f"NOTE: no '{LEASE_SERVERS}' line within {PING_LEASE_WAIT_S:.0f}s")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(
                        typed_line(f"ping -c 1 {ping_name}")))
                    phase = "lookup"
                time.sleep(0.1)
                continue
            if phase == "lookup":
                verdict = ping_verdict(lines, ping_name, ping_want)
                if verdict is not None:
                    ok, line = verdict
                    save(shots, "lookup", shot, text)
                    if not ok:
                        why = f"ping -c 1 {ping_name} in the Prism terminal: {line}"
                        break
                    print(f"PING {line}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(
                        typed_line(f"grab --max-time {GRAB_MAX_TIME_S} http://{ping_name}/")))
                    grab_by = time.monotonic() + GRAB_RESULT_TIMEOUT_S
                    phase = "lookup-grab"
                time.sleep(0.1)
                continue
            if phase == "lookup-grab":
                verdict = grab_verdict(lines)
                if verdict is not None:
                    ok, line = verdict
                    save(shots, "lookup-grab", shot, text)
                    if not ok:
                        why = f"grab http://{ping_name}/ in the Prism terminal: {line}"
                        break
                    print(f"GRAB resolved {ping_name}, then: {line}")
                    print("PASS")
                    rc = 0
                    why = "pass"
                    break
                if time.monotonic() >= grab_by:
                    save(shots, "lookup-grab", shot, text)
                    why = f"grab http://{ping_name}/ printed nothing in {GRAB_RESULT_TIMEOUT_S:.0f}s"
                    break
                time.sleep(0.1)
                continue
            if phase == "ssh-terminal":
                if terminal_ready(lines):
                    save(shots, "ssh-terminal", shot, text)
                    print("SSH TERMINAL")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ssh_ok_line))
                    ssh_at = time.monotonic()
                    phase = "ssh-ok"
                time.sleep(0.1)
                continue
            if phase == "ssh-ok":
                if (has_line(lines, "SSHOK=0") and has_line(lines, SSH_PIPED_MARK)
                        and any("uid=" in line for line in lines)):
                    save(shots, "ssh-roundtrip", shot, text)
                    print("SSH ROUNDTRIP piped stdin, command, uid and exit 0")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CLEAR))
                    phase = "ssh-shell-clear"
                elif time.monotonic() - ssh_at >= SSH_RESULT_TIMEOUT_S:
                    why = "the ssh command did not round-trip"
                    break
                time.sleep(0.1)
                continue
            if phase == "ssh-shell-clear":
                if cleared(lines):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ssh_shell_line))
                    ssh_at = time.monotonic()
                    probe_at = 0.0
                    phase = "ssh-shell"
                time.sleep(0.1)
                continue
            if phase == "ssh-shell":
                # A remote shell ran the probe: typing reached it through the
                # raw terminal and its output came back.
                want = SSH_SHELL_PTY_MARK if args.ssh_pty == "yes" else SSH_SHELL_MARK
                ran = [line for line in lines if want in line]
                if ran:
                    save(shots, "ssh-shell", shot, text)
                    print(f"SSH SHELL typed line ran remotely: {ran[0].strip()}")
                    fbcon_screen.send_keys(
                        qmp, fbcon_screen.parse_keys(typed_lf_line("exit")))
                    ssh_at = time.monotonic()
                    phase = "ssh-shell-exit"
                elif time.monotonic() - ssh_at >= SSH_RESULT_TIMEOUT_S:
                    why = "the interactive ssh session never ran a typed line"
                    break
                elif time.monotonic() - probe_at >= SSH_SHELL_RESEND_S:
                    fbcon_screen.send_keys(
                        qmp, fbcon_screen.parse_keys(typed_lf_line(SSH_SHELL_PROBE)))
                    probe_at = time.monotonic()
                time.sleep(0.1)
                continue
            if phase == "ssh-shell-exit":
                if has_line(lines, "SSHSHELL=0"):
                    save(shots, "ssh-shell-exit", shot, text)
                    print("SSH SHELL exit returned to rzsh with 0")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CLEAR))
                    phase = "ssh-clear"
                elif time.monotonic() - ssh_at >= SSH_RESULT_TIMEOUT_S:
                    why = "exit in the remote shell did not return to rzsh"
                    break
                time.sleep(0.1)
                continue
            if phase == "ssh-clear":
                if cleared(lines):
                    save(shots, "ssh-clear", shot, text)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ssh_bad_line))
                    ssh_prompts = 0
                    ssh_at = time.monotonic()
                    phase = "ssh-denied"
                time.sleep(0.1)
                continue
            if phase == "ssh-denied":
                prompts = sum(1 for line in lines if "password:" in line)
                if prompts > ssh_prompts:
                    ssh_prompts = prompts
                    if prompts < SSH_PASSWORD_TRIES:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys("w r o n g ret"))
                    else:
                        # At the last prompt, Ctrl-C must cancel the question
                        # rather than reach the shell: raw mode holds it.
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                if (has_line(lines, "SSHFAIL=255")
                        and any("Permission denied" in line for line in lines)):
                    save(shots, "ssh-denied", shot, text)
                    print("SSH DENIED wrong passwords, Ctrl-C, exit 255")
                    print("PASS")
                    rc = 0
                    why = "pass"
                    break
                if time.monotonic() - ssh_at >= SSH_RESULT_TIMEOUT_S:
                    why = "the refused ssh login did not finish"
                    break
                time.sleep(0.1)
                continue
            if phase == "terminal" and args.home_persist is not None:
                if terminal_ready(lines):
                    save(shots, "home-terminal", shot, text)
                    print("HOME TERMINAL")
                    if args.home_persist == "write":
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(HOME_WRITE_KEYS))
                    else:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(HOME_READ_KEYS))
                    phase = "home-typed"
                time.sleep(0.1)
                continue
            if phase == "home-typed":
                want = HOME_WRITE_TEXT if args.home_persist == "write" else HOME_READ_TEXT
                if ends_at_command(lines, want):
                    prompt_base = bare_prompt_count(lines)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys("ret"))
                    phase = "home-running"
                time.sleep(0.1)
                continue
            if phase == "home-running":
                if bare_prompt_count(lines) > prompt_base and lines_end_at_prompt(lines):
                    save(shots, "home-done", shot, text)
                    if args.home_persist == "write":
                        print(f"HOME WRITE wrote {HOME_PERSIST_FILE}")
                        late = home_save_checks(qmp, shots, face, key_budget, deadline)
                        if late is not None:
                            why = late
                            break
                        print("PASS")
                        rc = 0
                        why = "pass"
                        break
                    if has_line(lines, HOME_PERSIST_TOKEN):
                        print(f"HOME READ {HOME_PERSIST_TOKEN}")
                        print("PASS")
                        rc = 0
                        why = "pass"
                    else:
                        why = (f"cat {HOME_PERSIST_FILE} did not print "
                               f"'{HOME_PERSIST_TOKEN}' back")
                    break
                time.sleep(0.1)
                continue
            if phase == "terminal":
                if terminal_ready(lines) and not has_line(lines, "hi") and settled:
                    caret = caret_cells(width, height, rgb, face)
                    problem = caret_problem(lines, caret)
                    if problem is not None:
                        why = f"the terminal has no caret: {problem}"
                        break
                    if not art.wallpaper_shown(width, height, rgb, clock_w):
                        why = "the terminal is not on the wallpaper"
                        break
                    problem = tiles_problem(width, height, rgb, "columns", tiled_rects("columns", 1, width, height), 0)
                    if problem is not None:
                        why = f"the terminal is not one tile inside the margin: {problem}"
                        break
                    save(shots, "terminal", shot, text)
                    print(f"TERMINAL CARET ({caret[0][0]}, {caret[0][1]})")
                    print("WALLPAPER behind the terminal")
                    print("TILE one terminal tile inside the margin")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(SUPER_SPACE))
                    phase = "tiling-open"
                time.sleep(0.1)
                continue
            if phase == "tiling-open":
                rect = pane_rect("columns", 1, width, height)
                right = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rect), rect)
                if two_panes(width, height, rgb) and terminal_ready(right):
                    save(shots, "tiling-open", shot, text)
                    print("TILING two panes")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_ONE))
                    phase = "tiling-right"
                time.sleep(0.1)
                continue
            if phase == "tiling-right":
                rect = pane_rect("columns", 1, width, height)
                right = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rect), rect)
                if has_line(right, "one") and terminal_ready(right):
                    save(shots, "tiling-right", shot, text)
                    print("TILING right typed")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_TAB))
                    phase = "tiling-switch"
                time.sleep(0.1)
                continue
            if phase == "tiling-switch":
                rect = pane_rect("columns", 0, width, height)
                left = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rect), rect)
                if pane_rim_is_accent(width, height, rgb, 0) and terminal_ready(left):
                    print("TILING focus left")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_TWO))
                    phase = "tiling-left"
                time.sleep(0.1)
                continue
            if phase == "tiling-left":
                left_rect = pane_rect("columns", 0, width, height)
                right_rect = pane_rect("columns", 1, width, height)
                left = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, left_rect), left_rect)
                right = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, right_rect), right_rect)
                if has_line(left, "two") and has_line(right, "one") and terminal_ready(left):
                    save(shots, "tiling-left", shot, text)
                    print("TILING both tiles")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_TAB))
                    phase = "tiling-back"
                time.sleep(0.1)
                continue
            if phase == "tiling-back":
                if pane_rim_is_accent(width, height, rgb, 1):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EXIT))
                    phase = "tiling-close"
                time.sleep(0.1)
                continue
            if phase == "tiling-close":
                if not two_panes(width, height, rgb) and terminal_ready(lines):
                    save(shots, "tiling-close", shot, text)
                    print("TILING closed, one pane fills the screen")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_ENTER))
                    phase = "chord-two"
                time.sleep(0.1)
                continue
            # The WM chords. Each step is read off the frame:
            # the tiles' rims and gaps, the new pane's prompt, and the lit
            # dot of the desktop indicator.
            if phase == "chord-two":
                rects = tiled_rects("columns", 2, width, height)
                new = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rects[1]), rects[1])
                if tiles_problem(width, height, rgb, "columns", rects, 1) is None \
                        and terminal_ready(new):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_ENTER))
                    phase = "chord-three"
                time.sleep(0.1)
                continue
            # A new desktop is `tiled`: the second Alt+Enter splits the
            # selected right pane, not the whole screen.
            if phase == "chord-three":
                rects = split_right_rects(width, height)
                new = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rects[2]), rects[2])
                if tiles_problem(width, height, rgb, "columns", rects, 2) is None \
                        and terminal_ready(new) and shown_desktop(width, height, rgb) == 1:
                    save(shots, "chord-three", shot, text)
                    print(f"CHORD Alt+Enter split the right pane {describe_rects(rects)}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_SPACE))
                    phase = "chord-columns"
                time.sleep(0.1)
                continue
            if phase == "chord-columns":
                rects = tiled_rects("columns", 3, width, height)
                if tiles_problem(width, height, rgb, "columns", rects, 2) is None:
                    save(shots, "chord-columns", shot, text)
                    print(f"CHORD Alt+Space three columns {describe_rects(rects)}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_SPACE))
                    phase = "chord-rows"
                time.sleep(0.1)
                continue
            if phase == "chord-rows":
                rects = tiled_rects("rows", 3, width, height)
                if tiles_problem(width, height, rgb, "rows", rects, 2) is None:
                    save(shots, "chord-rows", shot, text)
                    print(f"CHORD Alt+Space three rows {describe_rects(rects)}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_SPACE))
                    phase = "chord-bento"
                time.sleep(0.1)
                continue
            if phase == "chord-bento":
                rects = bento_rects(width, height)
                if tiles_problem(width, height, rgb, "rows", rects[1:], 1) is None \
                        and tiles_problem(width, height, rgb, "columns", rects[:2], -1) is None:
                    save(shots, "chord-bento", shot, text)
                    print(f"CHORD Alt+Space bento {describe_rects(rects)}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_SPACE))
                    phase = "chord-full"
                time.sleep(0.1)
                continue
            # `full` shows the focused pane alone: its accent rim runs along
            # the top of the whole area, where rows had an unfocused rim.
            if phase == "chord-full":
                rects = full_rects(width, height)
                if tiles_problem(width, height, rgb, "columns", rects, 0) is None:
                    save(shots, "chord-full", shot, text)
                    print(f"CHORD Alt+Space full {describe_rects(rects)}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_SPACE))
                    phase = "chord-tiled"
                time.sleep(0.1)
                continue
            if phase == "chord-tiled":
                rects = split_right_rects(width, height)
                if tiles_problem(width, height, rgb, "columns", rects, 2) is None:
                    save(shots, "chord-tiled", shot, text)
                    print(f"CHORD Alt+Space back to tiled {describe_rects(rects)}")
                    hold_chord(qmp, ALT_SPACE)
                    held_since = None
                    phase = "chord-held"
                time.sleep(0.1)
                continue
            # The held Alt+Space must cycle tiled to columns and stop there:
            # its repeat firing again would show rows.
            if phase == "chord-held":
                rects = tiled_rects("columns", 3, width, height)
                if tiles_problem(width, height, rgb, "rows", tiled_rects("rows", 3, width, height), 2) is None:
                    save(shots, "chord-held-twice", shot, text)
                    why = "a held Alt+Space fired again on its repeat: the layout reached rows"
                    break
                if tiles_problem(width, height, rgb, "columns", rects, 2) is None:
                    if held_since is None:
                        held_since = time.monotonic()
                    elif time.monotonic() - held_since >= HELD_SETTLE_S:
                        save(shots, "chord-held", shot, text)
                        print(f"CHORD held Alt+Space fired once {describe_rects(rects)}")
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_SPACE))
                        phase = "chord-rows-again"
                time.sleep(0.1)
                continue
            if phase == "chord-rows-again":
                if tiles_problem(width, height, rgb, "rows", tiled_rects("rows", 3, width, height), 2) is None:
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_TAB))
                    phase = "chord-tab"
                time.sleep(0.1)
                continue
            # Focus wraps: from the last row Alt+Tab reaches the first, and
            # Alt+Shift+Tab goes back to the last.
            if phase == "chord-tab":
                rects = tiled_rects("rows", 3, width, height)
                if tiles_problem(width, height, rgb, "rows", rects, 0) is None:
                    save(shots, "chord-tab", shot, text)
                    print("CHORD Alt+Tab moved the focus from the last row to the first")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_SHIFT_TAB))
                    phase = "chord-shift-tab"
                time.sleep(0.1)
                continue
            if phase == "chord-shift-tab":
                rects = tiled_rects("rows", 3, width, height)
                if tiles_problem(width, height, rgb, "rows", rects, 2) is None:
                    save(shots, "chord-shift-tab", shot, text)
                    print("CHORD Alt+Shift+Tab moved the focus back to the last row")
                    chord_desktops = list(range(2, DESKTOP_COUNT + 1))
                    fbcon_screen.send_keys(
                        qmp, fbcon_screen.parse_keys(alt_desktop(chord_desktops[0])))
                    phase = "chord-desktops"
                time.sleep(0.1)
                continue
            if phase == "chord-desktops":
                want = chord_desktops[0]
                if shown_desktop(width, height, rgb) == want \
                        and desktop_is_empty(width, height, rgb):
                    chord_desktops.pop(0)
                    if chord_desktops:
                        fbcon_screen.send_keys(
                            qmp, fbcon_screen.parse_keys(alt_desktop(chord_desktops[0])))
                    else:
                        save(shots, "chord-desktop-10", shot, text)
                        print("CHORD Alt+2..Alt+9, Alt+0 each showed its empty desktop")
                        if has_tablet:
                            phase = "pointer-empty"
                        else:
                            fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_ENTER))
                            phase = "chord-ten-open"
                time.sleep(0.1)
                continue
            # The pointer leaves no trail: on the empty desktop
            # 10, the arrow moved from A to B leaves a frame that differs from
            # the empty desktop only inside one arrow at B, so A's pixels are
            # the desktop's again.
            if phase == "pointer-empty":
                if settled and shown_desktop(width, height, rgb) == DESKTOP_COUNT \
                        and desktop_is_empty(width, height, rgb):
                    pointer_empty = without_clock(width, height, rgb, clock_w)
                    tablet_to(qmp, POINTER_A)
                    phase = "pointer-a"
                time.sleep(0.1)
                continue
            if phase == "pointer-a":
                box = changed_box(width, pointer_empty, without_clock(width, height, rgb, clock_w))
                if settled and box is not None:
                    if not arrow_sized(box):
                        why = f"the arrow at A changed {box}, more than one {CURSOR_W}x{CURSOR_H} arrow"
                        break
                    pointer_box = box
                    save(shots, "pointer-a", shot, text)
                    tablet_to(qmp, POINTER_B)
                    phase = "pointer-b"
                time.sleep(0.1)
                continue
            if phase == "pointer-b":
                box = changed_box(width, pointer_empty, without_clock(width, height, rgb, clock_w))
                if settled and box is not None and box != pointer_box:
                    save(shots, "pointer-b", shot, text)
                    if not arrow_sized(box):
                        why = (f"the pointer left a trail: moved from {pointer_box}, the frame "
                               f"differs from the empty desktop over {box}, not one arrow")
                        break
                    print(f"POINTER moved from {pointer_box[:2]} to {box[:2]} and left no trail")
                    tablet_to(qmp, POINTER_PARK)
                    phase = "pointer-park"
                time.sleep(0.1)
                continue
            if phase == "pointer-park":
                box = changed_box(width, pointer_empty, without_clock(width, height, rgb, clock_w))
                if settled and box is not None and box[2] == width and box[3] == height:
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_ENTER))
                    phase = "chord-ten-open"
                time.sleep(0.1)
                continue
            if phase == "chord-ten-open":
                rects = tiled_rects("columns", 1, width, height)
                if tiles_problem(width, height, rgb, "columns", rects, 0) is None \
                        and terminal_ready(lines):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_TEN))
                    phase = "chord-ten-echo"
                time.sleep(0.1)
                continue
            if phase == "chord-ten-echo":
                if has_line(lines, "ten") and terminal_ready(lines):
                    save(shots, "chord-ten", shot, text)
                    print("CHORD Alt+Enter on desktop 10, one pane fills it")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(alt_desktop(1)))
                    phase = "chord-back"
                time.sleep(0.1)
                continue
            if phase == "chord-back":
                rects = tiled_rects("rows", 3, width, height)
                ten = pixel(rgb, width, *dot_centre(10, width, height))
                if shown_desktop(width, height, rgb) == 1 and ten == DOT_OCCUPIED \
                        and tiles_problem(width, height, rgb, "rows", rects, 2) is None:
                    save(shots, "chord-back", shot, text)
                    print("CHORD Alt+1 showed desktop 1's three rows, desktop 10 occupied")
                    if has_tablet:
                        flick_from = len(tail.lines()) if tail else 0
                        host_wait = QemuSampler(qemu.pid)
                        flick_sends = flick(qmp, width, height, rects)
                        print(f"FLICK sent {len(flick_sends)} moves between the top and bottom rows "
                              f"at {FLICK_HZ} Hz")
                        phase_at = time.monotonic()
                        phase = "flick-settled"
                    else:
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(alt_desktop(10)))
                        phase = "chord-ten-kept"
                time.sleep(0.1)
                continue
            # The flick ended on the bottom row, the pane that was focused
            # before it, so the focus is where the pointer is and the
            # chords after it find the desktop as they left it. With a
            # serial log the session's report of the flick must be on it,
            # inside the pointer's budget.
            if phase == "flick-settled":
                rects = tiled_rects("rows", 3, width, height)
                parts = flick_parts([line for _, line in tail.lines()[flick_from:]]) if tail else []
                waited = time.monotonic() - phase_at
                focused = tiles_problem(width, height, rgb, "rows", rects, 2) is None
                if focused and (tail is None or flick_done(parts, len(flick_sends), waited)):
                    save(shots, "flick", shot, text)
                    flick_until = time.monotonic()
                    host_wait.close()
                    if parts:
                        whole = flick_whole([report for report, _ in parts])
                        moves, frames, mean, slowest, over, budget = whole
                        print(f"FLICK {moves} moves, {frames} arrow frames, mean {mean}us, "
                              f"slowest {slowest}us, {over} over {budget}us"
                              + (f", reported in {len(parts)} pieces" if len(parts) > 1 else ""))
                        held = flick_parts_held(parts, flick_sends, host_wait.wait)
                        late_held = [late for part in held for late in part]
                        print(flick_host_line(host_wait, flick_sends, late_held, budget))
                        (shots / "flick-host.txt").write_text("".join(
                            flick_host_table(detail, part, budget)
                            for (_, detail), part in zip(parts, held)))
                        problem = flick_verdict(whole, late_held)
                        unjudged = host_held_unjudged(
                            host_wait.wait.held(flick_sends[0], flick_until), flick_until - flick_sends[0])
                        if problem is not None and unjudged is not None and frames > 0:
                            print(f"pointer flick INCONCLUSIVE: {unjudged}: {problem}")
                        elif problem is not None:
                            why = f"the pointer stuttered in the flick: {problem}"
                            break
                    print("FLICK focus ended on the pane under the pointer")
                    pointer_to(qmp, width, height, *row_gap_grip(width, height))
                    phase_at = time.monotonic()
                    phase = "drag-hover"
                elif waited > FLICK_TIMEOUT_S:
                    host_wait.close()
                    save(shots, "flick-unsettled", shot, text)
                    told = sum(report[0] for report, _ in parts)
                    why = ("after the flick the focus was not on the pane under the pointer"
                           if not focused
                           else f"the session reported {told} of the flick's {len(flick_sends)} moves")
                    break
                time.sleep(0.1)
                continue
            # The border between two rows follows a left drag: over it the
            # pointer is the resize arrow, a drag down grows the first row
            # by as much as it shrinks the second, and the focus stays on
            # the last row throughout.
            if phase == "drag-hover":
                gx, gy = row_gap_grip(width, height)
                if settled and resize_arrow_at(rgb, width, gx, gy):
                    save(shots, "drag-hover", shot, text)
                    print(f"DRAG over the row border at {gx},{gy} the pointer is the resize arrow")
                    drag_border(qmp, width, height, gx, gy, gy + DRAG_PX)
                    phase_at = time.monotonic()
                    phase = "drag-down"
                elif time.monotonic() - phase_at > DRAG_TIMEOUT_S:
                    save(shots, "drag-hover-unseen", shot, text)
                    why = f"over the row border at {gx},{gy} the pointer never became the resize arrow"
                    break
                time.sleep(0.1)
                continue
            if phase == "drag-down":
                # A tablet position may land a pixel off the one asked for.
                moved = next((rows for rows in (dragged_rows(width, height, by)
                                                for by in (DRAG_PX, DRAG_PX - 1, DRAG_PX + 1))
                              if tiles_problem(width, height, rgb, "rows", rows, 2) is None), None)
                if settled and moved is not None:
                    save(shots, "drag-down", shot, text)
                    print(f"DRAG the row border followed the pointer {DRAG_PX}px down "
                          f"{describe_rects(moved)}")
                    gx, gy = row_gap_grip(width, height)
                    drag_border(qmp, width, height, gx, gy + DRAG_PX, gy)
                    phase_at = time.monotonic()
                    phase = "drag-back"
                elif time.monotonic() - phase_at > DRAG_TIMEOUT_S:
                    save(shots, "drag-down-unmoved", shot, text)
                    want = describe_rects(dragged_rows(width, height, DRAG_PX))
                    why = f"a drag of the row border {DRAG_PX}px down did not give rows {want}"
                    break
                time.sleep(0.1)
                continue
            if phase == "drag-back":
                rects = tiled_rects("rows", 3, width, height)
                if settled and tiles_problem(width, height, rgb, "rows", rects, 2) is None:
                    save(shots, "drag-back", shot, text)
                    print("DRAG the row border dragged back: three equal rows again")
                    tablet_to(qmp, POINTER_PARK)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(alt_desktop(10)))
                    phase = "chord-ten-kept"
                elif time.monotonic() - phase_at > DRAG_TIMEOUT_S:
                    save(shots, "drag-back-unmoved", shot, text)
                    why = "the row border dragged back did not give three equal rows"
                    break
                time.sleep(0.1)
                continue
            if phase == "chord-ten-kept":
                if shown_desktop(width, height, rgb) == 10 and has_line(lines, "ten") \
                        and terminal_ready(lines):
                    print("CHORD Alt+0 showed desktop 10's pane as it was")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EXIT))
                    phase = "chord-ten-exit"
                time.sleep(0.1)
                continue
            if phase == "chord-ten-exit":
                if shown_desktop(width, height, rgb) == 10 and desktop_is_empty(width, height, rgb):
                    save(shots, "chord-ten-exit", shot, text)
                    print("CHORD exit closed desktop 10's last pane, the desktop is empty")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_ENTER))
                    phase = "m9-one"
                time.sleep(0.1)
                continue
            # The M9 gate, on the empty desktop 10: three panes split
            # into one over two, [A / [B | C]], each echoing its own word so
            # a selection (the accent rim moves, every word stays put) reads
            # apart from a move (the words trade tiles). Each step's frame
            # also differs from the one a chord firing twice would make.
            if phase == "m9-one":
                rects = tiled_rects("columns", 1, width, height)
                if tiles_problem(width, height, rgb, "columns", rects, 0) is None \
                        and terminal_ready(lines):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_ONE))
                    phase = "m9-one-echo"
                time.sleep(0.1)
                continue
            if phase == "m9-one-echo":
                if has_line(lines, "one") and terminal_ready(lines):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_SHIFT_ENTER))
                    phase = "m9-below"
                time.sleep(0.1)
                continue
            if phase in ("m9-below", "m9-below-echo"):
                rects = tiled_rects("rows", 2, width, height)
                new = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rects[1]), rects[1])
                if tiles_problem(width, height, rgb, "rows", rects, 1) is None and terminal_ready(new):
                    if phase == "m9-below":
                        save(shots, "m9-below", shot, text)
                        print(f"{M9_SPLIT_BELOW} {describe_rects(rects)}")
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_TWO))
                        phase = "m9-below-echo"
                    elif has_line(new, "two"):
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_ENTER))
                        phase = "m9-beside"
                time.sleep(0.1)
                continue
            if phase in ("m9-beside", "m9-beside-echo"):
                rects = shaped_rects(width, height)
                new = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rects[2]), rects[2])
                if tree_problem(width, height, rgb, rects, 2) is None and terminal_ready(new):
                    if phase == "m9-beside":
                        save(shots, "m9-beside", shot, text)
                        print(f"{M9_SPLIT_BESIDE} {describe_rects(rects)}")
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_TEN))
                        phase = "m9-beside-echo"
                    elif panes_show(width, height, rgb, faces, large_at, rects, M9_WORDS):
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_BRACKET_LEFT))
                        phase = "m9-prev"
                time.sleep(0.1)
                continue
            # Alt+[ from C selects B (twice would reach A), Alt+] goes back
            # to C, and Alt+] again wraps to A; no word leaves its tile.
            # Alt+Down from A selects B, the first of the two below it,
            # Alt+Right C and Alt+Up A. Alt+Shift+Down trades A with B, the
            # focus going with A, and Alt+Shift+Up trades them back.
            if phase in M9_SELECTS:
                focused, marker, keys, words, after = M9_SELECTS[phase]
                rects = shaped_rects(width, height)
                if tree_problem(width, height, rgb, rects, focused) is None \
                        and panes_show(width, height, rgb, faces, large_at, rects, words):
                    save(shots, phase, shot, text)
                    print(marker)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(keys))
                    phase = after
                time.sleep(0.1)
                continue
            # Alt+Shift+] trades A with B, the next leaf, and the focus goes
            # with A to the lower left: [B / [A | C]]. Twice would trade it
            # on with C.
            if phase == "m9-move":
                rects = shaped_rects(width, height)
                if tree_problem(width, height, rgb, rects, 1) is None \
                        and panes_show(width, height, rgb, faces, large_at, rects, M9_MOVED_WORDS):
                    save(shots, "m9-move", shot, text)
                    print(M9_MOVE_LATER)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_V))
                    phase = "m9-resize-top"
                time.sleep(0.1)
                continue
            # Alt+V on the lower-left tile selects its top border (it has
            # no bottom one) and lights it; Up moves it one step, so the
            # lower row grows by RESIZE_STEP; Alt+V again moves on to the
            # right border, and Right widens the lower-left tile by a step.
            # A key firing twice moves a border two steps, a frame apart
            # from this one by more than the rims' one-pixel slack.
            if phase in M9_RESIZES:
                row_by, column_by, lit, marker, keys, after = M9_RESIZES[phase]
                rects = shaped_rects(width, height, row_by, column_by)
                if tree_problem(width, height, rgb, rects, 1, lit) is None:
                    save(shots, phase, shot, text)
                    print(f"{marker} {describe_rects(rects)}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(keys))
                    phase = after
                    if after == "m9-columns":
                        shown = catch_osd(qmp, shots / "osd.ppm", face, serial_log, OSD_CATCH_S)
                        if shown != "columns":
                            why = f"after Alt+Space the layout overlay named {shown}, not columns"
                            break
                time.sleep(0.1)
                continue
            # Alt+Backslash waits for the columns overlay to go down, so the
            # next name caught is the one it raises, not the one still up.
            if phase == "m9-columns":
                rects = tiled_rects("columns", 3, width, height)
                if tiles_problem(width, height, rgb, "columns", rects, 0) is None \
                        and osd_name(width, height, rgb, face) is None:
                    save(shots, "m9-columns", shot, text)
                    print(f"{M9_CYCLE_SPACE} {describe_rects(rects)}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_BACKSLASH))
                    shown = catch_osd(qmp, shots / "osd.ppm", face, serial_log, OSD_CATCH_S)
                    if shown != "rows":
                        why = f"after Alt+Backslash the layout overlay named {shown}, not rows"
                        break
                    phase = "m9-rows"
                time.sleep(0.1)
                continue
            if phase == "m9-rows":
                rects = tiled_rects("rows", 3, width, height)
                if tiles_problem(width, height, rgb, "rows", rects, 0) is None:
                    save(shots, "m9-rows", shot, text)
                    print(f"{M9_CYCLE_BACKSLASH} {describe_rects(rects)}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EXIT))
                    phase = "m9-exit-2"
                time.sleep(0.1)
                continue
            # Each exit closes the focused first row; its focus passes to
            # the row that takes its place.
            if phase in ("m9-exit-2", "m9-exit-1"):
                rects = tiled_rects("rows", int(phase[-1]), width, height)
                if tiles_problem(width, height, rgb, "rows", rects, 0) is None \
                        and terminal_ready(decode_pane_rect(
                            width, height, rgb, pane_face(faces, large_at, rects[0]), rects[0])):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EXIT))
                    phase = "m9-exit-1" if phase == "m9-exit-2" else "m9-exit-0"
                time.sleep(0.1)
                continue
            if phase == "m9-exit-0":
                if shown_desktop(width, height, rgb) == 10 and desktop_is_empty(width, height, rgb):
                    save(shots, "m9-closed", shot, text)
                    print(M9_CLOSED)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(alt_desktop(1)))
                    phase = "chord-exit-three"
                time.sleep(0.1)
                continue
            if phase == "chord-exit-three":
                rects = tiled_rects("rows", 3, width, height)
                if shown_desktop(width, height, rgb) == 1 \
                        and tiles_problem(width, height, rgb, "rows", rects, 2) is None:
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EXIT))
                    phase = "chord-exit-two"
                time.sleep(0.1)
                continue
            if phase == "chord-exit-two":
                rects = tiled_rects("rows", 2, width, height)
                # The closed pane's focus passes to the pane before it.
                if tiles_problem(width, height, rgb, "rows", rects, 1) is None:
                    save(shots, "chord-exit-two", shot, text)
                    print(f"CHORD exit retiled two rows {describe_rects(rects)}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EXIT))
                    phase = "chord-exit-one"
                time.sleep(0.1)
                continue
            if phase == "chord-exit-one":
                rects = tiled_rects("rows", 1, width, height)
                if tiles_problem(width, height, rgb, "rows", rects, 0) is None \
                        and terminal_ready(lines):
                    save(shots, "chord-exit-one", shot, text)
                    print("CHORD exit retiled one pane filling the screen")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_GRAVE))
                    phase = "launcher-shown"
                time.sleep(0.1)
                continue
            if phase == "launcher-shown":
                if launcher_shown(width, height, rgb):
                    save(shots, "launcher", shot, text)
                    print("LAUNCHER Alt+` showed the launcher")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(LAUNCH_TERMINAL))
                    phase = "launcher-launched"
                time.sleep(0.1)
                continue
            if phase == "launcher-launched":
                rects = tiled_rects("rows", 2, width, height)
                new = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rects[1]), rects[1])
                if not launcher_shown(width, height, rgb) and terminal_ready(new) \
                        and tiles_problem(width, height, rgb, "rows", rects, 1) is None:
                    save(shots, "launcher-launched", shot, text)
                    print("LAUNCHER term + Enter ran Terminal in a new tiled pane")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EXIT))
                    phase = "launcher-exit"
                time.sleep(0.1)
                continue
            if phase == "launcher-exit":
                rects = tiled_rects("rows", 1, width, height)
                if tiles_problem(width, height, rgb, "rows", rects, 0) is None \
                        and terminal_ready(lines):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_GRAVE))
                    phase = "launcher-again"
                time.sleep(0.1)
                continue
            if phase == "launcher-again":
                if launcher_shown(width, height, rgb):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ESCAPE))
                    phase = "launcher-escape"
                time.sleep(0.1)
                continue
            if phase == "launcher-escape":
                if not launcher_shown(width, height, rgb) and terminal_ready(lines):
                    save(shots, "launcher-escape", shot, text)
                    print("LAUNCHER Escape put it away, the pane is whole")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_GRAVE))
                    phase = "find-shown"
                time.sleep(0.1)
                continue
            if phase == "find-shown":
                if launcher_shown(width, height, rgb):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(FIND_WAD))
                    phase_at = time.monotonic()
                    phase = "find-listed"
                time.sleep(0.1)
                continue
            if phase == "find-listed":
                waited = time.monotonic() - phase_at
                if tail is None:
                    listed = waited >= FIND_SETTLE_S
                else:
                    listed = any(FIND_LISTED.match(line) for _, line in tail.lines())
                if listed:
                    save(shots, "find-listed", shot, text)
                    print("FIND e1m1 listed DOOM's WAD in the launcher")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys("ret"))
                    open_at = phase_at = time.monotonic()
                    phase = "open-menu"
                elif waited >= FIND_TIMEOUT_S:
                    save(shots, "find-unlisted", shot, text)
                    why = "the launcher listed no file for e1m1: the file index did not answer"
                    break
                time.sleep(0.1)
                continue
            if phase == "open-menu":
                # The pane is tiled and starts DOOM, whose menu then covers
                # the desktop: no prompt, no launcher and no solid frame.
                if launcher_shown(width, height, rgb) or terminal_ready(lines) \
                        or frame_is_solid(width, height, rgb):
                    phase_at = time.monotonic()
                elif time.monotonic() - phase_at >= DOOM_MENU_SETTLE_S:
                    save(shots, "open-menu", shot, text)
                    print("OPEN Enter on e1m1.wad started DOOM")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(DOOM_NEW_GAME))
                    open_at = time.monotonic()
                    phase = "open-game"
                if phase == "open-menu" and time.monotonic() - open_at >= OPEN_TIMEOUT_S:
                    save(shots, "open-none", shot, text)
                    why = "Enter on the e1m1.wad row did not start DOOM"
                    break
                time.sleep(0.1)
                continue
            if phase == "open-game":
                if doom_bar_shown(width, height, rgb):
                    save(shots, "open-game", shot, text)
                    print("OPEN DOOM plays the WAD it was given: STBAR under the view")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    open_at = time.monotonic()
                    phase = "open-exit"
                elif time.monotonic() - open_at >= OPEN_TIMEOUT_S:
                    save(shots, "open-no-game", shot, text)
                    why = "DOOM opened from the launcher showed no game with the WAD's status bar"
                    break
                time.sleep(0.1)
                continue
            if phase == "open-exit":
                rects = tiled_rects("rows", 1, width, height)
                if terminal_ready(lines) and tiles_problem(width, height, rgb, "rows", rects, 0) is None:
                    save(shots, "open-exit", shot, text)
                    print("OPEN Ctrl-C ended DOOM and closed its pane")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(TAB_COMMAND))
                    phase = "tab-command"
                elif time.monotonic() - open_at >= OPEN_TIMEOUT_S:
                    save(shots, "open-stuck", shot, text)
                    why = "Ctrl-C did not end DOOM and give the desktop back its one pane"
                    break
                time.sleep(0.1)
                continue
            if phase == "tab-command":
                if ends_at_command(lines, TAB_COMMAND_TEXT):
                    save(shots, "tab-command", shot, text)
                    print("TAB completed a command")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    phase = "tab-command-clear"
                time.sleep(0.1)
                continue
            if phase == "tab-command-clear":
                if ends_at_bare_prompt(lines):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(TAB_PATH))
                    phase = "tab-path"
                time.sleep(0.1)
                continue
            if phase == "tab-path":
                if ends_at_command(lines, TAB_PATH_TEXT):
                    save(shots, "tab-path", shot, text)
                    print("TAB completed a path")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    phase = "tab-path-clear"
                time.sleep(0.1)
                continue
            if phase == "tab-path-clear":
                if ends_at_bare_prompt(lines):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_PREFIX))
                    phase = "echo-prefix"
                time.sleep(0.1)
                continue
            if phase == "echo-prefix":
                # The keys show before Enter: the shell's echo comes back
                # through the pty, not from the console's line discipline.
                if echo_started(lines):
                    save(shots, "echo-prefix", shot, text)
                    print("ECHO before Enter")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_REST))
                    phase = "echo"
                time.sleep(0.1)
                continue
            if phase == "idle-terminal":
                # sysrate runs in the background, its window opening after
                # dash has started and drawn, and writes its verdict to a
                # file the shell prints after dash quits.
                if terminal_ready(lines):
                    save(shots, phase, shot, text)
                    command = idle_command()
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(command)))
                    print(f"IDLE WINDOW {command}")
                    idle_started = time.monotonic()
                    phase = "idle-started"
                time.sleep(0.1)
                continue
            if phase == "idle-started":
                if job_prompt_back(lines, "sysrate --after"):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(DASH))
                    phase_at = time.monotonic()
                    phase = "idle-dash"
                time.sleep(0.1)
                continue
            if phase == "idle-dash":
                # dash's table up through the whole window, then q.
                verdict = dash_table_verdict(lines) if settled else None
                if verdict is not None and verdict[0] and not idle_table_seen:
                    save(shots, "idle-dash", shot, text)
                    idle_table_seen = True
                    if time.monotonic() - idle_started >= IDLE_AFTER_S:
                        why = (f"dash's table came up after sysrate's window opened "
                               f"({IDLE_AFTER_S} s): raise IDLE_AFTER_S")
                        break
                if idle_table_seen and time.monotonic() - idle_started >= IDLE_AFTER_S + IDLE_WINDOW_S + IDLE_MARGIN_S:
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(DASH_QUIT))
                    phase = "idle-quit"
                elif not idle_table_seen and time.monotonic() - phase_at >= DASH_DRAW_WAIT_S:
                    save(shots, "idle-dash", shot, text)
                    why = f"dash drew no process table within {DASH_DRAW_WAIT_S:.0f} s of `dash`"
                    break
                time.sleep(0.1)
                continue
            if phase == "idle-quit":
                if terminal_ready(lines) and dash_table_verdict(lines) is None:
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(f"cat {IDLE_OUT}")))
                    phase_at = time.monotonic()
                    phase = "idle-rate"
                time.sleep(0.1)
                continue
            if phase == "idle-rate":
                verdict_word = idle_verdict(lines) if settled else None
                if verdict_word is not None:
                    save(shots, phase, shot, text)
                    for rate in idle_rates(lines):
                        print(f"IDLE RATE {rate}")
                    for call in idle_syscalls(lines):
                        print(f"IDLE SYSCALL {call}")
                    if verdict_word == "OK":
                        print("IDLE BUDGET every process under its budget")
                        print("PASS")
                        rc = 0
                        why = "pass"
                    else:
                        why = f"an idle process is over its syscall budget: {idle_rates(lines)}"
                    break
                if time.monotonic() - phase_at >= IDLE_RESULT_WAIT_S:
                    save(shots, phase, shot, text)
                    why = f"sysrate's verdict was not in {IDLE_OUT} within {IDLE_RESULT_WAIT_S:.0f} s"
                    break
                time.sleep(0.1)
                continue
            # The pools at rest: two idle Stevens in two terminals and a
            # third terminal that reads /sys/pool, the first terminal's
            # reading before the Stevens the baseline.
            if phase == "pools-terminal":
                if terminal_ready(lines):
                    save(shots, phase, shot, text)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(POOLS_COMMAND)))
                    phase_at = time.monotonic()
                    phase = "pools-base"
                time.sleep(0.1)
                continue
            if phase == "pools-base":
                readings = pool_readings(lines) if settled else None
                if isinstance(readings, str):
                    save(shots, phase, shot, text)
                    why = f"the pools before the Stevens: {readings}"
                    break
                if readings is not None:
                    save(shots, phase, shot, text)
                    for name, used, cap in readings:
                        print(f"POOL-BASE {name} {used} {cap}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(POOLS_FIRST_STEVEN)))
                    phase_at = time.monotonic()
                    phase = "pools-steven-one"
                elif time.monotonic() - phase_at >= POOLS_SHOW_WAIT_S:
                    save(shots, phase, shot, text)
                    why = f"`{POOLS_COMMAND}` showed no pools within {POOLS_SHOW_WAIT_S:.0f} s"
                    break
                time.sleep(0.1)
                continue
            if phase in ("pools-steven-one", "pools-steven-two"):
                # The first steven fills the one tile; the second is the
                # right of two columns.
                if phase == "pools-steven-one":
                    pane, terminal = lines, 1
                else:
                    rect = tiled_rects("columns", 2, width, height)[1]
                    pane, terminal = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rect), rect), 2
                problem = steven_problem(pane)
                if problem is not None:
                    save(shots, phase, shot, text)
                    why = f"the steven in terminal {terminal}: {problem}"
                    break
                if any(shows_status(line, STEVEN_READY) for line in pane):
                    save(shots, phase, shot, text)
                    print(f"POOLS STEVEN {terminal} idle at its prompt")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_ENTER))
                    phase_at = time.monotonic()
                    phase = "pools-two" if terminal == 1 else "pools-three"
                elif time.monotonic() - phase_at >= STEVEN_UP_WAIT_S:
                    save(shots, phase, shot, text)
                    shown = " | ".join(line for line in pane[-4:] if line.strip())
                    why = (f"the steven in terminal {terminal} showed no `{STEVEN_READY}` within "
                           f"{STEVEN_UP_WAIT_S:.0f} s; the pane ends {shown}")
                    break
                time.sleep(0.2)
                continue
            if phase in ("pools-two", "pools-three"):
                # Alt+Enter splits the one tile into two columns, then the
                # selected right column again, as chord-two and chord-three.
                if phase == "pools-two":
                    rects, focused = tiled_rects("columns", 2, width, height), 1
                else:
                    rects, focused = split_right_rects(width, height), 2
                new = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rects[focused]), rects[focused])
                problem = tiles_problem(width, height, rgb, "columns", rects, focused)
                if problem is None and terminal_ready(new):
                    save(shots, phase, shot, text)
                    if phase == "pools-two":
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(POOLS_STEVEN)))
                        phase = "pools-steven-two"
                    else:
                        print(f"POOLS REST {POOLS_REST_S:.0f} s, three terminals {describe_rects(rects)}")
                        phase = "pools-rest"
                    phase_at = time.monotonic()
                elif time.monotonic() - phase_at >= POOLS_SHOW_WAIT_S:
                    save(shots, phase, shot, text)
                    why = (f"Alt+Enter gave no terminal {focused + 1} at a prompt in "
                           f"{describe_rects(rects)} within {POOLS_SHOW_WAIT_S:.0f} s: "
                           f"{problem or 'its pane shows no prompt'}")
                    break
                time.sleep(0.1)
                continue
            if phase == "pools-rest":
                if time.monotonic() - phase_at >= POOLS_REST_S:
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(POOLS_COMMAND)))
                    phase_at = time.monotonic()
                    phase = "pools-read"
                time.sleep(0.1)
                continue
            if phase in ("pools-read", "pools-ps"):
                rects = split_right_rects(width, height)
                panes = [decode_pane_rect(width, height, rgb, pane_face(faces, large_at, r), r) for r in rects]
                pane_settled = panes[2] == pools_pane
                pools_pane = panes[2]
                if phase == "pools-read":
                    readings = pool_readings(panes[2]) if pane_settled else None
                    if isinstance(readings, str):
                        save(shots, phase, shot, "\n".join(panes[2]))
                        why = f"the pools at rest: {readings}"
                        break
                    if readings is not None:
                        save(shots, phase, shot, "\n".join(panes[2]))
                        # A steven that left would make this a reading of
                        # something other than two Stevens at rest.
                        gone = [i + 1 for i in (0, 1) if terminal_ready(panes[i])]
                        if gone:
                            why = f"the steven in terminal {gone[0]} had exited when the pools were read"
                            break
                        for name, used, cap in readings:
                            print(f"POOL {name} {used} {cap}")
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(POOLS_PS)))
                        phase_at = time.monotonic()
                        phase = "pools-ps"
                    elif time.monotonic() - phase_at >= POOLS_SHOW_WAIT_S:
                        save(shots, phase, shot, "\n".join(panes[2]))
                        why = f"`{POOLS_COMMAND}` in terminal 3 showed no pools within {POOLS_SHOW_WAIT_S:.0f} s"
                        break
                    time.sleep(0.1)
                    continue
                rows = ps_rows(panes[2]) if pane_settled else None
                if rows is not None or time.monotonic() - phase_at >= POOLS_SHOW_WAIT_S:
                    save(shots, phase, shot, "\n".join(panes[2]))
                    if rows is None:
                        print(f"NOTE: `{POOLS_PS}` in terminal 3 showed no list under its heading "
                              f"within {POOLS_SHOW_WAIT_S:.0f} s (more rows than the pane?)")
                    for row in rows or []:
                        print(f"POOLS PS {row}")
                    print("PASS")
                    rc = 0
                    why = "pass"
                    break
                time.sleep(0.1)
                continue
            if phase == "dash-terminal":
                if terminal_ready(lines):
                    save(shots, "dash-terminal", shot, text)
                    print("DASH TERMINAL")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(DASH_BUSY)))
                    phase = "dash-busy"
                time.sleep(0.1)
                continue
            if phase == "dash-busy":
                # The busy process has started before dash does; with
                # --dash-net, rperf sends to the host through dash's life.
                if busy_started(lines):
                    save(shots, "dash-busy", shot, text)
                    print(f"DASH BUSY {DASH_BUSY}")
                    if args.dash_net is not None:
                        started = rperf_host_server(args.dash_net)
                        if started is None:
                            why = f"the host rperf {args.dash_net} did not listen"
                            break
                        rperf_server, port = started
                        sender = f"rperf -c 10.0.2.2 -p {port} -t {DASH_NET_SECONDS} &"
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(sender)))
                        print(f"DASH SENDING {sender}")
                        phase = "dash-sending"
                    else:
                        phase = "dash-start"
                time.sleep(0.1)
                continue
            if phase == "dash-sending":
                if job_prompt_back(lines, sender):
                    phase = "dash-start"
                time.sleep(0.1)
                continue
            if phase == "dash-start":
                fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(DASH))
                dash_typed_at = time.monotonic()
                phase_at = 0.0
                phase = "dash-table"
                continue
            if phase == "dash-table":
                # Each refresh clears the screen and draws it again, so only
                # a settled frame is judged, and the table must hold for
                # DASH_HOLD_S of refreshes. Within DASH_USAGE_WAIT_S the
                # busy process must show CPU (and, with --dash-net, rperf
                # NET): dash's first frame has no rates.
                verdict = dash_table_verdict(lines) if settled else None
                if phase_at == 0.0 and time.monotonic() - dash_typed_at >= DASH_DRAW_WAIT_S:
                    save(shots, "dash-table", shot, text)
                    shown = [line for line in lines if line.strip()][-6:]
                    why = (f"dash drew no process table within {DASH_DRAW_WAIT_S:.0f} s "
                           f"of `dash`; the screen ends {shown}")
                    break
                if verdict is not None:
                    ok, what = verdict
                    if not ok:
                        save(shots, "dash-table", shot, text)
                        why = f"dash's process table: {what}"
                        break
                    if dash_cpu_row is None:
                        dash_cpu_row = dash_usage_row(lines, DASH_BUSY_COMMAND, "CPU")
                        if dash_cpu_row is not None:
                            save(shots, "dash-cpu", shot, text)
                            print(f"DASH CPU {dash_cpu_row.strip()}")
                    if args.dash_net is not None and dash_net_row is None:
                        dash_net_row = dash_usage_row(lines, DASH_NET_COMMAND, "NET GB/s")
                        if dash_net_row is not None:
                            save(shots, "dash-net", shot, text)
                            print(f"DASH NET {dash_net_row.strip()}")
                    used = dash_cpu_row is not None and (
                        args.dash_net is None or dash_net_row is not None)
                    if phase_at == 0.0:
                        save(shots, "dash-first", shot, text)
                        dash_first = dash_table(lines)
                        phase_at = time.monotonic()
                    elif not used and time.monotonic() - phase_at >= DASH_USAGE_WAIT_S:
                        save(shots, "dash-table", shot, text)
                        missing = (f"no {DASH_BUSY_COMMAND} row showed CPU above 0%"
                                   if dash_cpu_row is None else
                                   f"no {DASH_NET_COMMAND} row showed NET above 0.00")
                        why = (f"dash's process table: {missing} within "
                               f"{DASH_USAGE_WAIT_S:.0f} s: {dash_table(lines)}")
                        if dash_table(lines) != dash_first:
                            break
                        for line in stall_report(qmp, args.kernel_elf, smp_cpus(args.qemu)):
                            print(f"DASH STALL {line}")
                        stall_why = why
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(DASH_QUIT))
                        phase_at = time.monotonic()
                        phase = "dash-stalled"
                    elif used and time.monotonic() - phase_at >= DASH_HOLD_S:
                        save(shots, "dash-table", shot, text)
                        print(f"DASH TABLE {what}")
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(DASH_QUIT))
                        phase = "dash-quit"
                time.sleep(0.1)
                continue
            if phase == "dash-stalled":
                waited = time.monotonic() - phase_at
                if terminal_ready(lines) and dash_table_verdict(lines) is None:
                    save(shots, "dash-stalled", shot, text)
                    why = dash_stall_why(stall_why, waited)
                    break
                if waited >= DASH_STALL_PROBE_S:
                    save(shots, "dash-stalled", shot, text)
                    why = dash_stall_why(stall_why, None)
                    break
                time.sleep(0.1)
                continue
            if phase == "dash-quit":
                if terminal_ready(lines) and dash_table_verdict(lines) is None:
                    save(shots, "dash-quit", shot, text)
                    print("DASH QUIT")
                    print("PASS")
                    rc = 0
                    why = "pass"
                    break
                time.sleep(0.1)
                continue
            if phase == "doom-terminal":
                if terminal_ready(lines):
                    save(shots, "doom-terminal", shot, text)
                    print("DOOM TERMINAL")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(DOOM))
                    phase_at = time.monotonic()
                    phase = "doom-menu"
                time.sleep(0.1)
                continue
            if phase == "doom-menu":
                # DOOM's menu covers the terminal: no prompt is drawn, and
                # the solid frame it shows while loading is not the menu.
                if terminal_ready(lines) or frame_is_solid(width, height, rgb):
                    phase_at = time.monotonic()
                elif time.monotonic() - phase_at >= DOOM_MENU_SETTLE_S:
                    save(shots, "doom-menu", shot, text)
                    menu_sig = frame_signature(width, height, rgb)
                    print("DOOM MENU")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(DOOM_NEW_GAME))
                    doom_sigs = {menu_sig}
                    phase = "doom-walk"
                time.sleep(0.1)
                continue
            if phase == "doom-walk":
                # The game, not the menu, before the walk starts the clock.
                if frame_signature(width, height, rgb) == menu_sig:
                    time.sleep(0.1)
                    continue
                held_s = hold_key(qmp, DOOM_WALK, DOOM_WALK_S)
                walk_held_s = held_s
                print(f"DOOM WALK held {DOOM_WALK} down for {held_s:.2f} s, one press and one release")
                phase_at = time.monotonic()
                phase = "doom-play"
                continue
            if phase == "doom-play":
                if terminal_ready(lines):
                    save(shots, "doom-gone", shot, text)
                    why = "DOOM left the frame before its game was seen"
                    break
                sig = frame_signature(width, height, rgb)
                if sig not in doom_sigs:
                    doom_sigs.add(sig)
                    save(shots, f"doom-frame-{len(doom_sigs) - 1}", shot, text)
                    if not doom_bar_seen and doom_bar_shown(width, height, rgb):
                        doom_bar_seen = True
                        print("DOOM BAR STBAR under the view")
                # The menu's own picture does not count: only a game frame
                # that keys turned is evidence the keys arrived.
                if len(doom_sigs) - 1 >= DOOM_FRAMES:
                    if not doom_bar_seen:
                        why = (f"no DOOM game frame of {len(doom_sigs) - 1} showed "
                               "the status bar under the view")
                        break
                    print(f"DOOM FRAMES {len(doom_sigs) - 1} distinct after NEW GAME")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    phase_at = time.monotonic()
                    phase = "doom-exit"
                    time.sleep(0.1)
                    continue
                if time.monotonic() - phase_at >= DOOM_PLAY_TIMEOUT_S:
                    why = (f"DOOM showed {len(doom_sigs) - 1} new frame(s) after "
                           f"NEW GAME and turning, under {DOOM_FRAMES}: its keys "
                           f"or its frames are not getting through")
                    break
                fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(DOOM_TURN))
                time.sleep(0.2)
                continue
            if phase == "doom-exit":
                if not terminal_ready(lines):
                    if time.monotonic() - phase_at >= DOOM_EXIT_TIMEOUT_S:
                        why = "Ctrl-C did not return DOOM to the shell"
                        break
                    time.sleep(0.1)
                    continue
                if not ends_at_bare_prompt(lines):
                    if time.monotonic() - phase_at >= DOOM_EXIT_TIMEOUT_S:
                        save(shots, "doom-leftover", shot, text)
                        why = ("no clean prompt came back after DOOM: the screen ends "
                               f"{[line for line in lines if line][-3:]}")
                        break
                    time.sleep(0.1)
                    continue
                phase_at = time.monotonic()
                phase = "doom-settle"
                time.sleep(0.1)
                continue
            if phase == "doom-settle":
                if not ends_at_bare_prompt(lines) or doom_leftovers(lines):
                    save(shots, "doom-leftover", shot, text)
                    why = ("keys meant for DOOM reached the terminal: "
                           f"{doom_leftovers(lines)}")
                    break
                if time.monotonic() - phase_at >= DOOM_EXIT_SETTLE_S:
                    save(shots, "doom-exit", shot, text)
                    print("DOOM EXIT Ctrl-C, the prompt is clean")
                    verdict = doom_walk_verdict(lines, walk_held_s)
                    if verdict is None:
                        why = "DOOM printed no `doom: played` line on quit"
                        break
                    ok, detail = verdict
                    if not ok:
                        why = f"DOOM PACE {detail}"
                        break
                    print(f"DOOM PACE {detail}")
                    fps = next((m for m in map(DOOM_FPS.search, lines) if m), None)
                    if fps is not None:
                        print(f"DOOM FPS {fps.group(2)} ({fps.group(1)} frames in play)")
                    print("PASS")
                    rc = 0
                    why = "pass"
                    break
                time.sleep(0.1)
                continue
            if phase == "vkgpu-terminal":
                if terminal_ready(lines):
                    save(shots, "vkgpu-terminal", shot, text)
                    print("VKGPU TERMINAL")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(VKGPU)))
                    phase_at = time.monotonic()
                    phase = "vkgpu-split"
                time.sleep(0.1)
                continue
            if phase == "vkgpu-split":
                pane = pane_rect("columns", 1, width, height)
                tile = gpu_tile(rgb, width, content_rect(pane))
                left = decode_pane(width, height, rgb, face, "columns", 0)
                device = next((line.strip() for line in left if VKGPU_DEVICE in line), None)
                if device is not None and gpu_drawn(tile):
                    save(shots, "vkgpu-split", shot, note)
                    print(f"VKGPU DEVICE {device}")
                    print(f"VKGPU SPLIT clear {tile[0]} colours {tile[1]}")
                    vk_spin_at = time.monotonic()
                    vk_spin_sig = tile[2]
                    phase_at = time.monotonic()
                    phase = "vkgpu-spin"
                elif time.monotonic() - phase_at >= VKGPU_TIMEOUT_S:
                    save(shots, "vkgpu-split", shot, note)
                    shown = " | ".join(line.strip() for line in left[-4:] if line.strip())
                    why = (f"`vkcube --gpu` showed no GPU cube within {VKGPU_TIMEOUT_S:.0f} s "
                           f"(tile clear {tile[0]}, colours {tile[1]}); the terminal ends {shown}")
                    break
                time.sleep(0.1)
                continue
            if phase == "vkgpu-spin":
                if time.monotonic() - vk_spin_at >= VK_SPIN_HOLD_S:
                    pane = pane_rect("columns", 1, width, height)
                    tile = gpu_tile(rgb, width, content_rect(pane))
                    if gpu_drawn(tile) and tile[2] != vk_spin_sig:
                        save(shots, "vkgpu-spin", shot, note)
                        print("VKGPU SPIN turned")
                        left, top, side = tile_square(content_rect(pane))
                        sharp = gpu_sharpness(rgb, width, (left, top, side, side))
                        if sharp is None or not gpu_sharp(sharp):
                            why = (f"the {side}-pixel GPU tile is a smaller frame scaled up: "
                                   f"colour changes at {sharp and sharp[0]} columns and "
                                   f"{sharp and sharp[1]} rows of the cube's "
                                   f"{sharp and sharp[2]}x{sharp and sharp[3]}, under "
                                   f"{VKGPU_SHARP_SHARE:.0%} of each")
                            break
                        print(f"VKGPU SHARP {side}-pixel tile: colour changes at {sharp[0]} columns "
                              f"and {sharp[1]} rows of the cube's {sharp[2]}x{sharp[3]}")
                        phase_at = time.monotonic()
                        vk_frames = vk_torn = vk_blank = vk_host = 0
                        phase = "vkgpu-rate"
                    elif time.monotonic() - phase_at >= VKGPU_TIMEOUT_S:
                        save(shots, "vkgpu-spin", shot, note)
                        why = f"the GPU cube did not change within {VKGPU_TIMEOUT_S:.0f} s"
                        break
                    vk_spin_at = time.monotonic()
                time.sleep(0.1)
                continue
            if phase == "vkgpu-rate":
                content = content_rect(pane_rect("columns", 1, width, height))
                vk_frames += 1
                vk_host += from_host
                stamps = frame_stamps(rgb, width, content)
                if not gpu_drawn(gpu_tile(rgb, width, content)) or stamps is None:
                    vk_blank += 1
                    if vk_blank <= 3:
                        save(shots, f"vkgpu-blank-{vk_blank}", shot, note)
                elif stamps[0] != stamps[1]:
                    vk_torn += 1
                    if vk_torn <= 3:
                        save(shots, f"vkgpu-torn-{vk_torn}", shot, note)
                if time.monotonic() - phase_at < VKGPU_RATE_S:
                    time.sleep(0.05)
                    continue
                rates = gpu_rates(tail.lines() if tail else [], phase_at)
                for fps, gap, drawn, shown in rates:
                    print(f"VKGPU RATE {fps:.1f} fps, worst gap {gap:.1f} ms, "
                          f"renderer {drawn:.1f} ms, show {shown:.1f} ms")
                print(f"VKGPU FRAMES {vk_frames} read ({vk_host} from the display, the rest from "
                      f"guest memory), {vk_torn} torn, {vk_blank} blank")
                slow = [r for r in rates if r[0] < VKGPU_MIN_FPS]
                if vk_torn or vk_blank:
                    why = f"{vk_torn} torn and {vk_blank} blank of {vk_frames} screens of the GPU tile"
                    break
                if not rates or slow:
                    why = (f"the guest tile ran under {VKGPU_MIN_FPS:.0f} fps: "
                           + (", ".join(f"{r[0]:.1f}" for r in rates) or "no rate line"))
                    break
                fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(VK_RESIZE))
                phase_at = time.monotonic()
                phase = "vkgpu-resized"
                continue
            if phase == "vkgpu-resized":
                pane = pane_rect("rows", 1, width, height)
                tile = gpu_tile(rgb, width, content_rect(pane))
                if gpu_drawn(tile):
                    save(shots, "vkgpu-resized", shot, note)
                    print(f"VKGPU RESIZED clear {tile[0]} colours {tile[1]}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    phase_at = time.monotonic()
                    phase = "vkgpu-closed"
                    continue
                if time.monotonic() - phase_at >= VKGPU_TIMEOUT_S:
                    save(shots, "vkgpu-resized", shot, note)
                    why = (f"after the resize key the stacked tile showed no GPU cube within "
                           f"{VKGPU_TIMEOUT_S:.0f} s (clear {tile[0]}, colours {tile[1]})")
                    break
                time.sleep(0.1)
                continue
            if phase == "vkgpu-closed":
                # The renderer is gone: rzsh closes its tile, and the pane is
                # one terminal tile with its prompt again.
                whole = content_rect(pane_rect("single", 0, width, height))
                tile = gpu_tile(rgb, width, whole)
                single = decode_pane(width, height, rgb, face, "single", 0)
                done = vk_end is None or vk_end[0] != "frames" or any(
                    VKGPU_FRAMES_LINE in line for line in single)
                if not gpu_drawn(tile) and terminal_ready(single) and done:
                    save(shots, f"vkgpu-closed-{vk_cycle}", shot, note)
                    print(f"VKGPU CLOSED {vkgpu_end_name(vk_end)}")
                    vk_alive_pane = "single"
                    vk_echoes += 1
                    fbcon_screen.send_keys(
                        qmp, fbcon_screen.parse_keys(typed_line(f"{VKGPU_ALIVE}{vk_echoes}")))
                    phase_at = time.monotonic()
                    phase = "vkgpu-alive"
                    continue
                if time.monotonic() - phase_at >= VKGPU_TIMEOUT_S:
                    save(shots, f"vkgpu-closed-{vk_cycle}", shot, note)
                    why = (f"the tile stayed up {VKGPU_TIMEOUT_S:.0f} s after "
                           f"{vkgpu_end_name(vk_end)} (clear {tile[0]}, colours {tile[1]}, "
                           f"renderer's frame count shown: {done})")
                    break
                time.sleep(0.1)
                continue
            if phase == "vkgpu-alive":
                # The session still draws the terminal: the echo comes back
                # under a fresh prompt.
                shown_lines = decode_pane(width, height, rgb, face, vk_alive_pane, 0)
                if (has_line(shown_lines, f"{VKGPU_ALIVE_MARK}{vk_echoes}")
                        and ends_at_bare_prompt(shown_lines)):
                    save(shots, f"vkgpu-alive-{vk_echoes}", shot, note)
                    if vk_alive_pane == "columns":
                        # The killed renderer's tile is still up: the shell closes it.
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(VKCUBE_OFF_LINE)))
                        vk_alive_pane = "single"
                        phase_at = time.monotonic()
                        phase = "vkgpu-closed"
                        continue
                    if vk_cycle >= len(VKGPU_ENDS):
                        print(f"VKGPU ALIVE after {vk_cycle + 1} closes, {vk_echoes + 1} echoes")
                        print("PASS")
                        rc = 0
                        why = "pass"
                        break
                    vk_end = VKGPU_ENDS[vk_cycle]
                    vk_cycle += 1
                    if vk_end[0] == "frames":
                        line = f"{VKGPU} --frames {VKGPU_FRAMES}"
                        phase = "vkgpu-closed"
                    elif vk_end[0] == "kill":
                        line = VKGPU_JOB
                        phase = "vkgpu-job"
                    elif vk_end[1] == "opening":
                        line = VKGPU
                        phase = "vkgpu-interrupt"
                    else:
                        line = VKGPU
                        phase = "vkgpu-reopen"
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(line)))
                    if vk_end[0] == "interrupt" and vk_end[1] == "opening":
                        vk_spin_at = time.monotonic()
                    phase_at = time.monotonic()
                    continue
                if time.monotonic() - phase_at >= VKGPU_TIMEOUT_S:
                    save(shots, f"vkgpu-alive-{vk_echoes}", shot, note)
                    shown = " | ".join(line.strip() for line in shown_lines[-4:] if line.strip())
                    why = (f"the session did not draw `{VKGPU_ALIVE}{vk_echoes}`'s echo within "
                           f"{VKGPU_TIMEOUT_S:.0f} s after {vkgpu_end_name(vk_end)}; "
                           f"the screen ends {shown}")
                    break
                time.sleep(0.1)
                continue
            if phase == "vkgpu-reopen":
                tile = gpu_tile(rgb, width, content_rect(pane_rect("columns", 1, width, height)))
                if gpu_drawn(tile):
                    vk_spin_at = time.monotonic()
                    phase_at = time.monotonic()
                    phase = "vkgpu-interrupt"
                    continue
                if time.monotonic() - phase_at >= VKGPU_TIMEOUT_S:
                    save(shots, f"vkgpu-reopen-{vk_cycle}", shot, note)
                    why = (f"`{VKGPU}` run {vk_cycle + 1} showed no GPU cube within "
                           f"{VKGPU_TIMEOUT_S:.0f} s (clear {tile[0]}, colours {tile[1]})")
                    break
                time.sleep(0.05)
                continue
            if phase == "vkgpu-interrupt":
                if time.monotonic() - vk_spin_at >= vk_end[2]:
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    phase_at = time.monotonic()
                    phase = "vkgpu-closed"
                    continue
                time.sleep(0.02)
                continue
            if phase == "vkgpu-job":
                # The renderer runs as a background job: its pid is on the
                # job notice, and the tile is its own once it shows a frame.
                if vk_job_pid is None:
                    for pane, index in (("single", 0), ("columns", 0)):
                        for shown_line in decode_pane(width, height, rgb, face, pane, index):
                            m = VKGPU_JOB_NOTICE.match(shown_line.strip())
                            if m:
                                vk_job_pid = int(m.group(1))
                tile = gpu_tile(rgb, width, content_rect(pane_rect("columns", 1, width, height)))
                if vk_job_pid is not None and gpu_drawn(tile):
                    save(shots, "vkgpu-job", shot, note)
                    fbcon_screen.send_keys(
                        qmp, fbcon_screen.parse_keys(typed_line(f"kill {vk_job_pid}")))
                    phase_at = time.monotonic()
                    phase = "vkgpu-killed"
                    continue
                if time.monotonic() - phase_at >= VKGPU_TIMEOUT_S:
                    save(shots, "vkgpu-job", shot, note)
                    why = (f"`{VKGPU_JOB}` showed no job pid ({vk_job_pid}) or no GPU cube "
                           f"within {VKGPU_TIMEOUT_S:.0f} s (clear {tile[0]}, colours {tile[1]})")
                    break
                time.sleep(0.1)
                continue
            if phase == "vkgpu-killed":
                # Nothing closes a killed job's tile: it keeps the last frame,
                # and the terminal beside it its prompt.
                left = decode_pane(width, height, rgb, face, "columns", 0)
                tile = gpu_tile(rgb, width, content_rect(pane_rect("columns", 1, width, height)))
                # The job's own lines may land after the prompt, so the
                # typed command can start a line of its own.
                killed = any(line.strip().endswith(f"kill {vk_job_pid}") for line in left)
                if killed and ends_at_bare_prompt(left):
                    if not gpu_drawn(tile):
                        save(shots, "vkgpu-killed", shot, note)
                        why = "the killed renderer's tile lost its last frame before it was closed"
                        break
                    save(shots, "vkgpu-killed", shot, note)
                    print(f"VKGPU KILLED pid {vk_job_pid}, its tile holds the last frame")
                    vk_alive_pane = "columns"
                    vk_echoes += 1
                    fbcon_screen.send_keys(
                        qmp, fbcon_screen.parse_keys(typed_line(f"{VKGPU_ALIVE}{vk_echoes}")))
                    phase_at = time.monotonic()
                    phase = "vkgpu-alive"
                    continue
                if time.monotonic() - phase_at >= VKGPU_TIMEOUT_S:
                    save(shots, "vkgpu-killed", shot, note)
                    shown = " | ".join(line.strip() for line in left[-4:] if line.strip())
                    why = (f"`kill {vk_job_pid}` gave no prompt back within "
                           f"{VKGPU_TIMEOUT_S:.0f} s; the terminal ends {shown}")
                    break
                time.sleep(0.1)
                continue
            if phase == "vulkan-terminal":
                if terminal_ready(lines):
                    save(shots, "vulkan-terminal", shot, text)
                    print("VULKAN TERMINAL")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(VULKAN_SWEEP)))
                    phase_at = time.monotonic()
                    phase = "vulkan-sweep"
                time.sleep(0.1)
                continue
            if phase == "vulkan-sweep":
                # The catalog scrolls past faster than the screen is read
                # whole, so the verdict is on every line seen.
                vulkan_seen.extend(line for line in lines if line not in vulkan_seen)
                verdict = sweep_verdict(vulkan_seen)
                if verdict is not None:
                    ok, line = verdict
                    save(shots, "vulkan-sweep", shot, text)
                    if not ok:
                        why = f"`{VULKAN_SWEEP}` in the Prism terminal: {line}"
                        break
                    print(f"VULKAN SWEEP {line}")
                    print(f"VULKAN SAMPLES {sum(1 for seen in vulkan_seen if seen.endswith(' pass'))} "
                          f"seen passing")
                    print("PASS")
                    rc = 0
                    why = "pass"
                    break
                if time.monotonic() - phase_at >= VULKAN_SWEEP_TIMEOUT_S:
                    save(shots, "vulkan-sweep", shot, text)
                    shown = " | ".join(line for line in lines[-4:] if line.strip())
                    why = (f"`{VULKAN_SWEEP}` did not finish within {VULKAN_SWEEP_TIMEOUT_S:.0f} s; "
                           f"the screen ends {shown}")
                    break
                time.sleep(0.5)
                continue
            if phase == "vkmem-terminal":
                if terminal_ready(lines):
                    save(shots, "vkmem-terminal", shot, text)
                    print("VKMEM TERMINAL")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(VKMEM_COMMAND)))
                    phase_at = time.monotonic()
                    phase = "vkmem-probe"
                time.sleep(0.1)
                continue
            if phase == "vkmem-probe":
                vkmem_seen.extend(line.strip() for line in lines
                                  if line.strip().startswith(VKMEM_PREFIX)
                                  and line.strip() not in vkmem_seen)
                verdict = memprobe_verdict(vkmem_seen)
                if verdict is not None:
                    save(shots, "vkmem-probe", shot, text)
                    for line in vkmem_seen:
                        print(line)
                    if not verdict:
                        why = f"`{VKMEM_COMMAND}` in the Prism terminal: {vkmem_seen[-1]}"
                        break
                    print("PASS")
                    rc = 0
                    why = "pass"
                    break
                if time.monotonic() - phase_at >= VKMEM_TIMEOUT_S:
                    save(shots, "vkmem-probe", shot, text)
                    for line in vkmem_seen:
                        print(line)
                    shown = " | ".join(line for line in lines[-4:] if line.strip())
                    why = (f"`{VKMEM_COMMAND}` did not finish within {VKMEM_TIMEOUT_S:.0f} s; "
                           f"the screen ends {shown}")
                    break
                time.sleep(0.5)
                continue
            if phase == "steven-terminal":
                if terminal_ready(lines):
                    save(shots, "steven-terminal", shot, text)
                    print("STEVEN TERMINAL")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(STEVEN_SESSION)))
                    phase_at = time.monotonic()
                    phase = "steven-session"
                time.sleep(0.1)
                continue
            if phase == "steven-session":
                if any(STEVEN_DONE in line for line in lines) and ends_at_bare_prompt(lines):
                    save(shots, "steven-session", shot, text)
                    problem = steven_cards_problem(lines)
                    if problem is not None:
                        why = f"the steven session's tool cards: {problem}"
                        break
                    took = time.monotonic() - phase_at
                    print(f"STEVEN SESSION skill, rz new, write, a failed build, edit, build, run in {took:.0f}s")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(STEVEN_RUN)))
                    phase_at = time.monotonic()
                    phase = "steven-run"
                elif time.monotonic() - phase_at >= args.steven_session_s:
                    save(shots, "steven-session", shot, text)
                    shown = " | ".join(line for line in lines[-6:] if line.strip())
                    why = (f"the steven session did not finish within {args.steven_session_s:.0f} s; "
                           f"the screen ends {shown}")
                    break
                time.sleep(0.5)
                continue
            if phase == "steven-run":
                if any(line.strip() == STEVEN_WEATHER for line in lines):
                    save(shots, "steven-run", shot, text)
                    print(f"STEVEN WEATHER {STEVEN_WEATHER}")
                    print("PASS")
                    rc = 0
                    why = "pass"
                    break
                if time.monotonic() - phase_at >= STEVEN_RUN_TIMEOUT_S:
                    save(shots, "steven-run", shot, text)
                    shown = " | ".join(line for line in lines[-4:] if line.strip())
                    why = f"the weather app printed no `{STEVEN_WEATHER}`; the screen ends {shown}"
                    break
                time.sleep(0.2)
                continue
            if phase == "build-terminal":
                if terminal_ready(lines):
                    save(shots, "build-terminal", shot, text)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(BUILD_COMMAND)))
                    build_at = time.monotonic()
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_ENTER))
                    phase = "build-second"
                time.sleep(0.1)
                continue
            if phase == "build-second":
                rects = tiled_rects("columns", 2, width, height)
                new = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rects[1]), rects[1])
                if tiles_problem(width, height, rgb, "columns", rects, 1) is None \
                        and terminal_ready(new) and time.monotonic() - build_at >= BUILD_SETTLE_S:
                    save(shots, "build-second", shot, text)
                    phase = "build-flick"
                time.sleep(0.1)
                continue
            if phase == "build-flick":
                rects = tiled_rects("columns", 2, width, height)
                flick_from = len(tail.lines())
                host_wait = QemuSampler(qemu.pid)
                flick_sends = flick(qmp, width, height, rects)
                phase_at = time.monotonic()
                phase = "build-flicked"
                continue
            if phase == "build-flicked":
                since = time.monotonic() - phase_at
                parts = flick_parts([line for _, line in tail.lines()[flick_from:]])
                if parts and since >= BUILD_REPORT_S:
                    host_wait.close()
                    flicks_until = time.monotonic()
                    # The arrow rests on the other pane, so the build's is clear.
                    rect = tiled_rects("columns", 2, width, height)[0]
                    ended = build_exit(decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rect), rect))
                    if ended is None:
                        flicked += 1
                        flicks_span += flicks_until - flick_sends[0]
                        flicks_held += host_wait.wait.held(flick_sends[0], flicks_until)
                    else:
                        print("BUILD FLICK not counted: the build ended before it did")
                        parts = []
                    held = flick_parts_held(parts, flick_sends, host_wait.wait)
                    for ((moves, frames, mean, slowest, over, budget), _), late_held in zip(parts, held):
                        build_flicks.append(((moves, frames, mean, slowest, over, budget), late_held))
                        print(f"BUILD FLICK {flicked}: {moves} moves, {frames} arrow frames, "
                              f"mean {mean}us, slowest {slowest}us, {over} over {budget}us")
                        print(flick_host_line(host_wait, flick_sends, late_held, budget))
                    if build_flicks_more(flicked, ended):
                        phase = "build-flick"
                        continue
                    save(shots, "build-flicks", shot, text)
                    placed = sum(r[1] for r, _ in build_flicks)
                    late = sum(r[4] for r, _ in build_flicks)
                    print(f"BUILD FLICKS {late} late of {placed} placements")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EXIT))
                    phase = "build-alone"
                elif since > FLICK_TIMEOUT_S:
                    host_wait.close()
                    save(shots, "build-flicked", shot, text)
                    why = "the session never reported a flick made during the build"
                    break
                time.sleep(0.1)
                continue
            if phase == "build-alone":
                if settled and not two_panes(width, height, rgb):
                    phase = "build-end"
                time.sleep(0.1)
                continue
            if phase == "build-end":
                status = build_exit(lines)
                if status is not None:
                    save(shots, "build-end", shot, text)
                    print(f"BUILD took {time.monotonic() - build_at:.0f}s, exit {status}")
                    unjudged = build_pace_unjudged(uses_kvm(args.qemu), flicks_held, flicks_span)
                    print("BUILD PACE judged" if unjudged is None else f"BUILD PACE not judged: {unjudged}")
                    problem = build_flicks_short(flicked)
                    if problem is None and unjudged is None:
                        problem = build_flicks_verdict(build_flicks)
                    if status != 0:
                        why = f"the guest's rz build exited {status}"
                    elif problem is not None:
                        why = problem
                    else:
                        print("PASS")
                        rc = 0
                        why = "pass"
                    break
                time.sleep(0.5)
                continue
            if phase == "panda-terminal":
                if terminal_ready(lines) and settled:
                    save(shots, "panda-terminal", shot, text)
                    print("PANDA TERMINAL")
                    panda_before = rgb
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PANDA))
                    phase_at = time.monotonic()
                    phase = "panda-up"
                time.sleep(0.1)
                continue
            if phase == "panda-up":
                # A `panda:` line before the start line is panda refusing to
                # start (no framebuffer, no shared frame, an asset).
                failed = next((line for line in lines
                               if line.startswith(("panda:", PANDA_START))), None)
                if failed is not None and not failed.startswith(PANDA_START):
                    save(shots, "panda-failed", shot, text)
                    why = f"panda did not start: {failed!r}"
                    break
                shown = panda_shown_percent(width, height, rgb)
                beside = decode_beside_panda(width, height, rgb, face)
                if shown >= PANDA_SHOWN_PERCENT and panda_rows_after_start(beside) is not None:
                    save(shots, "panda-up", shot, "\n".join(beside))
                    x, y, w, h = panda_window(width, height)
                    print(f"PANDA UP window {w}x{h} at {x},{y}, {shown:.0f}% the rendered "
                          f"frame ({renderer.frames} frame(s) rendered)")
                    sent = drag_across_panda(qmp, width, height)
                    print(f"PANDA DRAG {sent} pointer events across the window")
                    phase_at = time.monotonic()
                    phase = "panda-quiet"
                elif time.monotonic() - phase_at >= PANDA_UP_TIMEOUT_S:
                    save(shots, "panda-not-up", shot, text)
                    why = (f"panda's window is not up: {shown:.0f}% of the region is the "
                           f"rendered frame ({renderer.frames} frame(s) rendered)")
                    break
                time.sleep(0.1)
                continue
            if phase == "panda-quiet":
                if time.monotonic() - phase_at < PANDA_SETTLE_S or not settled:
                    time.sleep(0.1)
                    continue
                beside = decode_beside_panda(width, height, rgb, face)
                rows = panda_rows_after_start(beside)
                save(shots, "panda-quiet", shot, "\n".join(beside))
                if rows is None:
                    why = "panda's start line is gone from the terminal after the drag"
                    break
                if rows > PANDA_QUIET_ROWS:
                    why = (f"the drag left {rows} rows of text on panda's terminal, over "
                           f"{PANDA_QUIET_ROWS}: its pointer lines were echoed")
                    break
                shown = panda_shown_percent(width, height, rgb)
                if shown < PANDA_SHOWN_PERCENT:
                    why = f"the panda window went away during the drag ({shown:.0f}% shown)"
                    break
                print(f"PANDA QUIET {rows} rows after the start line (at most {PANDA_QUIET_ROWS})")
                fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PANDA_QUIT))
                phase_at = time.monotonic()
                phase = "panda-closed"
                time.sleep(0.1)
                continue
            if phase == "panda-closed":
                shown = panda_shown_percent(width, height, rgb)
                restored = panda_restored_percent(width, height, rgb, panda_before)
                end = next((m for m in map(PANDA_END.search, lines) if m), None)
                if (settled and panda_prompt_back(lines)
                        and restored >= PANDA_RESTORED_PERCENT):
                    save(shots, "panda-closed", shot, text)
                    pointer_lines, frames = int(end.group(1)), int(end.group(2))
                    if pointer_lines == 0:
                        why = "panda read no pointer line: the drag never reached it"
                        break
                    print(f"PANDA CLOSED {restored:.0f}% of the region as before panda, "
                          f"{shown:.0f}% the frame; panda read {pointer_lines} pointer "
                          f"lines and published {frames} frames")
                    print("PASS")
                    rc = 0
                    why = "pass"
                    break
                if time.monotonic() - phase_at >= PANDA_CLOSE_TIMEOUT_S:
                    save(shots, "panda-not-closed", shot, text)
                    why = (f"after q the panda window region is {restored:.0f}% as before "
                           f"panda and {shown:.0f}% the frame"
                           + ("" if end is not None else "; panda printed no closing line"))
                    break
                time.sleep(0.1)
                continue
            if phase == "vk-terminal":
                # The right password is the first thing typed at this login,
                # so a splash key that reached the field shows as a denial.
                if art.field_line(width, height, rgb, face) == art.k.denied:
                    save(shots, "vk-denied", shot, text)
                    why = "the password was denied: a key typed during the splash reached it"
                    break
                if terminal_ready(lines):
                    save(shots, "vk-terminal", shot, text)
                    print("VK TERMINAL")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(VKCUBE))
                    phase = "vk-split"
                time.sleep(0.1)
                continue
            if phase == "vk-split":
                pane = pane_rect("columns", 1, width, height)
                content = content_rect(pane)
                cube = cube_bounds(rgb, width, pane)
                left = decode_pane(width, height, rgb, face, "columns", 0)
                if cube is not None and cube_inside(cube, content) and terminal_ready(left):
                    save(shots, "vk-split", shot, note)
                    vk_columns_extent = max(cube[2] - cube[0], cube[3] - cube[1])
                    print(f"VK SPLIT cube {cube[2] - cube[0]}x{cube[3] - cube[1]}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(VK_RESIZE))
                    phase = "vk-resized"
                time.sleep(0.1)
                continue
            if phase == "vk-resized":
                pane = pane_rect("rows", 1, width, height)
                content = content_rect(pane)
                cube = cube_bounds(rgb, width, pane)
                left = decode_pane(width, height, rgb, face, "rows", 0)
                if cube is not None and cube_inside(cube, content) and terminal_ready(left):
                    extent = max(cube[2] - cube[0], cube[3] - cube[1])
                    if extent < int(vk_columns_extent * VK_EXTENT_RATIO):
                        save(shots, "vk-resized", shot, note)
                        print(f"VK RESIZED cube {cube[2] - cube[0]}x{cube[3] - cube[1]}")
                        vk_spin_at = time.monotonic()
                        vk_spin_sig = cube_signature(rgb, width, pane)
                        phase = "vk-spin"
                time.sleep(0.1)
                continue
            if phase == "vk-spin":
                if time.monotonic() - vk_spin_at >= VK_SPIN_HOLD_S:
                    pane = pane_rect("rows", 1, width, height)
                    sig = cube_signature(rgb, width, pane)
                    if sig != vk_spin_sig:
                        save(shots, "vk-spin", shot, note)
                        print("VK SPIN turned")
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(VK_CLOSE))
                        phase = "vk-closed"
                        continue
                    vk_spin_at = time.monotonic()
                time.sleep(0.1)
                continue
            if phase in ("vk-closed", "vk-off"):
                # One terminal tile with its prompt, and no face of the cube
                # anywhere on it.
                whole = pane_rect("single", 0, width, height)
                single = decode_pane(width, height, rgb, face, "single", 0)
                if cube_bounds(rgb, width, whole) is None and terminal_ready(single):
                    save(shots, phase, shot, note)
                    if phase == "vk-closed":
                        print("VK CLOSED by the close key")
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(VKCUBE))
                        phase = "vk-reopen"
                    else:
                        print("VK OFF by vkcube --off")
                        print("PASS")
                        rc = 0
                        why = "pass"
                        break
                time.sleep(0.1)
                continue
            if phase == "vk-reopen":
                pane = pane_rect("columns", 1, width, height)
                cube = cube_bounds(rgb, width, pane)
                if cube is not None and cube_inside(cube, content_rect(pane)):
                    save(shots, "vk-reopen", shot, note)
                    print("VK REOPENED")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(VKCUBE_OFF))
                    phase = "vk-off"
                time.sleep(0.1)
                continue
            if phase == "echo":
                if echo_done(lines) and settled:
                    problem = caret_problem(lines, caret_cells(width, height, rgb, face))
                    if problem is not None:
                        why = f"the caret left the prompt: {problem}"
                        break
                    save(shots, "echo", shot, text)
                    print("ECHO")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(MIDLINE))
                    phase = "midline"
                time.sleep(0.1)
                continue
            if phase == "midline":
                if has_line(lines, MIDLINE_OUTPUT) and terminal_ready(lines):
                    save(shots, "midline", shot, text)
                    print("MIDLINE insert at the caret")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CLEAR))
                    phase = "clear"
                time.sleep(0.1)
                continue
            if phase == "clear":
                if cleared(lines):
                    save(shots, "clear", shot, text)
                    print("CLEAR")
                    tool_index = 0
                    command, _ = SHELL_RUNS[tool_index]
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(typed_line(command)))
                    phase = "tool"
                time.sleep(0.1)
                continue
            if phase == "tool":
                command, head = SHELL_RUNS[tool_index]
                if output_shown(lines, head):
                    save(shots, f"tool-{tool_index}", shot, text)
                    print(f"TOOL {command}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CLEAR))
                    phase = "tool-clear"
                time.sleep(0.1)
                continue
            if phase == "tool-clear":
                if cleared(lines):
                    tool_index += 1
                    if tool_index < len(SHELL_RUNS):
                        command, _ = SHELL_RUNS[tool_index]
                        keys = typed_line(command)
                        phase = "tool"
                    else:
                        keys = NESTED
                        phase = "nested"
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(keys))
                time.sleep(0.1)
                continue
            if phase == "nested":
                if prism_frame.prism_frame(width, height, rgb):
                    save(shots, "nested-frame", shot, note)
                    print("NESTED frame")
                    nested_at = time.monotonic()
                    phase = "nested-hold"
                time.sleep(0.1)
                continue
            if phase == "nested-hold":
                # A client owns the frame. The session must leave it alone
                # until it has input; a repaint would put its text rows over
                # the triangle.
                if not top_is_the_client_background(width, height, rgb):
                    why = "the session painted over the client's frame"
                    break
                if time.monotonic() - nested_at >= NESTED_HOLD_S:
                    if not prism_frame.prism_frame(width, height, rgb):
                        why = "the client's frame left the screen"
                        break
                    save(shots, "nested-held", shot, note)
                    print("NESTED held")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(RESTORE))
                    phase = "nested-restore"
                time.sleep(0.1)
                continue
            if phase == "nested-restore":
                if terminal_ready(lines) and any(
                        line.startswith("[prism_demo]") for line in lines):
                    save(shots, "nested-restore", shot, text)
                    print("NESTED restored")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EDITOR))
                    phase = "editor"
                time.sleep(0.1)
                continue
            if phase == "editor":
                if editor_ready(lines):
                    save(shots, "editor", shot, text)
                    print("EDITOR")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EDITOR_QUIT))
                    phase = "editor-quit"
                time.sleep(0.1)
                continue
            if phase == "editor-quit":
                if lines_end_at_prompt(lines):
                    save(shots, "editor-quit", shot, text)
                    print("EDITOR QUIT")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(SLEEP_LINE))
                    phase = "sleep-typed"
                time.sleep(0.1)
                continue
            if phase == "sleep-typed":
                if ends_at_command(lines, SLEEP_TEXT):
                    save(shots, "sleep-typed", shot, text)
                    print("SLEEP typed")
                    prompt_base = bare_prompt_count(lines)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys("ret"))
                    ctrl_at = time.monotonic()
                    phase = "sleep-running"
                time.sleep(0.1)
                continue
            if phase == "sleep-running":
                # The command is on its pty. Ctrl-C must reach the slave's
                # line discipline and kill it, returning the prompt; resend
                # if a key landed before the command owned the pty.
                if bare_prompt_count(lines) > prompt_base:
                    save(shots, "ctrl-c", shot, text)
                    print("CTRL-C returned the prompt")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(UP))
                    phase = "history-up"
                elif time.monotonic() - ctrl_at >= CTRL_C_DELAY_S:
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    ctrl_at = time.monotonic()
                time.sleep(0.1)
                continue
            if phase == "history-up":
                # Up must recall the line just entered.
                if ends_at_command(lines, SLEEP_TEXT):
                    save(shots, "history-up", shot, text)
                    print("HISTORY Up recalled the last line")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    phase = "history-clear"
                time.sleep(0.1)
                continue
            if phase == "history-clear":
                if ends_at_bare_prompt(lines):
                    save(shots, "history-clear", shot, text)
                    print("HISTORY cleared")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CLEAR))
                    phase = "ping-clear"
                time.sleep(0.1)
                continue
            if phase == "ping-clear":
                # A clean screen, so a probe line can only be this ping's.
                if cleared(lines):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PING_LINE))
                    phase = "ping-typed"
                time.sleep(0.1)
                continue
            if phase == "ping-typed":
                if ping_probed(lines):
                    save(shots, "ping", shot, text)
                    print("PING running")
                    prompt_base = bare_prompt_count(lines)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    ctrl_at = time.monotonic()
                    phase = "ping-running"
                time.sleep(0.1)
                continue
            if phase == "ping-running":
                if bare_prompt_count(lines) > prompt_base:
                    save(shots, "ping-ctrl-c", shot, text)
                    print("CTRL-C stopped ping")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(NUMBERED))
                    phase = "numbered"
                elif time.monotonic() - ctrl_at >= PING_STOP_S:
                    save(shots, "ping-ctrl-c", shot, text)
                    why = f"one Ctrl-C did not stop ping within {PING_STOP_S}s"
                    break
                time.sleep(0.1)
                continue
            if phase == "numbered":
                if numbered_done(lines):
                    save(shots, "numbered", shot, text)
                    lowest_live = min(numbered_lines(lines))
                    print(f"NUMBERED lowest on screen: line {lowest_live}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(SCROLL_UP))
                    phase = "scrollback"
                time.sleep(0.1)
                continue
            earlier = scrolled_back(lines, lowest_live)
            if phase == "scrollback" and earlier is not None:
                save(shots, "scrollback", shot, text)
                print(f"SCROLLBACK line {earlier}")
                # Back to the live view, and a fresh line: the scroll keys
                # also reached the shell's editor.
                fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(SCROLL_DOWN))
                fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                phase = "logout-prompt"
                time.sleep(0.1)
                continue
            if phase == "logout-prompt":
                if ends_at_bare_prompt(lines) and args.long_line:
                    prompt = [line for line in lines if line][-1]
                    cols = grid_size(width, height, face[0], face[1])[0]
                    long_text = long_letters(cols, prompt_width(prompt) or 0)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(long_keys(long_text)))
                    phase = "long-typed"
                elif ends_at_bare_prompt(lines):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(LAST_EXIT))
                    empty_since = 0.0
                    phase = "last-exit"
                time.sleep(0.1)
                continue
            if phase == "long-typed":
                if long_line_shown(lines, long_text):
                    save(shots, "long-line", shot, text)
                    print("LONG LINE every letter on the rows it wraps to")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(LONG_EDIT))
                    long_text = LONG_INSERT + long_text
                    phase = "long-edited"
                time.sleep(0.1)
                continue
            if phase == "long-edited":
                if long_line_shown(lines, long_text):
                    save(shots, "long-edited", shot, text)
                    print("LONG LINE an insert in its first row redraws every row")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(LONG_RUN))
                    phase = "long-run"
                time.sleep(0.1)
                continue
            if phase == "long-run":
                if long_output_shown(lines, long_text):
                    save(shots, "long-output", shot, text)
                    print("LONG LINE echoed")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(LAST_EXIT))
                    empty_since = 0.0
                    phase = "last-exit"
                time.sleep(0.1)
                continue
            if phase == "last-exit":
                # The last terminal's exit closes its pane and not the
                # session: the empty desktop stays up, not the login.
                if art.login_frame(width, height, rgb, face):
                    why = "exit in the last terminal logged out"
                    break
                if settled and desktop_up(width, height, rgb):
                    if empty_since == 0.0:
                        empty_since = time.monotonic()
                    elif time.monotonic() - empty_since >= SESSION_KEPT_S:
                        save(shots, "last-exit", shot, note)
                        print("SESSION exit closed the last terminal, the desktop stays")
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_SHIFT_Q))
                        phase = "logout"
                else:
                    empty_since = 0.0
                time.sleep(0.1)
                continue
            if phase in ("logout", "relogin-settle", "relogin-denied"):
                # The greeter comes back as the art with its one field.
                field = art.field_line(width, height, rgb, face)
                on_login = art.login_frame(width, height, rgb, face)
                if phase == "logout" and on_login and field == art.k.placeholder:
                    save(shots, "logout", shot, field)
                    print("QUIT Alt+Shift+Q logged out")
                    print("LOGOUT the login came back")
                    login_settle_at = time.monotonic() + LOGIN_SETTLE_S
                    phase = "relogin-settle"
                elif phase == "relogin-settle":
                    # The same settle as the first login's, before its keys
                    # are timed: the field must stay clean.
                    if field != art.k.placeholder:
                        why = "the login did not stay clean after the logout"
                        break
                    if time.monotonic() >= login_settle_at:
                        late = type_timed(qmp, shots, art, face, WRONG, "relogin", key_budget, deadline, serial_log, qemu.pid)
                        if late is not None:
                            why = late
                            break
                        phase = "relogin-denied"
                elif phase == "relogin-denied" and on_login and field == art.k.denied:
                    save(shots, "relogin-denied", shot, field)
                    print("RELOGIN denied a wrong password")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                    phase, after_desktop = "desktop", "relogin"
                time.sleep(0.1)
                continue
            if phase == "relogin" and terminal_ready(lines):
                save(shots, "relogin", shot, text)
                print("RELOGIN terminal")
                print("PASS")
                rc = 0
                why = "pass"
                break
            time.sleep(0.15)
        if rc != 0 and shot.exists():
            width, height, rgb = fbcon_screen.read_ppm(shot.read_bytes())
            face = faces["LARGE" if width > large_at else "SMALL"]
            lines = decode(width, height, rgb, face)
            save(shots, "last", shot, sample_text(width, height, rgb) + "\n" + "\n".join(lines))
    except (OSError, ConnectionError, ValueError) as e:
        why = f"{type(e).__name__}: {e}"
    finally:
        timeline.enter("stop")
        if renderer is not None:
            renderer.stopping.set()
        if rperf_server is not None:
            rperf_server.kill()
            rperf_server.wait()
        qemu.kill()
        try:
            qemu.wait(timeout=5)
        except subprocess.TimeoutExpired:
            qemu.kill()
        if tail is not None:
            tail.close()
        if host_wait is not None:
            host_wait.close()
        if shot_memory is not None:
            if shot.exists():
                shutil.copyfile(shot, shots / "shot.ppm")
            shutil.rmtree(shot_memory, ignore_errors=True)
        print(timeline.report(shots))

    if rc != 0:
        print(f"FAIL: {why} (phase {phase})")
    return rc


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("watch")
    w.add_argument("--qmp", required=True)
    w.add_argument("--shots", required=True)
    w.add_argument("--timeout", type=float, default=300)
    w.add_argument("--key-budget-ms", type=float, default=None,
                   help="the login's key-to-frame budget (default 250 under "
                        "TCG, 100 under KVM)")
    w.add_argument(
        "--laptop",
        action="store_true",
        help="the laptop stick's scenario: log in, open one terminal on the "
             "wallpaper and run `echo hi` there",
    )
    w.add_argument(
        "--vkcube",
        action="store_true",
        help="the guest-surface scenario: vkcube splits the screen, the "
             "resize key moves the cube, the cube keeps spinning, and the "
             "close key and vkcube --off close it",
    )
    w.add_argument(
        "--doom",
        action="store_true",
        help="the fullscreen-client scenario: doom from the terminal takes "
             "the keyboard, NEW GAME draws frames that keys turn, and "
             "Ctrl-C returns to a clean prompt",
    )
    w.add_argument(
        "--dash",
        action="store_true",
        help="the monitor scenario: dash from the terminal draws its process "
             "table with every command readable at the COMMAND column across "
             "refreshes, /test/spin started first shows CPU above 0%%, and q "
             "returns to the prompt",
    )
    w.add_argument(
        "--long-line",
        action="store_true",
        help="after the scrollback, a command three rows long typed on the "
             "bottom row shows every letter, and so does its output",
    )
    w.add_argument(
        "--idle",
        action="store_true",
        help="the idle scenario: dash in one pane and /bin/sysrate in a "
             "second; every process stays under its syscall budget while "
             "nothing is typed",
    )
    w.add_argument(
        "--pools",
        action="store_true",
        help="the pools scenario: two idle interactive Stevens in two "
             "terminals, then /sys/pool read in a third at rest; prints "
             "`POOL <pool> <in use> <cap>` per pool",
    )
    w.add_argument(
        "--dash-net",
        metavar="HOST_RPERF",
        help="with --dash: run HOST_RPERF -s on the host, start the guest's "
             "rperf sending to it before dash, and require rperf's NET cell "
             "above 0.00 (opt-in: see DASH_NET_SECONDS)",
    )
    w.add_argument(
        "--vnc",
        metavar="SOCKET",
        help="read the screen over QEMU's VNC server at this unix socket: on a "
             "GL display it is what the display shows, where guest memory is "
             "the session's back buffer",
    )
    w.add_argument(
        "--vkcube-gpu",
        action="store_true",
        help="the GPU guest-tile scenario: `vkcube --gpu` in the terminal, on "
             "a Venus virtio-gpu, shows the host GPU's shaded cube in the "
             "guest tile, turning, and again after the resize key",
    )
    w.add_argument(
        "--vulkan-sweep",
        action="store_true",
        help="the GPU scenario: `vulkan-samples sweep` in the terminal, on a "
             "Venus virtio-gpu, must pass every sample",
    )
    w.add_argument(
        "--vulkan-memprobe",
        action="store_true",
        help="the GPU memory scenario: `vulkan-samples memprobe` in the "
             "terminal, on a Venus virtio-gpu, must read back every word the "
             "device wrote in every host-visible memory type",
    )
    w.add_argument(
        "--steven",
        action="store_true",
        help="the steven scenario: a scripted session in the terminal "
             "fetches a skill, makes the weather app with rz new, writes it, "
             "fails a build, fixes it, builds and runs it; the app, run "
             "again, prints the forwarded weather server's line",
    )
    w.add_argument(
        "--steven-session-s",
        type=float,
        default=900.0,
        help="with --steven: how long the session may take, the guest's "
             "first build of the app and the libraries it imports included",
    )
    w.add_argument(
        "--build",
        action="store_true",
        help="the build scenario: flick the pointer between two terminals "
             "while one of them builds steven with the guest's toolchain; "
             "the arrow must keep up and the build must exit 0. Needs the "
             "guest's COM1 on a file",
    )
    w.add_argument(
        "--panda",
        metavar="SHM",
        help="the panda-window scenario on a machine whose ivshmem window "
             "is the host file SHM: answer panda's requests with a solid "
             "frame, drag across its window, and require a quiet terminal "
             "and the window gone after q",
    )
    w.add_argument(
        "--ssh",
        nargs=2,
        metavar=("PORT", "USER"),
        help="the ssh scenario: run /bin/ssh in the prismterm against the "
             "boot test's hermetic sshd on 10.0.2.2, prove a command round "
             "trip, an interactive shell, then a refused login cancelled "
             "with Ctrl-C",
    )
    w.add_argument(
        "--ssh-pty",
        choices=("yes", "no"),
        default="yes",
        help="whether that sshd gives a session a pty (its PTY line): with "
             "yes the interactive shell must run on one",
    )
    w.add_argument("--lx-build", type=int, metavar="PORT",
                   help="clone from the LX HTTPS fixture and run make check in a Prism terminal")
    w.add_argument(
        "--ping",
        nargs=2,
        metavar=("NAME", "ADDR"),
        help="the lookup scenario: `ping -c 1 NAME` in the terminal must be "
             "answered from ADDR, the name resolved through resolvd",
    )
    w.add_argument(
        "--serial",
        help="the boot's serial log, where the ping scenario reads resolvd's "
             "lease line",
    )
    w.add_argument(
        "--home-persist",
        choices=("write", "read"),
        default=None,
        help="the /home persistence scenario (AGAST #6083): `write` logs in "
             "and redirects a token into a file under /home/harland, then "
             "times a 1 MiB save into /home and the keys typed while a small "
             "one saves in the background; `read` logs in and cats the token "
             "back, proving a second boot of the same disk sees the first "
             "boot's write",
    )
    w.add_argument(
        "--kernel-elf",
        help="the booted kernel's ELF: a stalled dash stage reads the "
             "kernel's interrupt and scheduler state at its symbols "
             "(harland tools/stall_dump.py)",
    )
    w.add_argument("qemu", nargs=argparse.REMAINDER)
    b = sub.add_parser("boot-times", help="print a serial log's BOOT line: "
                       "the firmware and loader's seconds, then the kernel's")
    b.add_argument("serial")
    args = ap.parse_args(argv)
    if args.cmd == "boot-times":
        times = boot_times(read_serial(args.serial))
        if times is None:
            print(f"BOOT no kernel timestamps in {args.serial}")
        else:
            print(f"BOOT firmware and loader {times[0]:.1f}s, kernel {times[1]:.1f}s")
        return 0
    if args.ping is not None and args.serial is None:
        ap.error("--ping needs --serial LOG")
    if args.qemu and args.qemu[0] == "--":
        args.qemu = args.qemu[1:]
    if not args.qemu:
        ap.error("watch needs -- QEMU ARGV")
    if args.build and serial_file(args.qemu) is None:
        ap.error("--build needs QEMU's -serial file:LOG")
    return watch(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
