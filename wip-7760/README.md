# Uncommitted files of ritz-task-7472 (#7760, #7761), saved 2027-01-01

Backup only: never merge. HEAD is `cdb6dc3a0` (branch `ritz-task-7472-clock`), which is pushed.

- `patches/probe-7760-on-cdb6dc3a0.patch`: the path-walk probe (lxk, l4test), applies on `cdb6dc3a0`.
- `patches/disable-fix-on-cdb6dc3a0.patch`: turns the clock fix off, to show its boot test fails.
- `patches/old-lock-wait-probe-on-15b458705/`: the #7708 lock-wait probe, `git am` on `15b458705`.
- `tools/`: sampler source, `read.py` (the analyser), build scripts. `scripts/`: load and lane scripts.
- `logs.tar.xz`: the boot logs, in `runs/`, and three build logs, in `p7760/`.

Left out: the raw sampler traces (`steal.txt`, 43 MB), images and build trees. Scripts hold
absolute paths of bc-skronk-tokyo. l4test needs musl, amd64 baseline build, not amd64v3.

## Second session (after 10:41Z, on main f3168cc60ff6 + the clock fix)

- `patches/probe-7760-in-place-and-run-loop-*.patch`: both rows probed in their usual place, 6 repeats each, and
  Harland's run loop split into time inside and outside the guest, with exits by kind. Built, never booted.
- `tools/probe.sh` needs `steal.txt` in the new sampler's format (run time and thread state too); older ones don't read.
- `tools/jump.py` is NOT evidence of a clock step: a stall after the clock's own TSC read looks the same to it.
- `results/stat.txt`: 28 wide gaps, every busy vCPU thread ran in each, no single host stall over 12.0 ms.
- `logs-2.tar.xz`: the boots behind it, without the raw sampler traces.

## Third session (12:41Z): start here

- Parent is now `7f66d7003`, the clock fix that boarded train 8 as `77d692cb007d`.
  `patches/probe-7760-in-place-and-run-loop-on-7d8379cbb.patch` still applies on it (`git apply --check`).
- `results/both.txt`: every probed repeat of both rows with fix 1 in, 409 repeats, 101 over 20 ms. `results/stat.txt`
  is an earlier, smaller cut. `tools/read2.py` wrote it from the raw traces.
- `tools/who.py` and `tools/stallshare.py` read only `$TMPDIR/p7760/both.txt`: copy it there and they run on any host.
  `who.py` counts who held the lock. `stallshare.py` gives the most any one vCPU thread was stalled in each wide gap:
  about two thirds of it. That overturns "host stall is not enough" above; see #7760.
