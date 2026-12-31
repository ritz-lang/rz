Scratch of room ritz-task-7455. DROP THIS COMMIT BEFORE THE REAP:
git reset --hard f740a1d0c4036fe42c45234165104dbdd66c81d8   (the finished, squashed change)

State: code, tests, docs done. Reviewed (/ritz-review: ACCEPT) before the gate
change; the gate change (SaveGate, proc_wake_first, waitq_park_for, pool_glue)
has not been reviewed or mutation-checked.
Not run on f740a1d0c4036fe42c45234165104dbdd66c81d8: the smoke plan, the tier-1 boot, the REFERENCE=1 self-build.
The last smoke run (older commit) failed only pytest module lists and the
tools test cap; both fixed and re-run by file, not as whole suites.
Next: 1. /ritz-review of the gate change and its mutations. 2. build_os.sh ritz1,
test_tier1_boot.sh kvm, test_selfbuild_boot.sh. 3. smoke-plan.sh run (detached;
over 40 min on a loaded host). 4. push, REAP to rz.
Scripts use $TMPDIR; mut.py is the host mutation list (10 of 10 killed).
For the REAP: 0 c"" added; compiler bug seen, not filed: span_from_vec(@a.b.c)
inside "{...}" emits an undefined %Span$T, and rllvm says "a named type has no
definition"; AGAST was mostly down (503).
