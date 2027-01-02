# Harland Tracing: Syscalls, Packets and the Tuning Loop

| | |
|---|---|
| Status | Decided (Aaron, 2026-12-16). Stages T1-T6 are AGAST cards under the tracing milestone; "What has landed" says how far they are |
| Date | 2026-12-16 |
| Audience | Harland kernel, netd, dash; whoever tunes Harland from inside it |
| Builds on | SMP_USER.md §2 (a process is owned by the CPU it is on); the `/sys` forwarding counters (#6521); CAP_TYPE_JOB |

## Why

Harland can count, but it cannot watch. #6521 gave `/sys/syscall/<nr>/{count,forwarded}` and per-process forward counts, which is how we learned that 59% of a ritz1 compile's trips to the BSP are `Lstat`. It cannot say *which* paths ritz1 probes, how long each call took, or what netd put on the wire. On Linux that is `strace` and `tcpdump`. Harland needs both, built for its own model: capabilities for authority, shared memory for the data, and nothing on the hot path when no one is looking.

The goal behind the tools is a loop that runs entirely inside Indium:

1. measure (`strace -c`, `tcpdump`, dash);
2. edit the service's source;
3. rebuild it on Harland (`rz build`);
4. swap it in without a reboot (`svc restart netd --binary`, N2 #6210; live swap W5 #6206);
5. measure again.

Steps 2-4 have cards already. This document is step 1. Its output is plain text and JSON, so a person or an agent can read it and choose the next edit.

## Decisions

### 1. One trace ring per traced process, written only by the CPU the process is on

When a process is traced, the kernel writes one fixed-size record per syscall into a ring of shared memory that the tracer maps read-only.

- **One writer.** SMP_USER.md §2 makes a process owned by the CPU it is on: its home, or the BSP during a forwarded call. Only one CPU runs a process's syscall at a time, so a ring has one writer, whichever CPU that is, and its reader takes no lock. The writer takes its trace's own, which only an attach, a detach and a wait contend for: a detach on another CPU must not free the ring under it.
- **Off costs one branch.** `syscall_handler` (`syscall/runtime/entry.ritz`) reads a per-process `trace` byte in the process's table row. A process nobody traces pays nothing else.
- **The record is written once, on the way out,** with both timestamps. `Exit` and a call that kills its caller never return, so they write their record on the way in, flagged `NO_RETURN`.
- **The kernel never reads what the tracer writes.** The ring overwrites. The kernel advances its own `head` and the tracer keeps its own read index. A gap in `seq` is a drop, and the tracer counts it: only the tracer knows what it had read. A tracer that falls behind loses records; it never slows or blocks the traced process.

```
ring header (64 B): magic u32 | version u16 | record_size u16 | slots u32 | ended u32
                    head u64 (next seq the kernel writes) | tsc_hz u64 | pid u64 | flags u64 | pad
record (128 B):     seq u64 | tsc_in u64 | tsc_out u64 | nr u32 | cpu u16 | flags u16
                    args[4] u64 | result i64 | path_len u16
                    path[54]                          (only with TRACE_PATHS; else zero)
flags: FORWARDED | NO_RETURN | BLOCKED (the call slept at least once) | PATH_CUT
```

The default ring holds 512 records (64 KiB plus the header page). `TraceAttach` takes a size of up to 8192 records.

### 2. Authority: a new right on the job, TRACE

`TraceAttach(pid, slots, flags) -> shm handle` requires the caller to hold a `CAP_TYPE_JOB` handle with `CAP_RIGHT_TRACE`, and `pid` must be in that job or one of its child jobs. `INSPECT` is not enough: listing a job's processes is not the same as seeing their arguments.

- `TraceDetach(pid)` stops the trace. So does the tracer closing the handle or exiting: the kernel clears `traced` and frees the ring when its mapping goes away.
- **One tracer per process.** A second attach returns `Busy`.
- **Who gets the right:** the session's root job carries `TRACE` for the user's own processes, and the admin session carries it for svcd's job, which holds netd and the other services. A process cannot trace a process outside every job it holds.
- `strace -- cmd` spawns `cmd` held (`SPAWN_STOPPED`), attaches, then starts it (`SpawnStart`), so no early calls are missed. `cmd` is born in strace's own job, which strace needs `TRACE` on.

### 3. Arguments: registers in v1, paths on request, never buffers

The kernel records the four argument registers as raw numbers. It does not copy the memory they point to. That keeps user-memory reads off the hot path, and file contents, keys and passwords never enter a ring.

The one exception is a path. With `TRACE_PATHS`, the calls that take a path (`Open`, `Stat`, `Lstat`, `Readlink`, `Mkdir`, `Unlink`, `Rename`'s first path, the program of `Spawn` and `SpawnArgs`) copy up to 54 bytes of it through the existing `uptr_check_read` check, keeping the **end** of the path, because the leaf names the probe. `PATH_CUT` marks a cut. That is the data #6526 needs: the list of paths ritz1 `Lstat`s.

Names and argument types come from one table. The `Syscall` enum in `ritzlib/harland/abi.ritz` stays the source of the numbers, and a table beside it, `ritzlib.harland.syscall_table` (name, argument kinds, which argument is a path), is shared by the kernel's `TRACE_PATHS` check and the `strace` decoder, so the two cannot drift. A test fails if a `Syscall` has no row.

### 4. `strace`: strace's jobs, Harland's output

```
strace -p PID                live, one line per call
strace -- CMD ARGS...        run CMD under strace; exit with its status
strace -c ...                summary when done or on Ctrl-C: per syscall the count,
                             total and p50/p99 time, forwarded count, errors
strace --paths ...           TRACE_PATHS; with -c, the top paths per syscall
strace --json ...            one JSON object per call, or one summary object with -c
```

`trace` is another tool: rzsh's builtin that starts a program under the
debugger, rdb (`projects/rdb/DESIGN.md`).

A live line reads like strace's, plus where the call ran:

```
 12.003118 cpu2>bsp Lstat("…/ritzlib/toml/mod.ritz", 0x7f..) = ENOENT  41us
```

`-c --json` is what an agent reads. It is stable and documented in the tool's `--help`.

### 5. dash: a syscalls column, and a live view of one process

- **The column.** The kernel keeps a per-process total next to #6521's per-process `forwards` (`/sys/proc/<pid>/syscalls`). dash shows calls per second and the forwarded share for each process, so a hot process stands out without a trace.
- **The view.** Select a process and press `t`. dash attaches a trace ring, if its job handle carries `TRACE`, and shows `strace -c`'s table updating live, until you leave the view. With no `TRACE` right, the view says so and shows the counters only.

There are no per-process, per-syscall counters in the kernel: `MAX_PROCS` × every syscall number is memory nobody reads most of the time. The ring gives that breakdown on demand.

### 6. Packet capture: netd copies frames into a capture ring

Every frame crosses netd: the NIC's driver is a library inside it (RING2_NET.md, D9). So capture lives in netd, not the kernel.

- **The hooks:** where netd's run loop hands a received frame to netstack, and where it hands a frame to the NIC's `Queue` to send. When no capture is running, each hook is one load and one branch.
- **The ring:** shared memory netd writes and the capturer maps read-only, with the same overwrite-and-count-drops rule as §1. Each record is a pcap packet header (seconds, microseconds, captured length, wire length) and the first `snaplen` bytes (default 128, up to 1514). A full ring drops; netd never waits.
- **The filter** is a fixed struct netd evaluates before copying: direction, ethertype, IP protocol, one host, one port. No BPF in v1. It covers `host`, `port`, `tcp`/`udp`/`icmp` and `and`, which is most of what tcpdump is used for.
- **Authority:** `CaptureStart` is a message on netd's control exchange. netd accepts it only from a client that held `CAP_RIGHT_INSPECT` on the network service when it attached. Every session of an account granted `capture`, which `--admin` includes, may capture, on the console, over ssh and in Prism's terminal (decided, #7076). No other account's session gets it, because a capture shows other processes' plaintext.

### 7. `tcpdump`: standard pcap out

```
tcpdump [-n] [-s SNAPLEN] [-c COUNT] [-w FILE.pcap] [EXPR]
EXPR: host A | port N | tcp | udp | icmp | arp, joined by `and`
```

- **Without `-w`,** it prints one line per frame. The decoding reuses netstack's own parsers (`ethernet`, `ipv4`, `ipv6`, `tcp/segment`, `udp`, `icmp`), so there is no second set of parsers to drift.
- **With `-w`,** it writes a classic pcap file (`LINKTYPE_ETHERNET`, microsecond timestamps). Wireshark or `tcpdump -r` on the host reads it once it has been copied off the guest.

## What this is not

- Not a debugger. Breakpoints and register writes are rdb's job.
- Not a profiler. Sampling the CPU is a separate design. The `tsc_in`/`tsc_out` pairs give syscall time, not user time.
- Not tracing of the kernel's own internals. `klog` and the `/sys` counters cover those.
- Not BPF. The filter in §6 is a struct on purpose. Grow it only when a real capture needs more.

## Stages

Each stage is one card, lands with its boot test, and is green on its own.

| Stage | What lands | Boot test |
|---|---|---|
| T1 | `CAP_RIGHT_TRACE`; `TraceAttach`/`TraceDetach`; the ring and the `traced` byte in `syscall_handler`; `SPAWN_STOPPED` spawn; the syscall table in `ritzlib.harland` | A child traced from its first instruction makes N `Getpid` and M `Open` calls, and the ring holds exactly those N+M records in order, with forwarded ones flagged. Attaching without `TRACE` returns `Perm`, a second attach returns `Busy`, and an untraced process's syscall count matches with tracing compiled in |
| T2 | `strace` with `-p`, `--`, `-c`, `--paths`, `--json`; host unit tests for the decoder and the summary | `strace -c --paths -- ritz1 /share/ritzlib/toml.ritz …` shows `Lstat` at the top and lists the paths it probes |
| T3 | `/sys/proc/<pid>/syscalls`; dash's syscalls column and its `t` view | dash's console screen test shows the column, and the view opens on a traced process |
| T4 | netd's capture hooks, ring, filter, and `CaptureStart`/`CaptureStop` | One `ping` gives exactly one echo request and one echo reply under an `icmp` filter. Capture off costs no measurable rperf throughput |
| T5 | `tcpdump` with the one-line printer and `-w` | A capture written on the guest is copied to the host and read by a host-side pcap check (Python's `struct`; `tcpdump -r` where the runner has it) |
| T6 | The tuning loop, once: trace ritz1's `Lstat` paths, give them to #6526, and record before-and-after numbers | None; the before-and-after numbers go in this document |

T1 comes first. T2 and T3 need T1. T4 and T5 need nothing from T1-T3 and can run beside them.

## What has landed

T1 has landed: the syscall trace is §1's ring, with §2's authority and §3's
paths. `strace` (§4, T2) has `-p` and `--`; `-c`, `--paths` and `--json` have
not landed. dash's column (§5, T3) has landed. So have netd's
capture ring (§6, T4) and `tcpdump` (§7, T5).

The ring, both its ends, is `ritzlib.harland.trace_ring`, and the event's 128
bytes `ritzlib.harland.trace_event`. A trace's life and strace's lines are in
`trace_abi/`, the pcap bytes in `pcap/`. The kernel
(`kernel/src/trace/log.ritz`) and `strace` use those units, and
`ritzlib.trace`'s `Tracer` is the three calls below for any program. dash does
not trace: it reads two counters per process from `/sys/proc/table`.

### Syscall trace

| Call | Does |
|---|---|
| `TraceAttach(pid, events, flags)` 0xB18 | records `pid`'s syscalls from its next one on into a new ring of `events` (1 to 8192; `Tracer.attach` asks for 512). Returns a handle to the ring, a shared object, with `READ` and nothing else: the tracer maps it with `ShmMap`, can't write to it and can't pass it on. `flags` is 0 or `TRACE_PATHS` 1 |
| `TraceWait(pid, seen)` 0xB13 | sleeps until event number `seen` is in the ring or the process has exited, then returns 0 |
| `TraceDetach(pid)` 0xB19 | stops the trace and takes back the ring, its mapping and its handle |

Reading takes no system call: a tracer calls `TraceWait` only when it has read
everything.

**Off costs one load and a branch.** A byte in the process's table row names
its trace. `syscall_handler` and the VM
hypercall read it on the way in; 0 is untraced, and nothing else of the
trace runs: no lock, no clock, no write. The ring exists only while a tracer
holds it. A process that goes to sleep in the kernel adds one to a count in
its row, traced or not; that is what `BLOCKED` is told by.

**Attach** needs a JOB handle with `CAP_RIGHT_TRACE` (`JOB_RIGHT_TRACE` in
ritzlib) on the job the process is in, or on a job above it. Any other pid,
one that does not exist included, is `Perm`. The right is checked there and
only there: the trace is then the tracer's until it detaches. A process has
one tracer, and a second attach is `Busy`; a process cannot trace itself
(`Inval`); one that has exited is `Srch`.

**The trace ends** when its tracer detaches, gives up the ring's handle or
exits, however it exits, and the ring is freed. When the traced process exits first, its last events stay
until the tracer has read them and let go, whether or not its parent has
collected it.

**The ring overwrites.** A full ring gives up its oldest event for the new
one, read or not, so a tracer that falls behind loses the past. Each event
carries `seq`, its place in the trace from 0: a gap is a loss, and the
tracer's `dropped` counts it. The traced process never waits for the tracer,
and an event wakes the tracer only when it is asleep in `TraceWait`.

**The ring** is a page that begins with the header, then the events. Its
writer fills a slot as a seqlock: `seq` all ones while it writes, then the
event's number, then `head`. A reader copies event `n` when `n < head`, and has
it if the slot's `seq` is still `n` after the copy; otherwise it is lost.

| Offset | Header field | |
|---:|---|---|
| 0 | `magic` u32 | `TRNG` |
| 4 | `version` u16 | 1 |
| 6 | `record_size` u16 | 128 |
| 8 | `slots` u32 | events the ring holds |
| 12 | `ended` u32 | 1 once the process has exited, after its last event |
| 16 | `head` u64 | events written so far |
| 24 | `tsc_hz` u64 | the TSC's rate |
| 32 | `pid` u64 | the process traced |
| 40 | `flags` u64 | `TraceAttach`'s |

An event, 128 bytes, 32 to a page:

| Offset | Field | |
|---:|---|---|
| 0 | `seq` u64 | place in the trace |
| 8 | `tsc_in` u64 | the TSC as the call entered the kernel |
| 16 | `tsc_out` u64 | and as it left |
| 24 | `nr` u32 | the native syscall number |
| 28 | `cpu` u16 | the CPU the process made it on |
| 30 | `flags` u16 | `FORWARDED` 1: some of the call ran on the BSP, by the call's own forward or its handler's. `NO_RETURN` 2: recorded on the way in. `BLOCKED` 4: the process slept in the call at least once. `PATH_CUT` 8: `path` is the end of a longer one |
| 32 | `args` 4 x u64 | the argument registers, as numbers |
| 64 | `result` i64 | what the caller got; negative is the failure |
| 72 | `path_len` u16 | bytes of `path` used |
| 74 | `path` 54 bytes | with `TRACE_PATHS`, the end of the path the call was given |

**Paths.** Under `TRACE_PATHS` a call whose row in
`ritzlib.harland.syscall_table` has a `Path` argument carries its first one as
the caller wrote it, not resolved. It is read before the call runs, from the
checked user range and nowhere else. A path of over 54 bytes keeps its end. A
path that cannot be read, or is over 4096 bytes, or lies in a page of a mapped
file that is not in memory yet, is not in the event: `path_len` is 0.
No other memory an argument points to is ever read.

A call is recorded as it returns, so events are in the order calls end.
`Exit` never returns: it is recorded on its way in, `NO_RETURN`, with no
result. A call under way when the tracer attaches is not in the trace.

**From the first instruction.** A child spawned with `SPAWN_STOPPED`
(`Command.spawn_held`) is made and loaded and runs nothing until its parent
calls `SpawnStart` (`HeldChild.start`): a trace attached in between has every
call it makes. Only its parent may start it, and it is never left behind: a
kill, the end of its job or its parent's exit ends it before it runs
([`KERNEL_CONTRACT.md`](KERNEL_CONTRACT.md), "SYS_SPAWN_START").

Who holds it:

| Holder | On | So it may trace |
|---|---|---|
| a login's session (authd), console or Prism, and what it starts | the session's job | the user's own processes |
| the console shell of `mode=shell`, and what it starts | the root job, the job it runs in | every process |
| svcd | the `system` job | its services |
| init, and whoever makes a job | that job | that job's processes |

A child inherits `TRACE` only from a session's copy, one holding `INHERIT`
and not `SEED` (`cap_inherit_job`), and only on the job it is born into.
init's own handle holds `SEED`, so the programs init starts do not
get it. An exact-caps child holds its seeds alone: svcd gives
a service that spawns `SPAWN`, `GRANT` and `DERIVE` on its job, and sshd
gives a remote shell `SPAWN` and `GRANT`, so neither can trace. Every
program of a Prism session inherits the session's `TRACE` today; an app
confined to its own capabilities is to be started without it.

`/bin/strace -p PID` attaches and prints a line per call as they come, until
PID exits (status 0) or Ctrl-C (130). It sleeps in `TraceWait` between them.

`/bin/strace -- CMD ARGS...` runs CMD, found on `PATH` as the shell finds it,
and prints every call from its first to its `Exit`. CMD has strace's own
stdin, stdout, stderr and environment; the trace goes to stderr. The status
is CMD's; 127 when there is no CMD, 126 when it could not be started, and 1,
with CMD not run, when it may not be traced.

```text
52.487611 cpu2>bsp Open(0x7fff0010, 11, 0x0, 0x0) = ENOENT 41.7us
52.487765 cpu2 Getpid() = 7 0.3us
lost 3
52.491020 cpu2>bsp Exit(0) = ?
```

A line is when the call began, in seconds of the TSC; the CPU it was made on,
with `>bsp` when it was forwarded; its name, its arguments, its result and how
long it took. The name and the arguments' kinds are its row's in
`ritzlib.harland.syscall_table`: numbers print in decimal, addresses and
flags in hex, and a number with no row prints in hex (`0x1ff`) with all four
registers. A failure prints its `Errno`'s name, or the negative number when
`Errno` has none for it. `lost N` stands where N events were overwritten.
`trace_abi.report` is where that text comes from.

`/sys/proc/<pid>/syscalls` is the total, not the ring: the process
table's own count of the process's syscalls, traced or not. Reading it is the
same `/sys` read as the other per-process files: any process may read it
for any pid, as it may `cpu_ns` or `forwards`. It is a count only; which
calls were made, and their results, take `TRACE` on its job. The forwarding counters
(`/sys/cpu/<n>/forwards`, `/sys/proc/<pid>/forwards`,
`/sys/syscall/<nr>/count`, `/sys/syscall/<nr>/forwarded`) are unchanged.

### Syscall rates

`/bin/sysrate [--after DELAY] [--out FILE] SECONDS [BUDGET [NAME=N ...]]`
reads every process's `/sys/proc/<pid>/syscalls` and every
`/sys/syscall/<nr>/count` at the start and the end of a window SECONDS
long, opening DELAY seconds after it starts, and prints each process that
made calls, busiest first, as `<pid> <name> <rate>/s`, then under
`SYSCALLS` the busiest syscalls as `<syscall> <rate>/s`, named as strace
names them:

```text
SYSRATE 5012 ms
8 dash 38.3/s
5 prism_session 19.1/s
SYSCALLS
Read 83.1/s
Open 40.9/s
```

The syscall section includes sysrate's own reads of
`/sys/syscall`, which land inside the window; the process section leaves
sysrate out. With BUDGET it holds every process to BUDGET calls a second,
or N for those named NAME, and ends `SYSRATE OK` or `SYSRATE OVER` with
the processes over (exit 1). The report goes to FILE, or to stdout. Prism's
`idle` boot stage runs it over an idle desktop.

### Forwarded calls

`/bin/fwdrate [--after DELAY] [--out FILE] SECONDS [TOP]` reads every
`/sys/syscall/<nr>/{count,forwarded}` and every CPU's
`/sys/cpu/<n>/{busy_ns,idle_ns,steal_ns,forwards,stretches,over_budget,forward_kinds,time}` at the start and the end
of a window SECONDS long, opening DELAY seconds after it starts, and prints
where the window's system calls went ([SMP_SCALE.md](SMP_SCALE.md)
section 1):

```text
FWDRATE 30004 ms
calls 412833 forwarded 139020 per_mille 336 cpu0_share 58.1%
CPUS
0 busy 90.2% forwards 0 steal_ns 0 stretches 120411 over_budget 37 top from_ns=6400000 site=syscall:2 100000:30 200000:6 6400000:1
1 busy 30.7% forwards 33017 steal_ns 0 stretches 98002 over_budget 4 top from_ns=800000 site=vector:14 100000:3 800000:1
OVER_BUDGET
0 syscall:2 12 longest_ns 7340112
0 forward:0 25 longest_ns 391204
1 vector:14 4 longest_ns 902377
KINDS
read pool_file 30210 84.0%
open counted 41190 forwarded 41200 difference 10
TIME
0 user 6.1% syscall 2.0% forward 71.3% vector 0.8% kernel 1.2% irq 6.5% idle_irq 0.4% unaccounted 2.3%
1 user 22.0% syscall 3.1% forward 2.4% vector 1.1% kernel 0.6% irq 1.0% idle_irq 0.2% unaccounted 0.5%
FORWARD_TIME total_ns 21390000000 busy_share 79.0%
Open 12100000000 56.5% per_forward_ns 293689
FORWARDED
open 41200 of 41200
```

The second line is the window's calls, those forwarded to the BSP, the
forwards per thousand calls and CPU 0's share of all the CPUs' busy time.
Under `CPUS`, each CPU's busy share of the window, the forwards made on
it, the ns of steal the hypervisor took from it, and its non-preemptible
stretches in the window from `/sys/cpu/<n>/stretches`: how many there
were, how many reached the 100 us budget, the lower edge and site of the
highest duration bucket that counted one (the window's longest stretch is
at least that edge and under twice it), and `<from_ns>:<count>` for each
bucket at or over the budget that counted one. A stretch's length leaves
out the steal inside it, where the hypervisor counts steal.
Under `OVER_BUDGET`, from `/sys/cpu/<n>/over_budget`, the sites that held
each CPU past the budget in the window, how often, and the longest since
boot. A stretch whose interrupt handlers took more than half of it is under
the longest handler's `vector:<n>`, not the call it landed in. The
since-boot longest of a CPU (`/sys/cpu/<n>/stretch`) is not in the report.
Both files are read from one moment, again while a stretch over budget ends
between them, so a CPU's sites add up to its `over_budget`; if they don't,
either a row was lost or the CPU never settled in 16 tries.
Under `KINDS`, the forwarded Reads, Writes and Closes by fd kind and the
forwarded Opens by branch, each with its share of its call, then the
opens counted by branch against the Open and Openat forward counters.
Under `TIME`, each CPU's time from `/sys/cpu/<n>/time` as shares of the
window: user mode, its own processes' system calls, forwarded ones,
exceptions and interrupts from user mode, kernel work with no user cause,
interrupt handlers, handlers on the idle context (part of idle), and the
busy time none of them holds (spans still open at a read count when they
end). `FORWARD_TIME` is CPU 0's time serving forwarded calls and its share
of CPU 0's busy time, then the TOP calls by that time, each with its
share and its mean per forward. The example's figures are illustrative.
Under
`FORWARDED`, the TOP (default 16) syscalls that forwarded most, named as
strace names them. A forward is one move of the caller to the BSP, however
many mailbox messages the move took; one `Poll` can forward more than once.
fwdrate's own reads of `/sys`, which forward, land partly inside the
window. Reading `/sys` needs `CAP_TYPE_NAMESPACE` with `READ`.

### Dash syscalls column

dash draws one more column, `CALLS/s`, after `NET` and before `COMMAND`: the
process's syscalls per second since the last refresh, and the share of them
forwarded to the BSP. `38/12%` is 38 calls a second, 12% of them forwarded.
Both come from the `syscalls` and `forwards` columns of two reads of
`/sys/proc/table`, the one file dash reads per refresh for every process;
dash does not read the ring or need `TRACE`.

The rate takes at most three characters, rounded down: `999`, `99K`, `.9M`,
`99M`. The cell is `-` on a process's first frame and when its count went
back. The share is `-` (`0/-`) when the interval had no call, and stops at
`100%`: a call's forwards are counted apart from the call, and one `Poll`
can forward more than once.

`PID`, `USER`, `STATE`, `CPU`, `MEM`, `I/O`, `NET` and `COMMAND` stay, in
that order. A narrow table drops `CALLS/s` first.

### Packet capture

`pcap.channel` copies frames into a bounded channel with the time the
caller saw each one. The copy does not change the caller's frame. The
channel holds `CAPTURE_SLOTS` (8) frames of at most `CAPTURE_SNAPLEN`
(256) bytes. A longer frame keeps its first 256 bytes; `orig_len` stays
the full length. A full channel drops the new copy and counts it.
`drain_pcap` writes every stored frame as a savefile, reports the drops,
and empties the channel; a savefile that does not fit is refused and the
channel keeps its frames.

`pcap-write PATH` writes two fixed frames through the channel and its
drain. netd does not use this channel: it writes the shared ring below.

#### The capture in netd

`net_capture_start` (`libnet/src/client.ritz`) sends `APP_CAPTURE_START`
with a `CaptureStart` (`net_abi/src/capture.ritz`): the snaplen (128 by
default, 1514 at most), the number of slots (1024 by default, 2 to 4096, a
power of two) and the `CaptureFilter`. netd makes the ring, grants the
caller a READ handle to it and answers `EV_CAPTURE` with the handle and the
size; `CaptureReader` (`libnet/src/capture_ring.ritz`) reads it.
`net_capture_stop` ends the capture, and so does closing the exchange.

- **Hooks:** a received frame before netstack parses it, on netd's own
  receive queues and on the frame seat, and a frame as it is handed to the
  NIC's `Queue`. With no capture each is one load and one branch
  (`NetSvc.capture.on`).
- **What is not seen:** traffic of a process that owns a queue pair or a
  virtual function, which never enters netd, and frames between containers
  on lx0. A sent frame is recorded as the NIC gets it: a checksum the NIC
  fills in is not filled in yet, and a segment the NIC splits is one
  record, whose wire length can exceed 1514.
- **Overwrite:** each slot carries its own sequence. netd never waits: it
  overwrites the oldest record, and the reader counts what it missed. The
  reader polls; netd does not wake it.
- **Time:** wall-clock seconds and microseconds, from the monotonic clock
  and the offset between the two at the start. A clock set during a capture
  does not move its timestamps.
- **One capture at a time.** A second start is `Busy`. A live swap of netd
  ends the capture; the capturer starts another.
- **Authority:** the right is `CAP_RIGHT_INSPECT` on the network service (a
  `CAP_SERVICE` entry, object 0). The kernel reports it to netd with the
  attach (`EVENT_INSPECT`), and with each exchange a live swap hands over,
  so gaining the right later takes a new exchange. Without it a start is
  `Perm`. init holds the right and lends it to what starts login sessions,
  authd and sshd, which give it to every session of an account granted
  `capture`; every admin account made with `--admin` is
  ([`USERS.md`](USERS.md), "What an account's sessions may do"). On the
  console and over ssh every program the session starts inherits it, unless
  it is spawned exact-caps; in Prism, the terminal and what is typed in it.
  A service asks for it in its manifest (`kind = "network"`,
  `rights = ["inspect"]`).
- **The grant:** netd holds no JOB right on the capturer's job. The kernel
  lets the network service grant shared memory, READ and nothing else, to a
  process that holds the INSPECT right ([`USERS.md`](USERS.md)).

`tools/test_netd_capture_boot.sh` is the gate: under an `icmp` filter one
ping is one echo request and one echo reply, and a process without the
right is refused. `projects/indium/tools/test_shell_lx_boot.sh` captures in
an administrator's console, ssh and Prism sessions, and is refused in those
of an account with no grants.

The savefile is classic libpcap, not pcapng:

| Offset | Width | Value |
|--------|-------|-------|
| 0 | u32 | magic `0xa1b2c3d4` (microseconds; the file is little-endian) |
| 4 | u16 | version major 2 |
| 6 | u16 | version minor 4 |
| 8 | i32 | thiszone 0 |
| 12 | u32 | sigfigs 0 |
| 16 | u32 | snaplen |
| 20 | u32 | network 1 (`LINKTYPE_ETHERNET`) |

Then one 16-byte record per packet: `ts_sec`, `ts_usec`, `incl_len`,
`orig_len`, then `incl_len` bytes. `incl_len` is the copied prefix:
`incl_len` ≤ `orig_len` and `incl_len` ≤ snaplen. `orig_len` is the full
frame. Timestamps come from the caller, so the same frames and timestamps
write the same bytes. A libpcap reader on the host opens the file.

#### tcpdump

`/bin/tcpdump` (`nettools/src/tcpdump.ritz`) is §7's tool: one capture, read
until `-c COUNT` frames or Ctrl-C.

- **EXPR** becomes the `CaptureFilter`, so netd drops what it does not keep.
  Each of a host, a port and a protocol is given at most once; `or`, `not`,
  `src` and `dst` are usage errors.
- **A line** has the words of Linux's `tcpdump -n -S`, in UTC. Names are
  never looked up, so `-n` changes nothing. No application protocol is
  decoded, nor the packet an ICMP error quotes. netstack's header parsers
  read the frame without judging it: one clipped by `-s`, sent to another
  station or not yet checksummed is printed, and `[|tcp]` marks a header
  that was cut.
- **`-w FILE`** makes the file once the capture is granted, for its owner
  alone to read. A file that is there is emptied first and keeps its mode.
  Records are written in batches
  and whenever the ring is empty, so the file ends with a whole record when
  the tool is killed.
- **stderr** has the start, then how many frames were captured and how many
  the ring dropped. A capture that is killed prints no counts.
- **Exit:** 0 at COUNT, 1 when the capture is refused (no right, or another
  is running) or ends early, 2 for a bad command line.

Over ssh, `tcpdump tcp` also captures the ssh connection that carries its
own output; name a host or a port.

`session_suite.sh net/tcpdump` is the gate (`tools/tcpdump_session.py`): an
administrator's login saves a ping, and the host copies the file and reads
it with `struct`, and with its own `tcpdump` when it has one.
