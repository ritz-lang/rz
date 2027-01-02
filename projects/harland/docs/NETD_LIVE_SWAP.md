# Swapping netd without dropping a connection

The goal: replace the running netd with a new build while an SSH session and
an `rperf` stream are open, and neither notices. Status: the swap runs (W5,
section 3, "What runs today"); Indium Hardening epic (#6177). It extends [SUPERVISOR.md](SUPERVISOR.md) §7 (the swap
protocol), which today says netd "drops state, `stop-start`" (§8). netd runs under svcd, holding the NIC's DEVICE capability (§4.3).

## 1. Today (main `684cdef2e`)

- **All connection state is netd's private memory:** the TCP table
  (`netstack/src/tcp/table.ritz`, 32 slots), send buffers (a global in
  `tcp/conn.ritz`), the hold and pending buffers (`netsvc.ritz:526-546`),
  the neighbour caches and the DHCP lease.
- **svcd starts and restarts netd** from its manifest, and each new netd
  takes the NIC with `DeviceAssign`, starts with empty state and resets
  it. The kernel starts the first netd of a boot and restarts none.
- **App exchanges die with netd.** The kernel retires every exchange, and a new
  netd does not resume them. An app parked on one hears it and reconnects
  (section 5).

## 2. The idea: serialize the running netd, deserialize it into the new one

netd keeps its state in its own memory, exactly as today, so the steady state
costs nothing. A swap **serializes** that state at the moment netd A freezes
and **deserializes** it into netd B (IH-D4). The usual case is Aaron hacking
on netd: build a candidate, rehearse it in a sandbox (section 4), and swap it
in once it is trusted.

```
            svcd (holds: device cap, service name, the snapshot buffer)
             │ hands over
   netd A ───┼──► netd B
     │ snapshot()   restore() │
     └── state snapshot (TCBs, buffers, caches, leases, attachment map)
     └── NIC: DMA domain, rings, MSI-X        (kept, never reset)
     └── app exchanges (kernel SHM)            (kept, server end moved)
```

What survives a swap:

| State | Carried by | Survives because |
|---|---|---|
| TCP/UDP endpoints, sequence numbers, windows, timers | the snapshot | B restores it |
| Unacknowledged send and unread receive bytes | the snapshot | as above |
| ARP/NDP caches, DHCP lease, SLAAC addresses, port allocations, bridge ports | the snapshot | as above |
| App request and event rings, and their indices | kernel SHM per exchange | the kernel moves the server end from A to B |
| NIC rings, DMA buffers, link state | the device's DMA domain | the device capability moves; B adopts it without a reset |

### The snapshot format (ritzlib, W1)
- A header (magic, format version, producer build) and a run of **tagged
  records**, each field tagged too.
- A reader skips record types and fields it does not know and defaults ones
  that are missing, so a nearby older or newer netd reads the snapshot with no
  migration code. A field marked *required* makes an older reader refuse the
  snapshot by name, before anything is frozen (section 4).
- Writing allocates nothing per record. Reading returns a `Result` with a named
  error and has caps on record count and size. It is fuzzed.
- **W2** gives netstack and netsvc `snapshot` and `restore`. `restore` checks
  the invariants (sequence space, buffer bounds, no duplicate 4-tuple) and
  refuses a snapshot that breaks one.
  The code: `netstack/src/snap.ritz` (shared pieces), `tcp/snapshot.ritz` and
  `tcp/table_snapshot.ritz` (connections, buffers, listeners), `netsnap.ritz`
  (ARP, ports, DHCP, neighbours, SLAAC) and `system/src/netsvc_snapshot.ritz`
  (the attachment map, ring indices, owed replies, holds, the key TCP's
  sequence numbers start from and the IPv6 address secret). The successor
  draws every other secret itself. Packets queued
  behind an unresolved neighbour, reassembly state and counters are not
  carried; bridge ports will add records under their own tags.

