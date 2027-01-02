# Harland Kernel Contract for Filesystem Drivers

This document defines the stable interface that Harland provides to filesystem drivers like Goliath. Implementing against this contract ensures forward compatibility.

---

## Contract Version

**Version**: 1
**Status**: Native ABI. The live discriminants are `ritzlib.harland.abi`.
**Last Updated**: 2026-12-08

---

## Overview

Goliath runs as a system service and communicates with:
1. **Applications** (Ring 3) - via IPC channels
2. **Block drivers** (Ring 1) - via IPC channels
3. **Kernel** (Ring 0) - via syscalls

Rings 1 and 2 are tiers, not CPU privilege levels. Goliath, the block drivers
and every application run at CPL 3, each in its own address space; what makes
a process a ring-1 driver or a ring-2 service is the capabilities the kernel
grants it at spawn. Every access at CPL < 3 is a supervisor-mode access (Intel
SDM Vol 3 §4.6) and long mode has no segment limits, so a lower CPL would not
isolate a driver from the kernel. This is decision D8 in
[`RING1_DRIVER.md`](RING1_DRIVER.md); seL4, QNX, MINIX 3 and Fuchsia do the same.

This contract specifies the syscall interface Goliath depends on.

The live syscall numbers are ABI version 1 in `ritzlib.harland.abi`.
[`POSIX_PERSONALITY.md`](POSIX_PERSONALITY.md) §5.1 lists every one.
A parenthetical number in the sections below is the pre-flag-day draft.
It is not the value a program puts in rax.

---

## System Call Contract

### Conventions

- **Syscall ABI**: AMD64 SYSCALL instruction
  - RAX = syscall number
  - RDI, RSI, RDX, R10, R8, R9 = arguments 1-6
  - RAX = return value (negative = error)
- **Errors**: Negative return values are negated errno codes
- **Pointers**: Must be in caller's valid address space

### Core Syscalls

#### SYS_EXIT (20)

```ritz
# Terminate the calling process
fn sys_exit(code: i32) -> !
```

- **code**: Exit code (0 = success)
- **Returns**: Never returns

#### SYS_YIELD (24)

```ritz
# Yield CPU to scheduler
fn sys_yield() -> i32
```

- The next runnable process runs; the caller runs again when its turn
  comes round (at once if nothing else can run). Processes are also
  preempted: a 100 Hz LAPIC tick, calibrated against the TSC, round-robins
  the runnable processes whenever it interrupts ring 3 (AGAST #3629).
- **Returns**: 0 on success

#### SYS_SPAWN_BG (28)

```ritz
# Start a program without waiting for it (AGAST #3629)
fn sys_spawn_bg(path: *u8, argv: **u8, argc: i32) -> i64
```

- Like SYS_SPAWN_ARGS (25), which blocks until the child exits; here the
  caller and the child both run. `sys_wait(pid)` (22) sleeps until the child
  exits and returns its exit code. A child whose parent exits first is
  detached: nobody can wait for it, and its exit frees its slot.
- **Returns**: the child's pid, or a negative errno (ENOENT, ENOEXEC,
  ENOMEM, EAGAIN with 32 processes live, E2BIG, EFAULT)
- argv is at most 1024 strings and 64 KiB with their NULs
  (syscall/runtime/argv.ritz `ARGV_COUNT_MAX`, `ARGV_BYTES_MAX`); past
  either the spawn is E2BIG and nothing starts.
