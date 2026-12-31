# Resume notes (drop this commit before the REAP: `git reset --hard 6c0e2cefa`)

The work is commit 6c0e2cefa on base 5b51c7598. On it:
- smoke [smoke tools-ratchets suite-count ritz1-bootstrap unit pkg:harland pkg:lx] EXIT=0
- the 31 tracked LTP programs pass (ltp31.txt)
- boot suites, run 1 (lx,lx-alpine): 22 of 23; lx/threads failed (clock gap 20.8 ms, limit 20)
- boot suite, run 2 (lx): 13 of 17. Each failure is a timing check, and each passed alone:
  - threads: ready beside a long call, gap 30.5 ms, limit 20
  - disk1: computing beside read late 58%, limit 25, with 0% host steal
  - faults4: step 5, 56 ops beside the loop against 103 asleep, limit 33%
  - hosted: ritzlib test_async_runtime.ritz:342, two sleeps not together

Open: whether these come from the change or the host. a742a58b6 passed 17 of 17.
6c0e2cefa differs from it in pipebuf's inlined `least`, `hold_call`/`end_call`
in lxk.ritz and c6test's row. The base has not been run for these four.

Next: boot suite lx on 6c0e2cefa and on 5b51c7598, several runs each, same
load, one after the other. Same failures on both: REAP and say so. Only on
6c0e2cefa: look at hold_call/end_call first.

mqgen.py writes mq.c, the stop/continue loop (base 71 of 330 bad, fixed 0 of
340): build it with c6test.c's gcc line, put it in place of
projects/lx/guest/c6test in a scratch worktree, run boot suite lx.
chk.c, host.txt and chkrun.sh are the 65-row comparison with Linux.