## 3. The swap (W5)

1. **Prepare:** svcd has B's binary check that it can read the live
   snapshot's schema (section 4), then starts netd B in a fresh job from its
   manifest. B sends `Ready`. It holds no device and serves nothing yet.
2. **Freeze:** svcd sends `Freeze` to A. A finishes its current pass (at most
   one RX batch of 64 frames), stops serving, serializes its state with its ring
   indices and the time into svcd's buffer, and answers `Frozen`. A missing answer within 5 ms
   aborts the swap, and A keeps running.
3. **Hand over, in one kernel call:** the device capability, the snapshot
   buffer, the server end of every app exchange, and the service name all move
   from A to B together. If any part fails, nothing moves.
4. **Activate:** B restores the snapshot, re-arms the NIC interrupt,
   drains the RX frames that queued up during the freeze (256 buffers), catches
   up timers that fell due, and resumes the apps' request rings at the
   recorded indices.
5. **Retire:** A is ended. svcd watches B for 30 s, and a crash in that
   window rolls back (section 5).

**The blackout runs from Freeze to Activate**, serialize and restore included.
Snapshotting the live connections (at most `MAX_CONN`, 256) copies only the
bytes their buffers hold: with a few dozen busy, a few MiB of copying, a few
ms. The budget is under 20 ms on KVM,
measured and logged by every swap. TCP peers see a short delay, far below the
200 ms minimum RTO, so nothing is retransmitted unless the RX ring
overflowed. If it did, TCP recovers through normal retransmission. The SSH
session sees a keystroke arrive a few ms late.

### What runs today (W5)

`svc swap netd --binary PATH [--freeze-ms MS]` (svcd `live_swap`,
`svc/src/svcd.ritz`; netd's ends in `system/src/netd_control.ritz` and
`netd.ritz`):

- **Check.** svcd asks A for its state's schema and runs B's binary on it in
  a sandbox (section 4). A refusal ends the swap here, A untouched.
