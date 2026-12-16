# Colour on a terminal only: one output layer

`/bin/ls > files.txt` wrote ANSI escape codes into the file. The listing code
was not at fault: a caller told it stdout was a terminal. Each program answered
that question itself, and the Harland arm of `ls` hardcoded `true` because
"Harland's console is the terminal" — so a redirect on Harland still looked
like a console. This note records the convergence onto one layer.

## The layer

`ritzlib/tty.ritz` already had the primitives: `is_terminal(fd)` (Linux
`tcgetattr`, Harland `tty_getattr`) and `ColorChoice` with git's no-color.org
policy (`NO_COLOR`, `CLICOLOR_FORCE`, `TERM=dumb`). The output abstraction is
built on them, not beside them:

| Item | What it answers |
|------|-----------------|
| `Stdout.new()` | stdout (fd 1), with the kernel's terminal answer read once |
| `Stdout.with_terminal(is_tty)` | the same, with the answer stated (for a test) |
| `stdout.is_terminal()` | is stdout a terminal: false for a pipe, file or redirect |
| `stdout.use_colour(choice)` | does `choice` put colour on stdout, per the environment |

A program asks `Stdout` once. Layout (`-C`) and colour then agree, and a
redirect gets neither. `use_colour` is where a tool with a `--color` flag
reduces that flag to a bool; `ls` needs only the terminal answer today.

## What changed

- `projects/ls/src/main.ritz` dropped its two per-target `stdout_is_terminal`
  functions and passes `Stdout.new().is_terminal()` to `ls_main`. The Linux arm
  was already correct; the Harland arm's `true` was the redirect bug.
- `projects/rzsh/src/os.ritz` replaced its per-target `os_stdout_is_terminal`
  with `Stdout.new().is_terminal()`, so the `ls` builtin's layout and colour
  follow the redirect on Harland too.
- `ritzlib/ls.ritz` is unchanged: it still takes the terminal answer as
  `default_columns`, which its tests and `rzsh` drive directly.
- `projects/coreutils` has no ANSI output today (`ritzgrep` does not colour),
  so it has no isatty helper to remove. When a tool there colours, it uses
  `Stdout`, not its own `tcgetattr`.

## Why Harland is fixed

The Harland kernel's `tty_getattr` handler (`sys_tty_getattr_handler` in
`kernel/src/syscall/runtime/file.ritz`) answers `ENOTTY` for any of fds 0-2
that names a file or a pipe (`tty_fd_ok`), the console otherwise, and a pty end
for a pty. So `is_terminal(@fd_stdout())` is false exactly when stdout is redirected.
The hardcoded `true` skipped that check; calling `is_terminal` restores it.

## Tests

- `ritzlib/tests/test_tty.ritz` exercises `Stdout` (cached answer, stated
  answer, `Always`/`Never` ignoring the stream); the existing `ColorChoice`
  rows pin `Auto`, and `is_terminal` on a pty master pins the terminal case.
- `projects/ls/test/test_ls_bin.ritz` runs the built Linux binary with its
  stdout on a pipe: `--color=auto` carries no ESC byte, `--color=always`
  does, so the check can see an escape when one is written.
- `projects/rzsh/test/test_os_terminal.ritz` runs the built Linux shell the
  same way, through the `ls` builtin's `os_stdout_is_terminal` decision.
- A pty that yields colour is the composition of the two: `is_terminal` is
  true on a pty, and `ls` colours when `default_columns` is true. The Harland
  ELF cannot run on this host, so its proof is the kernel handler above plus a
  clean Harland build on all three compilers, not a guest run.
