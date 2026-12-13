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

The session keeps a `PointerLag`. A placement's latency runs from the last
moment the session knew the input queue empty before the oldest motion not
yet shown, to the moment the arrow is on the frame. Input records carry no
timestamp, so that moment is the bound: a poll that found the queue empty,
a park that ran out, or the start of a park that input ended after 1 ms
(input already waiting ends a park at once). The kernel's scanout flush
comes after the placement and is not counted. A run of motion with no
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
