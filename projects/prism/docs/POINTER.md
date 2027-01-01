# The pointer never stutters

How far the v1 desktop's arrow (`mode=prism`, `session/workspace.ritz`) may
trail the pointer, how that is measured, and what it measured before and
after the arrow was given its own path.

## Budget

The arrow is on the frame within **one 60 Hz frame, 16.7 ms**, of the
pointer moving, whatever the desktop is repainting
(`session/pointer_lag.ritz`, `POINTER_BUDGET_US`); the session counts the
placements over it.

A guest's clock also runs while its host has it descheduled, so on a busy
host a placement can be late, by any amount, for a reason no code in the
guest can change. The guest cannot tell that from a stall of its own, but
the host can: the boot test takes off each late placement the time the host
held QEMU off its CPUs ("Host preemption" below). A session that holds the
arrow behind its work makes most placements late with the host idle. The
boot test passes a 100-move flick with at most 10 placements over the budget
by the session's own time (`FLICK_OVER_ALLOWED` in
`indium/tools/prism_session.py`), and logs the slowest. The session before
this design fails it on both accelerators: 35 and 100 placements over.

## How the arrow keeps up

- **The arrow has its own path.** After every drain of the input queue the
  session puts the arrow where the pointer is (`workspace_place_cursor`:
  the old arrow off, the new one on, nothing else) before it pumps a shell
  or repaints anything. Motion alone leaves the desktop clean: no repaint
  follows it.
- **The session wakes on input.** With nothing to do it parks on the input
  device (`Watch.add_input`) for up to 10 ms, instead of sleeping 10 ms
  with input waiting.
- **Focus changes are coalesced.** A crossing moves the keyboard focus at
  once, but the chrome follows at the next paint, once, however many panes
  the pointer crossed since the last one.
- **A focus repaint is the chrome that changed.** Each pane remembers its
  rim's colour; a focus change repaints only the rims whose colour changed,
  two of them, not every pane's.

## How it is measured

The session keeps a `PointerLag`. A placement's latency runs from the first
moment the session could have known of the oldest motion not yet shown, to
the moment the arrow is on the frame. Input records carry no timestamp, so
that moment is a poll that found the queue empty, a park that ran out, or
the wake from a park that input ended after 1 ms. Input already waiting
ends a park at once, so a shorter park keeps the poll before it, and
whatever the session did between that poll and the park counts. A longer
park was the session idle with nothing to show: the motion arrived during
it, and the kernel's way from the device to the wake is not the session's
work. The kernel's scanout flush comes after the placement and is not
counted.

Timing a woken park from its start instead charged the session for the time
it slept before the motion came, which the flick's 20 Hz moves land in
evenly. A park that runs out ends on the guest's 10 ms tick, so it lasts 10
to 20 ms, and a healthy session's placements spread from 0 to 20 ms with a
mean near 10: past the budget whenever the motion came late in a park, more
often the slower the guest. A run of motion with no
300 ms pause is a flick; when it ends the session logs one line on COM1:

```text
prism: pointer flick 100 moves, 100 frames, mean 2381us, slowest 13117us, 0 over 16667us
```

Before that line the session lists, in microseconds from the flick's first
motion, when it read each motion and each placement over the budget, as
`since+lag` (up to 256 of each, 16 to a line):

```text
prism: pointer flick reads 0 49987 100012 150004
prism: pointer flick late 101876+31022
```

The `build` stage of `indium/tools/test_prism_boot.sh` makes up to five
flicks between two terminals while one of them builds steven with the guest's
`rz`. A flick the build ended under is not counted, and at least three must be
(`BUILD_FLICKS_LEAST`). It allows 10% of all their placements over the budget
by the session's own time (`BUILD_LATE_PERCENT`). The kernel runs the compilers as batch work, so
they yield to the session (`harland/docs/SMP_USER.md` section 4).
A host that held QEMU off its CPUs for more than 40% of the flicks
(`HOST_HELD_PERCENT`) is not judged by that limit, and the stage says
so: with the guest's four CPUs busy, one held CPU stalls the others, and the
lateness follows the host's load on any kernel. The mailbox check beside it
is judged on every host.

The `serial` stage makes the flick on an idle desktop.
With desktop 1 showing three rows, `prism_session.py` throws the tablet
between the centres of the top and bottom rows at 20 Hz for 5 s (100
moves, each a focus change), ending on the bottom row. It then requires the
report on COM1, inside the allowance above, and the focus on the pane under
the pointer. A flick that fails while the host held QEMU for more than 40% of
it (`HOST_HELD_PERCENT`) is printed as `pointer flick INCONCLUSIVE:`, which
the gate's summary lists, and does not fail the stage.

