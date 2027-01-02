# Harland SMP at scale: no special CPU

Status: direction agreed (Aaron, 2026-12-27). It replaces the BSP-owner
model of [SMP_USER.md](SMP_USER.md) section 2 for everything except what
that document still records as history. Where the two disagree, this one
wins, and SMP_USER.md is amended when each phase lands.

Related: milestone #6520 (build throughput), the storage milestone #7143
([STORAGE_SERVICE.md](STORAGE_SERVICE.md)), [SYSTEM.md](SYSTEM.md).

## 1. The problem, measured

On a 16-CPU KVM guest running six Adele agents (kernel
1.0.0-dev+e1a01832119c, with #7037's batch class), the build load was
about 45 compilers (`ritz1`, `rllvm`, `rld`) from five concurrent `rz test`
and gate runs. Each `rz` runs at the default `-j` of the CPU count.

| CPU | busy (5-10 s samples) | busy since boot | forwards/s |
|---|---|---|---|
| 0 (BSP) | 89-91% | 57% | serves them |
| 1 | ~31% | | ~1,100 |
| 2-15 | 1-7% | 3-9% | up to ~100 |

The compilers are class `batch` with their home on an AP, yet
`/sys/proc/<pid>/cpu` reads 0: they spend their time on the BSP, inside
forwarded system calls. A compile makes about 1,000-1,600 system calls,
roughly a third of them forwarded, for 0.1-0.2 s of CPU time. Each forward
costs two IPIs, two switches and two CR3 loads, about 13 us
(STORAGE_SERVICE.md section 1.3), and while it waits, the AP has nothing
else to run. The result is fifteen idle CPUs queued behind one.

The six-job boot below measured part of that again and part of it not:
CPU 0 is still close to saturated, but forwards were 3.7% of calls, not
a third, and CPUs 2-15 were 35-56% busy, so "CPUs 2-15 idle" no longer
holds.

#6520 removed the worst individual causes: Lstat probes, the record cache,
pool reads on an AP, shared ELF pages and the batch class. The shape of the
problem remains, because it is the design.

### One fresh self-build, measured with the counters

`tools/test_selfbuild_boot.sh` with `REFERENCE=0` builds `ritz1.harland`
once in the guest, from cold, and prints the build's window as
`/bin/fwdrate` reports one ([TRACING.md](TRACING.md) "Forwarded calls").
Kernel 80d384c91 on train base 55d4d5a451d7, KVM, the host otherwise
quiet but for Aaron's VM:

| Run | calls | forwarded | per 1,000 calls | CPU 0 busy | CPU 0 share of all busy time |
|---|---|---|---|---|---|
| `-smp 16`, 1 | 2,146,507 | 73,627 | 34 | 63.0% | 7.3% |
| `-smp 16`, 2 | 2,146,415 | 73,583 | 34 | 63.6% | 7.4% |
| `-smp 4` | 2,150,047 | 71,953 | 33 | 20.6% | 7.4% |

Open and Read make 88% of the forwards between them: 92% of Opens and
20% of Reads are forwarded. In the `-smp 16` runs CPU 1 forwards about
three times as much as any other AP.

Opening the shipped image's files on the caller (`fs_open_image`) took the
same build at `-smp 16` from 30,929 forwarded Opens to 24,747, and the time
in forwards from 7.2 s to 5.6 s (one boot of each).

What this does and does not show:

- In one build of one binary CPU 0 is not overloaded: its share is close
  to the fair 1/16 (6.25%) and far from the 89-91% busy above.
- It does not cover the six-agent load above; the six-job boot below
  does.
- A low busy share does not show that waiting for a forward is cheap: the
  caller's AP waits whether or not CPU 0 is busy.
- The windows are short (9-21 s). The host's load was read every 30 s,
  so the two `-smp 16` boots have start and end readings only (6.40 to
  8.19 and 6.37 to 6.75); no other room's work ran beside any of the
  three.
- The longest-stretch figures of these runs are since boot, not since the
  window opened, and every AP's included its idle time from bring-up to
  its first process (section 4.7). They are not reported here.

### Six `rz` jobs at once, measured with the counters

`tools/test_selfbuild_boot.sh` with `LOAD=tools/load_jobs/six.txt` runs
six `rz` jobs at once at the default `-j`, two of them `rz test`, each in
a full copy of the tree of its own. The copies are the same bytes, so
the pool shares their source blobs, as the agents' worktrees of nearly
one commit did. Unlike the load above as far as it is recorded, each job
has its own empty `RITZ_CACHE_DIR`: whether the six agents shared one
artifact cache was not recorded. The jobs' output goes to pipes the
harness drains, as an agent's shell does. The window is from the start
until the first job exits, all six running. Kernel be077b850 on train
base 55d4d5a451d7, 16 vCPUs, 12 GiB; all six jobs exited 0:

| | the six-agent load above | six jobs, first window |
|---|---|---|
| window | 5-10 s samples | 33.1 s |
| CPU 0 busy | 89-91% | 87.5% |
| CPU 1 busy | ~31% | 54.7% |
| CPUs 2-15 busy | 1-7% | 34.5-55.7% |
| CPU 0 share of all busy time | | 11.7% |
| calls forwarded | about a third | 3.7% (290,964 of 7,800,142) |
| compilers at once, peak / mean | about 45 | 96 / 47.4 |

What CPU 0 served, by calls (the counters count calls, not time):

- Open is 42.5% of the forwards and 96% of Opens are forwarded; 83% of the
  forwarded Opens took the pool branch. Read is 27.3% of the forwards
  (14% of Reads); 84% of the forwarded Reads and Writes named a pool
  file and about 16% a pipe.
- CPU 0 ran 62,863 stretches over the 100 us budget in the window, the
  other CPUs 262-524 each; its longest were 51.2 ms or more, the last of
  them in `mkdirat`. Steal was 0.15-0.4% of each vCPU's window.
- The observer (the harness's own reads of `/sys`) made 17,487 of the
  forwards, 6%.

Caveats: the window is 33 s, under the 45 s asked for; two host load
samples (2 s apart) were just over 4 CPUs busy outside the boot, from a
desktop file indexer and a browser beside it. A first six-job boot with
shorter jobs (15.4 s window) read 84.6% and 3.8%.

Where CPU 0's time goes, from `/sys/cpu/<n>/time` ([TRACING.md](TRACING.md)
"Forwarded calls"), in one more boot of the same six jobs on the same
train base: a 37.1 s first window, CPU 0 87.3% busy, 3.9% of calls
forwarded, no host load sample over the limit, and no busy time left
unaccounted on any CPU. Of CPU 0's busy time:

| | share of CPU 0 busy | per forward |
|---|---|---|
| serving forwarded calls | 80.7% | |
| Open | 44.3% | 112 us |
| Write | 12.5% | 323 us |
| Read | 5.2% | 21 us |
| Close | 4.3% | 60 us |
| Exit | 4.1% | 501 us |
| Rename, Lstat, Stat, Unlink, mkdirat | 8.0% | 44-169 us |
| its own processes' user time | 10.3% | |
| its own processes' calls | 6.3% | |
| interrupts and exceptions | 2.4% | |

Pool files hold most of it. Weighting Open, Read, Write and Close by how
many of each call's forwards named the pool gives 53% of CPU 0's busy
time. The path calls above, which name the pool too but carry no fd kind,
would add up to 8% more. The weighting assumes a pool forward costs what
any other forward of the same call costs; the counters can't check that.
Pipes are about 4%. CPU 0's longest stretch, 51.2 ms, was a forwarded
`mkdirat`. Open (112 us, 44%) is the first target, then Write (323 us).

A pool Open for reading walked its path through the pool's B-tree three
times, entered the save gate five times and copied the whole file, up to
128 KiB, for that fd alone. It now makes one walk under one hold of the
gate, and the copy it takes is shared by every later open of the file until
the file changes ([SMP_USER.md](SMP_USER.md) "Pool files"). An open that
finds the path and the copy runs on the calling CPU. One `-smp 16`
self-build (`tools/test_scaling_boot.sh`) each way, on the same host at a
load average of about 40 on 96 CPUs:

| | a copy per fd | shared copies |
|---|---|---|
| Opens forwarded, of 35,000 | 25,840 | 6,688 |
| of those, pool files | 23,529 | 4,583 |
| CPU 0's time in forwarded Opens | 2.58 s | 0.37 s |
| per forwarded Open | 100 us | 56 us |
| forwards per 1,000 calls | 32.0 | 23.7 |
| CPU 0 share of all busy time | 8.7% | 4.9% |

The same change under the six-job load above, one boot each way on that
host, in the first window:

| | a copy per fd | shared copies |
|---|---|---|
| the first job done after | 39.8 s | 28.1 s |
| calls forwarded | 342,499 | 258,672 |
| of those, pool Opens | 133,430 | 66,029 |
| CPU 0's time in forwarded Opens | 16.6 s | 6.0 s |
| CPU 0 busy | 84.9% | 80.2% |
| CPU 0 share of all busy time | 15.9% | 11.7% |

In each boot the `audio` job ended with its `test_sec_vorbis` failing, after
the first window closed. So six jobs still keep CPU 0 busy. Four times the
room for copies left 54,295 pool Opens to forward, and four times the kept
paths 63,817: neither size is what holds the rest, which are creates,
truncating opens, a file's first open and the first after a change.

Write is now CPU 0's largest forwarded call (28% of its forward time, 274 us
each). It enters the gate once already; the cost is its bytes'. On the host,
three quarters of the instructions of a 128 KiB `Volume.write_at` are the
record's BLAKE3 hash, and most of the rest copies and zeroes its buffers. So
Write leaves CPU 0 only when another CPU hashes the records: section 4.5.

