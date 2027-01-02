#!/usr/bin/env python3
"""Drive the `mode=prism-v2` boot gate: greeter, login, a live shell in a
`prismterm` surface, and back to the greeter when the terminal exits.

`mode=prism-v2` runs the split session (`ARCHITECTURE_V2.md` §M1, §M2): init
starts `prismd` and `prism-session`; prism-session runs `prism-greeter` on
prismd, and once a password is accepted, the user's `prismterm`. This tool is
the gate's driver: it boots the image headless, reads prismd's ready line
from the serial log, types through QMP, and proves the result by decoding
the framebuffer, not by trusting a process's word.

  prism_m1.py watch --qmp SOCK --serial LOG --shots DIR --timeout S \
      -- QEMU ARGV...
  prism_m1.py apps [--parts "gpu edit music richtext tile launch shell logout"] \
      --bin-dir DIR --qmp SOCK --serial LOG --shots DIR --timeout S \
      -- QEMU ARGV...
  prism_m1.py linux --repository URL --package NAME --ungranted USER \
      --qmp SOCK --serial LOG --shots DIR --timeout S -- QEMU ARGV...

`linux` boots to the first prompt, as the account that logged in, then:

  CONFINED `ls /home` lists the login's own home and nothing else.
  CAPTURE `capture_check --once`: the login captures its own ping.
  TRACE   `strace -p` on a job of the terminal's shell prints its calls
          after the attach, to its Exit(0).
  ALPINE  `linux --root` makes the Alpine root in that home and shows ash's prompt.
  APK     `apk add NAME` from URL installs the package in that shell.
  RAN     the package runs there, and `exit` brings rzsh's prompt back.
  HOME    natively, the package's file is in the login's home.
  REFUSED `exit` logs out, and USER, an account with no grants whose
          password is its name, logs in: netd refuses it a capture and
          `linux` names the grant it lacks.

`apps` boots to the first prompt (READY .. JOB below) and runs its parts in
one login, each from a cleared terminal. `shell`:

  OUTSIDE calc started by a shell's child with the filesystem alone, so
          without the session's line, says it has no display, and prismd
          gets no connection.
  FORGE   a program of the session grants its own channel asking for it to
          be inherited, as the line is, and the kernel drops that right.
  PAIR    two calcs started at once each get a window of their own.
  APP     each Prism app staged in DIR (every program built from prism's
          display client, but NOT_SHELL_APPS), typed at the shell, opens a
          window on a connection prism-session made for a process of the
          session's job, and is closed again, but for STAYS_OPEN.
  APPS    all of them did.

`launch`:

  WM      the session started prism-wm, which claimed the chords and
          names the screen's size.
  LAUNCHER Alt+` puts the launcher up; `calc` and Enter ask the session
          for `launch calc` and take the launcher down.
  RESIDENT (before LAUNCHER) the launcher's surface is kept between
          shows: Alt+` shows it and a second Alt+` hides it; on each of
          RESIDENT_SHOWS later shows prism-wm commits its first frame some
          microseconds of its CPU after receiving the chord, and their
          median is within one frame (FRAME_US; every show's CPU and wall
          time is printed); a press outside the last hides it.
  FLOAT   calc's toplevel told its fixed size hint: prism-wm floats it
          framed, its title strip directly above it, prismd places it so
          the strip and calc are centred on the screen as one column, and
          calc is configured at exactly the size it fixed.
  CALC    12*3 and Enter in calc's window show 36.
  CLICK   the virtio tablet clicks C, 1, 2, ×, 3 and = at their buttons'
          centres (calc's placed rect and lib/view.ritz's grid, CalcPad):
          calc says each number, then 36.
  FOCUS   a click on the terminal beside calc takes the keyboard there:
          `echo clicked` shows in the terminal and calc says nothing.
  TITLE   prism-wm frames calc: its title strip, directly above calc,
          reads `Calculator` on the screen.
  CLOSE   a click on the strip's close button (where prism-wm says it
          is) asks calc to close: calc exits and the session reaps it,
          prism-wm takes the strip down, and neither calc nor its strip
          is on the screen any more.
  BACK    `echo closed` typed next shows in the terminal.
  VIEW    (first, from the shell's prompt) `imgview /share/imgview/gatea.png`
          typed at the shell asks the session to
          `open --with imgview` the file; the viewer the session starts
          shows the PNG (its pixels, counted
          on the screen), Right shows the folder's next file, a JPEG, and
          `=` zooms a step. Then each leg prints `VIEW <LEG>`: BMP (Right:
          a banded BMP larger than the screen, fitted, its corners' bands
          in place), GIF (Right: an animated GIF's frames shown 1, 2, 1, the
          status unchanged), PREVIOUS (Left: the BMP again), ROTATE (`r`:
          turned a quarter clockwise), PAN (`1`, Down, Right: the band at
          the canvas's centre is the one 40 pixels on, as imgview's engine
          pans), FIT (`0`: fitted, turned). Then the virtio tablet: CLICK
          (the toolbar's Next: the GIF, then Left: the BMP, upright), WHEEL
          (`1`, then two notches away from the user off the canvas's centre:
          156%, the source pixel under the pointer still there and every
          band where a zoom about it puts it), DRAG (`1`, then a press, a
          drag and a release: the bands moved by the drag), DOUBLE (a
          double-click: fitted). Each of these four leaves `gate: step VIEW
          <LEG>` in the serial log where it began. Escape quits it.
  CHORD   each M3 chord, typed once, reaches prism-wm once and does what
          it names: Alt+Enter and Alt+Shift+Enter add a terminal pane,
          Alt+Space and Alt+\\ cycle the layout, Alt+] Alt+[ Alt+Tab and
          Alt+Shift+Tab move the focus, Alt+Shift+[ and Alt+Shift+] move the
          focused pane, Alt+Up and Alt+Down focus the row above and below,
          Alt+Shift+Up and Alt+Shift+Down swap the focused row with them,
          Alt+2..Alt+0 show each empty desktop (the screen
          changes on the first) and Alt+1 brings desktop 1's panes back.
  SWITCH  Alt+2's carousel turn, judged by the time prismd lost between
          its composites (from the chord to the settled screen), not by
          the host's speed: over SWITCH_GAP_MAX_US a frame fails, and
          composites that alone use up the turn are INCONCLUSIVE.
  OVERLAY Alt+Space and Alt+\\ each put the new layout's name over the
          tiles, and it goes, leaving the tiles under it whole. A pane
          that has not drawn its first frame shows the wallpaper, so a
          frame without the name passes only once the tiles are whole.
  DOOM    Alt+`, `doom` and Enter ask the session for `launch doom`; its
          menu and then a game over the status bar are on the screen, and
          the menu's QUIT, from Escape, ends it.
  CHOOSE  Alt+` and `hello.txt` list /share/m6/hello.txt; Ctrl+Enter puts
          the "Open with" chooser up, Enter on its first row asks for `open
          --with buddhafinger`, and the window the session starts shows the
          file's first line in its own pixels. `:q` closes it.
  FIND    Alt+` and `e1m1` list DOOM's WAD, /share/doom/e1m1.wad, from
          prism-wm's file index (its line `prism-wm: launcher files for
          e1m1: N`, N > 0).
  OPEN    Enter on that row asks the session to `open /share/doom/e1m1.wad`;
          the session launches doom, the WAD's app, prismd connects it, and
          its game is over the WAD's own STBAR. The menu's QUIT ends it.
  RUN     Alt+`, `echo m6-ok` and Enter ask the session to run the line: a
          new terminal pane shows m6-ok and stays until a key is typed.

A failure in DOOM to RUN also names its step: `FAIL: M6 <STEP>`.

The part `edit`:

  OPEN    `prism-open /home/harland/native.txt` at the prompt asks the session to
          open the file; it launches buddhafinger, the file's app, which
          prismd connects beside the terminal.
  WINDOW  prismd makes (or the WM places) buddhafinger's toplevel, and the
          frame shows the editor drawn there in its own pixels: its message
          line naming the new file, decoded from inside the window's rect,
          not from a terminal's grid.
  SAVED   `i`, the text, Esc and `:wq` go to the window; the editor
          saves, quits and gives its connection back, and `cat` of the
          file at the prompt shows the text, so the keys reached the editor
          and not the shell.
  NOTE    the image's note, copied into /home, is found by Alt+` in
          prism-wm's file index and opened by Enter: a second buddhafinger
          window shows its first lines.
  CLICK   the virtio tablet clicks a word: the block cursor is on its first
          letter's cell and nowhere else.
  DRAG    a press, a drag along a line and a release select exactly the
          cells from the one to the other.
  WHEEL   two notches down show the lines two notches on, two up the first.
  FKEY    `:nmap <F5> G`, then F5: the note's last line is shown, the
          cursor on it.
  ARROWS  Shift+Down and Shift+Right move the cursor as the bare arrows do.
  TYPED   a click, `i`, text and Esc put the text in the clicked line, and
          `:w` says the file is written.
  HOLLOW  a click on the terminal leaves the editor's cursor a hollow
          outline on the same cell; `echo focused` goes to the terminal and
          changes nothing in the editor.
  FOCUSED a click back in the editor fills its cursor again, on the cell
          clicked.
  READ    `:q` quits (nothing is unsaved), the terminal shows the echo, and
          the guest's `sha256sum` of the file is that of the note with the
          typed text in its line.
  COPY    Ctrl+Shift+C in the terminal, showing one word and a prompt.
  PASTE   Alt+Enter adds a terminal; Ctrl+Shift+V there types the copied
          lines at its prompt and runs none of them.
  PUT     `"+p` puts the word in a new buddhafinger window.

Each of these steps leaves `gate: step NAME` in the serial log where it
began, and its failure names it.

`richtext`:

  RICHTEXT Alt+`, `richtext` and Enter have the session start the editor,
          whose window shows a blank page. The keys of richtext_keys.py
          compose a note in it, edit it, save it with Ctrl+S and close the
          window. The guest's sha256 of ~/Documents/Untitled.md is
          launcher_note.expected.md's.

`tile`:

  SPLIT   Alt+Enter splits the login's terminal into two columns and
          Alt+Shift+Enter splits the new one into two rows: three terminals,
          placed as those splits say.
  MODE    Alt+V: prism-wm is in resize mode and has the keys, and the border
          under the selected terminal's top edge is marked on the screen.
  RESIZE  Down moves that border down: both its tiles are placed again, one
          grown and one shrunk by the same amount, the column beside them is
          not, and the mark is drawn where the border now is.
  ARROW   Alt+Down, a chord outside the mode, moves it down again and leaves
          the selected terminal selected.
  LEAVE   Escape ends the mode and takes the mark off the screen; `echo
          kept` typed next shows in the selected terminal, whose prompt no
          key of the mode reached.
  CURSOR  the pointer moved onto the border is the up-down arrow.
  DRAG    a left press there, a move and the release put the border back
          where it was; the pointer moving on moves nothing, and the
          selected terminal is the same one.
  ONCE    prism-wm was sent each of the four chords once. `exit` then closes
          two of the terminals.

`logout`, from whatever desktop is up:

  CHORD   Alt+Enter opens another terminal, and Alt+Shift+Q has prism-wm
          ask the session to log out.
  LOGOUT to RELOGIN, as below: the greeter is back, every terminal and
          prism-wm are gone with the login's job, and a second login works.

Starts QEMU (adding `-qmp` and `-serial file:LOG`), then, in order:

  READY   prismd logs a line naming `prismd` and `ready` on the serial
          console. A line that merely mentions prismd (init's "starting
          prismd") is not it.
  SPLASH  the greeter's splash: the Indium art with its translucent bar.
  GREETER the login: the art with one empty field under the bar, asking for
          a name; harland is typed, and it asks for harland's password.
  KEYLAG  each key of the wrong password, struck one at a time, shows in
          the field within the key budget: the time from QMP send-key to
          the first screendump whose field differs. The budget is 250 ms
          under TCG and 100 ms under KVM (`--key-budget-ms` overrides it).
  DENIED  a wrong password leaves the login up, saying so in the field, no
          sooner than authd's REJECT_DELAY_MS after Enter.
  TERM    the right password brings prismterm's shell prompt: the
          greeter is gone and the user's terminal is what is on screen.
  JOB     authd started the login's session in a job of its own, and every
          process prism-session connected for it is inside that job.
  PWD     `pwd`, the terminal's first command, prints the login's home.
  TAB     `ec<TAB>` completes to `echo` (AGAST #5470's path, now through
          prismd's input routing rather than the console).
  ECHO    a completed command's output appears in the framebuffer.
  MOUNTS  `ls /` lists the way to the session's mounts and nothing else.
  CLEAR   `clear` leaves the screen blank but for one fresh prompt.
  COLOUR  `printf '\033[31mRED\033[0m\n'` draws RED in a red ink: the gate
          samples the glyph pixels of that row and requires red ones.
  GLASS   prismterm's translucent background shows the wallpaper: every
          blank cell is Theme.translucent()'s glass over the Indium
          wallpaper as prismd covers the screen with it (within 2 a
          channel), the darkest and lightest of them differ, and
          `printf '\033[44mBLUE\033[0m\n'`'s row, on a background of its
          own, is that blue, opaque.
  SWAP    `sleep 7001` in the shell has authd_swap_check, a service only
          this boot's image carries, swap authd for a build signed as
          authd's: the new authd takes up the one session, the seat
          connects to it as the seat it was, and the terminal takes keys.
          So the lock below is unlocked by an authd that never logged the
          session in. After it, a build that never says it is ready is
          aborted, and a rollback brings the first build back, which ends
          the session at LOGOUT.
  LOCK    `printf "\033]5466;$PRISM_CONTROL_TOKEN;lock\007"` in the shell
          asks the session to lock: prismd logs `locked`, prism-session
          starts an unlock prompt for the login's job, and after the lock
          prismd puts a connection on its secure layer, which owns the
          keyboard.
  NOLEAK  past the prompt's arm delay, `echo LEAKED` and Enter are typed:
          they go to the prompt, as a password, never to the terminal.
  WRONG   authd rejects that unlock of the job, no sooner than its
          REJECT_DELAY_MS, prism-session refuses it, prismd does not
          unlock, and LEAKED is not on screen.
  UNLOCK  the login's password: authd accepts, prismd and prism-session
          both log the unlock.
  NOLEAK  the terminal's prompt is back, `echo unlocked` prints `unlocked`,
          and LEAKED is nowhere on screen: no key typed while locked
          reached the terminal.
  DOOM   `prism-open /share/doom/e1m1.wad` in the shell: prism-open finds
          the WAD's app in the registry and asks for it through prismterm,
          quoting the token prismterm gave the shell; the session starts
          /bin/doom on the WAD, on a display connection of its own. The serial log must show the session's
          `launched doom` line, prismd's `connection N for pid P` for a new
          N (the pid the launched line names, when it names one), and DOOM's
          `doom: a Prism client` line.
  NEWGAME once DOOM's menu is up (not the terminal, not the solid frame it
          shows while loading), Enter picks NEW GAME and the frame changes
          from the menu to the game.
  WALK    Up goes down once through QMP input-send-event and comes up
          DOOM_WALK_S later, no press in between; the view must change.
  QUIT    Escape, Down, Enter: the menu's QUIT. DOOM's `doom: played ...`
          line must show 35 tics a second of play and a vanilla walk's
          distance for the tics it walked, each within 10%, and its
          `doom: showed N frames, F fps` line is printed.
  BACK    with DOOM gone the terminal's prompt is on screen again and
          `echo back` typed there prints `back`: focus returned to it.
  SECOND  `/bin/prismterm` typed at the shell opens a second terminal, on a
          connection prism-session made for a process of the session's
          job, and `exit` there closes it.
  LOGOUT  `exit` in the terminal ends the session and the greeter's login
          comes back, never the console's boot log.
  GONE    authd saw the first session's job end: every process in it has
          exited.
  SAMEPID one prismd served both logins: one ready line, one pid, and no
          "stopped" line.
  RELOGIN the right password opens a new terminal with a shell prompt, in a
          new job.

The part `gpu`:

  GPUGRANT `launch gpu-probe` through the session: the probe's submit with
          no GPU is EPERM, it asks the session for the GPU on its control
          line, the session grants it (the registry lists `gpu` for it),
          and the same submit reaches the device, whose response type is
          printed.
  GPUREFUSE `launch gpu-probe-plain`, the same program under an entry
          without `gpu`: the session refuses it, naming why, and its
          submit is still EPERM.
  GPUPANE `vulkan-samples run hello_triangle` typed at the shell: the
          program, which the session never launched, asks through
          prismterm (`gpu <pid>`), and the session grants it the GPU under
          the terminal's entry. This machine has no Venus, so the sample
          itself fails after the grant.

`update` boots to the first prompt, then installs a package of a service that
runs through the trusted prompt: UNASKED, TAMPERED, CANCEL, SWAP, INSTALL,
SECOND and, across a reboot, BOOT.

`rz-install` is one of four boots of the same root and storage disks,
named by --leg:

  install    `rz install hailer`, typed in a workspace in the home, builds
             the service of test/fixtures/hailer and raises the trusted
             prompt (INSTALL); once the password is given, svcd runs the new
             build in place of the image's (SWAP).
  kept       the system is the clone the install staged and it has the new
             build (BOOTED); `rz uninstall rzsh`, the image's own, is refused
             (REFUSED), and `rz install hailcat` is approved (INSTALL): the
             next `hailcat` is the new build, no longer the image's (LIVE).
  uninstall  hailcat still runs (RUNS). The launcher lists the two apps its package
             registers, by names nothing else on the system has: one shows
             its window (PANE), the other starts by its id (DIRECT).
             `rz uninstall hailcat` is approved (UNINSTALL), and the next
             `hailcat` is the image's again (REMOVED).
  gone       the system is the clone the uninstall staged, with the image's
             hailcat (GONE), and the launcher lists neither app (UNLISTED).

`develop` is one of four boots of the same root and storage disks, named by
--leg, with a clone of the monorepo in the home:

  edit       `rz package --describe` names the clone's commit, unedited
             (CLONE). Buddhafinger changes rzsh's version (EDIT); `rz build`
             builds it (BUILD), and the build says the new version while the
             path's rzsh says the old one (VERIFY). `rz install rzsh` is
             approved (INSTALL), and the path's rzsh is the new one at once
             (LIVE). deckard commits and pushes the edit (PUSH).
  installed  the login's shell is the new one (BOOTED). `rz uninstall rzsh` is
             approved (UNINSTALL), and the path's rzsh is the image's at once
             (BACK).
  removed    the login's shell is the image's (REMOVED). `update rollback` is
             approved (ROLLBACK), and changes nothing until the next boot
             (KEPT).
  restored   the login's shell is the new one again (RESTORED), and the clone
             still holds the edit (HOME).

`trust` boots to the first prompt, then trusts a developer's root through the
trusted prompt: STRANGER, TRUST and, across a reboot, BOOT, OTHER and LOCAL.

`elevate` boots to the first prompt (READY to JOB) and then, with
/bin/elevate-probe (prism's src/elevate_probe.ritz) as the program elevated:

  SWAP    `sleep 7001` has authd swapped under the session, as in `watch`:
          all that follows is asked of an authd that never logged it in.
  LOCK    the session locks and unlocks, as in `watch`.
  PLAIN   a command typed at the shell holds no POWER, and the kernel
          refuses its poweroff EPERM.
  PROMPT  `sudo --power -- elevate-probe holds`: prism-prompt is on
          prismd's secure layer over a dimmed screen, and Ctrl+Alt+Del
          raises it.
  WRONG   a command typed there is a wrong password: nothing is granted.
  GRANT   the login's password grants it: the command holds POWER.
  NOPASS  the program that command starts does not.
  REVOKE  the grant is revoked when the command exits.
  NOLEAK  what was typed at the prompt never reached the terminal.
  EXPIRE  `sudo --power --for N`: POWER is taken from the running command
          when its lease runs out.
  REFUSE  a request for a DISPLAY is refused `not-allowed`, and one for a
          kind the seat cannot grant `scope-unsupported`, with no prompt.
  COVER   an app that raises the prompt and then opens the newest surface,
          over the whole screen, stays under the scrim and the prompt, and
          gets none of the keys typed; Ctrl+Alt+Del twice cancels its
          request, and then the same surface fills the screen and gets the
          next key.
  LOG     the account's own elevation log holds these events.
  PHRASE  `phrase` in the terminal refuses a wrong password, and with the
          right one replaces the personal phrase; after a logout and a login
          the prompt shows the new one in place of the account's first.
  POWEROFF `sudo --power -- elevate-probe poweroff` ends the machine.

`vkcube-gpu` boots the split session on the Venus machine, its screen read
over VNC (`--vnc`: a GL display's screendump has no surface), logs in
without the timed legs `watch` proves, and then:

  VKWIN DEVICE `vkcube --gpu` in the terminal: prism-session launched
          /bin/vkcube, which names its Venus device and its window's size.
  VKWIN PLACED prism-wm floated the window at that size.
  VKWIN DRAWN the window shows Venus's clear colour and a shaded face (more
          colours than the session's flat rasterizer draws).
  VKWIN SPIN two frames of the window differ.
  VKWIN SHARP the window's colour changes at more columns and more rows than
          a 128-pixel frame scaled up can (its changes fall only on its
          127 block edges): it is drawn at its own size.
  VKWIN FRAMES for VKGPU_RATE_S every screen read shows the cube (none
          blank) from one frame (none torn: both stamped corners agree).
  VKWIN RATE vkcube's own `vkcube: window ... fps` lines reach VKGPU_MIN_FPS.
  VKWIN CLOSED the window's close button ends vkcube, which says how many
          frames prismd sampled, and the session reaps it.

The boot ends with prism_session.py's `TIMELINE` line: each wait is a
phase, named as its failure would name it.

`prism_m1.py selftest` exercises the ready-line parser, the PPM
readback/decoder, the text and colour assertions, the apps on the image,
the launch and connection parsers, the lock and unlock parsers, the
elevation log's and the key encoder without a guest; test_prism_boot.sh runs it before the
live boot.

Exit: 0 pass (watch or selftest); 1 a phase failed or QEMU exited; 3 a
required tool could not be started (a SETUP ERROR, as the boot scripts).
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import math
import re
import statistics
import string
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FBCON_TOOLS = HERE.parents[1] / "harland" / "tools"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(FBCON_TOOLS))
sys.path.insert(0, str(ROOT / "projects" / "imgview" / "tools"))
sys.path.insert(0, str(ROOT / "projects" / "richtext" / "tools"))

import channel_fixture  # noqa: E402  (the channel the guest follows)
import editor_screen  # noqa: E402  (buddhafinger's cells, cursor and selection)
import fbcon_screen  # noqa: E402  (QMP, PPM, send-key)
import make_gate_fixtures as gate  # noqa: E402  (the viewer gate's pictures)
import prism_art  # noqa: E402  (the bar's blend)
import prism_session  # noqa: E402  (font faces and the text decoder)
import richtext_keys  # noqa: E402  (the note typed into the editor)
import vnc_screen  # noqa: E402  (a GL display's screen, read over VNC)
from prism_session import (  # noqa: E402  (the login's key-to-frame budget)
    KEY_BUDGET_KVM_MS, KEY_BUDGET_TCG_MS, KEY_SHOW_TIMEOUT_S,
    FieldProbe, key_budget_ms, key_tokens, keylag_verdict, uses_kvm,
)
from prism_session import (  # noqa: E402  (the DOOM scenario's keys and verdict)
    DOOM_FPS, DOOM_MENU_SETTLE_S, DOOM_NEW_GAME, DOOM_REPORT, DOOM_WALK, DOOM_WALK_S,
    doom_walk_verdict, frame_is_solid, frame_signature, hold_key,
)
from prism_session import is_prompt, prompt_command, starts_with_prompt  # noqa: E402  (rzsh's prompt)

EXIT_FAIL = 1
EXIT_SETUP = 3
POLL_S = 0.2

# authd answers a wrong password no sooner than REJECT_DELAY_MS, read from
# its source so the two cannot drift.
AUTHD_SRC = Path(__file__).resolve().parents[2] / "authd" / "lib" / "authd.ritz"


def _authd_reject_delay_ms(src: Path = AUTHD_SRC) -> int:
    m = re.search(r"^pub const REJECT_DELAY_MS: i64 = (\d+)$", src.read_text(), re.M)
    if m is None:
        raise SystemExit(f"no REJECT_DELAY_MS in {src}")
    return int(m.group(1))


AUTHD_REJECT_DELAY_MS = _authd_reject_delay_ms()

# A home's move into its dataset is a rename of its files, so it is quick on
# the guest's clock, which a loaded host stretches least: a move that copies
# the home's bytes fails here. The prompt comes soon after it on the host's.
# The greeter itself waits for authd however long a login takes.
HOME_MOVE_MAX_MS = 7_500
HOME_MOVE_BOUND_S = 20.0
# What the greeter says when a login fails it (prism greeter/app.ritz, PortError).
GREETER_GAVE_UP = re.compile(
    r"prism-greeter: (?:authd did not answer|the login channel is closed"
    r"|the login request was not sent)")
_HOME_MOVED = re.compile(
    r"kfs: (/home/[^:\s]+): its own dataset now, (\d+) files moved in, (\d+) ms")


@dataclass(frozen=True)
class HomeMoved:
    files: int
    ms: int


def home_moved(text: str, home: str) -> HomeMoved | None:
    """How many files kfs says moved into `home`'s dataset in `text`, and
    how long the unlock that moved them took; None when it says nothing of
    `home`."""
    for m in _HOME_MOVED.finditer(text):
        if m.group(1) == home:
            return HomeMoved(int(m.group(2)), int(m.group(3)))
    return None

Rgb = tuple[int, int, int]

# prismterm's glass. Theme.terminal() is Theme.translucent()
# (projects/prism/src/term/render.ritz): its background is the palette's
# TERM_BACKGROUND at the theme's GLASS_ALPHA, premultiplied, and prismd
# blends it over the wallpaper it covers the screen with (prismd/scene.ritz).
# Ink and a cell that names its own background are opaque. The constants are
# read from the Ritz sources so the gate and the terminal cannot drift.
TERM_THEME_SRC = ROOT / "projects" / "prism" / "src" / "term" / "theme.ritz"
GLASS_TOLERANCE = prism_session.PAPER_TOLERANCE
# Two places show different wallpaper through the glass when a channel of
# their colours differs by more than the tolerance allows either way.
GLASS_APART = 2 * GLASS_TOLERANCE + 1
# The row the gate prints on a background of its own: ANSI blue.
PAPER_SGR = 44
PAPER_TEXT = "BLUE"
PAPER_PRINTF = f"printf '\\033[{PAPER_SGR}m{PAPER_TEXT}\\033[0m\\n'"


def _glass_alpha(src: Path = TERM_THEME_SRC) -> int:
    m = re.search(r"^pub const GLASS_ALPHA: u8 = (0x[0-9A-Fa-f]+|\d+)$", src.read_text(), re.M)
    if m is None:
        raise SystemExit(f"no GLASS_ALPHA in {src}")
    return int(m.group(1), 0)


def _ansi_16(src: Path = prism_session.PALETTE_SRC) -> list[Rgb]:
    m = re.search(r"pub const TERM_ANSI_16: \[16\]u32 = \[(.*?)\]", src.read_text(), re.S)
    words = [] if m is None else re.findall(r"0x([0-9A-Fa-f]{6})\b", m.group(1))
    if len(words) != 16:
        raise SystemExit(f"no 16-colour TERM_ANSI_16 in {src}")
    return [(int(w[0:2], 16), int(w[2:4], 16), int(w[4:6], 16)) for w in words]


GLASS_ALPHA = _glass_alpha()
TERM_BACKGROUND = prism_session.colour_const("TERM_BACKGROUND", prism_session.PALETTE_SRC.read_text())
PAPER_RGB = _ansi_16()[PAPER_SGR - 40]


def _div255(n: int) -> int:
    """n / 255, rounded to nearest."""
    return (n + 127) // 255


def glass_word() -> int:
    """Theme.translucent()'s background as prismterm's buffer stores it:
    premultiplied RGBA8888, red in the low byte, alpha in the high."""
    r, g, b = (_div255(c * GLASS_ALPHA) for c in TERM_BACKGROUND)
    return (GLASS_ALPHA << 24) | (b << 16) | (g << 8) | r


def glass_over(wall: Rgb) -> Rgb:
    """The glass over the opaque wallpaper pixel `wall`: each channel the
    glass's own plus the wallpaper's at (255 - alpha) / 255."""
    word = glass_word()
    glass = (word & 0xFF, (word >> 8) & 0xFF, (word >> 16) & 0xFF)
    keep = 255 - (word >> 24)
    r, g, b = (min(c + _div255(w * keep), 255) for c, w in zip(glass, wall))
    return r, g, b


_GLASS_PAPERS: dict[tuple[int, int], bytes] = {}


@functools.cache
def _wallpaper() -> "prism_art.Picture":
    return prism_art.load_picture(prism_art.WALLPAPER_PNG)


def glass_paper(width: int, height: int) -> bytes:
    """What a blank prismterm cell shows at each pixel of a width-by-height
    screen, as RGB: the glass over the wallpaper covering the screen."""
    key = (width, height)
    if key not in _GLASS_PAPERS:
        pic = _wallpaper()
        cover = prism_art.Cover.new(pic.width, pic.height, width, height)
        out = bytearray(width * height * 3)
        seen: dict[Rgb, Rgb] = {}
        at = 0
        for y in range(height):
            for x in range(width):
                wall = cover.sample(pic, x, y)
                shown = seen.get(wall)
                if shown is None:
                    shown = seen[wall] = glass_over(wall)
                out[at:at + 3] = bytes(shown)
                at += 3
        _GLASS_PAPERS[key] = bytes(out)
    return _GLASS_PAPERS[key]


def wallpaper_at(width: int, height: int, x: int, y: int) -> Rgb:
    """The bare wallpaper at (x, y) of a width-by-height screen: what shows
    where no surface is drawn."""
    pic = _wallpaper()
    return prism_art.Cover.new(pic.width, pic.height, width, height).sample(pic, x, y)


def near(got: Rgb, want: Rgb, tolerance: int) -> bool:
    return all(abs(g - w) <= tolerance for g, w in zip(got, want))


def _rgb_at(rgb: bytes, width: int, x: int, y: int) -> Rgb:
    i = (y * width + x) * 3
    return rgb[i], rgb[i + 1], rgb[i + 2]

_READY = re.compile(r"^.*prismd: ready\b.*$", re.MULTILINE)


def parse_ready(text: str) -> str | None:
    """prismd's own ready line in a serial transcript, or None. init's lines
    about it ("prismd exited 1 before it was ready") are not it."""
    found = _READY.search(text)
    return found.group(0) if found else None


# init's last word on a split session that ended (init_split.ritz): no
# greeter or prism-wm comes after it.
SESSION_FAILED = "[init_prism] the split session failed"


def session_failure(text: str) -> str | None:
    """What a serial transcript says of a split session init gave up on: its
    `prismd:` and `[init_prism]` lines up to that. None while it lives."""
    before, failed, _ = text.partition(SESSION_FAILED)
    if not failed:
        return None
    told = [line.strip() for line in before.splitlines() if line.startswith(("prismd:", "[init_prism]"))]
    return "; ".join(told + [SESSION_FAILED])


# prismd's ready line names its own pid: `prismd: ready, seat seat0, pid N`.
_READY_PID = re.compile(r"prismd: ready\b.*\bpid (\d+)")


def prismd_pids(text: str) -> list[str]:
    """The pid each prismd ready line names, in order."""
    return [m.group(1) for m in _READY_PID.finditer(text)]


def one_prismd(text: str) -> str | None:
    """The pid of the one prismd that served the whole boot: exactly one
    ready line, naming a pid, and no prismd that stopped. None otherwise."""
    pids = prismd_pids(text)
    if len(pids) != 1 or "prismd: stopped" in text:
        return None
    return pids[0]


# How a display client with neither a grant nor a session's line says so.
NO_GRANT_PREFIX = "no display:"


# The registry's app for a WAD, and the shell line that opens one in it.
DOOM_APP = "doom"
DOOM_WAD = "/share/doom/e1m1.wad"
DOOM_OPEN = f"prism-open {DOOM_WAD}"
# The shell's request that the session lock, through prismterm's private OSC.
# rzsh expands $PRISM_CONTROL_TOKEN inside double quotes and leaves `\0`
# for printf.
LOCK_COMMAND = 'printf "\\033]5466;$PRISM_CONTROL_TOKEN;lock\\007"'
# DOOM's own line once prismd took its fullscreen surface.
DOOM_CLIENT_LINE = "doom: a Prism client"
# The menu's QUIT from play: Escape brings the menu up on NEW GAME, Down
# moves to QUIT, Enter picks it.
DOOM_QUIT_MENU = "esc down ret"
# How long DOOM may take to print its report after the menu's QUIT.
DOOM_QUIT_TIMEOUT_S = 15.0
# How long a released walk takes to coast to a stop: friction keeps
# DOOM_FRICTION of the momentum each tic, so after this many seconds less
# than one part in a thousand is left, well inside DOOM_WALK_TOLERANCE.
DOOM_COAST_S = math.log(0.001) / math.log(prism_session.DOOM_FRICTION) / prism_session.DOOM_TICRATE
BACK_COMMAND = "echo back"
BACK_TEXT = "back"

# The session's line for a program it started: `session: launched doom,
# pid 42`. The name may be the registry id or the binary's path; the pid is
# optional.
_LAUNCHED = re.compile(r"(?<![\w-])session: launched ([\w./-]+)")
# The login's session process, in its job; each of its processes prism-session
# connected, by pid and job; and authd's word that a session's job ended.
_SESSION_JOB = re.compile(r"(?<![\w-])session: job (\d+) prism")
_CONNECTED = re.compile(r"prism-session: pid (\d+) of job (\d+) connected")
_REFUSED = re.compile(r"prism-session: no connection for pid (\d+) of job (\d+)")
_JOB_ENDED = re.compile(r"authd: session job (\d+) ended")
_PID = re.compile(r"\bpid (\d+)")
# prismd's line for each connection it attaches.
_CONNECTION = re.compile(r"prismd: connection (\d+) for pid (\d+)")


# prism-wm's start (the screen it lays out), its float of a hinted
# toplevel, prismd's place of it, and calc's report of the size it was given
# beside the size it fixed (calc lib/report.ritz).
_WM_UP = re.compile(r"prism-wm: up on a (\d+)x(\d+) screen")
_FLOATS = re.compile(r"prism-wm: floats surface (\d+) of (\d+) at (-?\d+),(-?\d+) (\d+)x(\d+)")
_PLACED = re.compile(r"prismd: placed surface (\d+) of (\d+) at (-?\d+),(-?\d+) (\d+)x(\d+)")
# prism-wm's frame round a floated toplevel: its title and its strip's rect,
# and where the strip's close button is on the screen.
_FRAMES = re.compile(
    r'prism-wm: frames surface (\d+) of (\d+) "(.*)" with strip (\d+) at (-?\d+),(-?\d+) (\d+)x(\d+)')
_CLOSES_AT = re.compile(r"prism-wm: surface (\d+) of (\d+) closes at (-?\d+),(-?\d+)")
_CALC_WINDOW = re.compile(r"calc: window (\d+)x(\d+), fixed (\d+)x(\d+)")
# The launcher's keys and lines, and calc's.
LAUNCHER_CHORD = "alt-grave_accent"
LAUNCHER_UP = "prism-wm: the launcher is up"
SESSION_ASKED = "prism-wm: asked the session: "
LAUNCHER_DOWN = "prism-wm: the launcher is down"
# The launcher's first frame after a show: prism-wm's time from the chord to
# the commit, on the clock and on its CPU clock. One frame at 60 Hz.
_LAUNCHER_FRAME = re.compile(
    r"prism-wm: the launcher's frame committed (\d+) us after Alt\+`, (\d+) us of them on a CPU")
FRAME_US = 16_667
# How many shows of the kept launcher RESIDENT times. The median of their
# CPU times is held to one frame: a host busy enough to stall the guest
# stretches the wall clock, which is printed, but not prism-wm's CPU clock
# (the kernel leaves KVM's steal out of it), and the median leaves out a
# show or two that met a cold cache or a busy sibling thread.
RESIDENT_SHOWS = 5
POPUP_PRESSED_OUT = "prismd: a press outside popup"
# A corner the centred launcher does not cover.
OUTSIDE_LAUNCHER = (4, 4)
CALC_APP = "calc"
CALC_ASKED = "prism-wm: asked the session: launch calc"
CALC_READY = "calc: shows 0"
CALC_SUM = "1 2 shift-8 3 ret"
CALC_ANSWER = "calc: shows 36"
# The image viewer, typed at the shell: it holds no display there, so it
# asks the session, over the control endpoint the terminal was spawned
# with, to open the file in a viewer the session starts. The
# picture's folder is /share/imgview, imgview/test/gate
# (imgview/tools/make_gate_fixtures.py): a PNG, a JPEG, a BMP larger than
# the screen and an animated GIF, in that order. The viewer prints `imgview:
# NAME  N/M  ZOOM%` each time its status changes, and a solid picture's area
# in pixels is its colour's count.
VIEW_OPEN = "imgview /share/imgview/gatea.png"
VIEW_PNG_STATUS = "imgview: gatea.png  1/4  100%"
VIEW_JPEG_STATUS = "imgview: gateb.jpg  2/4  100%"
VIEW_ZOOMED_STATUS = "imgview: gateb.jpg  2/4  125%"
VIEW_BMP_FITTED = re.compile(r"^imgview: gatec\.bmp  3/4  [1-9][0-9]?%\r?$", re.M)
VIEW_BMP_ACTUAL = "imgview: gatec.bmp  3/4  100%"
VIEW_GIF_STATUS = "imgview: gated.gif  4/4  100%"
VIEW_STATUS = "imgview: "
VIEW_NEXT = "right"
VIEW_PREV = "left"
VIEW_ZOOM_IN = "equal"
VIEW_TURN = "r"
VIEW_ACTUAL = "1"
VIEW_FIT = "0"
VIEW_QUIT = "esc"
VIEW_PNG_RGB = (0xE0, 0x30, 0x7A)
VIEW_JPEG_RGB = (0x30, 0xB0, 0x50)
VIEW_JPEG_TOLERANCE = 12
VIEW_AREA = 160 * 120
VIEW_ZOOMED_AREA = 200 * 150
VIEW_GIF_AREA = gate.GIF_SIZE[0] * gate.GIF_SIZE[1]
# The painted area may differ from the picture's by an edge row or column.
VIEW_AREA_SLACK = 0.03
# The BMP's band colours, as a screendump's pixels; a row or column of the
# screen holding at least VIEW_BAND_LINE of them is the picture's.
VIEW_BANDS = frozenset(bytes(c) for c in gate.bmp_palette())
VIEW_BAND_LINE = 16
# How far inside the picture's box its corners are read: within one band at
# any zoom the gate shows, clear of an edge pixel's rounding.
VIEW_CORNER_INSET = 4
# The arrows' pan at 1:1, source pixels (imgview.app's PAN_STEP).
VIEW_PAN_STEP = 40
# The mouse legs, on the upright BMP. The wheel turns this many notches away
# from the user, a step of 1.25 each, at this offset from the canvas's centre;
# the drag moves by VIEW_DRAG_BY. Each leaves the pixel it names well inside
# a band, and in another band than a zoom about the centre, or no drag, would.
VIEW_WHEEL_NOTCHES = 2
VIEW_WHEEL_ZOOM = 1.25 ** VIEW_WHEEL_NOTCHES
VIEW_WHEEL_AT = (-150, -120)
VIEW_WHEEL_STATUS = "imgview: gatec.bmp  3/4  156%"
VIEW_DRAG_BY = (-90, 120)
# How far inside the toolbar's right edge Next is clicked, past its padding.
VIEW_NEXT_INSET = 16
# The bands are read every VIEW_GRID pixels of the canvas, but not within
# VIEW_EDGE_SLACK of a band's edge, where the painter's rounding may show
# either side.
VIEW_GRID = 16
VIEW_EDGE_SLACK = 3
# Between a double-click's events: two presses well within iris's 400 ms.
DOUBLE_CLICK_STEP_S = 0.04
# Shots of the GIF are spaced by a step of these, so their phase walks
# through its frame delay rather than locking to it.
VIEW_GIF_JITTER_S = (0.0, 0.13, 0.29, 0.41)
# prism-wm's line for each chord it is sent, and for what the shown desktop
# holds after each change (src/prism_wm.ritz).
_WM_CHORD = re.compile(r"prism-wm: chord (\d+)$", re.M)
# A whole line only: the log is read while the guest writes it, and a line
# cut short of its focus would read as a desktop with none.
_WM_SHOWN = re.compile(r"prism-wm: desktop (\d+) (\w+), (\d+) panes(?:, focus (\d+) of (\d+))?\r?\n")
TERMINAL_ASKED = "prism-wm: asked the session: launch prismterm"
# prismd's line for each composite (src/prismd.ritz paint), with its cost.
_PRISMD_FRAME = re.compile(r"^prismd: frame \d+ composite (\d+)us", re.M)
# A carousel turn's length: CAROUSEL_FRAMES (src/prismd/carousel.ritz) at
# 60 Hz.
SWITCH_TURN_US = 500_000
# The most a turn may lose, on average, between one composite and the next.
# prismd waits at most a 16.7 ms period for the next deadline; parked for
# its 100 ms idle backstop instead, it loses about that. The line between
# them is half the backstop, so a loaded host's scheduling delay is not
# taken for a park.
SWITCH_GAP_MAX_US = 50_000
# The launcher's file leg: prism-wm's line once its file index answered the
# search for the typed text, and the request Enter on the WAD's row sends.
FIND_QUERY = "e1m1"
FIND_WAD = DOOM_WAD
FIND_ASKED = f"prism-wm: asked the session: open {FIND_WAD}"
_WM_FILES = re.compile(r"prism-wm: launcher files for (\S*): (\d+)$", re.M)
DOOM_ASKED = f"prism-wm: asked the session: launch {DOOM_APP}"
# The share of the screen DOOM's menu gives its background: the menu is two
# words on one colour, and a desktop of panes over the wallpaper has none
# that wide.
DOOM_MENU_SHARE = 0.6
# The chooser leg: a text file of the image's, opened with the chooser's
# first app.
CHOOSER_UP = "prism-wm: the chooser is up"
CHOOSER_DOWN = "prism-wm: the chooser is down"
CHOOSE_QUERY = "hello.txt"
CHOOSE_FILE = f"/share/m6/{CHOOSE_QUERY}"
CHOOSE_APP = "buddhafinger"
CHOOSE_ASKED = f"prism-wm: asked the session: open --with {CHOOSE_APP} {CHOOSE_FILE}"
CHOOSE_FIXTURE = HERE.parent / "test" / "fixtures" / "m6" / CHOOSE_QUERY
# The command-line leg: a line no app or program matches, run in a pane.
RUN_LINE = "echo m6-ok"
RUN_TEXT = "m6-ok"
RUN_APP = "prismterm"
# How long the finished line's pane must keep its output.
RUN_STAYS_S = 2.0
# The music leg: Music from the launcher, then a WAV from the launcher's
# file rows, which the session opens in jamz-window.
MUSIC_QUERY = "music"
MUSIC_APP = "jamz"
MUSIC_ASKED = "prism-wm: asked the session: launch jamz"
MUSIC_QUIT = "esc"
TRACK_QUERY = "jamzgate"
TRACK_WAV = f"/share/jamz/{TRACK_QUERY}.wav"
TRACK_ASKED = f"prism-wm: asked the session: open {TRACK_WAV}"
TRACK_PLAYING = f"jamz: play 0 {TRACK_QUERY}"
TRACK_END = "jamz: end"
_JAMZ_FAILED = re.compile(r"jamz-window: .*$", re.M)
# `jamz: end` is said when the last track is decoded; the HD Audio ring
# (harland/docs/HDA.md, about 1.4 s) still holds that long to play, and
# closing the window drops it. Music quits after this much more.
RING_DRAIN_S = 2.0
_TAKES_OPENS = re.compile(r"session: pid (\d+) takes its app's opens")
# The richtext leg: the editor from the launcher, on an untitled document,
# whose first save names the file.
RICHTEXT_APP = "richtext"
RICHTEXT_ASKED = f"prism-wm: asked the session: launch {RICHTEXT_APP}"
RICHTEXT_FILE = "/home/harland/Documents/Untitled.md"
RICHTEXT_EXPECTED = ROOT / "projects" / "richtext" / "test" / "fixtures" / "launcher_note.expected.md"
# The terminal's shell holds no audio capability: /bin/jamz there is refused.
TERMINAL_JAMZ = f"jamz {TRACK_WAV}"
REFUSED_TEXT = "this program may not use the audio output"


def track_sent(pid: int) -> str:
    """prism-session's line for the WAV's open sent to the running `pid`."""
    return f"session: sent `open {TRACK_WAV}` to pid {pid}"


def takes_opens(text: str, pid: int) -> bool:
    """True once prism-session says `pid` takes its app's opens."""
    return any(int(m.group(1)) == pid for m in _TAKES_OPENS.finditer(text))


@dataclass(frozen=True)
class Shown:
    """What prism-wm said the shown desktop holds."""
    desktop: int                        # 1..10
    layout: str
    panes: int
    focus: tuple[int, int] | None       # (surface, client)


def composites_us(text: str) -> list[int]:
    """What each composite prismd logged in `text` cost, in microseconds.
    A line the guest is still writing is not counted."""
    return [int(us) for us in _PRISMD_FRAME.findall(text)]


@dataclass
class SwitchTurn:
    """A carousel turn, judged by the time it lost between composites, not
    by the host's speed."""
    frames: int
    drawing_us: int                     # the composites' cost, summed

    def verdict(self) -> str:
        """PASS, FAIL (the turn had room for its frames and prismd parked
        instead of drawing them) or INCONCLUSIVE (the composites alone use
        up the turn, so it had no room to lose)."""
        if self.drawing_us >= SWITCH_TURN_US:
            return "INCONCLUSIVE"
        if self.gap_us() > SWITCH_GAP_MAX_US:
            return "FAIL"
        return "PASS"

    def gap_us(self) -> int:
        """The turn's time not spent drawing, per composite."""
        return (SWITCH_TURN_US - self.drawing_us) // max(self.frames, 1)

    def numbers(self) -> str:
        return (f"{self.frames} composites in a {SWITCH_TURN_US // 1000} ms turn, "
                f"{self.drawing_us // 1000} ms drawing, {self.gap_us() // 1000} ms lost "
                f"between frames (limit {SWITCH_GAP_MAX_US // 1000} ms)")


def switch_turn(text: str) -> SwitchTurn:
    """The carousel turn whose composites `text` logs."""
    costs = composites_us(text)
    return SwitchTurn(len(costs), sum(costs))


def chords_fired(text: str) -> list[int]:
    """The chord values prism-wm was sent, in order."""
    return [int(m.group(1)) for m in _WM_CHORD.finditer(text)]


def last_shown(text: str) -> Shown | None:
    """The last state prism-wm reported, or None before it reported one."""
    found = list(_WM_SHOWN.finditer(text))
    if not found:
        return None
    m = found[-1]
    focus = (int(m.group(4)), int(m.group(5))) if m.group(4) else None
    return Shown(int(m.group(1)), m.group(2), int(m.group(3)), focus)


@dataclass(frozen=True)
class ChordStep:
    """One chord of the CHORD phase: its keys, the value prism-wm is sent,
    and what the desktop must show after it, given what it showed before
    and the history of states."""
    label: str
    keys: str
    action: int
    expect: object                      # (before: Shown, history: list[Shown], now: Shown) -> bool
    names: str | None = None            # the layout whose name it puts over the tiles


def _added_pane(before: Shown, _h: list[Shown], now: Shown) -> bool:
    return now.desktop == before.desktop and now.panes == before.panes + 1 and now.focus != before.focus


def _layout(name: str):
    return lambda before, _h, now: now.panes == before.panes and now.layout == name


def _focus_moved(before: Shown, _h: list[Shown], now: Shown) -> bool:
    return now.panes == before.panes and now.focus is not None and now.focus != before.focus


def _focus_back(before: Shown, history: list[Shown], now: Shown) -> bool:
    return _focus_moved(before, history, now) and len(history) >= 2 and now.focus == history[-2].focus


def _pane_moved(before: Shown, _h: list[Shown], now: Shown) -> bool:
    return now.panes == before.panes and now.focus == before.focus


def _empty_desktop(n: int):
    return lambda _b, _h, now: now.desktop == n and now.panes == 0


def _desktop_one_back(_b: Shown, history: list[Shown], now: Shown) -> bool:
    on_one = [h for h in history if h.desktop == 1]
    return bool(on_one) and now.desktop == 1 and now.panes == on_one[-1].panes and now.focus == on_one[-1].focus


def _cycle(label: str, keys: str, layout: str) -> ChordStep:
    return ChordStep(label, keys, 3, _layout(layout), layout)


# Action values are input/chords.ritz's ChordAction.
CHORD_STEPS: tuple[ChordStep, ...] = (
    ChordStep("Alt+Enter", "alt-ret", 1, _added_pane),
    ChordStep("Alt+Shift+Enter", "alt-shift-ret", 2, _added_pane),
    _cycle("Alt+Space", "alt-spc", "columns"),
    _cycle("Alt+\\", "alt-backslash", "rows"),
    ChordStep("Alt+]", "alt-bracket_right", 4, _focus_moved),
    ChordStep("Alt+[", "alt-bracket_left", 5, _focus_back),
    ChordStep("Alt+Tab", "alt-tab", 4, _focus_moved),
    ChordStep("Alt+Shift+Tab", "alt-shift-tab", 5, _focus_back),
    ChordStep("Alt+Shift+[", "alt-shift-bracket_left", 7, _pane_moved),
    ChordStep("Alt+Shift+]", "alt-shift-bracket_right", 6, _pane_moved),
    ChordStep("Alt+Up", "alt-up", 23, _focus_moved),
    ChordStep("Alt+Down", "alt-down", 24, _focus_back),
    ChordStep("Alt+Shift+Up", "alt-shift-up", 27, _pane_moved),
    ChordStep("Alt+Shift+Down", "alt-shift-down", 28, _pane_moved),
) + tuple(
    ChordStep(f"Alt+{n % 10}", f"alt-{n % 10}", 8 + n - 1, _empty_desktop(n)) for n in range(2, 11)
) + (
    ChordStep("Alt+1", "alt-1", 8, _desktop_one_back),
)
# The edit stage: a file prism-open hands its app, the text typed into the
# editor's window, and the editor's message line on opening a file that is
# not there yet (its status line is bold, which the decoder does not read).
EDIT_APP = "buddhafinger"
EDIT_FILE = "/home/harland/native.txt"
# What `ls /home` shows the account the greeter logs in.
LINUX_HOME = "harland/"
# Where `linux` installs Alpine for the account the greeter logs in.
LINUX_ROOT = "/home/harland/.linux/alpine"
# What capture_check --once says of a login that may capture packets and of
# one that may not (harland svc/src/capture_check.ritz), and `linux` of one
# that may not make virtual machines.
CAPTURED = "captured one ping"
NO_CAPTURE = "this login may not capture packets"
NO_MACHINES = "this login may not make virtual machines"
# What rzsh's `pid` prints.
SHELL_PID = re.compile(r"PID: (\d+)")
# A job of the terminal's shell for TRACE (shell_session.py's TRACED): it
# sleeps long enough for `strace -p` to be typed and attach, then makes calls.
TRACED_JOB = "rzsh -c 'sleep 10; cd /' &"
JOB_NOTICE = re.compile(r"\[\d+\] (\d+)")
EDIT_TEXT = "native"
EDIT_OPENED = f'"{EDIT_FILE}" [New]'
# The clipboard leg of the edit stage: a terminal's screen copied, pasted at
# another terminal's prompt, then into the editor's window.
CLIP_WORD = "clipword"
CLIP_LINE = f"clear; echo {CLIP_WORD}"
COPY_KEYS = "ctrl-shift-c"
PASTE_KEYS = "ctrl-shift-v"
CLIP_FILE = "/home/harland/clip.txt"
# `"+`, whose first key has the new window ask for the clipboard, then `p`
# once a person would have typed it.
EDITOR_REGISTER = "shift-apostrophe shift-equal"
EDITOR_PUT = "p"
CLIP_ARRIVES_S = 0.5
# The note the mouse and key steps edit: the image's copy, the guest file the
# launcher opens, and what is typed to find it.
NOTE_SHIPPED = "/share/buddhafinger/gatenote.txt"
NOTE_FIND = "bfedit"
NOTE_FILE = f"/home/harland/{NOTE_FIND}.txt"
NOTE_ASKED = f"prism-wm: asked the session: open {NOTE_FILE}"
NOTE_COPIED = "copied"
# The note's lines (1-based) and words each step aims at.
CLICK_LINE, CLICK_WORD = 5, "charlie"
DRAG_LINE, DRAG_WORDS = 8, "bravo charlie"
TYPED_LINE, TYPED_WORD, TYPED_TEXT = 3, "alpha", "gated "
FOCUSED_LINE, FOCUSED_WORD = 6, "delta"
WHEEL_NOTCHES = 2
FKEY_MAP, FKEY = ":nmap <F5> G", "f5"
ARROWS_DOWN, ARROWS_RIGHT = 2, 5
HOLLOW_ECHO = "focused"
_REVOKED = re.compile(r"prismd: connection (\d+) revoked")
# prismd's line for a surface it made: where it put it, for which connection.
# A toplevel no WM places stays there, centred on the screen.
_MADE = re.compile(r"prismd: surface \d+ (\d+)x(\d+) .*\bconnection (\d+) at (-?\d+),(-?\d+)")


# The tile stage: the chords that split a terminal, prism-wm's and prismd's lines as resize mode starts and
# ends, and what is typed once it has.
SPLIT_STEPS = tuple(step for step in CHORD_STEPS if step.action in (1, 2))
QUIT_CHORD = "alt-shift-q"
QUIT_ACTION = 20
LOG_OUT_ASKED = "prism-wm: asked the session: log-out"
RESIZE_CHORD = "alt-v"
RESIZE_ACTION = 19
ALT_2 = next(step for step in CHORD_STEPS if step.keys == "alt-2")
ALT_DOWN = next(step for step in CHORD_STEPS if step.keys == "alt-down")
RESIZE_ON = "prism-wm: resize mode is on"
RESIZE_OFF = "prism-wm: resize mode is off"
_KEYS_HELD = re.compile(r"prismd: connection \d+ holds the keys")
_KEYS_BACK = re.compile(r"prismd: connection \d+ gave back the keys")
KEPT_COMMAND = "echo kept"
KEPT_TEXT = "kept"
# The up-down cursor (compositor/cursor.ritz) through its hotspot: this many
# fill pixels between two of outline.
CURSOR_SHAFT = 15
CURSOR_FILL = (0xFF, 0xFF, 0xFF)
CURSOR_OUTLINE = (0, 0, 0)
DRAG_STEPS = 6
DRAG_QUIET_S = 1.0
# How far from the mark's ends its colour is read, clear of the tiles' rims.
MARK_INSET = 24

Rect = tuple[int, int, int, int]


@dataclass(frozen=True)
class Tiles:
    """Three terminals: one on the left, two stacked beside it."""
    left: Rect
    upper: Rect
    lower: Rect

    def split_as_asked(self) -> bool:
        """Whether they stand as Alt+Enter, then Alt+Shift+Enter split them."""
        lx, ly, lw, lh = self.left
        ux, uy, uw, uh = self.upper
        bx, by, bw, bh = self.lower
        return (lx + lw < ux and ux == bx and uw == bw
                and uy + uh < by and ly == uy and ly + lh == by + bh)

    def grip(self) -> tuple[int, int]:
        """The middle of the border between the stacked two."""
        x, y, w, h = self.upper
        return (x + w // 2, (y + h + self.lower[1]) // 2)

    def moved_down(self, was: "Tiles") -> int | None:
        """How far the border went down since `was`, the outer edges and the
        gap kept; None when anything else changed."""
        by = self.lower[1] - was.lower[1]
        ux, uy, uw, uh = was.upper
        bx, y, bw, bh = was.lower
        want = Tiles(was.left, (ux, uy, uw, uh + by), (bx, y + by, bw, bh - by))
        return by if self == want else None


def tiles_of(text: str, panes: list[tuple[int, int]]) -> Tiles | None:
    """Where prismd last placed the three (surface, client) `panes`, or
    None before it placed each."""
    rects = [placed_rect(text, (str(surface), str(client))) for surface, client in panes]
    return None if None in rects else Tiles(*rects)


def mark_colour(frame: "Frame", tiles: Tiles) -> Rgb | None:
    """The one colour along the middle of the stacked tiles' border, as a
    mark over it is; None when the border shows several."""
    x, _, w, _ = tiles.upper
    y = tiles.grip()[1]
    seen = {_rgb_at(frame.rgb, frame.width, at, y) for at in range(x + MARK_INSET, x + w - MARK_INSET)}
    return seen.pop() if len(seen) == 1 else None


def kept_in(lines: list[str]) -> bool:
    """Whether a terminal ran KEPT_COMMAND at a prompt no other key reached.
    The wallpaper behind the glass may read as characters after the text."""
    typed = any((prompt_command(line) or "").startswith(KEPT_COMMAND) for line in lines)
    return typed and any(line.split()[:1] == [KEPT_TEXT] for line in lines)


def row_cursor_at(frame: "Frame", at: tuple[int, int]) -> bool:
    """Whether the pointer at `at` is drawn as the up-down arrow."""
    x, y = at
    half = CURSOR_SHAFT // 2
    ends = [_rgb_at(frame.rgb, frame.width, x, y + d) for d in (-half - 1, half + 1)]
    shaft = [_rgb_at(frame.rgb, frame.width, x, y + d) for d in range(-half, half + 1)]
    return ends == [CURSOR_OUTLINE] * 2 and shaft == [CURSOR_FILL] * CURSOR_SHAFT


def wm_screen(text: str) -> tuple[int, int] | None:
    """The screen prism-wm said it lays out, or None before it is up."""
    m = _WM_UP.search(text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def files_listed(text: str, query: str) -> int | None:
    """How many files prism-wm's index last listed for `query`, or None
    before it has answered that search."""
    counts = [int(m.group(2)) for m in _WM_FILES.finditer(text) if m.group(1) == query]
    return counts[-1] if counts else None


def frame_of(text: str, surface: tuple[str, str]) -> tuple[str, tuple[int, int, int, int]] | None:
    """The title and strip rect of prism-wm's last frame round `surface`
    (surface, client), or None."""
    found = [m for m in _FRAMES.finditer(text) if m.groups()[:2] == surface]
    if not found:
        return None
    m = found[-1]
    return m.group(3), tuple(int(g) for g in m.groups()[4:])


def close_button(text: str, surface: tuple[str, str]) -> tuple[int, int] | None:
    """Where prism-wm last said `surface`'s close button is, or None."""
    found = [m for m in _CLOSES_AT.finditer(text) if m.groups()[:2] == surface]
    return (int(found[-1].group(3)), int(found[-1].group(4))) if found else None


def float_verdict(screen: tuple[int, int], text: str) -> tuple[bool, str] | None:
    """Whether calc's window floats framed at the size it fixed, its strip
    directly above it and the two centred on `screen` as one column, `text`
    being the serial log since the launch. None while the lines are still
    coming: the float, its frame, prismd's place, and calc's report of a
    window the size of that place."""
    floats = _FLOATS.search(text)
    if floats is None:
        return None
    framed = frame_of(text, floats.groups()[:2])
    if framed is None:
        return None
    _title, (sx, sy, sw_strip, sh_strip) = framed
    placed = next((m for m in _PLACED.finditer(text) if m.groups()[:2] == floats.groups()[:2]), None)
    if placed is None:
        return None
    rect = tuple(int(g) for g in placed.groups()[2:])
    x, y, w, h = rect
    window = None
    for m in _CALC_WINDOW.finditer(text):
        if (int(m.group(1)), int(m.group(2))) == (w, h):
            window = m
    if window is None:
        return None
    fixed = (int(window.group(3)), int(window.group(4)))
    if tuple(int(g) for g in floats.groups()[2:]) != rect:
        return False, f"prism-wm floated {floats.group(0)!r} but prismd {placed.group(0)!r}"
    if fixed != (w, h):
        return False, f"calc fixed {fixed[0]}x{fixed[1]} but was given {w}x{h}"
    if sw_strip < w or x != sx + (sw_strip - w) // 2 or sy + sh_strip != y:
        return False, f"the strip at {sx},{sy} {sw_strip}x{sh_strip} is not directly above calc at {x},{y} {w}x{h}"
    sw, sh = screen
    want = ((sw - sw_strip) // 2, max((sh - h - sh_strip) // 2, 0))
    if (sx, sy) != want:
        return False, f"framed at {sx},{sy}, not at {want[0]},{want[1]}: the column centred on {sw}x{sh}"
    return True, (f"calc floats at {x},{y} {w}x{h}, its fixed size, under its {sh_strip}-pixel strip, "
                  f"the column centred on {sw}x{sh}")


def terminal_rect(text: str, screen: tuple[int, int]) -> tuple[int, int, int, int]:
    """Where the terminal pane prism-wm last focused is: prismd's last place
    of it, or the whole screen before it placed one. Calc and its strip are
    not panes, so they are never it."""
    shown = last_shown(text)
    if shown is None or shown.focus is None:
        return (0, 0, screen[0], screen[1])
    surface, client = shown.focus
    placed = placed_rect(text, (str(surface), str(client)))
    return placed if placed is not None else (0, 0, screen[0], screen[1])


def placed_rect(text: str, surface: tuple[str, str] | None = None) -> tuple[int, int, int, int] | None:
    """The rect prismd last placed a surface at, or None; only the
    (surface, client) named by `surface` when one is given."""
    found = [g for g in _PLACED.findall(text) if surface is None or tuple(g[:2]) == surface]
    return tuple(int(g) for g in found[-1][2:]) if found else None


@dataclass(frozen=True)
class CalcPad:
    """calc's layout as its source declares it (calc lib/view.ritz over
    iris's default theme): a column padded M with a gap of S, a display row
    padded M around one Title line, then a COLUMNS x ROWS grid of equal
    cells with a gap of S, filling the rest. Logical pixels, scale 1."""
    columns: int
    rows: int
    labels: tuple[str, ...]             # row by row, as view.ritz adds them
    space_s: float
    space_m: float
    title_line: float

    def centre(self, rect: tuple[int, int, int, int], label: str) -> tuple[int, int]:
        """The screen pixel at the centre of `label`'s button, calc's window
        placed at `rect`."""
        i = self.labels.index(label)
        col, row = i % self.columns, i // self.columns
        x, y, w, h = rect
        s, m = self.space_s, self.space_m
        grid_left = x + m
        grid_top = y + m + (m + self.title_line + m) + s
        grid_bottom = y + h - m
        cell_w = (w - 2 * m - (self.columns - 1) * s) / self.columns
        cell_h = (grid_bottom - grid_top - (self.rows - 1) * s) / self.rows
        return (int(grid_left + col * (cell_w + s) + cell_w / 2),
                int(grid_top + row * (cell_h + s) + cell_h / 2))


CALC_VIEW_SRC = ROOT / "projects" / "calc" / "lib" / "view.ritz"
IRIS_THEME_SRC = ROOT / "projects" / "iris" / "lib" / "core" / "theme.ritz"


def _source_number(pattern: str, text: str, src: Path) -> float:
    m = re.search(pattern, text, re.M)
    if m is None:
        raise SystemExit(f"no {pattern!r} in {src}")
    return float(m.group(1))


def calc_pad(view: Path = CALC_VIEW_SRC, theme: Path = IRIS_THEME_SRC) -> CalcPad:
    """calc's button grid and the theme steps that space it, read from
    their sources so the clicks follow the layout as it changes."""
    v, t = view.read_text(), theme.read_text()
    labels = tuple(re.findall(r'^\s+pad_button\("([^"]+)"', v, re.M))
    columns = int(_source_number(r"^const COLUMNS: i64 = (\d+)$", v, view))
    rows = int(_source_number(r"^const ROWS: i64 = (\d+)$", v, view))
    if len(labels) != columns * rows:
        raise SystemExit(f"{view}: {len(labels)} buttons for a {columns}x{rows} grid")
    leading = _source_number(r"^const LEADING: f32 = ([\d.]+)$", t, theme)
    return CalcPad(
        columns, rows, labels,
        _source_number(r"SpaceScale \{ s: ([\d.]+),", t, theme),
        _source_number(r"SpaceScale \{ s: [\d.]+, m: ([\d.]+),", t, theme),
        _source_number(r"TypeRamp \{ body: [\d.]+, small: [\d.]+, title: ([\d.]+),", t, theme) * leading,
    )


# The clicks of the CLICK step: C, then 12 x 3 =, with the line calc says
# after each (None where the display does not change). The labels are
# view.ritz's: × and not *.
CALC_CLICKS: tuple[tuple[str, str | None], ...] = (
    ("C", "calc: shows 0"),
    ("1", "calc: shows 1"),
    ("2", "calc: shows 12"),
    ("×", None),
    ("3", "calc: shows 3"),
    ("=", CALC_ANSWER),
)
# After the clicks: the terminal clicked, then this typed. Its Enter is =
# to calc, which repeats x 3 and would say `calc: shows 108`; any key that
# reached calc says something.
CLICKED_COMMAND = "echo clicked"
CLICKED_TEXT = "clicked"
CALC_SAYS = "calc: shows"
# How long calc is given to say something after the terminal showed the echo.
CALC_QUIET_S = 1.0
# The click's pause between move, press and release, so prismd routes each
# sample on its own.
CLICK_STEP_S = 0.15


def outside_point(screen: tuple[int, int], inside: tuple[int, int, int, int],
                  avoid: tuple[int, int, int, int]) -> tuple[int, int] | None:
    """A point inside `inside`, clipped to the screen, that is not in
    `avoid`: the middle of the widest free band beside it, or None."""
    sw, sh = screen
    x0, y0 = max(inside[0], 0), max(inside[1], 0)
    x1, y1 = min(inside[0] + inside[2], sw), min(inside[1] + inside[3], sh)
    ax0, ay0, ax1, ay1 = avoid[0], avoid[1], avoid[0] + avoid[2], avoid[1] + avoid[3]
    bands = [
        (x0, y0, x1, min(ay0, y1)),         # above
        (x0, max(ay1, y0), x1, y1),         # below
        (x0, y0, min(ax0, x1), y1),         # left
        (max(ax1, x0), y0, x1, y1),         # right
    ]
    best = max(bands, key=lambda b: max(b[2] - b[0], 0) * max(b[3] - b[1], 0))
    if best[2] - best[0] <= 0 or best[3] - best[1] <= 0:
        return None
    return ((best[0] + best[2]) // 2, (best[1] + best[3]) // 2)


def drawn_in(width: int, rgb: bytes, rect: tuple[int, int, int, int]) -> bool:
    """Whether the frame shows a drawing inside `rect`: more than one
    colour, as calc's display over its buttons is."""
    x0, y0, w, h = rect
    seen = set()
    for y in range(y0, y0 + h):
        row = (y * width + x0) * 3
        for i in range(row, row + w * 3, 3):
            seen.add(rgb[i:i + 3])
            if len(seen) > 1:
                return True
    return False


def colour_count(rgb: bytes, want: tuple[int, int, int], tolerance: int) -> int:
    """How many pixels of a screendump's RGB rows are within `tolerance` of
    `want` in every channel."""
    r, g, b = want
    n = 0
    for i in range(0, len(rgb) - 2, 3):
        if abs(rgb[i] - r) <= tolerance and abs(rgb[i + 1] - g) <= tolerance \
                and abs(rgb[i + 2] - b) <= tolerance:
            n += 1
    return n


def area_is(count: int, area: int) -> bool:
    """Whether `count` pixels are a solid picture of `area`, an edge row or
    column apart."""
    return abs(count - area) <= area * VIEW_AREA_SLACK


def gate_shown_size(turned: bool) -> tuple[int, int]:
    """The gate BMP's size as displayed, upright or turned a quarter
    clockwise."""
    width, height = gate.BMP_SIZE
    return (height, width) if turned else (width, height)


def gate_shown_rgb(x: int, y: int, turned: bool) -> tuple[int, int, int]:
    """The gate BMP's colour at displayed pixel (x, y). Turned a quarter
    clockwise, the displayed row runs down the source's columns and the
    displayed column up its rows."""
    if turned:
        return gate.band_rgb(y, gate.BMP_SIZE[1] - 1 - x)
    return gate.band_rgb(x, y)


def band_box(frame: "Frame") -> tuple[int, int, int, int] | None:
    """The screen box, inclusive, of the rows and columns that show the gate
    BMP: those holding VIEW_BAND_LINE of its band colours, so a stray pixel
    of the desktop that happens to match one does not stretch it. None when
    it is not on screen."""
    cols = [0] * frame.width
    rows = [0] * frame.height
    rgb = frame.rgb
    for y in range(frame.height):
        base = y * frame.width * 3
        for x in range(frame.width):
            i = base + x * 3
            if rgb[i:i + 3] in VIEW_BANDS:
                cols[x] += 1
                rows[y] += 1
    xs = [x for x, n in enumerate(cols) if n >= VIEW_BAND_LINE]
    ys = [y for y, n in enumerate(rows) if n >= VIEW_BAND_LINE]
    if not xs or not ys:
        return None
    return (xs[0], ys[0], xs[-1], ys[-1])


def corners_verdict(frame: "Frame", turned: bool) -> str | None:
    """None when the screen shows the whole gate BMP, fitted, upright or
    turned: a box of its band colours as wide as it is displayed (or as
    tall), each corner the colour of the displayed picture's corner. Else
    what is wrong."""
    box = band_box(frame)
    if box is None:
        return "the BMP's bands are not on screen"
    x0, y0, x1, y1 = box
    width, height = gate_shown_size(turned)
    if (x1 - x0 > y1 - y0) != (width > height):
        return f"the BMP shows {x1 - x0 + 1}x{y1 - y0 + 1}, not {'landscape' if width > height else 'portrait'}"
    inset = VIEW_CORNER_INSET
    for name, at, corner in (("top left", (x0 + inset, y0 + inset), (0, 0)),
                             ("top right", (x1 - inset, y0 + inset), (width - 1, 0)),
                             ("bottom left", (x0 + inset, y1 - inset), (0, height - 1)),
                             ("bottom right", (x1 - inset, y1 - inset), (width - 1, height - 1))):
        got = _rgb_at(frame.rgb, frame.width, at[0], at[1])
        want = gate_shown_rgb(corner[0], corner[1], turned)
        if got != want:
            return f"the {name} corner at {at[0]},{at[1]} is {got}, not {want}"
    return None


def centre_verdict(frame: "Frame", pan: tuple[int, int]) -> str | None:
    """None when the screen shows the gate BMP turned at 1:1, panned `pan`
    source pixels right and down from its centre: the pixel at the middle of
    the box its bands cover, which is the canvas, is the colour of the
    displayed picture's pixel there. Else what is wrong."""
    box = band_box(frame)
    if box is None:
        return "the BMP's bands are not on screen"
    x0, y0, x1, y1 = box
    at = ((x0 + x1) // 2, (y0 + y1) // 2)
    width, height = gate_shown_size(True)
    want = gate_shown_rgb(width // 2 + pan[0], height // 2 + pan[1], True)
    got = _rgb_at(frame.rgb, frame.width, at[0], at[1])
    if got != want:
        return f"the canvas's centre at {at[0]},{at[1]} is {got}, not {want}"
    return None


@dataclass(frozen=True)
class ViewPlace:
    """Where imgview shows the upright gate BMP: its canvas on the screen
    (x, y, width, height), the screen point of the picture's top left, and
    screen pixels to the source pixel, as imgview's View places them."""
    canvas: tuple[int, int, int, int]
    origin: tuple[float, float]
    scale: float

    @classmethod
    def actual_size(cls, canvas: tuple[int, int, int, int]) -> "ViewPlace":
        """At 1:1, the picture's centre at the canvas's."""
        x, y, w, h = canvas
        return cls(canvas, (x + (w - gate.BMP_SIZE[0]) / 2, y + (h - gate.BMP_SIZE[1]) / 2), 1.0)

    def centre(self) -> tuple[int, int]:
        x, y, w, h = self.canvas
        return (x + w // 2, y + h // 2)

    def zoomed(self, scale: float, at: tuple[float, float] | None = None) -> "ViewPlace":
        """At `scale`, the source point under `at` (the canvas's centre
        without one) staying there."""
        x, y, w, h = self.canvas
        ax, ay = at if at is not None else (x + w / 2, y + h / 2)
        by = scale / self.scale
        return ViewPlace(self.canvas, (ax - (ax - self.origin[0]) * by, ay - (ay - self.origin[1]) * by), scale)

    def panned(self, by: tuple[int, int]) -> "ViewPlace":
        return ViewPlace(self.canvas, (self.origin[0] + by[0], self.origin[1] + by[1]), self.scale)

    def covers(self) -> bool:
        """Whether the picture covers the canvas, so imgview's View, which
        lets no edge of it in, moved it nowhere else."""
        return all(o <= start and o + size * self.scale >= start + span
                   for o, size, start, span in zip(self.origin, gate.BMP_SIZE, self.canvas, self.canvas[2:]))

    def source(self, at: tuple[int, int]) -> tuple[float, float]:
        """The source point under the middle of screen pixel `at`."""
        return tuple((p + 0.5 - o) / self.scale for p, o in zip(at, self.origin))

    def reads(self, at: tuple[int, int]) -> tuple[int, int, int] | None:
        """The colour screen pixel `at` must be, or None within
        VIEW_EDGE_SLACK of a band's edge."""
        slack = VIEW_EDGE_SLACK / self.scale
        source = self.source(at)
        if any(not slack <= s % gate.BAND <= gate.BAND - slack for s in source):
            return None
        return gate.band_rgb(int(source[0]), int(source[1]))

    def verdict(self, frame: "Frame", at: tuple[int, int], pointer: tuple[int, int]) -> str | None:
        """None when the canvas shows the BMP placed so: screen pixel `at`,
        and the grid over the canvas but for the arrow at `pointer`, each its
        source pixel's band. Else what is wrong."""
        if not self.covers():
            return f"the BMP at {self.origin}, {self.scale} times, does not cover the canvas at {self.canvas}"
        if self.reads(at) is None:
            return f"the pixel at {at[0]},{at[1]} is on a band's edge, source {self.source(at)}"
        x, y, w, h = self.canvas
        grid = [(gx, gy) for gy in range(y + VIEW_GRID // 2, y + h, VIEW_GRID)
                for gx in range(x + VIEW_GRID // 2, x + w, VIEW_GRID)]
        for px, py in [at] + grid:
            under_arrow = (0 <= px - pointer[0] < prism_session.CURSOR_W
                           and 0 <= py - pointer[1] < prism_session.CURSOR_H)
            want = self.reads((px, py))
            if want is None or under_arrow and (px, py) != at:
                continue
            got = _rgb_at(frame.rgb, frame.width, px, py)
            if got != want:
                return f"the pixel at {px},{py} is {got}, not {want}, source {self.source((px, py))}"
        return None


def view_canvas(rect: tuple[int, int, int, int], toolbar: int) -> tuple[int, int, int, int]:
    """imgview's canvas in its window at `rect`: all of it under the toolbar."""
    x, y, w, h = rect
    return (x, y + toolbar, w, h - toolbar)


IMGVIEW_APP_SRC = ROOT / "projects" / "imgview" / "lib" / "app.ritz"


def view_toolbar(app: Path = IMGVIEW_APP_SRC) -> int:
    """The toolbar's height, read from imgview's source."""
    return int(_source_number(r"^pub const TOOLBAR_HEIGHT: f32 = ([\d.]+)$", app.read_text(), app))


def gif_frame_shown(frame: "Frame") -> int | None:
    """Which of the gate GIF's frames the screen shows, 0 or 1, by its solid
    colour's area; None for neither."""
    for index, colour in enumerate(gate.GIF_FRAME_RGB):
        if area_is(colour_count(frame.rgb, colour, 0), VIEW_GIF_AREA):
            return index
    return None


# The GPU probe, under its two registry entries (prism broker/registry.ritz):
# the same program, with and without `gpu` in its caps.
GPU_PROBE_APP = "gpu-probe"
GPU_PLAIN_APP = "gpu-probe-plain"
_GPU_BEFORE = re.compile(r"gpu-probe: before asking, submit refused: (\w+)")
_GPU_DEVICE = re.compile(r"gpu-probe: after the grant, the device answered with response type (\d+)")
_GPU_AFTER = re.compile(r"gpu-probe: after the (grant|refusal), submit refused: (\w+)")
_GPU_GRANTED = re.compile(r"session: granted the GPU to pid (\d+)")
_GPU_REFUSED = re.compile(r"session: refused the GPU to pid (\d+): (.+)")
_GPU_PROBE_REFUSED = re.compile(r"gpu-probe: refused the GPU: (.+)")


def launch_line(app: str) -> str:
    """The shell line that asks the session to launch `app`."""
    return f'printf "\\033]5466;$PRISM_CONTROL_TOKEN;launch {app}\\007"'


def gpu_verdict(text: str, granted: bool) -> tuple[bool, str] | None:
    """Whether one probe run, `text` being the serial log since its launch,
    went as its registry entry says: `granted` for gpu-probe. None while
    its lines are still coming."""
    before = _GPU_BEFORE.search(text)
    if before is None:
        return None
    if before.group(1) != "EPERM":
        return False, f"the probe's submit before asking was {before.group(1)}, not EPERM: it held the GPU"
    after = _GPU_AFTER.search(text)
    if granted:
        if _GPU_REFUSED.search(text) or _GPU_PROBE_REFUSED.search(text):
            return False, "the session refused the GPU to an app whose entry lists gpu"
        if after is not None:
            return False, f"the submit after the grant was {after.group(2)}"
        device = _GPU_DEVICE.search(text)
        given = _GPU_GRANTED.search(text)
        if device is None or given is None:
            return None
        return True, (f"pid {given.group(1)}: EPERM, then granted, then the device "
                      f"answered with response type {device.group(1)}")
    if _GPU_GRANTED.search(text) or _GPU_DEVICE.search(text):
        return False, "the session granted the GPU to an app whose entry does not list gpu"
    refused = _GPU_REFUSED.search(text)
    told = _GPU_PROBE_REFUSED.search(text)
    if refused is None or told is None or after is None:
        return None
    if after.group(2) != "EPERM":
        return False, f"the submit after the refusal was {after.group(2)}, not EPERM"
    return True, f"pid {refused.group(1)}: refused, `{told.group(1).strip()}`, and still EPERM"


# A program in the terminal's pane asks for the GPU through prismterm.
PANE_GPU_LINE = "vulkan-samples run hello_triangle"
_PANE_GRANTED = re.compile(r"session: granted the GPU to pid (\d+) for pid (\d+)")


def pane_gpu_verdict(text: str) -> tuple[bool, str] | None:
    """Whether the program typed at the shell, `text` being the serial log
    since it was typed, got the GPU through its terminal. None while the
    session has not answered."""
    refused = _GPU_REFUSED.search(text)
    if refused is not None:
        return False, f"the session refused the GPU to pid {refused.group(1)}: {refused.group(2)}"
    granted = _PANE_GRANTED.search(text)
    if granted is None:
        return None
    program, terminal = granted.group(1), granted.group(2)
    if program == terminal:
        return False, f"the GPU went to the terminal, pid {terminal}, not the program in its pane"
    return True, f"pid {program} in the pane of pid {terminal}: granted under the terminal's entry"


def session_jobs(text: str) -> list[int]:
    """The job of each login's session, in the order they started."""
    return [int(m.group(1)) for m in _SESSION_JOB.finditer(text)]


def job_members(text: str, job: int) -> list[int]:
    """The pids prism-session connected for the session in `job`."""
    return [int(m.group(1)) for m in _CONNECTED.finditer(text) if int(m.group(2)) == job]


def job_refusals(text: str) -> list[str]:
    """prism-session's refusals to connect a pid, each as its line."""
    return [m.group(0) for m in _REFUSED.finditer(text)]


def jobs_ended(text: str) -> list[int]:
    """The jobs authd saw end, in order."""
    return [int(m.group(1)) for m in _JOB_ENDED.finditer(text)]


@dataclass(frozen=True)
class Connection:
    """One `prismd: connection N for pid P` line."""

    id: int
    pid: int


@dataclass(frozen=True)
class Launched:
    """prism-session's launched line: the line, and the pid it names."""

    line: str
    pid: int | None


def parse_launched(text: str, app: str) -> Launched | None:
    """prism-session's launched line for `app` (its id or a path ending in
    it), or None."""
    for line in text.splitlines():
        m = _LAUNCHED.search(line)
        if m is None or m.group(1).rstrip(".,:").rsplit("/", 1)[-1] != app:
            continue
        pid = _PID.search(line, m.end())
        return Launched(line.strip(), int(pid.group(1)) if pid else None)
    return None


def prismd_connections(text: str) -> list[Connection]:
    """Every connection prismd attached, in order."""
    return [Connection(int(m.group(1)), int(m.group(2))) for m in _CONNECTION.finditer(text)]


def new_connection(conns: list[Connection], before: int, pid: int | None) -> Connection | None:
    """The first connection after the first `before`, whose id is not the
    last one before them (the terminal's) and, when `pid` is given, is for
    that pid; None until there is one."""
    held = conns[before - 1].id if 0 < before <= len(conns) else None
    for conn in conns[before:]:
        if conn.id != held and (pid is None or conn.pid == pid):
            return conn
    return None


# The session lock. prismd's word that it locked and unlocked; the trusted
# prompt prism-session started for the job, and the connection prismd put on
# its secure layer (the prompt's surface, which owns the keyboard); authd's
# verdict on each password typed there; prism-session's refusal or unlock.
_LOCKED = re.compile(r"prismd: locked\b")
_UNLOCKED = re.compile(r"prismd: unlocked\b")
_UNLOCK_PROMPT = re.compile(r"prism-session: unlock prompt pid (\d+) for job (\d+)")
_SECURE_LAYER = re.compile(r"prismd: connection (\d+) is on the secure layer")
_UNLOCK_VERDICT = re.compile(r"authd: unlock of job (\d+) (accepted|rejected|throttled)\b")
_UNLOCK_REFUSED = re.compile(r"prism-session: job (\d+) unlock refused")
_JOB_UNLOCKED = re.compile(r"prism-session: job (\d+) unlocked")
# Keys struck in the first 300 ms after the prompt's surface appears are
# dropped by design; the gate waits this long before it types there.
LOCK_ARM_S = 1.0
# Typed while locked: it must reach the prompt, as a wrong password, and
# never the terminal.
LEAK_COMMAND = "echo LEAKED"
LEAK_TEXT = "LEAKED"
UNLOCKED_COMMAND = "echo unlocked"
UNLOCKED_TEXT = "unlocked"


@dataclass(frozen=True)
class LockedPrompt:
    """The lock as the serial log shows it: prismd's locked line, the
    prompt prism-session started (its pid and job), and the connection
    prismd put on the secure layer after the lock."""

    locked_at: int
    pid: int
    job: int
    connection: int


def locked_prompt(text: str, since: int = 0) -> LockedPrompt | None:
    """The first lock at or after offset `since`, once its prompt line and a
    secure-layer line after it are both logged; None until then. A
    secure-layer line from before the lock (the greeter's) does not count."""
    locked = _LOCKED.search(text, since)
    if locked is None:
        return None
    prompt = _UNLOCK_PROMPT.search(text, locked.end())
    secure = _SECURE_LAYER.search(text, locked.end())
    if prompt is None or secure is None:
        return None
    return LockedPrompt(locked.start(), int(prompt.group(1)), int(prompt.group(2)),
                        int(secure.group(1)))


@dataclass(frozen=True)
class UnlockLog:
    """What the serial log says of job `job`'s lock after an offset: authd's
    verdicts in order, prism-session's refusals, and whether prismd and
    prism-session both unlocked."""

    verdicts: tuple[str, ...]
    refused: int
    prismd_unlocked: bool
    job_unlocked: bool


def unlock_log(text: str, job: int, since: int = 0) -> UnlockLog:
    """The unlock lines for `job` from offset `since` on."""
    tail = text[since:]
    return UnlockLog(
        tuple(m.group(2) for m in _UNLOCK_VERDICT.finditer(tail) if int(m.group(1)) == job),
        sum(1 for m in _UNLOCK_REFUSED.finditer(tail) if int(m.group(1)) == job),
        _UNLOCKED.search(tail) is not None,
        any(int(m.group(1)) == job for m in _JOB_UNLOCKED.finditer(tail)),
    )


def leaked(lines: list[str]) -> bool:
    """Whether the text typed while locked shows anywhere on the screen."""
    return any(LEAK_TEXT in line for line in lines)


# The elevation gate. One line of the seat's audit log on the console
# (prism's broker/audit.ritz); a request that did not parse names no kind.
_ELEVATION = re.compile(
    r"prism-session: elevation: t=\d+ event=(\w+)(?: outcome=([\w-]+))? "
    r"app=(\S+) pid=(\d+) uid=\d+ session=\d+(?: kind=([\w-]+))?")
_ELEVATION_PROMPT = re.compile(r"prism-session: elevation prompt pid (\d+) for job (\d+)")
LOG_LOST = "prism-session: the elevation log took no line"
PROMPT_RAISED = "prismd: Secure Attention: the prompt is raised"
SECURE_ATTENTION = "ctrl-alt-delete"
PROBE_APP = "elevate-probe"
HOLDS_COMMAND = "elevate-probe holds"
POWEROFF_COMMAND = "elevate-probe poweroff"
POWEROFF_REFUSED = "elevate-probe: poweroff refused: EPERM"
HOLDS_POWER = "elevate-probe: this program holds POWER"
HOLDS_NONE = "elevate-probe: this program holds no POWER"
CHILD_HOLDS = "elevate-probe: the program it started holds POWER"
CHILD_NONE = "elevate-probe: the program it started holds no POWER"
LEASE_S = 4
LEASE_COMMAND = f"sudo --power --for {LEASE_S} -- elevate-probe lease"
LEASE_RUNNING = "elevate-probe: the lease is running"
LEASE_ENDED = "elevate-probe: the lease ended and took POWER back"
DISPLAY_COMMAND = "elevate-probe display"
DISPLAY_REFUSED = "elevate-probe: DISPLAY not-allowed"
CLOCK_COMMAND = "sudo --clock -- elevate-probe holds"
CLOCK_REFUSED = "sudo: refused: scope-unsupported"
COVER_UP = "elevate-probe: its surface is up"
COVER_KEY_EARLY = "elevate-probe: a key arrived while the prompt was up"
COVER_KEY_LATE = "elevate-probe: a key arrived after the answer"
COVER_CANCELLED = "elevate-probe: answered cancelled"
COVER_RGB = (255, 0, 255)
COVER_TOLERANCE = 6
# The prompt over the cover is at least this many pixels.
PROMPT_MIN_AREA = 40_000
# The most of the screen the prompt and its frame may take.
PROMPT_MAX_SHARE = 0.5
THEME_SRC = ROOT / "projects" / "prism" / "src" / "prismd" / "theme.ritz"
# The phrase the boot's account is made with (test_prism_boot.sh LOGIN_PHRASE),
# and what the phrase command changes it to.
FIRST_PHRASE = "harland was here"
NEW_PHRASE = "green door by the sea"
PHRASE_LABEL = "your personal phrase: "
PHRASE_REFUSED = "phrase: wrong password"
PHRASE_CHANGED = "phrase: changed; trusted prompts show it from your next login"
# The prompt's panel (prism src/prompt/core.ritz): its colour, its size in
# cells and the space round them.
PROMPT_PANEL = bytes((0x14, 0x1C, 0x24))
PROMPT_COLS = 60
PROMPT_ROWS = 9
PROMPT_PAD = 16
ELEVATION_LOG_COMMAND = "clear; cat $HOME/.local/state/prism/elevation.log"


@dataclass(frozen=True)
class Elevation:
    """One event of the elevation audit log."""

    event: str
    outcome: str | None
    app: str
    pid: int
    kind: str | None


def elevations(text: str) -> list[Elevation]:
    """The audit log's events in `text`, in order."""
    return [Elevation(m.group(1), m.group(2), m.group(3), int(m.group(4)), m.group(5))
            for m in _ELEVATION.finditer(text)]


def elevated(text: str, event: str, outcome: str | None = None) -> Elevation | None:
    """The first `event` in `text` with `outcome`."""
    return next((e for e in elevations(text) if (e.event, e.outcome) == (event, outcome)), None)


def elevation_prompt(text: str) -> int | None:
    """The connection the elevation prompt that `text` shows starting has on
    the secure layer; None until both lines are logged."""
    if _ELEVATION_PROMPT.search(text) is None:
        return None
    secure = _SECURE_LAYER.search(text)
    return int(secure.group(1)) if secure else None


def scrim_percent(src: Path = THEME_SRC) -> int:
    """prismd's default scrim, from its theme."""
    m = re.search(r"DEFAULT_SCRIM_PERCENT: u8 = (\d+)", src.read_text())
    if m is None:
        raise ValueError(f"{src} names no DEFAULT_SCRIM_PERCENT")
    return int(m.group(1))


def under_scrim(rgb: Rgb) -> Rgb:
    """`rgb` with prismd's black scrim over it."""
    keep = 100 - scrim_percent()
    return tuple(round(c * keep / 100) for c in rgb)


def cover_verdict(frame: "Frame") -> tuple[bool, str]:
    """Whether the attacking client's cover is wholly under the scrim and
    under the prompt: none of it at its own colour, and what it leaves
    uncovered is a prompt's size."""
    total = frame.width * frame.height
    bare = colour_count(frame.rgb, COVER_RGB, COVER_TOLERANCE)
    dimmed = colour_count(frame.rgb, under_scrim(COVER_RGB), COVER_TOLERANCE)
    prompt = total - bare - dimmed
    line = f"{bare} pixels bare, {dimmed} under the scrim, {prompt} of the prompt"
    ok = bare == 0 and PROMPT_MIN_AREA <= prompt <= total * PROMPT_MAX_SHARE
    return ok, line


def panel_origin(frame: "Frame", width: int) -> tuple[int, int] | None:
    """The top left of the prompt's panel, `width` wide: the first whole run
    of its colour in one row."""
    run = PROMPT_PANEL * width
    at = frame.rgb.find(run)
    while at >= 0:
        y, x = divmod(at, frame.width * 3)
        if x % 3 == 0 and x // 3 + width <= frame.width:
            return x // 3, y
        at = frame.rgb.find(run, at + 1)
    return None


def prompt_phrase(frame: "Frame") -> str | None:
    """The personal phrase the trusted prompt on screen shows; None when no
    prompt is up or it shows none. The prompt draws in the small face
    whatever the screen's size."""
    face = _faces()[1]["SMALL"]
    origin = panel_origin(frame, PROMPT_COLS * face[0] + 2 * PROMPT_PAD)
    if origin is None:
        return None
    lines = prism_session.decode(
        frame.width, frame.height, frame.rgb, face,
        origin=(origin[0] + PROMPT_PAD, origin[1] + PROMPT_PAD), cols=PROMPT_COLS, rows=PROMPT_ROWS)
    return next((line.removeprefix(PHRASE_LABEL) for line in lines if line.startswith(PHRASE_LABEL)), None)


# Typing for commands the high-level key strings do not spell out: the
# colour probe is a printf format, so it needs quotes and a backslash.
_TEXT_KEYS = {
    " ": "spc",
    "\\": "backslash",
    "'": "apostrophe",
    '"': "shift-apostrophe",
    "$": "shift-4",
    "&": "shift-7",
    "[": "bracket_left",
    "]": "bracket_right",
    "-": "minus",
    ".": "dot",
    "/": "slash",
    "?": "shift-slash",
    "%": "shift-5",
    ";": "semicolon",
    ",": "comma",
    "=": "equal",
    ":": "shift-semicolon",
    "<": "shift-comma",
    ">": "shift-dot",
    "~": "shift-grave_accent",
    "_": "shift-minus",
    "?": "shift-slash",
}
_LOWER = set(string.ascii_lowercase)
_DIGITS = set(string.digits)
_UPPER = set(string.ascii_uppercase)


def type_keys(text: str) -> str:
    """A QEMU send-key sequence that types `text` literally."""
    tokens: list[str] = []
    for ch in text:
        if ch in _LOWER or ch in _DIGITS:
            tokens.append(ch)
        elif ch in _UPPER:
            tokens.append("shift-" + ch.lower())
        elif ch in _TEXT_KEYS:
            tokens.append(_TEXT_KEYS[ch])
        else:
            raise ValueError(f"cannot type {ch!r}")
    return " ".join(tokens)


def reddish(pixel: tuple[int, int, int]) -> bool:
    """A red ink: the red channel clearly above both others."""
    r, g, b = pixel
    return r >= 90 and r - max(g, b) >= 40


@dataclass
class Screen:
    """Decoded text over the pixels it came from, at the grid's origin."""

    width: int
    height: int
    rgb: bytes
    face: tuple[int, int, dict[int, str]]
    origin: tuple[int, int]
    lines: list[str]

    def has(self, want: str) -> bool:
        return any(line == want for line in self.lines)

    def says(self, want: str) -> bool:
        """Whether the text holds `want`, wherever its rows wrap."""
        return "".join(want.split()) in "".join("".join(self.lines).split())

    def row_with(self, want: str) -> int | None:
        for row, line in enumerate(self.lines):
            if line == want:
                return row
        return None

    def cleared(self) -> bool:
        shown = [line for line in self.lines if line]
        return len(shown) == 1 and starts_with_prompt(shown[0])

    def prompt_ready(self) -> bool:
        return any(starts_with_prompt(line) for line in self.lines)

    def blank_cells(self) -> list[tuple[int, int]]:
        """The centre pixel of every cell on a row with no text."""
        fw, fh, _ = self.face
        ox, oy = self.origin
        out = []
        for row, line in enumerate(self.lines):
            y = oy + row * fh + fh // 2
            if line or y >= self.height:
                continue
            for col in range((self.width - ox) // fw):
                out.append((ox + col * fw + fw // 2, y))
        return out

    def glass_verdict(self, paper: bytes) -> tuple[bool, str]:
        """Whether prismterm's background is the glass over the wallpaper:
        every blank cell shows `paper` there, two of them far enough apart
        to show different wallpaper, and the PAPER_TEXT row, on a background
        of its own, hides the wallpaper. The line says what was seen."""
        cells = self.blank_cells()
        if not cells:
            return False, "no blank cell on screen"
        want = {c: _rgb_at(paper, self.width, *c) for c in cells}
        got = {c: _rgb_at(self.rgb, self.width, *c) for c in cells}
        wrong = [c for c in cells if not near(got[c], want[c], GLASS_TOLERANCE)]
        if wrong:
            x, y = wrong[0]
            return False, (f"{len(wrong)} of {len(cells)} blank cells are not the glass over the "
                           f"wallpaper: ({x},{y}) is {got[(x, y)]}, want {want[(x, y)]}")
        dark = min(cells, key=lambda c: sum(want[c]))
        light = max(cells, key=lambda c: sum(want[c]))
        if near(got[dark], got[light], GLASS_APART - 1):
            return False, (f"the wallpaper does not show: the darkest and lightest blank cells, "
                           f"{dark} and {light}, are {got[dark]} and {got[light]}")
        row = self.row_with(PAPER_TEXT)
        if row is None:
            return False, f"no {PAPER_TEXT} row on screen"
        fw, fh, _ = self.face
        ox, oy = self.origin
        y = oy + row * fh
        corners = [(ox + col * fw + dx, y) for col in range(len(PAPER_TEXT)) for dx in (0, fw - 1)]
        seen = [_rgb_at(self.rgb, self.width, *c) for c in corners]
        if any(px != PAPER_RGB for px in seen):
            return False, f"the {PAPER_TEXT} row's background is {seen}, not the opaque {PAPER_RGB}"
        return True, (f"{len(cells)} blank cells are the glass over the wallpaper, "
                      f"{got[dark]} at {dark} and {got[light]} at {light}; "
                      f"the {PAPER_TEXT} row is opaque {PAPER_RGB}")

    def has_red_text(self, want: str, min_pixels: int = 4) -> bool:
        """Whether `want`'s row is drawn in red ink, by sampling its glyph
        pixels. Anti-aliased edges are included; the count is over the
        row's cells so a single stray pixel cannot pass it."""
        row = self.row_with(want)
        if row is None:
            return False
        fw, fh, _ = self.face
        ox, oy = self.origin
        reds = 0
        for col in range(len(want)):
            x0, y0 = ox + col * fw, oy + row * fh
            for gy in range(fh):
                for gx in range(fw):
                    x, y = x0 + gx, y0 + gy
                    if x < 0 or y < 0 or x >= self.width or y >= self.height:
                        continue
                    p = prism_session.pixel(self.rgb, self.width, x, y)
                    if reddish(p) and prism_session.luma(self.rgb, self.width, x, y) > 40:
                        reds += 1
        return reds >= min_pixels


@dataclass
class Frame:
    """One QMP screendump."""

    width: int
    height: int
    rgb: bytes

    @classmethod
    def read(cls, path: Path) -> "Frame":
        width, height, rgb = fbcon_screen.read_ppm(path.read_bytes())
        return cls(width, height, rgb)

    def screen(self) -> Screen:
        """Decode the frame at the origin that reads the most text.

        A fullscreen prismterm may inset its grid like the old tile or fill
        the frame; the gate accepts either and picks the one that decodes,
        so it does not bake in a padding decision made elsewhere. Its blank
        cells are the glass over the wallpaper, which the decoder is told."""
        large_at, faces = _faces()
        face = faces["LARGE" if self.width > large_at else "SMALL"]
        fw, fh, _ = face
        candidates = ((0, 0), prism_session.tile_origin(self.width, self.height))
        best: Screen | None = None
        for origin in dict.fromkeys(candidates):
            cols = max((self.width - origin[0]) // fw, 1)
            rows = max((self.height - origin[1]) // fh, 1)
            lines = prism_session.decode(
                self.width, self.height, self.rgb, face,
                origin=origin, cols=cols, rows=rows,
                paper=glass_paper(self.width, self.height),
            )
            scored = Screen(self.width, self.height, self.rgb, face, origin, lines)
            if best is None or len([ln for ln in lines if ln]) > len([ln for ln in best.lines if ln]):
                best = scored
        assert best is not None
        return best


_ART_CACHE: "prism_session.Art | None" = None


def _art() -> "prism_session.Art":
    global _ART_CACHE
    if _ART_CACHE is None:
        # The greeter is an Iris app: its bar is Iris's blend over the art.
        _ART_CACHE = prism_session.Art(blend=prism_art.over)
    return _ART_CACHE


def _frame_face(frame: "Frame"):
    large_at, faces = _faces()
    return faces["LARGE" if frame.width > large_at else "SMALL"]


def splash_shown(frame: "Frame") -> bool:
    """The greeter's splash: the art everywhere but its translucent bar."""
    return _art().splash_frame(frame.width, frame.height, frame.rgb, _frame_face(frame))


def login_field(frame: "Frame") -> str | None:
    """The login field's text when the greeter's login is on screen; None
    when the frame is anything else."""
    art = _art()
    face = _frame_face(frame)
    if not art.login_frame(frame.width, frame.height, frame.rgb, face):
        return None
    return art.field_line(frame.width, frame.height, frame.rgb, face)


def asks_phrase(frame: "Frame") -> bool:
    """Whether the greeter is asking a first login for a personal phrase."""
    return _art().phrase_frame(frame.width, frame.height, frame.rgb, _frame_face(frame))


def greeter_screen(frame: "Frame") -> str | None:
    """The greeter's screen: "splash", "login", or None when the frame is
    neither. A boot that finished before the greeter's first frame shows the
    splash only for its fade (SPLASH_FADE_MS, 250 ms) before the login, a
    window a loaded host's screendumps can miss; the login is the same art
    and translucent bar, full, with its field under it."""
    if splash_shown(frame):
        return "splash"
    if login_field(frame) is not None:
        return "login"
    return None


_FACES_CACHE: tuple[int, dict[str, tuple[int, int, dict[int, str]]]] | None = None


def _faces() -> tuple[int, dict[str, tuple[int, int, dict[int, str]]]]:
    global _FACES_CACHE
    if _FACES_CACHE is None:
        _FACES_CACHE = prism_session.load_faces()
    return _FACES_CACHE


def _ppm(width: int, height: int, rgb: bytes) -> bytes:
    return b"P6\n%d %d\n255\n" % (width, height) + rgb


def _blank_rgb(width: int, height: int, colour: tuple[int, int, int]) -> bytearray:
    return bytearray(bytes(colour) * (width * height))


# --------------------------------------------------------------------------
# Selftest: the harness, without a guest.
# --------------------------------------------------------------------------


def _selftest_develop() -> bool:
    got = rzsh_versions('    return "rzsh - Ritz Shell v0.1 (linux)"\n    return "rzsh - Ritz Shell v0.1 (harland)"\n')
    want = RzshVersions("v0.1", "rzsh - Ritz Shell v0.1 (harland)", "rzsh - Ritz Shell v0.1-mine (harland)")
    if got != want:
        print(f"FAIL: selftest rzsh_versions: {got}")
        return False
    return True


def _selftest_rz_install() -> bool:
    boot = "[    6.1] [root] system dataset {}, on trial: the next boot falls back\n"
    clones = [
        ("hailer-7", "hailer", True), ("hailcat-7", "hailer", False),
        ("hailcat-7-removed", "hailcat", False), ("hailcat-7-removed", "hailcat-removed", True),
        ("hailcat-7", "hailcat-removed", False),
    ]
    for dataset, want, runs in clones:
        if runs_clone(boot.format(dataset), want) != runs:
            print(f"FAIL: selftest runs_clone: {dataset} as {want}")
            return False
    screens = [
        (["$ rz x; echo status $?", "status 127", "~>"], 127), (["status 1", "status 0"], 0),
        (["exit status 3", "status"], None), ([], None),
    ]
    for lines, want in screens:
        if exit_status(lines) != want:
            print(f"FAIL: selftest exit_status {lines}")
            return False
    return True


def selftest() -> int:
    if not (_selftest_develop() and _selftest_rz_install()):
        return EXIT_FAIL
    ready_cases = [
        ("log\nprismd: ready, seat seat0, pid 7\nmore\n", True),
        ("[init_prism] starting prismd...\n", False),
        ("[init_prism] starting prismd\n[init_prism] starting Indium...\n", False),
        ("[prismd] not ready\n", False),
        ("nothing here\n", False),
        ("[init_prism] prismd exited 1 before it was ready\n", False),
    ]
    for text, want in ready_cases:
        got = parse_ready(text) is not None
        if got != want:
            print(f"FAIL: selftest ready {text!r}: got {got}, want {want}")
            return EXIT_FAIL

    ended = ("prismd: usage: prismd [--broker]\n[resolvd] serving\n"
             "[init_prism] the split session failed; running the v1 session\nprism: login up, pid 9\n")
    told = "prismd: usage: prismd [--broker]; [init_prism] the split session failed"
    if session_failure(ended) != told or session_failure("prismd: ready, seat seat0, pid 7\n") is not None:
        print(f"FAIL: selftest session failure {session_failure(ended)!r}")
        return EXIT_FAIL

    pid_cases = [
        ("prismd: ready, seat seat0, pid 7\nprismd: client connected (pid 9)\n", "7"),
        ("prismd: ready, seat seat0, pid 7\nprismd: ready, seat seat0, pid 12\n", None),
        ("prismd: ready, seat seat0, pid 7\nprismd: stopped after 3 frame(s)\n", None),
        ("prismd: ready, seat seat0\n", None),
        ("", None),
    ]
    for text, want in pid_cases:
        got = one_prismd(text)
        if got != want:
            print(f"FAIL: selftest one prismd {text!r}: got {got}, want {want}")
            return EXIT_FAIL

    if not _apps_selftest():
        return EXIT_FAIL

    jobs_log = ("session: job 7 prism\nprism-session: pid 9 of job 7 connected\n"
                "prism-session: pid 11 of job 7 connected\nprism-session: pid 12 of job 8 connected\n"
                "authd: session job 7 ended\nprism-session: session pid 3 started in job 8\n")
    if session_jobs(jobs_log) != [7]:
        print(f"FAIL: selftest session jobs: {session_jobs(jobs_log)}")
        return EXIT_FAIL
    if job_members(jobs_log, 7) != [9, 11] or jobs_ended(jobs_log) != [7]:
        print("FAIL: selftest job members or ended jobs")
        return EXIT_FAIL
    if job_refusals("prism-session: no connection for pid 4 of job 7: EPERM\n") == []:
        print("FAIL: selftest a refused connection is not seen")
        return EXIT_FAIL

    launched_cases = [
        ("session: launched doom, pid 42\n", Launched("session: launched doom, pid 42", 42)),
        ("x\nsession: launched /bin/doom (pid 9)\n", Launched("session: launched /bin/doom (pid 9)", 9)),
        ("session: launched doom\n", Launched("session: launched doom", None)),
        ("session: launched doomed, pid 3\n", None),
        ("session: launched prismterm, pid 5\n", None),
        ("session: cannot launch doom\n", None),
        ("prism-session: launched doom, pid 4\n", None),
    ]
    for text, want in launched_cases:
        got = parse_launched(text, DOOM_APP)
        if got != want:
            print(f"FAIL: selftest launched {text!r}: got {got}, want {want}")
            return EXIT_FAIL

    log = ("prismd: connection 1 for pid 7\n"
           "prismd: connection 2 for pid 11\n")
    conns = prismd_connections(log)
    if conns != [Connection(1, 7), Connection(2, 11)]:
        print(f"FAIL: selftest connections: {conns}")
        return EXIT_FAIL
    doom_log = log + "prismd: connection 3 for pid 42\n"
    connection_cases = [
        (log, None),                                 # no connection since the terminal's
        (doom_log, 42),                              # DOOM's, by the launched pid
        (doom_log + "prismd: connection 4 for pid 50\n", 42),
        (log + "prismd: connection 2 for pid 42\n", None),   # the terminal's id again
        (log + "prismd: connection 3 for pid 43\n", None),   # someone else's
    ]
    for text, want_pid in connection_cases:
        got_conn = new_connection(prismd_connections(text), len(conns), 42)
        if (got_conn.pid if got_conn else None) != want_pid:
            print(f"FAIL: selftest new connection {text!r}: got {got_conn}, want pid {want_pid}")
            return EXIT_FAIL
    if new_connection(prismd_connections(doom_log), len(conns), None) != Connection(3, 42):
        print("FAIL: selftest new connection without a launched pid")
        return EXIT_FAIL

    open_keys = type_keys(DOOM_OPEN)
    if not open_keys.startswith("p r i s m minus o p e n spc slash"):
        print(f"FAIL: selftest DOOM open keys: {open_keys}")
        return EXIT_FAIL
    for keys in (open_keys, DOOM_QUIT_MENU, type_keys(BACK_COMMAND)):
        fbcon_screen.parse_keys(keys)  # raises if the sequence is malformed

    lock_keys = type_keys(LOCK_COMMAND)
    if "shift-4" not in lock_keys or not lock_keys.endswith("shift-apostrophe"):
        print(f"FAIL: selftest lock keys: {lock_keys}")
        return EXIT_FAIL
    for keys in (lock_keys + " ret", type_keys(LEAK_COMMAND) + " ret",
                 type_keys(UNLOCKED_COMMAND) + " ret", prism_session.PASSWORD):
        fbcon_screen.parse_keys(keys)  # raises if the sequence is malformed

    greeter = "prismd: connection 1 is on the secure layer\n"
    lock_log = (greeter + "session: locking\nprism-session: job 7 locked\nprismd: locked\n"
                "prism-session: unlock prompt pid 31 for job 7\nprismd: connection 5 for pid 31\n"
                "prismd: connection 5 is on the secure layer\n")
    lock_cases = [
        ("", None),
        (greeter + "session: locking\nprismd: locked\n", None),
        # The greeter's secure-layer line came before the lock: not the prompt's.
        (greeter + "prismd: locked\nprism-session: unlock prompt pid 31 for job 7\n", None),
        (lock_log, LockedPrompt(lock_log.index("prismd: locked"), 31, 7, 5)),
        ("prismd: unlocked\nprism-session: unlock prompt pid 31 for job 7\n"
         "prismd: connection 5 is on the secure layer\n", None),
    ]
    for text, want in lock_cases:
        got = locked_prompt(text)
        if got != want:
            print(f"FAIL: selftest locked prompt {text!r}: got {got}, want {want}")
            return EXIT_FAIL
    if locked_prompt(lock_log, len(lock_log)) is not None:
        print("FAIL: selftest a lock before the offset counts")
        return EXIT_FAIL

    swapped = ("[svcd] swapped authd pid 7 for pid 47 by overlap\n"
               "authd: took up the kept run state: 1 sessions, 0 dropped, 0 watched\n"
               "[authd_swap_check] swap: done\n")
    seated = swapped + "authd: the seat, pid 9, connected again\n"
    aborted = "failed: swap of authd to /test/x: aborted: the new build was not ready in 5000 ms\n"
    swap_cases = [
        (swapped, "swap", None),
        (seated, "swap", (True, "swap")),
        (swapped + "authd: the seat is pid 9\n", "swap", None),
        ("[authd_swap_check] swap: FAIL: svc exited 1\n", "swap", (False, "FAIL: svc exited 1")),
        (aborted, "unhealthy", None),
        (aborted + "[authd_swap_check] unhealthy: done\n", "unhealthy", (True, "unhealthy")),
        (aborted + "[authd_swap_check] unhealthy: FAIL: it was given a client\n"
         "[authd_swap_check] unhealthy: done\n", "unhealthy",
         (False, "FAIL: it was given a client")),
        (seated, "rollback", None),
    ]
    for text, step, want in swap_cases:
        got = swap_verdict(text, step)
        if got != want:
            print(f"FAIL: selftest {step} verdict on {text!r}: got {got}, want {want}")
            return EXIT_FAIL

    wrong = lock_log + ("authd: unlock of job 8 accepted\nauthd: unlock of job 7 rejected\n"
                        "prism-session: job 7 unlock refused\n")
    right = wrong + ("authd: unlock of job 7 accepted\nprismd: unlocked\n"
                     "prism-session: job 7 unlocked\n")
    unlock_cases = [
        (lock_log, 7, UnlockLog((), 0, False, False)),
        (wrong, 7, UnlockLog(("rejected",), 1, False, False)),
        (right, 7, UnlockLog(("rejected", "accepted"), 1, True, True)),
        (right, 8, UnlockLog(("accepted",), 0, True, False)),
        ("authd: unlock of job 7 throttled\n", 7, UnlockLog(("throttled",), 0, False, False)),
    ]
    for text, job, want in unlock_cases:
        got_log = unlock_log(text, job)
        if got_log != want:
            print(f"FAIL: selftest unlock log {text!r} job {job}: got {got_log}, want {want}")
            return EXIT_FAIL
    if unlock_log(right, 7, len(wrong)) != UnlockLog(("accepted",), 0, True, True):
        print("FAIL: selftest unlock log from an offset")
        return EXIT_FAIL
    if not leaked(["~> echo LEAKED", "LEAKED"]) or leaked(["/> echo unlocked", "unlocked"]):
        print("FAIL: selftest leaked text")
        return EXIT_FAIL

    turn = ("prismd: frame 7 composite 8123us regions 1\nprism-wm: chord 9\n"
            "prismd: frame 8 composite 9001us regions 2\nprismd: frame 9 compos")
    if switch_turn(turn) != SwitchTurn(2, 17124):
        print("FAIL: selftest composites read from a log cut mid-line")
        return EXIT_FAIL
    switch_cases = [
        (SwitchTurn(30, 30 * 8_000), "PASS"),           # every refresh, at speed
        (SwitchTurn(5, 5 * 8_000), "FAIL"),             # parked 100 ms between frames
        (SwitchTurn(4, 4 * 30_000), "FAIL"),            # parked, and slow composites
        (SwitchTurn(18, 18 * 25_000), "PASS"),          # every deadline a slow host could make
        (SwitchTurn(11, 11 * 48_000), "INCONCLUSIVE"),  # the composites fill the turn
        (SwitchTurn(0, 0), "FAIL"),                     # nothing drawn
    ]
    for turn_case, want in switch_cases:
        if turn_case.verdict() != want:
            print(f"FAIL: selftest switch turn {turn_case.numbers()}: want {want}")
            return EXIT_FAIL

    kvm_cases = [
        (["-cpu", "Haswell-v1"], False),
        (["-enable-kvm"], True),
        (["-accel", "kvm"], True),
        (["-accel", "tcg"], False),
        (["-machine", "q35,accel=kvm"], True),
        (["-machine", "q35,kernel-irqchip=split"], False),
    ]
    for argv, want in kvm_cases:
        if uses_kvm(argv) != want:
            print(f"FAIL: selftest accelerator {argv}: want kvm={want}")
            return EXIT_FAIL
    if key_budget_ms(["-enable-kvm"], None) != KEY_BUDGET_KVM_MS \
            or key_budget_ms([], None) != KEY_BUDGET_TCG_MS \
            or key_budget_ms([], 75.0) != 75.0:
        print("FAIL: selftest key budget")
        return EXIT_FAIL
    if key_tokens("n o p e ret") != ["n", "o", "p", "e"]:
        print("FAIL: selftest key tokens")
        return EXIT_FAIL

    keys = type_keys("printf '\\033[31mRED\\033[0m\\n'")
    if "backslash" not in keys or "apostrophe" not in keys or "shift-r" not in keys:
        print(f"FAIL: selftest key encoder: {keys}")
        return EXIT_FAIL
    fbcon_screen.parse_keys(keys)  # raises if the sequence is malformed

    # Framebuffer readback: a synthetic PPM must come back with the pixels
    # that were written, decode to text, and fail an assertion it should.
    width, height = 320, 96
    rgb = _blank_rgb(width, height, (0x10, 0x10, 0x10))
    for y in range(8, 24):
        for x in range(8, 24):
            i = (y * width + x) * 3
            rgb[i], rgb[i + 1], rgb[i + 2] = 0xCD, 0x00, 0x00
    with tempfile.TemporaryDirectory() as tmp:
        ppm = Path(tmp) / "frame.ppm"
        ppm.write_bytes(_ppm(width, height, bytes(rgb)))
        frame = Frame.read(ppm)
    if (frame.width, frame.height) != (width, height):
        print("FAIL: selftest readback dimensions")
        return EXIT_FAIL
    if not reddish(frame.rgb[(12 * width + 12) * 3:(12 * width + 12) * 3 + 3]):
        print("FAIL: selftest readback pixel")
        return EXIT_FAIL
    screen = frame.screen()
    if screen.has("RED") or screen.cleared():
        print("FAIL: selftest blank screen asserts too much")
        return EXIT_FAIL

    # The colour assertion: a hand-built screen whose RED row is red passes,
    # and the same row in the default ink does not.
    face = _faces()[1]["SMALL"]
    fw, fh, _ = face
    red = bytearray(rgb)
    for y in range(fh, 2 * fh):
        for x in range(0, 3 * fw):
            i = (y * width + x) * 3
            red[i], red[i + 1], red[i + 2] = 0xCD, 0x00, 0x00
    red_screen = Screen(width, height, bytes(red), face, (0, 0), ["", "RED"])
    if not red_screen.has_red_text("RED"):
        print("FAIL: selftest red row not seen")
        return EXIT_FAIL
    ink_screen = Screen(
        width, height, bytes(_blank_rgb(width, height, (0x10, 0x10, 0x10))),
        face, (0, 0), ["", "RED"],
    )
    if ink_screen.has_red_text("RED"):
        print("FAIL: selftest dark row read as red")
        return EXIT_FAIL

    granted_log = ("gpu-probe: before asking, submit refused: EPERM\n"
                   "session: granted the GPU to pid 31\n"
                   "gpu-probe: granted the GPU at handle 4294967300\n"
                   "gpu-probe: after the grant, the device answered with response type 4608\n")
    refused_log = ("gpu-probe: before asking, submit refused: EPERM\n"
                   "session: refused the GPU to pid 32: the app registry does not give this app the GPU\n"
                   "gpu-probe: refused the GPU: the app registry does not give this app the GPU\n"
                   "gpu-probe: after the refusal, submit refused: EPERM\n")
    gpu_cases = [
        (granted_log, True, True),                   # EPERM, granted, the device answered
        (refused_log, False, True),                  # refused by name, still EPERM
        (granted_log, False, False),                 # granted against its entry
        (refused_log, True, False),                  # refused against its entry
        (granted_log.replace("refused: EPERM", "refused: ENODEV", 1), True, False),  # held it at spawn
        ("", True, None),                            # its lines are still coming
        (refused_log.rsplit("gpu-probe: after", 1)[0], False, None),
    ]
    for text, granted, want in gpu_cases:
        got = gpu_verdict(text, granted)
        if (got[0] if got else None) != want:
            print(f"FAIL: selftest gpu verdict granted={granted} {text!r}: got {got}, want {want}")
            return EXIT_FAIL
    who = "app=prismterm pid=41 uid=1000 session=9"
    asked = f'prism-session: elevation: t=5 event=request {who} kind=power scope="" rights=0x4\n'
    ended = f'prism-session: elevation: t=9 event=revoke outcome=holder-exited {who} kind=power scope=""\n'
    garbled = f'prism-session: elevation: t=9 event=refuse outcome=not-allowed {who} malformed="no kind"\n'
    if elevations(asked + ended + garbled) != [
        Elevation("request", None, "prismterm", 41, "power"),
        Elevation("revoke", "holder-exited", "prismterm", 41, "power"),
        Elevation("refuse", "not-allowed", "prismterm", 41, None),
    ]:
        print(f"FAIL: selftest elevations {elevations(asked + ended + garbled)}")
        return EXIT_FAIL
    if elevated(asked + ended, "revoke") or not elevated(asked + ended, "revoke", "holder-exited"):
        print("FAIL: selftest elevated matched an event without its outcome")
        return EXIT_FAIL
    raised = "prism-session: elevation prompt pid 50 for job 9\n"
    layered = "prismd: connection 7 is on the secure layer\n"
    if (elevation_prompt(raised + layered), elevation_prompt(raised), elevation_prompt(layered)) \
            != (7, None, None):
        print("FAIL: selftest elevation prompt")
        return EXIT_FAIL
    cover_cases = [
        (under_scrim(COVER_RGB), 200, True),        # dimmed, around the prompt
        (COVER_RGB, 200, False),                    # above the scrim
        (under_scrim(COVER_RGB), 0, False),         # above the prompt
        ((9, 9, 9), 0, False),                      # no cover on the screen
    ]
    for colour, side, want in cover_cases:
        rgb = _blank_rgb(600, 400, colour)
        for y in range(side):
            at = y * 600 * 3
            rgb[at:at + (side + 50) * 3] = bytes((20, 30, 40)) * (side + 50)
        got = cover_verdict(Frame(600, 400, bytes(rgb)))
        if got[0] != want:
            print(f"FAIL: selftest cover {colour} with a {side}-pixel prompt: {got}, want {want}")
            return EXIT_FAIL
    pane_cases = [
        ("prismterm: relayed gpu 57\nsession: granted the GPU to pid 57 for pid 41\n", True),
        ("session: refused the GPU to pid 57: the app registry does not give this app the GPU\n", False),
        ("session: granted the GPU to pid 41 for pid 41\n", False),
        ("prismterm: relayed gpu 57\n", None),
    ]
    for text, want in pane_cases:
        got = pane_gpu_verdict(text)
        if (got[0] if got else None) != want:
            print(f"FAIL: selftest pane gpu verdict {text!r}: got {got}, want {want}")
            return EXIT_FAIL
    up = "prism-wm: up on a 1600x900 screen, chords under Alt\n"
    if wm_screen(up) != (1600, 900) or wm_screen("") is not None:
        print(f"FAIL: selftest wm screen {wm_screen(up)}")
        return EXIT_FAIL
    floated = ("prism-wm: floats surface 1 of 40 at 664,287 272x356\n"
               'prism-wm: frames surface 1 of 40 "Calculator" with strip 3 at 664,257 272x30\n'
               "prismd: placed surface 1 of 40 at 664,287 272x356\n")
    first = "calc: window 320x400, fixed 272x356\n"
    given = "calc: window 272x356, fixed 272x356\n"
    float_cases = [
        (floated + first + given, True),                      # the column centred at its fixed size
        (first + floated, None),                               # not configured to the place yet
        (floated.replace("664,287", "0,0") + given, False),   # placed, not under its strip
        (floated.replace("664,287", "664,272").replace("664,257", "664,242") + given, False),  # calc centred alone
        (floated.replace("272x356", "300x356") + given.replace("272x356, fixed", "300x356, fixed"), False),
        (floated.replace("prismd: placed surface 1 of 40 at 664,287", "prismd: placed surface 1 of 40 at 660,287"), None),
        ("prismd: placed surface 1 of 12 at 0,0 1600x900\n" + floated + given, True),   # a pane placed first
        (floated.replace("frames surface 1", "frames surface 2") + given, None),       # not framed yet
        (floated.replace("664,257 272x30", "644,257 312x30") + given, True),         # a strip wider than calc
        (floated.replace("664,257 272x30", "664,257 312x30") + given, False),        # calc not centred under it
        ("", None),
    ]
    for text, want in float_cases:
        got = float_verdict((1600, 900), text)
        if (got[0] if got else None) != want:
            print(f"FAIL: selftest float verdict {text!r}: got {got}, want {want}")
            return EXIT_FAIL
    if placed_rect(floated) != (664, 287, 272, 356) or placed_rect("") is not None:
        print(f"FAIL: selftest placed rect {placed_rect(floated)}")
        return EXIT_FAIL
    pane_after = floated + "prismd: placed surface 1 of 12 at 0,0 800x900\n"
    beside = ("prism-wm: desktop 1 tiled, 1 panes, focus 1 of 11\n"
              "prismd: placed surface 1 of 11 at 0,0 1600x900\n" + floated
              + "prismd: placed surface 2 of 12 at 664,257 272x30\n")
    if terminal_rect(beside, (1600, 900)) != (0, 0, 1600, 900) \
            or terminal_rect(floated, (1600, 900)) != (0, 0, 1600, 900):
        print(f"FAIL: selftest the terminal beside calc and its strip {terminal_rect(beside, (1600, 900))}")
        return EXIT_FAIL
    if placed_rect(pane_after, ("1", "40")) != (664, 287, 272, 356):
        print(f"FAIL: selftest placed rect of calc behind a pane's {placed_rect(pane_after, ('1', '40'))}")
        return EXIT_FAIL
    framed_log = floated + "prism-wm: surface 1 of 40 closes at 921,272\n"
    if frame_of(framed_log, ("1", "40")) != ("Calculator", (664, 257, 272, 30)) \
            or frame_of(framed_log, ("1", "12")) is not None:
        print(f"FAIL: selftest frame of calc {frame_of(framed_log, ('1', '40'))}")
        return EXIT_FAIL
    if close_button(framed_log, ("1", "40")) != (921, 272) or close_button(floated, ("1", "40")) is not None:
        print(f"FAIL: selftest close button {close_button(framed_log, ('1', '40'))}")
        return EXIT_FAIL
    pad = CalcPad(4, 5, tuple("C CE ⌫ ÷ 7 8 9 × 4 5 6 − 1 2 3 + ± 0 . =".split()), 4.0, 8.0, 25.0)
    calc_at = (664, 272, 272, 356)
    centre_cases = [("C", (702, 352)), ("1", (702, 532)), ("×", (897, 412)), ("=", (897, 592))]
    for label, want in centre_cases:
        if pad.centre(calc_at, label) != want:
            print(f"FAIL: selftest calc button {label}: got {pad.centre(calc_at, label)}, want {want}")
            return EXIT_FAIL
    source_pad = calc_pad()
    missing = [label for label, _ in CALC_CLICKS if label not in source_pad.labels]
    if missing or source_pad != pad:
        print(f"FAIL: selftest calc pad from source {source_pad} (missing {missing})")
        return EXIT_FAIL
    listed = ["~> ls /", "bin/  dev/  etc/  home/  run/", "share/  sys/  var/", "~>"]
    more = [listed[0], "usr/", *listed[1:]]
    if not mounts_listed(listed) or mounts_listed(more) or mounts_listed(listed[:3]):
        print("FAIL: selftest `ls /` of a session's view")
        return EXIT_FAIL
    axis = [prism_session.tablet_event("x", at, 1600)["data"]["value"] for at in (0, 800, 1599)]
    if axis != [0, 16394, prism_session.TABLET_MAX]:
        print(f"FAIL: selftest tablet value {axis}")
        return EXIT_FAIL
    beside_cases = [
        (((0, 0, 1600, 900), calc_at), (332, 450)),       # the band left of calc is the largest
        (((0, 0, 800, 900), (0, 0, 800, 600)), (400, 750)),
        (((0, 0, 800, 900), (0, 0, 800, 900)), None),     # calc covers the terminal
        (((-50, -50, 100, 100), (60, 0, 40, 40)), (25, 25)),
    ]
    for (inside, avoid), want in beside_cases:
        got = outside_point((1600, 900), inside, avoid)
        if got != want:
            print(f"FAIL: selftest point in {inside} beside {avoid}: got {got}, want {want}")
            return EXIT_FAIL
    wm_log = ("prism-wm: desktop 1 tiled, 1 panes, focus 1 of 12\n"
              "prism-wm: chord 1\nprism-wm: asked the session: launch prismterm\n"
              "prism-wm: desktop 1 tiled, 2 panes, focus 1 of 51\n"
              "prism-wm: chord 9\nprism-wm: desktop 2 tiled, 0 panes\n")
    if chords_fired(wm_log) != [1, 9] or chords_fired("prism-wm: chord 12 does nothing in this session\n"):
        print(f"FAIL: selftest chords fired {chords_fired(wm_log)}")
        return EXIT_FAIL
    cut_short = "prism-wm: desktop 1 tiled, 3 panes, focus 1 of 17"
    if any(last_shown(cut_short[:n]) is not None for n in range(len(cut_short) + 1)):
        print("FAIL: selftest last shown: a line the guest is still writing says nothing yet")
        return EXIT_FAIL
    if last_shown(wm_log) != Shown(2, "tiled", 0, None) or last_shown("") is not None:
        print(f"FAIL: selftest last shown {last_shown(wm_log)}")
        return EXIT_FAIL
    one = Shown(1, "tiled", 1, (1, 12))
    two = Shown(1, "tiled", 2, (1, 51))
    step_cases = [
        (CHORD_STEPS[0], one, [one], two, True),                                   # Alt+Enter adds a pane
        (CHORD_STEPS[0], one, [one], one, False),                                  # nothing came
        (CHORD_STEPS[2], two, [two], Shown(1, "columns", 2, (1, 51)), True),
        (CHORD_STEPS[4], two, [two], Shown(1, "tiled", 2, (1, 12)), True),         # the focus moved
        (CHORD_STEPS[5], Shown(1, "tiled", 2, (1, 12)), [two, Shown(1, "tiled", 2, (1, 12))], two, True),
        (CHORD_STEPS[8], two, [two], two, True),                                   # moved, focus kept
        (CHORD_STEPS[14], two, [two], Shown(2, "tiled", 0, None), True),           # Alt+2
        (CHORD_STEPS[14], two, [two], Shown(3, "tiled", 0, None), False),
        (CHORD_STEPS[-1], Shown(10, "tiled", 0, None), [two, Shown(10, "tiled", 0, None)], two, True),
        (CHORD_STEPS[-1], Shown(10, "tiled", 0, None), [two, Shown(10, "tiled", 0, None)], one, False),
    ]
    for step, before, history, now, want in step_cases:
        if step.expect(before, history, now) != want:
            print(f"FAIL: selftest chord step {step.label} {before} -> {now}: want {want}")
            return EXIT_FAIL
    if [s.action for s in CHORD_STEPS[14:]] != list(range(9, 18)) + [8]:
        print(f"FAIL: selftest desktop chord values {[s.action for s in CHORD_STEPS[14:]]}")
        return EXIT_FAIL
    if [s.keys for s in CHORD_STEPS[14:]] != [f"alt-{n}" for n in (2, 3, 4, 5, 6, 7, 8, 9, 0, 1)]:
        print(f"FAIL: selftest desktop chord keys {[s.keys for s in CHORD_STEPS[14:]]}")
        return EXIT_FAIL
    canvas = _blank_rgb(8, 8, (10, 20, 30))
    if drawn_in(8, bytes(canvas), (2, 2, 3, 3)):
        print("FAIL: selftest drawn_in: one colour is no drawing")
        return EXIT_FAIL
    canvas[(3 * 8 + 3) * 3] = 200
    if not drawn_in(8, bytes(canvas), (2, 2, 3, 3)) or drawn_in(8, bytes(canvas), (5, 5, 2, 2)):
        print("FAIL: selftest drawn_in: a second colour inside the rect, and only there")
        return EXIT_FAIL
    made = ("prismd: surface 1 1600x900 role 2 stride 6400 buffers 2, connection 3 at 0,0\n"
            "prismd: surface 1 960x640 role 1 stride 3840 buffers 2, connection 4 at 320,130\n")
    moved = made + "prismd: placed surface 1 of 14 at 800,0 800x900\n"
    window_cases = [
        (made, (320, 130, 960, 640)),                 # centred where prismd made it
        (moved, (800, 0, 800, 900)),                  # then placed, named by its pid
        (moved.replace("of 14", "of 4"), (800, 0, 800, 900)),   # or its connection
        (moved.replace("of 14", "of 9"), (320, 130, 960, 640)),  # another client's place
        (made.split("\n", 1)[0], None),               # only the terminal's surface yet
    ]
    for text, want in window_cases:
        if window_rect(text, 4, 14) != want:
            print(f"FAIL: selftest window rect {text!r}: got {window_rect(text, 4, 14)}, want {want}")
            return EXIT_FAIL
    made = "prismd: surface 1 1600x900 role 1 stride 6400 buffers 2, connection 65544 at 0,0\n"
    other = "prismd: placed surface 1 of 14 at 0,0 796x900\n"
    place_cases = [
        (made, True),
        (made + other, True),                                                       # another client's Place
        (made + other + "prismd: placed surface 1 of 27 at 804,0 796x900\n", False),
        (made.replace("role 1", "role 2"), False),                                  # fullscreen: never placed
        (made.replace("1600x900", "960x640"), False),                               # keeps its own size
    ]
    for text, want in place_cases:
        if awaits_place(text, 65544, 27, (1600, 900)) != want:
            print(f"FAIL: selftest awaits a place {text!r}: want {want}")
            return EXIT_FAIL
    if not revoked("prismd: connection 7 revoked\n", 7) or revoked("prismd: connection 17 revoked\n", 7):
        print("FAIL: selftest revoked names one connection")
        return EXIT_FAIL
    if launch_line(DOOM_APP) != 'printf "\\033]5466;$PRISM_CONTROL_TOKEN;launch doom\\007"':
        print(f"FAIL: selftest launch line {launch_line(DOOM_APP)!r}")
        return EXIT_FAIL
    tile = bytes((0xE0, 0x30, 0x7A) * 6 + (0x30, 0xB0, 0x50) * 2 + (0x34, 0xB4, 0x4C) + (0, 0, 0))
    if colour_count(tile, VIEW_PNG_RGB, 0) != 6 or colour_count(tile, VIEW_JPEG_RGB, 0) != 2 \
            or colour_count(tile, VIEW_JPEG_RGB, VIEW_JPEG_TOLERANCE) != 3:
        print("FAIL: selftest colour_count: exact and within tolerance")
        return EXIT_FAIL
    if not area_is(VIEW_AREA + 500, VIEW_AREA) or area_is(VIEW_ZOOMED_AREA, VIEW_AREA) \
            or not area_is(VIEW_ZOOMED_AREA - 100, VIEW_ZOOMED_AREA):
        print("FAIL: selftest area_is: an edge apart is the picture, a zoom step is not")
        return EXIT_FAIL
    if not _overlay_selftest() or not _glass_selftest():
        return EXIT_FAIL
    if not _vkwin_selftest():
        return EXIT_FAIL
    wrong = editor_screen.selftest() or _note_selftest()
    if wrong is not None:
        print(f"FAIL: selftest editor window: {wrong}")
        return EXIT_FAIL
    if not _view_selftest():
        return EXIT_FAIL
    if readable(["m6-ok", ""]) <= readable(["????? ??", "?  ???", "??"]):
        print("FAIL: selftest readable: rows of unknown cells are not text")
        return EXIT_FAIL
    menu = _blank_rgb(64, 48, (40, 40, 40))
    if doom_menu_shown(Frame(64, 48, bytes(menu))):
        print("FAIL: selftest doom_menu_shown: one solid colour is DOOM loading")
        return EXIT_FAIL
    menu[:3] = bytes((255, 255, 255))
    if not doom_menu_shown(Frame(64, 48, bytes(menu))):
        print("FAIL: selftest doom_menu_shown: ink on one colour is the menu")
        return EXIT_FAIL
    halves = (bytes((40, 40, 40)) * 32 + bytes((9, 9, 9)) * 32) * 48
    if doom_menu_shown(Frame(64, 48, halves)):
        print("FAIL: selftest doom_menu_shown: two halves of a screen are no menu")
        return EXIT_FAIL
    if not _tile_selftest():
        return EXIT_FAIL
    if greeter_screen(Frame(64, 48, bytes(_blank_rgb(64, 48, prism_session.FBCON_BG)))) is not None:
        print("FAIL: selftest greeter_screen: a bare console is neither the splash nor the login")
        return EXIT_FAIL
    # Two shots of the old desktop before prismd composites the new one are
    # not the new desktop settled.
    settle = Settle(unlike=1)
    if [settle.see(s) for s in (1, 1, 2, 2)] != [None, None, None, 2]:
        print("FAIL: selftest Settle: the old screen twice is not the new one settled")
        return EXIT_FAIL
    settle = Settle()
    if [settle.see(s) for s in (3, 4, 4)] != [None, None, 4]:
        print("FAIL: selftest Settle: two shots in a row that agree are settled")
        return EXIT_FAIL
    clip_cases = [
        (copied_lines, ["clipword", "~>", ""], True),
        (copied_lines, ["clipword", "~> echo", ""], False),
        (copied_lines, ["~> clear; echo clipword", "clipword", "~>"], False),
        (pasted_at_prompt, ["  Type 'help'", "", "~> clipword ~>", ""], True),
        (pasted_at_prompt, ["/> clipword ~/src>"], True),
        (pasted_at_prompt, ["~> clipword", "rzsh: clipword: not found", "~> ~>"], False),
        (pasted_at_prompt, ["~> clipword > b"], False),
        (pasted_at_prompt, ["~>"], False),
        (pasted_at_prompt, [], False),
    ]
    for verdict, lines, want in clip_cases:
        if verdict(lines) != want:
            print(f"FAIL: selftest {verdict.__name__} {lines!r}: want {want}")
            return EXIT_FAIL
    files_cases = [
        ("prism-wm: launcher files for e1m1: 1\n", 1),
        ("prism-wm: launcher files for e1: 0\nprism-wm: launcher files for e1m1: 2\n", 2),
        ("prism-wm: launcher files for e1m1: 0\n", 0),
        ("prism-wm: launcher files for e1m: 3\n", None),
        ("prism: launcher files for e1m1: 1\n", None),
        ("", None),
    ]
    frame_cases = [
        ("prism-wm: the launcher's frame committed 812 us after Alt+`, 640 us of them on a CPU\n",
         LauncherFrame(wall_us=812, cpu_us=640)),
        ("prism-wm: the launcher's frame committed 9 us after Alt+`, 7 us of them on a CPU\n"
         "prism-wm: the launcher's frame committed 20000 us after Alt+`, 8123 us of them on a CPU\n",
         LauncherFrame(wall_us=20000, cpu_us=8123)),
        ("prism-wm: the launcher's frame committed 812 us after Alt+`\n", None),
        ("prism-wm: the launcher is up\n", None),
    ]
    for text, want in frame_cases:
        if launcher_frame(text) != want:
            print(f"FAIL: selftest launcher frame {text!r}: got {launcher_frame(text)}, want {want}")
            return EXIT_FAIL
    for text, want in files_cases:
        if files_listed(text, FIND_QUERY) != want:
            print(f"FAIL: selftest files listed {text!r}: got {files_listed(text, FIND_QUERY)}, want {want}")
            return EXIT_FAIL
    music_log = ("session: launched jamz, pid 16\njamz-window: another program is using the audio output\n"
                 "session: pid 16 takes its app's opens\n")
    if not takes_opens(music_log, 16) or takes_opens(music_log, 1):
        print(f"FAIL: selftest takes-opens {music_log!r}")
        return EXIT_FAIL
    if jamz_failure(music_log) != "jamz-window: another program is using the audio output":
        print(f"FAIL: selftest jamz failure {jamz_failure(music_log)!r}")
        return EXIT_FAIL
    if track_sent(16) != f"session: sent `open {TRACK_WAV}` to pid 16":
        print(f"FAIL: selftest track sent {track_sent(16)!r}")
        return EXIT_FAIL
    moved_log = ("kfs: /home/jimmy: unlocked\n"
                 "kfs: /home/harland: its own dataset now, 2104 files moved in, 812 ms\n")
    if (home_moved(moved_log, "/home/harland") != HomeMoved(2104, 812)
            or home_moved(moved_log, "/home/jimmy") is not None):
        print(f"FAIL: selftest home moved {moved_log!r}")
        return EXIT_FAIL
    print("PASS: M1.5 harness selftest (ready line, prismd pid, readback, echo/clear/tab/colour, glass over the wallpaper, doom launch and connection, session lock, the apps on the image, key budget, gpu verdict, pane gpu verdict, calc float, calc's button centres, picture area, the gate BMP's corners and pan, its places under the mouse, the GIF's frames, edit window, the note's cells, cursor, selection and serial marks, clipboard copy and paste, launcher files, launcher frame, switch frame rate, doom's menu, a window's face, music opens, a home moved, tiled borders)")
    return 0


def _view_frame(width: int, height: int, at: tuple[int, int], shown: tuple[int, int],
                scale: float, origin: tuple[float, float], turned: bool) -> "Frame":
    """A screen of `width` x `height` over the desktop's grey, showing the
    gate BMP as displayed (`turned` or not) in a `shown` box at `at`, its
    pixel (`origin`) at the box's top left and `scale` screen pixels to the
    source pixel."""
    rgb = _blank_rgb(width, height, (0x40, 0x40, 0x40))
    for y in range(shown[1]):
        for x in range(shown[0]):
            colour = gate_shown_rgb(int(origin[0] + x / scale), int(origin[1] + y / scale), turned)
            i = ((at[1] + y) * width + at[0] + x) * 3
            rgb[i:i + 3] = bytes(colour)
    return Frame(width, height, bytes(rgb))


def _view_selftest() -> bool:
    """The gate BMP's corners, fitted upright and turned, and its centre
    at 1:1 as the arrows pan it, against screens drawn as the viewer would
    draw them; and the GIF's two frames told apart."""
    # A quarter turn clockwise: the source's top left goes to the top right,
    # its bottom left to the top left, and its centre stays put
    # (imgview's test_gate_fixtures puts source (540, 901) under the canvas's
    # centre at 1:1).
    last_x, last_y = gate.BMP_SIZE[0] - 1, gate.BMP_SIZE[1] - 1
    turn_cases = [((last_y, 0), (0, 0)), ((0, 0), (0, last_y)),
                  ((last_y, last_x), (last_x, 0)), ((901, 540), (540, 900))]
    for shown, source in turn_cases:
        if gate_shown_rgb(shown[0], shown[1], True) != gate.band_rgb(*source):
            print(f"FAIL: selftest gate_shown_rgb: displayed {shown} turned is not source {source}")
            return False
    upright = _view_frame(480, 400, (120, 10), (216, 360), 0.2, (0, 0), False)
    turned = _view_frame(480, 400, (60, 80), (360, 216), 0.2, (0, 0), True)
    if band_box(upright) != (120, 10, 335, 369):
        print(f"FAIL: selftest band_box: got {band_box(upright)}, want (120, 10, 335, 369)")
        return False
    stray = Frame(240, 200, bytes(_blank_rgb(240, 200, gate.band_rgb(0, 0))[:3 * 240 * 3]) + bytes(3 * 240 * 197))
    if band_box(stray) is not None or band_box(Frame(8, 8, bytes(8 * 8 * 3))) is not None:
        print("FAIL: selftest band_box: three stray rows of band colour are no picture, nor is none")
        return False
    if corners_verdict(upright, False) is not None or corners_verdict(turned, True) is not None:
        print(f"FAIL: selftest corners_verdict: {corners_verdict(upright, False)} / {corners_verdict(turned, True)}")
        return False
    if corners_verdict(upright, True) is None or corners_verdict(turned, False) is None:
        print("FAIL: selftest corners_verdict: the picture the other way up is not it")
        return False
    unturned = _view_frame(480, 400, (60, 80), (360, 216), 0.2, (0, 0), False)
    if corners_verdict(unturned, True) is None:
        print("FAIL: selftest corners_verdict: an upright picture's colours in a turned box are not it")
        return False
    width, height = gate_shown_size(True)
    for pan in ((0, 0), (0, VIEW_PAN_STEP), (VIEW_PAN_STEP, VIEW_PAN_STEP)):
        origin = (width // 2 + pan[0] - 120, height // 2 + pan[1] - 90)
        canvas = _view_frame(240, 200, (0, 10), (240, 180), 1.0, origin, True)
        if centre_verdict(canvas, pan) is not None:
            print(f"FAIL: selftest centre_verdict {pan}: {centre_verdict(canvas, pan)}")
            return False
        if pan != (0, 0) and centre_verdict(canvas, (0, 0)) is None:
            print(f"FAIL: selftest centre_verdict: a pan of {pan} shows another band at the centre")
            return False
    if not _view_mouse_selftest():
        return False
    gif = [Frame(240, 200, bytes(_blank_rgb(240, 200, (0x40, 0x40, 0x40))))]
    for colour in gate.GIF_FRAME_RGB:
        rgb = _blank_rgb(240, 200, (0x40, 0x40, 0x40))
        for y in range(50, 50 + gate.GIF_SIZE[1]):
            rgb[(y * 240 + 60) * 3:(y * 240 + 60 + gate.GIF_SIZE[0]) * 3] = bytes(colour) * gate.GIF_SIZE[0]
        gif.append(Frame(240, 200, bytes(rgb)))
    if [gif_frame_shown(f) for f in gif] != [None, 0, 1]:
        print(f"FAIL: selftest gif_frame_shown: got {[gif_frame_shown(f) for f in gif]}, want [None, 0, 1]")
        return False
    return True


def _view_mouse_selftest() -> bool:
    """The mouse legs' places against screens drawn as imgview would draw
    them, and as it would had it zoomed about the centre, missed a notch or
    dropped the drag."""
    canvas = view_canvas((20, 10, 600, 440), view_toolbar())
    if canvas != (20, 50, 600, 400):
        print(f"FAIL: selftest view_canvas: {canvas}")
        return False

    def drawn(place: ViewPlace) -> Frame:
        x, y, w, h = canvas
        origin = ((x - place.origin[0]) / place.scale, (y - place.origin[1]) / place.scale)
        return _view_frame(640, 460, (x, y), (w, h), place.scale, origin, False)

    start = ViewPlace.actual_size(canvas)
    centre = start.centre()
    at = (centre[0] + VIEW_WHEEL_AT[0], centre[1] + VIEW_WHEEL_AT[1])
    wheeled = start.zoomed(VIEW_WHEEL_ZOOM, at)
    back = wheeled.zoomed(1.0)
    dragged = back.panned(VIEW_DRAG_BY)
    end = (centre[0] + VIEW_DRAG_BY[0], centre[1] + VIEW_DRAG_BY[1])
    shown_cases = [("1:1", start, centre, at), ("the wheel", wheeled, at, centre),
                   ("1:1 again", back, centre, at), ("the drag", dragged, centre, end)]
    for name, place, pixel, pointer in shown_cases:
        why = place.verdict(drawn(place), pixel, pointer)
        if why is not None:
            print(f"FAIL: selftest ViewPlace, {name}: {why}")
            return False
    if wheeled.reads(at) != start.reads(at):
        print("FAIL: selftest ViewPlace: a zoom about a point keeps its source pixel there")
        return False
    wrong_cases = [
        ("a zoom about the centre", wheeled, start.zoomed(VIEW_WHEEL_ZOOM), at),
        ("one notch", wheeled, start.zoomed(1.25, at), at),
        ("no drag", dragged, back, centre),
        ("a drag the other way", dragged, back.panned((-VIEW_DRAG_BY[0], -VIEW_DRAG_BY[1])), centre),
        ("a drag short of its first step", dragged,
         back.panned(tuple(d - d // DRAG_STEPS for d in VIEW_DRAG_BY)), centre),
    ]
    for name, place, shown, pixel in wrong_cases:
        if place.verdict(drawn(shown), pixel, (0, 0)) is None:
            print(f"FAIL: selftest ViewPlace: {name} is not the place asked for")
            return False
    if start.zoomed(VIEW_WHEEL_ZOOM).reads(at) == wheeled.reads(at):
        print("FAIL: selftest ViewPlace: a zoom about the centre shows the same band under the pointer")
        return False
    if back.reads(centre) == dragged.reads(centre):
        print("FAIL: selftest ViewPlace: the drag leaves the centre in its band")
        return False
    if start.panned((400, 0)).covers():
        print("FAIL: selftest ViewPlace: a picture panned off its canvas does not cover it")
        return False
    painted = bytearray(drawn(dragged).rgb)
    for row in range(prism_session.CURSOR_H):
        i = ((end[1] + row) * 640 + end[0]) * 3
        painted[i:i + 3 * prism_session.CURSOR_W] = bytes(3 * prism_session.CURSOR_W)
    if dragged.verdict(Frame(640, 460, bytes(painted)), centre, end) is not None:
        print("FAIL: selftest ViewPlace: the pointer's arrow is not the picture")
        return False
    return True


def _tile_selftest() -> bool:
    """The tile stage's reading of prismd's places and of the border's pixels."""
    log = ("prismd: placed surface 1 of 7 at 8,8 40x80\n"
           "prismd: placed surface 1 of 8 at 56,8 60x36\n"
           "prismd: placed surface 1 of 9 at 56,52 60x36\n")
    panes = [(1, 7), (1, 8), (1, 9)]
    was = Tiles((8, 8, 40, 80), (56, 8, 60, 36), (56, 52, 60, 36))
    down = Tiles(was.left, (56, 8, 60, 40), (56, 56, 60, 32))
    if tiles_of(log, panes) != was:
        print(f"FAIL: selftest tiles {tiles_of(log, panes)}")
        return False
    if tiles_of(log.splitlines()[0], panes) is not None:
        print("FAIL: selftest tiles of a log that places one of three")
        return False
    if not was.split_as_asked() or Tiles(was.left, was.lower, was.upper).split_as_asked():
        print("FAIL: selftest split: the later terminal is the lower one")
        return False
    if down.moved_down(was) != 4 or was.moved_down(was) != 0:
        print(f"FAIL: selftest border moved {down.moved_down(was)}, not 4")
        return False
    if Tiles((8, 8, 41, 80), down.upper, down.lower).moved_down(was) is not None:
        print("FAIL: selftest a resize that changed the left tile too")
        return False
    if not kept_in(["~> echo kept   ??", "kept  ?"]) or kept_in(["~/src> jecho kept", "kept"]):
        print("FAIL: selftest echo kept at a prompt a stray key reached")
        return False
    width, height = 124, 96
    ink = (10, 20, 30)
    rgb = _blank_rgb(width, height, ink)
    marked = Frame(width, height, bytes(rgb))
    x, y = was.grip()
    for d in range(-8, 9):
        at = ((y + d) * width + x) * 3
        rgb[at:at + 3] = bytes(CURSOR_OUTLINE if abs(d) == 8 else CURSOR_FILL)
    frame = Frame(width, height, bytes(rgb))
    if not row_cursor_at(frame, (x, y)) or row_cursor_at(frame, (x, y + 1)):
        print("FAIL: selftest the up-down cursor is not read at its hotspot")
        return False
    if mark_colour(marked, was) != ink or mark_colour(frame, was) is not None:
        print(f"FAIL: selftest mark colour {mark_colour(marked, was)} and {mark_colour(frame, was)}")
        return False
    return True


def _overlay_selftest() -> bool:
    """Tiles are whole over glass alone, and not under one leftover pixel."""
    width, height = 640, 400
    clean = Frame(width, height, glass_paper(width, height))
    x, y, w, h = prism_session.osd_rect("rows", _frame_face(clean), width, height)
    rgb = bytearray(clean.rgb)
    at = 3 * ((y + h - 1) * width + x + w - 1)
    rgb[at:at + 3] = bytes(prism_session.OSD_BORDER)
    if uncovered(clean, "rows") is not None or uncovered(Frame(width, height, bytes(rgb)), "rows") is None:
        print("FAIL: selftest the tiles under a layout's name")
        return False
    return True


def _glass_selftest() -> bool:
    """The glass maths against the terminal's own numbers, the decoder over
    a paper that is not one colour, and the glass verdict both ways."""
    # Theme.translucent()'s word and its blend over test_translucent_term's
    # sky, as the Ritz tests state them.
    if glass_word() != 0xE01A1A1A:
        print(f"FAIL: selftest glass word {glass_word():#010x}, want 0xe01a1a1a")
        return False
    if glass_over((0xC0, 0x60, 0x30)) != (0x31, 0x26, 0x20):
        print(f"FAIL: selftest glass over the sky {glass_over((0xC0, 0x60, 0x30))}")
        return False
    if PAPER_RGB != (0x24, 0x72, 0xC8):
        print(f"FAIL: selftest ANSI blue {PAPER_RGB}")
        return False

    face = _faces()[1]["SMALL"]
    fw, fh, _ = face
    width, height = 16 * fw, 3 * fh
    # A paper with a hard edge through the middle of each cell, the glass
    # over a wallpaper's dark and light halves, swapped from cell to cell.
    dark, light = glass_over((0x10, 0x20, 0x40)), glass_over((0xF0, 0xE0, 0xD0))
    paper = bytearray()
    for _y in range(height):
        for x in range(width):
            left = x % fw < fw // 2
            paper += bytes(dark if left != (x // fw % 2 == 1) else light)
    paper = bytes(paper)
    plain = prism_session.decode(width, height, paper, face, origin=(0, 0), cols=16, rows=3)
    papered = prism_session.decode(width, height, paper, face, origin=(0, 0), cols=16, rows=3,
                                   paper=paper)
    if all(line == "" for line in plain) or any(papered):
        print(f"FAIL: selftest decode over a paper: {plain} without it, {papered} with it")
        return False

    # The screen the gate sees: glass on rows 0 and 2, the opaque row 1.
    def frame_of(blank: bytes, corner: Rgb) -> bytes:
        rgb = bytearray(blank)
        for col in range(len(PAPER_TEXT)):
            for dx in (0, fw - 1):
                i = (fh * width + col * fw + dx) * 3
                rgb[i:i + 3] = bytes(corner)
        return bytes(rgb)

    lines = ["", PAPER_TEXT, ""]

    def verdict(rgb: bytes, under: bytes = paper) -> bool:
        return Screen(width, height, rgb, face, (0, 0), lines).glass_verdict(under)[0]

    nudged = bytearray(paper)
    centre = ((fh // 2) * width + fw // 2) * 3
    nudged[centre] = min(nudged[centre] + GLASS_TOLERANCE, 255)
    pushed = bytearray(paper)
    pushed[centre] = min(pushed[centre] + GLASS_TOLERANCE + 1, 255)
    opaque_theme = bytes(TERM_BACKGROUND) * (width * height)
    flat = bytes(dark) * (width * height)
    cases = [
        ("the glass over the wallpaper, an opaque row", frame_of(paper, PAPER_RGB), paper, True),
        ("a pixel within the tolerance", frame_of(bytes(nudged), PAPER_RGB), paper, True),
        ("a pixel past the tolerance", frame_of(bytes(pushed), PAPER_RGB), paper, False),
        ("an opaque theme", frame_of(opaque_theme, PAPER_RGB), paper, False),
        ("a wallpaper of one colour", frame_of(flat, PAPER_RGB), flat, False),
        ("the coloured row's glass", frame_of(paper, dark), paper, False),
    ]
    for label, rgb, under, want in cases:
        if verdict(rgb, under) != want:
            print(f"FAIL: selftest glass verdict, {label}: want {want}")
            return False
    # A blank terminal over the real wallpaper, which the decoder alone
    # reads as noise where the wallpaper has an edge, reads blank.
    glass_frame = Frame(320, 96, glass_paper(320, 96))
    if any(glass_frame.screen().lines):
        print(f"FAIL: selftest a blank terminal over the wallpaper reads {glass_frame.screen().lines}")
        return False
    return True


# --------------------------------------------------------------------------
# Live driver.
# --------------------------------------------------------------------------


# The boot's serial log so far, read as the v1 reader reads it.
_serial = prism_session.read_serial


@dataclass
class Watch:
    qmp_path: Path
    serial_path: Path
    shots: Path
    deadline: float
    key_budget_ms: float = KEY_BUDGET_TCG_MS
    qemu: subprocess.Popen = field(init=False)
    timeline: prism_session.Timeline = field(init=False)
    # The apps the `shell` part starts.
    shell_apps: list[str] = field(default_factory=list, init=False)
    # Each step begun with `begin`: the serial log's size then, and its name.
    marks: list[tuple[int, str]] = field(default_factory=list, init=False)
    # The display read over VNC instead of screendumps (`--vnc`).
    vnc: "vnc_screen.VncScreen | None" = field(default=None, init=False)

    def shot(self, qmp: fbcon_screen.Qmp) -> Frame | None:
        if self.vnc is not None:
            width, height, rgb = self.vnc.read()
            return Frame(width, height, rgb)
        path = self.shots / "m1.ppm"
        path.unlink(missing_ok=True)
        with self.timeline.dump():
            reply = qmp.call("screendump", filename=str(path))
        if "error" in reply or not path.exists():
            return None
        return Frame.read(path)

    def begin(self, step: str) -> None:
        """Mark `step` as starting at this point of the serial log."""
        self.marks.append((self.serial_path.stat().st_size, step))

    def write_marks(self) -> None:
        """Put the steps' lines in the serial log, once QEMU has exited."""
        if self.marks and self.serial_path.exists():
            self.serial_path.write_bytes(
                editor_screen.marked_serial(self.serial_path.read_bytes(), self.marks))

    def send(self, qmp: fbcon_screen.Qmp, keys: str) -> None:
        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(keys))

    def wait(self, qmp: fbcon_screen.Qmp, what: str, check):
        """Poll `check` until it returns something truthy, or fail."""
        self.timeline.enter(what)
        while time.monotonic() < self.deadline:
            if self.qemu.poll() is not None:
                print(f"FAIL: QEMU exited ({self.qemu.returncode}) while waiting for {what}")
                return None
            failure = session_failure(_serial(self.serial_path))
            if failure is not None:
                print(f"FAIL: the split session ended while waiting for {what}: {failure}")
                return None
            value = check(qmp)
            if value is not None and value is not False:
                return value
            time.sleep(POLL_S)
        print(f"FAIL: timed out waiting for {what}")
        return None

    def wait_frame(self, qmp: fbcon_screen.Qmp, what: str, predicate):
        def check(_qmp):
            frame = self.shot(qmp)
            if frame is None:
                return None
            return frame if predicate(frame) else None

        return self.wait(qmp, what, check)

    def login(self, qmp: fbcon_screen.Qmp, tag: str) -> bool:
        """At the greeter's login: a name, then a wrong password, which
        authd refuses no sooner than its fixed delay; then the name again
        and the right password, which brings the terminal's prompt."""
        art = _art()
        if self.wait_frame(
            qmp, f"{tag}: the greeter's login",
            lambda f: login_field(f) == art.k.name_prompt,
        ) is None:
            return False
        print(f"{tag} the login is up, one field under the bar asking for a name")
        if not self.give_name(qmp, tag):
            return False
        if not self.type_timed(qmp, tag, prism_session.WRONG):
            return False
        entered = time.monotonic()
        if self.wait_frame(
            qmp, f"{tag}: a wrong password denied",
            lambda f: login_field(f) == art.k.denied,
        ) is None:
            return False
        waited_ms = (time.monotonic() - entered) * 1000
        if waited_ms < AUTHD_REJECT_DELAY_MS:
            print(f"FAIL: {tag}: the refusal came {waited_ms:.0f} ms after Enter, "
                  f"before authd's {AUTHD_REJECT_DELAY_MS} ms delay")
            return False
        print(f"DENIED {tag.lower()}: a wrong password left the login up, "
              f"refused {waited_ms:.0f} ms after Enter (authd's delay {AUTHD_REJECT_DELAY_MS} ms)")
        if not self.give_name(qmp, tag):
            return False
        self.send(qmp, prism_session.PASSWORD)
        return True

    def give_name(self, qmp: fbcon_screen.Qmp, tag: str,
                  user: str | None = None) -> bool:
        """Type the name of `user`, or of the account the greeter's
        placeholder names, at the greeter; its password is asked for next."""
        keys = prism_session.LOGIN_NAME if user is None else type_keys(user) + " ret"
        asked = _art().k.placeholder if user is None else f"password for {user}"
        self.send(qmp, keys)
        return self.wait_frame(
            qmp, f"{tag}: the greeter to ask for the password",
            lambda f: login_field(f) == asked,
        ) is not None

    def key_to_frame(self, qmp: fbcon_screen.Qmp, probe: FieldProbe,
                     key: str) -> float | None:
        """Strike `key` and return the seconds until a `probe` read shows the
        login field changed; None when it never does. The time is taken when
        that read returns, so it bounds the latency from above."""
        baseline = probe.read()
        if baseline is None:
            return None
        start = time.monotonic()
        reply = qmp.call("send-key", keys=[{"type": "qcode", "data": key}])
        if "error" in reply:
            raise ConnectionError(f"send-key {key}: {reply['error']}")
        give_up = min(self.deadline, start + KEY_SHOW_TIMEOUT_S)
        while time.monotonic() < give_up:
            field = probe.read()
            if field is not None and field != baseline:
                return time.monotonic() - start
        return None

    def type_timed(self, qmp: fbcon_screen.Qmp, tag: str, keys: str) -> bool:
        """Type `keys` into the login one at a time, timing each key from
        send-key to the frame that shows it, then press Enter. Fails when a
        key misses the budget or the field does not read one mask per key."""
        typed = key_tokens(keys)
        first = self.shot(qmp)
        if first is None:
            print(f"FAIL: {tag}: no screendump before the first key")
            return False
        stage = _art().stage(first.width, first.height, _frame_face(first))
        probe = FieldProbe(qmp, self.shots / "m1-key.ppm", stage.field)
        lags: list[float] = []
        for n, key in enumerate(typed, start=1):
            lag = self.key_to_frame(qmp, probe, key)
            if lag is None:
                print(f"FAIL: {tag}: key {n} ({key}) never reached the login field")
                return False
            lags.append(lag * 1000)
            masks = "*" * n
            if self.wait_frame(
                qmp, f"{tag}: the field to show {masks}",
                lambda f: login_field(f) == masks,
            ) is None:
                return False
            # The key's release (send-key's hold time) lands before the next.
            time.sleep(fbcon_screen.KEY_GAP_S)
        ok, line = keylag_verdict(tag.lower(), lags, self.key_budget_ms)
        if not ok:
            print(f"FAIL: {line}, read from the {probe.how}")
            return False
        print(f"{line}, read from the {probe.how}")
        self.send(qmp, "ret")
        return True

    def wait_screen(self, qmp: fbcon_screen.Qmp, what: str, predicate):
        def check(_qmp):
            frame = self.shot(qmp)
            if frame is None:
                return None
            screen = frame.screen()
            return screen if predicate(screen) else None

        return self.wait(qmp, what, check)


def _start(args: argparse.Namespace) -> Watch | None:
    """Start QEMU with the QMP socket and serial log added; None when it
    cannot be started."""
    shots = Path(args.shots)
    shots.mkdir(parents=True, exist_ok=True)
    serial = Path(args.serial)
    serial.unlink(missing_ok=True)
    argv = args.qemu + [
        "-qmp", f"unix:{args.qmp},server=on,wait=off",
        "-serial", f"file:{serial}",
    ]
    start = time.monotonic()
    try:
        with (shots / "qemu.out").open("wb") as qemu_out:
            qemu = subprocess.Popen(
                argv, stdin=subprocess.DEVNULL,
                stdout=qemu_out, stderr=subprocess.STDOUT,
            )
    except OSError as e:
        print(f"SETUP ERROR: QEMU could not be started: {e}", file=sys.stderr)
        return None
    state = Watch(Path(args.qmp), serial, shots, start + args.timeout,
                  key_budget_ms(args.qemu, args.key_budget_ms))
    state.qemu = qemu
    state.timeline = prism_session.Timeline(start)
    return state


def _to_prompt(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """READY, SPLASH, GREETER, DENIED and TERM: boot to the user's first
    shell prompt."""
    ready = state.wait(qmp, "prismd's ready line", lambda _q: parse_ready(_serial(state.serial_path)))
    if ready is None:
        return False
    print(f"READY {ready.strip()}")

    first = state.wait_frame(qmp, "the greeter's splash", greeter_screen)
    if first is None:
        return False
    if greeter_screen(first) == "splash":
        print("SPLASH the Indium art with a translucent bar")
    else:
        print("SPLASH the Indium art with a translucent bar, already full: "
              "the login replaced the splash before a screendump saw it")

    if not state.login(qmp, "GREETER"):
        return False
    if state.wait_screen(qmp, "the prismterm shell prompt", lambda s: s.prompt_ready()) is None:
        return False
    print("TERM prismterm surface shows a shell prompt")
    return _session_job(state, qmp, 1) is not None


def _session_job(state: Watch, qmp: fbcon_screen.Qmp, nth: int) -> int | None:
    """JOB: login `nth`'s session runs in a job of its own, and every
    process prism-session connected for it is inside that job (prism-session
    asks the kernel each pid's job before it grants, and refuses one
    outside)."""
    serial = state.serial_path

    def nth_job(_q):
        jobs = session_jobs(_serial(serial))
        return jobs[nth - 1] if len(jobs) >= nth else None

    job = state.wait(qmp, f"login {nth}'s session job", nth_job)
    if job is None:
        return None
    members = state.wait(
        qmp, f"the processes of job {job}",
        lambda _q: job_members(_serial(serial), job) or None,
    )
    if members is None:
        return None
    refused = job_refusals(_serial(serial))
    if refused:
        print(f"FAIL: prism-session refused a session's process: {refused[0]}")
        return None
    pids = ", ".join(str(p) for p in members)
    print(f"JOB login {nth}'s session runs in job {job}; its processes (pids {pids}) share it")
    return job


def _signature(frame: Frame) -> int:
    return frame_signature(frame.width, frame.height, frame.rgb)


def _doom_launched(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """DOOM: prism-open asks prism-session to open the WAD, and DOOM comes
    up on it, on a display connection of its own."""
    serial = state.serial_path
    before = len(prismd_connections(_serial(serial)))
    state.send(qmp, type_keys(DOOM_OPEN) + " ret")
    launched = state.wait(
        qmp, "prism-session to launch doom",
        lambda _q: parse_launched(_serial(serial), DOOM_APP),
    )
    if launched is None:
        return False
    print(f"DOOM {DOOM_OPEN}: {launched.line}")
    conn = state.wait(
        qmp, "prismd's connection for doom",
        lambda _q: new_connection(prismd_connections(_serial(serial)), before, launched.pid),
    )
    if conn is None:
        return False
    print(f"DOOM prismd connection {conn.id} for pid {conn.pid}, beside the terminal's")
    if state.wait(
        qmp, "doom's Prism client line",
        lambda _q: DOOM_CLIENT_LINE in _serial(serial),
    ) is None:
        return False
    print(f"DOOM {DOOM_CLIENT_LINE}")
    return True


def _doom_menu(state: Watch, qmp: fbcon_screen.Qmp) -> int | None:
    """The signature of DOOM's menu once it has stayed up for
    DOOM_MENU_SETTLE_S: neither the terminal's prompt nor the solid frame
    DOOM shows while it loads. None when it never does."""
    up_since: list[float] = []

    def check(_qmp) -> int | None:
        frame = state.shot(qmp)
        if frame is None:
            return None
        if frame_is_solid(frame.width, frame.height, frame.rgb) or frame.screen().prompt_ready():
            up_since.clear()
            return None
        if not up_since:
            up_since.append(time.monotonic())
        if time.monotonic() - up_since[0] < DOOM_MENU_SETTLE_S:
            return None
        return _signature(frame)

    return state.wait(qmp, "doom's menu", check)


def _doom(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """DOOM, NEWGAME, WALK, QUIT and BACK: DOOM launched from the shell
    through the session takes the screen and the keyboard, plays, quits from
    its menu, and gives both back to the terminal."""
    if not _doom_launched(state, qmp):
        return False

    menu = _doom_menu(state, qmp)
    if menu is None:
        return False
    state.send(qmp, DOOM_NEW_GAME)
    game = state.wait_frame(
        qmp, "doom's game after NEW GAME",
        lambda f: _signature(f) != menu and not frame_is_solid(f.width, f.height, f.rgb),
    )
    if game is None:
        return False
    standing = _signature(game)
    print("NEWGAME Enter on the menu's NEW GAME: the frame changed from the menu to the game")

    state.timeline.enter("doom's walk, Up held")
    held_s = hold_key(qmp, DOOM_WALK, DOOM_WALK_S)
    if state.wait_frame(
        qmp, "doom's view to move after the walk",
        lambda f: _signature(f) not in (menu, standing),
    ) is None:
        return False
    print(f"WALK held {DOOM_WALK} down for {held_s:.2f} s, one press and one release; the view moved")

    # The menu pauses the game, so the player must have coasted to a stop
    # before it opens: doom_walk_verdict counts a settled walk's distance.
    time.sleep(DOOM_COAST_S)
    serial = state.serial_path
    state.send(qmp, DOOM_QUIT_MENU)
    give_up = state.deadline
    state.deadline = min(give_up, time.monotonic() + DOOM_QUIT_TIMEOUT_S)
    reported = state.wait(
        qmp, "doom's played and fps lines after QUIT",
        lambda _q: DOOM_REPORT.search(_serial(serial)) and DOOM_FPS.search(_serial(serial)),
    )
    state.deadline = give_up
    if reported is None:
        return False
    lines = _serial(serial).splitlines()
    verdict = doom_walk_verdict(lines, held_s)
    if verdict is None:
        print("FAIL: DOOM printed no `doom: played` line on quit")
        return False
    ok, detail = verdict
    if not ok:
        print(f"FAIL: DOOM PACE {detail}")
        return False
    print(f"QUIT the menu's QUIT ended DOOM: {detail}")
    fps = next(m for m in map(DOOM_FPS.search, lines) if m)
    print(f"QUIT doom showed {fps.group(1)} frames, {fps.group(2)} fps")

    if state.wait_screen(qmp, "the terminal's prompt after doom", lambda s: s.prompt_ready()) is None:
        return False
    state.send(qmp, type_keys(BACK_COMMAND) + " ret")
    if state.wait_screen(
        qmp, "echo back typed into the terminal after doom",
        lambda s: s.has(BACK_TEXT) and s.prompt_ready(),
    ) is None:
        return False
    print("BACK the terminal's prompt is back and takes keys: focus returned to it")
    return True


# authd_swap_check's steps (projects/harland/svc/src/authd_swap_check.ritz):
# the command that asks for each, and what the serial log says once it is done:
# the successor took up the login's session, or none was swapped in.
_TOOK_UP = re.compile(r"authd: took up the kept run state: 1 sessions, 0 dropped, 0 watched")
_SEAT_AGAIN = re.compile(r"authd: the seat, pid \d+, connected again")
_ABORTED = re.compile(r"swap of authd .*aborted: the new build")
_SWAP_STEPS = {
    "swap": ("sleep 7001", (_TOOK_UP, _SEAT_AGAIN)),
    "unhealthy": ("sleep 7002", (_ABORTED,)),
    "rollback": ("sleep 7003", (_TOOK_UP, _SEAT_AGAIN)),
}


def swap_verdict(log: str, step: str) -> tuple[bool, str] | None:
    """What `log`, the serial log since `step` was asked for, says of it:
    None until authd_swap_check has said how it went and all it should show
    is there."""
    said = re.search(rf"\[authd_swap_check\] {step}: (done|FAIL[^\r\n]*)", log)
    if said is None:
        return None
    if said.group(1) != "done":
        return False, said.group(1)
    if any(shown.search(log) is None for shown in _SWAP_STEPS[step][1]):
        return None
    return True, step


def _swap_authd(state: Watch, qmp: fbcon_screen.Qmp, step: str) -> bool:
    """SWAP: one step of authd_swap_check, asked for at the terminal, and the
    session goes on: its job is not ended and its terminal takes keys."""
    since = len(_serial(state.serial_path))
    state.send(qmp, type_keys(_SWAP_STEPS[step][0]) + " ret")
    verdict = state.wait(qmp, f"authd's {step}",
                         lambda _q: swap_verdict(_serial_since(state, since), step))
    if verdict is None:
        return False
    ok, detail = verdict
    if not ok:
        print(f"FAIL: authd's {step}: {detail}")
        return False
    if _JOB_ENDED.search(_serial_since(state, since)) is not None:
        print(f"FAIL: authd's {step} ended the session")
        return False
    # Ended before the logout: a terminal stays open while anything holds it.
    state.send(qmp, "ctrl-c")
    if state.wait_screen(qmp, f"the prompt once authd's {step} is done",
                         lambda s: s.prompt_ready()) is None:
        return False
    state.send(qmp, prism_session.CLEAR)
    if state.wait_screen(qmp, f"the terminal's prompt after authd's {step}",
                         lambda s: s.cleared()) is None:
        return False
    print(f"SWAP {step}: the session goes on")
    return True


def _lock(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """LOCK, NOLEAK, WRONG, UNLOCK and NOLEAK: the shell locks the session
    and the trusted prompt takes the keyboard; a command typed there is a
    wrong password that leaves it locked, the login's password unlocks it,
    and the terminal takes keys again without having seen any typed while
    locked."""
    serial = state.serial_path
    job = session_jobs(_serial(serial))[0]
    since = len(_serial(serial))
    state.send(qmp, type_keys(LOCK_COMMAND) + " ret")
    if state.wait(
        qmp, "prismd to lock the session",
        lambda _q: _LOCKED.search(_serial(serial), since) is not None,
    ) is None:
        return False
    lock = state.wait(
        qmp, "the unlock prompt on prismd's secure layer",
        lambda _q: locked_prompt(_serial(serial), since),
    )
    if lock is None:
        return False
    if lock.job != job:
        print(f"FAIL: the unlock prompt is for job {lock.job}, not the session's job {job}")
        return False
    print("LOCK the session is locked; the trusted prompt holds the keyboard")
    print(f"LOCK prompt pid {lock.pid} for job {job} on secure connection {lock.connection}")

    # The prompt drops what is struck before it arms; then everything typed
    # goes to it, so the command is a password, and a wrong one.
    time.sleep(LOCK_ARM_S)
    state.send(qmp, type_keys(LEAK_COMMAND) + " ret")
    entered = time.monotonic()
    def answered(_q) -> UnlockLog | None:
        # A rejection is answered once prism-session refused it too; any
        # other verdict is the failure, reported as soon as it is logged.
        log = unlock_log(_serial(serial), job, since)
        if not log.verdicts or (log.verdicts[0] == "rejected" and not log.refused):
            return None
        return log

    refused = state.wait(qmp, f"authd to reject the unlock of job {job}", answered)
    if refused is None:
        return False
    waited_ms = (time.monotonic() - entered) * 1000
    if refused.verdicts[0] != "rejected":
        print(f"FAIL: authd's first unlock verdict for job {job} is {refused.verdicts[0]}, not rejected")
        return False
    if refused.prismd_unlocked or refused.job_unlocked:
        print(f"FAIL: a wrong password unlocked job {job}")
        return False
    if waited_ms < AUTHD_REJECT_DELAY_MS:
        print(f"FAIL: the unlock was refused {waited_ms:.0f} ms after Enter, "
              f"before authd's {AUTHD_REJECT_DELAY_MS} ms delay")
        return False
    frame = state.shot(qmp)
    if frame is None:
        print("FAIL: no screendump while locked")
        return False
    if leaked(frame.screen().lines):
        print(f"FAIL: `{LEAK_COMMAND}` typed while locked shows on screen")
        return False
    print("WRONG a wrong password left the session locked")

    def unlocked(_q) -> bool:
        log = unlock_log(_serial(serial), job, since)
        return "accepted" in log.verdicts and log.prismd_unlocked and log.job_unlocked

    state.send(qmp, prism_session.PASSWORD)
    if state.wait(
        qmp, f"authd to accept the unlock of job {job} and the session to unlock", unlocked,
    ) is None:
        return False
    print("UNLOCK the login password unlocked the session")

    if state.wait_screen(qmp, "the terminal's prompt after unlock", lambda s: s.prompt_ready()) is None:
        return False
    state.send(qmp, type_keys(UNLOCKED_COMMAND) + " ret")
    back = state.wait_screen(
        qmp, "echo unlocked typed into the terminal after unlock",
        lambda s: s.has(UNLOCKED_TEXT) and s.prompt_ready(),
    )
    if back is None:
        return False
    if leaked(back.lines):
        print(f"FAIL: `{LEAK_COMMAND}`, typed while locked, reached the terminal")
        return False
    print("NOLEAK no key typed while locked reached the terminal; it takes keys again")
    return True


# What `ls /` lists in a login's session: the first component of each mount of
# its view (projects/authd/lib/view.ritz session_mounts) and of its owner
# record (/run). /share, /lib and /src are listed only on an image that has
# them.
MOUNTS_COMMAND = "ls /"
LOGIN_HOME = "/home/harland"
MOUNTS_NAMES = {"bin/", "etc/", "dev/", "home/", "sys/", "run/", "var/"}
MOUNTS_OPTIONAL = {"share/", "lib/", "src/"}


def mounts_listed(lines: list[str]) -> bool:
    """Whether what `ls /` printed, up to the prompt that followed it, is
    exactly the session's view."""
    typed = [i for i, line in enumerate(lines) if line.rstrip().endswith(MOUNTS_COMMAND)]
    if not typed:
        return False
    names: set[str] = set()
    for line in lines[typed[-1] + 1:]:
        if starts_with_prompt(line):
            return names - MOUNTS_OPTIONAL == MOUNTS_NAMES
        names.update(line.split())
    return False


def _logged_out(state: Watch, qmp: fbcon_screen.Qmp, first_job: int) -> bool:
    """LOGOUT, GONE, SAMEPID and RELOGIN: the login in `first_job` ended, the
    greeter is back under the same prismd, and it logs in again."""
    serial = state.serial_path
    if not state.login(qmp, "LOGOUT"):
        return False
    if state.wait(
        qmp, f"authd to see job {first_job} end",
        lambda _q: first_job in jobs_ended(_serial(serial)),
    ) is None:
        return False
    print(f"GONE job {first_job} ended with every process in it, and the greeter is back")
    pid = one_prismd(_serial(serial))
    if pid is None:
        print(f"FAIL: prismd did not persist across the logout: ready pids "
              f"{prismd_pids(_serial(serial))}")
        return False
    print(f"SAMEPID one prismd, pid {pid}, served both logins")
    if state.wait_screen(qmp, "the second login's prompt", lambda s: s.prompt_ready()) is None:
        return False
    second_job = _session_job(state, qmp, 2)
    if second_job is None:
        return False
    if second_job == first_job:
        print(f"FAIL: the second login reused job {first_job}")
        return False
    print(f"RELOGIN the right password opened a new terminal in a new job, {second_job}")
    return True


def _second_terminal(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """SECOND: `/bin/prismterm` typed at the shell opens a second terminal,
    on a connection prism-session made for it in the session's job; `exit`
    there closes it and the first one's prompt is back."""
    serial = state.serial_path
    since = len(_serial(serial))
    before = len(prismd_connections(_serial(serial)))
    state.send(qmp, type_keys("clear; /bin/prismterm") + " ret")
    opened = _open_window(state, qmp, "the second terminal", before, since, None)
    if opened is None:
        return False
    conn, rect = opened
    job = session_jobs(_serial(serial))[0]
    if conn.pid not in job_members(_serial(serial), job):
        print(f"FAIL: SECOND pid {conn.pid} is not one prism-session connected for job {job}")
        return False
    if _window_shows(state, qmp, "the second terminal's prompt", rect, terminal_lines,
                     lambda lines: any(starts_with_prompt(line) for line in lines)) is None:
        return False
    state.send(qmp, prism_session.EXIT)
    if state.wait(qmp, "the second terminal to give its connection back",
                  lambda _q: revoked(_serial_since(state, since), conn.id) or None) is None:
        return False
    if state.wait_screen(qmp, "the first terminal's prompt", lambda s: s.cleared()) is None:
        return False
    print(f"SECOND a prismterm typed at the shell opened beside the first (prismd connection {conn.id} "
          f"for pid {conn.pid} of job {job}), and `exit` closed it")
    return True


def watch(args: argparse.Namespace) -> int:
    state = _start(args)
    if state is None:
        return EXIT_SETUP
    qemu = state.qemu
    serial = state.serial_path
    try:
        qmp = fbcon_screen.Qmp(args.qmp, state.deadline)
        if not _to_prompt(state, qmp):
            return EXIT_FAIL

        state.send(qmp, type_keys("pwd") + " ret")
        if state.wait_screen(qmp, f"`pwd` to print {LOGIN_HOME}",
                             lambda s: s.has(LOGIN_HOME)) is None:
            return EXIT_FAIL
        print(f"PWD the terminal's shell starts in {LOGIN_HOME}")

        state.send(qmp, prism_session.TAB_COMMAND)
        if state.wait_screen(
            qmp, "TAB to complete ec -> echo",
            lambda s: any((prompt_command(ln) or "").startswith(prism_session.TAB_COMMAND_TEXT)
                          for ln in s.lines),
        ) is None:
            return EXIT_FAIL
        print("TAB ec<TAB> completed to echo")

        # The tab completed `echo` in place; finish the command on that line.
        state.send(qmp, prism_session.ECHO_REST)
        if state.wait_screen(
            qmp, "the echo output on screen",
            lambda s: s.has("hi") and s.prompt_ready(),
        ) is None:
            return EXIT_FAIL
        print("ECHO echoed output appears in the framebuffer")

        state.send(qmp, type_keys(MOUNTS_COMMAND) + " ret")
        if state.wait_screen(qmp, "`ls /` to list the session's view",
                             lambda s: mounts_listed(s.lines)) is None:
            return EXIT_FAIL
        print("MOUNTS `ls /` listed the way to the session's mounts and nothing else")

        state.send(qmp, prism_session.CLEAR)
        if state.wait_screen(qmp, "clear to leave one prompt", lambda s: s.cleared()) is None:
            return EXIT_FAIL
        print("CLEAR left the screen blank but for one prompt")

        state.send(qmp, type_keys("printf '\\033[31mRED\\033[0m\\n'") + " ret")
        if state.wait_screen(
            qmp, "RED drawn in red ink",
            lambda s: s.has("RED") and s.has_red_text("RED"),
        ) is None:
            return EXIT_FAIL
        print("COLOUR printed RED in red ink")

        state.send(qmp, type_keys(PAPER_PRINTF) + " ret")
        papered = state.wait_screen(qmp, f"{PAPER_TEXT} on a background of its own",
                                    lambda s: s.has(PAPER_TEXT))
        if papered is None:
            return EXIT_FAIL
        ok, line = papered.glass_verdict(glass_paper(papered.width, papered.height))
        if not ok:
            print(f"FAIL: prismterm's background: {line}")
            return EXIT_FAIL
        print(f"GLASS {line}")

        if not _swap_authd(state, qmp, "swap") or not _lock(state, qmp):
            return EXIT_FAIL
        for step in ("unhealthy", "rollback"):
            if not _swap_authd(state, qmp, step):
                return EXIT_FAIL

        if not _doom(state, qmp):
            return EXIT_FAIL

        if not _second_terminal(state, qmp):
            return EXIT_FAIL

        first_job = session_jobs(_serial(serial))[0]
        state.send(qmp, prism_session.EXIT)
        if not _logged_out(state, qmp, first_job):
            return EXIT_FAIL

        print("PASS: make prism boots splash, greeter, a live shell in a prismterm surface, "
              "DOOM launched beside it and back, and back to the greeter")
        return 0
    except (OSError, ConnectionError) as e:
        print(f"FAIL: QMP: {e}")
        return EXIT_FAIL
    finally:
        state.timeline.enter("stop")
        qemu.kill()
        qemu.wait()
        print(state.timeline.report(state.shots))


def _gpu_probe(state: Watch, qmp: fbcon_screen.Qmp, app: str, granted: bool, tag: str) -> bool:
    """Launch `app` from the shell and judge its run by gpu_verdict."""
    serial = state.serial_path
    since = len(_serial(serial))
    state.send(qmp, type_keys(launch_line(app)) + " ret")
    verdict = state.wait(qmp, f"{app}'s GPU request", lambda _q: gpu_verdict(_serial(serial)[since:], granted))
    if verdict is None:
        return False
    ok, detail = verdict
    if not ok:
        print(f"FAIL: {tag} {app}: {detail}")
        return False
    print(f"{tag} {app} {detail}")
    return True


def _pane_gpu(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """Type PANE_GPU_LINE at the shell and judge it by pane_gpu_verdict."""
    serial = state.serial_path
    since = len(_serial(serial))
    state.send(qmp, type_keys(PANE_GPU_LINE) + " ret")
    verdict = state.wait(qmp, "the pane program's GPU request",
                         lambda _q: pane_gpu_verdict(_serial(serial)[since:]))
    if verdict is None:
        return False
    ok, detail = verdict
    if not ok:
        print(f"FAIL: GPUPANE {detail}")
        return False
    print(f"GPUPANE vulkan-samples {detail}")
    return True


def _run(state: Watch, qmp: fbcon_screen.Qmp, command: str, *wants: str) -> Screen | None:
    """Type `command` at a cleared screen and wait for every line of `wants`
    and the next prompt."""
    state.send(qmp, type_keys(f"clear; {command}") + " ret")
    return state.wait_screen(
        qmp, f"`{command}` to print {' and '.join(wants)}",
        lambda s: all(s.has(w) for w in wants) and s.prompt_ready(),
    )


def _wait_elevation(state: Watch, qmp: fbcon_screen.Qmp, since: int, event: str,
                    outcome: str | None = None) -> Elevation | None:
    named = f"{event} ({outcome})" if outcome else event
    return state.wait(qmp, f"the elevation log to show {named}",
                      lambda _q: elevated(_serial_since(state, since), event, outcome))


def _raise_prompt(state: Watch, qmp: fbcon_screen.Qmp, since: int) -> int | None:
    """Wait for the elevation prompt started after `since`, strike the
    Secure Attention chord at it, and leave it armed: its connection."""
    conn = state.wait(qmp, "the elevation prompt on prismd's secure layer",
                      lambda _q: elevation_prompt(_serial_since(state, since)))
    if conn is None:
        return None
    state.send(qmp, SECURE_ATTENTION)
    if not _wait_line(state, qmp, PROMPT_RAISED, since):
        return None
    time.sleep(LOCK_ARM_S)
    return conn


def _elevate_swapped(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """SWAP and LOCK."""
    return _swap_authd(state, qmp, "swap") and _lock(state, qmp)


def _elevate_plain(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    if _run(state, qmp, HOLDS_COMMAND, HOLDS_NONE, CHILD_NONE) is None:
        return False
    if _run(state, qmp, POWEROFF_COMMAND, POWEROFF_REFUSED) is None:
        return False
    print("PLAIN a command at the shell holds no POWER, and its poweroff is EPERM")
    return True


def _elevate_once(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """PROMPT, WRONG, GRANT, NOPASS, REVOKE and NOLEAK."""
    since = len(_serial(state.serial_path))
    state.send(qmp, type_keys(f"clear; sudo --power -- {HOLDS_COMMAND}") + " ret")
    conn = _raise_prompt(state, qmp, since)
    if conn is None:
        return False
    asked = elevated(_serial_since(state, since), "request")
    if asked is None or (asked.app, asked.kind) != ("prismterm", "power"):
        print(f"FAIL: the request in the elevation log is {asked}")
        return False
    print(f"PROMPT sudo's request put prism-prompt on the secure layer, connection {conn}, "
          "and Ctrl+Alt+Del raised it")

    state.send(qmp, type_keys(LEAK_COMMAND) + " ret")
    job = session_jobs(_serial(state.serial_path))[0]
    if state.wait(qmp, f"authd to reject the password for job {job}",
                  lambda _q: unlock_log(_serial(state.serial_path), job, since).verdicts or None) != ("rejected",):
        print("FAIL: authd did not reject the wrong password")
        return False
    if elevated(_serial_since(state, since), "grant") is not None:
        print("FAIL: a wrong password was granted")
        return False
    print("WRONG a wrong password at the prompt granted nothing")

    time.sleep(LOCK_ARM_S)
    state.send(qmp, prism_session.PASSWORD)
    granted = _wait_elevation(state, qmp, since, "grant")
    if granted is None:
        return False
    screen = state.wait_screen(
        qmp, "the elevated command to say what it holds",
        lambda s: (s.has(HOLDS_POWER) or s.has(HOLDS_NONE)) and (s.has(CHILD_HOLDS) or s.has(CHILD_NONE))
        and s.prompt_ready())
    if screen is None:
        return False
    if not screen.has(HOLDS_POWER):
        print("FAIL: the command sudo ran does not hold the POWER granted")
        return False
    print(f"GRANT the login's password granted power to sudo, pid {granted.pid}, and its command holds it")
    if screen.has(CHILD_HOLDS):
        print("FAIL: the program the elevated command started holds POWER too")
        return False
    print("NOPASS the program the elevated command started holds no POWER")
    if _wait_elevation(state, qmp, since, "revoke", "holder-exited") is None:
        return False
    print("REVOKE the grant was revoked when the command exited")
    if leaked(screen.lines):
        print(f"FAIL: `{LEAK_COMMAND}`, typed at the prompt, reached the terminal")
        return False
    print("NOLEAK no key typed at the prompt reached the terminal")
    return True


def _elevate_lease(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    since = len(_serial(state.serial_path))
    state.send(qmp, type_keys(f"clear; {LEASE_COMMAND}") + " ret")
    if _raise_prompt(state, qmp, since) is None:
        return False
    state.send(qmp, prism_session.PASSWORD)
    if state.wait_screen(qmp, "the leased command to lose POWER",
                         lambda s: s.has(LEASE_RUNNING) and s.has(LEASE_ENDED) and s.prompt_ready()) is None:
        return False
    if _wait_elevation(state, qmp, since, "expire") is None:
        return False
    print(f"EXPIRE a {LEASE_S} s lease ended under the running command, and its POWER went with it")
    return True


def _elevate_refused(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    since = len(_serial(state.serial_path))
    if _run(state, qmp, DISPLAY_COMMAND, DISPLAY_REFUSED) is None:
        return False
    if _run(state, qmp, CLOCK_COMMAND, CLOCK_REFUSED) is None:
        return False
    if _ELEVATION_PROMPT.search(_serial_since(state, since)):
        print("FAIL: a refused request raised the prompt")
        return False
    print("REFUSE a DISPLAY is not-allowed and an ungrantable kind scope-unsupported, and neither prompted")
    return True


def _elevate_cover(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """COVER: the probe attacks the prompt it raised."""
    since = len(_serial(state.serial_path))
    state.send(qmp, type_keys(launch_line(PROBE_APP)) + " ret")
    if _raise_prompt(state, qmp, since) is None:
        return False
    if not _wait_line(state, qmp, COVER_UP, since):
        return False
    state.send(qmp, type_keys(LEAK_COMMAND))
    time.sleep(LOCK_ARM_S)
    frame = state.shot(qmp)
    if frame is None:
        print("FAIL: no screendump of the attacked prompt")
        return False
    ok, line = cover_verdict(frame)
    if not ok:
        print(f"FAIL: the client's cover is not under the scrim and the prompt: {line}")
        return False
    # Typing at the prompt since the chord raised it does not disarm it: the
    # next chord cancels, whatever was struck between.
    state.send(qmp, SECURE_ATTENTION)
    if not _wait_line(state, qmp, COVER_CANCELLED, since):
        return False
    if COVER_KEY_EARLY in _serial_since(state, since):
        print("FAIL: a key typed at the prompt reached the client covering it")
        return False
    whole = state.wait_frame(
        qmp, "the same surface to fill the screen once the prompt is gone",
        lambda f: area_is(colour_count(f.rgb, COVER_RGB, COVER_TOLERANCE), f.width * f.height))
    if whole is None:
        return False
    state.send(qmp, "x")
    if not _wait_line(state, qmp, COVER_KEY_LATE, since):
        return False
    print(f"COVER the newest surface over the whole screen stayed under the scrim and the prompt ({line}) "
          "and got no key; with the prompt cancelled it filled the screen and got the next one")
    return state.wait_screen(qmp, "the terminal once the client is gone", lambda s: s.prompt_ready()) is not None


def _elevate_log(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    if LOG_LOST in _serial(state.serial_path):
        print("FAIL: a line did not reach the account's elevation log")
        return False
    wants = ("event=grant", "event=expire", "event=cancel")
    state.send(qmp, type_keys(ELEVATION_LOG_COMMAND) + " ret")
    if state.wait_screen(qmp, "the account's elevation log on the screen",
                         lambda s: all(any(w in line for line in s.lines) for w in wants)
                         and s.prompt_ready()) is None:
        return False
    print("LOG the account's elevation log holds the grant, the expiry and the cancel")
    return True


def _prompt_shows(state: Watch, qmp: fbcon_screen.Qmp, phrase: str) -> bool:
    """Whether the trusted prompt on screen shows `phrase`."""
    shown = state.wait_frame(qmp, "the phrase on the trusted prompt", prompt_phrase)
    if shown is None:
        return False
    if prompt_phrase(shown) != phrase:
        print(f"FAIL: the prompt shows the phrase {prompt_phrase(shown)!r}, not {phrase!r}")
        return False
    return True


def _run_phrase(state: Watch, qmp: fbcon_screen.Qmp, password: str, want: str) -> bool:
    """`phrase` at the shell, `password` and NEW_PHRASE typed at what it
    asks, to the line `want`."""
    state.send(qmp, type_keys("clear; phrase") + " ret")
    if state.wait_screen(qmp, "phrase to ask for the password", lambda s: s.has("password:")) is None:
        return False
    state.send(qmp, password)
    asked = state.wait_screen(qmp, "phrase to ask for the new phrase", lambda s: s.has("new phrase:"))
    if asked is None:
        return False
    if not asked.has("password:"):
        print("FAIL: the password typed at phrase shows on the screen")
        return False
    state.send(qmp, type_keys(NEW_PHRASE) + " ret")
    return state.wait_screen(qmp, f"phrase to print {want!r}",
                             lambda s: s.has(want) and s.prompt_ready()) is not None


def _elevate_phrase(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """PHRASE, up to the next login; _elevate_poweroff's prompt shows the
    change."""
    since = len(_serial(state.serial_path))
    state.send(qmp, type_keys(f"clear; sudo --power -- {HOLDS_COMMAND}") + " ret")
    if _raise_prompt(state, qmp, since) is None or not _prompt_shows(state, qmp, FIRST_PHRASE):
        return False
    state.send(qmp, "esc")
    if _wait_elevation(state, qmp, since, "cancel") is None:
        return False
    if state.wait_screen(qmp, "the shell's prompt after the refusal", lambda s: s.prompt_ready()) is None:
        return False
    if not _run_phrase(state, qmp, prism_session.WRONG, PHRASE_REFUSED):
        return False
    if not _run_phrase(state, qmp, prism_session.PASSWORD, PHRASE_CHANGED):
        return False
    job = session_jobs(_serial(state.serial_path))[0]
    since = len(_serial(state.serial_path))
    state.send(qmp, QUIT_CHORD)
    return _wait_line(state, qmp, LOG_OUT_ASKED, since) and _logged_out(state, qmp, job)


def _elevate_poweroff(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    since = len(_serial(state.serial_path))
    state.send(qmp, type_keys(f"clear; sudo --power -- {POWEROFF_COMMAND}") + " ret")
    if _raise_prompt(state, qmp, since) is None or not _prompt_shows(state, qmp, NEW_PHRASE):
        return False
    print(f"PHRASE after the next login the prompt shows {NEW_PHRASE!r}, as `phrase` set it, "
          f"not {FIRST_PHRASE!r}")
    state.send(qmp, prism_session.PASSWORD)
    try:
        status = state.qemu.wait(timeout=max(state.deadline - time.monotonic(), 1))
    except subprocess.TimeoutExpired:
        print("FAIL: the elevated command did not power the machine off")
        return False
    if status != 0 or elevated(_serial_since(state, since), "grant") is None:
        print(f"FAIL: QEMU ended with {status}, not a poweroff the user granted")
        return False
    print("POWEROFF the kernel took the granted POWER: the elevated command powered the machine off")
    return True


def elevate(args: argparse.Namespace) -> int:
    state = _start(args)
    if state is None:
        return EXIT_SETUP
    qemu = state.qemu
    try:
        qmp = fbcon_screen.Qmp(args.qmp, state.deadline)
        for leg in (_to_prompt, _elevate_swapped, _elevate_plain, _elevate_once, _elevate_lease,
                    _elevate_refused, _elevate_cover, _elevate_log, _elevate_phrase, _elevate_poweroff):
            if not leg(state, qmp):
                return EXIT_FAIL
        print("PASS: sudo in the terminal ran a command with a capability the user granted at the "
              "trusted prompt, and the grant ended with the command or its lease")
        return 0
    except (OSError, ConnectionError) as e:
        print(f"FAIL: QMP: {e}")
        return EXIT_FAIL
    finally:
        state.timeline.enter("stop")
        qemu.kill()
        qemu.wait()
        print(state.timeline.report(state.shots))


# The update stage: the packages its image ships, the service they change
# (test/fixtures/update), and what each side says of them.
UPDATE_DIR = "/share/update"
UPDATE_SUDO = "sudo --service updated --"
UPDATE_REFUSED = "update: refused: only a request approved on the trusted prompt may"
UPDATE_DONE = "installed echo 2.0; now running: echo;"
UPDATE_CANCELLED = "sudo: refused: cancelled"
UPDATE_WAITS = "an update waits for the next boot"
UPDATE_TAMPERED = "signature"
ECHO_OLD = "[name_echo] a serves"
ECHO_NEW = "[name_echo] b serves"
SWAPPED = re.compile(r"\[name_echo\] [ab] serves")
UPDATE_CONFIRMED = "[updated] passed: installed echo 2.0"
UPDATE_BOOTED = "[root] system dataset echo-2, on trial"
UPDATE_KEPT = "reported that the system came up"
ELEVATE_BACKOFF_S = 6   # past the authority's BACKOFF_MS


def _update_says(state: Watch, qmp: fbcon_screen.Qmp, command: str, want: str) -> bool:
    """Type `command` at a cleared screen, and wait for `want` and the next prompt."""
    state.send(qmp, type_keys(f"clear; {command}") + " ret")
    return state.wait_screen(qmp, f"`{command}` to say {want!r}",
                             lambda s: s.says(want) and s.prompt_ready()) is not None


def _update_unasked(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    if not _wait_line(state, qmp, ECHO_OLD, 0):
        return False
    if not _update_says(state, qmp, f"update install {UPDATE_DIR}/echo-2.rzpkg", UPDATE_REFUSED):
        return False
    print("UNASKED `update` without the prompt is refused")
    return True


def _refused_unprompted(state: Watch, qmp: fbcon_screen.Qmp, request: str, why: str) -> bool:
    """`sudo` refuses to run `request`, saying `why`, and asks nobody."""
    since = len(_serial(state.serial_path))
    if not _update_says(state, qmp, f"{UPDATE_SUDO} {request}", why):
        return False
    if _ELEVATION_PROMPT.search(_serial_since(state, since)):
        print(f"FAIL: `{request}` raised the prompt")
        return False
    # The app that was refused must wait before it asks again
    time.sleep(ELEVATE_BACKOFF_S)
    return True


def _update_tampered(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    if not _refused_unprompted(state, qmp, f"update install {UPDATE_DIR}/bad.rzpkg", UPDATE_TAMPERED):
        return False
    print("TAMPERED a package whose signature does not hold is refused before any prompt")
    return True


def _update_cancels(state: Watch, qmp: fbcon_screen.Qmp, request: str) -> bool:
    """`request` raises the prompt, and Esc there refuses it."""
    since = len(_serial(state.serial_path))
    state.send(qmp, type_keys(f"clear; {UPDATE_SUDO} {request}") + " ret")
    if _raise_prompt(state, qmp, since) is None:
        return False
    state.shot(qmp)
    (state.shots / "m1.ppm").replace(state.shots / "prompt.ppm")
    state.send(qmp, "esc")
    if state.wait_screen(qmp, "sudo to say the user refused",
                         lambda s: s.says(UPDATE_CANCELLED) and s.prompt_ready()) is None:
        return False
    if SWAPPED.search(_serial_since(state, since)):
        print("FAIL: a cancelled update swapped the service")
        return False
    # The app that was refused must wait before it asks again
    time.sleep(ELEVATE_BACKOFF_S)
    return True


def _update_cancelled(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    if not _update_cancels(state, qmp, f"update install {UPDATE_DIR}/echo-2.rzpkg"):
        return False
    print("CANCEL Esc at the prompt installs nothing")
    return True


def _approved_install(state: Watch, qmp: fbcon_screen.Qmp, package: str) -> bool:
    """Install `package`, release 2 of the service, approving it: SWAP."""
    since = len(_serial(state.serial_path))
    state.send(qmp, type_keys(f"clear; {UPDATE_SUDO} update install {package}") + " ret")
    if _raise_prompt(state, qmp, since) is None:
        return False
    if ECHO_NEW in _serial_since(state, since):
        print("FAIL: the service was swapped before the user approved")
        return False
    state.send(qmp, prism_session.PASSWORD)
    if not _wait_line(state, qmp, ECHO_NEW, since):
        return False
    print("SWAP the approved package's build of the service runs, without a reboot")
    if not _wait_line(state, qmp, UPDATE_CONFIRMED, since):
        return False
    return state.wait_screen(qmp, "`update` to say what it installed",
                             lambda s: s.says(UPDATE_DONE) and s.prompt_ready()) is not None


def _update_installs(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    if not _approved_install(state, qmp, f"{UPDATE_DIR}/echo-2.rzpkg"):
        return False
    print("INSTALL the update passed its watch window and was confirmed")
    return True


def _update_second(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    if not _refused_unprompted(state, qmp, f"update install {UPDATE_DIR}/echo-3.rzpkg", UPDATE_WAITS):
        return False
    print("SECOND an install before the reboot is refused, so the first is not lost")
    return True


def _update_boots(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    since = len(_serial(state.serial_path))
    qmp.call("system_reset")
    for line in (UPDATE_BOOTED, ECHO_NEW, UPDATE_KEPT):
        if not _wait_line(state, qmp, line, since):
            return False
    if ECHO_OLD in _serial_since(state, since):
        print("FAIL: the next boot ran the old build of the service")
        return False
    print("BOOT the next boot runs the updated system, and it is kept")
    return True


def _drive(args: argparse.Namespace, legs, passed: str) -> int:
    """Boot and go through `legs`, which each print what they saw."""
    state = _start(args)
    if state is None:
        return EXIT_SETUP
    qemu = state.qemu
    try:
        qmp = fbcon_screen.Qmp(args.qmp, state.deadline)
        for leg in legs:
            if not leg(state, qmp):
                return EXIT_FAIL
        print(f"PASS: {passed}")
        return 0
    except (OSError, ConnectionError) as e:
        print(f"FAIL: QMP: {e}")
        return EXIT_FAIL
    finally:
        state.timeline.enter("stop")
        qemu.kill()
        qemu.wait()
        print(state.timeline.report(state.shots))


# `rz install` and `rz uninstall` over four boots of one machine
# (test_prism_boot.sh's rzinstall stage). hailer is the service of
# test/fixtures/hailer: the image's /bin/hailer only sleeps, and the build
# the guest makes says so. The image's /bin/hailcat only fails; the build's
# package registers two apps that run it. The launcher offers every program
# of /bin too, so the apps are searched for by their names.
HAIL_WORKSPACE = "/home/harland/hail"
HAILER_STARTED = "[svcd] started hailer pid "
HAILER_NEW = "[hailer] the build rz install made is running"
RZSH_STAYS = "no package rzsh is recorded as installed"
CAME_UP = "reported that the system came up"
HAILCAT = "/bin/hailcat"
HAILCAT_OLD_STATUS = 1  # the image's is /bin/false
HAILCAT_SAYS = "hailcat is installed"
HAILCAT_PANE_NAME = "ahoy there"
HAILCAT_DIRECT_NAME = "distant salvo"
HAILCAT_DIRECT_ID = "hailcat-direct"
STATUS_SHOWN = re.compile(r"^status (\d+)$")


def runs_clone(serial: str, dataset: str) -> bool:
    """Whether the boot `serial` logs ran the clone `dataset`: a package's
    name, with `-removed` for the one an uninstall made."""
    name, _, removed = dataset.partition("-")
    end = "-removed" if removed else ""
    return re.search(rf"\[root\] system dataset {name}-\d+{end}(?![-\w])", serial) is not None


def exit_status(lines: list[str]) -> int | None:
    """What the last `echo status $?` on the screen printed."""
    found = [m for line in lines if (m := STATUS_SHOWN.match(line.strip()))]
    return int(found[-1].group(1)) if found else None


def _type_for_status(state: Watch, qmp: fbcon_screen.Qmp, command: str) -> bool:
    """Type `command` and an `echo` of its exit status, once the screen shows
    no earlier command's status."""
    state.send(qmp, type_keys("clear") + " ret")
    if state.wait_screen(qmp, "`clear` to clear the screen",
                         lambda s: exit_status(s.lines) is None and s.prompt_ready()) is None:
        return False
    state.send(qmp, type_keys(f"{command}; echo status $?") + " ret")
    return True


def _approved(state: Watch, qmp: fbcon_screen.Qmp, tag: str, command: str) -> int | None:
    """Type `command`, give the password at the prompt it raises, and wait
    for exit status 0: the serial log's length before it, None on a failure."""
    since = len(_serial(state.serial_path))
    if not _type_for_status(state, qmp, command):
        return None

    def prompted(_q):
        if (conn := elevation_prompt(_serial_since(state, since))) is not None:
            return conn
        frame = state.shot(qmp)
        ended = frame is not None and exit_status(frame.screen().lines) is not None
        return "ended" if ended else None

    if state.wait(qmp, f"`{command}` to raise the prompt", prompted) in (None, "ended"):
        print(f"FAIL: {tag} `{command}` ended with no prompt")
        _print_screen(state, qmp)
        return None
    if _raise_prompt(state, qmp, since) is None:
        return None
    print(f"{tag} `{command}` raised the trusted prompt")
    state.send(qmp, prism_session.PASSWORD)
    screen = state.wait_screen(qmp, f"`{command}` to end",
                               lambda s: exit_status(s.lines) is not None and s.prompt_ready())
    if screen is None:
        return None
    if (status := exit_status(screen.lines)) != 0:
        print(f"FAIL: {tag} `{command}` exited {status}")
        _print_screen(state, qmp)
        return None
    return since


def _print_screen(state: Watch, qmp: fbcon_screen.Qmp) -> None:
    frame = state.shot(qmp)
    if frame is not None:
        for line in frame.screen().lines:
            if line.strip():
                print(f"  screen: {line}")


def _booted(state: Watch, qmp: fbcon_screen.Qmp, dataset: str) -> bool:
    """This boot runs the clone `dataset`, hailer's new build in it, and has
    reported success."""
    if not runs_clone(_serial(state.serial_path), dataset):
        print(f"FAIL: the system is not the clone {dataset}")
        return False
    return _wait_line(state, qmp, HAILER_NEW, 0) and _wait_line(state, qmp, CAME_UP, 0)


def _status_of(state: Watch, qmp: fbcon_screen.Qmp, command: str) -> int | None:
    """Type `command` and wait for its exit status."""
    if not _type_for_status(state, qmp, command):
        return None
    screen = state.wait_screen(qmp, f"`{command}` to end",
                               lambda s: exit_status(s.lines) is not None and s.prompt_ready())
    return None if screen is None else exit_status(screen.lines)


def _hail_install(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """INSTALL hailer and SWAP."""
    if not _wait_line(state, qmp, HAILER_STARTED, 0):
        return False
    if HAILER_NEW in _serial(state.serial_path):
        print("FAIL: INSTALL the image's hailer is the new build already")
        return False
    if _run(state, qmp, f"cd {HAIL_WORKSPACE}") is None:
        return False
    since = _approved(state, qmp, "INSTALL", "rz install hailer")
    if since is None or not _wait_line(state, qmp, HAILER_NEW, since):
        return False
    print("SWAP svcd runs the build rz install made, with no reboot")
    return True


def _hail_kept(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """BOOTED, REFUSED, INSTALL hailcat and LIVE."""
    if not _booted(state, qmp, "hailer"):
        return False
    print("BOOTED the next boot runs the clone, with the new hailer, and reports success")
    since = len(_serial(state.serial_path))
    if not _update_says(state, qmp, "rz uninstall rzsh", RZSH_STAYS):
        return False
    if elevation_prompt(_serial_since(state, since)) is not None:
        print("FAIL: an uninstall that can't be done raised the prompt")
        return False
    print("REFUSED no uninstall of a program of the image that no package replaced, and no prompt for it")
    if (status := _status_of(state, qmp, "hailcat")) != HAILCAT_OLD_STATUS:
        print(f"FAIL: INSTALL the image's `hailcat` exited {status}")
        return False
    if (_run(state, qmp, f"cd {HAIL_WORKSPACE}") is None
            or _approved(state, qmp, "INSTALL", "rz install hailcat") is None):
        return False
    if (status := _status_of(state, qmp, "hailcat")) != 0:
        print(f"FAIL: LIVE `hailcat` exited {status} after its install")
        return False
    print("LIVE the next hailcat is the build rz install made, with no reboot")
    return True


def _hail_uninstall(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """RUNS, PANE, DIRECT, UNINSTALL hailcat and REMOVED."""
    if not _booted(state, qmp, "hailcat"):
        return False
    if (status := _status_of(state, qmp, "hailcat")) != 0:
        print(f"FAIL: RUNS `hailcat` exited {status}")
        return False
    print("RUNS the installed hailcat, after the reboot too")
    if not (_run_from_launcher(state, qmp, "PANE", HAILCAT_PANE_NAME, HAILCAT, HAILCAT_SAYS)
            and _hailcat_direct(state, qmp)
            and _approved(state, qmp, "UNINSTALL", "rz uninstall hailcat") is not None):
        return False
    if (status := _status_of(state, qmp, "hailcat")) != HAILCAT_OLD_STATUS:
        print(f"FAIL: REMOVED `hailcat` exited {status} after its uninstall, not as the image's does")
        return False
    print("REMOVED the next hailcat is the image's from the uninstall on, with no reboot")
    return True


def _hailcat_direct(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """DIRECT: the app the session starts by its id. It opens no window, and
    what it prints goes to the console."""
    since = _enter_in_launcher(state, qmp, HAILCAT_DIRECT_NAME, f"launch {HAILCAT_DIRECT_ID}")
    if since is None:
        return False
    launched = state.wait(qmp, f"the session to launch {HAILCAT_DIRECT_ID}",
                          lambda _q: parse_launched(_serial_since(state, since), HAILCAT_DIRECT_ID))
    if launched is None or not _wait_line(state, qmp, HAILCAT_SAYS, since):
        return False
    print(f"DIRECT the launcher listed {HAILCAT_DIRECT_NAME!r} and the session started it: {launched.line}")
    return True


def _hail_gone(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """GONE and UNLISTED."""
    if not _booted(state, qmp, "hailcat-removed"):
        return False
    if (status := _status_of(state, qmp, "hailcat")) != HAILCAT_OLD_STATUS:
        print(f"FAIL: GONE `hailcat` exited {status}, not as the image's does")
        return False
    print("GONE the boot after the uninstall has the image's hailcat, and still the new hailer")
    # With no app of the name, Enter runs the words themselves.
    for name in (HAILCAT_PANE_NAME, HAILCAT_DIRECT_NAME):
        if _enter_in_launcher(state, qmp, name, f"run {name}") is None:
            return False
    print("UNLISTED the launcher has neither of hailcat's apps")
    return True


# The leg each boot runs once it has a prompt, in order.
RZ_INSTALL_BOOTS = {
    "install": _hail_install, "kept": _hail_kept, "uninstall": _hail_uninstall, "gone": _hail_gone,
}


def rz_install(args: argparse.Namespace) -> int:
    state = _start(args)
    if state is None:
        return EXIT_SETUP
    try:
        qmp = fbcon_screen.Qmp(args.qmp, state.deadline)
        if not (_to_prompt_plain(state, qmp) and RZ_INSTALL_BOOTS[args.leg](state, qmp)):
            return EXIT_FAIL
        print(f"PASS: rzinstall boot `{args.leg}`")
        return 0
    except (OSError, ConnectionError) as e:
        print(f"FAIL: QMP: {e}")
        return EXIT_FAIL
    finally:
        state.timeline.enter("stop")
        state.qemu.kill()
        state.qemu.wait()
        print(state.timeline.report(state.shots))


# A person's round on Indium (test_prism_boot.sh's develop stage): rzsh
# edited, built, installed, pushed, uninstalled and rolled back in a clone in
# the home.
DEVELOP_CLONE = "/home/harland/rz"
RZSH_SOURCE = "projects/rzsh/src/main.ritz"
RZSH_BUILT = "projects/rzsh/build/release"
RZSH_VERSION = re.compile(r'"(rzsh - Ritz Shell (v[\w.]+) \(harland\))"')
# What the edit puts after the version.
RZSH_EDIT = "-mine"
ROLLBACK = f"{UPDATE_SUDO} update rollback"


@dataclass(frozen=True)
class RzshVersions:
    """What the image's rzsh says it is, and what the edited one says."""
    number: str
    shipped: str
    edited: str


def rzsh_versions(source: str) -> RzshVersions:
    """The versions, by rzsh's `source`: the edit changes the number."""
    found = RZSH_VERSION.search(source)
    if found is None:
        raise ValueError(f"{RZSH_SOURCE} gives no version on harland")
    shipped, number = found.groups()
    return RzshVersions(number, shipped, shipped.replace(number, number + RZSH_EDIT))


def _develop_says(state: Watch, qmp: fbcon_screen.Qmp, tag: str, command: str, *wants: str) -> bool:
    """Type `command` and wait for its end: it exits 0 and says every one of
    `wants`."""
    if not _type_for_status(state, qmp, command):
        return False
    screen = state.wait_screen(qmp, f"`{command}` to end",
                               lambda s: exit_status(s.lines) is not None and s.prompt_ready())
    if screen is None:
        return False
    if (status := exit_status(screen.lines)) != 0 or not all(screen.says(want) for want in wants):
        print(f"FAIL: {tag} `{command}` exited {status}, and must say {' and '.join(wants)}")
        _print_screen(state, qmp)
        return False
    return True


def _edit_rzsh(state: Watch, qmp: fbcon_screen.Qmp, versions: RzshVersions, opening: str) -> bool:
    """EDIT: Buddhafinger, in the terminal, changes the version and saves."""
    state.send(qmp, type_keys(f"clear; bf {RZSH_SOURCE}") + " ret")
    if state.wait_screen(qmp, f"Buddhafinger to show {RZSH_SOURCE}",
                         lambda s: s.says(opening) and not s.prompt_ready()) is None:
        return False
    state.send(qmp, type_keys(f":%s/{versions.number}/{versions.number}{RZSH_EDIT}/") + " ret")
    state.send(qmp, type_keys(":wq") + " ret")
    if state.wait_screen(qmp, "the prompt after Buddhafinger", lambda s: s.prompt_ready()) is None:
        return False
    if not _develop_says(state, qmp, "EDIT", f"deckard diff --no-pager -- {RZSH_SOURCE}", versions.edited):
        return False
    print(f"EDIT Buddhafinger saved {versions.edited!r} in the clone's {RZSH_SOURCE}")
    return True


def _develop_edit(state: Watch, qmp: fbcon_screen.Qmp, args: argparse.Namespace, versions: RzshVersions,
                  opening: str) -> bool:
    """CLONE, EDIT, BUILD, VERIFY, INSTALL, LIVE and PUSH."""
    def says(tag: str, command: str, *wants: str) -> bool:
        return _develop_says(state, qmp, tag, command, *wants)

    if _run(state, qmp, f"cd {DEVELOP_CLONE}") is None:
        return False
    if not says("CLONE", "rz package rzsh --describe", f'commit = "{args.commit}"', "dirty = false"):
        return False
    print(f"CLONE rz reads the clone's commit, {args.commit[:12]}, and no edit")
    if not _edit_rzsh(state, qmp, versions, opening):
        return False
    began = time.monotonic()
    if (status := _status_of(state, qmp, "rz build rzsh --release")) != 0:
        print(f"FAIL: BUILD `rz build rzsh --release` exited {status}")
        _print_screen(state, qmp)
        return False
    print(f"BUILD the guest built the edited rzsh in {time.monotonic() - began:.0f} s")
    if not (says("VERIFY", f"{RZSH_BUILT}/rzsh --help", versions.edited)
            and says("VERIFY", "rzsh --help", versions.shipped)):
        return False
    print("VERIFY the build says the new version, and the path's rzsh the image's")
    if _approved(state, qmp, "INSTALL", "rz install rzsh") is None:
        return False
    packaged = f"+g{args.commit[:12]}.dirty"
    if state.wait_screen(qmp, f"`rz install` to name the package it wrote, {packaged}",
                         lambda s: s.says(packaged)) is None:
        return False
    if not says("LIVE", "rzsh --help", versions.edited):
        return False
    print("LIVE the path's rzsh is the new one, with no reboot")
    for command in (f"deckard add {RZSH_SOURCE}", 'deckard commit -m "rzsh: my version"',
                    f"deckard push origin HEAD:refs/heads/{args.branch}"):
        if (status := _status_of(state, qmp, command)) != 0:
            print(f"FAIL: PUSH `{command}` exited {status}")
            _print_screen(state, qmp)
            return False
    print("PUSH deckard committed the edit and pushed it to the host")
    return True


def _login_shell(state: Watch, qmp: fbcon_screen.Qmp, tag: str, banner: str) -> bool:
    """The shell the login opened printed `banner`."""
    if state.wait_screen(qmp, f"{tag} the login's shell to say {banner!r}", lambda s: s.says(banner)) is None:
        _print_screen(state, qmp)
        return False
    return True


def _develop_installed(state: Watch, qmp: fbcon_screen.Qmp, _args: argparse.Namespace, versions: RzshVersions,
                       _opening: str) -> bool:
    """BOOTED, UNINSTALL and BACK."""
    if not runs_clone(_serial(state.serial_path), "rzsh"):
        print("FAIL: BOOTED the system is not the clone rzsh's install made")
        return False
    if not (_login_shell(state, qmp, "BOOTED", versions.edited) and _wait_line(state, qmp, CAME_UP, 0)):
        return False
    print("BOOTED the next boot's shell is the rzsh built in the clone")
    if (_approved(state, qmp, "UNINSTALL", "rz uninstall rzsh") is None
            or not _develop_says(state, qmp, "BACK", "rzsh --help", versions.shipped)):
        return False
    print("BACK the path's rzsh is the image's from the uninstall on, with no reboot")
    return True


def _develop_removed(state: Watch, qmp: fbcon_screen.Qmp, _args: argparse.Namespace, versions: RzshVersions,
                     _opening: str) -> bool:
    """REMOVED, ROLLBACK and KEPT."""
    if not runs_clone(_serial(state.serial_path), "rzsh-removed"):
        print("FAIL: REMOVED the system is not the clone rzsh's uninstall made")
        return False
    if not (_login_shell(state, qmp, "REMOVED", versions.shipped) and _wait_line(state, qmp, CAME_UP, 0)):
        return False
    print("REMOVED the boot after the uninstall has the image's shell")
    if _approved(state, qmp, "ROLLBACK", ROLLBACK) is None:
        return False
    if not _develop_says(state, qmp, "KEPT", "rzsh --help", versions.shipped):
        return False
    print("KEPT the rollback leaves this boot its shell")
    return True


def _develop_restored(state: Watch, qmp: fbcon_screen.Qmp, _args: argparse.Namespace, versions: RzshVersions,
                      _opening: str) -> bool:
    """RESTORED and HOME."""
    if not runs_clone(_serial(state.serial_path), "rzsh"):
        print("FAIL: RESTORED the system is not the clone rzsh's install made")
        return False
    if not (_login_shell(state, qmp, "RESTORED", versions.edited)
            and _develop_says(state, qmp, "RESTORED", "rzsh --help", versions.edited)):
        return False
    print("RESTORED the boot after the rollback has the rzsh built in the clone again")
    if not _develop_says(state, qmp, "HOME", f"deckard -C {DEVELOP_CLONE} show --no-pager HEAD", versions.edited):
        return False
    print("HOME the clone still holds the edit")
    return True


# The leg each boot runs once it has a prompt, in order.
DEVELOP_BOOTS = {
    "edit": _develop_edit, "installed": _develop_installed, "removed": _develop_removed,
    "restored": _develop_restored,
}


def develop(args: argparse.Namespace) -> int:
    source = (ROOT / RZSH_SOURCE).read_text()
    versions, opening = rzsh_versions(source), source.split("\n", 1)[0]
    state = _start(args)
    if state is None:
        return EXIT_SETUP
    try:
        qmp = fbcon_screen.Qmp(args.qmp, state.deadline)
        if not (_to_prompt_plain(state, qmp) and DEVELOP_BOOTS[args.leg](state, qmp, args, versions, opening)):
            return EXIT_FAIL
        print(f"PASS: develop boot `{args.leg}`")
        return 0
    except (OSError, ConnectionError) as e:
        print(f"FAIL: QMP: {e}")
        return EXIT_FAIL
    finally:
        state.timeline.enter("stop")
        state.qemu.kill()
        state.qemu.wait()
        print(state.timeline.report(state.shots))


def update(args: argparse.Namespace) -> int:
    legs = (_to_prompt, _update_unasked, _update_tampered, _update_cancelled, _update_installs,
            _update_second, _update_boots)
    return _drive(args, legs, "a package approved on the trusted prompt was installed, its service swapped, "
                              "and the next boot ran it; without the approval nothing was")


# The trust stage: two developers' packages of the same service, and the root
# of one of them, which the machine comes to trust.
TRUST_MINE = f"{UPDATE_DIR}/mine.rzpkg"
TRUST_OTHER = f"{UPDATE_DIR}/other.rzpkg"
TRUST_ROOT = f"{UPDATE_DIR}/mine.pub"
TRUST_UNKNOWN = "untrusted-root"


# The channel stage: a machine that follows the channel channel_fixture.py
# signs and serves, in two boots.
CHANNEL_CHECKED = "[update-check] passed: the channel was checked"
CHANNEL_CONFINED = "[fetch_confined_check] PASS"
CHANNEL_APPLIED = "[updated] passed: installed echo 3.0"
CHANNEL_BOOTED = "[root] system dataset echo-2"
CHANNEL_OLDER = "is older than"
CHANNEL_EXPIRED = "it expired at"
ECHO_PATH = "/test/name_echo_a"


def _publish_echo(channel: channel_fixture.Fixture, args: argparse.Namespace, release: int, build: str) -> None:
    data = (Path(args.test_dir) / f"{build}.elf").read_bytes()
    channel.publish("echo", release, [(ECHO_PATH, "exec", data)])


def _channel_installs(state: Watch, qmp: fbcon_screen.Qmp, args: argparse.Namespace) -> bool:
    if not (_wait_line(state, qmp, ECHO_OLD, 0) and _wait_line(state, qmp, CHANNEL_CHECKED, 0)):
        return False
    if not _update_says(state, qmp, "update list", f"channel main of {args.url}"):
        return False
    print("LIST the channel was checked unasked, over HTTPS, and `update list` names it")
    if not _approved_install(state, qmp, "echo"):
        return False
    print("INSTALL a package was fetched and installed by its name")
    return True


def _channel_applies(state: Watch, qmp: fbcon_screen.Qmp, args: argparse.Namespace) -> bool:
    for line in (CHANNEL_BOOTED, ECHO_NEW, UPDATE_KEPT, CHANNEL_CONFINED, CHANNEL_CHECKED):
        if not _wait_line(state, qmp, line, 0):
            return False
    if ECHO_OLD in _serial(state.serial_path):
        print("FAIL: the next boot ran the old build of the service")
        return False
    print("BOOT the next boot runs the package's build")
    print("CONFINED the fetcher's capabilities reach its download directory and nothing else")
    if not _update_says(state, qmp, "update list", "echo 2.0  current"):
        return False
    channel = channel_fixture.Fixture(Path(args.served))
    old = channel.index()
    _publish_echo(channel, args, 3, "name_echo_a")
    new = channel.index()
    if not (_update_cancels(state, qmp, "update apply") and _update_says(
            state, qmp, "update list", "echo 2.0  newer: 3.0")):
        return False
    print("NEWER `update list` shows the release the channel has since")
    for index, why in ((old, CHANNEL_OLDER), (channel.expired(), CHANNEL_EXPIRED)):
        channel.serve_index(index)
        if not _refused_unprompted(state, qmp, "update apply", why):
            return False
    print("STALE an index older than the one seen, and one that has expired, are refused before any prompt")
    channel.serve_index(new)
    return _channel_apply(state, qmp)


def _channel_apply(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    since = len(_serial(state.serial_path))
    state.send(qmp, type_keys(f"clear; {UPDATE_SUDO} update apply") + " ret")
    if _raise_prompt(state, qmp, since) is None:
        return False
    state.shot(qmp)
    (state.shots / "m1.ppm").replace(state.shots / "prompt.ppm")
    state.send(qmp, prism_session.PASSWORD)
    for line in (ECHO_OLD, CHANNEL_APPLIED):
        if not _wait_line(state, qmp, line, since):
            return False
    print("APPLY every package with a newer release was updated")
    return True


CHANNEL_BOOTS = {"install": _channel_installs, "apply": _channel_applies}


def channel(args: argparse.Namespace) -> int:
    if args.leg == "install":
        _publish_echo(channel_fixture.Fixture(Path(args.served)), args, 2, "name_echo_b")
    return _drive(args, (_to_prompt, lambda state, qmp: CHANNEL_BOOTS[args.leg](state, qmp, args)),
                  f"channel boot `{args.leg}`")


def _trust_stranger(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    if not _wait_line(state, qmp, ECHO_OLD, 0) or not _refused_unprompted(
            state, qmp, f"update install {TRUST_MINE}", TRUST_UNKNOWN):
        return False
    print("STRANGER a developer's package is refused, unprompted, while nobody trusts its root")
    return True


def _trust_root(state: Watch, qmp: fbcon_screen.Qmp, fingerprint: str) -> bool:
    since = len(_serial(state.serial_path))
    state.send(qmp, type_keys(f"clear; {UPDATE_SUDO} update trust {TRUST_ROOT}") + " ret")
    if _raise_prompt(state, qmp, since) is None:
        return False
    state.shot(qmp)
    (state.shots / "m1.ppm").replace(state.shots / "prompt.ppm")
    trusted = f"[updated] passed: {fingerprint}: trusted from the next boot"
    if trusted in _serial_since(state, since):
        print("FAIL: the root was trusted before the user approved")
        return False
    state.send(qmp, prism_session.PASSWORD)
    if not _wait_line(state, qmp, trusted, since):
        return False
    if state.wait_screen(qmp, "`update` to say so", lambda s: s.prompt_ready()) is None:
        return False
    print("TRUST the approved root, by the fingerprint `rz key show` prints, is in the next system")
    return True


def _trust_boots(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    since = len(_serial(state.serial_path))
    qmp.call("system_reset")
    for line in ("[root] system dataset trust-", ECHO_OLD, UPDATE_KEPT):
        if not _wait_line(state, qmp, line, since):
            return False
    if not state.login(qmp, "GREETER"):
        return False
    if state.wait_screen(qmp, "the shell prompt after the reboot", lambda s: s.prompt_ready()) is None:
        return False
    if _session_job(state, qmp, 2) is None:
        return False
    print("BOOT the next boot runs the system with the root, and it is kept")
    return True


def _trust_other(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    if not _refused_unprompted(state, qmp, f"update install {TRUST_OTHER}", TRUST_UNKNOWN):
        return False
    print("OTHER another developer's package is refused still")
    return True


def _trust_installs(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    if not _approved_install(state, qmp, TRUST_MINE):
        return False
    print("LOCAL a package the trusted root vouches for installs, and its service runs")
    return True


def trust(args: argparse.Namespace) -> int:
    legs = (_to_prompt, _trust_stranger, lambda state, qmp: _trust_root(state, qmp, args.fingerprint),
            _trust_boots, _trust_other, _trust_installs)
    return _drive(args, legs, "a root approved on the trusted prompt is trusted from the next boot: its "
                              "developer's package installs, another's does not")


def _serial_since(state: Watch, since: int) -> str:
    return _serial(state.serial_path)[since:]


def _wait_line(state: Watch, qmp: fbcon_screen.Qmp, line: str, since: int) -> bool:
    return state.wait(qmp, repr(line), lambda _q: line in _serial_since(state, since) or None) is not None


@dataclass(frozen=True)
class LauncherFrame:
    """One show's microseconds from Alt+` to the launcher's first frame."""
    wall_us: int
    cpu_us: int     # of them, prism-wm's on a CPU


def launcher_frame(text: str) -> LauncherFrame | None:
    """The times the last launcher first-frame line in `text` names."""
    found = _LAUNCHER_FRAME.findall(text)
    if not found:
        return None
    wall, cpu = found[-1]
    return LauncherFrame(wall_us=int(wall), cpu_us=int(cpu))


def resident_verdict(shows: list[LauncherFrame]) -> tuple[bool, str]:
    """Whether the median of `shows`' CPU times is within one frame, and the
    line that says so with every show's CPU and wall time."""
    if not shows:
        return False, "no show of the launcher was timed"
    median = statistics.median_low(show.cpu_us for show in shows)
    times = ", ".join(f"{show.cpu_us} ({show.wall_us})" for show in shows)
    said = f"shows {times} us of CPU (of wall time)"
    if median > FRAME_US:
        return False, f"median {median} us of CPU over one frame ({FRAME_US} us); {said}"
    return True, f"median {median} us of CPU within one frame ({FRAME_US} us); {said}"


def _toggle(state: Watch, qmp: fbcon_screen.Qmp, line: str) -> bool:
    """Alt+` once, and wait for prism-wm to print `line`."""
    since = len(_serial(state.serial_path))
    state.send(qmp, LAUNCHER_CHORD)
    return _wait_line(state, qmp, line, since)


def _timed_show(state: Watch, qmp: fbcon_screen.Qmp) -> LauncherFrame | None:
    """Alt+` on the hidden launcher: the times prism-wm names from the
    chord to the launcher's first frame."""
    since = len(_serial(state.serial_path))
    state.send(qmp, LAUNCHER_CHORD)
    return state.wait(qmp, "the launcher's first frame on a later show",
                      lambda _q: launcher_frame(_serial_since(state, since)))


def _resident_launcher(state: Watch, qmp: fbcon_screen.Qmp, screen: tuple[int, int]) -> bool:
    """RESIDENT: Alt+` shows and hides; later shows within one frame, by
    their median; a press outside hides."""
    if not (_toggle(state, qmp, LAUNCHER_UP) and _toggle(state, qmp, LAUNCHER_DOWN)):
        return False
    shows: list[LauncherFrame] = []
    for _ in range(RESIDENT_SHOWS - 1):
        took = _timed_show(state, qmp)
        if took is None or not _toggle(state, qmp, LAUNCHER_DOWN):
            return False
        shows.append(took)
    since = len(_serial(state.serial_path))
    took = _timed_show(state, qmp)
    if took is None:
        return False
    shows.append(took)
    ok, why = resident_verdict(shows)
    if not ok:
        print(f"FAIL: RESIDENT the launcher's first frame after Alt+`: {why}")
        return False
    click(qmp, screen, OUTSIDE_LAUNCHER)
    if not (_wait_line(state, qmp, POPUP_PRESSED_OUT, since) and _wait_line(state, qmp, LAUNCHER_DOWN, since)):
        return False
    print(f"RESIDENT the launcher's first frame after Alt+` on {RESIDENT_SHOWS} later shows: {why}; "
          f"Alt+` and a press outside hid it")
    return True


def _launch_calc(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """WM, LAUNCHER, FLOAT and CALC."""
    screen = state.wait(qmp, "prism-wm's start", lambda _q: wm_screen(_serial(state.serial_path)))
    if screen is None:
        return False
    print(f"WM prism-wm holds the chords on a {screen[0]}x{screen[1]} screen")
    if not _resident_launcher(state, qmp, screen):
        return False
    since = len(_serial(state.serial_path))
    state.send(qmp, LAUNCHER_CHORD)
    if not _wait_line(state, qmp, LAUNCHER_UP, since):
        return False
    state.send(qmp, type_keys(CALC_APP) + " ret")
    if not (_wait_line(state, qmp, CALC_ASKED, since) and _wait_line(state, qmp, LAUNCHER_DOWN, since)):
        return False
    print("LAUNCHER Alt+` put the launcher up; calc and Enter asked the session for `launch calc`")
    verdict = state.wait(qmp, "calc's float", lambda _q: float_verdict(screen, _serial_since(state, since)))
    if verdict is None:
        return False
    ok, detail = verdict
    if not ok:
        print(f"FAIL: FLOAT {detail}")
        return False
    print(f"FLOAT {detail}")
    if not _wait_line(state, qmp, CALC_READY, since):
        return False
    state.send(qmp, CALC_SUM)
    if not _wait_line(state, qmp, CALC_ANSWER, since):
        return False
    floated = _FLOATS.search(_serial_since(state, since))
    rect = placed_rect(_serial_since(state, since), floated.groups()[:2] if floated else None)
    frame = state.shot(qmp)
    if rect is None or frame is None or not drawn_in(frame.width, frame.rgb, rect):
        print(f"FAIL: CALC the screen shows nothing drawn at calc's place {rect}")
        return False
    print("CALC 12*3 and Enter in calc's window show 36, drawn where prismd placed it")
    return (_click_calc(state, qmp, screen, rect)
            and _click_terminal(state, qmp, screen, rect, floated)
            and _close_calc(state, qmp, screen, rect, floated))


def point(qmp: fbcon_screen.Qmp, screen: tuple[int, int], at: tuple[int, int]) -> None:
    """Move the virtio tablet to `at`."""
    prism_session.pointer_to(qmp, *screen, *at)
    time.sleep(CLICK_STEP_S)


def mouse_button(qmp: fbcon_screen.Qmp, button: str, down: bool) -> None:
    """Press or release `button` (QMP's name for it) where the pointer is."""
    reply = qmp.call("input-send-event", events=[{"type": "btn", "data": {"down": down, "button": button}}])
    if "error" in reply:
        raise ConnectionError(f"input-send-event {button}: {reply['error']}")


def left_button(qmp: fbcon_screen.Qmp, down: bool) -> None:
    """Press or release the left button where the pointer is."""
    mouse_button(qmp, "left", down)
    time.sleep(CLICK_STEP_S)


def click(qmp: fbcon_screen.Qmp, screen: tuple[int, int], at: tuple[int, int]) -> None:
    """Move the virtio tablet to `at` and click the left button there."""
    point(qmp, screen, at)
    for down in (True, False):
        left_button(qmp, down)


def double_click(qmp: fbcon_screen.Qmp, screen: tuple[int, int], at: tuple[int, int]) -> None:
    """Move the virtio tablet to `at` and double-click the left button there."""
    point(qmp, screen, at)
    for down in (True, False, True, False):
        mouse_button(qmp, "left", down)
        time.sleep(DOUBLE_CLICK_STEP_S)


def wheel(qmp: fbcon_screen.Qmp, button: str, notches: int) -> None:
    """Turn the wheel `notches` where the pointer is: `wheel-up`, away from
    the user, or `wheel-down`."""
    for _ in range(notches):
        for down in (True, False):
            mouse_button(qmp, button, down)
        time.sleep(CLICK_STEP_S)


def drag(qmp: fbcon_screen.Qmp, screen: tuple[int, int], start: tuple[int, int], end: tuple[int, int]) -> None:
    """Press the left button at `start`, move to `end` in DRAG_STEPS moves,
    and release it there."""
    point(qmp, screen, start)
    left_button(qmp, True)
    for step in range(1, DRAG_STEPS + 1):
        point(qmp, screen, tuple(a + (b - a) * step // DRAG_STEPS for a, b in zip(start, end)))
    left_button(qmp, False)


def _click_calc(state: Watch, qmp: fbcon_screen.Qmp, screen: tuple[int, int],
                rect: tuple[int, int, int, int]) -> bool:
    """CLICK: C, then 1 2 × 3 = clicked at their buttons' centres."""
    pad = calc_pad()
    for label, says in CALC_CLICKS:
        since = len(_serial(state.serial_path))
        at = pad.centre(rect, label)
        click(qmp, screen, at)
        if says is not None and not _wait_line(state, qmp, says, since):
            print(f"FAIL: CLICK {label} at {at[0]},{at[1]} did not make calc say {says!r}")
            return False
    print(f"CLICK C 1 2 × 3 = clicked on calc's buttons at {rect[0]},{rect[1]} show 36")
    return True


def _click_terminal(state: Watch, qmp: fbcon_screen.Qmp, screen: tuple[int, int],
                    rect: tuple[int, int, int, int], floated: re.Match | None) -> bool:
    """FOCUS: a click on the terminal beside calc takes the keyboard there:
    `echo clicked` shows in the terminal and no key reaches calc."""
    text = _serial(state.serial_path)
    terminal = terminal_rect(text, screen)
    framed = frame_of(text, floated.groups()[:2]) if floated else None
    window = rect if framed is None else (rect[0], framed[1][1], rect[2], rect[3] + framed[1][3])
    at = outside_point(screen, terminal, window)
    if at is None:
        print(f"FAIL: FOCUS no point of the terminal at {terminal} is clear of calc's window at {window}")
        return False
    since = len(text)
    click(qmp, screen, at)
    state.send(qmp, type_keys(CLICKED_COMMAND) + " ret")
    if state.wait_screen(qmp, "echo clicked typed into the terminal after its click",
                         lambda s: s.has(CLICKED_TEXT) and s.prompt_ready()) is None:
        return False
    time.sleep(CALC_QUIET_S)
    stray = [line for line in _serial_since(state, since).splitlines() if CALC_SAYS in line]
    if stray:
        print(f"FAIL: FOCUS keys typed after the click on the terminal reached calc: {stray}")
        return False
    print(f"FOCUS a click at {at[0]},{at[1]} focused the terminal: echo clicked shows there, calc heard nothing")
    return True


# What calc's frame shows, the line BACK types into the terminal after the
# close, and what that line prints.
CALC_TITLE = "Calculator"
CLOSED_COMMAND = "echo closed"
CLOSED_TEXT = "closed"


def strip_lines(frame: "Frame", strip: tuple[int, int, int, int]) -> list[str]:
    """The text a title strip at `strip` reads as: one row of the session's
    face at every origin in the strip a cell could start at, as Iris lays
    the title out by its own metrics, not on the terminal's grid."""
    large_at, faces = _faces()
    face = faces["LARGE" if frame.width > large_at else "SMALL"]
    fw, fh, _ = face
    x, y, w, h = strip
    cols = max(w // fw, 1)
    lines = []
    for oy in range(y, y + max(h - fh, 0) + 1):
        for ox in range(x, x + fw):
            lines += prism_session.decode(frame.width, frame.height, frame.rgb, face,
                                          origin=(ox, oy), cols=cols, rows=1)
    return lines


def strip_reads(frame: "Frame", strip: tuple[int, int, int, int], title: str) -> bool:
    """Whether the strip at `strip` shows `title`."""
    return any(title in line for line in strip_lines(frame, strip))


def _close_calc(state: Watch, qmp: fbcon_screen.Qmp, screen: tuple[int, int],
                rect: tuple[int, int, int, int], floated: re.Match | None) -> bool:
    """TITLE, CLOSE and BACK: calc's strip reads its title; its close
    button ends calc and takes the frame away; the terminal has the keys."""
    if floated is None:
        print("FAIL: TITLE prism-wm never floated calc")
        return False
    surface = floated.groups()[:2]
    text = _serial(state.serial_path)
    framed = frame_of(text, surface)
    at = close_button(text, surface)
    if framed is None or at is None:
        print(f"FAIL: TITLE prism-wm never framed calc's surface {surface[0]} of {surface[1]}")
        return False
    title, strip = framed
    if title != CALC_TITLE:
        print(f"FAIL: TITLE prism-wm framed calc as {title!r}, not {CALC_TITLE!r}")
        return False
    shown = state.wait_frame(qmp, f"calc's strip reading {CALC_TITLE}",
                             lambda f: strip_reads(f, strip, CALC_TITLE))
    if shown is None:
        return False
    print(f"TITLE calc's strip at {strip[0]},{strip[1]} {strip[2]}x{strip[3]} reads {CALC_TITLE}")
    since = len(text)
    click(qmp, screen, at)
    asked = f"prism-wm: asked surface {surface[0]} of {surface[1]} to close"
    exited = f"session: pid {surface[1]} exited"
    went = f"prism-wm: surface {surface[0]} of {surface[1]} went, its frame with it"
    for line in (asked, exited, went):
        if not _wait_line(state, qmp, line, since):
            print(f"FAIL: CLOSE the click at {at[0]},{at[1]} never led to {line!r}")
            return False
    column = (strip[0], strip[1], strip[2], strip[3] + rect[3])
    gone = state.wait_frame(
        qmp, "calc and its strip off the screen",
        lambda f: not strip_reads(f, strip, CALC_TITLE)
        and not drawn_like(f, shown, column))
    if gone is None:
        return False
    print(f"CLOSE the close button at {at[0]},{at[1]} closed calc: the session reaped pid "
          f"{surface[1]}, and its frame left the screen")
    state.send(qmp, type_keys(CLOSED_COMMAND) + " ret")
    if state.wait_screen(qmp, "echo closed typed into the terminal after the close",
                         lambda s: s.has(CLOSED_TEXT) and s.prompt_ready()) is None:
        return False
    print("BACK echo closed shows in the terminal: the keyboard is the terminal's again")
    return True


def drawn_like(now: "Frame", before: "Frame", rect: tuple[int, int, int, int]) -> bool:
    """Whether `rect` shows the same pixels in `now` as in `before`."""
    x0, y0, w, h = rect
    x0, y0 = max(x0, 0), max(y0, 0)
    x1, y1 = min(x0 + w, now.width), min(y0 + h, now.height)
    for y in range(y0, y1):
        a = (y * now.width + x0) * 3
        b = (y * now.width + x1) * 3
        if now.rgb[a:b] != before.rgb[a:b]:
            return False
    return True


def _wait_count(state: Watch, qmp: fbcon_screen.Qmp, what: str, colour: tuple[int, int, int],
                tolerance: int, area: int) -> int | None:
    """The pixels of `colour` once they are a picture of `area`."""

    def check(_q):
        frame = state.shot(qmp)
        if frame is None:
            return None
        count = colour_count(frame.rgb, colour, tolerance)
        return count if area_is(count, area) else None

    return state.wait(qmp, what, check)


def _view_images(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """VIEW: open the PNG as prism-open does, page to the JPEG, zoom, then
    the BMP, the GIF and back, turn, 1:1 and pan, fit, and quit. Each leg
    prints `VIEW <LEG> ...`, or `FAIL: VIEW <LEG>: ...` when it fails."""
    since = len(_serial(state.serial_path))
    before = len(prismd_connections(_serial(state.serial_path)))
    state.send(qmp, type_keys(VIEW_OPEN) + " ret")
    opened = _open_window(state, qmp, "imgview", before, since, None)
    if opened is None:
        return False
    if not _wait_line(state, qmp, VIEW_PNG_STATUS, since):
        return False
    png = _wait_count(state, qmp, "the PNG's pixels", VIEW_PNG_RGB, 0, VIEW_AREA)
    if png is None:
        return False
    print(f"VIEW imgview gatea.png at the shell had the session show the PNG: {png} pixels of the PNG's colour")
    state.send(qmp, VIEW_NEXT)
    if not _wait_line(state, qmp, VIEW_JPEG_STATUS, since):
        return False
    jpeg = _wait_count(state, qmp, "the JPEG's pixels", VIEW_JPEG_RGB, VIEW_JPEG_TOLERANCE, VIEW_AREA)
    if jpeg is None:
        return False
    frame = state.shot(qmp)
    left = colour_count(frame.rgb, VIEW_PNG_RGB, 0) if frame is not None else 0
    if left != 0:
        print(f"FAIL: VIEW Right left {left} pixels of the PNG's colour on screen")
        return False
    print(f"VIEW Right showed the next file, gateb.jpg: {jpeg} pixels of the JPEG's colour")
    state.send(qmp, VIEW_ZOOM_IN)
    if not _wait_line(state, qmp, VIEW_ZOOMED_STATUS, since):
        return False
    zoomed = _wait_count(state, qmp, "the zoomed JPEG's pixels", VIEW_JPEG_RGB, VIEW_JPEG_TOLERANCE,
                         VIEW_ZOOMED_AREA)
    if zoomed is None:
        return False
    print(f"VIEW = zoomed in a step: {zoomed} pixels, the area x1.5625")
    if not _view_bmp_and_gif(state, qmp) or not _view_mouse(state, qmp, opened[0], since):
        return False
    state.send(qmp, VIEW_QUIT)
    gone = state.wait_frame(qmp, "the viewer's quit", lambda f: band_box(f) is None)
    if gone is None:
        return False
    print("VIEW Escape quit the viewer, its picture is off the screen")
    return True


def _view_status(state: Watch, qmp: fbcon_screen.Qmp, leg: str, want, since: int) -> int | None:
    """Waits for imgview's status `want` (a line, or a pattern of one) after
    serial offset `since`; the offset just past it, or None, saying so as
    `leg`."""

    def check(_q):
        text = _serial_since(state, since)
        if isinstance(want, str):
            at = text.find(want)
            return None if at < 0 else since + at + len(want)
        found = want.search(text)
        return None if found is None else since + found.end()

    end = state.wait(qmp, f"VIEW {leg}: imgview's status {getattr(want, 'pattern', want)!r}", check)
    if end is None:
        print(f"FAIL: VIEW {leg}: imgview never said {getattr(want, 'pattern', want)!r}")
    return end


def _view_screen(state: Watch, qmp: fbcon_screen.Qmp, leg: str, verdict) -> bool:
    """Shoots the screen until `verdict(frame)` is None; keeps the shot as
    view-<leg>.ppm. On a timeout, says the last verdict as `leg`'s failure."""
    last = ["no screendump"]

    def check(_q):
        frame = state.shot(qmp)
        if frame is None:
            return None
        why = verdict(frame)
        if why is None:
            return frame
        last[0] = why
        return None

    seen = state.wait(qmp, f"VIEW {leg}: the screen", check)
    shot = state.shots / "m1.ppm"
    if shot.exists():
        shot.replace(state.shots / f"view-{leg.lower()}.ppm")
    if seen is None:
        print(f"FAIL: VIEW {leg}: {last[0]}")
        return False
    return True


def _view_animates(state: Watch, qmp: fbcon_screen.Qmp, since: int) -> str | None:
    """None once screendumps have shown the GIF's first frame, then its
    second, then its first again, with imgview's status unchanged since
    offset `since`; else what is wrong."""
    want = [0, 1, 0]
    seen: list[tuple[int, float]] = []
    started = time.monotonic()
    shots = 0
    while time.monotonic() < state.deadline:
        if VIEW_STATUS in _serial_since(state, since):
            return f"imgview's status changed while the GIF played: {_serial_since(state, since).strip()!r}"
        frame = state.shot(qmp)
        shown = gif_frame_shown(frame) if frame is not None else None
        if shown is not None and (not seen or seen[-1][0] != shown):
            seen.append((shown, time.monotonic() - started))
            if [i for i, _ in seen[-len(want):]] == want:
                steps = ", ".join(f"frame {i + 1} at {t:.2f}s" for i, t in seen[-len(want):])
                print(f"VIEW GIF animates: {steps}; imgview's status still {VIEW_GIF_STATUS!r}")
                return None
        time.sleep(VIEW_GIF_JITTER_S[shots % len(VIEW_GIF_JITTER_S)])
        shots += 1
    return f"the GIF's frames went {[i + 1 for i, _ in seen]} in {shots} shots, never 1, 2, 1"


def _view_bmp_and_gif(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """VIEW's legs past the JPEG: BMP, GIF, PREVIOUS, ROTATE, PAN and FIT."""
    legs_started = time.monotonic()
    since = len(_serial(state.serial_path))
    state.send(qmp, VIEW_NEXT)
    since = _view_status(state, qmp, "BMP", VIEW_BMP_FITTED, since)
    if since is None or not _view_screen(state, qmp, "BMP", lambda f: corners_verdict(f, False)):
        return False
    print("VIEW BMP Right showed gatec.bmp, fitted: its four corners' bands at the screen box's corners")
    state.send(qmp, VIEW_NEXT)
    since = _view_status(state, qmp, "GIF", VIEW_GIF_STATUS, since)
    if since is None:
        return False
    why = _view_animates(state, qmp, since)
    if why is not None:
        print(f"FAIL: VIEW GIF: {why}")
        return False
    state.send(qmp, VIEW_PREV)
    since = _view_status(state, qmp, "PREVIOUS", VIEW_BMP_FITTED, since)
    if since is None or not _view_screen(state, qmp, "PREVIOUS", lambda f: corners_verdict(f, False)):
        return False
    print("VIEW PREVIOUS Left showed gatec.bmp again, fitted and upright")
    state.send(qmp, VIEW_TURN)
    if not _view_screen(state, qmp, "ROTATE", lambda f: corners_verdict(f, True)):
        return False
    print("VIEW ROTATE r turned the BMP a quarter clockwise: its top left band at the top right")
    state.send(qmp, VIEW_ACTUAL)
    since = _view_status(state, qmp, "PAN", VIEW_BMP_ACTUAL, since)
    if since is None:
        return False
    for keys, pan in (("", (0, 0)), ("down", (0, VIEW_PAN_STEP)), ("right", (VIEW_PAN_STEP, VIEW_PAN_STEP))):
        if keys:
            state.send(qmp, keys)
        if not _view_screen(state, qmp, "PAN", lambda f, by=pan: centre_verdict(f, by)):
            return False
        print(f"VIEW PAN {keys or '1'}: the canvas's centre shows the turned BMP's pixel {pan} from its centre")
    state.send(qmp, VIEW_FIT)
    if _view_status(state, qmp, "FIT", VIEW_BMP_FITTED, since) is None \
            or not _view_screen(state, qmp, "FIT", lambda f: corners_verdict(f, True)):
        return False
    print("VIEW FIT 0 fitted the turned BMP again: its four corners' bands at the screen box's corners")
    print(f"VIEW BMP..FIT took {time.monotonic() - legs_started:.1f}s")
    return True


def _view_mouse(state: Watch, qmp: fbcon_screen.Qmp, conn: Connection, opened: int) -> bool:
    """VIEW's legs by the virtio tablet, in the window of `conn`, whose lines
    are after serial offset `opened`: CLICK, WHEEL, DRAG and DOUBLE."""
    text = _serial(state.serial_path)
    screen = wm_screen(text)
    rect = window_rect(text[opened:], conn.id, conn.pid)
    if screen is None or rect is None:
        print(f"FAIL: VIEW CLICK: prism-wm's screen is {screen}, imgview's window {rect}")
        return False
    toolbar = view_toolbar()
    actual = ViewPlace.actual_size(view_canvas(rect, toolbar))
    centre = actual.centre()

    state.begin("VIEW CLICK")
    since = len(text)
    at = (rect[0] + rect[2] - VIEW_NEXT_INSET, rect[1] + toolbar // 2)
    click(qmp, screen, at)
    since = _view_status(state, qmp, "CLICK", VIEW_GIF_STATUS, since)
    if since is None or not _view_screen(
            state, qmp, "CLICK", lambda f: "the GIF is not on screen" if gif_frame_shown(f) is None else None):
        return False
    print(f"VIEW CLICK Next, clicked at {at[0]},{at[1]}, showed the next file: {VIEW_GIF_STATUS!r}")
    state.send(qmp, VIEW_PREV)
    since = _view_status(state, qmp, "CLICK", VIEW_BMP_FITTED, since)
    if since is None:
        return False

    def actual_size(leg: str, place: ViewPlace, pointer: tuple[int, int], since: int) -> int | None:
        """`1` shows the picture at `place`; the serial offset after its status."""
        state.send(qmp, VIEW_ACTUAL)
        end = _view_status(state, qmp, leg, VIEW_BMP_ACTUAL, since)
        if end is None or not _view_screen(state, qmp, leg, lambda f: place.verdict(f, centre, pointer)):
            return None
        return end

    state.begin("VIEW WHEEL")
    since = actual_size("WHEEL", actual, at, since)
    if since is None:
        return False
    at = (centre[0] + VIEW_WHEEL_AT[0], centre[1] + VIEW_WHEEL_AT[1])
    zoomed = actual.zoomed(VIEW_WHEEL_ZOOM, at)
    point(qmp, screen, at)
    wheel(qmp, "wheel-up", VIEW_WHEEL_NOTCHES)
    since = _view_status(state, qmp, "WHEEL", VIEW_WHEEL_STATUS, since)
    if since is None:
        return False
    # The arrow covers the pixel it points at: move it off to read it.
    point(qmp, screen, centre)
    if not _view_screen(state, qmp, "WHEEL", lambda f: zoomed.verdict(f, at, centre)):
        return False
    source = tuple(int(s) for s in zoomed.source(at))
    print(f"VIEW WHEEL {VIEW_WHEEL_NOTCHES} notches at {at[0]},{at[1]} zoomed to 156% about it: "
          f"source pixel {source} is still there")

    state.begin("VIEW DRAG")
    back = zoomed.zoomed(1.0)
    # Off the centre, the pixel read before and after the drag.
    point(qmp, screen, at)
    since = actual_size("DRAG", back, at, since)
    if since is None:
        return False
    end = (centre[0] + VIEW_DRAG_BY[0], centre[1] + VIEW_DRAG_BY[1])
    moved = back.panned(VIEW_DRAG_BY)
    drag(qmp, screen, centre, end)
    if not _view_screen(state, qmp, "DRAG", lambda f: moved.verdict(f, centre, end)):
        return False
    was, now = (tuple(int(s) for s in place.source(centre)) for place in (back, moved))
    print(f"VIEW DRAG by {VIEW_DRAG_BY} at 1:1 moved the canvas's centre from source pixel {was} to {now}")

    state.begin("VIEW DOUBLE")
    double_click(qmp, screen, end)
    if _view_status(state, qmp, "DOUBLE", VIEW_BMP_FITTED, since) is None \
            or not _view_screen(state, qmp, "DOUBLE", lambda f: corners_verdict(f, False)):
        return False
    print("VIEW DOUBLE a double-click fitted the BMP again: its four corners' bands at the screen box's corners")
    # Off the terminal's text, which is read next.
    point(qmp, screen, (screen[0] - 1, screen[1] - 1))
    return True


class Settle:
    """Screen signatures, shot by shot, until two in a row agree and differ
    from `unlike`: a chord's change reaches prism-wm's log before prismd has
    composited it, so on a loaded host two shots of the old screen agree."""

    def __init__(self, unlike: int | None = None):
        self.unlike = unlike
        self.last: int | None = None

    def see(self, sig: int) -> int | None:
        """The settled signature, or None while the screen may still change."""
        settled = sig == self.last and sig != self.unlike
        self.last = sig
        return sig if settled else None


def _settled(state: Watch, qmp: fbcon_screen.Qmp, what: str, unlike: int | None = None) -> int | None:
    """The signature of the screen once two shots in a row agree and differ
    from `unlike`; None when it never does."""
    settle = Settle(unlike)

    def check(_q):
        frame = state.shot(qmp)
        if frame is None:
            return None
        sig = settle.see(_signature(frame))
        return None if sig is None else (sig,)

    got = state.wait(qmp, what, check)
    return got[0] if got else None


def layout_named(frame: Frame) -> str | None:
    """The layout prism-wm's overlay names on `frame`, or None while it is down."""
    return prism_session.osd_name(frame.width, frame.height, frame.rgb, _frame_face(frame))


def uncovered(frame: Frame, name: str) -> str | None:
    """Why the tiles where the overlay named `name` are not whole, or None:
    a blank terminal there shows the glass over the wallpaper everywhere."""
    x, y, w, h = prism_session.osd_rect(name, _frame_face(frame), frame.width, frame.height)
    paper = glass_paper(frame.width, frame.height)
    for at in ((px, py) for py in range(y, y + h) for px in range(x, x + w)):
        got, want = (_rgb_at(rgb, frame.width, *at) for rgb in (frame.rgb, paper))
        if not near(got, want, GLASS_TOLERANCE):
            return f"{at} is {got}, want the glass {want}"
    return None


@dataclass
class Partial:
    """A frame shot after the name went, with the tiles under it not whole."""
    frame: Frame
    why: str
    at_s: float                     # time.monotonic() when it was seen


class NameGoes:
    """Frames, shot by shot, until one shows the layout `name` gone and the
    tiles under it whole. The name's surface comes down OSD_MS after the
    chord, and a terminal the chords before it opened may not have
    committed its first frame by then: prismd draws a surface only from its
    last committed buffer, so until then its tile shows the wallpaper. A
    frame without the name that is not whole is kept as evidence, not a
    verdict."""

    def __init__(self, name: str):
        self.name = name
        self.first_partial: Partial | None = None
        self.last_why: str | None = None
        self.partials = 0

    def see(self, frame: Frame) -> bool:
        """Whether `frame` is the one: the name gone, the tiles whole."""
        if layout_named(frame) is not None:
            return False
        why = uncovered(frame, self.name)
        if why is None:
            return True
        self.partials += 1
        self.last_why = why
        if self.first_partial is None:
            self.first_partial = Partial(frame, why, time.monotonic())
        return False


def _name_goes(state: Watch, qmp: fbcon_screen.Qmp, step: ChordStep) -> bool:
    """Whether `step`'s layout name leaves the screen, the tiles under it whole."""
    goes = NameGoes(step.names)
    frame = state.wait_frame(qmp, f"the layout's name to go after {step.label}, the tiles whole",
                             goes.see)
    first = goes.first_partial
    if first is not None:
        kept = state.shots / f"overlay-partial-{step.label.replace('+', '-').lower()}.ppm"
        kept.write_bytes(_ppm(first.frame.width, first.frame.height, first.frame.rgb))
    if frame is None:
        if goes.last_why is not None:
            print(f"FAIL: OVERLAY {step.label}: the tiles under the name are not whole: {goes.last_why}")
        return False
    if first is not None:
        late_ms = (time.monotonic() - first.at_s) * 1000
        print(f"OVERLAY {step.label}: {goes.partials} shots after the name went were not whole yet, "
              f"whole {late_ms:.0f} ms after the first: {first.why}")
    print(f"OVERLAY {step.label} named {step.names} over the tiles, then left them whole")
    return True


def _chord(state: Watch, qmp: fbcon_screen.Qmp, step: ChordStep, since: int,
           history: list[Shown]) -> Shown | None:
    """Type one chord, wait for prism-wm to report the change it names, and
    check it was sent the chord once. A layout's name is looked for first: it
    is up for less than a second."""
    fired = len(chords_fired(_serial_since(state, since)))
    mark = len(_serial(state.serial_path))
    before = history[-1]
    state.send(qmp, step.keys)
    if step.action in (1, 2) and not _wait_line(state, qmp, TERMINAL_ASKED, mark):
        return None
    if step.names is not None and state.wait_frame(
        qmp, f"{step.label} to name {step.names} over the tiles",
        lambda f: layout_named(f) == step.names,
    ) is None:
        return None

    def changed(_q):
        now = last_shown(_serial_since(state, mark))
        return now if now is not None and step.expect(before, history, now) else None

    now = state.wait(qmp, f"{step.label} to change the desktop", changed)
    if now is None:
        print(f"FAIL: CHORD {step.label}: prism-wm last showed {last_shown(_serial_since(state, mark))}")
        return None
    sent = chords_fired(_serial_since(state, since))[fired:]
    if sent != [step.action]:
        print(f"FAIL: CHORD {step.label} reached prism-wm as {sent}, not once as {step.action}")
        return None
    return now


def _chords(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """CHORD: every M3 chord in the split session, each once."""
    start = state.wait(qmp, "prism-wm to tile the login's terminal",
                       lambda _q: last_shown(_serial(state.serial_path)))
    if start is None:
        return False
    if start.desktop != 1 or start.panes != 1:
        print(f"FAIL: CHORD the login's desktop shows {start}, not one pane on desktop 1")
        return False
    since = len(_serial(state.serial_path))
    history = [start]
    desktop_one = None
    empty = None
    for step in CHORD_STEPS:
        if step.label == "Alt+2":
            desktop_one = _settled(state, qmp, "desktop 1 to settle")
            if desktop_one is None:
                return False
        turn_mark = len(_serial(state.serial_path))
        now = _chord(state, qmp, step, since, history)
        if now is None:
            return False
        history.append(now)
        if step.names is not None and not _name_goes(state, qmp, step):
            return False
        focus = f", focus {now.focus[0]} of {now.focus[1]}" if now.focus else ""
        print(f"CHORD {step.label}: desktop {now.desktop} {now.layout}, {now.panes} panes{focus}")
        if step.label == "Alt+2":
            empty = _settled(state, qmp, "desktop 2 to settle", unlike=desktop_one)
            if empty is None:
                print("FAIL: CHORD Alt+2 left the screen as desktop 1 showed it")
                return False
            print("CHORD Alt+2 changed the screen: desktop 1's panes are gone")
            turn = switch_turn(_serial_since(state, turn_mark))
            verdict = turn.verdict()
            if verdict == "FAIL":
                print(f"FAIL: SWITCH Alt+2: prismd parked between frames: {turn.numbers()}")
                return False
            if verdict == "INCONCLUSIVE":
                print(f"prism/switch: INCONCLUSIVE the composites alone use up the turn: {turn.numbers()}")
            print(f"SWITCH Alt+2: {verdict.lower()}, {turn.numbers()}")
        if step.label == "Alt+1":
            back = _settled(state, qmp, "desktop 1 to settle again", unlike=empty)
            if back is None:
                print("FAIL: CHORD Alt+1 left the screen empty")
                return False
            print("CHORD Alt+1 changed the screen: desktop 1's panes are back")
    time.sleep(1.0)
    sent = chords_fired(_serial_since(state, since))
    want = [step.action for step in CHORD_STEPS]
    if sent != want:
        print(f"FAIL: CHORD prism-wm was sent {sent}, not each chord once: {want}")
        return False
    print(f"CHORD {len(want)} chords typed, {len(sent)} sent to prism-wm, each once")
    return True


def _split_twice(state: Watch, qmp: fbcon_screen.Qmp, since: int) -> tuple[list[tuple[int, int]], Tiles] | None:
    """SPLIT: the three terminals, in the order they opened, and their tiles."""
    start = state.wait(qmp, "prism-wm to tile the login's terminal",
                       lambda _q: last_shown(_serial(state.serial_path)))
    if start is None:
        return None
    if start.panes != 1:
        print(f"FAIL: SPLIT the login's desktop shows {start}, not one pane")
        return None
    history = [start]
    for step in SPLIT_STEPS:
        now = _chord(state, qmp, step, since, history)
        if now is None:
            return None
        history.append(now)
    panes = [shown.focus for shown in history]

    def placed(_q) -> Tiles | None:
        tiles = tiles_of(_serial(state.serial_path), panes)
        return tiles if tiles is not None and tiles.split_as_asked() else None

    tiles = state.wait(qmp, "the three terminals placed as they were split", placed)
    if tiles is None:
        print(f"FAIL: SPLIT the terminals are at {tiles_of(_serial(state.serial_path), panes)}")
        return None
    print(f"SPLIT Alt+Enter and Alt+Shift+Enter: three terminals, at {tiles.left}, {tiles.upper} and {tiles.lower}")
    return panes, tiles


def _resize_by_keys(state: Watch, qmp: fbcon_screen.Qmp, panes: list[tuple[int, int]],
                    was: Tiles) -> Tiles | None:
    """MODE, RESIZE, ARROW and LEAVE: the tiles once Down and Alt+Down moved the border."""
    serial = state.serial_path
    since = len(_serial(serial))
    if _settled(state, qmp, "the three terminals to settle") is None:
        return None
    plain = state.shot(qmp)
    if plain is None:
        print("FAIL: MODE no screendump of the three terminals")
        return None
    unmarked = mark_colour(plain, was)
    state.send(qmp, RESIZE_CHORD)
    if not _wait_line(state, qmp, RESIZE_ON, since):
        return None
    if state.wait(qmp, "prismd to give prism-wm the keys",
                  lambda _q: _KEYS_HELD.search(_serial_since(state, since))) is None:
        return None

    def marked(tiles: Tiles):
        return lambda frame: mark_colour(frame, tiles) not in (None, unmarked)

    frame = state.wait_frame(qmp, "the selected border's mark", marked(was))
    if frame is None:
        return None
    mark = mark_colour(frame, was)
    print(f"MODE Alt+V marked the border at y {was.grip()[1]} in {mark}")

    state.send(qmp, "down")

    def moved(_q) -> Tiles | None:
        tiles = tiles_of(_serial(serial), panes)
        return tiles if tiles is not None and (tiles.moved_down(was) or 0) > 0 else None

    now = state.wait(qmp, "Down to move the border down", moved)
    if now is None:
        print(f"FAIL: RESIZE the tiles went from {was} to {tiles_of(_serial(serial), panes)}")
        return None
    if state.wait_frame(qmp, "the mark over the moved border",
                        lambda f: mark_colour(f, now) == mark and mark_colour(f, was) != mark) is None:
        return None
    print(f"RESIZE Down moved the border {now.moved_down(was)} pixels down, to y {now.grip()[1]}, its mark with it")

    focus = last_shown(_serial(serial)).focus
    state.send(qmp, ALT_DOWN.keys)

    def moved_on(_q) -> Tiles | None:
        tiles = tiles_of(_serial(serial), panes)
        return tiles if tiles is not None and (tiles.moved_down(now) or 0) > 0 else None

    further = state.wait(qmp, "Alt+Down to move the border further", moved_on)
    if further is None:
        print(f"FAIL: ARROW the tiles went from {now} to {tiles_of(_serial(serial), panes)}")
        return None
    if last_shown(_serial(serial)).focus != focus:
        print(f"FAIL: ARROW the selection went from {focus} to {last_shown(_serial(serial)).focus}")
        return None
    if state.wait_frame(qmp, "the mark over the border Alt+Down moved",
                        lambda f: mark_colour(f, further) == mark and mark_colour(f, now) != mark) is None:
        return None
    print(f"ARROW Alt+Down moved it {further.moved_down(now)} pixels more, to y {further.grip()[1]}, "
          "the same terminal selected")
    now = further

    state.send(qmp, "esc")
    if not _wait_line(state, qmp, RESIZE_OFF, since):
        return None
    if state.wait(qmp, "prismd to give the keys back",
                  lambda _q: _KEYS_BACK.search(_serial_since(state, since))) is None:
        return None
    if state.wait_frame(qmp, "the border without its mark", lambda f: mark_colour(f, now) != mark) is None:
        return None
    state.send(qmp, type_keys(KEPT_COMMAND) + " ret")
    if state.wait_frame(qmp, f"{KEPT_COMMAND!r} in the selected terminal",
                        lambda f: kept_in(window_lines(f, now.lower))) is None:
        return None
    print("LEAVE Escape gave the keys back and took the mark away: echo kept shows in the selected terminal")
    return now


def _drag_back(state: Watch, qmp: fbcon_screen.Qmp, panes: list[tuple[int, int]],
               now: Tiles, home: Tiles) -> bool:
    """CURSOR and DRAG: a pointer drag takes the border from `now` to `home`."""
    serial = state.serial_path
    screen = wm_screen(_serial(serial))
    if screen is None:
        print("FAIL: DRAG prism-wm never named its screen")
        return False
    focus = last_shown(_serial(serial)).focus
    x, y = now.grip()
    end = home.grip()[1]
    point(qmp, screen, (x, y))
    if state.wait_frame(qmp, "the up-down cursor over the border", lambda f: row_cursor_at(f, (x, y))) is None:
        return False
    print(f"CURSOR the pointer over the border at {x},{y} is the up-down arrow")
    drag(qmp, screen, (x, y), (x, end))
    if state.wait(qmp, "the drag to put the border back",
                  lambda _q: tiles_of(_serial(serial), panes) == home) is None:
        print(f"FAIL: DRAG the tiles are {tiles_of(_serial(serial), panes)}, not {home}")
        return False
    point(qmp, screen, (x, y))
    time.sleep(DRAG_QUIET_S)
    after = tiles_of(_serial(serial), panes)
    if after != home:
        print(f"FAIL: DRAG the border followed the pointer after the release, to {after}")
        return False
    if last_shown(_serial(serial)).focus != focus:
        print(f"FAIL: DRAG the drag moved the selection from {focus} to {last_shown(_serial(serial)).focus}")
        return False
    print(f"DRAG a left drag from y {y} to y {end} put the border back, and the release let it go")
    return True


def _tile(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """SPLIT, MODE, RESIZE, ARROW, LEAVE, CURSOR, DRAG and ONCE."""
    since = len(_serial(state.serial_path))
    split = _split_twice(state, qmp, since)
    if split is None:
        return False
    panes, home = split
    now = _resize_by_keys(state, qmp, panes, home)
    if now is None or not _drag_back(state, qmp, panes, now, home):
        return False
    sent = chords_fired(_serial_since(state, since))
    want = [step.action for step in SPLIT_STEPS] + [RESIZE_ACTION, ALT_DOWN.action]
    if sent != want:
        print(f"FAIL: ONCE prism-wm was sent {sent}, not each chord once: {want}")
        return False
    print("ONCE Alt+Enter, Alt+Shift+Enter, Alt+V and Alt+Down each reached prism-wm once")
    return True


def _quit_chord(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """CHORD: Alt+Shift+Q with another terminal opened, sent to prism-wm once."""
    start = state.wait(qmp, "prism-wm to tile the login's terminal",
                       lambda _q: last_shown(_serial(state.serial_path)))
    if start is None:
        return False
    since = len(_serial(state.serial_path))
    if _chord(state, qmp, SPLIT_STEPS[0], since, [start]) is None:
        return False
    since = len(_serial(state.serial_path))
    state.send(qmp, QUIT_CHORD)
    if not _wait_line(state, qmp, LOG_OUT_ASKED, since):
        print(f"FAIL: CHORD Alt+Shift+Q: prism-wm was sent {chords_fired(_serial_since(state, since))}")
        return False
    sent = chords_fired(_serial_since(state, since))
    if sent != [QUIT_ACTION]:
        print(f"FAIL: CHORD Alt+Shift+Q reached prism-wm as {sent}, not once as {QUIT_ACTION}")
        return False
    print("CHORD Alt+Shift+Q with several terminals open: prism-wm asked the session to log out")
    return True


def window_rect(text: str, conn: int, pid: int) -> tuple[int, int, int, int] | None:
    """Where connection `conn` (process `pid`)'s window is on the screen:
    the last rect prismd made one of its surfaces at or placed it at, in
    the order the lines came; None before it has a surface. A Place names
    its client by the connection or the pid."""
    rect = None
    for line in text.splitlines():
        made = _MADE.search(line)
        if made and int(made.group(3)) == conn:
            w, h, _, x, y = (int(g) for g in made.groups())
            rect = (x, y, w, h)
            continue
        placed = _PLACED.search(line)
        if placed and int(placed.group(2)) in (conn, pid):
            rect = tuple(int(g) for g in placed.groups()[2:])
    return rect


def awaits_place(text: str, conn: int, pid: int, screen: tuple[int, int]) -> bool:
    """Whether connection `conn` (process `pid`)'s window is still where it
    was made: prism-wm tiles a toplevel (role 1) made as large as `screen`,
    and its Place comes some lines after the surface."""
    whole = any(int(m.group(3)) == conn and (int(m.group(1)), int(m.group(2))) == screen
                and " role 1 " in m.group(0) for m in _MADE.finditer(text))
    return whole and not any(int(m.group(2)) in (conn, pid) for m in _PLACED.finditer(text))


def revoked(text: str, conn: int) -> bool:
    """Whether prismd has said connection `conn` is gone."""
    return any(int(m.group(1)) == conn for m in _REVOKED.finditer(text))


def readable(lines: list[str]) -> int:
    """How many characters of `lines` the decoder knew: neither blank nor
    the `?` it gives a cell no glyph fits."""
    return sum(c not in " ?" for line in lines for c in line)


def window_grid(frame: Frame, rect: tuple[int, int, int, int],
                paper: bytes | None = None) -> editor_screen.Grid:
    """The cells inside `rect` of `frame`, read in whichever of prism's
    faces reads the most: a window picks its face from its own width, not
    the screen's. `paper` is what its blank cells show when they are glass
    (`glass_paper`)."""
    x, y, w, h = rect
    grids = []
    for face in _faces()[1].values():
        fw, fh, _ = face
        lines = prism_session.decode(
            frame.width, frame.height, frame.rgb, face,
            origin=(x, y), cols=max(w // fw, 1), rows=max(h // fh, 1), paper=paper,
        )
        grids.append(editor_screen.Grid(frame.width, frame.rgb, rect, face, lines))
    return max(grids, key=lambda grid: readable(grid.lines))


def window_lines(frame: Frame, rect: tuple[int, int, int, int],
                 paper: bytes | None = None) -> list[str]:
    """The text `window_grid` reads inside `rect` of `frame`."""
    return window_grid(frame, rect, paper).lines


def _edit(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """OPEN, WINDOW and SAVED."""
    serial = state.serial_path
    before = len(prismd_connections(_serial(serial)))
    since = len(_serial(serial))
    state.send(qmp, type_keys(f"prism-open {EDIT_FILE}") + " ret")
    launched = state.wait(
        qmp, f"prism-session to launch {EDIT_APP}",
        lambda _q: parse_launched(_serial_since(state, since), EDIT_APP),
    )
    if launched is None:
        return False
    conn = state.wait(
        qmp, f"prismd's connection for {EDIT_APP}",
        lambda _q: new_connection(prismd_connections(_serial(serial)), before, launched.pid),
    )
    if conn is None:
        return False
    print(f"OPEN prism-open asked for {EDIT_FILE}: {launched.line}, prismd connection {conn.id}")
    rect = state.wait(
        qmp, f"{EDIT_APP}'s window",
        lambda _q: window_rect(_serial_since(state, since), conn.id, conn.pid),
    )
    if rect is None:
        return False

    def drawn(_q) -> list[str] | None:
        frame = state.shot(qmp)
        if frame is None:
            return None
        lines = window_lines(frame, rect)
        return lines if any(line.strip() == EDIT_OPENED for line in lines) else None

    lines = state.wait(qmp, f"{EDIT_APP}'s {EDIT_OPENED} in its window", drawn)
    if lines is None:
        return False
    print(f"WINDOW {EDIT_APP} drawn at {rect[0]},{rect[1]} {rect[2]}x{rect[3]}, "
          f"its message line {EDIT_OPENED!r} read from the window's own pixels")
    state.send(qmp, type_keys("i" + EDIT_TEXT) + " esc")
    state.send(qmp, type_keys(":wq") + " ret")
    if state.wait(qmp, f"{EDIT_APP} to give its connection back",
                  lambda _q: revoked(_serial_since(state, since), conn.id) or None) is None:
        return False
    if state.wait_screen(qmp, "the prompt after the editor quit", lambda s: s.prompt_ready()) is None:
        return False
    state.send(qmp, type_keys(f"cat {EDIT_FILE}") + " ret")
    # The editor writes the buffer's bytes as they are: a new file's one
    # line has no newline, so the prompt follows the text on its line.
    if state.wait_screen(qmp, f"`cat {EDIT_FILE}` showing {EDIT_TEXT!r}",
                         lambda s: any(line.startswith(EDIT_TEXT) for line in s.lines)) is None:
        return False
    print(f"SAVED the window took `i{EDIT_TEXT}`, Esc and :wq; connection {conn.id} revoked; "
          f"cat {EDIT_FILE} shows {EDIT_TEXT!r}")
    return True


def copied_lines(lines: list[str]) -> bool:
    """Whether a terminal shows what the clipboard leg copies: the word
    alone on its line, and a prompt with nothing typed under it."""
    shown = [line.strip() for line in lines if line.strip()]
    return len(shown) == 2 and shown[0] == CLIP_WORD and is_prompt(shown[1])


def pasted_at_prompt(lines: list[str]) -> bool:
    """Whether the copied lines wait at a prompt, unrun: all of them on its
    line, and nothing under it. Run, they would leave the word's `not found`
    and another prompt."""
    shown = [line.strip() for line in lines if line.strip()]
    typed = prompt_command(shown[-1]) if shown else None
    if typed is None:
        return False
    word, _, rest = typed.partition(" ")
    return word == CLIP_WORD and is_prompt(rest)


def terminal_lines(frame: Frame, rect: tuple[int, int, int, int]) -> list[str]:
    """The text of the terminal at `rect`, its glass over the wallpaper read
    as blank."""
    return window_lines(frame, rect, glass_paper(frame.width, frame.height))


def _window_shows(state: Watch, qmp: fbcon_screen.Qmp, what: str,
                  rect: tuple[int, int, int, int], read, predicate) -> list[str] | None:
    """The lines `read` finds in `rect`'s own pixels once `predicate` holds
    of them."""
    def check(_q):
        frame = state.shot(qmp)
        if frame is None:
            return None
        lines = read(frame, rect)
        return lines if predicate(lines) else None

    return state.wait(qmp, what, check)


def _open_window(state: Watch, qmp: fbcon_screen.Qmp, what: str, before: int, since: int,
                 pid: int | None) -> tuple[Connection, tuple[int, int, int, int]] | None:
    """The connection after the first `before`, and where its window is once
    prism-wm has placed it."""
    serial = state.serial_path
    screen = wm_screen(_serial(serial))
    conn = state.wait(qmp, f"prismd's connection for {what}",
                      lambda _q: new_connection(prismd_connections(_serial(serial)), before, pid))
    if conn is None:
        return None

    def placed(_q) -> tuple[int, int, int, int] | None:
        text = _serial_since(state, since)
        return None if awaits_place(text, conn.id, conn.pid, screen) else window_rect(text, conn.id, conn.pid)

    rect = state.wait(qmp, f"{what}'s window", placed)
    return None if rect is None else (conn, rect)


def _clipboard(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """COPY, PASTE and PUT: one terminal's text, through prismd, at another
    terminal's prompt and in the editor. Both windows it opens are closed."""
    state.begin("COPY")
    serial = state.serial_path
    start = last_shown(_serial(serial))
    if start is None:
        print("FAIL: COPY prism-wm never said what it shows")
        return False
    state.send(qmp, type_keys(CLIP_LINE) + " ret")
    if state.wait_screen(qmp, f"{CLIP_WORD} over a prompt", lambda s: copied_lines(s.lines)) is None:
        return False
    state.send(qmp, COPY_KEYS)
    print(f"COPY Ctrl+Shift+C in the first terminal, showing {CLIP_WORD!r} and a prompt")

    state.begin("PASTE")
    since = len(_serial(serial))
    before = len(prismd_connections(_serial(serial)))
    if _chord(state, qmp, CHORD_STEPS[0], since, [start]) is None:
        return False
    second = _open_window(state, qmp, "the second terminal", before, since, None)
    if second is None:
        return False
    pasted, rect = second
    if _window_shows(state, qmp, "the second terminal's prompt", rect, terminal_lines,
                     lambda lines: any(starts_with_prompt(line) for line in lines)) is None:
        return False
    state.send(qmp, PASTE_KEYS)
    if _window_shows(state, qmp, "the copied text at the second terminal's prompt", rect,
                     terminal_lines, pasted_at_prompt) is None:
        return False
    time.sleep(1.0)
    if _window_shows(state, qmp, "the pasted text to stay unrun", rect, terminal_lines,
                     pasted_at_prompt) is None:
        return False
    print(f"PASTE Ctrl+Shift+V in connection {pasted.id}'s terminal typed the first terminal's "
          "lines at its prompt, and ran none of them")

    state.begin("PUT")
    since = len(_serial(serial))
    before = len(prismd_connections(_serial(serial)))
    state.send(qmp, "ctrl-c " + type_keys(f"prism-open {CLIP_FILE}") + " ret")
    launched = state.wait(qmp, f"prism-session to launch {EDIT_APP}",
                          lambda _q: parse_launched(_serial_since(state, since), EDIT_APP))
    if launched is None:
        return False
    editor = _open_window(state, qmp, EDIT_APP, before, since, launched.pid)
    if editor is None:
        return False
    conn, rect = editor
    if _window_shows(state, qmp, f"{EDIT_APP}'s new file", rect, window_lines,
                     lambda lines: any(CLIP_FILE in line for line in lines)) is None:
        return False
    state.send(qmp, EDITOR_REGISTER)
    time.sleep(CLIP_ARRIVES_S)
    state.send(qmp, EDITOR_PUT)
    if _window_shows(state, qmp, f'"+p to put {CLIP_WORD} in {EDIT_APP}', rect, window_lines,
                     lambda lines: any(CLIP_WORD in line for line in lines)) is None:
        return False
    print(f'PUT "+p in {EDIT_APP}, connection {conn.id}, put the first terminal\'s text')
    state.send(qmp, type_keys(":wq") + " ret")
    if not _connection_gone(state, qmp, EDIT_APP, since, conn):
        return False
    state.send(qmp, type_keys("exit") + " ret")
    return _connection_gone(state, qmp, "the second terminal", since, pasted)


@dataclass
class NoteWindow:
    """buddhafinger's window on the note, driven a step at a time: every
    wait is named by the step that is running."""

    state: Watch
    qmp: fbcon_screen.Qmp
    screen: tuple[int, int]
    conn: Connection
    since: int                  # the serial log's length before it was launched
    step: str = "NOTE"
    seen: editor_screen.Grid | None = field(default=None, init=False)

    def begin(self, step: str) -> None:
        self.step = step
        self.state.begin(step)

    def rect(self) -> tuple[int, int, int, int] | None:
        """Where prismd last placed the window."""
        return window_rect(_serial_since(self.state, self.since), self.conn.id, self.conn.pid)

    def expect(self, what: str, check) -> editor_screen.Grid | None:
        """The window once `check` holds of its cells; None, saying what the
        window showed instead, when it never does."""
        def shown(_q) -> editor_screen.Grid | None:
            frame, rect = self.state.shot(self.qmp), self.rect()
            if frame is None or rect is None:
                return None
            self.seen = window_grid(frame, rect)
            return self.seen if check(self.seen) else None

        grid = self.state.wait(self.qmp, f"{self.step}: {what}", shown)
        if grid is None and self.seen is not None:
            print(f"FAIL: {self.step} the window at {self.seen.rect} shows filled cells "
                  f"{sorted(self.seen.filled())[:40]}, hollow {sorted(self.seen.hollow())}, and:")
            for line in self.seen.lines:
                print(f"  | {line}")
        return grid

    def expect_cursor(self, what: str, cell: tuple[int, int]) -> editor_screen.Grid | None:
        """The window with its block cursor on `cell` and nothing selected."""
        return self.expect(f"{what}, the cursor on row {cell[0]} column {cell[1]}",
                           lambda g: g.filled() == {cell} and not g.hollow())

    def pointer(self, at: tuple[int, int], button: bool | None = None) -> None:
        prism_session.pointer_to(self.qmp, *self.screen, *at, button)
        time.sleep(CLICK_STEP_S)

    def park(self) -> None:
        """Rest the pointer on the window's status line, off the cells read."""
        x, y, w, h = self.seen.rect
        self.pointer((x + w - PARK_INSET, y + h - PARK_INSET))

    def put_away(self) -> None:
        """Rest the pointer in the screen's corner, below every terminal's
        last row: over a cell, its arrow reads as a character."""
        self.pointer((self.screen[0] - 1, self.screen[1] - 1))

    def click(self, cell: tuple[int, int]) -> None:
        at = self.seen.centre(cell)
        for button in (None, True, False):
            self.pointer(at, button)
        self.park()

    def drag(self, cells: list[tuple[int, int]]) -> None:
        """Press on the first of `cells`, move through the rest, release."""
        ends = [self.seen.centre(cell) for cell in cells]
        self.pointer(ends[0])
        self.pointer(ends[0], True)
        for at in ends[1:]:
            self.pointer(at)
        self.pointer(ends[-1], False)
        self.park()

    def wheel(self, cell: tuple[int, int], button: str, notches: int) -> None:
        self.pointer(self.seen.centre(cell))
        wheel(self.qmp, button, notches)
        self.park()

    def type(self, text: str, then: str) -> None:
        self.state.send(self.qmp, f"{type_keys(text)} {then}")


# How far inside the window's bottom-right corner the pointer is parked.
PARK_INSET = 4


def _open_note(state: Watch, qmp: fbcon_screen.Qmp, screen: tuple[int, int]) -> NoteWindow | None:
    """NOTE: the note, copied into /home, opened from the launcher."""
    state.begin("NOTE")
    # The shell reads the echo once cp has ended.
    for command in (f"cp {NOTE_SHIPPED} {NOTE_FILE}", f"echo {NOTE_COPIED}"):
        state.send(qmp, type_keys(command) + " ret")
    if state.wait_screen(qmp, f"NOTE: the note copied to {NOTE_FILE}",
                         lambda s: s.has(NOTE_COPIED)) is None:
        return None
    serial = state.serial_path
    since = len(_serial(serial))
    before = len(prismd_connections(_serial(serial)))
    state.send(qmp, LAUNCHER_CHORD)
    if not _wait_line(state, qmp, LAUNCHER_UP, since):
        return None
    state.send(qmp, type_keys(NOTE_FIND))
    if state.wait(qmp, f"NOTE: prism-wm's file index to list {NOTE_FIND}",
                  lambda _q: files_listed(_serial_since(state, since), NOTE_FIND) or None) is None:
        return None
    state.send(qmp, "ret")
    if not (_wait_line(state, qmp, NOTE_ASKED, since) and _wait_line(state, qmp, LAUNCHER_DOWN, since)):
        return None
    launched = state.wait(qmp, f"NOTE: prism-session to launch {EDIT_APP}",
                          lambda _q: parse_launched(_serial_since(state, since), EDIT_APP))
    if launched is None:
        return None
    editor = _open_window(state, qmp, f"NOTE: {EDIT_APP}", before, since, launched.pid)
    if editor is None:
        return None
    note = NoteWindow(state, qmp, screen, editor[0], since)
    lines = editor_screen.note_lines()
    grid = note.expect("the note's first lines in the editor's window",
                       lambda g: g.row_of(lines[0]) == 0 and len(g.filled()) == 1)
    if grid is None:
        return None
    print(f"NOTE Alt+` and {NOTE_FIND} opened {NOTE_FILE} in {EDIT_APP}'s window at "
          f"{grid.rect[0]},{grid.rect[1]} {grid.rect[2]}x{grid.rect[3]}")
    return note


def _note_pointer(note: NoteWindow) -> bool:
    """CLICK, DRAG and WHEEL: the virtio tablet in the editor's window."""
    lines = editor_screen.note_lines()
    note.begin("CLICK")
    cell = note.seen.cell_of(lines[CLICK_LINE - 1], CLICK_WORD)
    if cell is None:
        print(f"FAIL: CLICK line {CLICK_LINE} of the note is not on the screen")
        return False
    note.click(cell)
    if note.expect_cursor(f"a click on {CLICK_WORD}", cell) is None:
        return False
    print(f"CLICK a click on {CLICK_WORD!r} in line {CLICK_LINE} put the cursor on "
          f"row {cell[0]} column {cell[1]}")

    note.begin("DRAG")
    row, first = note.seen.cell_of(lines[DRAG_LINE - 1], DRAG_WORDS)
    last = first + len(DRAG_WORDS) - 1
    selected = {(row, col) for col in range(first, last + 1)}
    note.drag([(row, first), (row, (first + last) // 2), (row, last)])
    if note.expect(f"a drag to select {DRAG_WORDS!r}", lambda g: g.filled() == selected) is None:
        return False
    print(f"DRAG a drag along line {DRAG_LINE} selected {DRAG_WORDS!r}: row {row}, "
          f"columns {first} to {last}, and no other cell")
    note.state.send(note.qmp, "esc")
    if note.expect_cursor("Escape to drop the selection", (row, last)) is None:
        return False

    note.begin("WHEEL")
    by = WHEEL_NOTCHES * editor_screen.WHEEL_LINES
    for button, top in (("wheel-down", by), ("wheel-up", 0)):
        note.wheel((row, first), button, WHEEL_NOTCHES)
        if note.expect(f"{WHEEL_NOTCHES} notches of {button} to show line {top + 1} first",
                       lambda g: g.row_of(lines[top]) == 0) is None:
            return False
    print(f"WHEEL {WHEEL_NOTCHES} notches down showed line {by + 1} first, {WHEEL_NOTCHES} up line 1")
    return True


def _note_keys(note: NoteWindow) -> bool:
    """FKEY and ARROWS: the keys a terminal's bytes would blur."""
    lines = editor_screen.note_lines()
    note.begin("FKEY")
    note.type(FKEY_MAP, "ret")
    note.state.send(note.qmp, FKEY)

    def on_last(g: editor_screen.Grid) -> bool:
        row = g.row_of(lines[-1])
        return row is not None and {r for r, _ in g.filled()} == {row}

    if note.expect("F5, mapped to G, to show the last line under the cursor", on_last) is None:
        return False
    print(f"FKEY F5, mapped by `{FKEY_MAP}`, took the cursor to line {len(lines)}")

    note.begin("ARROWS")
    note.state.send(note.qmp, "g g 0")
    home = note.expect("gg0 to show the first line under the cursor",
                       lambda g: g.cell_of(lines[0], lines[0]) is not None
                       and g.filled() == {g.cell_of(lines[0], lines[0])})
    if home is None:
        return False
    row, col = home.cell_of(lines[0], lines[0])
    note.state.send(note.qmp, " ".join(["shift-down"] * ARROWS_DOWN + ["shift-right"] * ARROWS_RIGHT))
    if note.expect_cursor("Shift+Down and Shift+Right", (row + ARROWS_DOWN, col + ARROWS_RIGHT)) is None:
        return False
    print(f"ARROWS Shift+Down x{ARROWS_DOWN} and Shift+Right x{ARROWS_RIGHT} moved the cursor "
          f"{ARROWS_DOWN} rows down and {ARROWS_RIGHT} columns right")
    return True


def edited_note() -> list[str]:
    """The note's lines after TYPED."""
    lines = editor_screen.note_lines()
    lines[TYPED_LINE - 1] = lines[TYPED_LINE - 1].replace(TYPED_WORD, TYPED_TEXT + TYPED_WORD, 1)
    return lines


def _note_typed(note: NoteWindow) -> tuple[int, int] | None:
    """TYPED: text typed at a click, and `:w`. The cell the cursor is left
    on, the last one typed."""
    note.begin("TYPED")
    was, now = editor_screen.note_lines()[TYPED_LINE - 1], edited_note()[TYPED_LINE - 1]
    at = note.seen.cell_of(was, TYPED_WORD)
    if at is None:
        print(f"FAIL: TYPED line {TYPED_LINE} of the note is not on the screen")
        return None
    note.click(at)
    if note.expect_cursor(f"a click on {TYPED_WORD}", at) is None:
        return None
    note.type("i" + TYPED_TEXT, "esc")
    cursor = (at[0], at[1] + len(TYPED_TEXT) - 1)
    if note.expect(f"{now!r} on row {at[0]}, the cursor on column {cursor[1]}",
                   lambda g: g.row_of(now) == at[0] and g.filled() == {cursor}) is None:
        return None
    note.type(":w", "ret")
    if note.expect(":w to say the file is written",
                   lambda g: any(f'"{NOTE_FILE}"' in line and "written" in line
                                 and "not written" not in line for line in g.lines)) is None:
        return None
    print(f"TYPED i{TYPED_TEXT!r} at the click made line {TYPED_LINE} {now!r}, and :w wrote it")
    return cursor


def _note_focus(note: NoteWindow, terminal: tuple[int, int], cursor: tuple[int, int]) -> bool:
    """HOLLOW and FOCUSED: the cursor follows the keyboard's focus.
    `terminal` is prism-wm's (surface, client) of the shell's pane."""
    note.begin("HOLLOW")
    surface = (str(terminal[0]), str(terminal[1]))
    pane = placed_rect(_serial(note.state.serial_path), surface)
    at = None if pane is None else outside_point(note.screen, pane, note.seen.rect)
    if at is None:
        print(f"FAIL: HOLLOW no point of the terminal at {pane} is clear of the editor at {note.seen.rect}")
        return False
    click(note.qmp, note.screen, at)

    def hollow(g: editor_screen.Grid) -> bool:
        return g.hollow() == {cursor} and not g.filled()

    before = note.expect("a click on the terminal to leave the cursor hollow", hollow)
    if before is None:
        return False
    note.type(f"echo {HOLLOW_ECHO}", "ret")
    # The editor covers the rest of the row the terminal prints it on.
    if note.state.wait_screen(note.qmp, f"HOLLOW: echo {HOLLOW_ECHO} in the terminal",
                              lambda s: any(line.startswith(HOLLOW_ECHO) for line in s.lines)) is None:
        return False
    after = note.expect("the cursor still hollow after the terminal's keys", hollow)
    if after is None:
        return False
    if after.lines != before.lines:
        print("FAIL: HOLLOW keys typed at the terminal changed the editor")
        return False
    print(f"HOLLOW a click on the terminal left the cursor an outline on row {cursor[0]} "
          f"column {cursor[1]}; echo {HOLLOW_ECHO} went to the terminal alone")

    note.begin("FOCUSED")
    cell = note.seen.cell_of(editor_screen.note_lines()[FOCUSED_LINE - 1], FOCUSED_WORD)
    note.click(cell)
    if note.expect_cursor("a click back in the editor", cell) is None:
        return False
    print(f"FOCUSED a click back filled the cursor on row {cell[0]} column {cell[1]}")
    return True


def _note_read(note: NoteWindow) -> bool:
    """READ: `:q`, then the file as the guest reads it."""
    note.begin("READ")
    note.put_away()
    state, qmp = note.state, note.qmp
    note.type(":q", "ret")
    if state.wait(qmp, f"READ: {EDIT_APP} to give its connection back",
                  lambda _q: revoked(_serial_since(state, note.since), note.conn.id) or None) is None:
        return False
    if state.wait_screen(qmp, "READ: the prompt after the editor quit",
                         lambda s: s.has(HOLLOW_ECHO) and s.prompt_ready()) is None:
        return False
    want = hashlib.sha256("".join(line + "\n" for line in edited_note()).encode()).hexdigest()
    state.send(qmp, type_keys(f"sha256sum {NOTE_FILE}") + " ret")
    shown = state.wait_screen(qmp, f"READ: sha256sum of {NOTE_FILE}",
                              lambda s: _sum_shown(s.lines) is not None)
    if shown is None:
        return False
    got = _sum_shown(shown.lines)
    if got != want:
        print(f"FAIL: READ {NOTE_FILE} is {got} in the guest, not the edited note's {want}")
        return False
    print(f"READ :q quit, and the guest's {NOTE_FILE} is the note with {TYPED_TEXT!r} in line "
          f"{TYPED_LINE}: sha256 {got[:12]}")
    return True


def _sum_shown(lines: list[str]) -> str | None:
    """The sha256 a `sha256sum` output line names, or None."""
    return next((m.group(0) for line in lines if (m := re.match(r"[0-9a-f]{64}\b", line))), None)


def _edit_note(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """NOTE to READ: the note edited with the mouse and the keyboard."""
    screen = state.wait(qmp, "prism-wm's start", lambda _q: wm_screen(_serial(state.serial_path)))
    shown = state.wait(qmp, "the terminal alone on the desktop", lambda _q: _lone_pane(state))
    if screen is None or shown is None:
        return False
    note = _open_note(state, qmp, screen)
    if note is None or not (_note_pointer(note) and _note_keys(note)):
        return False
    cursor = _note_typed(note)
    return cursor is not None and _note_focus(note, shown.focus, cursor) and _note_read(note)


def _lone_pane(state: Watch) -> Shown | None:
    shown = last_shown(_serial(state.serial_path))
    return shown if shown is not None and shown.panes == 1 and shown.focus is not None else None


def _launcher_query(state: Watch, qmp: fbcon_screen.Qmp, query: str, files: bool) -> int | None:
    """Alt+` and `query` in the launcher; with `files`, wait for its file
    rows. The serial log's length before the chord, or None."""
    since = len(_serial(state.serial_path))
    state.send(qmp, LAUNCHER_CHORD)
    if not _wait_line(state, qmp, LAUNCHER_UP, since):
        return None
    state.send(qmp, type_keys(query))
    if files:
        listed = state.wait(qmp, f"prism-wm's file index to list {query}",
                            lambda _q: files_listed(_serial_since(state, since), query) or None)
        if listed is None:
            return None
        print(f"FIND {query} listed {listed} files from prism-wm's file index")
    return since


def _app_connected(state: Watch, qmp: fbcon_screen.Qmp, app: str, since: int,
                   before: int) -> tuple[Launched, Connection] | None:
    """The session's launched line for `app` since `since`, and prismd's
    connection for it, past the first `before`."""
    launched = state.wait(qmp, f"prism-session to launch {app}",
                          lambda _q: parse_launched(_serial_since(state, since), app))
    if launched is None:
        return None
    conn = state.wait(
        qmp, f"prismd's connection for {app}",
        lambda _q: new_connection(prismd_connections(_serial(state.serial_path)), before, launched.pid),
    )
    return None if conn is None else (launched, conn)


def _connection_gone(state: Watch, qmp: fbcon_screen.Qmp, app: str, since: int, conn: Connection) -> bool:
    return state.wait(qmp, f"{app} to quit and give connection {conn.id} back",
                      lambda _q: revoked(_serial_since(state, since), conn.id) or None) is not None


def doom_menu_shown(frame: Frame) -> bool:
    """Whether `frame` is DOOM's menu: words on one colour that covers
    DOOM_MENU_SHARE of the screen, and not the one solid colour DOOM shows
    while it loads."""
    step = prism_session.FRAME_STEP
    seen = Counter(
        frame.rgb[at:at + 3]
        for y in range(0, frame.height, step)
        for at in range(y * frame.width * 3, (y + 1) * frame.width * 3, step * 3)
    )
    return len(seen) > 1 and max(seen.values()) >= DOOM_MENU_SHARE * seen.total()


def _play_and_quit(state: Watch, qmp: fbcon_screen.Qmp, tag: str, since: int, conn: Connection) -> bool:
    """NEW GAME from DOOM's menu shows its game over the WAD's status bar;
    the menu's QUIT ends DOOM."""
    if state.wait_frame(qmp, "doom's menu", doom_menu_shown) is None:
        return False
    state.send(qmp, DOOM_NEW_GAME)
    if state.wait_frame(
        qmp, "doom's game over the WAD's STBAR",
        lambda f: prism_session.doom_bar_shown(f.width, f.height, f.rgb),
    ) is None:
        return False
    print(f"{tag} DOOM's game is up, the WAD's STBAR under the view")
    state.send(qmp, DOOM_QUIT_MENU)
    if not _connection_gone(state, qmp, DOOM_APP, since, conn):
        return False
    print(f"{tag} Escape and the menu's QUIT ended DOOM: connection {conn.id} revoked")
    return True


def _launch_doom(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """DOOM: the registered app by its name."""
    before = len(prismd_connections(_serial(state.serial_path)))
    since = _launcher_query(state, qmp, DOOM_APP, False)
    if since is None:
        return False
    state.send(qmp, "ret")
    if not (_wait_line(state, qmp, DOOM_ASKED, since) and _wait_line(state, qmp, LAUNCHER_DOWN, since)):
        return False
    started = _app_connected(state, qmp, DOOM_APP, since, before)
    if started is None:
        return False
    launched, conn = started
    print(f"DOOM Enter asked the session to launch {DOOM_APP}: {launched.line}, prismd connection {conn.id}")
    return _play_and_quit(state, qmp, "DOOM", since, conn)


def blank_page(frame: Frame, rect: tuple[int, int, int, int]) -> bool:
    """Whether the middle half of `rect` is one colour, as the editor's page
    is before anything is typed; the wallpaper there is shaded."""
    x, y, w, h = rect
    left, width = x + w // 4, w // 2
    first = (y + h // 4) * frame.width * 3 + left * 3
    row = frame.rgb[first:first + 3] * width
    return all(frame.rgb[at:at + width * 3] == row
               for at in range(first, first + (h // 2) * frame.width * 3, frame.width * 3))


def _richtext(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """RICHTEXT: a note written in the editor the launcher starts, saved
    under /home and read back."""
    before = len(prismd_connections(_serial(state.serial_path)))
    since = _launcher_query(state, qmp, RICHTEXT_APP, False)
    if since is None:
        return False
    state.send(qmp, "ret")
    if not (_wait_line(state, qmp, RICHTEXT_ASKED, since) and _wait_line(state, qmp, LAUNCHER_DOWN, since)):
        return False
    started = _app_connected(state, qmp, RICHTEXT_APP, since, before)
    if started is None:
        return False
    launched, conn = started

    def page(_q) -> tuple[int, int, int, int] | None:
        rect = window_rect(_serial_since(state, since), conn.id, conn.pid)
        frame = None if rect is None else state.shot(qmp)
        return rect if frame is not None and blank_page(frame, rect) else None

    rect = state.wait(qmp, f"{RICHTEXT_APP}'s blank page", page)
    if rect is None:
        return False
    print(f"RICHTEXT launched from Alt+`: {launched.line}; its blank page is up at "
          f"{rect[0]},{rect[1]} {rect[2]}x{rect[3]}")
    state.send(qmp, f"{richtext_keys.COMPOSE} {richtext_keys.EDIT}")
    if not _connection_gone(state, qmp, RICHTEXT_APP, since, conn):
        return False
    print(f"RICHTEXT closed by Escape after the edit and Ctrl+S: connection {conn.id} revoked")
    return _richtext_read(state, qmp)


def _richtext_read(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """The saved file's sha256 in the guest against the expected Markdown's;
    a file that differs is shown with `cat`."""
    want = hashlib.sha256(RICHTEXT_EXPECTED.read_bytes()).hexdigest()
    state.send(qmp, type_keys(f"clear; sha256sum {RICHTEXT_FILE}") + " ret")
    shown = state.wait_screen(qmp, f"sha256sum of {RICHTEXT_FILE}",
                              lambda s: _sum_shown(s.lines) is not None and s.prompt_ready())
    if shown is None:
        return False
    got = _sum_shown(shown.lines)
    if got != want:
        held = _run(state, qmp, f"cat {RICHTEXT_FILE}")
        lines = [] if held is None else [line for line in held.lines if line]
        print(f"FAIL: RICHTEXT {RICHTEXT_FILE} is {got} in the guest, not "
              f"{RICHTEXT_EXPECTED.name}'s {want}; it reads {lines}")
        return False
    print(f"RICHTEXT read back: the guest's {RICHTEXT_FILE} is {RICHTEXT_EXPECTED.name}, sha256 {got[:12]}")
    return True


def _choose_app(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """CHOOSE: Ctrl+Enter on a file, then the chooser's first app."""
    before = len(prismd_connections(_serial(state.serial_path)))
    since = _launcher_query(state, qmp, CHOOSE_QUERY, True)
    if since is None:
        return False
    state.send(qmp, "ctrl-ret")
    if not _wait_line(state, qmp, CHOOSER_UP, since):
        return False
    print(f"CHOOSE Ctrl+Enter on {CHOOSE_FILE} put the chooser up")
    state.send(qmp, "ret")
    if not (_wait_line(state, qmp, CHOOSE_ASKED, since) and _wait_line(state, qmp, CHOOSER_DOWN, since)):
        return False
    started = _app_connected(state, qmp, CHOOSE_APP, since, before)
    if started is None:
        return False
    launched, conn = started
    print(f"CHOOSE Enter on its first row asked for {CHOOSE_APP}: {launched.line}, prismd connection {conn.id}")
    first = CHOOSE_FIXTURE.read_text().splitlines()[0]

    def drawn(_q) -> tuple[int, int, int, int] | None:
        rect = window_rect(_serial_since(state, since), conn.id, conn.pid)
        frame = None if rect is None else state.shot(qmp)
        if frame is None:
            return None
        return rect if any(line.endswith(first) for line in window_lines(frame, rect)) else None

    rect = state.wait(qmp, f"{first!r} in {CHOOSE_APP}'s window", drawn)
    if rect is None:
        return False
    print(f"CHOOSE {CHOOSE_APP} at {rect[0]},{rect[1]} {rect[2]}x{rect[3]} shows the file's first line {first!r}")
    state.send(qmp, type_keys(":q") + " ret")
    if not _connection_gone(state, qmp, CHOOSE_APP, since, conn):
        return False
    print(f"CHOOSE :q closed it: connection {conn.id} revoked")
    return True


def _find_and_open(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """FIND and OPEN: the WAD from prism-wm's file index, opened in DOOM."""
    before = len(prismd_connections(_serial(state.serial_path)))
    since = _launcher_query(state, qmp, FIND_QUERY, True)
    if since is None:
        return False
    state.send(qmp, "ret")
    if not (_wait_line(state, qmp, FIND_ASKED, since) and _wait_line(state, qmp, LAUNCHER_DOWN, since)):
        return False
    started = _app_connected(state, qmp, DOOM_APP, since, before)
    if started is None:
        return False
    launched, conn = started
    print(f"OPEN Enter asked the session to open {FIND_WAD}: {launched.line}, "
          f"prismd connection {conn.id} for pid {conn.pid}")
    return _play_and_quit(state, qmp, "OPEN", since, conn)


def _enter_in_launcher(state: Watch, qmp: fbcon_screen.Qmp, query: str, request: str) -> int | None:
    """`query` and Enter in the launcher, which must ask the session for
    `request`: the serial log's length before it, None on a failure."""
    since = _launcher_query(state, qmp, query, False)
    if since is None:
        return None
    state.send(qmp, "ret")
    asked = f"{SESSION_ASKED}{request}\n"
    if not (_wait_line(state, qmp, asked, since) and _wait_line(state, qmp, LAUNCHER_DOWN, since)):
        return None
    return since


def _run_from_launcher(state: Watch, qmp: fbcon_screen.Qmp, tag: str, query: str, line: str,
                       text: str) -> bool:
    """`query` and Enter in the launcher run `line` in a terminal pane, which
    shows `text` and keeps it until a key is typed."""
    before = len(prismd_connections(_serial(state.serial_path)))
    since = _enter_in_launcher(state, qmp, query, f"run {line}")
    if since is None:
        return False
    started = _app_connected(state, qmp, RUN_APP, since, before)
    if started is None:
        return False
    launched, conn = started
    print(f"{tag} Enter asked the session to run `{line}` for {query!r}: {launched.line}, "
          f"prismd connection {conn.id}")

    def printed(_q) -> bool:
        rect = window_rect(_serial_since(state, since), conn.id, conn.pid)
        frame = None if rect is None else state.shot(qmp)
        if frame is None:
            return False
        return text in (shown.strip() for shown in terminal_lines(frame, rect))

    if state.wait(qmp, f"{text} in the new terminal pane", printed) is None:
        return False
    time.sleep(RUN_STAYS_S)
    if revoked(_serial_since(state, since), conn.id) or not printed(qmp):
        print(f"FAIL: the pane did not keep {text} for {RUN_STAYS_S:.0f} s after the line finished")
        return False
    print(f"{tag} the new terminal pane shows {text} and keeps it once the line has finished")
    state.send(qmp, "ret")
    if not _connection_gone(state, qmp, RUN_APP, since, conn):
        return False
    print(f"{tag} a key closed the finished pane")
    return True


def _run_line(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """RUN: a command line in a terminal pane."""
    return _run_from_launcher(state, qmp, "RUN", RUN_LINE, RUN_LINE, RUN_TEXT)


# M6's gate, each step from the launcher, by the name its failure gives.
M6_STEPS = (
    ("DOOM", _launch_doom),
    ("CHOOSE", _choose_app),
    ("OPEN", _find_and_open),
    ("RUN", _run_line),
)


def _m6(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    for name, step in M6_STEPS:
        if not step(state, qmp):
            print(f"FAIL: M6 {name}")
            return False
    return True


def jamz_failure(text: str) -> str | None:
    """The first line jamz-window printed when it could not start, or None."""
    m = _JAMZ_FAILED.search(text)
    return m.group(0).strip() if m else None


def _jamz_started(state: Watch, qmp: fbcon_screen.Qmp, since: int, before: int,
                  what: str) -> Connection | None:
    """jamz-window launched by the session and connected to prismd, or
    None after printing why not: its own error line when it printed one."""
    serial = state.serial_path

    def started(_q):
        text = _serial_since(state, since)
        failed = jamz_failure(text)
        if failed is not None:
            return failed
        launched = parse_launched(text, MUSIC_APP)
        if launched is None:
            return None
        return new_connection(prismd_connections(_serial(serial)), before, launched.pid)

    got = state.wait(qmp, f"jamz-window {what}", started)
    if isinstance(got, str):
        print(f"FAIL: MUSIC {what}: {got}")
        return None
    return got


def _music(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """MUSIC, TRACK and REFUSED: Music from the launcher takes its opens; a
    WAV from the launcher's file rows goes to it and plays to its end; once
    it quits, /bin/jamz in the terminal is refused the audio output."""
    serial = state.serial_path
    since = len(_serial(serial))
    before = len(prismd_connections(_serial(serial)))
    state.send(qmp, LAUNCHER_CHORD)
    if not _wait_line(state, qmp, LAUNCHER_UP, since):
        return False
    state.send(qmp, type_keys(MUSIC_QUERY) + " ret")
    if not _wait_line(state, qmp, MUSIC_ASKED, since):
        return False
    conn = _jamz_started(state, qmp, since, before, "from the launcher")
    if conn is None:
        return False
    if state.wait(qmp, f"Music (pid {conn.pid}) to take its opens",
                  lambda _q: takes_opens(_serial_since(state, since), conn.pid)) is None:
        return False
    print(f"MUSIC the launcher started Music: prismd connection {conn.id} for pid {conn.pid}, "
          "which takes its app's opens")

    since = len(_serial(serial))
    state.send(qmp, LAUNCHER_CHORD)
    if not _wait_line(state, qmp, LAUNCHER_UP, since):
        return False
    state.send(qmp, type_keys(TRACK_QUERY))
    if state.wait(qmp, f"prism-wm's file index to list {TRACK_QUERY}",
                  lambda _q: (files_listed(_serial_since(state, since), TRACK_QUERY) or None)) is None:
        return False
    state.send(qmp, "ret")
    if not (_wait_line(state, qmp, TRACK_ASKED, since)
            and _wait_line(state, qmp, track_sent(conn.pid), since)):
        return False
    if not (_wait_line(state, qmp, TRACK_PLAYING, since) and _wait_line(state, qmp, TRACK_END, since)):
        print("FAIL: TRACK jamz said: "
              + "; ".join(line for line in _serial_since(state, since).splitlines() if "jamz" in line))
        return False
    if parse_launched(_serial_since(state, since), MUSIC_APP) is not None:
        print("FAIL: TRACK the open started a second Music")
        return False
    print(f"TRACK Enter on {TRACK_QUERY}.wav sent it to the running Music (pid {conn.pid}), "
          "which played it to its end; no second Music started")

    time.sleep(RING_DRAIN_S)
    state.send(qmp, MUSIC_QUIT)
    if state.wait(qmp, "Music to give its connection back",
                  lambda _q: revoked(_serial_since(state, since), conn.id) or None) is None:
        return False
    if state.wait_screen(qmp, "the prompt after Music quit", lambda s: s.prompt_ready()) is None:
        return False
    state.send(qmp, type_keys(TERMINAL_JAMZ) + " ret")
    if state.wait_screen(qmp, f"`{TERMINAL_JAMZ}` refused the audio output",
                         lambda s: any(REFUSED_TEXT in line for line in s.lines)) is None:
        return False
    print(f"REFUSED `{TERMINAL_JAMZ}` in the terminal, which holds no audio capability: {REFUSED_TEXT}")
    return True


# How long QEMU gets to close its audiodev after `quit` before it is killed.
QUIT_TIMEOUT_S = 10.0


# `vkcube --gpu` in the split session (`vkcube-gpu`): the line typed, the
# line /bin/vkcube prints once its device and window are up, its rate line,
# and the side of the frame a window scaled up from it could not out-resolve.
VKWIN_APP = "vkcube"
VKWIN_LINE = "vkcube --gpu"
_VKWIN_DEVICE = re.compile(r"vkcube: drawing on (Virtio-GPU Venus.*?) in a (\d+)x(\d+) window")
_VKWIN_RATE = re.compile(
    r"vkcube: window ([0-9.]+) fps, worst gap ([0-9.]+) ms, renderer ([0-9.]+) ms, "
    r"show ([0-9.]+) ms a frame")
_VKWIN_SHOWN = re.compile(r"vkcube: (\d+) frames shown")
UPSCALE_SIDE = 128


def vkwin_rates(text: str) -> list[tuple[float, float, float, float]]:
    """(fps, worst gap ms, renderer ms, show ms) of each rate line in `text`."""
    return [tuple(float(g) for g in m.groups()) for m in _VKWIN_RATE.finditer(text)]


def _note_selftest() -> str | None:
    """What is wrong with the note's steps' own arithmetic, or None."""
    lines, edited = editor_screen.note_lines(), edited_note()
    changed = [n for n, (a, b) in enumerate(zip(lines, edited), start=1) if a != b]
    if changed != [TYPED_LINE] or TYPED_TEXT not in edited[TYPED_LINE - 1]:
        return f"the edited note differs from the note on lines {changed}"
    for line, word in ((CLICK_LINE, CLICK_WORD), (DRAG_LINE, DRAG_WORDS), (FOCUSED_LINE, FOCUSED_WORD)):
        if word not in lines[line - 1]:
            return f"line {line} of the note has no {word!r}"
    digest = "ab" * 32
    if _sum_shown(["~> sha256sum x", f"{digest}  x"]) != digest or _sum_shown(["/>"]) is not None:
        return "_sum_shown reads the sum's line and no other"
    if type_keys(FKEY_MAP).split()[5:9] != ["spc", "shift-comma", "shift-f", "5"]:
        return f"the mapping's keys: {type_keys(FKEY_MAP)}"
    return None


def _vkwin_selftest() -> bool:
    text = ("vkcube: window 59.5 fps, worst gap 21.5 ms, renderer 6.2 ms, show 4.1 ms a frame\n"
            "prism: guest tile 50.0 fps, worst gap 30.0 ms, renderer 1.0 ms, show 1.0 ms a frame\n")
    if vkwin_rates(text) != [(59.5, 21.5, 6.2, 4.1)]:
        print(f"FAIL: selftest vkwin rates: {vkwin_rates(text)}")
        return False
    m = _VKWIN_DEVICE.search("vkcube: drawing on Virtio-GPU Venus (NVIDIA RTX 3500) in a 720x720 window")
    if m is None or m.groups()[1:] != ("720", "720"):
        print("FAIL: selftest vkwin device line")
        return False
    # A 2x2 frame scaled up 3 times changes on one column and one row; a
    # ramp changes on every one.
    quad = bytes([(10 * ((x // 3) + 2 * (y // 3))) for y in range(6) for x in range(6) for _ in range(3)])
    ramp = bytes([x + 6 * y for y in range(6) for x in range(6) for _ in range(3)])
    lines = prism_session.change_lines
    if lines(quad, 6, (0, 0, 6, 6)) != (1, 1) or lines(ramp, 6, (0, 0, 6, 6)) != (5, 5):
        print("FAIL: selftest change lines")
        return False
    if lines(ramp, 6, (1, 1, 2, 2)) != (1, 1):
        print("FAIL: selftest change lines of a sub-rect")
        return False
    return True


def _to_prompt_plain(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """READY, GREETER and TERM over the VNC screen: the name and the right
    password, without the timed and refused legs `watch` proves (they read
    guest memory and screendumps, which a GL display has not got)."""
    ready = state.wait(qmp, "prismd's ready line", lambda _q: parse_ready(_serial(state.serial_path)))
    if ready is None:
        return False
    print(f"READY {ready.strip()}")
    art = _art()
    if state.wait_frame(qmp, "the greeter's login",
                        lambda f: login_field(f) == art.k.name_prompt) is None:
        return False
    if not state.give_name(qmp, "GREETER"):
        return False
    state.send(qmp, prism_session.PASSWORD)
    if state.wait_screen(qmp, "the prismterm shell prompt", lambda s: s.prompt_ready()) is None:
        return False
    print("TERM prismterm surface shows a shell prompt, read over VNC")
    return True


def _vkwin_frames(state: Watch, qmp: fbcon_screen.Qmp, rect: tuple[int, int, int, int]) -> bool:
    """FRAMES and RATE: every read for VKGPU_RATE_S shows one whole frame of
    the cube, and vkcube's rate lines over that time reach the floor."""
    serial = state.serial_path
    since = len(_serial(serial))
    state.timeline.enter("vkcube's frames over VNC")
    frames = torn = blank = 0
    signatures = set()
    end = time.monotonic() + prism_session.VKGPU_RATE_S
    while time.monotonic() < end:
        frame = state.shot(qmp)
        if frame is None:
            continue
        frames += 1
        tile = prism_session.gpu_tile(frame.rgb, frame.width, rect)
        stamps = prism_session.frame_stamps(frame.rgb, frame.width, rect)
        if not prism_session.gpu_drawn(tile) or stamps is None:
            blank += 1
            if blank <= 3:
                (state.shots / f"vkwin-blank-{blank}.ppm").write_bytes(_ppm(frame.width, frame.height, frame.rgb))
        elif stamps[0] != stamps[1]:
            torn += 1
            if torn <= 3:
                (state.shots / f"vkwin-torn-{torn}.ppm").write_bytes(_ppm(frame.width, frame.height, frame.rgb))
        signatures.add(tile[2])
    print(f"VKWIN FRAMES {frames} read over VNC, {len(signatures)} different, {torn} torn, {blank} blank")
    if frames < 10 or torn or blank or len(signatures) < 2:
        print("FAIL: VKWIN FRAMES the window must show at least 10 reads of whole, "
              "changing frames, none torn or blank")
        return False
    if state.wait(qmp, "vkcube's rate line", lambda _q: vkwin_rates(_serial_since(state, since)) or None) is None:
        return False
    rates = vkwin_rates(_serial_since(state, since))
    worst = min(r[0] for r in rates)
    last = rates[-1]
    print(f"VKWIN RATE {len(rates)} lines, slowest {worst:.1f} fps; last {last[0]:.1f} fps, "
          f"worst gap {last[1]:.1f} ms, renderer {last[2]:.1f} ms, show {last[3]:.1f} ms")
    if worst < prism_session.VKGPU_MIN_FPS:
        print(f"FAIL: VKWIN RATE below {prism_session.VKGPU_MIN_FPS:.0f} fps")
        return False
    return True


def _vkcube_window(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """DEVICE, PLACED, DRAWN, SPIN, SHARP, FRAMES, RATE and CLOSED."""
    serial = state.serial_path
    screen = state.wait(qmp, "prism-wm's start", lambda _q: wm_screen(_serial(serial)))
    if screen is None:
        return False
    since = len(_serial(serial))
    state.send(qmp, type_keys(VKWIN_LINE) + " ret")
    launched = state.wait(qmp, "prism-session to launch vkcube",
                          lambda _q: parse_launched(_serial_since(state, since), VKWIN_APP))
    if launched is None:
        return False
    device = state.wait(qmp, "vkcube's device line",
                        lambda _q: _VKWIN_DEVICE.search(_serial_since(state, since)))
    if device is None:
        return False
    side = (int(device.group(2)), int(device.group(3)))
    print(f"VKWIN DEVICE {launched.line}; vkcube drawing on {device.group(1)} in a {side[0]}x{side[1]} window")

    def floated(_q):
        for m in _FLOATS.finditer(_serial_since(state, since)):
            if int(m.group(2)) == launched.pid:
                return m
        return None

    floats = state.wait(qmp, "prism-wm to float vkcube's window", floated)
    if floats is None:
        return False
    surface = floats.groups()[:2]
    rect = state.wait(qmp, "prismd to place vkcube's window",
                      lambda _q: placed_rect(_serial_since(state, since), surface))
    if rect is None:
        return False
    print(f"VKWIN PLACED surface {surface[0]} of {surface[1]} at {rect[0]},{rect[1]} {rect[2]}x{rect[3]}")
    if (rect[2], rect[3]) != side or side[0] <= 128:
        print(f"FAIL: VKWIN PLACED the window is not the {side[0]}x{side[1]} square vkcube draws, "
              "or no larger than a 128-pixel frame")
        return False

    first = state.wait_frame(qmp, "the GPU's cube in vkcube's window",
                             lambda f: prism_session.gpu_drawn(prism_session.gpu_tile(f.rgb, f.width, rect)))
    if first is None:
        return False
    clear, colours, signature = prism_session.gpu_tile(first.rgb, first.width, rect)
    print(f"VKWIN DRAWN clear {clear} colours {colours}")
    if state.wait_frame(qmp, "the cube to turn",
                        lambda f: prism_session.gpu_tile(f.rgb, f.width, rect)[2] != signature) is None:
        return False
    print("VKWIN SPIN turned")
    cols, rows = prism_session.change_lines(first.rgb, first.width, rect)
    (state.shots / "vkwin.ppm").write_bytes(_ppm(first.width, first.height, first.rgb))
    print(f"VKWIN SHARP colour changes at {cols} columns and {rows} rows "
          f"(a {UPSCALE_SIDE}-pixel frame scaled up: at most {UPSCALE_SIDE - 1} of each)")
    if min(cols, rows) < UPSCALE_SIDE:
        print(f"FAIL: VKWIN SHARP the window could be a {UPSCALE_SIDE}-pixel frame scaled up")
        return False

    if not _vkwin_frames(state, qmp, rect):
        return False

    text = _serial(serial)
    at = close_button(text, surface)
    if at is None:
        print(f"FAIL: VKWIN CLOSED prism-wm never said where surface {surface[0]}'s close button is")
        return False
    closing = len(text)
    click(qmp, screen, at)
    exited = f"session: pid {surface[1]} exited"
    if not _wait_line(state, qmp, exited, closing):
        return False
    shown = _VKWIN_SHOWN.search(_serial_since(state, closing))
    if shown is None:
        print("FAIL: VKWIN CLOSED vkcube did not report the frames prismd sampled")
        return False
    print(f"VKWIN CLOSED the close button ended vkcube after {shown.group(1)} frames shown; "
          f"the session reaped pid {surface[1]}")
    return True


def vkcube_gpu(args: argparse.Namespace) -> int:
    state = _start(args)
    if state is None:
        return EXIT_SETUP
    qemu = state.qemu
    try:
        qmp = fbcon_screen.Qmp(args.qmp, state.deadline)
        state.vnc = vnc_screen.VncScreen(args.vnc, time.monotonic() + 10)
        if not _to_prompt_plain(state, qmp):
            return EXIT_FAIL
        if not _vkcube_window(state, qmp):
            return EXIT_FAIL
        print("PASS: vkcube --gpu in the split session's terminal opened /bin/vkcube as a prismd "
              "client: Venus's cube drawn at its window's size, whole and changing in every read, "
              "at the compositor's rate, and closed by its close button")
        return 0
    except (OSError, ConnectionError) as e:
        print(f"FAIL: QMP or VNC: {e}")
        return EXIT_FAIL
    finally:
        state.timeline.enter("stop")
        qemu.kill()
        qemu.wait()
        print(state.timeline.report(state.shots))


# lxk's line for a program its own fault kills (lx lib/faultline.ritz), and
# what ash prints of it.
_FAULTED = re.compile(r"lxk: .*killed by signal|^Segmentation fault")
# What the screen is given to show the rest of a fault's lines.
FAULT_SETTLE_S = 1


def faulted(lines: list[str]) -> bool:
    """Whether the screen shows a program that a fault killed."""
    return any(_FAULTED.search(row) for row in lines)


def _type_screen(state: Watch, qmp: fbcon_screen.Qmp, line: str, what: str, predicate) -> bool:
    """Type `line` on a cleared screen and wait for one `predicate` accepts,
    printing the last screen when none comes. A program that a fault kills
    ends the wait."""
    state.send(qmp, type_keys(f"clear; {line}") + " ret")
    shown = state.wait_screen(qmp, what, lambda s: predicate(s) or faulted(s.lines))
    if shown is not None and not faulted(shown.lines):
        return True
    if shown is not None:
        print(f"FAIL: a fault killed a program while waiting for {what}")
        time.sleep(FAULT_SETTLE_S)
    frame = state.shot(qmp)
    for row in frame.screen().lines if frame is not None else []:
        if row:
            print(f"  | {row}")
    return False


def _shows(text: str):
    """A row that has `text`, other than the command line that names it."""
    return lambda s: any(text in row and "clear;" not in row for row in s.lines)


def _printed_rows(lines: list[str]) -> list[str] | None:
    """What a command printed on the screen it cleared: the rows with text
    above the prompt that followed. None before that prompt."""
    rows = [row.strip() for row in lines if row.strip()]
    if not rows or not starts_with_prompt(rows[-1]) or "clear;" in rows[-1]:
        return None
    return rows[:-1]


def _linux(state: Watch, qmp: fbcon_screen.Qmp, repository: str, package: str) -> bool:
    """CONFINED, CAPTURE, TRACE, ALPINE, APK, RAN and HOME."""
    installed = f"{LINUX_ROOT}/usr/bin/{package}"
    if not _type_screen(state, qmp, "ls /home", "`ls /home` to list only the login's home",
                        lambda s: _printed_rows(s.lines) == [LINUX_HOME]):
        return False
    print("CONFINED /home shows the session its own home only")
    if not _type_screen(state, qmp, "capture_check --once", "a capture of one ping", _shows(CAPTURED)):
        return False
    print("CAPTURE an administrator's terminal captured a ping")
    if not _traces(state, qmp):
        return False
    state.send(qmp, type_keys("export LX_FAULTS=1") + " ret")
    if not _type_screen(state, qmp, "linux --root", "ash's prompt",
                        lambda s: any(row.startswith("alpine:") for row in s.lines)):
        return False
    print("ALPINE linux --root opened ash")
    if not _type_screen(state, qmp, f"echo {repository} > /etc/apk/repositories; "
                        f"apk add --no-progress {package}", f"apk to install {package}",
                        _shows(f"Installing {package} ")):
        return False
    print(f"APK installed {package}")
    if not _type_screen(state, qmp, f"{package} /etc/apk", f"{package} to run", _shows("directories")):
        return False
    state.send(qmp, "e x i t ret")
    if state.wait_screen(qmp, "rzsh's prompt after ash", lambda s: s.prompt_ready()) is None:
        return False
    print(f"RAN {package}, and exit came back to rzsh")
    if not _type_screen(state, qmp, f"ls {installed}", f"{package} in the login's home",
                        lambda s: any(row.strip() == installed for row in s.lines)):
        return False
    print(f"HOME {installed} is in the login's home")
    return True


def _traces(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """TRACE: a job of the terminal's shell, traced from its prompt. Not the
    shell itself: it sleeps in one wait for strace, a call under way at the
    attach, which is not in the trace (docs/TRACING.md), so strace would
    print nothing. The job sleeps past the attach, then moves."""
    state.send(qmp, type_keys(f"clear; {TRACED_JOB}") + " ret")
    shown = state.wait_screen(qmp, "the traced job's notice",
                              lambda s: any(JOB_NOTICE.fullmatch(row) for row in _printed_rows(s.lines) or []))
    if shown is None:
        return False
    pid = next(m[1] for row in _printed_rows(shown.lines) if (m := JOB_NOTICE.fullmatch(row)))
    if not _type_screen(state, qmp, f"strace -p {pid}", "the job's calls after the attach, to its exit",
                        lambda s: any("Chdir(" in row for row in s.lines)
                        and any("Exit(0)" in row for row in s.lines) and s.prompt_ready()):
        return False
    print("TRACE   a terminal's job can be traced from its prompt, to its exit")
    return True


def _refused(state: Watch, qmp: fbcon_screen.Qmp, user: str) -> bool:
    """REFUSED: log out, and in as `user`, who has no grants."""
    state.send(qmp, prism_session.EXIT)
    if state.wait_frame(qmp, "the greeter after the logout",
                        lambda f: login_field(f) == _art().k.name_prompt) is None:
        return False
    if not state.give_name(qmp, "REFUSED", user):
        return False
    state.send(qmp, type_keys(user) + " ret")
    if state.wait_screen(qmp, f"{user}'s shell prompt", lambda s: s.prompt_ready()) is None:
        return False
    if not _type_screen(state, qmp, "capture_check --once", f"{user}'s capture to be refused",
                        _shows(NO_CAPTURE)):
        return False
    if not _type_screen(state, qmp, "linux uname -a", f"{user}'s `linux` to be refused",
                        _shows(NO_MACHINES)):
        return False
    print(f"REFUSED {user}, who has no grants, can neither capture packets nor run linux")
    return True


def linux(args: argparse.Namespace) -> int:
    state = _start(args)
    if state is None:
        return EXIT_SETUP
    qemu = state.qemu
    try:
        qmp = fbcon_screen.Qmp(args.qmp, state.deadline)
        if (not _to_prompt(state, qmp) or not _linux(state, qmp, args.repository, args.package)
                or not _refused(state, qmp, args.ungranted)):
            return EXIT_FAIL
        print(f"PASS: a desktop login captured packets, its `linux --root` opened Alpine in {LINUX_ROOT} "
              f"and apk installed {args.package} there; {args.ungranted} was refused both")
        return 0
    except (OSError, ConnectionError) as e:
        print(f"FAIL: QMP: {e}")
        return EXIT_FAIL
    finally:
        state.timeline.enter("stop")
        qemu.kill()
        qemu.wait()
        print(state.timeline.report(state.shots))


def quit_qemu(qemu: subprocess.Popen, qmp: "fbcon_screen.Qmp | None") -> None:
    """Stop QEMU with QMP `quit` on the scenario's own connection (QEMU
    serves one QMP client), so its wav audiodev writes the capture's header
    and its last buffer; kill it when there is no connection or that does
    not end it."""
    if qmp is not None:
        try:
            qmp.sock.settimeout(QUIT_TIMEOUT_S)
            qmp.call("quit")
        except (OSError, ConnectionError):
            pass
        try:
            qemu.wait(timeout=QUIT_TIMEOUT_S)
            return
        except subprocess.TimeoutExpired:
            pass
    qemu.kill()
    qemu.wait()


def _live_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--qmp", required=True)
    p.add_argument("--serial", required=True)
    p.add_argument("--shots", required=True)
    p.add_argument("--timeout", type=float, default=300)
    p.add_argument("--key-budget-ms", type=float, default=None,
                   help="key-to-frame budget (default 250 under TCG, 100 under KVM)")
    p.add_argument("qemu", nargs=argparse.REMAINDER)


def _gpu(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """GPUGRANT, GPUREFUSE and GPUPANE."""
    return (_gpu_probe(state, qmp, GPU_PROBE_APP, True, "GPUGRANT")
            and _gpu_probe(state, qmp, GPU_PLAIN_APP, False, "GPUREFUSE")
            and _pane_gpu(state, qmp))


def _launch(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """The image viewer, calc, the M3 chords, and M6's gate."""
    return (_view_images(state, qmp) and _launch_calc(state, qmp)
            and _chords(state, qmp) and _m6(state, qmp))


def _edit_all(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """A file from prism-open, a note from the launcher, then the clipboard."""
    return _edit(state, qmp) and _edit_note(state, qmp) and _clipboard(state, qmp)


def _tile_and_close(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """The tile checks, then `exit` in two of the three terminals they leave."""
    if not _tile(state, qmp):
        return False
    for left in (2, 1):
        since = len(_serial(state.serial_path))
        state.send(qmp, type_keys("exit") + " ret")

        def closed(_q, left=left, since=since) -> bool:
            now = last_shown(_serial_since(state, since))
            return now is not None and now.panes == left

        if (state.wait(qmp, f"exit to leave {left} of the terminals", closed) is None
                or _settled(state, qmp, "the terminals left to settle") is None):
            return False
    return True


def _log_out(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """CHORD, then LOGOUT to RELOGIN."""
    first_job = session_jobs(_serial(state.serial_path))[0]
    return _quit_chord(state, qmp) and _logged_out(state, qmp, first_job)


# Programs that link prism's display client and are not apps a shell starts
# to get a window, each with why the `shell` part leaves it out.
DISPLAY_CLIENT_SOURCE = "/prism/src/prismd/handles.ritz"
NOT_SHELL_APPS = {
    "prism-session": "the seat's broker",
    "prismd": "the display server",
    "prism-greeter": "the login, on authd's channel",
    "prism-prompt": "the trusted prompt, on prism-session's channel",
    "prism-wm": "the window manager, which holds the WM authority",
    "prism_session": "the v1 session, which owns the framebuffer",
    "prism_client": "`mode=prismd`'s client, which init starts",
    "elevate-probe": "the elevate boot's probe",
    "gpu-probe": "the gpu boot's probe",
    "open": "asks the session to open a file",
    "prism-open": "asks the session to open a file",
    "vulkan-samples": "asks the session for the GPU and draws in the terminal",
    "steven": "asks the session for the GPU relay and draws in the terminal",
    "bf": "buddhafinger in the terminal itself",
}
# What is typed for an app whose name alone does not start it on something
# to show; `vkcube` alone is a builtin of the shell.
APP_COMMANDS = {
    "imgview": "imgview /share/imgview/gatea.png",
    "vidz": "vidz /share/vidz/clip4.avi",
    "vkcube": "/bin/vkcube",
}
# What ends an app whose window prism-wm gave no close button: Escape, but
# for these.
APP_QUIT_KEYS = {
    "buddhafinger": "esc shift-semicolon q ret",
    "prismterm": prism_session.EXIT,
}
# An app nothing but the session can end: it goes last and stays open.
STAYS_OPEN = "tempest"
# How long one app gets to show its window once its name is typed.
APP_WINDOW_S = 20.0
# How long a window takes to come to its last size and place.
APP_SETTLE_S = 1.0
APP_END_S = 5.0
# Ends a program that stayed in the terminal: Ctrl-C, or an editor's `:q`.
LEAVE_TERMINAL_APP = "ctrl-c esc shift-semicolon q ret"
# A child of the shell that holds the filesystem and nothing else.
OUTSIDE_COMMAND = "elevate-probe outside /bin/calc"
FORGE_COMMAND = "elevate-probe forge"
FORGE_TEXT = "elevate-probe: the kernel kept the line the session's"
OUTSIDE_TEXT = f"calc: {NO_GRANT_PREFIX} prismd has not granted this process a connection"
# Two processes asking for a display at once.
PAIR_COMMAND = "calc & calc &"


def shell_apps(bin_dir: Path) -> list[str]:
    """Every display client staged in `bin_dir` that a shell could start:
    the programs whose build record lists prism's display client among its
    sources, but NOT_SHELL_APPS'."""
    found = []
    for record in sorted(bin_dir.glob("*.elf.manifest.json")):
        name = record.name.removesuffix(".elf.manifest.json")
        sources = json.loads(record.read_text())["sources"]
        if name not in NOT_SHELL_APPS and any(p.endswith(DISPLAY_CLIENT_SOURCE) for p, _ in sources):
            found.append(name)
    return sorted(found, key=lambda name: (name == STAYS_OPEN, name))


def _within(state: Watch, seconds: float, wait):
    """`wait()` with the boot's deadline no further off than `seconds`."""
    whole = state.deadline
    state.deadline = min(whole, time.monotonic() + seconds)
    try:
        return wait()
    finally:
        state.deadline = whole


def _app_shown(state: Watch, qmp: fbcon_screen.Qmp, app: str, job: int) -> Connection | None:
    """Type `app` at the prompt and wait for its window: its connection,
    made for a process of the session's job, or None after printing what
    the terminal says instead."""
    serial = state.serial_path
    since = len(_serial(serial))
    before = len(prismd_connections(_serial(serial)))
    command = APP_COMMANDS.get(app, app)
    state.send(qmp, type_keys(f"clear; {command}") + " ret")
    opened = _within(state, APP_WINDOW_S, lambda: _open_window(state, qmp, f"`{command}`", before, since, None))
    if opened is None:
        frame = state.shot(qmp)
        said = [line for line in frame.screen().lines if line.strip()] if frame else []
        print(f"FAIL: APP `{command}` typed at the shell showed no window; the terminal says {said}")
        return None
    conn, rect = opened
    if conn.pid not in job_members(_serial(serial), job):
        print(f"FAIL: APP {app}'s pid {conn.pid} is not one prism-session connected for job {job}")
        return None
    x, y, w, h = rect
    print(f"APP `{command}` typed at the shell opened a window, {w}x{h} at {x},{y}: "
          f"prismd connection {conn.id} for pid {conn.pid} of job {job}")
    return conn


def app_close_button(text: str, conn: Connection) -> tuple[int, int] | None:
    """Where prism-wm last said the close button of a window of `conn` is,
    or None for one it did not frame. A line names its client by the
    connection or the pid."""
    found = [m for m in _CLOSES_AT.finditer(text) if int(m.group(2)) in (conn.id, conn.pid)]
    return (int(found[-1].group(3)), int(found[-1].group(4))) if found else None


def _app_ended(state: Watch, qmp: fbcon_screen.Qmp, screen: tuple[int, int], app: str,
               conn: Connection, since: int) -> bool:
    """End `app` as a person would and get the prompt back: DOOM by its
    menu, an app with keys of its own by them, any other by its frame's
    close button or Escape. One that has already left needs nothing."""
    def gone(_q):
        return revoked(_serial_since(state, since), conn.id) or None

    time.sleep(APP_SETTLE_S)
    if app == DOOM_APP:
        if not _play_and_quit(state, qmp, "APP", since, conn):
            return False
    elif not gone(qmp):
        at = app_close_button(_serial_since(state, since), conn)
        if app in APP_QUIT_KEYS:
            state.send(qmp, APP_QUIT_KEYS[app])
        elif at is not None:
            click(qmp, screen, at)
            # Off the terminal's text, which is read next.
            prism_session.pointer_to(qmp, *screen, screen[0] - 1, screen[1] - 1)
        else:
            state.send(qmp, "esc")
        if _within(state, APP_END_S, lambda: state.wait(qmp, f"{app} to give its connection back", gone)) is None:
            return False
    state.send(qmp, type_keys("clear") + " ret")
    return state.wait_screen(qmp, f"the prompt after {app}", lambda s: s.cleared()) is not None


def _each_app(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """APP: each of the image's apps, typed at the terminal's shell, opens a window.
    Every app is tried, so one boot reports them all."""
    text = _serial(state.serial_path)
    screen, job = wm_screen(text), session_jobs(text)[0]
    if screen is None:
        print("FAIL: APP prism-wm never said how big its screen is")
        return False
    names, failed = state.shell_apps, []
    for app in names:
        since = len(_serial(state.serial_path))
        conn = _app_shown(state, qmp, app, job)
        if conn is None:
            failed.append(app)
            state.send(qmp, LEAVE_TERMINAL_APP + " " + type_keys("clear") + " ret")
            if state.wait_screen(qmp, f"the prompt after {app}", lambda s: s.cleared()) is None:
                return False
        elif app != STAYS_OPEN and not _app_ended(state, qmp, screen, app, conn, since):
            return False
    if failed:
        print(f"FAIL: {len(failed)} of {len(names)} apps typed at the shell showed no window: {', '.join(failed)}")
        return False
    print(f"APPS all {len(names)} apps on the image opened a window from the shell: {', '.join(names)}")
    return True


def _outside(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """OUTSIDE: calc started with the filesystem alone, so without the
    session's line, gets no display connection. FORGE: a program of the
    session cannot grant a channel that is inherited as the line is."""
    before = len(prismd_connections(_serial(state.serial_path)))
    if _run(state, qmp, OUTSIDE_COMMAND, OUTSIDE_TEXT) is None:
        return False
    if len(prismd_connections(_serial(state.serial_path))) != before:
        print("FAIL: OUTSIDE a process that inherited nothing was connected")
        return False
    print(f"OUTSIDE `{OUTSIDE_COMMAND}`: calc without the session's line got no display")
    if _run(state, qmp, FORGE_COMMAND, FORGE_TEXT) is None:
        return False
    print(f"FORGE `{FORGE_COMMAND}`: a session's program could not plant a line of its own")
    return True


def _pair(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """PAIR: two calcs started at once each get a connection and a window,
    though both wait on the session's one line for their answers."""
    serial = state.serial_path
    since = len(_serial(serial))
    screen = wm_screen(_serial(serial))
    state.send(qmp, type_keys(f"clear; {PAIR_COMMAND}") + " ret")

    def framed(_q) -> list[Connection] | None:
        text = _serial_since(state, since)
        conns = [c for c in prismd_connections(text) if app_close_button(text, c)]
        return conns if len(conns) == 2 else None

    conns = _within(state, APP_WINDOW_S, lambda: state.wait(qmp, f"two windows of `{PAIR_COMMAND}`", framed))
    if conns is None:
        return False
    # Both float at the middle of the screen, one over the other, so their
    # close buttons are one place and each click there ends the upper one.
    time.sleep(APP_SETTLE_S)
    at = app_close_button(_serial_since(state, since), conns[0])
    for closed in (1, 2):
        click(qmp, screen, at)
        if _within(state, APP_END_S, lambda: state.wait(
                qmp, f"{closed} of the two calcs to give its connection back",
                lambda _q: sum(revoked(_serial_since(state, since), c.id) for c in conns) >= closed or None)) is None:
            return False
    prism_session.pointer_to(qmp, *screen, screen[0] - 1, screen[1] - 1)
    state.send(qmp, type_keys("clear") + " ret")
    if state.wait_screen(qmp, "the prompt after both calcs", lambda s: s.cleared()) is None:
        return False
    print(f"PAIR `{PAIR_COMMAND}` opened two windows: pids {conns[0].pid} and {conns[1].pid}")
    return True


def _apps_selftest() -> bool:
    """shell_apps picks a display client by its build record, leaves out
    NOT_SHELL_APPS and every other program, and puts STAYS_OPEN last;
    app_close_button takes the last line for its own connection or pid."""
    client = ["/w/projects" + DISPLAY_CLIENT_SOURCE, "0"]
    other = ["/w/projects/coreutils/src/ls.ritz", "0"]
    records = {STAYS_OPEN: [client], "zcalc": [other, client], "ls": [other], "prism-wm": [client],
               "steven": [other, client]}
    with tempfile.TemporaryDirectory() as tmp:
        for name, sources in records.items():
            (Path(tmp) / f"{name}.elf.manifest.json").write_text(json.dumps({"sources": sources}))
        got = shell_apps(Path(tmp))
    if got != ["zcalc", STAYS_OPEN]:
        print(f"FAIL: selftest the apps on the image: {got}")
        return False
    log = ("prism-wm: surface 1 of 65540 closes at 10,20\nprism-wm: surface 1 of 19 closes at 30,40\n"
           "prism-wm: surface 1 of 7 closes at 50,60\n")
    if app_close_button(log, Connection(65540, 19)) != (30, 40) or app_close_button(log, Connection(3, 4)) is not None:
        print("FAIL: selftest an app's close button")
        return False
    page = bytes((0x1C, 0x2A, 0x36))
    shaded = bytearray(page * (40 * 40))
    shaded[(20 * 40 + 20) * 3] += 1
    for rgb, want in ((page * (40 * 40), True), (bytes(shaded), False)):
        if blank_page(Frame(40, 40, rgb), (4, 4, 32, 32)) != want:
            print(f"FAIL: selftest the editor's blank page: got {not want}, want {want}")
            return False
    return True


def _lone_terminal(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """Show desktop 2, which every other part leaves empty, and open a
    terminal there: its text is read as the login's own is."""
    start = state.wait(qmp, "prism-wm to tile the login's terminal",
                       lambda _q: last_shown(_serial(state.serial_path)))
    if start is None:
        return False
    since = len(_serial(state.serial_path))
    history = [start]
    for step in (ALT_2, SPLIT_STEPS[0]):
        now = _chord(state, qmp, step, since, history)
        if now is None:
            return False
        history.append(now)
    return state.wait_screen(qmp, "the prompt of a terminal alone on desktop 2",
                             lambda s: s.prompt_ready()) is not None


def _shell(state: Watch, qmp: fbcon_screen.Qmp) -> bool:
    """OUTSIDE, FORGE, PAIR, and APP for every app on the image."""
    return _lone_terminal(state, qmp) and _outside(state, qmp) and _pair(state, qmp) and _each_app(state, qmp)


# What `apps` does in one login, in this order. Each part starts at the
# prompt of a cleared terminal alone on desktop 1 and leaves one there, but
# for the last three: `launch`'s chords leave the terminals tiled, `shell`
# starts from any desktop, opens a terminal of its own and leaves STAYS_OPEN
# beside it, and `logout` starts from any desktop and ends the login.
APP_PARTS = {"gpu": _gpu, "edit": _edit_all, "music": _music, "richtext": _richtext,
             "tile": _tile_and_close, "launch": _launch, "shell": _shell, "logout": _log_out}
ANY_DESKTOP_PARTS = {"shell", "logout"}


def run_parts(names: list[str], play, at_prompt) -> str | None:
    """Play `names` in order, each from a prompt `at_prompt` saw, printing
    a PART line for each that passed; the name of the first that failed."""
    for name in names:
        if not at_prompt(name) or not play(name):
            print(f"FAIL: PART {name}")
            return name
        print(f"PART {name} passed")
    return None


def apps(args: argparse.Namespace) -> int:
    names = args.parts.split()
    unknown = [name for name in names if name not in APP_PARTS]
    if unknown or not names:
        print(f"SETUP ERROR: --parts {args.parts!r}: the parts are {' '.join(APP_PARTS)}", file=sys.stderr)
        return EXIT_SETUP
    found = shell_apps(Path(args.bin_dir))
    if "shell" in names and not found:
        print(f"SETUP ERROR: no display client is staged in {args.bin_dir}", file=sys.stderr)
        return EXIT_SETUP
    state = _start(args)
    if state is None:
        return EXIT_SETUP
    state.shell_apps = found
    qmp = None
    try:
        qmp = fbcon_screen.Qmp(args.qmp, state.deadline)
        if not _to_prompt(state, qmp):
            return EXIT_FAIL

        def at_prompt(name: str) -> bool:
            """The prompt back, then the terminal cleared: a part's windows
            must not cover the rows it reads."""
            if name in ANY_DESKTOP_PARTS:
                return True
            if state.wait_screen(qmp, f"the prompt before {name}", lambda s: s.prompt_ready()) is None:
                return False
            state.send(qmp, type_keys("clear") + " ret")
            return state.wait_screen(qmp, f"the terminal cleared for {name}",
                                     lambda s: s.prompt_ready() and not s.has("clear")) is not None

        if run_parts(names, lambda name: APP_PARTS[name](state, qmp), at_prompt) is not None:
            return EXIT_FAIL
        print(f"PASS: one login ran {', '.join(names)}")
        return 0
    except (OSError, ConnectionError) as e:
        print(f"FAIL: QMP: {e}")
        return EXIT_FAIL
    finally:
        state.timeline.enter("stop")
        quit_qemu(state.qemu, qmp)
        state.write_marks()
        print(state.timeline.report(state.shots))


def _login_onto_moved_home(state: Watch, qmp: fbcon_screen.Qmp) -> float | None:
    """The name and the right password at the greeter, then the prompt:
    the seconds from the password's Enter to the prompt, None when the
    prompt takes past HOME_MOVE_BOUND_S or the greeter gave the login up."""
    ready = state.wait(qmp, "prismd's ready line", lambda _q: parse_ready(_serial(state.serial_path)))
    if ready is None:
        return None
    print(f"READY {ready.strip()}")
    art = _art()
    if state.wait_frame(qmp, "the greeter's login",
                        lambda f: login_field(f) == art.k.name_prompt) is None:
        return None
    if not state.give_name(qmp, "HOMEMOVE"):
        return None
    since = len(_serial(state.serial_path))
    state.send(qmp, prism_session.PASSWORD)
    entered = time.monotonic()
    while time.monotonic() - entered < HOME_MOVE_BOUND_S:
        gave_up = GREETER_GAVE_UP.search(_serial_since(state, since))
        if gave_up is not None:
            print(f"FAIL: HOMEMOVE: the greeter gave the login up ({gave_up.group()!r}) "
                  f"after {time.monotonic() - entered:.1f} s")
            return None
        frame = state.shot(qmp)
        if frame is not None and frame.screen().prompt_ready():
            return time.monotonic() - entered
        time.sleep(POLL_S)
    print(f"FAIL: HOMEMOVE: no prompt {HOME_MOVE_BOUND_S:.0f} s after the password")
    return None


def home_move(args: argparse.Namespace) -> int:
    """HOMEMOVE: a login onto a plain home of `--files` files or more that
    moves into its own dataset reaches the prompt within HOME_MOVE_BOUND_S,
    kfs says the files moved within HOME_MOVE_MAX_MS, and `--probe`, one of
    them, reads back with SHA-256 `--probe-sha256` from the dataset."""
    state = _start(args)
    if state is None:
        return EXIT_SETUP
    qemu = state.qemu
    try:
        qmp = fbcon_screen.Qmp(args.qmp, state.deadline)
        took = _login_onto_moved_home(state, qmp)
        if took is None:
            return EXIT_FAIL
        print(f"HOMEMOVE the prompt came {took:.1f} s after the password "
              f"(bound {HOME_MOVE_BOUND_S:.0f} s)")
        moved = state.wait(qmp, f"kfs to move {args.home} into its dataset",
                           lambda _q: home_moved(_serial(state.serial_path), args.home))
        if moved is None:
            return EXIT_FAIL
        if moved.files < args.files:
            print(f"FAIL: HOMEMOVE: kfs moved {moved.files} files into {args.home}'s dataset, "
                  f"not the {args.files} or more the disk holds")
            return EXIT_FAIL
        if moved.ms > HOME_MOVE_MAX_MS:
            print(f"FAIL: HOMEMOVE: the move took {moved.ms} ms, past {HOME_MOVE_MAX_MS} ms")
            return EXIT_FAIL
        print(f"HOMEMOVE kfs moved {moved.files} files into {args.home}'s dataset "
              f"in {moved.ms} ms (bound {HOME_MOVE_MAX_MS} ms)")
        if _run(state, qmp, f"sha256sum {args.probe}", f"{args.probe_sha256}  {args.probe}") is None:
            frame = state.shot(qmp)
            if frame is not None:
                for line in frame.screen().lines:
                    if line.strip():
                        print(f"  screen: {line}")
            return EXIT_FAIL
        print(f"HOMEMOVE {args.probe} reads back from the dataset")
        print(f"PASS: a login onto a {args.files}-file home moved it into its dataset "
              f"in {moved.ms} ms, the prompt within {HOME_MOVE_BOUND_S:.0f} s")
        return 0
    except (OSError, ConnectionError) as e:
        print(f"FAIL: QMP: {e}")
        return EXIT_FAIL
    finally:
        state.timeline.enter("stop")
        qemu.kill()
        qemu.wait()
        print(state.timeline.report(state.shots))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest", help="exercise the harness without a guest")
    w = sub.add_parser("watch", help="boot QEMU and run the live phases")
    _live_args(w)
    el = sub.add_parser("elevate", help="boot QEMU to a prompt and elevate commands with sudo")
    _live_args(el)
    up = sub.add_parser("update", help="boot QEMU to a prompt and install a package through the trusted prompt")
    _live_args(up)
    ri = sub.add_parser("rz-install", help="boot QEMU to a prompt for one boot of the rzinstall stage")
    ri.add_argument("--leg", required=True, choices=sorted(RZ_INSTALL_BOOTS))
    _live_args(ri)
    dv = sub.add_parser("develop", help="boot QEMU to a prompt for one boot of the develop stage")
    dv.add_argument("--leg", required=True, choices=sorted(DEVELOP_BOOTS))
    dv.add_argument("--commit", required=True, help="the commit the clone in the home is of")
    dv.add_argument("--branch", required=True, help="the branch the guest pushes its commit to")
    _live_args(dv)
    tr = sub.add_parser("trust", help="boot QEMU to a prompt and trust a developer's root through the trusted prompt")
    _live_args(tr)
    tr.add_argument("--fingerprint", required=True, help="the root's, as `rz key show` prints it")
    ch = sub.add_parser("channel", help="boot QEMU to a prompt for one boot of the channel stage")
    ch.add_argument("--leg", required=True, choices=sorted(CHANNEL_BOOTS))
    ch.add_argument("--served", required=True, help="the directory channel_fixture.py serves")
    ch.add_argument("--url", required=True, help="the repository's URL, as the guest reaches it")
    ch.add_argument("--test-dir", required=True, help="the staged /test, with both builds of name_echo")
    _live_args(ch)
    parts = sub.add_parser("apps", help="boot QEMU to a prompt and run the session's app checks in one login")
    parts.add_argument("--parts", default=" ".join(APP_PARTS), help="which, in order (default: %(default)s)")
    parts.add_argument("--bin-dir", required=True, help="the staged /bin the image was packed from")
    _live_args(parts)
    li = sub.add_parser("linux", help="boot QEMU to a prompt, open Alpine with linux --root and apk add a package")
    li.add_argument("--repository", required=True, help="the apk repository's URL, as the guest reaches it")
    li.add_argument("--package", required=True, help="the package to install, a program of the same name")
    li.add_argument("--ungranted", required=True,
                    help="an account with no grants, whose password is its name")
    _live_args(li)
    hm = sub.add_parser("home-move", help="boot QEMU, log in onto a plain home that moves into its dataset")
    hm.add_argument("--home", required=True, help="the home kfs moves, /home/<name>")
    hm.add_argument("--files", type=int, required=True, help="the fewest files the home holds")
    hm.add_argument("--probe", required=True, help="a file of the home the guest hashes")
    hm.add_argument("--probe-sha256", required=True, help="its SHA-256, as sha256sum prints it")
    _live_args(hm)
    vk = sub.add_parser("vkcube-gpu", help="boot the Venus machine to a prompt and run vkcube --gpu in a window")
    vk.add_argument("--vnc", required=True, help="the VNC server's unix socket")
    _live_args(vk)
    args = ap.parse_args(argv)
    if args.cmd == "selftest":
        return selftest()
    if args.qemu and args.qemu[0] == "--":
        args.qemu = args.qemu[1:]
    if not args.qemu:
        ap.error(f"{args.cmd} needs -- QEMU ARGV")
    if args.cmd == "elevate":
        return elevate(args)
    if args.cmd == "update":
        return update(args)
    if args.cmd == "rz-install":
        return rz_install(args)
    if args.cmd == "develop":
        return develop(args)
    if args.cmd == "channel":
        return channel(args)
    if args.cmd == "trust":
        return trust(args)
    if args.cmd == "apps":
        return apps(args)
    if args.cmd == "linux":
        return linux(args)
    if args.cmd == "home-move":
        return home_move(args)
    if args.cmd == "vkcube-gpu":
        return vkcube_gpu(args)
    return watch(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