```bash
SKIP_BUILD=1 ACCEL=kvm PRISM_STAGES=serial bash projects/indium/tools/test_prism_boot.sh
SKIP_BUILD=1 ACCEL=tcg PRISM_STAGES=serial bash projects/indium/tools/test_prism_boot.sh
```

## Host preemption

A boot gate shares its host with other gates and task rooms. A single
placement 160 ms late, the guest's vCPU descheduled for that long, looks
exactly like a session stall from inside the guest. The host can tell them
apart. `prism_session.py` does this for every flick:

1. **It measures the hold.** From the first move until the report it reads
   `/proc/PID/task/TID/schedstat` of every QEMU thread each millisecond
   (`QemuSampler`; QEMU runs with `-name ...,debug-threads=on`, so its vCPU
   threads are named `CPU n/KVM` and QEMU is found by them). The second
   field is the time the thread waited, runnable, for a host CPU. The hold
   in an interval is the threads' waits summed, at most the interval
   (`HostWait.held`): any thread waiting holds the guest. One held vCPU
   stalls the others, which wait on it through Harland's cross-CPU mailbox,
   and a held main loop keeps QEMU's big lock from every vCPU. Charging
   only the busiest vCPU's own wait excused 9 to 16 of 61 to 83 late
   placements at 96 burners; the sum, 28 to 35 of 63 to 74.
   A vCPU or the main loop asleep on a disk (state `D` in
   `/proc/PID/task/TID/stat`) is held too: it is not runnable, so the
   run-queue wait does not show it. QEMU's workers are left out, since the
   guest runs on while they read its disk.
2. **It lays the guest's times on the host's clock.** It keeps the host
   second it sent each move. No motion is read before it is sent, so the
   promptest of the session's `reads` fixes where the flick's first motion
   is on the host's clock (`flick_origin`), to within that read's own
   delay, well under a millisecond.
3. **It discounts.** Each listed late placement is a span of the host's
   clock; a placement whose lag less the hold inside that span is within
   the budget was the host's (`flick_host_held`, `flick_verdict`). A late
   placement the session did not list counts as the session's.

A hold longer than the 300 ms that ends a flick makes the session report one
flick in pieces, each opening with the moves that queued behind the hold.
The harness adds the pieces up (`flick_done`, `flick_whole`): the flick is
reported once every move it sent is in one of them, and it is judged whole.

The flick then prints `FLICK HOST`: the host's load, how long it held
QEMU over the flick, and how many late placements that explains. Without
schedstat, or with no QEMU found, nothing is discounted and the check is
the old one.

The harness also keeps QEMU off the host's disk where it can. QEMU writes
COM1's log and each screendump with its big lock held, so on a disk at its
limit one blocked write stops every vCPU and the tablet with them. Both files
are in `/dev/shm` while the boot runs, and the log is at its own path once it
ends. Stalls put into the log's writes show what the two measures see
(KVM, serial stage, one boot each):

| Write stalled for | How often | Before | Now |
|---|---|---|---|
| 50 ms | every 150 ms | fail: 33 of 100 late, none the host's | pass: 33 late, 33 the host's |
| 400 ms | every 900 ms | fail: no report of 50 moves | pass: 100 moves in 7 pieces |

A whole-frame repaint on the arrow's path costs guest CPU time, not a wait
for a CPU or a disk, so the discount does not hide it: a session made to
repaint the frame before each placement had 100 of 100 late and none the
host's, and failed.

The login's key-to-frame check (`KEYLAG login` and `relogin`,
`keylag_verdict`) takes off the same hold, over each key's span from
send-key to the read that shows it, with the harness's own thread sampled
beside QEMU's: that span is already on the host's clock.

