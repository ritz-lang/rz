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
    -> run_keys (session line editor) or pump (a command on a pty)
    -> pty master write -> slave Ldisc -> rzsh's stdin -> the program
```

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

Set 1 is what a translated controller delivers (`E0` prefixes an extended
key); set 2 is decoded too, and its extended navigation codes are mapped to
the same sequences. A break sends nothing: a key is one press, never a
release.

## Ctrl-C

Prism reads the console in raw mode: `term_enter_raw` clears `TTY_ICANON`,
`TTY_ECHO` and above all `TTY_ISIG`, so Ctrl-C arrives as the byte `0x03`
instead of killing Prism. While a command runs, `pump` writes every byte to
the pty master. The slave's line discipline has ISIG on (rzsh restores the
terminal attributes around the command), so the write raises the pair's
interrupt rather than queuing the byte.

A pseudo-terminal's Ctrl-C is not the console's: the process that typed it
is the terminal's owner, not the foreground job, so it cannot kill itself.
`tty_setfg` on a pty fd names the foreground (`tty/fg.ritz` semantics,
stored per pair), and `syscall/runtime/pty.ritz` marks every live process in
it to exit with `TTY_INTR_STATUS` (130, 128 + SIGINT). rzsh names its
children (`TTY_FG_CHILDREN`) before it turns ISIG back on, so the command it
is about to run is covered. The marked process exits at its next return to
user, exactly as a driver death does; `proc_mark_exit_as` carries the status.

## Up and Down at the prompt

Prism's session runs each entered line as `/bin/rzsh -c` on a fresh pty, so
the interactive line editor at the prompt is Prism's, not rzsh's. The
session keeps the entered lines (`session/desk.ritz`, bounded at
`LINE_HISTORY_MAX`) and reads `ESC [ A` / `ESC [ B` in its key-sequence
buffer: Up recalls the previous line, Down walks forward, and Down past the
newest is an empty line. Ctrl-C at the prompt abandons the line being typed.
While a program runs, `pump` forwards the same bytes to the master, so the
program's own editor sees them.

## Where this is checked

- `projects/harland/test/test_i8042_decode.ritz`: set-1 and set-2
  navigation keys and their breaks.
- `projects/ritz/ritz0/tests/test_harland_pty.py`: a pty's foreground, and
  ISIG turning `0x03` into an interrupt (and echoing `^C`).
- `projects/prism/test/test_session.ritz`: Up/Down recall and Ctrl-C
  abandoning a line.
- `projects/indium/tools/test_prism_boot.sh`: boots the real Prism image
  and, in `prism_session.py`, runs `sleep 100`, sends Ctrl-C and requires
  the prompt back, then presses Up and requires the line recalled.
