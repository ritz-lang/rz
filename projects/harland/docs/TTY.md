# Terminals: the keyboard-to-program byte path

A terminal in Harland is a line discipline (`kernel/src/tty/ldisc.ritz`)
between a byte source and a reader. The console owns one; every
pseudo-terminal pair owns one for its slave. This page follows the bytes a
keyboard sends, and the two keys that are more than a character: Ctrl-C and
the arrows.

## The path

```
COM1 IRQ 4 ----------\
PS/2 keyboard -> i8042 IRQ 1 -> decode --+-> tty_console_input
xHCI keyboard -> HID reports ------------/        |
                                       attached? | no -> drop (below)
                                                 v
                          console Ldisc (raw while Prism runs) -> Prism stdin
    -> pump_shell (keys forwarded byte for byte, while the session scrolls)
    -> pty master write -> slave Ldisc -> rzsh's stdin -> the program
```

Prism starts one interactive `/bin/rzsh` on a pty at login and keeps it
for the session; it does not run a shell per line. With the console raw,
each key byte is written to the master at once. The shell's own line
editor echoes it, so the echo comes back through the master and Prism draws
it before Enter. A program the shell runs inherits the same slave, so a
full-screen program draws into the session.

## Input attachment: who owns the console

`tty_console_input` is the console's one input event source: COM1's
receive interrupt, the PS/2 keyboard and the USB HID keyboard all hand their
bytes to it. It feeds a line discipline whose input is delivered to a reader
only while that terminal is **attached** to a session.

The console is **attached from boot**: its input belongs to init, the first
session, so a key sent before init reads it waits in the queue for it, as on
any terminal. The tier-1 boot relies on this: it injects a key as soon as the
kernel's virtio keyboard is up, long before init asks for it.

A session claims the console with `tty_attach(fd, 1)` (syscall 110) and gives
it up with `tty_attach(fd, 0)`. Either call **flushes** what was typed before
it (the discipline's queue and the virtio keyboard's records), so the session
that claims the console starts clean. `ritzlib.termsession` claims it when it
enters raw mode (`term_enter_raw` / `term_state_raw` on Harland), the point
at which a program takes the terminal for input; `resume()` after a child
re-enters raw mode without claiming, so typed-ahead input survives. Prism
enters raw mode only after the splash has been replaced by the login, so the
splash's keystrokes are flushed then and never reach the password field.

While the console is detached, every byte that reaches the line discipline
is dropped: not queued, not echoed and not counted as an overrun.

The attachment belongs to the process that claims it and is released when
that process dies. It is saved and unwound through the same LIFO stack as
the terminal attributes and foreground (`tty/restore.ritz`), so `exit`, a
Ctrl-C kill, a fault and the reaper all put back what the process changed;
a refused attach changes nothing. Every attach and detach flushes the input,
so a previous owner's unread bytes cannot leak to the next.

A pseudo-terminal's slave is attached from creation: its input is the bytes
its session writes to the master, which are deliberate, not device input that
must be gated.

The rule follows from what the queue is for. It protects a paste or a
typed-ahead key from a reader that is momentarily busy, init at boot
included. What it must not do is carry a keypress across a phase the user
was not addressing into a prompt, so the program that paints the prompt
flushes when it claims the terminal. That is why a password typed at the
UEFI rainbow cannot turn into a login ten seconds later.

A virtio keyboard (`drivers/virtio/input.ritz`) is not a byte source: it
publishes key records through `sys_input_poll`/`sys_input_read`, and Prism
reads those instead of stdin when the machine has one. The records belong to
the console all the same. While it is detached, both syscalls drain the
device and hand out nothing. Each attach or detach (`tty_console_attach`)
drains what the device holds, as it flushes the discipline's queue. So a key
typed at the splash cannot reach the login by either path, and a key sent
before init reads it is init's.

The decoder sends the bytes a US terminal sends. Letters, digits, Enter
(CR), Tab and Backspace are one byte each; Ctrl+letter is the letter's low
five bits, so Ctrl-C is `0x03`. A navigation key is its ANSI sequence:

| Key | Bytes | Key | Bytes |
|---|---|---|---|
| Up | `ESC [ A` | Home | `ESC [ H` |
| Down | `ESC [ B` | End | `ESC [ F` |
| Right | `ESC [ C` | Page Up | `ESC [ 5 ~` |
| Left | `ESC [ D` | Page Down | `ESC [ 6 ~` |
| Insert | `ESC [ 2 ~` | Delete | `ESC [ 3 ~` |

With Shift held, Home and End send `ESC [ 1 ; 2 H` / `ESC [ 1 ; 2 F` and
Page Up/Down `ESC [ 5 ; 2 ~` / `ESC [ 6 ; 2 ~`, the forms a terminal keeps for
its scrollback. Set 1 is what a translated controller delivers (`E0` prefixes
an extended key); set 2 is decoded too, and its extended navigation codes are
mapped to the same sequences. A break sends nothing: a key is one press,
never a release.

## Ctrl-C

