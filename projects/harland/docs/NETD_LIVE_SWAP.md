# Swapping netd without dropping a connection

The goal: replace the running netd with a new build while an SSH session and
an `rperf` stream are open, and neither notices. Status: design, Indium
Hardening epic (#6177). It extends [SUPERVISOR.md](SUPERVISOR.md) §7 (the swap
protocol), which today says netd "drops state, `stop-start`" (§8) and is
kernel-managed until a device-assign capability exists (S-D5, §4.3).

## 1. Today (main `684cdef2e`)

- **All connection state is netd's private memory:** the TCP table
  (`netstack/src/tcp/table.ritz`, 32 slots), send buffers (a global in
  `tcp/conn.ritz`), the hold and pending buffers (`netsvc.ritz:526-546`),
  the neighbour caches and the DHCP lease.
- **The kernel starts and restarts netd** (`kernel/src/net/ring1.ritz`).
  It allows three restarts per boot, and each new netd starts with empty state
  and resets the NIC.
- **App exchanges die with netd.** The kernel retires every exchange, and a new
  netd does not resume them (RING2_NET.md:600). libnet does not handle
  `PEER_CLOSE` at all, so an app parked on a dead exchange hangs (X1).
- **There is no SSH server.** `projects/ssh` is a client. The test is the
  Harland `ssh` client logged in to a host sshd.

## 2. The idea: state lives in an arena, not in the process

netd's state moves out of its globals into a **state arena**: shared memory
that belongs to the netd *service* (held by svcd), not to the netd *process*.
The running netd works on the arena directly, as fast as on globals today, with
no serialisation in the steady state. A successor maps the same arena and
carries on.

```
            svcd (holds: arena SHM, device cap, service name)
             │ hands over
   netd A ───┼──► netd B
     │       │       │
     └── state arena (TCBs, buffers, caches, leases, attachment map)
     └── NIC: DMA domain, rings, MSI-X        (kept, never reset)
     └── app exchanges (kernel SHM)            (kept, server end moved)
```

What survives a swap:

| State | Lives in | Survives because |
|---|---|---|
| TCP/UDP endpoints, sequence numbers, windows, timers | arena | B maps the arena |
| Unacknowledged send and unread receive bytes | arena | as above |
| ARP/NDP caches, DHCP lease, SLAAC addresses, port allocations | arena | as above |
| App request and event rings, and their indices | kernel SHM per exchange | the kernel moves the server end from A to B |
| NIC rings, DMA buffers, link state | the device's DMA domain | the device capability moves; B adopts it without a reset |

### The arena (`ritzlib.arena`, W1)
- A typed region with **offsets, not pointers**, so B can map it at any address.
- A header carrying the schema version and a schema hash generated from the
  record types, so B knows exactly which layout it is reading.
- A generation counter and checksum on each record, used only when adopting after
  a crash (W7). A swap trusts the arena, because A froze it cleanly.
- Ritz's zero-cost rule: netd indexes the arena as typed slices
  (`[Tcb]`, `[u8]` rings). There is no copy, no lookup and no virtual call on the packet path.

## 3. The swap (W5)

1. **Prepare:** svcd starts netd B in a fresh job from its manifest. B maps
   the arena **read-only**, checks the schema (section 4), and sends `Ready`.
   It holds no device and serves nothing yet.
2. **Freeze:** svcd sends `Freeze` to A. A finishes its current pass (at most
   one RX batch of 64 frames), stops polling, writes its ring indices and the
   time into the arena, and answers `Frozen`. A missing answer within 5 ms
   aborts the swap, and A keeps running.
3. **Hand over, in one kernel call:** the device capability, write access to the
   arena, the server end of every app exchange, and the service name all move
   from A to B together. If any part fails, nothing moves.
4. **Activate:** B maps the arena read-write, re-arms the NIC interrupt,
   drains the RX frames that queued up during the freeze (256 buffers), catches
   up timers that fell due, and resumes the apps' request rings at the
   recorded indices.
