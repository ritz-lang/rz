# Harland in-OS profiling (AGAST #5492)

Harland samples the instruction pointer on the scheduler tick, attributes
each sample to the running process and CPU, and keeps the records in a
bounded per-CPU ring. A process drains them with the `Prof` syscall, or a
boot writes them to the serial log, and `tools/prof_report.py` turns them
into flat and per-process hot lists.

This is the base `rdb` consumes. It answers "where did this program spend
its time, and in which function"; it is not callgrind: see
[What it cannot do](#what-it-cannot-do).

## Code layout

| Piece | File |
|---|---|
| Wire records and ops | `prof_abi/src/prof.ritz` |
| Per-CPU ring | `kernel/src/prof/ring.ritz` |
| Sampler state and tick path | `kernel/src/prof/sampler.ritz` |
| Sampling call, in `irq_handler` | `kernel/src/arch/x86_64/exceptions.ritz` |
| `Prof` syscall and serial dump | `kernel/src/syscall/runtime/prof.ritz` |
| Boot self-test (`prof-sampling`) | `kernel/src/postinit.ritz` |
| Renderer | `tools/prof_report.py` |
| Host tests | `test/test_prof.ritz`, `ritz0/tests/test_harland_prof.py` |

## How a sample is taken

The BSP and every AP already take a periodic LAPIC timer interrupt on
vector 32 for preemption (`SCHED_HZ`, 100 Hz, `proc/sched.ritz`). Before
the scheduler may switch away, `irq_handler` calls:

```ritz
prof_tick(frame.rip, frame.rbp, current_pid(), cpu_index() as u32, (frame.cs & 3) != 0)
```

`rip` is the interrupted instruction, `rbp` its frame pointer (0 when the
code keeps none), `pid` the running process (0 before init or on a CPU's
idle context), `cpu` the CPU that took the tick, and the `CS` bit says
whether the interrupted code was at CPL 3. Every tick samples; `Start`'s
`every` argument decimates a long run.

The tick lands on the CPU that took it, so each CPU writes only its own
ring and no lock is needed. A reader may run elsewhere: it loads the CPU's
`head`, copies the record, then publishes `tail`. The producer writes the
slot before publishing `head`, so the reader never sees a half-written
record; `tail` is released only after the copy, so the producer never
overwrites a record still to be read.

A full ring drops the new record and counts it (`dropped`). A capture that
outruns its reader loses its tail, not the records already there.

### Records

`prof_abi.prof` is the shared interface. Layout is pinned by
`test/test_prof.ritz`.

```text
ProfSample (24 bytes)          ProfStatus (48 bytes)
  rip: u64                       enabled: u32   every: u32
  rbp: u64                       tick_hz: u32   capacity_per_cpu: u32
  pid: u32   cpu: u16            produced: u64  consumed: u64
  flags: u16                     dropped: u64   reserved: u64
```

`flags` bit 0 (`PROF_SAMPLE_USER`) is set for a ring-3 sample. `PROF_MAX_CPUS`
is 64 and each CPU's ring holds `PROF_RING_CAPACITY` = 256 records.

## The Prof syscall

`Prof` is syscall 235 (`syscall/numbers.ritz`, mirrored as `SYS_PROF` in
`ritzlib/sys.ritz`). The four argument registers are `rdi` (op), `rsi`,
`rdx` and `r10`; `ProfOp` names the ops.

| Op | Arguments | Returns |
|---|---|---|
| `Start` (0) | `rsi` = ticks between samples (0 means 1) | 0 |
| `Stop` (1) | — | 0 (records kept) |
| `Read` (2) | `rsi` = `*ProfSample` buffer, `rdx` = capacity in records, `r10` = `*u64` count | records copied (removed) |
| `Status` (3) | `rsi` = `*ProfStatus` | 0 |
| `Reset` (4) | — | 0 (records discarded) |

`Read` removes records CPU by CPU, oldest first within each ring, and
returns how many it copied; the count is also stored at `r10`. At most
`PROF_RING_CAPACITY * PROF_MAX_CPUS` (16,384) records may be asked for, and
both `r10` and the buffer are checked before anything is written. A partial
buffer is fine.

`Start`, `Stop` and `Reset` need `CAP_TYPE_PROFILE` with `CAP_RIGHT_WRITE`;
`Read` and `Status` need `CAP_RIGHT_READ`. Init is granted the capability at
bootstrap (`cap/table.ritz cap_init_bootstrap`); it is never inherited, so a
profiling tool gets it from init with `CapGrant`. `Errno.Perm` says the
caller does not hold it, `Errno.Fault` a bad user pointer, `Errno.Inval` a
bad op or size.

`Start` clears every ring first, so a capture contains only what was
recorded after it. `Tick_hz` in the status mirrors `SCHED_HZ`.

## Collecting a profile

### Serial log

`prof_dump()` (`syscall/runtime/prof.ritz`) writes the capture to the kernel
log without removing it:

```text
[prof] status enabled=0 every=1 tick_hz=100 capacity=256 produced=30 consumed=0 dropped=0
[prof] sample rip=0xFFFFFFFF80123456 rbp=0xFFFFFFFF8010FF00 pid=7 cpu=0 flags=1
```

A status line starts a dump, and the renderer keeps the last one. That is
what lets a whole boot log be passed even when `\harland\klog-dump` repeats
the serial output: the repeated records are not counted twice.

The `prof-sampling` boot self-test does this on every boot-test boot: it
spawns a CPU-spinning stub at CPL 3 for 300 ms with the tick running, checks
that records exist, that at least one is attributed to the stub in ring 3,
and that none was dropped, then dumps the capture. `tools/test_tier1_boot.sh`
lists `prof-sampling` in `BOOT_TESTS`, so a kernel that stops sampling fails
a boot gate.

### From a process

A tool calls `syscall4(SYS_PROF, ...)` (`ritzlib/sys.ritz` carries the
number; rdb adds the typed wrapper), reads `ProfSample` records
(`prof_abi.prof`) and writes them in the same text format, or passes them to
the renderer directly:

```bash
prof_report.py profile.txt --elf out/ritz1_boot/.../harland.elf
prof_report.py boot.log --elf harland.elf --pid-elf 7=build/init.elf
prof_report.py profile.txt --json --top 20
```

Without a matching symbol the renderer prints the address. A `--pid-elf`
image is tried for that pid before the shared `--elf` images.

Kernel samples (`flags` 0) resolve against the kernel ELF. User samples
resolve against the process image; Harland loads a user image at its link
address (`loader/elf.ritz USER_IMAGE_BASE`), so the recorded `rip` needs no
relocation. QEMU runs the same addresses as hardware here.

## Hardware versus QEMU

- **No PMU.** The sampler uses the periodic timer on both, never a
  performance-monitoring counter. QEMU's TCG has no PMU counters, and even
  under KVM a PMU event would need its own programming and virtualization
  work; that is a separate change. A boot therefore measures *where* code
  ran at tick granularity, not instructions, cycles, cache misses or branch
  mispredicts.
- **The tick is the clock.** Its rate is the LAPIC timer's, calibrated
  against the TSC at boot (`arch/x86_64/apic.ritz`, `tsc.ritz`). Under TCG a
  descheduled vCPU can miss ticks, so a sample is one *observed* tick, not a
  fixed number of nanoseconds. On hardware the rate is stable unless the bus
  clock changes.
- **Distortion.** Sampling at 100 Hz sees functions that run longer than
  ~10 ms. A function that is hot but short can fall between ticks; use
  `every` only to decimate, not to increase resolution (the resolution is
  the tick). The tick's own interrupt cost is charged to whatever it
  interrupted.
- **Attribution.** `pid` and the CPL bit are exact for the tick, but two
  samples at the same `rip` do not prove a call count. Kernel and user code
  share `rip` only where the address spaces do (they do not); resolve with
  the right image.
- **ASLR** is not used by Harland's loader, so a user image's symbols are
  the recorded addresses. A future PIE loader would need the load bias.

## What it cannot do

- **Per-instruction counts.** That is callgrind's instrumented model; this
  is sampling.
- **Call graphs.** The sampler records `rbp`, but rendering a caller chain
  needs a validated walk of the sampled stack, which a text dump does not
  carry and an unsafe read in the IRQ could fault on. Flat and per-process
  attribution are what is implemented. `prof_report.py --callers` says so
  rather than pretending.
- **Cache and branch statistics.** No PMU (above). The facility is shaped
  so a PMU source can feed the same rings: a source records a `ProfSample`
  and its own counters; the ABI does not change.

## Tests

- `test/test_prof.ritz` — record layout, ring order, full-ring drop, wrap,
  clear. Runs on every compiler as a host program.
- `prof-sampling` boot self-test — the tick path end to end.
- `ritz0/tests/test_harland_prof.py` — the renderer's parser, `nm` symbol
  table and resolver.
- `test_harland_syscall_dispatch.py` — `Prof` is declared with a handler and
  `SYS_PROF` matches it.