Measured on skronk (an AWS c8i.12xlarge: 48 threads, KVM nested in the
instance's own hypervisor; ritz1 debug image), three boots side by side in
the room's cgroup. The steady load is `sha256sum /dev/zero` burners; the
bursty one, standing in for neighbours' parallel builds, is Python workers
each busy 30 ms then idle 30 ms. "Mean" is the mean placement:

| Load | Flick | Runs | Mean | Over 16.7 ms | The host's | The session's | Verdict |
|---|---|---|---|---|---|---|---|
| none | this design | 1 | 0.4 ms | 0 | | 0 | pass |
| 96 bursty workers | this design | 9 | 6.2 to 10.1 ms | 2 to 12 | 2 to 10 | 0 to 3 | pass, 9 of 9 (one run, 12 over, failed before) |
| 32 burners | this design | 3 | 10.6 to 12.6 ms | 18, 14, 15 | 12, 11, 12 | 6, 3, 3 | pass, 3 of 3 (each failed before) |
| 32 burners or 128 bursty workers | this design | 9 | 22 to 39 ms | 44 to 57 | 28 to 41 | 5 to 23 | fail, 8 of 9 |
| none | a whole-frame repaint before each placement | 1 | 69 ms | 100 | 0 | 100 | fail |
| 96 bursty workers | a whole-frame repaint before each placement | 3 | 111 to 114 ms | 61, 64, 55 | 0 | 61, 64, 55 | fail, 3 of 3 |

The gate's failure that prompted this (15 over, mean 10.2 ms, slowest
161 ms) is the second and third rows: QEMU held about 3 s of the 5.4 s
flick, the arrow on time once that is taken off. The login's keys at 96
workers took 11 to 45 ms, the host's hold 6 to 40 ms of each. In the fourth
row, with QEMU held about 70% of the flick, a third of each late
placement's lag is neither the session's work as it runs on an idle host
nor a wait for the CPU: the guest catching up after each preemption, a vCPU
spinning on a lock its preempted sibling holds (running, not waiting),
cache contention. The host cannot tell that from the session's own work,
so as on saturated toffee below, the check is not meant to pass there.

## Measurements

The flick at 1600x900 on a 28-thread x86-64 host beside a running merge
gate (load average about 25), ritz1 debug image. Before: the measuring
session on the old loop, which slept 10 ms when idle and repainted every
rim and retiled at every crossing. After: this design.

| Accelerator | | Placements | Mean | Slowest | Over 16.7 ms |
|---|---|---|---|---|---|
| KVM | before | 100 of 100 moves | not logged | 19.6 ms | 35 |
| KVM | after | 100 of 100 moves | 2.4 ms | 13.1 ms | 0 |
| TCG | before | 100 of 100 moves | not logged | 26.7 ms | 100 |
| TCG | after | 100 of 100 moves | 12.0 ms | 20.5 ms | 2 |

Runs differ by a few milliseconds at the slowest placement: two earlier
"after" runs gave 12.7 ms and 14.1 ms on KVM, and 15.1 ms with none over
on TCG. With the host saturated (a load of 33 on 28 threads, this room's
QEMU at a fifth of the default CPU weight) two KVM runs gave 1 placement
over each, with slowest placements of 18.3 ms and 80.4 ms, and a TCG run 4
over with a slowest of 169 ms; the session logged nothing in those flicks
but the rims it recoloured. Those are the host's stalls, which the
allowance above exists for. Under TCG a focus repaint (two rims, the
panes' damage, two log lines) takes 3 to 5 ms; what is left of a slow
placement is the emulator's, not the session's.

### Without KVM

GitHub's runners, and toffee (8 threads, no KVM), run the boot under TCG at
1920x1080 (the `virtio-gpu` stage). Timed from the start of a woken park,
GitHub gave 18 placements over (mean 10.0 ms, slowest 18.3 ms), failing
the allowance, and toffee 15 and 4 over (mean 10.0 and 9.8 ms, slowest 20.0
and 18.5 ms). Splitting toffee's runs showed whose time it was: from
reading the motion to placing the arrow the session took 1.0 to 1.1 ms on
average and at most 4.4 ms; the rest was the park before the motion. Timed
from the wake, the same flicks had none over (slowest 9.6 and 12.8 ms).

| Toffee, TCG, timed from the wake | Placements | Mean | Slowest | Over 16.7 ms |
|---|---|---|---|---|
| this design, load 4.4 | 100 of 100 moves | 5.0 ms | 10.8 ms | 0 |
| this design, load 4.9 | 100 of 100 moves | 4.1 ms | 6.6 ms | 0 |
| this design, load 3.6 | 100 of 100 moves | 3.4 ms | 5.7 ms | 0 |
| a whole-frame repaint before each placement | none reported | | | fails |
| the focus repaint in place of the arrow's path | 100 of 100 moves | 10.0 ms | 49.7 ms | 3 |

A whole-frame repaint takes about half a second under TCG, so with one on
the pointer's path the flick never settles and the check fails. Painting
the focus change ahead of the arrow only moves two rims' repaint, 3 to 5
ms, earlier in the same pass: under TCG that stays inside the allowance.

When toffee is saturated (load 12 to 15 on 8 threads, this room's QEMU at a
fifth of the default CPU weight) the guest itself crawls: flicks of 36 to
87 frames for 100 moves, means of 55 to 143 ms, nearly all of it between
one poll of the queue and the next. No placement rule tells that from a
session stalled by its own work; the boot test is not meant to pass there.
