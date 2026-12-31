# ritz-task-7617 state at the drain (bc-skronk, 2026-12-31 23:00Z)

Work branch: origin/ritz-task-7617, wip commits on 7cd55dc3f; squash to one before REAP.

## Done
- c6test epoll: plain Linux 68/68; base 36/68; fixed 68/68 on vmx (1 and 4 vCPUs), svm run PASS.
  Idle Go-shaped loop: 215-297K epoll_pwait/s on base, 11 on fixed, 11 on Linux.
- nettest: 11 new edge rows on a netd ICMP socket. Linux (docker busybox, eth0 on a /16): all 11 ok.
  test_lx_linux_boot STAGES=install,net: fixed PASS 58/58, mutant 57/58.
- Mutants (mutants.patch): each of the five parts was caught by a row.
- ./rz test lx --compiler ritz1: 104/104 files. /ritz-review on my own diff: ACCEPT. c"" 0 added, 0 removed.
- Suite lx-alpine: rc 0. Suite lx: 15 of 17. `threads` (clock beside lock gap, limit 20 ms) fails on the
  base image too, 3 of 3 runs each. `hosted` failed once in the suite and passed alone, and passed in every
  comparison run that reported (new2 has no result: its run was cut or never started; not looked into).
- epoll4's 26 s: cross-vCPU wakes cost about 6-13 ms here on both images (pipe ping-pong 14.9 s per 1000 on each).

## terraform: NO valid guest count with a real project yet
- Every guest `init` before tf4 ran in a directory with no main.tf (`mkdir -p /abs` bug below), so tf, tf2 and
  tf3 numbers are for an EMPTY directory. "netplain 30 s / 19 s / 14 s" are empty-directory runs too.
- tf4 (real project, mirror, no strace): the first step did not finish in 640 s on base NOR on fixed. Cause
  unknown. The 1.8 GB guest, the 178 MB zip and the slow nested host are guesses only. #7533 has run init: compare.
- Plain Linux, real project over the network: strace -c epoll_pwait 3520 and 3671 (a -ttt run: 3735), epoll_ctl
  216 of which 150 EPERM, 1 epoll instance, ENOSPC 0, about 790-860 SIGURG. From the mirror: 645 and 1131 epoll_pwait.
  Watches open at once: a handful, read off the first 30 epoll_ctl lines, not counted.

## SIGURG (DO 3): open
- Not gone with fix 1. Empty-directory `strace -c -f terraform init`: some runs 13-21 s with 66-195 tgkill, others
  9-13K tgkill (194-205 s where timed), on base and on fixed alike.
- tgkill and rt_sigreturn counts agree in those runs, so no sign of double delivery. Wrong thread / late: not checked.
- The rate (about 65/s) is near Linux's under strace (54/s); what differs is how long the run lasts. In the long runs
  futex is 33-51K calls, nearly all errors. Which errno, and why: unknown.
- 12 traced runs (-ttt: 4 filtered on base, 4 full on each image) did not reproduce it; only -c did (4 of 8 or so).
  Untested idea: Go's stop-the-world loop (100 us notetsleep, then preemptall) keeps interrupting a thread that never
  gets on. Next: -e raw=all to a file, looped until a long run.

## Other findings
- lx: mkdir("/") as a normal user gives EACCES, Linux EEXIST, so busybox `mkdir -p /abs/path` fails. linux_mkdirat
  asks creatable() before it asks whether the name exists. No open ticket matched "mkdir"; not filed yet.

## Rebuild the bench
git worktree add --detach $TMPDIR/w_base 7cd55dc3f (and w_new at the branch); python3 h/patch.py TREE; commit;
PROFILE=release bash projects/indium/tools/build_os.sh ritz1; ./rz build authd --compiler ritz1; h/tf.sh TREE OUT.
bench/ also needs terraform 1.17.3, aws.zip (provider 6.75.0) and st.tar: a dir `st` with strace, ld-musl and its libs
from Alpine v3.25 packages (strace, libelf/libdw, musl-fts, xz-libs, zstd-libs, zlib, libbz2, musl).
Scripts name /home/aaron/dev/ritz-lang/rz-task-7617. The OS manifest check refuses a tree edited after its build.

## Left
terraform counts (base, fixed), SIGURG cause, #7533 figures, file the mkdir ticket, squash, smoke +pkg:lx, REAP.