5. **Retire:** A is ended. svcd watches B for 30 s, and a crash in that
   window rolls back (section 5).

**The blackout runs from Freeze to Activate.** The budget is under 20 ms on KVM,
measured and logged by every swap. TCP peers see a short delay, far below the
200 ms minimum RTO, so nothing is retransmitted unless the RX ring
overflowed. If it did, TCP recovers through normal retransmission. The SSH
session sees a keystroke arrive a few ms late.

### Kernel pieces
- **DEVICE capability with ASSIGN (W3):** move a quiesced device's MMIO, IRQ
  and DMA domain between processes **without** a reset or a DMA quarantine.
  This retires S-D5: netd moves under svcd like every other service.
  S-D5's reset check and DMA quarantine still guard a device given to a
  *new* owner. A live swap is different: A froze the device, and the DMA domain
  passes to B unchanged, so in-flight DMA can only land in memory B now
  owns. The kernel checks that A answered `Frozen` and that the domain moves
  whole. Without both, it falls back to reset and quarantine.
- **Exchange handover (W4):** the server end of each netd exchange moves
  with the service name, in the same atomic step as `ServiceHandover`
  (SUPERVISOR.md S-D2). Apps get no `PEER_CLOSE`, and their parked waits stay valid.

## 4. When the new build changes the state layout (W6)

- The same schema hash means B adopts the arena as it is.
- **If B is one version newer, B migrates (IH-D4).** B carries
  `migrate(from: v(n-1))`, which builds a new arena inside the freeze window.
  The swap measures and records the extra blackout. Swapping across two schema
  versions is refused, and stop-start must be asked for explicitly.
- **Rolling back across a schema change:** a schema bump ships its
  `migrate_down` for one release, so A can adopt B's arena. Otherwise the rollback is a
  stop-start, and svcd says so before the swap begins.
- A host test pins this: v1 → v2 (a field added) → v1, with a TCP stream open
  in the simulated stack.

## 5. Bonus: surviving a crash (W7)

Because the state no longer dies with the process, a **crashed** netd's
successor can adopt the arena too. It checks every record's generation
and checksum, and drops only the records that fail; their apps get `PEER_CLOSE`.
- If the successor crashes again within the watch window, svcd discards the
  arena and starts clean, so corrupted state cannot cause a restart loop.
- This replaces the kernel's "three restarts, then the stack is gone" budget
  for netd.

## 6. Testing on the host first

netstack is a Sans-IO library, so the handover can be proved without QEMU:
two stack instances share one arena on a simulated wire. A carries half of
a 16 MiB TCP transfer, freezes, B adopts and finishes it. The test checks that the
bytes are exact and that no segment was retransmitted (W2).

## 7. Building netd inside Indium

`rz build` already runs in the guest (the self-built ritz1 matches the host's,
#5781). The path from a build in the guest to a live swap:
1. **N1:** in a boot test, `rz build harland/system --bin netd` runs inside Indium,
   and the result matches the host's build by hash.
2. **N2:** `svc restart netd --binary <path>` restarts netd stop-start with that
   binary, after W3. It needs svcd (#6011), and the dev build is signed with
   the insecure local dev root (#6034, SUPERVISOR.md S-D6). Connections
   drop and apps reconnect (X1).
3. **N3:** `svc swap netd --binary <path>` does a live swap. In the boot test,
   an Indium terminal edits netd, builds it, swaps it, and the SSH session
   stays up.

## 8. Decisions

| # | Question | Default |
|---|---|---|
| IH-D4 | How many schema versions a swap can cross | one; further needs an explicit stop-start |

## 9. Done when

In a QEMU boot test under KVM: `ssh` from Harland to the host's sshd runs
`while true; do date; sleep 0.1; done`, and `rperf` streams 1 GiB. netd is
swapped three times, the third time from a build made inside the guest. The
SSH output has no gap longer than the logged blackout, `rperf` completes
byte-exact, and no connection resets.
