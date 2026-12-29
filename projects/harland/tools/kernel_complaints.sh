#!/bin/bash
# kernel_complaints.sh LOG: fail when a guest's serial log carries a kernel
# line a passing boot never prints, though the session around it can pass:
#
#   [syscall] unknown: N            a program built for another syscall table
#                                   (a stale runtime shim linked into it)
#   [spawn_args] No child process slot
#                                   children dying until the table is full
#   [mbox] full: cpu N              a mailbox ring filled (a kernel bug)
#   [mbox] over credit: cpu N       a mailbox sender past its credit (a bug)
#   [exit] PID N closes its files with interrupts off
#                                   an exit committing whole files with IF
#                                   clear (sys_exit_impl's caller forgot sti)
#
# Prints each such line once, with its count, and exits 1; exits 0 on a
# clean log or a missing one (the caller reports a missing log itself).
COMPLAINT='\[syscall\] unknown: [0-9]+|No child process slot|\[mbox\] full: cpu [0-9]+|\[mbox\] over credit: cpu [0-9]+|\[exit\] PID [0-9]+ closes its files with interrupts off'
log="$1"
[ -f "$log" ] || exit 0
grep -aqE "$COMPLAINT" "$log" || exit 0
grep -aoE "$COMPLAINT" "$log" | sort | uniq -c | head -5
echo "FAIL: the kernel complained on the serial console"
exit 1