Prism reads the console in raw mode: `term_enter_raw` clears `TTY_ICANON`,
`TTY_ECHO` and above all `TTY_ISIG`, so Ctrl-C arrives as the byte `0x03`
instead of killing Prism. `pump_shell` writes every byte to the pty master.
At the prompt the shell's own raw mode has ISIG off, so Ctrl-C is a key for
its editor; while a command runs the slave's line discipline has ISIG on
(rzsh restores the terminal attributes around the command), so the write
raises the pair's interrupt rather than queuing the byte.

A pseudo-terminal's Ctrl-C is not the console's: the process that typed it
is the terminal's owner, not the foreground job, so it cannot kill itself.
`tty_setfg` on a pty fd names the foreground (`tty/fg.ritz` semantics,
stored per pair), and `syscall/runtime/pty.ritz` marks every live process in
it to exit with `TTY_INTR_STATUS` (130, 128 + SIGINT). rzsh names its
children (`TTY_FG_CHILDREN`) before it turns ISIG back on, so the command it
is about to run is covered. The marked process exits at its next return to
user, exactly as a driver death does; `proc_mark_exit_as` carries the status.

## The prompt line editor

Prism's session runs one interactive `/bin/rzsh` on a pty, so the line
editor at the prompt is rzsh's. Every key goes to the master: Up/Down
(`ESC [ A` / `ESC [ B`) recall the entered lines, and Left/Right
(`ESC [ C` / `ESC [ D`) move the caret through the line while Home/End
(`ESC [ H` / `ESC [ F`) reach its ends, so a byte typed or backspaced in the
middle edits there and Delete removes the byte at the caret. Prism reads
only the scrollback keys from the same bytes (`input/keyboard.ritz`): the
Shift forms `ESC [ 5 ; 2 ~`, `ESC [ 6 ; 2 ~`, `ESC [ 1 ; 2 H` and
`ESC [ 1 ; 2 F` move the emulator's viewport. The plain Home/End are the
editor's, not the viewport's. While a program runs, the shell hands it the
same terminal, so the program's own editor sees the keys.

## Where this is checked

- `projects/harland/test/test_i8042_decode.ritz`: set-1 and set-2
  navigation keys and their breaks, and the Shift-modified scroll forms.
- `projects/rzsh/test/test_editor.ritz`: Left/Right/Home/End move the caret
  and typing, Backspace and Delete edit at it, including mid-line.
- `projects/ritz/ritz0/tests/test_harland_pty.py`: a pty's foreground, and
  ISIG turning `0x03` into an interrupt (and echoing `^C`).
- `projects/ritz/ritz0/tests/test_harland_tty.py`: the line discipline's
  attachment — attached from reset, so a key before the first read is kept;
  a claiming session's flush drops what was typed before; input typed while
  detached is dropped; detaching drops unread bytes — and the source-level
  checks that the console is attached from boot, that COM1, PS/2 and xHCI
  all feed `tty_console_input`, and that termsession claims on entering raw
  mode but not on `resume()`.
- `projects/harland/tools/test_tier1_boot.sh`: a key injected as soon as the
  virtio keyboard is up reaches init's input check.
- `projects/harland/tools/test_virtio_keyboard_boot.sh`: a q35 boot whose
  only keyboard is `virtio-keyboard-pci`. QEMU's monitor injects F13-F17,
  F24, Menu, SysRq and the media keys; every Linux evdev code must appear in
  the kernel's input queue and in init's input read. QEMU 10.2's `sendkey`
  rejects `www`, `homepage` and `bookmark`, so KEY_WWW, KEY_HOMEPAGE and
  KEY_BOOKMARKS are not exercised.
- `projects/harland/tools/test_pointer_boot.sh`: a q35 boot with a USB
  keyboard and mouse and a virtio keyboard, tablet and mouse. After the USB
  mouse's own steps, QMP's `input-send-event` moves the
  tablet to absolute positions, clicks its three buttons, moves the mouse
  and turns its wheel; every record must reach the kernel's input queue and
  init's typed read (`ritzlib.input`'s `PointerTracker`), and `input_axis`
  must give the tablet's 0..32767 axes.
- `projects/prism/test/test_term.ritz`: the terminal reads only the Shift
  scroll sequences, leaving plain Home/End to the program.
- `projects/prism/test/test_session.ritz`: Up/Down recall and Ctrl-C
  abandoning a line.
- `projects/indium/tools/test_prism_boot.sh`: boots the real Prism image
  and, in `prism_session.py`, types into the splash and requires a clean
  login (nothing reached the password field), then types keys and requires
  them before Enter, types `echo xyz`, presses Left twice, inserts an `a`
  and requires `xayz`, runs `clear`, runs `sleep 100` then sends Ctrl-C and
  requires the prompt back, then presses Up and requires the line recalled.
  It then runs `ping 1.1.1.1` and, once a probe line shows, sends one
  Ctrl-C and requires the prompt within five seconds: ping spends its time
  parked in ShmWait on the network service, and a marked process stops that
  wait as it stops a sleep.