## 2. Why the BSP-owner model was chosen

SMP_USER.md (#4874, 2026-11-27) put user processes on the APs with these
aims:

- **Latency isolation, not throughput.** The driver was netd on a dedicated
  core. A few pinned services needed their own CPU; nobody expected
  dozens of compilers.
- **Keep the single-CPU reasoning.** Every structure that had been safe
  "because there is one CPU" stayed safe by staying on one CPU: the kernel
  heap, the process table, channels, pipes, ptys, shm, cap grants, the
  `/home` pool and block device, and RAM-tree writes. No locks had to be
  designed.
- **Deadlock freedom by construction.** Only the BSP waits for another
  CPU's answer, so no cycle of waits can form.
- **Small numbers.** `MAX_PROCS` was 8, so a mailbox of MAX_PROCS+2 slots
  could never fill.

That was the right first step, and it is the wrong destination. The
assumptions no longer hold:

- `MAX_PROCS` is 512 (proc/table.ritz) but `MBOX_SLOTS` was 64, so the
  "never full" argument was void and `[mbox] full` was seen. Mailboxes
  are now sized by credit (section 4.4).
- The heap belongs to the BSP and has no lock (mm/heap.ritz), so **any
  system call that allocates must forward.** It is not what forwards Open
  and Read, the calls behind most of a build's forwards (section 1). An
  Open that only reads a file of the shipped image runs on its caller
  (`fs_open_image`, fs/syscall.ritz). Any other forwards because of what
  it touches: `sys_open_view` (fs/syscall.ritz) resolves and holds
  a runtime-tree path's blob in the BSP's namespace
  (`namespace_resolve`, `namespace_hold`, `kfs_persist_create` for a
  create), and opens a durable path in the BSP's pool (`fs_open_pool`).
  A Read is forwarded (syscall/callsite.ritz, `fs_read_is_local`) when its
  fd is not a file (a pipe, a pty, the console) or is a pool file whose fd
  holds no current copy. A per-CPU heap alone makes almost none of those
  local.
- The workload is now many build processes per agent across many agents,
  which is a throughput load and the reverse of the workload the model
  was designed for.
- New work inherited the model: ST8's Clean, Evict, Revoke and reclaim
  (STORAGE_SERVICE.md section 4.2, rule 3) were written to run on the boot
  CPU, and have since moved off it (4.4).

## 3. Principles

1. **No special CPU.** After boot, the BSP is a CPU like the others. Any
   work that can run only on CPU 0 is a bug against this document, except
   for a short list of device interrupts until they are routed to other
   CPUs.
2. **Every object has an owner or a lock.** An object is owned by one CPU
   (per-CPU data, found without a lock), or it is a leaf-locked object any
   CPU may touch (one lock, held briefly, never while waiting), or it is
   read-mostly and published with epoch-based reclamation. "It lives on the
   BSP" stops being an answer.
3. **A system call runs where its caller is.** Forwarding becomes the
   exception, used when the caller needs state another CPU owns, and the
   request goes to that owner, which is not always CPU 0.
4. **Waiting is allowed anywhere, under one rule** (section 4.4).
5. **Bounded non-preemptible work.** No kernel path holds a CPU for longer
   than a fixed budget without a point where it can switch.
6. **Measured, then ratcheted.** Each phase lands with a number, and CI
   keeps the number from going back (section 4.9).

## 4. The pillars

### 4.1 Per-CPU kernel heap (the keystone)

The kernel heap (`mm/heap.ritz`) serves every CPU from a 512 GiB window at
PML4[258], split into three bands (`mm/heap_layout.ritz`): a 1 GiB slab
sub-window for each CPU index, a first-fit arena (`g_arena`), and large
blocks of 1 MiB and up (`g_large`). Freed pages go back at the BSP's drain
(`mm/heap_return.ritz`).

It is **not** a fixed carve-out of RAM per CPU. Memory stays global and
elastic, and only the fast path is per CPU:

- **Pages:** the physical memory manager already keeps per-CPU frame
  caches (SMP_USER.md "Per-CPU frame caches") and stays the one source of
  pages.
- **Size classes:** small allocations (up to 32 KiB, for example) come
  from per-CPU slabs for each class: a CPU's current slab plus a magazine
  of free objects, in the style of SLUB and mimalloc. Allocating from the
  CPU's own slab takes no lock and no atomic. An empty magazine takes a
  partial slab from the class's shared depot (one lock) or new pages from
  the PMM.
- **Frees from another CPU** push the object onto its slab's remote-free
  list with one atomic. The owner takes the whole list the next time it
  allocates from that slab. A free never waits.
- **Large blocks** (from 128 KiB) take pages directly, as now. They are
  mapped in the window and freed by any CPU under the VRange lock.
- **Return:** fully empty slabs above a per-CPU high-water mark go back to
  the PMM, so a burst on one CPU does not pin memory there for good.
- **Address tells slab:** the first 256 GiB of the 512 GiB window are split
  into per-CPU sub-windows (1 GiB for each of `MAX_CPUS`), where each CPU
  makes its slabs without a shared lock. A CPU whose sub-window is full
  takes its small blocks from the arena, and a free tells the two apart by
  the address. A slab is aligned to its size, so a free finds
  the slab from the pointer by rounding down, and reads the owning CPU
  from the slab's head. The owner is kept there rather than implied by the
  sub-window because a partial slab can move through the depot to another
  CPU. Only the owner can make the field name itself or stop naming
  itself, so a CPU that reads its own number there owns the slab. The
  code is `mm/slab.ritz`.
- **Userspace too:** ritzlib's malloc takes its slabs from the kernel heap
  on the kernel side, and its user-side allocator gets the same per-thread
  shape when threads exist (section 4.8).

When this lands, "it allocates" stops being a reason to forward. Every
row of the `SYS_LOCAL` allowlist (syscall/runtime/entry.ritz ~370-419)
gets reviewed again, and most calls that were forwarded only to reach the
heap become local.

#### How much memory the kernel needs

On this guest `/sys/mem` reports heap_used at 486 MiB out of 10 GiB. The
kernel's own structures are small. For each process: a kernel stack, page
tables, the fd table, the cap table and the SIMD area, from tens of KiB up
to about 100 KiB. For each CPU: run queue, mailbox, frame cache and
magazines, a few hundred KiB. A thousand processes come to roughly 100 MiB.
Linux's slab use is typically tens to hundreds of MB, most of it dentry and
inode caches.

Most of the 486 MiB is file data kept in the heap: RAM-tree blobs (/tmp,
/run, /etc, /boot), shared copies of pool files (16 MiB in all at most), goliath
caches and the node arena. That data belongs in memory objects and the page
cache (ST8 and ST9 of #7143), which take frames from the PMM and give them
back under pressure. It does not belong in the kernel heap. A measurement
card splits heap_used by use so this can be confirmed.

#### What a CPU costs

`.bss` and the tables the boot sizes by the CPU count come to 4.46 MiB at 1
CPU, 5.04 MiB at 16 and 48.46 MiB at 256, besides each AP's stacks. For each
CPU that is 16 KiB of PCID generations, 14 KiB of slab lists, 64 bytes of
steal time and, past 16 CPUs, 1 KiB of log ring. The mailboxes take 580 bytes
for each pair of CPUs: 145 KiB at 16 CPUs, 36 MiB at 256.

A kernel-half TLB shootdown asks every other CPU and waits for all of them.
The boot times it (`[tlb] shootdown of N CPUs: T ns`, the mean of 16). In KVM
guests on shared hosts, whose idle vCPUs must first be woken:

| Other CPUs | Time |
|---|---|
| 3 | 12 to 17 µs |
| 15 | 109 µs |
| 63 | 8.0 ms |
| 95 | 1.2 ms |
| 127 | 10.8 ms |
| 191 | 0.8 to 18.6 ms |
| 255 (on 192 real CPUs) | 1.7 to 39 ms |
| 255 (on 96 real CPUs) | 1.2 to 182 ms |

The spread past 63 is the host waking vCPUs, so these bound the cost and do
not show how it grows.

### 4.2 Pipes, ptys and channels as objects any CPU may touch

Each is an object with its own leaf lock (SMP_USER.md section 2, "The leaf
locks"), and its calls run on the caller's CPU:

- A **pipe** is a ring with a leaf lock: a writer and a reader on
  different CPUs wake each other through the atomic wakes of SMP_USER.md
  section 4. Each side writes its own count, so a side with one fd takes no
  lock, and one with several takes that side's.
- A **pty** follows the same rule. Line discipline runs under the pty's
  lock, on the writer's CPU.
- **Channels** are objects on the kernel heap, found through the caller's
  cap table, with leaf locks. There is no fixed table: the limit is memory
  and a quota of 256 per process that makes them.
- **shm** regions are refcounted objects, their rows under one leaf lock.
  Mapping one is an address-space change on the mapper's own CPU, and
  unmapping uses owner-side unmap (SMP_USER.md section 3).

Dropping a capability's last handle still ends on the BSP (`after_drop`), so
IpcClose, CapClose and CapRevoke forward.

`storeprobe`'s `pipe-pingpong` row (one byte to another CPU and back, KVM,
4 CPUs, a host under load) had a median of 41.2 µs with pipe calls forwarded
and has 11.3 µs without; 20,000 round trips forwarded 42,002 calls and now
forward none.

### 4.3 Process lifecycle off the BSP

- **Pids** come from per-CPU ranges, refilled in batches from a global
  counter, so allocating one takes no lock.
- **Proc slots** are sharded: the table becomes a slab of proc objects,
  and a pid-to-proc map (radix, read under epoch) replaces the scan.
- **Spawn** runs on the CPU chosen for the child's home: it loads the
  image (shared ELF pages, #7041), builds the address space and links the
  child to its parent with one atomic publish. The parent's CPU forwards
  to the child's home only when they differ, and SPAWN_BATCH (#6524)
  spreads a batch across homes.
- **Exit and teardown** run on the process's home: unmapping, freeing
  frames into that CPU's cache and closing fds (each close goes to the
  object's lock, never to CPU 0).
- **Wait** parks the parent on its own CPU and is woken through the atomic
  wakes. Reaping takes the child's lock, not the BSP.

### 4.4 A general cross-CPU wait rule

This replaces "only the BSP waits":

> A CPU may wait for another CPU's answer only in a loop that, on every
> turn, serves every **non-blocking** request kind addressed to it (unmap,
> protect, flush, cap insert and revoke, wake, steal), and holds no lock.
> A request handler never waits.

The deadlock argument: handlers never wait, and every waiting CPU keeps
running handlers, so every request is answered in bounded time, whatever
cycle the waiters form.

The host model (`test_smp_proto.ritz`, `case_wait`) checks this under
every interleaving before any kernel code relies on it. Two CPUs wait on
each other, three wait in a ring, and three each wait on both others. Each
handler takes a leaf lock for its edit. Every run ends with each wait over
and no request left unanswered. Each part of the rule has a mutation that
turns it red (a final state with a CPU still waiting):

- **A wait that sets owner edits aside for later.** This is sound while
  only one CPU waits, and for two CPUs that ask each other only for
  flushes, which every wait answers. Two CPUs that ask each other for
  owner edits deadlock, and so does the BSP's CALL against an edit wait.
- **A wait that answers nothing** deadlocks even on flushes.
- **A lock held across the wait** deadlocks with one waiter, because the
  CPU that must answer spins on it.
- **A handler that waits** deadlocks two mutual waiters.

In the kernel the rule is one wait primitive, `mbox_wait` (SMP_USER.md
section 2, "No deadlock"). Every reply wait goes through it. Requests have
levels: flush, edit, and safe point (CALL, NET_PUBLISH). A wait serves
every request up to the level of the reply it waits for and keeps the
rest for the drain. So a flush wait inside a kfree never edits owner state
under the code it interrupted, and a CALL, which may wait in its callee,
runs only at a safe point. The model's `case_levels` checks the mix, and
shows that two CPUs CALLing each other deadlock, which is why only the BSP
sends CALL. An edit whose process moved off the CPU before it was served
is answered `MBOX_MOVED` and sent again where the process is now. From
that reply on, no CPU moves the process until the edit is served
(`EditChase`, `mbox_settle_chases`), so the chase ends within three posts
(`case_chase`).

Mailbox sizing changes with it, and has: the MAX_PROCS+2 bound is replaced
by credit. Each sender holds at most `MBOX_CREDIT` (8) messages in any one
CPU's ring, charged at the post and refunded at the take, so a ring of
`MBOX_CREDIT` slots per CPU the machine has cannot fill. The rings of all
CPUs grow with the square of their number (9 KiB at 4 CPUs, 36 MiB at 256),
so they come from the heap once the MADT is read (`cpu_storage.ritz`). FORWARD and RETURN are wakes,
not work: the move is published in the process's `on` word, so a sender
with a wake still in the ring posts no second one, and many processes on
one CPU moving at once cost one slot. A post past its credit is a bug that
logs `[mbox] over credit` with the sender's name and stops the kernel, not
a silent retry. `test_smp_proto.ritz`'s moves case checks the wake under
TSO; `test_mbox.ritz` checks the credit.

Under this rule ST8's rounds (rule 3) run on the CPU of whoever asks: the
pager for Clean and Evict, the CPU that is short of frames for reclaim, and
the revoker for Revoke. The object's lock and its round mark
(`object_round_begin`) serialize two rounds on one object. One CPU reclaims
mapped pages at a time, machine-wide; one per NUMA node or CPU group is for
when there is one to measure.

### 4.5 Storage that scales out

goliathd is one process with one thread serving every pool
(STORAGE_SERVICE.md section 3.1). Cached reads already avoid it through
memory objects. Opens, metadata, writes and commits all go through it.
Three possible shapes, to be decided:

- **(a) Sharded by dataset:** one goliathd instance per dataset (each
  agent's `/home/<agent>` its own dataset), with the pool's space map and
  commit ordering coordinated by a pool owner.
- **(b) Pool owner plus workers:** one service, N worker processes on
  different CPUs; metadata trees locked per dataset; commits batched by
  the owner.
- **(c) Both:** workers first, then shards when one pool owner saturates.

The RAM tree (/tmp, /run, /etc) is read on epochs: lookups take no lock on
any CPU, a change disturbs only walks through its own directory, and freed
nodes wait for the reads under way (`SMP_USER.md` §2, "Reading the runtime
tree"). Still to come: its writers off the BSP, each taking a per-directory
lock. Its file data moves to memory objects
(section 4.1).

### 4.6 Per-CPU run queues, work stealing and migration

Pinning (SMP_USER.md decision 1) is a preference for batch work and a rule for
the rest: a batch process may change its home, an interactive one or a service
(Prism, netd) never does.

- **A run queue per CPU** (`kernel/src/proc/runq.ritz`): one bit per process
  slot, a superset of the processes that can run there. A slot is added after
  its state word and `on` say it can run on that CPU and before the kick for
  it. The pick reads the queue instead of the table, with the classes, job
  shares and patience it had, and takes out a slot it finds not runnable:
  remove, look again, put it back if it became runnable meanwhile.
- **Only the CPU a process is on moves it**, at a safe point
  (`sched_user_safe_point`) or a tick over user code, so no claim is raced
  for. An idle CPU announces itself idle, then asks the CPU with the most
  batch work waiting for some (`proc_ask_for_work`): a pick request and its
  kick. Nobody takes from another CPU's queue.
- **What may move** is a batch process that waits at home on its way to user
  code (`ExecContext.at_user`) or has not run yet. One preempted or woken
  inside a system call stays until it next returns to user code, since that
  code may hold what is its CPU's, unless the call said it sleeps holding
  nothing of its CPU (`proc_set_at_user` around the wait: `StoreRingWait`
  does). So does one an edit of its rows is chasing.
- **A wake behind a busy CPU is given away at once** while another CPU is idle
  and would run batch work (`proc_seek_work`): the wake asks the busy CPU to
  pick again, and its safe point hands the process over. An idle CPU asks only
  when it goes idle, so without this a process that wakes later waits for the
  busy CPU's next tick.
- **Where it goes** (`proc/share_work.ritz pick_taker`): to the lowest idle
  CPU, one a service holds only when no other is idle. With none idle, to the
  CPU where the fewest batch processes wait, if two fewer wait there than
  here. Never the BSP, which batch work leaves to the desktop, nor an isolated
  CPU.
- **The move** is a store of the new home, then of `on`, then the other CPU's
  queue bit and its kick. SIMD state is the process's own and PCID marks are per
  CPU, so nothing else follows it but a cold cache.
- **Spawn placement** stays least-loaded. Its count, the runnable processes
  homed on a CPU, has every queued batch process in it.

A batch process's home is a hint to anyone but the CPU it is on:
`/sys/proc/<pid>/home` may change between two reads.

Measured on a 96-CPU host, 16 guest CPUs, `rz build -j 16` of ritz1 with an
interactive process painting 60 frames a second on CPU 0
(`FRAMES=1 tools/test_selfbuild_boot.sh`):

| | Build, mean (range) | Idlest-busiest AP | Frames late, mean | Slowest frame | Missed |
|---|---|---|---|---|---|
| Pinned | 8.17 s (7.76-8.49) | 4%-64% | 957-1052 us | 20.6 ms | 6 of 5,373 |
| Shared | 7.83 s (7.68-7.96) | 30%-51% | 969-1050 us | 20.6 ms | 4 of 5,151 |

11 boots of each, in turn; the AP column is the mean over the boots. Frame pace is
the same: the painting process stays on CPU 0, and no batch work joins it
there. A frame counts as late from its time, and its wait is a poll in whole
milliseconds, so up to 1 ms of each mean is rounding.

Without the frames, the two kernels booted in turn, mean build time:

| Guest CPUs | Pinned | Shared | Boots of each |
|---|---|---|---|
| 16 | 7.24 s | 6.98 s | 5 |
| 8 | 9.19 s | 9.14 s | 5 |
| 4 | 17.11 s | 17.06 s | 4 |

Sharing helps where there are about as many CPUs as jobs and some run dry.
With more jobs than CPUs every CPU has work anyway, and it costs nothing.

### 4.7 Bounded non-preemptible work

The kernel is not preemptible, so long paths stall a CPU: exec copies,
teardown of a large address space, a goliath commit or check, hashing a
128 KiB record (about 9.5 ms under TCG, #7311). Each is cut into chunks of
at most a fixed budget (100 us on hardware) with a switch point between
chunks. A per-CPU `/sys` counter records the longest non-preemptible
stretch and its call site, and the ratchet (section 4.9) holds it.

As built: `sched_switch_point` (`kernel/src/proc/sched.ritz`) ends the
stretch once it has used a quarter of the budget. Another process runs there
by the rule for user code: when a tick or a wake asked for a pick, or the
mailbox brought a process of a better class. Its equals wait for the tick.
Yielding to them too made the 16-CPU build 23% slower (9.1-9.5 s against
7.4-8.1 s): CPU 0 switched twice as often, and every forwarded call ended
later. A point does nothing with interrupts off or with no current process.
The kernel calls it between the
page batches of a teardown, an munmap and an mmap, the pages and relocations
of an exec, and the copies around a disk transfer; goliath calls it through a
hook (`goliath/src/switch_point.ritz`) at each tree level, node write, 16 KiB
of a hash or cipher, and 8 KiB of a record's zero scan. A process may be
switched out at any of them, so what it holds across one must be its own or
counted: an exec holds its program's image, and an exiting process leaves its
page table before freeing it.

A pool's holder now lets others run while it holds the save gate
(`fs/save_gate.ritz SaveGate`), so a release wakes one waiter, and no second
until that one has looked. When a release and every device interrupt woke
them all, each switch point ran the whole crowd for nothing: six `rz` jobs
at once put CPU 0 through 17.6 million stretches in 98 s.

The `-j 16` self-build of `ritz1` at 16 CPUs, five boots each way in turn, on
a host at a load average of 110-140 (2.24 million system calls a build):

| | before | after |
|---|---|---|
| CPU 0's stretches over 100 us | 10,129-14,241 | 110-146 |
| CPU 0's longest, its bucket | 12.8-25.6 ms | 3.2-6.4 ms |
| CPU 0's share of all busy time | 9.4-9.8% | 9.4-9.7% |
| the build | 7.1-7.7 s | 7.1-8.3 s |

The "after" build's own output is kept in memory until it ends, not printed:
a console line costs about 1 ms of emulated port writes. Before, that output
was in the counts.

Six `rz` jobs at once, three boots each way in turn on the same host:

| | before | after |
|---|---|---|
| CPU 0's stretches over 100 us, first window | 44,751-58,557 | 860-1,367 |
| the first job done after | 34-40 s | 38-43 s |
| all six done after | 66-74 s | 70-79 s |

The jobs may end a little later; three boots do not settle it.

The budget is not met everywhere, and these runs do not show what hardware
would do. What stays over it is mostly interrupts and page faults, which this
work did not cut. Of 99 samples taken inside an interrupt handler, 88 were in
the `wrmsr` that sets the local APIC timer, a VM exit here. The page faults
were not traced to a cause.

The stretches of several ms in Write were a pool's group commit, made by the
write that fills the intent log to its 16 MiB limit. It zeroed and freed every
record of the log in one piece (3-5 ms), and the tree nodes the group replaced
in another (up to 1.6 ms). Each has a switch point after every record and every
node now. On a host at a load average of 16-34, boots each way in turn, steal
under 0.1% in the self-builds:

| CPU 0 | before | after |
|---|---|---|
| `-j 16` self-build, five boots: stretches of 0.8 ms or more | 11 in each | 0 |
| its longest Write since boot | 4.3-4.7 ms | 0.41-0.74 ms |
| the build | 7.2-8.0 s | 7.1-7.7 s |
| six `rz` jobs, first window, two boots: stretches of 3.2 ms or more | 27, 30 | 0, 0 |
| its longest Write since boot | 5.4, 5.8 ms | 0.75, 0.78 ms |
| the first job done after | 34.1, 34.4 s | 35.2, 36.2 s |

Two boots do not say whether the six jobs end later.

Unlink, Link, Unlinkat and Openat each held CPU 0 for 1.4-3.3 ms in that load,
once a boot. A change to a hard-linked file in the RAM tree read every entry
of the tree twice, 18,133 of them, to count the file's names and then to edit
them, and the first file identity given out read every stored directory. The
RAM tree has no gate, so a switch point there would let another change in
halfway. Instead each directory records whether a linked file may be in it or
below it, the walk passes over the rest, and the store keeps the largest
identity it has held (`goliath/src/namespace.ritz`). Three boots each way in
turn, at a load average of 27-40:

| CPU 0, six `rz` jobs | before | after |
|---|---|---|
| its longest Unlink | 2.5-2.7 ms | 0.20-0.23 ms |
| its longest Link | 2.9-3.3 ms | at most 0.11 ms |
| stretches of 0.8 ms or more, first window | 4-5 | 0 |
| the first job done after | 35.2-36.5 s | 34.5-36.0 s |

One Ftruncate a boot held CPU 0 for 37 ms in that load. A test grows an empty
file to 64 MiB, and for a file whose commits replace it whole the kernel made
the new file, zeroed it byte by byte and then copied it into the blob store,
in one piece: in a boot with that job alone, 1.2 ms to map the pages, 15.9 ms
to zero them and 4.9 ms to commit. Now it is made once, in memory nothing else
can reach, with a switch point after every 64 pages mapped and every 64 KiB
zeroed, and the store keeps that memory as the file. What another process did
to the file meanwhile is looked at after the last of them
(`kernel/src/fs/whole_resize.ritz`). Three boots each way in turn, at a load
average of 20-44:

| CPU 0, six `rz` jobs, since boot | before | after |
|---|---|---|
| its longest Ftruncate | 37.1-37.9 ms | under 0.1 ms |
| stretches of 3.2 ms or more | 1 | 0 |
| the first job done after | 35.0-36.4 s | 32.2-37.8 s |

The bytes the file already had are still copied in one piece, so growing a
large file that is not empty holds the CPU for that copy.

### 4.8 Threads: later, and ready for them

Kernel threads mean several execution contexts sharing one address space,
cap table and fd table, running on several CPUs at once. Supporting them
requires:

- **Shared tables become concurrent.** The fd, cap and mm tables can no
  longer be owned by "the CPU the process is on", so they need locks or
  epoch reads. This is the same work as sections 4.2 and 4.3, which is
  why the decision belongs here.
- **User-space TLB shootdown** on munmap and mprotect to every CPU running
  a thread of the process (today only kernel-half shootdowns exist).
- **Per-thread state:** kernel stack, registers, SIMD area (per process
  today) and FS base for TLS.
- **Futexes:** a wait/wake on a user address, hashed to a kernel queue.
- **Semantics:** exit of a thread versus the process, kill, wait, exec
  from a threaded process, signals or their Harland equivalent.
- **The scheduler unit becomes the thread.**
- **ritzlib:** a thread API, Mutex, Condvar, atomics, TLS, a thread-aware
  malloc.
- **The language:** Ritz needs data-race rules (what may cross a thread,
  what may be shared) before threads are safe to hand out.

The alternative is today's model: helper processes plus shm and channels.
It gives isolation and crash containment for the price of explicit shared
arenas. The lx personality already runs Linux threads on its vCPUs and
does not need kernel threads.

**Decision (Aaron, 2026-12-27):** async and helper processes for now;
threads later, and not necessarily shaped like Linux's. Phases 1-3 keep
them cheap to add by building the shapes below now, each with one
instance per process:

- **Split the execution context out of the process now.** Kernel stack,
  registers, SIMD area, FS base, home CPU, run-queue link and wait state
  live in a context struct that the process points to. The scheduler
  runs contexts. Today each process has exactly one (#7449).
- **The fd, cap and mm tables are refcounted objects the process points
  to**, not rows inside it, so a second context shares them by holding
  the pointer (#7447, #7449).
- **Owner-side unmap targets a set of CPUs**, the CPUs the address space
  is live on, rather than one owner (SMP_USER.md section 3).
- **Tables are read under epochs**, so a read never needs the owner's
  CPU.

The likely shape when threads come is one kernel context per CPU, with
the async runtime multiplexing tasks on each (thread per core), rather
than one kernel thread per task.

### 4.9 The scaling ratchet (CI)

A boot test on 16 CPUs runs a fixed `-j 16` build and asserts:

- **CPU 0 share:** CPU 0's busy time is at most `1/N + 10%` of the total
  (starting at today's value and tightened each phase until it reaches
  that).
- **Throughput curve:** the same build at 1, 2, 4, 8 and 16 CPUs. The
  speedup at 16 must not go below the last recorded value.
- **Longest non-preemptible stretch** under its budget. Today the ratchet
  holds the longest one's bucket, and `tools/stretch_budget.py` the rate of
  stretches over budget, per 1,000 system calls (`tools/stretch_budget.toml`,
  section 4.7), on every `ritz1` self-build boot under KVM. A boot over that
  budget fails if it lost at most 3% of its CPU time to the host, else it is
  INCONCLUSIVE, and the scaling test boots that CPU count again.
- **Forwards per system call** for the build, falling each phase.

The numbers are stored in the repository and a regression fails the gate.

`tools/test_scaling_boot.sh` is that test, `tools/scaling_ratchet.toml` the
stored numbers and `tools/scaling_ratchet.py` the judge. A change that
improves a figure tightens its number in the same commit. A figure that
misses is measured up to twice more and the best boot judged. One that only
boots short of host CPU time missed is reported INCONCLUSIVE, not failed.
So is every speedup on a host without 16 equal full cores, one of fast and
slow cores or of fewer cores with two threads each: there the 16 CPUs are
not 16 times one. The other three figures are judged on it.

## 5. Phases, in order of CPU 0 demand removed

| Phase | Work | Removes |
|---|---|---|
| 0 | Measure: forwards per system call during a build, heap_used split by use | (guides the rest) |
| 1 | Per-CPU heap (4.1); review SYS_LOCAL again | the forwards made only to allocate; not Open's or Read's (section 2) |
| 2 | Pipes, ptys, channels, shm as objects (4.2); mailbox credit (4.4) | IPC and tty forwards; the `[mbox] full` class |
| 3 | Process lifecycle off the BSP (4.3) | spawn, exit and wait storms of a build |
| 4 | General wait rule (4.4); ST8 rule 3 off the boot CPU | storage rounds, cap grants |
| 5 | Storage sharding (4.5), RAM tree epochs | open, metadata and commit queues |
| 6 (built) | Run queues and stealing (4.6) | idle APs beside busy ones |
| 7 | Bounded work (4.7) | latency spikes (Prism's frame pace) |
| 8 | Threads, later (4.8) | |

The ratchet (4.9) lands with phase 0, so every later phase moves a number
CI checks.

Interim mitigation while the phases land: cap build parallelism per agent
(`rz -j 2`, `[build] max_jobs = 2` or `RITZ_BUILD_JOBS`), stagger gates, and
build in /tmp.
