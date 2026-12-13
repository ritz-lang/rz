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
guest can change; one late placement cannot be told from a stall of the
session's own. A session that holds the arrow behind its work makes most
placements late. The boot test therefore passes a 100-move flick with at
most 10 placements over the budget (`FLICK_OVER_ALLOWED` in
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

The `serial` stage of `indium/tools/test_prism_boot.sh` makes the flick.
With desktop 1 showing three rows, `prism_session.py` throws the tablet
between the centres of the top and bottom rows at 20 Hz for 5 s (100
moves, each a focus change), ending on the bottom row. It then requires the
report on COM1, inside the allowance above, and the focus on the pane under
the pointer.

```bash
SKIP_BUILD=1 ACCEL=kvm PRISM_STAGES=serial bash projects/indium/tools/test_prism_boot.sh
SKIP_BUILD=1 ACCEL=tcg PRISM_STAGES=serial bash projects/indium/tools/test_prism_boot.sh
```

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