- **Prepare.** svcd starts B, its own copy of PATH once PATH's signature
  holds (section 4), with `--adopt` and a control page, placed as a marked
  service (`Command.service`) whatever its manifest says. A marked service
  holding a DEVICE capability with ASSIGN on the NIC goes to the CPU the
  kernel keeps for it, beside A (`syscall/runtime/process.ritz
  service_home`); any other to an AP no other marked service holds while
  there is one (`proc/place.ritz place_service`). netd's manifest says
  `cpu = "service"`, so svcd's first netd is placed the same way. On the BSP, the next swap's Freeze would wait
  behind everything CPU 0 runs. svcd logs each one's home (`[svcd] netd pid
  P is homed on cpu K`). B maps
  nothing: the kernel lays the device's link page at `DRV_RING_BASE`, a
  process's first SHM mapping. It faults in its tables, says it is ready
  with a bare DATA on the control page, and tries DeviceAssign in its
  `FrozenOnly` mode, yielding: Again until A freezes, and no live owner is
  told to exit. Holding no IRQ, it has no wait to park in yet; netd parks
  nowhere but DrvNotifyWait.
- **Freeze.** svcd grants A a 1 MiB snapshot buffer (16 MiB when A says
  its state does not fit) and asks Freeze with a deadline on
  `CLOCK_MONOTONIC`, 5 ms out. A polls on the CPU the kernel keeps for the
  NIC, where its spawn homed it (RING2_NET.md, "Polling on a dedicated
  core"), so it checks the page after any pass that finds a request waiting
  (`Poller.asked`), not only at its 100 ms check; a parked A is woken by
  the request's DATA on the control page. A writes its service records and its
  virtio-net's queues (`nic.virtio VirtioFrozen`, tag 0x80 in
  `system/src/nic_snapshot.ritz`), then calls DeviceFreeze, unless the
  deadline has passed, when it refuses `Late` with nothing frozen and
  keeps serving; svcd asks again, 10 times at most, before it gives the swap up. DeviceFreeze is `SYS_LOCAL` (SMP_USER.md section 2): it
  must not wait for the BSP.
- **Adopt.** A's freeze lets B's DeviceAssign through: the device, its
  DMA runs and every app exchange move. svcd grants B the buffer and
  writes Adopt; B, parked on its control page, maps the buffer, adopts the queues at the device's own ring
  addresses (`VirtioNic.adopt`: no reset, no register write but the queue
  select), takes its address page, restores, serves each handed exchange
  in the attachment restored for its app's pid (`NetSvc.adopt_exchanges`),
  publishes, makes one pass and answers. svcd ends A's job.
- **`/sys/net` moves too.** The same DeviceAssign hands A's `/sys` mounts to
  B (`fs.sysservice MountMove`), or refuses with nothing moved when B has no
  room. A read A had not answered is asked again of B, which keeps what
  arrives before it serves and answers it once it does.
- **Logged.** svcd's line names the blackout, from Freeze to B's answer,
  and each step of both sides. Nothing writes to the console inside it:
  the kernel's freeze and handover lines go out through `klog_soon`
  (COM1's interrupt-drained ring, not the screen).

The steps before Freeze must not stall the machine either: the kernel does
not preempt a syscall, so reserving B's tables (about 1 GiB of address space,
in its .bss and its hold mapping) goes a page table at a time, and svcd's copy
of the binary is stored unhashed.

Measured under KVM (`tools/test_netd_swap_live_boot.sh`, three swaps
under a 1 GiB stream): blackouts of 3.4-4.2 ms with host CPUs to spare.
Writing A's state takes about 0.1 ms; B's DeviceAssign (mapping about 4,100
DMA pages in B and unmapping them from A) about 1.6 ms, and the rest of the
adoption 2 ms.

On a host with more vCPUs ready than CPUs a blackout is longer, and most of
that was the guest's own doing. B's syscalls run on CPU 0, so B's CPU goes
idle about twenty times in an adoption. An idle CPU polls for 500 us before
it halts, and here it polled on the host CPU that CPU 0 was waiting for: a
forwarded syscall took about 610 us instead of 20. A CPU the host keeps
waiting now halts at once (SMP_USER.md section 4). With four vCPUs and four
busy loops on four host CPUs, itself a loaded host:

| | swaps | median | worst | over 20 ms |
|---|---|---|---|---|
| idle CPUs always poll | 18 | 36.4 ms | 77.9 ms | 17 |
| they halt on a busy host | 25 | 11.3 ms | 50.5 ms | 3 |

What is left is the host stopping a vCPU in the middle of a swap, which no
guest can prevent. CPU 0 runs every syscall of the swap and is busy for
nearly all of it, so svcd reads CPU 0's steal time just before the Freeze it
times and just after B's answer, and logs it beside the blackout (`cpu 0
steal N us`). The blackout less that steal is netd's. On a quiet host the
steal is 0 and nothing is excused. Steal on the other CPUs is not counted:
a halted vCPU the host is slow to wake shows steal while nothing of the swap
waits on it.

A host also slows a vCPU without taking it (another thread on its core, or
a slower core of a hybrid CPU), and no steal shows it: on a 13th-gen Core
host under load the drain of the rx backlog grew from 3.4 ms to 15-30 ms
with no steal. So svcd also times a fixed workload, `ritzlib.speed`, on
netd's CPU: asked of A (`ControlOp.Reference`) just before the Freeze, and
of B just after the swap. The workload calls no netd code, so a slow netd
cannot make it slow. `tools/blackout_judge.py` judges a swap only when both
readings are within 2.5 times the fastest, and holds each judged swap's
blackout less its steal to the budget. The fastest is the lowest of the
boot's readings and the host's floor, so a boot whose CPUs were slow
throughout is not judged against itself. `tools/host_speed.py` takes the
floor before the boot: rperf's `cpuperf` on each host CPU, their median (on
a hybrid CPU the fastest is a performance core, and a floor too fast leaves
real failures unjudged), and since a loaded host reads slow too, the
quietest median that three runs of the last twenty on this machine agree
on, from a per-machine cache under `~/.cache/rz`. Each verdict prints the
floor and where it came from. On a 13th-gen Core host a guest at speed
reads in two states, about 1.1 and 2.1 times the quiet floor; a boot slowed
by a loaded host, 3.5 times it and more. svcd says `judged` or
`inconclusive` for each swap against twice its own fastest, and
`svc/src/swap_check.ritz` swaps again, up to four times, until three are
judged. A boot with no judged swap neither passes nor fails the budget: its
judge prints one `blackout INCONCLUSIVE:` line with the numbers, which the
gate's summary lists and its last line counts. Lost data, a dropped
connection and a missed swap fail regardless.

`svc swap netd --binary PATH --freeze-ms 0` is the drill for a missed
deadline: no Freeze can meet it, so the swap fails and A must serve on.
`tools/test_netd_rehearse_boot.sh` runs it with a connection held through A.
How often a loaded host misses the 5 ms is in `T6928_MEASURED.txt`.

What the swap does not carry yet: a NIC with no resume (e1000e, igb, a
virtio-net that steers) refuses Freeze, `NotAdoptable`. Once the device
has moved, a successor that fails exits and svcd starts netd afresh:
connections drop (section 5).

### Kernel pieces
- **DEVICE capability with ASSIGN (W3, done):** move a quiesced device's
  MMIO, IRQ and DMA domain between processes **without** a reset or a DMA
  quarantine. This retired S-D5: netd runs under svcd like every other
  service (SUPERVISOR.md §4.3). The reset check and DMA quarantine still
  guard a device given to a *new* owner. A live swap is different: A froze
  the device (`DeviceFreeze`), and the DMA domain passes to B unchanged
  (`DeviceAssign`: every run mapped in B at A's addresses, its IOVAs
  untouched), so in-flight DMA can only land in memory B now owns. The
  kernel checks that A froze and that every run moves; without both, it
  falls back to reset and quarantine. B learns where A's rings are from the
  snapshot.
- **Exchange handover (W4, done):** the server end of each netd exchange
  moves with the service name, in the call that moves netd's name today:
  `DeviceAssign` from a frozen owner. The kernel grants B a handle for every
  exchange A serves, moves the device, then revokes A's handles; revoking
  unmaps and drops A's latch without retiring the object, so apps get no
  `PEER_CLOSE`, their parked waits stay valid, and the ring indices are
  untouched. B's address page lists each handle with the app's pid
  and whether the app may capture packets (`HandedExchanges`, driver_abi `boot.ritz`), and each of B's latches
  starts with `DATA`, so B looks at every ring once. When B's table has no
  room for them, `DeviceAssign` is `NoSpc` and nothing moves: A keeps the
  device, frozen. When svcd's registry lands (SUPERVISOR.md S-D2),
  `ServiceHandover` names this same step.
  `tools/test_exchange_handover_boot.sh` is the gate: a client parked on a
  toy service's exchange is woken through it by the second server, a taker
  with a full table moves nothing, and the first server's exit closes
  nothing.

## 4. Rehearsal and compatibility (W8, W6)

**Rehearse before swapping (W8).** `svc rehearse netd --binary <path>` runs the
candidate in a sandbox job with no device. Its uplink is a port on the live
netd's `lx0` bridge (OCI.md section 5), so it has its own MAC and address and
reaches the real network through the live netd. Test apps attach to the
candidate and run rperf and a TCP echo through it. `--state` hands it a copy of
the live snapshot: the candidate restores it in a dry run (every record
validated, nothing sent) and reports what it would adopt. svcd rehearses its
own copy of the binary and records the verdict against those bytes' SHA-256.
`svc swap` refuses a binary whose signature does not hold, as `svc restart
--binary` does (SUPERVISOR.md section 14), and one whose bytes have not passed
a rehearsal unless `--skip-rehearsal` is given; it starts svcd's verified copy,
never the path it was handed.

**No migration chain (W6).** Compatibility comes from the tagged records: a new
field is optional with a default, and becomes required only when a reader
without it would be wrong. Each record type is a `RecordSpec`
(`ritzlib/snapshot_record.ritz`): its tag, name, fields, which fields it needs, and
whether a reader may skip the record whole. The readers decode by it, and
`ritzlib/snapshot_schema.ritz` describes it, so the two cannot disagree. To add a
field, add its name at the end of the record's table.

Before Freeze, svcd asks the live netd for its schema (`Schema` on the control
page) and starts the swap's binary as `netd --check-schema LEN`, in a sandbox
job with that description and nothing else. It is a process of its own
because the successor may map no shared memory before it holds the device
(section 3). The binary checks the description against its own: a required
record or field that only one side has refuses the swap, in either direction,
and an optional one is skipped or defaulted. svcd's verdict names the field,
the live netd never freezes, and `svc swap --stop-start` then starts the
binary afresh and drops connections. A binary or a live netd too old to know
the check is refused the same way. Rolling back is just a swap to the old
binary, checked the same way.

`netstack.tcp.snapshot`'s `NextField` stands in for a build one field newer:
the host test runs v1 -> v2 -> v2 -> v1 under a 16 MiB transfer
(`netstack/test/test_tcp_snapshot.ritz`), and
`tools/test_netd_swap_live_boot.sh` swaps to `/test/netd_next` and back under
its stream, with `/test/netd_strict`, whose field is required, refused.

## 5. Crashes (W7)

There is no shared state for a successor to adopt after a crash, so a crash
drops connections. What happens instead:

- **svcd restarts netd clean**, after 250 ms and twice as long each time, up
  to 8 s. The sixth crash in ten minutes is the last: svcd logs `netd failed:
  too many crashes in ten minutes` and starts nothing until `svc restart
  netd`. This is the only restart policy; the kernel has none.
- **The NIC is reset** by the dead netd's exit, and goes to the next only as to
  any new owner: the reset read back, no DMA run quarantined.
- **An app hears it once.** The kernel posts `PEER_CLOSE` or `DRIVER_GONE` on
  its exchange and unmaps the rings a second later. libnet's parks
  (`park_exchange`, `wait_data`, `wait_space`) retire the exchange on that
  post, so every later call answers `ServiceGone` and reads no ring. The app
  drops its streams and calls `reconnect`, which waits for the next netd's
  lease and attaches. A netd that dies between its lease and that attach
  (NetAttach or ShmMap `NoDev`), or whose inbox is full (`Again`), is waited
  for again within the same 120 s window (`libnet.service_wait`); any other
  refusal, or no netd taking an attach in the window, is `NoDev`.
- **What each client does:** `rperf` runs a whole new stream (a latency run
  ends); `ssh` prints `ssh: the connection was lost` and exits 255; `sshd`,
  valet and resolvd attach to the new netd and serve again; `ping` prints its
  summary and exits.

`tools/test_netd_crash_boot.sh` is the gate. A periodic checkpoint a successor
could restore is possible later and not planned.

## 6. Testing on the host first

netstack is a Sans-IO library, so the handover can be proved without QEMU:
two stack instances on a simulated wire. A carries half of a 16 MiB TCP
transfer, snapshots, B restores the snapshot and finishes it. The test checks that the
bytes are exact and that no segment was retransmitted (W2).

## 7. Building netd inside Indium

`rz build` already runs in the guest (the self-built ritz1 matches the host's,
#5781). The path from a build in the guest to a live swap:
1. **N1 (done):** in a boot test, `rz build harland/system --bin netd` runs inside Indium,
   and the result matches the host's build by hash:
   `tools/test_netd_restart_boot.sh` for the debug build,
   `tools/test_selfbuild_boot.sh netd-release` for the release one.
2. **N2 (done):** `svc restart netd --binary <path>` restarts netd stop-start
   with that binary, after W3. It needs svcd (#6011), and the dev build is
   signed with the insecure local dev root (#6034, SUPERVISOR.md S-D6).
   Connections drop and apps reconnect (X1). `pkgsign` signs the build in
   the guest; svcd checks the chain and the binary's hash and starts its
   own copy of the bytes it checked (SUPERVISOR.md §14, "What runs
   today"). `tools/test_netd_restart_boot.sh` builds netd in the guest,
   is refused unsigned, restarts it signed, and grabs through it.
3. **N3 (done):** `svc rehearse netd --binary <path>` (W8), then
   `svc swap netd --binary <path>` does a live swap.
   `tools/test_netd_edit_swap_boot.sh` edits `NETD_VERSION` in Buddhafinger
   on an Indium terminal, builds, signs, rehearses and swaps netd, reads the
   new string in `/sys/net/version`, and holds the SSH session throughout.

## 8. Decisions

| # | Question | Decision |
|---|---|---|
| IH-D4 | How state reaches the new netd | **decided:** serialize the running netd, deserialize into the new one; tagged records, no migration chain; rehearse in a sandbox first |

## 9. Done when

In a QEMU boot test under KVM: `ssh` from Harland to the host's sshd runs
`while true; do date; sleep 0.1; done`, and `rperf` streams 1 GiB. netd is
swapped three times, the third time from a build made inside the guest. The
SSH output has no gap longer than the logged blackout, `rperf` completes
byte-exact, and no connection resets.

`tools/test_netd_swap_live_boot.sh` covers this today with stand-ins:
three swaps, to the same build, to one a field newer and back, under a 1 GiB byte-checked stream and a
100 ms ticker echoed through netd (the longest echo wait measured on the
host), with `/sys/net/version` read nonstop, every blackout under 20 ms.
Every tick must come back, at any speed. A wait over the worst blackout plus
250 ms is judged as a blackout is: the host stamps svcd's serial lines on the
ticker's clock, and `blackout_judge.py --echo` reads the speed of the swaps
inside the wait and the nearest on each side that has one. With all at speed
the wait fails; with one slow it is `echo INCONCLUSIVE:`, listed in the
gate's summary. The serial file and the host's logs are in RAM
(`tools/live_dir.sh`): QEMU writes the serial from a vCPU's thread under its
global lock, so on a disk with a busy journal the whole guest waited for each
line, up to 1340 ms, with no steal to show it. In RAM beside the same disk
load the longest echo waits were 4-45 ms.
`tools/test_netd_edit_swap_boot.sh` covers the SSH session and the swap to a
guest build: the host's OpenSSH client is logged in to Indium's own sshd,
the other way round from the test above, and types a `date` every 100 ms.
Its longest gap around each swap whose CPUs ran at speed (blackout_judge.py's
rule, against the host's floor) must stay within that tick, the swap's
blackout and 100 ms of scheduling slack; measured, 102-128 ms on a quiet
host, no longer than the quiet seconds before the swap. A slow swap's gap
is not judged, as its blackout is not. A swap at speed that is over is
swapped once more, and fails only when the repeat at speed is over too; a
pass on the repeat prints `ssh gap REPEATED:` and a repeat that ran slow
`ssh gap INCONCLUSIVE:`, both listed in the gate's summary. Over 200 ms the
gap is the guest's own scheduling, not the network: in 16 boots captured at
QEMU's netdev (`NET_DUMP`), no ssh segment was retransmitted, and through
an 882 ms gap the guest acknowledged every typed tick on time while the
answers came late.