- The child's fds 0-2 are the caller's: a pipe or pty end there is shared
  with it (AGAST #4955, #5300), and so is an open file, with its offset
  and its bytes, as dup shares one (AGAST #7530). It gets no other fd of
  the caller's.

#### SYS_PIPE (29)

```ritz
# A pipe (AGAST #4955): Linux's number and ABI
fn sys_pipe(fds: *[2]i32) -> i32
```

- `fds[0]` reads what `fds[1]` writes, the lowest free fds. A pipe holds
  4096 bytes. `read` returns as soon as any bytes are there, 0 (end of file)
  once every write end is closed, and sleeps while the pipe is empty;
  `write` returns once all its bytes are in, sleeping while the pipe is
  full, and is EPIPE once every read end is closed. `poll` reports POLLIN
  on a readable read end and POLLOUT on a writable write end. `fstat` says
  S_IFIFO. A pipe needs no capability. 64 pipes can be open at once.
- **Returns**: 0, or ENFILE (no pipe free), EMFILE (no fd free), ENOMEM, EFAULT

#### SYS_FCNTL (0x121)

```ritz
# The status flags of an open file: Linux's commands and flag values
fn sys_fcntl(fd: i32, cmd: i32, arg: i32) -> i32
```

- `F_GETFL` (3) returns the access mode and status flags. `F_SETFL` (4)
  sets or clears `O_NONBLOCK` (0x800) as `arg` has it; the access mode and
  the creation flags in `arg` are ignored.
- On a pipe end with `O_NONBLOCK`, a `read` of an empty pipe and a `write`
  to a full one are EAGAIN instead of sleeping; a `write` that fits in part
  returns the bytes that went in. A regular file keeps the flag, and its
  reads and writes never wait anyway.
- The flag belongs to the open file: every fd on that pipe end shares it,
  a spawned child's included. The pipe's other end has its own.
- **Returns**: the flags or 0; EBADF; EINVAL for another command, for a
  changed `O_APPEND`, and for `O_NONBLOCK` on the console, a pty or
  `/dev/null`, which do not keep it.

#### SYS_SPAWN_IO (90)

```ritz
# Start a program with its fds 0-2 taken from the caller's (AGAST #4955)
# and its capability table seeded from the caller's list (AGAST #5550)
struct SpawnIo
    stdio: SpawnStdio          # { stdin: i32, stdout: i32, stderr: i32 }
    caps: SpawnCaps            # { count: u32, handles: [32]u64 }
    job: u64                   # a packed JOB handle, or 0: the caller's job
    envc: i32                  # extra NAME=VALUE entries at envp
    flags: u32                 # SPAWN_EXACT_CAPS (1): the seeds only; SPAWN_BATCH (2): batch work, off the BSP;
                               # SPAWN_SERVICE (4): a marked service; SPAWN_GROUP (8): a group of its own;
                               # SPAWN_STOPPED (16): held until SYS_SPAWN_START;
                               # SPAWN_TIED (32), with SPAWN_GROUP: the group ends with the caller
    envp: u64
fn sys_spawn_io(path: *u8, argv: **u8, argc: i32, io: *SpawnIo) -> i64
```

- Like SYS_SPAWN_BG (28). `stdio` is `{ stdin: i32, stdout: i32, stderr:
  i32 }`: each the caller's fd that the child's fd 0, 1 or 2 shares;
  `{ 0, 1, 2 }` is the caller's own stdio. Each must be a pipe end, a pty
  end or a console fd. A child closing a redirected fd 0-2 gets the console back
  there. `ritzlib.command`'s `Command` is the portable API.
- `caps.handles[0..caps.count]` are packed handles the kernel copies into
  the child's fresh table, before it inherits the ambient capabilities:
  handle i is the child's table index i with generation i+1. Each must be
  one the caller holds with CAP_RIGHT_GRANT; a device capability is the
  kernel's to grant and is refused. `count` above 24 is EINVAL.
  With `flags` SPAWN_EXACT_CAPS the child gets those seeds and nothing
  else: no ambient capability. With SPAWN_BATCH the child is batch work
  (rz's compile, assemble and link steps) and is homed as on a `place-ap`
  boot: on an AP whenever one can take it (docs/SMP_USER.md §5). It and its
  children run when no interactive process on their CPU can, and in a
  bounded turn when one never sleeps (§4). With SPAWN_SERVICE the child is
  a marked service: homed on an AP no other marked service holds while there
  are enough, run before every unmarked process there, and given the CPU
  when it wakes. It needs SERVICE (524288) on the child's job, else EPERM; a
  job made by a process without SERVICE on its parent gives none. Its
  children are not marked. SPAWN_SERVICE with SPAWN_BATCH is EINVAL. With
  SPAWN_GROUP the child starts in a new group of its own (see Groups
  below), made with it, and EAGAIN when only the reserve of job slots is
  left: the child is never started without its group. With SPAWN_TIED as
  well, the group is tied to the caller: it ends when the caller exits
  (see Groups). SPAWN_TIED without SPAWN_GROUP is EINVAL. With SPAWN_STOPPED
  the child is held for SYS_SPAWN_START (below). Any other flag bit is
  EINVAL, and so is SPAWN_STOPPED for SYS_SPAWN_TRACED.
- `job` names the job the child starts in (see Jobs below): a JOB handle
  the caller holds with CAP_RIGHT_SPAWN. 0 starts it in the caller's own
  job, on which the caller needs a handle with SPAWN too; no handle packs
  to 0, since generations start at 1. A caller in a group starts the
  child in that group, for 0 and for a handle on its own job alike. Every process spawn (SYS_SPAWN,
  SYS_SPAWN_ARGS, SYS_SPAWN_BG, SYS_SPAWN_TRACED alike) needs SPAWN on the
  child's job and a NAMESPACE capability with READ.
- **Returns**: as SYS_SPAWN_BG, and EBADF (nothing started) for a stdio fd
  that is not open or is a file, EPERM for a seed the caller cannot pass on,
  no SPAWN on the child's job or no NAMESPACE, ESRCH for a job that has ended or is
  ending, ENOMEM when the child's table is full

#### SYS_SPAWN_TRACED (0x209)

```ritz
# Start a program stopped at its first instruction, for the debugger on COM2
fn sys_spawn_traced(path: *u8, argv: **u8, argc: i32, io: *SpawnIo) -> i64
```

- As SYS_SPAWN_IO, with the child handed to the kernel's debug stub
  (`projects/rdb/DESIGN.md`). Each time the child stops, the stub serves the
  debugger with interrupts off until it resumes the child, and the rest of the
  machine waits. One program is traced at a time.
- The caller needs TRACE on the root job: what stops is the machine, not
  one job. init and the `mode=shell` console shell hold it; a login
  session holds TRACE on its own job only.
- At the first stop a debugger has 5 s to send a request the stub serves. If
  none comes the child is killed, the stub is free again and the kernel logs
  `[rdb] no debugger on COM2`. After that first request there is no limit: a
  debugger that disappears later still holds the machine, until it is back on
  the line. Only a holder of TRACE on the root job can bring that about.
- **Returns**: as SYS_SPAWN_IO, and with nothing started: EPERM without TRACE
  on the root job, ENODEV on a machine with no COM2, EAGAIN while another
  program is traced, EINVAL for SPAWN_SERVICE and SPAWN_STOPPED.

#### SYS_SPAWN_START (0x213)

```ritz
# Run a child spawned with SPAWN_STOPPED
fn sys_spawn_start(pid: i32) -> i64
```

- A child spawned with SPAWN_STOPPED is made and loaded, has its pid, fds
  and capabilities, counts in its job, and has run no instruction (its state
  is NEW). This call runs it, homed among what runs now. `TraceAttach`
  between the two traces it from its first instruction.
- Only the parent may start it, once.
- Nothing leaves it behind. SYS_KILL, the end of its job or group and a
  terminal's Ctrl-C end it as they end a running process, with the same
  status, before its first instruction. So does its parent's exit, since no
  one else could start it.
- A SYS_WAIT for a child its parent still holds sleeps until something else
  ends it. `ritzlib.command`'s `spawn_held` gives a `HeldChild`, which has
  no wait until it is started and ends the child when it is dropped.
- **Returns**: 0, or ESRCH when `pid` is not held for the caller: started
  already, told to exit, or not its child.

#### SYS_PTY_OPEN (96)

```ritz
# A pseudo-terminal pair (AGAST #5300): fds[0] master, fds[1] slave
fn sys_pty_open(fds: *[2]i32) -> i32
```

- **A syscall, not /dev/ptmx.** Harland's namespace has no device nodes, so
  the Linux open /dev/ptmx + /dev/pts/<n> sequence has nothing to open. One
  call returns both ends, as `pipe(2)` returns its two; `ritzlib.term`'s
  `pty_open` wraps it as a `Pty` that owns both fds.
- `fds[0]` is the master, `fds[1]` the slave, the lowest free fds. The slave
  is a tty with its own line discipline (`tty/ldisc.ritz`), echo and window
  size, so a program spawned on it sees fd 0-2 as a terminal. A write to the
  master is typed input for the slave, through the slave's line discipline;
  the echo and the slave's own writes are what a read of the master returns.
  A read of the slave returns a line (canonical) or a byte (raw), as `read(0)`
  does on the console. `poll` reports POLLIN/POLLOUT on both ends; `fstat`
  says S_IFCHR. A closed master gives the slave EOF; a write to the slave
  without a master is EIO. A pty needs no capability. 8 pairs can be open at
  once.
- **Returns**: 0, or ENFILE (no pty free), EMFILE (no fd free), ENOMEM, EFAULT

#### SYS_WAIT_NOHANG (91), SYS_KILL (92)

```ritz
# Collect a child's exit if it has one, without sleeping (AGAST #4959)
fn sys_wait_nohang(pid: i32) -> i64
# Stop a child (AGAST #4959)
fn sys_kill(pid: i32) -> i64
```

- `wait_nohang` is SYS_WAIT that never sleeps: the exit code of the
  caller's exited child `pid`, which is reaped; EAGAIN while it runs.
- `kill` makes the caller's child `pid` exit at its next return to user
  with 137 (128 + SIGKILL's 9): woken if it sleeps (a pipe, a wait, a
  timed poll), stopped if it computes. Harland has no signals, so there is
  no signal number. A child that has exited and is not reaped yet is 0.
  `ritzlib.command`'s `Child.try_wait` and `Child.kill` are the portable
  API (ritz-lsp's ritz1 deadline).
- **Returns**: wait_nohang the exit code, or EAGAIN, ECHILD (no unreaped
  child of the caller has that pid); kill 0, or ESRCH (no child of the
  caller has that pid)

#### SYS_WAIT_ANY (0x210)

```ritz
# Sleep until one of a set of the caller's children has exited
fn sys_wait_any(pids: *i32, count: i64) -> i64
```

- The index in `pids` of the first child that has exited, sleeping until
  one has; any child's exit wakes the caller, which looks at its set again
  (`proc/table.ritz` `WAIT_ANY_CHILD`). Nothing is reaped: `wait(pid)` or
  `wait_nohang(pid)` then collects the code at once. `count` is 1 to 64.
  `ritzlib.command`'s `wait_any` is the portable API, which collects the
  child too (Linux: a pidfd per child), so `rz build -jN` refills a slot
  as soon as any step ends.
- **Returns**: the index, or EINVAL (`count` out of range), EFAULT (a set
  the caller cannot read), ECHILD (a pid is no unreaped child of the
  caller)

#### SYS_NANOSLEEP (93), SYS_CLOCK_GETTIME (94)

```ritz
# Linux's ABI under Harland's numbers (Linux's 228 is NetAttach here)
fn sys_nanosleep(req: *Timespec, rem: *Timespec) -> i32
fn sys_clock_gettime(clock_id: i32, ts: *Timespec) -> i32
```

- `Timespec` is `{ tv_sec: i64, tv_nsec: i64 }`.
- `clock_gettime`: CLOCK_REALTIME (0) is the wall clock: the CMOS RTC's Unix
  time at boot plus the monotonic elapsed time (AGAST #5172), or EINVAL
  until a RTC read or the kernel's `set_realtime` has set it. CLOCK_MONOTONIC
  (1), CLOCK_MONOTONIC_RAW (4), CLOCK_MONOTONIC_COARSE (6) and CLOCK_BOOTTIME
  (7) are the TSC since it started counting, in nanoseconds.
  CLOCK_PROCESS_CPUTIME_ID (2) and CLOCK_THREAD_CPUTIME_ID (3) are the
  caller's time on a CPU, `/sys/proc/<pid>/cpu_ns`: a wait adds nothing, nor
  does time the hypervisor kept the vCPU off a real CPU (KVM's steal time),
  and a process is one thread. Every other clock is EINVAL.
- `nanosleep` sleeps until at least `req` has passed; nothing cuts it short,
  so `rem` is never written. A process marked to exit (SYS_KILL) stops
  sleeping and exits.
- **Returns**: 0, or EINVAL (a clock Harland has not got; a negative or
  non-normalised `req`), EFAULT

#### SYS_CLOCK_SETTIME (95)

```ritz
# clock_settime(clock_id: i32, ts: *Timespec) -> i32
fn sys_clock_settime(clock_id: i32, ts: *Timespec) -> i32
```

- Rebases CLOCK_REALTIME to `ts`, still advancing with the monotonic clock:
  the wall-clock service (`/bin/netd`) calls it with an SNTP result (AGAST
  #5288). Only CLOCK_REALTIME (0) may be set.
- Requires `CAP_TYPE_CLOCK` with `CAP_RIGHT_WRITE`. The kernel grants it to
  netd at spawn. The sessions of accounts granted `clock` hold it too
  ("Seeding and inheritance" below).
- `tv_nsec` must be 0..999,999,999 and `tv_sec` must be non-negative and
  representable in Unix nanoseconds.
- **Returns**: 0, or EINVAL (another clock, or a time not normalised or
  representable), EPERM (no clock capability), EFAULT

#### SYS_RENAME (82)

```ritz
# Move a file (AGAST #4959): Linux's number, the paths as bytes and lengths
fn sys_rename(from: *u8, from_len: u64, to: *u8, to_len: u64) -> i32
```

- The file at `from` is at `to` instead, replacing a file there, in one
  step: a reader of `to` sees the old file or the moved one. Its bytes,
  mode and modified time move with it. Files only, and within one tree:
  both under /var (the persistent subtree; the save is owed, as for a
  close) or both outside it. Needs CAP_RIGHT_DELETE and CAP_RIGHT_CREATE
  in the namespace. `from` == `to` is 0 and changes nothing. ritz1 writes
  its caches this way (`<path>.tmp.<pid>`, then a rename over `<path>`).
- **Returns**: 0, or ENOENT (`from`, or `to`'s directory, is missing),
  EISDIR (either is a directory), EXDEV (between /var and the rest),
  EPERM, EINVAL, EFAULT, ENAMETOOLONG

#### SYS_GETPID (23)

```ritz
# Get current process ID
fn sys_getpid() -> i32
```

- **Returns**: Current process ID

#### SYS_TTY_GETATTR (18), SYS_TTY_SETATTR (19)

```ritz
# The serial console's terminal flags (AGAST #4254)
fn sys_tty_getattr(fd: i32, attrs: *TtyAttrs) -> i32
fn sys_tty_setattr(fd: i32, attrs: *TtyAttrs) -> i32
```

- **attrs**: `{ flags: u32, overruns: u32 }`: flags TTY_ECHO (1) echoes input, TTY_ICANON (2)
  edits a line in the kernel (DEL/BS rub out, CR reads as NL, Ctrl-D ends
  input) and `read(0)` returns one line, TTY_ISIG (4) makes Ctrl-C kill the
  foreground process (exit status 130; init is never killed). All three are
  set at boot. `read(0)` blocks until there is input. `overruns: u32`
  (getattr only; #4831): input bytes dropped since boot because the
  console's 16 KiB input queue was full. It only grows; a reader compares
  it with its last look (ritzlib.termsession's `KeyReader.take_overruns()`).
- **fd**: any pty end (master or slave) names that pair's discipline; 0, 1
  or 2 when it is not an open file or pipe end names the console's. Each
  pty's flags are its own; `tty_setattr` on a slave is how rzsh's line editor
  enters raw mode.
- **Returns**: 0, ENOTTY for any other fd, EFAULT for a bad `attrs`

#### SYS_TTY_HOLD (0x608)

```ritz
# Read the console alone and unechoed, or stop
fn sys_tty_hold(fd: i32, on: i32) -> i32
```

- **on**: non-zero gives the calling process the console; 0 gives it back.
  While it is held only the holder's reads return input. Every other reader
  waits, one already blocked in `read(0)` included, and the holder reads raw
  bytes: no echo, no line editing, no Ctrl-C kill, whatever `tty_setattr`
  says meanwhile. Taking and ending a hold drop the input nobody has read, so
  what was typed before a prompt does not answer it, and what was typed at it
  does not reach the shell. The holder's exit ends the hold.
- **fd**: a console fd
- **Returns**: 0; ENOTTY for any other fd, a pty's too; EPERM without INPUT
  with ASSIGN, or for an end by a process that holds nothing; EBUSY while any
  process holds it. `ritzlib.console_hold` wraps it; authd's elevation prompt
  (`authd/lib/console_elevation.ritz`) is what it is for.

#### SYS_TTY_GETWINSIZE (97), SYS_TTY_SETWINSIZE (98)

```ritz
# A pty's window size (AGAST #5300): rows, columns, pixels
fn sys_tty_getwinsize(fd: i32, ws: *Winsize) -> i32
fn sys_tty_setwinsize(fd: i32, ws: *Winsize) -> i32
```

- **ws**: eight bytes, four u16s: `{ ws_row, ws_col, ws_xpixel, ws_ypixel }`
  (Linux's `struct winsize`). A new pty is 24x80 and the pixels are 0. A
  full-screen program asks its size with `ritzlib.term.get_winsize`; setting
  it is how a terminal emulator (Prism) tells its shell the window changed.
  Harland has no signals yet, so a set does not send SIGWINCH; a polled
  reader sees it through the next `get_winsize` (follow-up when signals
  land). The console reports 24x80 and keeps it.
- **fd**: any pty end, or a console fd
- **Returns**: 0, ENOTTY for any other fd, EFAULT for a bad `ws`

#### SYS_TTY_ATTACH (110)

```ritz
# Attach the calling session to a terminal's input, or detach it (AGAST #5463)
fn sys_tty_attach(fd: i32, on: i32) -> i32
```

- **on**: non-zero attaches the calling process as the console's input
  owner; 0 detaches. Either call flushes the input typed so far: the line
  discipline's queue and the virtio input devices' records (`input_poll` /
  `input_read`, 50 and 51). The console is attached from boot, so input that
  arrives before init reads it is kept for init. While it is detached, the
  bytes its devices send (COM1's IRQ 4, the PS/2 keyboard's IRQ 1, the xHCI
  HID keyboard) are dropped at `tty_console_input`, not queued or echoed,
  and the input syscalls drain the virtio input devices and return nothing.
  `ritzlib.termsession` attaches when a program enters raw mode, which is
  when it takes the terminal for input. Prism does so only after painting
  the login, so input typed during the splash or the UEFI hand-off is
  flushed rather than waiting at the login.
- A pty's slave is attached from creation: its input is the bytes its
  session writes to the master, which are deliberate, so the call changes
  nothing there.
- **fd**: 0, 1 or 2 when it is not an open file, or any pty end
- **Returns**: 0, ENOTTY for any other fd

#### SYS_TTY_SETFG (16)

```ritz
# The console's foreground: whose Ctrl-C it is (tcsetpgrp, AGAST #4276)
fn sys_tty_setfg(fd: i32, mode: u64, pid: u64) -> i32
```

- **mode**: TTY_FG_NONE (0), the boot default: Ctrl-C kills the running
  process. TTY_FG_CHILDREN (1): the caller's descendants, not the caller.
  Spawn blocks, so a shell can't name its command's pid in advance. rzsh sets
  this before it turns ISIG back on, so a Ctrl-C typed before spawn starts
  the command is dropped instead of killing rzsh. TTY_FG_PID (2): `pid` and
  its descendants. A pid that is not running matches nothing.
- A Ctrl-C for a process outside the foreground only drops the line. init is
  never the foreground.
- **fd**: 0, 1 or 2 when it is not an open file
- **Returns**: 0, ENOTTY for any other fd, EINVAL for an unknown mode, for
  TTY_FG_PID with pid 0, or for TTY_FG_CHILDREN before init starts

**A setter's death restores** (AGAST #4958, `tty/restore.ritz`). The kernel
saves the flags each `tty_setattr` replaced, the foreground each
`tty_setfg` replaced and the input attachment each `tty_attach` replaced,
newest writer on top. When a process exits by any
path (exit, a Ctrl-C's kill, a fault, PROC_REAP), each setting it wrote last
goes back to what it replaced: an editor killed in raw mode leaves its shell
a cooked console and the shell's own foreground, and a session that attached
a detached console hands it back unattached, so the next phase drops keys
rather than receiving them. Nested setters unwind
newest first; a setting someone wrote after the dead process stands, and
goes back to before both when that writer dies. A process that wrote back
the value it replaced (restored itself) is not restored again.

---

### IPC Syscalls

#### SYS_CHANNEL_CREATE (100)

```ritz
# Create a new IPC channel pair
fn sys_channel_create() -> ChannelPair

pub struct ChannelPair
    send: CapHandle      # Capability to send on channel
    recv: CapHandle      # Capability to receive on channel
```

- **Returns**: Two capabilities (send and receive endpoints)
- **Errors**: -EPERM without a CAP_CHANNEL capability (AGAST #4479);
  -ENOMEM if out of resources

#### SYS_IPC_SEND (30)

```ritz
# Send a message on a channel
fn sys_ipc_send(
    channel: CapHandle,  # Channel send capability
    msg: *MsgHeader,     # Message to send
    caps: *CapHandle,    # Capabilities to transfer (may be null)
    cap_count: u32       # Number of capabilities
) -> i32
```

- **Blocking**: Blocks if receiver buffer full
- **Returns**: 0 on success, negative on error
- **Errors**:
  - -EINVAL: Invalid capability or message
  - -EPERM: Capability doesn't have send rights
  - -EAGAIN: Would block (if non-blocking)

#### SYS_IPC_RECV (31)

```ritz
# Receive a message from a channel
fn sys_ipc_recv(
    channel: CapHandle,  # Channel receive capability
    msg_buf: *u8,        # Buffer for message
    msg_buf_len: u64,    # Buffer size
    caps: *CapHandle,    # Buffer for received capabilities
    cap_count: *u32      # In: cap buffer size, Out: caps received
) -> i64
```

- **Blocking**: Blocks until message available
- **Returns**: Message size on success, negative on error
- **Errors**:
  - -EINVAL: Invalid capability or buffer
  - -EPERM: Capability doesn't have receive rights
  - -EMSGSIZE: Message too large for buffer

#### SYS_IPC_CALL (32)

```ritz
# Send request and wait for reply (RPC pattern)
fn sys_ipc_call(
    channel: CapHandle,  # Channel capability
    request: *MsgHeader, # Request message
    reply_buf: *u8,      # Buffer for reply
    reply_len: u64       # Reply buffer size
) -> i64
```

- **Returns**: Reply size on success, negative on error
- **Atomic**: Combines send + receive atomically

---

### Jobs

Every process belongs to exactly one job (`USERS.md` part 2,
`kernel/src/proc/job.ritz`). A child is born into its parent's job unless
the spawn names another (SYS_SPAWN_IO's `job`); nothing moves a process to
another job afterwards. Jobs nest, and the root job (id 1) is init's: init
starts with a `CAP_TYPE_JOB` (6) handle on it holding every right, at
index 6, generation 7. No other process holds a JOB capability unless one
is passed to it. The kernel knows no users: which person a job belongs to
is userspace's to record.

A JOB handle's object is the job's id. Its rights:

| Right | Bit | What it allows |
|---|---|---|
| CREATE | 512 | SYS_JOB_CREATE: make a child job |
| SPAWN | 128 | start a process inside the job (SYS_SPAWN_IO's `job`) |
| KILL | 256 | SYS_JOB_KILL: end the job and its child jobs, and wait |
| GRANT | 8 | pass the handle on (seed or grant it), as on every type |
| INSPECT | 8192 | SYS_JOB_LIST: list the job's processes |

`/sys/proc/<pid>/job` is a process's job id. Ids are never reused, so a
handle on an ended job names nothing (ESRCH). The kernel holds at most 256
jobs, groups included, the root among them (`/sys/pool/jobs`).

#### Groups

A group bounds killing, never authority. It is a job that a spawn with
SPAWN_GROUP makes for its child, atomically with it, under the job the
child would have started in. Nobody gets a JOB handle on it, and making
one needs no CREATE, only the SPAWN the spawn already needs. The child
and everything it starts stay in the group, after the child itself has
exited and been collected too.

- **Authority looks through groups.** Every check of what a process may
  do uses the nearest job at or above its own that is not a group, its
  *authority job*: SPAWN (a spawn with `job` 0, or a handle on the
  authority job, starts the child in the caller's group), GRANT
  (CapGrant's check of the target's job), TRACE, the job rights a child
  inherits, SYS_JOB_LIST (a grouped process is listed under its authority
  job), the session SYS_PROCESS_ANCESTRY answers in, and
  `/sys/proc/<pid>/job`. So a grouped process can do exactly what it could
  outside the group. A session still makes no jobs: SPAWN_GROUP gives it no
  CREATE.
- **Only killing and nesting see a group.** SYS_JOB_KILL on a job above
  ends it with everything else, and KILL on a job above reaches its
  processes through SYS_KILL. A group spawned inside a group nests in it,
  and so does a job a grouped process makes with SYS_JOB_CREATE on its own
  authority job: nothing a grouped process starts lands outside its group.
  SYS_GROUP_KILL ends one by its leader's pid, with the jobs and groups
  inside it.
- **Limits look through groups too.** A group has no limits of its own
  (no handle can set one). What its processes hold is charged to it and to
  every job above it, so SYS_JOB_SET_LIMITS on the authority job bounds
  them, and they run on the authority job's CPU share and weight: putting
  children in groups gets a process no more of a CPU than it had.
- **Slots.** A group is freed once no process, zombies included, and no
  job or group is left in it; then its parent group is looked at the same
  way. A job made inside a group holds it until the job is ended.
  A job, by contrast, holds its slot until it is ended. The exit of the
  group's creator neither ends nor frees it, unless the group is tied.
- **A tied group ends with its creator.** One spawned with SPAWN_TIED
  ends when the process that spawned its leader exits, by any path (exit,
  SYS_KILL, a fault, Ctrl-C, the end of its job), as SYS_GROUP_KILL would
  end it, nested groups and jobs included, but with nobody waiting: its
  processes are marked to exit (137) as the creator exits, and once none is
  left alive the kernel frees the group. A home key held for a job inside
  it is wiped as the group ends; the home locks a moment later, when the
  storage pool's thread next runs, since the group ends on an exit path
  that may not wait for the disk. `ritzlib.command`'s
  `Command.own_tree` asks for it, so a tool run for someone else never
  outlives whoever ran it. A group may not take the last
  64 of the 256 slots, so a burst of groups never stops a login or a
  service from getting a job: SPAWN_GROUP is EAGAIN there, while
  SYS_JOB_CREATE still succeeds.

#### SYS_GROUP_KILL (0x212)

```ritz
fn sys_group_kill(leader: u64) -> i64                    # 0
```

- Ends the group process `leader` was spawned into, and every group
  nested in it, as SYS_JOB_KILL ends a job: each process is marked to exit
  (137), no spawn lands in them, and the call returns once none is left.
  Zombies stay for their parents' wait.
- Only the process that spawned `leader` may make it. A group is
  named by the pair, leader and creator, which the kernel records when it
  makes the group. Pids are never reused, so the pair names the group after
  the leader has been collected, for as long as anything is left in it.
- **Returns**: 0, or ESRCH when `leader` leads no group the caller spawned
  (another process's group, a pid that leads none, or a group that has
  ended or emptied and been freed), EAGAIN when the caller is told to exit
  while it waits. `ritzlib.command`'s `Command.own_group`,
  `Child.stop_group` and `end_group(pid)` are the portable API (Linux: a
  process group and killpg).

#### SYS_JOB_CREATE (245), SYS_JOB_KILL (246), SYS_JOB_LIST (247)

```ritz
fn sys_job_create(parent: u64) -> i64                    # a packed JOB handle
fn sys_job_kill(job: u64) -> i64                         # 0
fn sys_job_list(job: u64, pids: *u64, max: i64) -> i64   # the count
```

- SYS_JOB_CREATE makes a job under `parent` (CREATE) and returns a handle
  on it with every right. A caller in a group that names its own authority
  job gets the job inside its group (see Groups). EPERM without CREATE or for a handle that is not
  a JOB, ESRCH for an ended parent, EAGAIN when the kernel's 256 jobs are
  in use, ENOMEM when the caller's table is full.
- SYS_JOB_KILL (KILL) marks the job and every job under it as ending, so no
  spawn or job lands in them, marks each of their processes to exit (137,
  as SYS_KILL does), and returns once none is left. Each process's
  capabilities go with its exit, so whatever its processes were granted
  ends with the job. Zombies stay for their parents' wait. A caller inside
  the job is spared until the rest have exited, then exits itself at its
  return to user. EPERM without KILL or for the root job, ESRCH for a job
  already ended.
- SYS_JOB_LIST (INSPECT) writes the pids of the live processes whose job
  is `job` itself (not its child jobs), at most `max`, and returns how many
  there are. A job SYS_JOB_KILL is ending is listed until its end is done,
  its home keys wiped and the homes they opened locked: ESRCH only then, so
  a holder that takes ESRCH for "ended" never learns it before the home is
  locked. EINVAL for a negative `max`, EFAULT for a buffer the caller
  cannot write.
- `ritzlib.job` is the typed API: `Job.create_child`, `end`, `pids`,
  `narrow`, `job_of(pid)`, `process_ancestry(pid, chain)`, and
  `Command.in_job`.

#### SYS_PROCESS_ANCESTRY (0x20F)

```ritz
fn sys_process_ancestry(pid: u64, chain: *u64, max: i64) -> i64   # the length
```

A process's parents, for an authority that attributes a descendant (a
shell, `sudo`) to the app it was started by (prism docs/ELEVATION.md
section 3.2). The caller's session is its own job and the jobs under it;
the call needs no handle, and answers only about processes in that session.

- The chain is `pid`, its parent, its parent's parent and so on, while each
  is in the session. It ends at the session's root: the last process whose
  parent is outside the session, or has none (init, or a process whose
  parent exited). It writes the first `max` pids and returns the whole
  chain's length.
- ESRCH when no live process has `pid` (a zombie has exited), EPERM when
  it is outside the caller's session, EINVAL for a negative `max`, EFAULT
  for a buffer the caller cannot write.

### Capability Syscalls

#### SYS_CAP_GRANT (40)

```ritz
# Grant a capability to another process
fn sys_cap_grant(
    cap: CapHandle,      # Capability to grant
    target_pid: u32,     # Target process ID
    rights: u32          # Rights to grant (must be subset of owned rights)
) -> CapHandle
```

- **Returns**: New capability handle in target's table
- **Errors**:
  - -EINVAL: Invalid capability
  - -EPERM: Insufficient rights to grant, or no JOB GRANT on the target's job. The network service alone needs no JOB GRANT to give READ on shared memory to a process holding INSPECT on it (`USERS.md`)
  - -ESRCH: Target process not found

#### SYS_CAP_REVOKE (41)

```ritz
# Revoke a previously granted capability
fn sys_cap_revoke(cap: CapHandle) -> i32
```

- **Cascading**: Revokes all capabilities derived from this one
- **Returns**: 0 on success

#### SYS_CAP_DERIVE (42)

```ritz
# Create a derived capability with reduced rights
fn sys_cap_derive(
    cap: CapHandle,      # Original capability
    rights_mask: u32     # Rights to keep (ANDed with original)
) -> CapHandle
```

- **Returns**: New capability with reduced rights
- **Errors**: -EINVAL if rights_mask exceeds original rights

#### SYS_CAP_INFO (43)

```ritz
# Query capability information
fn sys_cap_info(cap: CapHandle, info: *CapInfo) -> i32

pub struct CapInfo
    cap_type: u8         # Type (memory, channel, irq, etc.)
    rights: u32          # Current rights
    object_id: u64       # Object identifier
```

- **Returns**: 0 on success

---

### Memory Syscalls

> **Struck.** This draft once numbered `SYS_SHM_CREATE` 50, `SYS_SHM_MAP` 51,
> `SYS_SHM_UNMAP` 52, `SYS_IRQ_WAIT` 60, `SYS_DMA_ALLOC` 61, `SYS_DMA_FREE` 62,
> `SYS_MMIO_MAP` 63 and `SYS_IRQ_ACK` 64. None of 50–64 is allocated for a
> driver ABI: 50, 51 and 52 are `InputPoll`, `InputRead` and `InputAxis`
> (`syscall/numbers.ritz`), and 60 and 61 stay free for their Linux meanings.
> Do not reintroduce these numbers. Before the flag day the shared-memory
> calls were `ShmCreate` (235) and `ShmMap` (227). The live values are
> `0xA04` and `0xA01`.

#### Shared memory: `CAP_TYPE_SHM`

Shared memory is a `CAP_TYPE_SHM` capability (`cap/types.ritz`): created by
`ShmCreate` (`0xA04`), granted and revoked with `CapGrant` (`0x401`) and
`CapRevoke` (`0x402`), and mapped with `ShmMap` (`0xA01`).

#### SYS_SHM_CREATE (235)

```
shm_create(size) -> shm handle | -errno
```

- Creates a page-aligned anonymous object of `size` bytes and inserts a
  read, write and grant handle for it into the caller's table, packed as
  `index | generation << 32`.
- Inval for an empty request or one over `SHM_MAX_PAGES` pages (the kernel
  maximum, smaller than ritzlib's request bound); Perm without a capability
  table; NoMem when no object slot, frame or capability entry is free.
- The object has no ambient holder. It lives while any table holds a handle
  and is retired, unmapped and its pages freed when the last one gives it
  up. `CapGrant` hands the handle to another process; a spawned process
  inherits none of its parent's shared objects.

---

### Device Syscalls (Ring 1 Drivers Only)

Drivers are the ring-1 tier and run at CPL 3, like every process. Device
authority is a capability, not a privilege level or a privilege bit;
a missing capability is `Errno.Perm`. The arguments and returns are in
[`RING1_DRIVER.md`](RING1_DRIVER.md). The numbers in the table are the
pre-flag-day draft. The live values are `DrvIrqWait` `0x801`,
`DrvMmioMap` `0x802`, `DrvDmaAlloc` `0x803`, `DrvDmaFree` `0x804` and
`ShmMap` `0xA01`, each registered from `syscall/numbers.ritz`.

| Number | Name | Capability | Purpose |
|--------|------|------------|---------|
| 220 | `DrvIrqWait` | `CAP_TYPE_IRQ` | Park on the process wait set, including this device's IRQ object, with a deadline |
| 221 | `DrvMmioMap` | `CAP_TYPE_MMIO` | Map whole pages of a recorded MMIO window, uncached, into this process |
| 222 | `DrvDmaAlloc` | `CAP_TYPE_IRQ` | Allocate zeroed DMA pages in the device's translated domain; reports the IOVA |
| 223 | `DrvDmaFree` | `CAP_TYPE_IRQ` | Return a DMA run once the IOTLB dropped its IOVA; its VA and IOVA are reused by this process and device, or quarantined until reboot if the invalidation did not finish. `Errno.Busy` for a trusted device (no translation): its runs go only after a confirmed reset, at exit or when the IRQ handle goes |
| 227 | `ShmMap` | `CAP_TYPE_SHM` | Map a shared-memory object (frame rings) |
| `0x809` | `DeviceAssign` | `CAP_TYPE_DEVICE` (ASSIGN) | Take the one device in the scope asked for (every device, a class, or one PCI function) that the handle covers, as its owner: from a frozen owner whole (its DMA runs at the same addresses, no reset), else once the old owner is gone and the reset confirmed; grants the IRQ, the MMIO windows and a boot page, whose address it returns, and to a NIC's owner its address page. NoDev, Perm (not covered), Inval (several), Again (the owner is leaving), Io (a reset failed), NoMem, NoSpc ([SUPERVISOR.md](SUPERVISOR.md) §4.3) |
| `0x80A` | `DeviceFreeze` | `CAP_TYPE_DEVICE` (ASSIGN) | The owner stops touching the device in the scope asked for, so the next `DeviceAssign` takes it whole |
| `0x80D` | `DeviceNarrow` | `CAP_TYPE_DEVICE` (DERIVE) | A new DEVICE handle on fewer devices, with no right the first lacks. BadF, Inval (no such scope), Perm (no DERIVE, or a device the first does not cover), NoMem |
| `0x80B` | `QueueGrant` | `CAP_TYPE_IRQ` owner and `CAP_TYPE_MMIO` (caller); `CAP_TYPE_QUEUE` (ASSIGN, target) | The device's owner lends a process one queue pair: up to 8 of its DMA runs of the device, none lent already, mapped in the target at the same VA (`PTE_DEVICE`), and that device's doorbell window (not the MSI-X table or queue registers) in its MMIO window; returns the doorbells' VA. Revoked, the target told to exit, before the owner exits, quiesces, hands the device over or frees a shared run ([NETWORK_FASTPATH.md](NETWORK_FASTPATH.md) §2) |
| `0x80C` | `VfGrant` | `CAP_TYPE_IRQ` owner of an SR-IOV PF (caller); `CAP_TYPE_VF` (ASSIGN, target) | The PF's owner gives a process one of its virtual functions, which has no owner and whose last holder has exited: the VF's IRQ (the target becomes its IRQ owner, so its DMA lands in the VF's own domain and its exit resets the VF) and its BAR0 register window, both in the target's table, its MSI-X entries unmasked; copies out `VfGrantReply` (the two handles, the window's length). Perm, Inval (no such VF), Srch, Exist (the target has a VF), Busy (the VF is taken), Io (a reset of the VF failed), NoMem. The target is told to exit when the owner exits or quiesces the PF; a PF handed over whole takes its grants along ([NETWORK_FASTPATH.md](NETWORK_FASTPATH.md) §2) |

**IRQ acknowledgement is not a syscall.** The kernel owns the IDT and sends
the LAPIC EOI itself; a driver never acknowledges an interrupt.

---

### Dataset Syscalls

An update of the system ([ROOT_POOL.md](ROOT_POOL.md) section 3;
`K/syscall/runtime/dataset.ritz`, wrapped by `ritzlib.dataset`). Each needs a
`CAP_TYPE_DATASET` capability with the right named, checked first: Perm
without it, and nothing changes. NoDev without a root pool, RoFs when its
disk takes no writes. `DatasetClone` takes (name, name_len); the others take
nothing.

| Number | Call | Right | What it does |
|---|---|---|---|
| `0xD01` | `DatasetClone` | WRITE | Stages a clone of the running system dataset under the caller's name for it. Busy (one is staged), Exist, Inval (a name with a `/` or a byte that is not visible ASCII, or a pool without datasets), NameTooLong, NoSpc |
| `0xD02` | `DatasetOpen` | WRITE | The packed handle of a NAMESPACE capability rooted at `/staged`, the clone, which no other capability reaches. It reaches nothing once the clone is confirmed or discarded. NoEnt (none staged), NoMem |
| `0xD03` | `DatasetConfirm` | BOOT | The system directories are the clone's from now on, for every path looked up (what is open stays), and the next boot runs from it, on trial, with the running dataset as its fallback. `/booted` stays the running dataset. NoEnt, Busy (this boot is itself on trial), Io (a write to the clone was lost) |
| `0xD04` | `DatasetRollback` | BOOT | The next boot runs from the fallback, for good. After a confirm in this boot the system directories are the running dataset's again. NoEnt (there is none) |
| `0xD05` | `DatasetDiscard` | WRITE | Removes the clone. NoEnt, Busy (a file of it is open) |
| `0xD06` | `DatasetReady` | BOOT | This boot came up: its trial, if it is one, is over |

A directory of the storage pool sealed, cloned and removed whole
([PERSISTENT_TREE.md](PERSISTENT_TREE.md), "Trees";
`K/syscall/runtime/tree.ritz`, wrapped by `ritzlib.subtree`). These need no
DATASET capability: the caller's NAMESPACE capabilities must allow the right
named at the path, else Perm. Each takes (path, path_len), and `TreeClone`
(origin, origin_len, path, path_len). What a call did is on the disk when it
returns. NoDev where no storage pool holds the path, RoFs when the pool takes
no writes, Acces in a locked home.

| Number | Call | Right | What it does |
|---|---|---|---|
| `0xD07` | `TreeMake` | CREATE | The empty directory is a tree from now on. Exist (it is one), NotEmpty, NotDir, NoEnt, Inval (in a tree, holding one, or `/var`, `/home` or a home itself), NameTooLong |
| `0xD08` | `TreeSeal` | WRITE | Keeps the tree as it is, for clones; it may still change. Exist (sealed before), Inval (no tree) |
| `0xD09` | `TreeClone` | READ of the origin, CREATE | The empty directory is a tree that holds what the origin held when sealed. NoEnt (not sealed), Inval, Xdev (not of one home), NoSpc, and as `TreeMake` |
| `0xD0A` | `TreeRemove` | DELETE | Frees what only the tree holds; its directory stays, empty. Busy (it has a clone, or an open file), Inval (no tree) |

---

### Memory object syscalls

A memory object holds the pages of one file. The process that holds
`CAP_TYPE_PAGER` (ASSIGN) for a name fills the name's objects; any other
maps what a grant page it was given names. The rules are
[STORAGE_SERVICE.md](STORAGE_SERVICE.md) sections 4.2 and 5.4 to 5.8, the
records are `ritzlib.harland.abi`'s, and programs use `ritzlib.filepager`. Each
returns `-errno` on failure; every call but `PagerServe`, `ObjectMap` and `FaultRecover`
is `Perm` from a process that does not serve the name.

| Number | Name | Purpose |
|--------|------|---------|
| `0xE01` | `PagerServe(shm)` | Fill the name's objects, and be told of a fault by DATA on the latch of `shm`. Busy while another process serves it |
| `0xE02` | `PagerFaults(*ObjectFault, count)` | The faults that wait, each told once: how many |
| `0xE03` | `PagerGrants(shm)` | `shm` holds grants of the name's objects: object id and rights, a word each |
| `0xE04` | `ObjectMake(*ObjectSpec, count, *ids)` | Make objects: how many |
| `0xE05` | `ObjectNext(from, *ObjectRecord)` | Walk the name's objects, those an earlier pager made too |
| `0xE06` | `ObjectSupply(id, first, count, vaddr)` | The caller's own pages from `vaddr` become the object's: how many it took. With `SUPPLY_RESERVED`, a store to them needs no pager |
| `0xE07` | `ObjectReserve(id, first, count, on)` | Space for rewriting the pages' records is set aside, or no longer |
| `0xE08` | `ObjectClean(*ObjectRun, count)` | A writeback starts: when it returns, no store reaches the dirty pages without making them dirty again. How many |
| `0xE09` | `ObjectCleanDone(*ObjectRun, count)` | What was read since the Clean is durable |
| `0xE0A` | `ObjectEvict(*ObjectRun, count)` | Drop the clean pages, everywhere: how many |
| `0xE0B` | `ObjectRevoke(id, errno, only_unmapped)` | End the object: every fault on it fails with `errno` |
| `0xE0C` | `ObjectRefuse(id, first, count, errno)` | The faults that wait for these pages fail: how many |
| `0xE0D` | `ObjectDirty(id, after, *DirtyRecord, count)` | The pages newer than the pool, oldest first |
| `0xE0E` | `ObjectMap(shm, entry and flags, offset, length)` | Map what the entry of a grant page names, with no more than it grants: the address. Perm for a caller with any handle that can write the grant page, but the pager. Inval for a flag there is not; NoMem past 4088 mappings |
| `0xE0F` | `FaultRecover(from, to, landing)` | A page refused at an instruction in `from..to` resumes the caller at `landing`, the errno in RAX |

A process that touches a refused page anywhere else ends with status 160 and
a `[fault]` line that names the pool, the dataset, the inode and the page.

### Resolver Syscalls

The exchange between a resolver client and resolvd (`docs/DNS.md`, "The
resolver channel"; slot layout in `driver_abi/src/exchange.ritz`, grant word in
`resolver.ritz`).

#### SYS_RESOLVER_SERVE (237)

```
resolver_serve() -> 0 | -errno
```

- The caller becomes the process SYS_RESOLVER_ATTACH hands exchanges to.
- Requires `CAP_TYPE_RESOLVER` with `CAP_RIGHT_GRANT` (Perm).
- Exist while another live process serves.

#### SYS_RESOLVER_ATTACH (238)

```
resolver_attach(admin: 0 | 1) -> shm handle | -errno
```

- Requires `CAP_TYPE_RESOLVER` with READ (admin: WRITE), else Perm. The
  capability's object id is the profile number (at most 0xFFFF, else Inval).
- Creates a two-page shared object, grants the caller and resolvd a
  read-write handle each, and posts `EVENT_ATTACH` on resolvd's inbox. The
  event's `grant` word carries the profile and the admin bit; only the
  kernel writes it.
- NoDev with no live resolvd, Again while its inbox is full.

#### SYS_RESOLVER_NARROW (239)

```
resolver_narrow(profile: 0..=0xFFFF | 0xFFFFFFFF) -> 0 | -errno
```

- Replaces every `CAP_TYPE_RESOLVER` the caller holds with one READ-only
  capability for `profile`, or removes them all for 0xFFFFFFFF. A child
  spawned afterwards inherits what is left (`/bin/confine`).
- A capability without GRANT was narrowed already: it may keep its profile
  or be dropped, never take another (Perm). The new one has READ alone, so
  its holder cannot serve, attach with admin or narrow to another profile.
- Perm without a resolver capability, Inval for a profile over 0xFFFF,
  NoMem when the table is full.

### WiFi Syscalls

Who may drive the radio, and the exchange between a WiFi client and wifid
(`docs/WIFI.md`; slot layout in `driver_abi/src/exchange.ritz`, grant word in
`wifi.ritz`).

#### SYS_WIFI_SERVE (0x909)

```
wifi_serve() -> 0 | -errno
```

- The caller becomes the process SYS_WIFI_ATTACH hands exchanges to.
- Requires `CAP_TYPE_WIFI` with `CAP_RIGHT_ASSIGN` (Perm).
- Exist while another live process serves.

#### SYS_WIFI_ATTACH (0x90A)

```
wifi_attach() -> shm handle | -errno
```

- Requires `CAP_TYPE_WIFI` with READ, else Perm.
- Creates a two-page shared object, grants the caller and wifid a read-write
  handle each, and posts `EVENT_ATTACH` on wifid's inbox. The event's `grant`
  word says whether the capability also has WRITE; only the kernel writes it.
- NoDev with no live wifid, Again while its inbox is full, Inval for wifid
  itself.

#### SYS_RADIO_CHECK (0x90B)

```
radio_check(target_pid, irq_handle) -> 0 | -errno
```

- 0 when process `target_pid` may hold the radio of the device whose IRQ the
  caller owns. netd asks it before it gives a process the radio.
- Perm when the caller does not own that IRQ, or the target has no
  `CAP_TYPE_WIFI` with `CAP_RIGHT_ASSIGN`. Srch when no such live process.

### Service Names

A registry of named services (`kernel/src/ipc/service.ritz`; ritzlib:
`ritzlib.service`). A name is 1 to 64 printable ASCII bytes with no space,
passed as pointer and length. It has one active server and at most one
standby; both are processes, and a process's exit frees its seat.

Every call needs a SERVICE capability for the name. The boot hands init one
for any name, with every right; `ServiceNarrow` makes one for a single name
from it, with a 32-bit grant word the capability's holder can't change. A
caller without the capability gets Perm whatever the name's state, so a call
tells it nothing about who serves; `/sys/names` tells whoever may read it.

| Call | Number | Arguments | Returns |
|---|---|---|---|
| `ServiceServe` | 0x305 | name, len, 1 to accept the standby's seat | the service's id; bit 32 set for the standby |
| `ServiceHandover` | 0x306 | name, len | 0 |
| `ServiceConnect` | 0x307 | name, len, patience in ms | a CHANNEL handle, SEND and RECV |
| `ServiceHold` | 0x308 | name, len, limit in ms | the service's id |
| `ServiceRelease` | 0x309 | name, len, 1 to let the waiting callers through | 0 |
| `ServiceLimit` | 0x30A | limit in ms, 0 for none | 0 |
| `ServiceFreeze` | 0x30B | name, len | 0 |
| `ServiceThaw` | 0x30C | name, len | 0 |
| `ServiceAdopt` | 0x30D | name, len, an `AdoptedExchange` array, its length | how many of them it filled; bit 32 set when the last owner had died |
| `ServiceActivate` | 0x30E | name, len | 0 |
| `ServiceKeep` | 0x30F | name, len, a `KeptKind`, bytes | a SHM handle |
| `ServiceNarrow` | 0x408 | handle, name, len, rights in the low half and the grant word in the high | a SERVICE handle |
| `ServiceMount` | 0x409 | name, len, prefix, len | 0 |

- **`ServiceServe`** needs SERVE. Exist while another live process has the
  seat: the active one, or with the flag set, the standby's.
- **`ServiceHandover`** needs HANDOVER. The standby becomes the active server
  in one step; channels already made stay with the process that has them.
  NoDev without a live standby, and nothing changes.
- **`ServiceConnect`** needs CONNECT. The kernel makes a channel, gives the
  caller one end and posts `EVENT_ATTACH` with the other, which also has
  GRANT, on the active server's inbox: a server can have another process
  answer. The record's bits above 16 are the service's id and its
  `grant` is the caller's grant word, which no process can write. NoDev when
  nothing serves the name, Again when the server's inbox is full, NoMem
  without a free channel or slot, Inval for the caller's own service. While
  the name is held the caller sleeps, for its patience or the hold's limit,
  whichever is less, then gets NoDev; with a patience of 0 it gets Again.
- **`ServiceHold`** needs HANDOVER. Until `ServiceRelease` every connect to
  the name waits, whether or not a server is seated, at most the limit (1 ms
  to an hour) from that connect. The holder's inbox gets `EVENT_WANTED` at the
  first connect of a hold, and from then on, after the release too,
  `EVENT_SERVED` for each server that takes a seat, its pid in `grant`; both
  carry the service's id above bit 16. A connect or a serve that can't be told
  because that inbox is full gets Again and changes nothing. Holding a name
  again changes the limit, for callers already waiting too. Exist while
  another live process holds it.
- **`ServiceRelease`** needs HANDOVER. With 1 the waiting callers, in the
  order they came, connect to the active server, or get NoDev without one;
  with 0 they all get NoDev. A name nobody holds is left as it is; Exist when
  another process holds it. The holder's exit releases each of its names as 1
  does.
- **`ServiceNarrow`** needs DERIVE on the any-name capability; Perm on any
  other. The rights are the ones asked for that the source holds.
- **`ServiceMount`** needs the caller to be the name's live active server;
  Perm otherwise. From then on a file call on a path at or below the
  prefix is a request on the caller's exchange with it
  (docs/STORAGE_SERVICE.md 5.1), until it exits. Then the prefix stays the
  name's, with nobody to serve it: each call under way gets Restarted, a file
  opened before gets Restarted at its next call and is closed (BadF from then
  on), and a call on a path waits for the name's next server to mount the
  prefix again. The prefix is absolute and
  normal (Inval), at most 128 bytes (NameTooLong), not "/", `/sys`,
  `/boot`, the shipped image, `/booted`, `/dev`, `/run`, `/tmp` or `/staged` (Perm),
  and neither holds nor lies below another's (Exist); four at most (NoSpc).
- **`ServiceLimit`** needs no capability: it bounds the caller's own waits for
  the services that serve mounts. Each request, and each wait for a server,
  then ends TimedOut once the limit passes. At most a day (Inval). A child
  starts with no limit.
- **`ServiceFreeze`, `ServiceThaw`, `ServiceAdopt`, `ServiceActivate`**
  replace a server while its clients wait (docs/STORAGE_SERVICE.md 6.2). Who
  may call each is who has the name, not a right: its live server freezes,
  the one that froze it thaws, its live standby adopts, the one that adopted
  activates; Perm for anyone else. From the freeze until the thaw or the
  activation a connect to the name and a file call on its mount wait, and
  nobody is told.
  - `ServiceFreeze`: the caller has stopped. Its disks are frozen with the
    name and no `DeviceAssign` takes one. Again when the name is frozen or
    not yet active; Inval when the caller owns a device that is no disk.
  - `ServiceAdopt` moves the server's disks with their DMA runs and
    interrupts, the server's end of every exchange on its mount, its `/sys`
    prefixes, the mount, the kept memory and the name, or nothing. Each
    exchange is one `AdoptedExchange` (16 bytes: the handle to map, the
    client's pid). One the last server was never told of is among them, with
    nothing taken from it: its `EVENT_ATTACH` was still in that server's
    inbox. Again while the name is not frozen; Perm also when the
    caller holds no DEVICE capability with ASSIGN on one of the disks; NoSpc
    when the array or the caller's table has no room; NoMem when a disk's
    memory can't be mapped. The caller then asks `DeviceAssign` for each
    disk, which answers with its boot record and resets nothing.
  - A process that dies with the name frozen or adopted leaves it orphaned:
    its disks are reset, the rest is kept, and the callers go on waiting. The
    next adopter gets all but the disks, with bit 32 set, and takes those as
    a new owner. A `ServiceServe` without the standby's flag starts the name
    afresh instead: its exchanges end as at a crash, and the handover record
    goes.
- **`ServiceKeep`** gives the name's server, or its adopter, memory that
  outlives it: made zeroed at the first call, one object a kind, at most
  4 MiB and 16 objects in all. `KeptKind` 0, the record, is for the successor
  and ends at the thaw, the activation, a fresh start, or the death of a
  serving server; 1, the ledger, stays until the reboot. One process has a
  name's memory at a time: an adoption unmaps it from the last. Perm for any
  other caller, Inval for no such kind or a size out of range, NoSpc when it
  was made smaller, NoMem without room.
- `/sys/names` has each name's state and its two processes (docs/SYS.md).
- A `ShmWait` with `WAIT_KEEP_INBOX` (8) neither wakes for nor takes an
  attach, so a server that waits for something else loses no client.

`ResolverServe` and `ResolverAttach` serve and reach the name `resolver`.
Their authority is the RESOLVER capability, and a client gets the resolver's
shared page, not a channel. `ResolverAttach` waits while `resolver` is held. A SERVICE capability with SERVE for `resolver`
also lets a process serve.

---

## Message Format

### Standard Header

All IPC messages begin with:

```ritz
pub struct MsgHeader
    msg_type: u32        # Application-defined message type
    flags: u32           # MSG_NEEDS_REPLY, MSG_URGENT, etc.
    seq: u32             # Sequence number (for replies)
    payload_len: u32     # Bytes following header
```

### Message Flags

```ritz
pub const MSG_NEEDS_REPLY: u32 = 1 << 0
pub const MSG_URGENT: u32 = 1 << 1
pub const MSG_CAPS_FOLLOW: u32 = 1 << 2  # Capabilities attached
```

---

## Error Codes

A failing syscall returns a negative errno in rax, numbered as on Linux. The
kernel's one source for them is `pub enum Errno: i64` in
`kernel/src/syscall/errno.ritz` (each discriminant is the negated number);
this table lists exactly its variants (checked by
`projects/ritz/ritz0/test_harland_errno.py`).

| Code | Name | `Errno` | Description |
|------|------|---------|-------------|
| -1 | EPERM | Perm | Operation not permitted |
| -2 | ENOENT | NoEnt | No such file or directory |
| -3 | ESRCH | Srch | No such process |
| -5 | EIO | Io | I/O error |
| -6 | ENXIO | NxIo | No such device or address (no data or hole past an offset) |
| -7 | E2BIG | TooBig | Argument list too long |
| -8 | ENOEXEC | NoExec | Not a loadable executable |
| -9 | EBADF | BadF | Bad file descriptor or handle |
| -10 | ECHILD | Child | No child to wait for |
| -11 | EAGAIN | Again | Try again (nothing pending) |
| -12 | ENOMEM | NoMem | Out of memory |
| -13 | EACCES | Acces | Access denied |
| -14 | EFAULT | Fault | Bad address |
| -16 | EBUSY | Busy | Busy (another process holds the device; a range a live VM maps) |
| -17 | EEXIST | Exist | Already exists |
| -18 | EXDEV | Xdev | Cross-device link (a rename between /var and the rest) |
| -19 | ENODEV | NoDev | No such device |
| -20 | ENOTDIR | NotDir | Not a directory |
| -21 | EISDIR | IsDir | Is a directory |
| -22 | EINVAL | Inval | Invalid argument |
| -23 | ENFILE | NFile | Too many open files in the system (a pipe, pty or exchange pool is full) |
| -24 | EMFILE | MFile | Too many open files in this process (its fd table is at its cap, 4096) |
| -25 | ENOTTY | NotTy | Not a terminal |
| -27 | EFBIG | FBig | File too large (past the pool's largest file) |
| -28 | ENOSPC | NoSpc | No space left (a full pool; /tmp past its cap) |
| -30 | EROFS | RoFs | Read-only file system (the shipped image: /bin, /lib, /share, /src; the pool after a damaged newest state) |
| -31 | EMLINK | MLink | Too many links to one file |
| -32 | EPIPE | Pipe | Broken pipe (peer closed) |
| -34 | ERANGE | Range | Buffer too small |
| -36 | ENAMETOOLONG | NameTooLong | Name too long |
| -38 | ENOSYS | NoSys | Syscall not implemented |
| -39 | ENOTEMPTY | NotEmpty | Directory not empty |
| -40 | ELOOP | Loop | Too many symbolic links in a path |
| -75 | EOVERFLOW | Overflow | Value too large (a seek past the largest file position) |
| -85 | ERESTART | Restarted | The service that holds the open file restarted: the handle is closed, open the path again |
| -110 | ETIMEDOUT | TimedOut | A mounted service did not answer within the process's ServiceLimit |
| -256 | ENOTNATIVE | NotNative | ELF has no Harland ABI note, or a note of another version |

The ELF loader's failures are not errnos: `loader/image.ritz` returns an
`ElfStatus`, which a failed spawn reports as ENOMEM, ENOEXEC, or ENOTNATIVE.

---

## Capability Types

| Type ID | Name | Description |
|---------|------|-------------|
| 0 | CAP_NONE | Invalid/null capability |
| 1 | CAP_MEMORY | Memory region |
| 2 | CAP_CHANNEL | IPC channel endpoint |
| 3 | CAP_IRQ | Interrupt handling |
| 4 | CAP_IOPORT | x86 I/O port |
| 5 | CAP_MMIO | Memory-mapped I/O |
| 6 | CAP_PROCESS | Process control |
| 7 | CAP_NAMESPACE | Filesystem namespace |
| 8 | CAP_FILE | Open file |
| 9 | CAP_SHM | Shared memory |
| 10 | CAP_SERVICE | Named service; object 0 is the network service, on which INSPECT allows a packet capture (`TRACING.md` §6) |
| 11 | CAP_POWER | ACPI power-off and reboot (AGAST #1888) |
| 12 | CAP_DISPLAY | Framebuffer mapping (AGAST #1888) |
| 13 | CAP_CLOCK | Set the wall clock |
| 14 | CAP_RESOLVER | Ask resolvd (READ), its admin right (WRITE), serve as resolvd (GRANT); object id = profile |
| 17 | CAP_VM | A virtual machine (V1). CREATE makes a vCPU, WRITE maps the owner's memory, DELETE ends it. The VmCreate syscall inserts it; it is not seeded into init. Its object id carries the VM's generation, so it dies with the VM |
| 18 | CAP_VCPU | One virtual CPU. EXECUTE runs it, READ reads and sets registers, SEND injects an interrupt. Dies with its VM, as CAP_VM does |
| 19 | CAP_HYPERVISOR | Make a VM (CREATE). Seeded into init with CREATE and GRANT and inherited like RESOLVER; a kernel-spawned process and an exact-caps child not seeded with it have none |
| 29 | CAP_NETWORK | Attach to the network service (CONNECT). Seeded into init with CONNECT, GRANT and DERIVE and inherited like RESOLVER; an exact-caps child not seeded with it has none |

### Capability Gate Policy

The syscall boundary checks a process-wide capability before a reserved
operation runs (`cap/table.ritz`, AGAST #1888 and #4472). A process with no
capability table, or no entry of that type with the required right, is
refused with `-EPERM`; the operation never reaches the subsystem.

| Syscall | Capability | Right |
|---------|------------|-------|
| SYS_ACPI_POWEROFF | CAP_POWER | EXECUTE |
| SYS_REBOOT | CAP_POWER | EXECUTE |
| SYS_FB_MAP | CAP_DISPLAY | WRITE |
| SYS_IPC_SEND | CAP_CHANNEL | SEND |
| SYS_IPC_RECV | CAP_CHANNEL | RECV |
| SYS_IPC_CLOSE | CAP_CHANNEL | SEND or RECV |
| SYS_CHANNEL_CREATE | CAP_CHANNEL | SEND or RECV |
| SYS_OPEN, SYS_OPENAT | CAP_NAMESPACE | READ; WRITE too for O_WRONLY, O_RDWR, O_TRUNC or O_APPEND; CREATE too for O_CREAT |
| SYS_READ (filesystem fd) | CAP_NAMESPACE | READ |
| SYS_WRITE (filesystem fd) | CAP_NAMESPACE | WRITE |
| SYS_STAT | CAP_NAMESPACE | READ |
| SYS_LSEEK, SYS_CLOSE, SYS_FSTAT (filesystem fd) | CAP_NAMESPACE | READ or WRITE |
| SYS_READDIR | CAP_NAMESPACE | LIST |
| SYS_MKDIR | CAP_NAMESPACE | CREATE |
| SYS_SYNC | CAP_NAMESPACE | WRITE |
| NetAttach | CAP_NETWORK | CONNECT |
| VmCreate | CAP_HYPERVISOR | CREATE; the new CAP_VM handle has CREATE, WRITE and DELETE. At most two VMs per process (`-EAGAIN` beyond); a process's exit frees its VMs |
| VcpuCreate | CAP_VM | CREATE |
| VmMap | CAP_VM | WRITE |
| VmDestroy | CAP_VM | DELETE |
| VcpuRun | CAP_VCPU | EXECUTE |
| VcpuStart | CAP_VCPU | EXECUTE |
| VcpuWait | CAP_VM | CREATE |
| VcpuRegs | CAP_VCPU | READ |
| VcpuInject | CAP_VCPU | SEND |
| VcpuIrq | CAP_VCPU, and a CAP_IRQ handle | SEND on the vCPU |
| VmTimer | the running vCPU, and only during its hypercall | (the handler rejects any other caller) |
| VmIpi, VmIdle | a guest's vCPU, served on its own CPU | (a process gets Inval) |

Console fds 0-2 stay ungated: a process denied the filesystem must still be
able to report why.

**Subtrees.** A NAMESPACE capability's object id names its root: 0 is the
whole tree, any other id a directory the kernel keeps (`cap/namespace.ritz`).
A call that takes a path checks the path once it is resolved (absolute,
`..` folded, links followed) and needs one NAMESPACE entry that reaches it
with every right in the table above: open and openat, stat, lstat, statfs,
readlink, readdir, chdir and the spawned program need READ (LIST for
readdir); mkdir, mkdirat, symlink, symlinkat and the new name of link and
rename need CREATE; unlink, unlinkat, rmdir and rename's old name need DELETE; utimensat and
link's existing name need WRITE. A call on an open fd checks only that some
NAMESPACE entry carries the right: the fd was checked when it was opened.

`NsNarrow` (0x406: handle, path, path_len, rights) adds an entry rooted at
`path` (resolved against the cwd) with the rights the source holds of
`rights`. The source must be a NAMESPACE entry with DERIVE (BadF for
another type, Perm without DERIVE) that reaches `path` (Perm otherwise); a
root is at most 128 bytes (NameTooLong) and the kernel keeps 256 distinct
roots (NoMem). A root narrowed from the whole tree is a mount: an entry
rooted above it does not reach into it, so a read-only `/etc` does not reach
`/etc/authd`. Only the whole tree reaches every mount.

**Seeding and inheritance.** Init (pid 1) is seeded with POWER, DISPLAY,
CHANNEL, NAMESPACE, RESOLVER, CLOCK and SERVICE on netd with CAP_RIGHT_ALL,
HYPERVISOR with CREATE, GRANT, INHERIT and DERIVE, NETWORK with CONNECT,
GRANT and DERIVE, and INPUT with READ and
GRANT. A spawned child starts with an empty table: the spawn's `SpawnCaps`
list is seeded first, then the child inherits CHANNEL, NAMESPACE, RESOLVER, HYPERVISOR
and NETWORK with its parent's rights and object id, never widened (`cap_inherit_ambient`),
then one JOB handle on its own job with whichever of SPAWN and GRANT its
parent holds there, and last each GPU, AUDIO, WIFI, SERVICE, POWER, CLOCK and
channel endpoint of its parent's that holds CAP_RIGHT_INHERIT and not
CAP_RIGHT_SEED (`cap_inherit_session`). Such a copy has its parent's source, so revoking what
was granted into the session takes it and its parent's exit does not. An
exact-caps spawn (SPAWN_EXACT_CAPS) inherits none of these.

**A session's GPU.** Init also holds GPU, which it never passes on
implicitly: its entry can be seeded. It seeds a copy holding WRITE, INHERIT
and SEED into the first process of each user session (the console shell,
the v1 Prism session), and authd one it narrows per session; the seed drops
SEED, so everything started in that session inherits the GPU. The copy
authd seeds a split Prism session (`mode=prism-v2`) holds WRITE and GRANT
and not INHERIT: nothing it starts
inherits the GPU, and it grants a WRITE-only copy (`cap_grant`) to each
program that asks for one on its session-control line. svcd, and the
services it starts with exact capabilities, never hold it. The kernel's
Venus allowlist (`gpu_ids_admit`) still guards each command.
AUDIO (`PcmOpen`, `PcmPlay`; docs/HDA.md) follows the same rule: init holds
it with every right and a session's copy, INHERIT without SEED, passes to
everything the session starts.

**What a session's account is granted.** POWER, CLOCK and SERVICE on netd
follow the same rule: what starts a login's session seeds the ones the
account's bundle grants, INHERIT without SEED, and everything started there
inherits them. HYPERVISOR is ambient, so what must not have it is spawned
with exact capabilities, as every session and every Prism app is
(USERS.md, "What an account's sessions may do").

**A session's channel.** A channel endpoint is never inherited unless whoever
granted it asked for CAP_RIGHT_INHERIT, which GRANT on a channel includes. A
child's copy keeps SEND, RECV and INHERIT and loses GRANT. A grant into the
granter's own job drops INHERIT, on every type: a session's processes inherit
only what came from outside it, and none can plant a channel of its own in
another as the session's line. prism-session grants one such endpoint into
each program of a Prism session it connects. The right to make channels
(object 0) is ambient and not one of these.

NAMESPACE and RESOLVER stay ambient until a namespace service exists.
DISPLAY and INPUT are never inherited: only init, and whom it chooses, can
map the frame or read the keyboard. It passes both to the display server by
listing them in the spawn. A handle seeded this way needs
CAP_RIGHT_GRANT on the caller's entry (`cap_seed`), so a child cannot be
given authority its parent may not pass on.

**Granting.** Every other capability is granted explicitly. SYS_CAP_GRANT
needs CAP_RIGHT_GRANT on the target process's job (EPERM without, ESRCH
for no such process), then copies an entry from the caller's table when the
entry carries CAP_RIGHT_GRANT; the recipient's rights are the source rights intersected
with the requested rights. SYS_CAP_DERIVE narrows a held capability, and
SYS_CAP_REVOKE removes one. A child that revokes its inherited CHANNEL or
NAMESPACE capability loses IPC (send, receive, close and channel creation)
or filesystem access from the next syscall (the boot-gate children
`cap_ipc_child` and `cap_fs_child` prove this). `cap_child` is spawned with
no seed and is denied the frame; `cap_display_child`, spawned with the
DISPLAY seed, maps it.

**SYS_DUP.** `sys_dup` (`fs/syscall.ritz`) has no dispatcher entry, so it is
not a user-reachable syscall and needs no boundary gate (AGAST #4479). If it
is wired, its handler must require CAP_NAMESPACE with READ or WRITE, like
SYS_CLOSE and SYS_LSEEK, because duplicating an fd mutates the
namespace-backed fd table.

---

## Stability Guarantees

### Stable

- Syscall numbers for documented calls
- MsgHeader structure layout
- Error code values
- Capability type IDs

### Unstable (May Change)

- Internal kernel structures
- Undocumented syscalls
- Performance characteristics
- Specific scheduling behavior

### Deprecated

When a syscall is deprecated:
1. It continues to work for 2 major versions
2. It returns -ENOSYS after deprecation period
3. Replacement syscall is documented

---

## Versioning

The kernel reports its contract version:

```ritz
# Get kernel contract version
fn sys_version(info: *VersionInfo) -> i32

pub struct VersionInfo
    major: u16           # Major version (breaking changes)
    minor: u16           # Minor version (new features)
    patch: u16           # Patch version (bug fixes)
    flags: u16           # Feature flags
```

Goliath should check version on startup and fail gracefully if incompatible.

---

## Implementation Notes for Harland

### Priority Order

1. **IPC channels** - Core communication mechanism
2. **Capability management** - Security foundation
3. **Shared memory** - Efficient data transfer
4. **Service registration** - Service discovery
5. **IRQ/MMIO** - Driver support

### Testing Strategy

Each syscall should have:
1. Unit tests in kernel
2. Integration tests from userspace
3. Stress tests for concurrency
4. Negative tests for error paths

---

## Native ABI plan

This is ABI version 1, the same contract as
[`POSIX_PERSONALITY.md`](POSIX_PERSONALITY.md) §5.1, which holds the
per-call table. Those values are what a program puts in rax. A
parenthetical number in the sections above is the pre-flag-day draft.
A binary with no `.note.harland` note is not ABI version 1.

- **`ritzlib.harland.abi` owns the native numbers.** PX-D6 is decided:
  the kernel already imports ritzlib, and ritzlib must not import
  harland. The module holds `enum Syscall`, `enum SyscallGroup`,
  `enum FileKind` and `Timespec`, and it imports nothing. `Errno` stays
  in `ritzlib.errno`. `syscall/numbers.ritz` re-exports `Syscall`.
  ritzlib's Harland `const SYS_*` are the same discriminants written as
  integers, because a const initializer cannot name an enum variant.
  The syscall test checks those integers against the enum. Linux's
  numbers stay in `ritzlib/sys.ritz` under `[[target_os = "linux"]]`.
- **The kernel file record is `ritzlib.harland.stat` `Stat`.**
  `ritzlib.sys` does not import it, so Linux's `struct stat` stays
  beside a field-identical Harland struct. The methods shared code
  calls live on that Harland struct.
- **Numbered by subsystem.** A variant's value is `group << 8 | index`,
  with `index` starting at 1, so a value below 256 is not a native
  syscall. Groups: File 1, Process 2, Ipc 3, Cap 4, Time 5, Tty 6,
  Display 7, Driver 8, Net 9, Shm 10, System 11, Vm 12, Dataset 13,
  Object 14, Debug 15. The 97 variants of the A1 inventory and
  the twelve Vm calls are the table in POSIX_PERSONALITY.md §5.1. Vm is
  `0xC01`..`0xC0C`. Dispatch stores `group * 32 + index` in a 512-entry
  table, so those values have slots. A number the table cannot hold, or
  a slot with no handler, is `Errno.NoSys`. ritzlib returns
  `Result<T, Errno>` one layer up.
- **`Stat` is Harland's own.** `FileKind` (`None = 0`, `File = 1`,
  `Dir = 2`, `Console = 3`, `Pipe = 4`, `Pty = 5`), `size: u64`,
  `dataset: u64`, `ino: u64`, and one `modified: Timespec`. No `uid`, no
  `gid`, no `mode` (USERS.md U-D6). `Timespec` is `tv_sec: i64`,
  `tv_nsec: i64`. The kernel keeps one file clock and reports it once.
  `dataset` and `ino` are 0 when the namespace has none (a console, a
  pipe and a pty have none). Linux's `struct stat` lives in ritzlib's
  Linux backend and, later, in lxk.
- **The other boundary records keep their layout.** `Timespec` is in
  the abi module. These stay where they are: `Winsize` (four `u16`),
  `TtyAttrs`, `Statfs` (fifteen `i64`s), `SpawnStdio`, `SpawnCaps`
  (`SPAWN_CAP_MAX` is 32), `SpawnIo`, `PipeFds`, `PtyFds`, `NetInfo`,
  `NetAddr`, `DmaAlloc`, `FbInfo`, `CapInfo`, `MsgHeader`, `Dirent`.
  `Getdents64` keeps Linux's `linux_dirent64` until the
  Readdir/Getdents64 follow-up.
- **`Errno` keeps its discriminants**, the negated Linux numbers in the
  table above (`Perm = -1` through `Loop = -40`), and
  `NotNative = -256` for an ELF with no `.note.harland` note, or a note
  of another version. `-256` is not a Linux errno.
  `ritz0/test_harland_errno.py` checks it with the others.
- **The ELF note** is a `.note.harland` note: `namesz` 8, name
  `Harland\0`, `descsz` 4, `type` 1, descriptor a little-endian `u32`.
  ABI version 1 is this plan together with POSIX_PERSONALITY.md §5.1.
  `VersionInfo` in the versioning section above is the shape of a
  proposed `sys_version`. It is not a live syscall. A binary with no
  note is not version 1. A scripted freestanding link emits the note.
  Spawn refuses an ELF without a version-1 note (`Errno.NotNative`).
  The session's launcher sends that binary to the lx island.
- **Duplicates stay two calls.** Later cards: `Open`/`Openat`,
  `Mkdir`/`Mkdirat`, `Unlink`/`Unlinkat`, `Symlink`/`Symlinkat`,
  `Readdir`/`Getdents64`, and the five spawn calls
  `Spawn`, `SpawnArgs`, `SpawnBg`, `SpawnIo`, `SpawnTraced`.
- **`Smp`, `SmpUser` and `SmpUserLocal`** are kernel self-tests in the
  Debug group, so the dispatcher has one numbering. A user program does
  not call them. **`PanicTest`** (`0xF05`) panics the kernel on a boot
  with the kernel word `panic-on-request` and is `-ENOSYS` on any other:
  `/test/panic_now` calls it (`ritzlib.os.power`'s `kernel_panic_test`)
  for the boot-suite runner's crash suite (`tools/boot_suite.py`).
- **PX-D5 (#6058), PX-D7 (#6060) and PX-D8 (#6061) stay open.** PX-D6
  is decided: `ritzlib.harland.abi`. This plan raises no new question.

## See Also

- Filesystem architecture: not yet written (this link pointed at a file that has never existed)
- [Goliath Design](../../goliath/docs/DESIGN.md)
