# In-OS profiling

Harland's profiler gives callgrind/cachegrind-style statistics from a booted
program: where the time went (flat profile per process) and which calls it
went through (caller -> callee edges). `rdb` consumes the same samples.

## Layers

| Layer | Where | State |
|---|---|---|
| Sample record, wire form, drop-counting ring, counters, text renderer | `prof_abi/` (host-tested, no heap) | done |
| Kernel sampler: timer tick and PMU overflow into the ring, start/stop/drain syscalls | `kernel/src` | follows |
| Drain over COM1 or a file, host collector, callgrind-format output using DWARF line info | host tool | follows |

## The sample

One `Sample` per event: `pid`, `cpu`, `kind` (`Timer` or `Pmu`), `ip`, the
return address `caller` of the frame that was running (0: the frame chain
could not be walked), and a `stamp`. It is 32 bytes on the wire, little
endian (`prof_abi/src/sample.ritz` has the layout).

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

## Hardware and QEMU

- **Timer sampling works everywhere**, QEMU/TCG included: the sample is the
  interrupted `ip` at each tick. Under TCG the tick is wall-clock, so counts
  are proportional to emulated time, not to host instructions.
- **PMU sampling is hardware only.** QEMU gives no PMU guarantees (TCG has
  none; KVM passes through only what the host exposes), so the sampler must
  read CPUID leaf 0xA and fall back to `Timer` samples when it reports no
  architectural counters. Cache-miss and branch-miss statistics
  (cachegrind-like) need the PMU and are therefore hardware-only.
- A caller edge needs frame pointers in the profiled program; without them
  `caller` is 0 and only the flat profile has data.
