# rzsh

Minimal cross-platform shell for Harland and Linux - interactive command execution with built-in commands.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Overview

rzsh is the shell for the Indium distribution running on the Harland microkernel. It is also fully functional on Linux, making it useful for testing shell behavior without requiring a full Harland VM. The cross-platform support is achieved through a clean OS abstraction layer using `[[target_os]]` conditional compilation in Ritz: platform-specific code (directory listing, process spawning) lives in the `os` module and is selected at compile time.

The shell provides basic interactive use: a prompt, command history, line editing with backspace, argument parsing, and execution of both built-in commands and external binaries found on the path. It is intentionally minimal - suitable for a development/debug shell in an early-stage OS.

## Features

- Interactive line editing with backspace
- Built-in commands: help, exit, cd, pwd, export, unset, pid, echo, clear, ls,
  `.`/`source`, set, shift, wait, kill, trace, poweroff, reboot
- Shell variables (`N=V`, `export N=V`) and expansion: `$N`, `${N}`, `$?`,
  and `~`, `~/path`, `~user` at the start of a word
- Quoting (`'...'`, `"..."`, `\x`), `;` and newline lists, `&&` and `||`,
  `cmd &`, `#` comments, a backslash that joins two lines
- `while LIST; do LIST; done`, `until LIST; do LIST; done` and
  `if LIST; then LIST; [elif LIST; then LIST;]... [else LIST;] fi`, over as
  many lines as they take, nested, in a pipeline, in `$(...)` and with
  redirections after them (`done > f`). `break [N]` and `continue [N]` act on
  the Nth loop around them. A loop's status is its last body command's, 0 if
  the body never ran; an `if`'s is its branch's, 0 if none ran. Ctrl-C ends
  every loop around the command it stops. With no arithmetic, a loop counts
  with the arguments:

  ```
  set -- 1 2 3 4 5; until rg -q ready log; do shift || break; sleep 1; done
  ```

  As a stage of a pipeline, or on Harland with a redirection after it, a
  compound command runs in a child shell: what it assigns stays there. On
  Harland a builtin with a redirection does too, so `shift 2> f` shifts
  nothing.
- Command substitution, `$(...)`: split into words unless it is quoted or
  assigned; an assignment's status is its command's (`X=$(false) || ...`)
- Redirection (`>`, `>>`, `<`; `2>file`, `2>>file`, `2>&1`, `1>&2`) and
  pipelines (`a | b`), on Linux by fork/dup2 and on harland by spawn_io
  children joined by pipes
- External command execution via spawn-and-wait, searched in `$PATH`
  (default `/usr/local/bin:/usr/bin:/bin` on Linux, `/bin` on harland);
  exported variables and the inherited environment reach children
- An interactive rzsh runs `~/.rzshrc` before its first prompt
- Scripts and env files:
  - `rzsh FILE ARGS...` runs FILE with `$0` its name and ARGS as `$1`..`$9`,
    `${10}`..; `$#` counts them, `"$@"` is each one word, `"$*"` all of them
    as one word, and `shift [N]` drops the first N. Unquoted, `$@` and `$*`
    are a word per argument too: rzsh splits no expansion into fields.
  - A file runs a command at a time, and stops at a syntax error (status 2):
    what follows one may be the rest of a loop.
  - `. FILE [ARGS...]` (or `source`) runs FILE's lines in this shell, so its
    variables, exports and `cd` stick; ARGS, if any, are its `$1`.. for that
    run. A FILE with no `/` is read from the current directory, never looked
    up on PATH. The status is the last line's; a missing file is 127 and an
    unreadable one 126, named on stderr; a file that sources itself stops 32
    levels down with an error.
  - A script runs by its name too (`./start.sh room-1`, or a name found on
    PATH), in a shell of its own that holds only exported variables. rzsh
    reads its first line when the kernel won't start it: Harland's never
    starts a script, and Linux's only when its `#!` program is there. No
    `#!` line, or one naming rzsh (`#!/bin/rzsh`, `#!/usr/bin/env rzsh`), and
    rzsh runs it; another `#!PROGRAM [ARG]` runs PROGRAM [ARG] FILE ARGS if
    that program is on the system, else the error names it (status 126), as
    it does a binary that is not a program. A script on Linux still needs
    its execute bit.
  - `set -a` exports every later assignment until `set +a`, so a plain
    `KEY=VALUE` env file can be exported in one line, and `set -- ARGS`
    replaces the arguments:

    ```
    set -a ; . ~/adele.env ; set +a
    adele agent ...
    ```
