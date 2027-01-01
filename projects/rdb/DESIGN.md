# rdb: the Ritz debugger

rdb debugs a Ritz program running on Harland from a host. It is a
GDB-class debugger: breakpoints by function or `file:line`, single steps by
instruction or by source line, registers, memory, and where the program
stopped as a function and a source line. buddhafinger drives the same
session from its `:Rdb` commands.

## The pieces

```
 host                                              guest (Harland under QEMU)
 ┌───────────────────────────┐   COM2 (16550)     ┌───────────────────────────┐
 │ rdb (src/main.ritz)       │  GDB remote serial │ kernel/src/debug/rdb.ritz │
 │  or buddhafinger :Rdb     │◄──── protocol ────►│  Uart (Link), TrapTarget  │
 │ rdb.session               │                    │ rdb_abi.stub (the engine) │
 │  rdb.remote   rdb_abi     │                    │ rdb_abi.packet / command  │
 │  rdb.symbols  rdb.lines   │                    │ the traced program        │
 │  rdb.elf_image            │                    └───────────────────────────┘
 └───────────────────────────┘
```

- **`projects/harland/rdb_abi`**: what both ends compile. `packet.ritz`
  frames packets, `regs.ritz` is the x86-64 register set in GDB's `g`
  order, `command.ritz` parses a request and `stub.ritz` is the stub's
  engine. It uses ritzlib's heap-free core only, so the kernel links it.
  The engine reaches the program through two traits, `Link` (bytes) and
  `Target` (registers and memory), and its tests run it against fakes.
- **`projects/harland/kernel/src/debug/rdb.ritz`**: the kernel's side. A
  polled 16550 on COM2 is the `Link`; the trap frame and the current page
  table are the `Target`.
- **`projects/rdb/lib`**: the host's side, without I/O. `elf_image.ritz`
  reads section headers, `symbols.ritz` the ELF symbol table, `lines.ritz`
  DWARF's `.debug_line`, `remote.ritz` speaks the protocol over a
  `Transport`, `session.ritz` joins them (`break main`, `step`, `where`),
  and `console.ritz` parses a command line and runs it against a session,
  writing the text the user sees.
- **`projects/rdb/src/main.ritz`**: the command line, interactive or from a
  script (`--batch`), over the FIFO transport. It reads the source file for
  `list`.

## Starting a traced program

Harland's `spawn_traced` syscall (99) is `spawn_io` with one difference:
the child is held while the stub writes a temporary breakpoint at its entry
into its page table, and only then started. It stops before its first
instruction and the stub reports the stop on COM2. One program is traced
at a time; a second `spawn_traced` fails with `EAGAIN` until the first ends
or is detached. On a machine with no COM2 it fails with `ENODEV` and starts
nothing. The stub stops the whole machine, so the caller needs `TRACE` on the
root job (`EPERM` without): init and the `mode=shell` console have it, a login
session does not. Start rdb first, or within 5 s: a program whose first stop
gets no request by then is killed, and the kernel logs it. In userspace it is ritzlib's `Command.trace()`, and rzsh's
`trace PROGRAM [ARGS...]` runs a program that way and waits for it.
`make -C projects/indium shell RDB_PIPE=BASE` boots with COM2 on the
FIFOs `BASE.in` and `BASE.out`.

The kernel sets COM2 up once, as the syscall interface comes up, and never
again: rdb may send its first request before the program is
traced, and a FIFO reset would drop it. rdb, for its part, drops whatever
the line held before it connected: firmware and the loader print on COM2,
and their bytes would read as stray `+` and `-`.

## The protocol

GDB's remote serial protocol, the subset a stopped program needs. Packets
are `$payload#cc`, acknowledged `+` or `-`. No run-length encoding, no
no-ack mode, payloads up to 1024 bytes (`PacketSize=400`).

