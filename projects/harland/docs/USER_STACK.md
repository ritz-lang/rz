# The user stack

Every process gets one stack, set up at spawn by `user_stack_reserve`
(`kernel/src/syscall/runtime/memory.ritz`), in PML4[255], the top slot of the
user half:

| Range | What |
|---|---|
| `0x7FFFFF7FF000` - `0x7FFFFFFFF000` | the stack: 2048 pages, 8 MiB, reserved as demand pages |
| `0x7FFFFF6FF000` - `0x7FFFFF7FF000` | the guard gap: 256 pages, 1 MiB, never mapped |
| below `0x7FFFFF6FF000` | `USER_MMAP_END`: the mmap region and the driver windows stop here |

## Why 8 MiB, demand-paged

Programs and the compiler are written and tested on Linux, where the main
thread's stack may grow to `RLIMIT_STACK`, 8 MiB by default, and only the
pages it reaches cost memory. A smaller fixed stack runs a program out of
stack on Harland that runs fine at home: ritz1 compiling angelo's tests, sage
and z8 all faulted just below a 2 MiB stack.

Two ways give a program 8 MiB:

- **Reserve 8 MiB of address space, fault pages in on first touch.** The
  stack's pages are demand pages (`mm/vmm.ritz`, "Demand-paged anonymous
  memory"), the same mechanism anonymous mmap uses. A process holds, and its
  job is charged (`memory_mib`), only for the pages its stack has reached.
- **A per-spawn stack size, defaulting to 8 MiB, committed at spawn.** Every
  process would pay 8 MiB of RAM up front, four times the old 2 MiB, and a
  spawn API would need a size nobody yet asks for.

Harland does the first. It costs four page tables (16 KiB) per process and no
frames beyond what the stack uses, so there is no reason to make the size a
per-spawn knob until a program needs more than Linux's default.

## What is committed at spawn

The kernel writes argv, envp and their strings at the top of the stack before
the process runs (`args_layout`, `syscall/runtime/argv.ritz`). A fault there
from the kernel could not be refused cleanly, so `user_stack_reserve` faults
in exactly the pages those writes reach (`args_footprint`) before laying them
out. A spawn whose job is at its memory limit, or a machine with no frame,
fails the spawn with NoMem instead.

## Overflow

Nothing is ever mapped in the guard gap: `USER_MMAP_END` is its base, so no
mmap, hint or `MAP_FIXED`, can reach it. A ring-3 page fault there is the
stack running out, and is reported as such before the process is killed
with 128 + 14:

```
[fault] PID 7: stack overflow, Page Fault (vector 14) at RIP ... CR2 ..., killing the process
```

The gap is 1 MiB, Linux's `stack_guard_gap`, rather than one page: a function
whose frame is larger than a page can step over a one-page guard and land in
whatever is mapped below it.

Tier-1 checks both sides: `deep_stack_child` recurses through 6 MiB of
frames and must be charged for them only once they are touched, and
`stack_overflow_child` recurses without bound and must be killed with the
line above (`tools/test_tier1_boot.sh`, `stack_ok`).
