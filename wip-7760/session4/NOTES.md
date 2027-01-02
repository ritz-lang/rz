# Session 4, 2027-01-02, bc-skronk-tokyo-2, base e39bafff4

#7760 cause 2: `g_vm_lock` (vm/svm.ritz), one global ticket lock. A runner takes it to enter and to leave a vCPU,
VmIpi takes it, and every look of every idle CPU's poll takes it (sched.ritz idle_ready -> vm_runner_step).
FIFO: one waiter whose host thread is descheduled holds up all behind it, with IF off.
Clock row, 8 boots: 42 gaps >= 20 ms; segments that are only that wait cover 83% (median), 38 of 42 fall under 20 ms
without them. Walks row: same shape (30-45 ms out of the guest after an interrupt exit), mark lines lost: judge by A/B.
Apply probe-7760-marks.patch on e39bafff4 and add probe7760.ritz to projects/harland/kernel/src. own.py, lockshare.py read the runs.
Fix planned: vm_runner_step takes no global lock.