- Linux programs on Harland: a command the kernel refuses as not native
  (a Linux ELF) runs through `/bin/lx`, in the Alpine root `linux` made,
  in rzsh's working directory with its fds; its exit code (130 after
  Ctrl-C) is `$?`. With no `/bin/lx` the error says so (status 126).
  Alpine's programs are on PATH only if you opt in, after the native
  `/bin` so native names win, in `~/.rzshrc`:

  ```
  export PATH=/bin:$HOME/.linux/alpine/usr/bin:$HOME/.linux/alpine/bin
  ```
- Not supported: globbing, `` `...` ``, `$((...))`, here-docs, `for`,
  `case`, functions, `NAME=VALUE cmd`, a list, a compound command or a
  builtin in the background
- Directory listing via OS abstraction layer
- Cross-platform: compiles for both Harland and Linux
- Conditional compilation via `[[target_os]]` attributes
- Position-independent executable (PIE) for Harland

## Installation

```bash
# Build both targets (run from the monorepo root; `rz` sets RITZ_PATH itself).
# Per-target selection is declared in ritz.toml's [[bin]] sections, not on the
# command line — `rz build` has no --target flag.
./rz build rzsh

# Harland binary (freestanding PIE):
#   projects/rzsh/build/debug/rzsh.elf
# Linux binary (for testing):
./projects/rzsh/build/debug/rzsh.linux --help
```

## Usage

```
$ rzsh
rzsh - Ritz Shell v0.1 (linux)
> help
Built-in commands:
  help   - Show this help
  exit   - Exit the shell
  pid    - Show process ID
  echo   - Echo arguments
  clear  - Clear the screen
  ls     - List directory contents

> ls /
bin  dev  etc  home  lib  proc  usr

> echo Hello from rzsh!
Hello from rzsh!

> pid
12345

> exit
```

```ritz
# OS abstraction layer (os.ritz)
# Platform-specific functions selected at compile time

[[target_os = "linux"]]
fn os_readdir(path: *u8, buf: *u8, buf_size: i64) -> i64
    # Linux getdents64 implementation

[[target_os = "harland"]]
fn os_readdir(path: *u8, buf: *u8, buf_size: i64) -> i64
    # Harland syscall implementation
```

## Dependencies

- `ritzlib` - Standard library (sys, str)

## Status

**Active development.** Measured 2026-09-12: `./rz build rzsh` exits 0, producing
both `build/debug/rzsh.elf` (Harland) and `build/debug/rzsh.linux`;
`rzsh.linux --help` exits 0, and `./rz test rzsh` exits 0 with
`Σ 15 passed, 0 failed` across 3 test files.

Interactive shell loop, built-in commands, line editing and external command
execution work on both Linux and Harland. The shell runs on Harland as part of
the Indium distribution's init sequence (`make -C projects/indium rzsh` pulls it
in).

AGAST #2461 added `cd`/`pwd`, variables, `$?`, `;`, quoting, redirection and
pipes; `projects/ritz/tools/smoke_stack rzsh` runs a scripted session per
feature against rzsh.linux, and `test/test_parse.ritz` / `test/test_shell.ritz`
cover the tokenizer and `run_line`. Redirection and pipes wait on harland
syscalls (fork/pipe/dup2).

## License

MIT License - see LICENSE file
