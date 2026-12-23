# In-OS profiling

Harland's profiler gives callgrind/cachegrind-style statistics from a booted
program: where the time went (flat profile per process) and which calls it
went through (caller -> callee edges). `rdb` consumes the same samples.

## Layers

| Layer | Where | State |
|---|---|---|
| Sample record, wire form, drop-counting ring, counters, text renderer | `prof_abi/` (host-tested, no heap) | done |
| Session (owner, target, drain), CPUID leaf 0xA decode, counter MSR values | `prof_abi/src/session.ritz`, `pmu.ritz` | done |
| Kernel sampler: timer tick and PMU overflow into the session, start/stop/drain syscalls | `kernel/src/prof/sampler.ritz`, `kernel/src/syscall/runtime/prof.ritz` | done |
| Console frames (`@prof` lines) and the host's collector | `prof_abi/src/frame.ritz`, `collect.ritz` | done |
| `/bin/prof`: run a program, drain its samples onto the console | `proftools/src/prof.ritz`, over `ritzlib.profiler` | done |
| `rprof`: the report and callgrind output, named by symbols and DWARF lines | `rdb/src/rprof.ritz`, `rdb/lib/profile.ritz` | done |

## The sample

One `Sample` per event: `pid`, `cpu`, `kind` (`Timer` or `Pmu`), `ip`, the
return address `caller` of the frame that was running (0: the frame chain
could not be walked), and a `stamp`. It is 32 bytes on the wire, little
endian (`prof_abi/src/sample.ritz` has the layout).

## The kernel sampler

A process profiles itself or a live child of its own:

| Syscall | Number | Result |
|---|---|---|
| `prof_start(pid)` | 242 | the `SampleKind` every sample will carry; `pid` 0 is the caller. `ESRCH` for any other process, `EAGAIN` while another process's session runs |
| `prof_stop()` | 243 | samples dropped for want of ring space since the start; `EPERM` unless the caller's session runs |
| `prof_drain(buf, len)` | 244 | bytes of whole 32-byte records, oldest first, 0 when none waits; `EPERM` for anyone but the owner, `EINVAL` under one record, `EFAULT` for a buffer the caller can't write |

One session runs at a time. A stopped session keeps its samples for its
owner until the next start, so the last ticks survive `prof_stop`.

Where CPUID leaf 0xA reports a core-cycles counter, the session is `Pmu`:
each CPU arms general-purpose counter 0 from its own next tick, counting
unhalted cycles at every CPL and raising vector 97 every 2^22 cycles. The
interrupt is fixed-mode, not NMI, so code running with interrupts off is
never sampled. Otherwise the session is `Timer` and each CPU's 100 Hz tick
takes the sample. A sample in the kernel on the target's behalf (a syscall,
a fault) carries the kernel's ip and no caller.

The boot self-test `prof-sample` profiles a spinning CPL-3 process: under
TCG it checks the timer path, under `test_tier1_boot.sh kvm` with a host
PMU the overflow path.

## Counters

`Profile.add` folds a sample into two fixed tables: hits per `(pid, ip)` and
hits per `(pid, caller, callee)`. A full table never grows or evicts: the
sample is counted in `lost` and `total` still counts it. The sample ring
(`SampleRing`, 256 slots) drops the newest sample when full and counts it in
`dropped`, so a host that reads `dropped > 0` knows that interval is a lower
bound.

## Rendering

`render_flat` and `render_edges` print the hottest rows into a fixed
`TextBuf`, ranked by hits (ties keep table order, so output is
deterministic), naming addresses `symbol+0xoff` from a start-sorted symbol
table and falling back to bare hex.

## Getting a profile off the machine

`prof PATH [ARG...]` starts PATH, profiles it, drains the session every
20 ms while it runs (the 256-slot ring fills in 2.5 s of 100 Hz ticks) and
writes each batch on its console, which is COM1. A batch is one text line,
so it survives a serial log shared with the kernel's own output:

    @prof begin <pid> <timer|pmu> <check>
    @prof data <seq> <hex of up to 4 records> <check>
    @prof end <data lines sent> <samples the ring dropped> <check>

`<check>` is the FNV-1a 32 of the line before it, so a line another write
cut into is refused rather than misread. prof exits with the program's
status.

On the host, `rprof PROGRAM.elf LOG` (projects/rdb) picks the frames out of
the captured log, folds them into a `Profile` and names each address by
PROGRAM's functions and DWARF source lines, less Harland's load address
(`--base` to change it). It prints the hottest functions, source lines and
call edges, with what the wire lost (frames that never arrived, damaged
lines) and what the kernel dropped; `--callgrind FILE` writes the same
counts in callgrind's format (`positions: line`, `events: Samples`) for
`callgrind_annotate` or KCachegrind.

`tools/test_prof_boot.sh` is the end-to-end check: it boots with
`-- run=/bin/prof /test/prof_target`, then runs rprof on the serial log
and expects prof_target's `hot_loop`, at a line of `prof_target.ritz`, at
the top, every frame delivered, and a callgrind cost under `fn=hot_loop`.

## Hardware and QEMU

- **Timer sampling works everywhere**, QEMU/TCG included: the sample is the
  interrupted `ip` at each tick. Under TCG the tick is wall-clock, so counts
  are proportional to emulated time, not to host instructions.
- **PMU sampling is hardware only.** QEMU gives no PMU guarantees (TCG has
  none; KVM passes through only what the host exposes), so the sampler must
  read CPUID leaf 0xA and fall back to `Timer` samples when it reports no
  architectural counters (or, as on AMD, no leaf 0xA at all). Cache-miss and branch-miss statistics
  (cachegrind-like) need the PMU and are therefore hardware-only.
- A caller edge needs frame pointers in the profiled program; without them
  `caller` is 0 and only the flat profile has data. rllvm's `-O2` keeps them
  except in a leaf that uses no stack: a sample in one names its caller's
  caller, so its edge skips a level.
