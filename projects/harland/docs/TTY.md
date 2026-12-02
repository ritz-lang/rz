# Terminals: the keyboard-to-program byte path

A terminal in Harland is a line discipline (`kernel/src/tty/ldisc.ritz`)
between a byte source and a reader. The console owns one; every
pseudo-terminal pair owns one for its slave. This page follows the bytes a
keyboard sends, and the two keys that are more than a character: Ctrl-C and
the arrows.

## The path

```
PS/2 keyboard -> i8042 IRQ 1 -> drivers/i8042/decode.ritz -> tty_console_input
    -> console Ldisc (raw while Prism runs) -> Prism stdin
    -> pump_shell (keys forwarded byte for byte, while the session scrolls)
    -> pty master write -> slave Ldisc -> rzsh's stdin -> the program
```

Prism starts one interactive `/bin/rzsh` on a pty at login and keeps it
for the session; it does not run a shell per line. With the console raw,
each key byte is written to the master at once. The shell's own line
editor echoes it, so the echo comes back through the master and Prism draws
it before Enter. A program the shell runs inherits the same slave, so a
full-screen program draws into the session.

`make -C projects/indium prism` attaches no virtio keyboard: the machine's
PS/2 keyboard is the console's input device. `drivers/virtio/input.ritz`
publishes events to userspace through `sys_input_poll`/`sys_input_read`; it
is not on this path.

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
only the scrollback keys from the same bytes (`session/desk.ritz`): the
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
- `projects/prism/test/test_term.ritz`: the terminal reads only the Shift
  scroll sequences, leaving plain Home/End to the program.
- `projects/indium/tools/test_prism_boot.sh`: boots the real Prism image
  and, in `prism_session.py`, types keys and requires them before Enter,
  types `echo xyz`, presses Left twice, inserts an `a` and requires `xayz`,
  runs `clear`, runs `sleep 100` then sends Ctrl-C and requires the prompt
  back, then presses Up and requires the line recalled. It then runs
  `ping 1.1.1.1` and, once a probe line shows, sends one Ctrl-C and
  requires the prompt within five seconds: ping spends its time parked in
  ShmWait on the network service, and a marked process stops that wait as
  it stops a sleep.