| Request | Meaning | Reply |
|---|---|---|
| `?` | why did it stop | `S05` |
| `g` | all registers, GDB's amd64 order | 24 registers, hex, little-endian |
| `p n` / `P n=v` | one register | its value / `OK` |
| `m addr,len` | read memory | hex bytes, at most 512; `E0e` unmapped |
| `M addr,len:hex` | write memory | `OK`, `E0e` |
| `Z0,addr,1` / `z0,addr,1` | software breakpoint | `OK`, `E02` full, `E0e` |
| `s` | one instruction | (later) a stop reply |
| `c` | continue | (later) a stop reply |
| `D` | detach: run on, untraced | `OK` |
| `k` | kill | none |
| `qSupported` `qOffsets` `qAttached` | on connect | `PacketSize=400;swbreak+`, `Text=..`, `1` |

A stop reply is `S05` (stopped by a breakpoint or a finished step) or
`Wxx` (the program exited with code `xx`, hex). After `W` no program is
traced: the debugger's next request goes unanswered.

Breakpoints are INT3s written only while the program runs: each stop takes
them all out, so the debugger reads the program's own bytes. Continuing from
an address with a breakpoint first steps one instruction with them out.
Writes reach read-only code pages through the kernel's direct map.

`qOffsets` gives the program's load address: the ELF's link-time addresses
plus it are the run-time ones. The session adds it to every address it gets
from the ELF and takes it from every address the program reports.

## The transport

COM2 is a second `-serial` on QEMU's command line. `-serial pipe:BASE`
gives two FIFOs: the guest reads `BASE.in` and writes `BASE.out`.
`rdb --pipe BASE` opens them the other way round. The console and the
kernel log stay on COM1.

## The session

| Command | Does |
|---|---|
| `break LOC` / `b` | `LOC` is a function (`main`), `file:line` or `*0xADDR` |
| `delete LOC` | removes it |
| `continue` / `c` | runs to the next stop or the exit |
| `stepi` / `si` | one instruction |
| `step` / `s` | instructions until the source line changes (into calls) |
| `where` | address, function and `file:line` |
| `regs` | the registers |
| `x ADDR [LEN]` | memory as hex and text, 64 bytes unless `LEN` (at most 4096); `ADDR` a number, a register (`rsp`, `$rsp`), a function or `file:line` |
| `list` | the source lines around the stop |
| `kill`, `detach`, `quit` / `q` | end the session |

A `break` at a function stops at its first instruction, before its
prologue. A stop prints `stopped at 0xPC in FUNC+OFF at FILE:LINE`, an exit
`exited with code N`. A blank line or a `#` comment does nothing, so a
`--batch` file can be commented; a batch stops at the first command that
fails, with exit status 1.

A source line comes from `.debug_line`: the stop's address minus the load
offset is looked up in the line table. ritz1 emits none yet (AGAST #5539),
so a program on a ritz1-built image stops by function and offset, and
`step` by line runs on to the exit; use `stepi`. A function name comes from the
symbol table (`.symtab`, else `.dynsym`), with ritz1's file-hash suffix
taken off.

Both tables are read from the file rdb is given, not from the guest. The
image's `/bin` programs are staged without them, so for one of those the
file is the build's own, `projects/<package>/build/debug/<bin>.elf`; a
`/test` fixture is staged whole. A program linked with `--gc-sections`
keeps the rows of the functions it kept: rld gives a row of a dropped
function the address `0xffffffffffffffff`, and the line reader skips a
sequence that starts there.

## Tests

- `rdb_abi/test`: the codec and the engine against a fake link and target.
- `rdb/test`: the ELF, symbol and line readers against built images, and
  the remote client, session and console against a scripted fake stub.
- `harland/test/test_uptr.ritz`: the user-range check the stub's memory
  access leans on.
- `indium/tools/rdb_smoke.sh`: boots the `make shell` image with COM2 on
  two FIFOs, types `trace /test/hello` and runs a `--batch` rdb session
  over COM2: break at `main`, continue, `stepi`, registers, memory,
  where, and continue to `exited with code 0`.
- `ritz0/tests/test_harland_rdb_line.py`: COM2 is set up at boot and an
  attach leaves the UART alone.
- `harland/tools/shell_session.py`: on a machine with no COM2, `trace` is
  refused and the shell goes on.
- `harland/tools/session_suite.py`, `net-e1000e/silent-debugger`: a COM2 with
  nobody on it: the traced program is killed after the wait, twice, and the
  machine goes on.
- `harland/tier1/src/spawn_traced_test.ritz`, suite `core` on a machine with a
  COM2: a program without the right is refused.
