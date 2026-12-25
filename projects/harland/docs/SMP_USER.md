# Harland SMP: Application Processors Run User Processes

| | |
|---|---|
| Status | Decided (AGAST #4874; §2-§4 revised by #4879: no big kernel lock). Implemented by #4879, #4880 and #4881; netd on its AP by #4877; user spawns on the least-loaded CPU by #5941 (§5) |
| Date | 2026-11-27 |
| Audience | Harland kernel |
| Drives | M2.9b #4872: netd on a dedicated core (#4877). Real hardware: the Acer has 8 threads, the ThinkPad 28 (#1853) |

## Today

- **APs boot and idle.** `arch/x86_64/apic.ritz ap_entry` brings each AP up with `percpu.ritz cpu_bringup`: its own GS area, TSS (rsp0 and IST1-5), IDT and SYSCALL MSRs, and six guard-paged stacks. It runs the per-CPU syscall-stack self-test (`cpu_smp.ritz`, #4192), then idles in `sti;hlt` on its IST1 stack. Interrupts stay on, so #4220's AP-call IPI (vector 240, `apcall.ritz`) and CPU-local MSI-X still reach it. The AP's LAPIC timer is masked.
- **One CPU runs processes.** The BSP does. `proc/sched.ritz` says the kernel "is not preemptible, so its globals need no locks". Syscalls run with IF=1 (`syscall_entry.s` does `sti` before `syscall_handler`). IRQ handlers interleave with syscalls only on the same CPU, and the shared state they touch is guarded by `cli` (`waitset_collect`, `sched_block`).
- **Code that already assumes the BSP:**
  - `proc/waitq.ritz waitq_can_park` and `proc/waitset.ritz` (three `lapic_is_bsp` gates). "A latch on another CPU is recorded but wakes nobody."
  - `mm/dma_runs.ritz` ("running on the BSP, so there is no lock").
  - `drivers/iommu/vtd.ritz` ("only the BSP calls").
  - The `mm/shm.ritz` and `cap/table.ritz` tables ("take no lock").
- **The process table has a single current slot.** `proc/table.ritz proc_cur` and `fs/syscall.ritz fs_current` are single globals. An exiting process idles on its own kernel stack in `sched_exit` until something is runnable.
- **A process's SIMD state is saved per kernel boundary, not per switch** (`arch/x86_64/simd.ritz`, #5617). `isr_common`, `irq_common`, the syscall entry and the paranoid NMI body save the interrupted process's FXSAVE/XSAVE area on entry from ring 1/3 and restore it on the way back out; the kernel may use SSE in between only with interrupts disabled. A switch inside the kernel therefore carries nothing extra, and with a per-process area it would also follow a migrated process.

## Decisions

### 1. First step: pinning, not per-CPU run queues

**Decision: pinning.** Every process has a home CPU (`Proc.home`, a `cpu_map` index). A CPU runs only processes whose home it is. There is no load balancing and no migration: a forwarded syscall (§2) carries the process to the BSP in kernel mode and back, but its user code runs only on its home. The kernel alone chooses a process's home, at spawn (§5): a user spawn goes to the least-loaded started CPU, a pinned service to its AP. There is no user affinity syscall yet.

What each option needs:

| Piece | Pinning | General per-CPU run queues |
|---|---|---|
| Ownership map and mailboxes (§2) | yes | yes |
| Per-CPU current slot, idle context per CPU | yes | yes |
| Lock-free wake and kick IPI (§4) | yes | yes |
| Owner-side unmap (§3) | yes | yes |
| Pick filtered by CPU | one `on == cpu` test in `proc_pick_next` (`on` is the home except during a forwarded syscall, §2), interactive processes before batch ones (§4) | a queue per CPU, kept consistent with the proc table |
| Placement policy | the kernel names a CPU at spawn | a policy for every spawn and wake (least loaded, cache-warm, ...) |
| Load balancing | none | periodic or idle-time stealing, with its locking |
| Migration | none | moving a blocked or runnable process between CPUs. That means FPU state that follows it (missing today), TLB/PCID state of the old CPU, and a home, and with it the owner of the process's rows (§2), that changes under a concurrent wake |
| Tick | only on a CPU with two or more homed processes | on every CPU that has work |

Everything pinning needs, run queues need too. Run queues add three things with their own correctness problems: a placement policy, a balancer and migration. So pinning is a strict subset, and the first step. The way out is additive. `home` stays a pinned process's CPU, and a later "floating" class (`home = ANY`) is what a balancer moves. The netd use case never wants to float.

With `MAX_PROCS = 8` the table is small enough that "per-CPU queue" is a filtered scan of the one table, so pinning needs no new data structure.

### 2. Kernel concurrency: per-CPU ownership and cross-CPU messages

**Decision (Aaron, 2026-11-27): no big kernel lock.** Every piece of kernel state has one owner CPU, and only its owner writes it. Another CPU that needs a change sends the owner a message: a per-CPU mailbox plus a kick IPI, which is #4220's AP call generalised. Three things are deliberately not owned:

- **The wake path is lock-free** (§4). A process's state is one atomic word, and a wake is a CAS on it.
- **The frame allocator** keeps a cache per CPU, refilled from and returned to the global pool in batches under one leaf lock.
- **The log** (`klog` and the `serial` output ring) has one leaf lock, so lines from two CPUs never interleave mid-line.

This keeps today's invariant where it matters. Owned state is written by one CPU, which is not preemptible in the kernel, so the code that touches it keeps its current reasoning: "no lock, because one CPU". What changes is *which* CPU, and the rule that no other CPU writes it.

That reasoning holds only until the code sleeps. A block driver parks its caller while the disk works, and another process's syscall runs on the BSP meanwhile, so nothing a syscall still needs after a pool read may sit in a global. A spawn's argv and environment belong to that spawn (`syscall/runtime/argv.ritz` `SpawnArgs`) for this reason; `/test/spawn_race_test` holds it to that.

#### The inventory and its owners

These are the globals an AP-resident process reaches through its syscalls, IRQs and faults. They come from module-level `var`s in `kernel/src` (about 60 files have them). "Home" is the home CPU of the process the row belongs to (§1). The BSP owns every shared row: today it runs everything, so those rows keep exactly their current code.

| Subsystem | Globals | Reached by | Owner |
|---|---|---|---|
| Process table, shared part | `proc/table.ritz procs[8]` slot allocation, pids, parent links, exit codes, `proc_next_pid` | spawn, exit, wait | BSP |
| Process table, per-process part | a slot's saved context, kernel stack, `fs_procs[pid]`, its cap table, its PML4 | that process's syscalls and faults | the CPU the process is **on**: its home, or the BSP during a forwarded syscall (below) |
| Process state | the slot's state word | every wake, block and switch | none: an atomic word with fixed transitions (§4) |
| Current slot, idle context | `proc_cur`, `fs_current`, and the new idle context | every switch | each CPU its own (`percpu.ritz`) |
| Scheduler | `proc/sched.ritz` counters and `sched_running` | every switch, every tick | each CPU its own |
| Wait sets | `proc/waitset.ritz irq_objects`, `shm_latches`, `inbox`, `waitset_deadline`, `waitset_console` | DrvIrqWait, DrvNotifyWait, ShmWait, ShmNotify, MSI-X dispatch, COM1 IRQ, tick | an IRQ latch: the home of the IRQ's owner, where its MSI-X is aimed. A shm latch's sequence: none (atomic, §4). Its waiter registration: the waiter's home. Deadlines: whichever CPU's tick next runs (every CPU's does, §4); the console: BSP |
| SHM | `mm/shm.ritz shm_objects`, `shm_maps`, `shm_cursors` | ShmCreate/Map/Detach, retire, detach timeout (tick) | BSP. An unmap from a space homed elsewhere is a request to that home (§3) |
| Capabilities | `cap/table.ritz cap_tables[64]` | every handle lookup, grants | a table: the CPU its process is on. A grant into a table on another CPU is a `CAP_INSERT` message to that CPU: the BSP makes the shm latch (its row), posts `CAP_INSERT`, and waits for `CAP_INSERT_DONE` with the handle (`cap_table_insert`, `cap_insert_serve`). Every grant into another process's table runs on the BSP, so an AP inserts only into its own processes' tables. The IRQ grant claims the owner first and releases it on a refused insert, so nothing is removed from a table on another CPU |
| | `irq_cap_owners` | DrvClaim, IRQ routing | BSP |
| Memory objects | `mm/object.ritz object_table`: an object's page entries, dirty list and counts | a fault on a file mapping, on any CPU; the pager's calls; the frame allocator's reclaim | none: the object's leaf lock. Making and ending one: BSP |
| | `mm/filemap.ritz`: a process's mapping records | that process's faults, ObjectMap, Munmap, an `OBJECT` round | the CPU the process is on; the links between an object's mappings, its leaf lock |
| | `mm/pagewait.ritz`: a slot's wait for a page | the faulting process parks, its pager answers | none: an atomic word with fixed transitions |
| | `mm/pager.ritz`: who serves a name, its latch and its grant page | PagerServe, PagerGrants, the pager's exit; every pager call and every fault reads them | BSP writes, every CPU reads |
| Frames | `mm/pmm.ritz` bitmap, `pmm_free_pages`, `pmm_next_free` | every map, spawn, exit, DMA | the global pool: none (leaf lock `pmm_lock`). The per-CPU caches: each CPU its own (below) |
| Page tables | every user PML4 | map/unmap, spawn, exit, shm, DrvDma | the CPU its process is on |
| | the kernel half (PML4[256..511]), `mm/vmm.ritz g_mmio_next` | boot, MMIO maps | BSP; changes broadcast (§3) |
| Kernel heap | `mm/heap.ritz g_arena`, `g_large`, and ritzlib's global heap (`malloc`/`free`, whose slabs come from it) | fs, drivers, channels, every kernel `Vec`, `String` and goliath structure | BSP, lent to an AP for one AP call. No path that runs locally on an AP allocates from either. Neither has a lock: each `kalloc`, `kfree`, `malloc` and `free` notes its CPU, and a use from any other is counted (`heap_foreign_uses`) and logged (`[heap] ... on cpu N: the heap is the BSP's`) |
| DMA / IOMMU | `mm/dma.ritz`, `mm/dma_runs.ritz`, `drivers/iommu/vtd.ritz`, `amdvi.ritz` | DrvDma alloc/free, driver death | BSP |
| Driver seats | `syscall/runtime/driver.ritz drv_devices` | DrvClaim, DrvIrqWait | BSP. DrvIrqWait reads only its own cap table and IRQ latch |
| Net seat | `syscall/runtime/net.ritz`: `addr_snapshot`/`addr_generation` (NetAddr), `link_snapshot`, `exchanges[16]`, the service ids | NetPublish, NetAddr, NetInfo, the app exchange, netd restart | BSP |
| IPC | `ipc/channel.ritz channels[256]` | channel syscalls | BSP |
| fs, one process | `fs/syscall.ritz` that process's `FsProc`: its `FdTable`, `files[]`, pipe ends and pty ends | its own Read, Fstat, a Write that stays inside the fd, and a Close with nothing to publish; for a pool fd, the copy of its file it may hold ("Pool files" below) | the CPU the process is on; a held copy's bytes are the BSP's to fill, wipe and free. `fs_procs`'s slot array is the shared part, and the BSP allocates it |
| fs, the runtime tree | `fs/kfs.ritz` `g_kfs_ns` and its `MemoryBlobStore` `g_kfs_store` | Stat, Lstat, Readlink, Open, and every commit | BSP writes, every change to the store inside the publication gate below (a blob put, a free, a directory's names index). An AP reads a stable generation through that gate and writes nothing: its lookup in a wide directory with no names index scans it rather than build one (`kfs_may_change`). The runtime tree is RAM: its own dentry, inode and page cache |
| fs, the pool | `g_kfs_vol` (the `Volume` that is the only copy of `/var` and `/home`, docs/PERSISTENT_TREE.md), its tree's node arena, `g_kfs_persist` | every call on a `/var` or `/home` path or fd | BSP only. A lookup may read nodes from the device and shed others, so it is a write: `kfs_pool_*` refuse an AP with Again and the caller forwards. What an AP answers without it is kept beside it, in the next two rows |
| fs, pool files | `g_pool_gens` (`fs/file_gens.ritz`), `g_pool_held` (`fs/held_file.ritz`) | Read, Fstat and Close of a pool fd; every change to the pool | BSP writes. An AP loads the generations atomically and reads its own fd's copy ("Pool files") |
| fs, pool paths | `g_pool_paths` (`fs/path_stats.ritz`), `g_pool_names` | Stat and Lstat of a pool path; every change of a pool name | BSP writes, inside the publication gate; an AP reads as a reader of that gate ("Pool paths") |
| fs, the block device | `g_kfs_dev`, virtio-blk (`kfs_dev_read`, `kfs_dev_write`) | mount, save, and every pool call | BSP |
| tty | `tty/ldisc.ritz`; `serial.ritz` input buffers; pipe and pty objects | the console, a pipe, a pty, the console IRQ | BSP |
| Log | `klog.ritz ring_buffer`, `ring_head`, the console sink; `serial.ritz` output ring | everywhere, including IRQ, NMI and panic | none: leaf lock `klog_lock` |
| Clocks | `arch/x86_64/tsc.ritz tsc_hz_value`, written once at boot before any AP runs user code; the TSC itself | ClockGettime | every CPU reads. Nothing writes `tsc_hz_value` after calibration |
| | `drivers/rtc.ritz wall_offset_ns`, `wall_clock_set` | ClockGettime of CLOCK_REALTIME reads, ClockSettime writes | BSP writes, any CPU reads. The wall clock is one word, its offset from the monotonic clock (`cmos_calc.ritz wall_clock_offset`), stored atomically before the set flag, so a reader sees the old instant or the new one and never waits. A (realtime, monotonic) pair of plain words would tear under a rebase |
| Dispatch | `syscall/dispatch.ritz g_syscall_count` | every syscall | each CPU its own count. `syscall_count()` sums them |
| In-kernel drivers | `drivers/nvme`, `virtio/blk`, `virtio/net`, `ena` queue state; `drivers/usb` (xHCI + HID keyboard, `USB.md`) controller, slot, ring and HID state | fs syscalls, the in-kernel net stack; for `drivers/usb`, its MSI-X vector (aimed at the BSP), the BSP tick's polled fallback and the console it feeds | BSP. The block and net drivers are lent to an AP for one AP call (the survey's point 2 below). `drivers/usb` is never lent |

#### Which syscalls run on the AP

The dispatch table gets a per-syscall flag, `SYS_LOCAL`. On the BSP every syscall runs locally, exactly as today. On an AP a `SYS_LOCAL` syscall runs there. Every other syscall is **forwarded** to the BSP. The list is an allowlist, so a new syscall is forwarded until someone shows it touches only its caller's rows.

| Runs locally on an AP (`SYS_LOCAL`) | Why it is safe |
|---|---|
| Getpid, Yield | its own slot and its CPU's scheduler |
| ShmWait, ShmNotify | the latch sequence and the state word are atomic (§4). The waiter registration is the waiter's own |
| DrvIrqWait | its own cap table and its IRQ latch, owned by its home (MSI-X is aimed there, §5) |
| DrvNotifyWait | ShmNotify's posts (atomic latch bumps and CAS wakes, as ShmNotify), then DrvIrqWait's wait (#4876) |
| CapInfo, CapCheck, CapDerive | its own cap table |
| Mmap, Munmap | its own PML4, and frames from its CPU's cache. Only the CPU the process is on loads that PML4 (§3) |
| DebugPrint | `klog_lock` |
| Poll (7) | it parks on its own wait set on its home, woken there by the CAS of §4 (a watched pty or pipe change, console input, its deadline on that CPU's tick). Its readiness check reads BSP-owned rows (pipes, ptys, the console's line discipline), so `poll_check` forwards that check alone, once per look, and comes home to park. A change on a pty it does not list wakes nothing (`waitset_pty_changed`) |
| GetRandom (232) | its CPU's own CSPRNG state and the caller's own buffer (#5121) |
| ClockGettime, every id | the TSC (`time_ns`), which every CPU already reads. The frequency word is published before APs run user code. CLOCK_REALTIME adds the wall clock's one atomic offset word (inventory above); only the BSP writes it, through the forwarded ClockSettime. Frame-paced clients (Prism, dash) and `ritzlib.time now()` read it |
| Smp (254) | the #4192 self-test barrier. Every CPU is spinning in that handler, the BSP included, so a forwarded call would never be served (the survey's point 1) |
| SmpUserLocal (252) | the smp-user boot test's local half (§6): it bumps only its CPU's own counter. Its forwarded twin, SmpUser (253), bumps a BSP-owned one |
| NetPublishAsync (236) | posts a one-way, no-reply message to the BSP's mailbox (`sync/mbox.ritz MBOX_NET_PUBLISH`, AGAST #6076) and returns; touches no Net-seat row itself, below |
| VcpuRun | an SVM run stays on the caller's CPU, its home: host interrupts and NMIs exit the guest (INTR/NMI intercepts, V_INTR_MASKING) and are taken in a host interrupt window, and the guest's registers and SIMD state are kept per vCPU. A vector for the guest (VcpuInject, its VmTimer, a sibling's VmIpi) goes in only when the guest can take an interrupt (RFLAGS.IF set, no sti or mov ss shadow, `vm/inject.ritz`); until then it stays pending and the entry asks for the guest's interrupt window (SVM V_IRQ with the VINTR intercept, VMX interrupt-window exiting). An event an exit cut short and an exception go in at once. A VMX run moves to the BSP itself. A run that shares its CPU (second argument 1, ritzlib `vcpu_run_shared`) returns Again, after a yield, when another process or a mailbox message wants the CPU, at a host-interrupt exit or in a timer halt, as a runner leaves its CPU; under TCG it is refused (NoDev) on the BSP when APs are started. Per-CPU host save pages, `g_vm_lock` over the slot tables, and a running vCPU's slot and VM are not freed under it (`vm/svm.ritz`) |
| VmTimer | arms the timer of the caller's own vCPU, found by the caller's hypercall record |
| VcpuStart | moves its own vCPU's run word (a CAS) and names its runner CPU under `g_vm_lock`, then kicks that CPU. A hypercall the vCPU parked on runs as a hypercall does: forwarded unless `SYS_LOCAL` |
| VcpuWait | reads its own VM's run words under `g_vm_lock`, then blocks on its own state word (`BLOCK_VCPU`); a runner's wake is the lock-free CAS of §4. Each call it serves is VcpuStart's. Mode 1 looks without blocking; its owner then blocks in ShmWait (`BLOCK_WAIT`), and a runner wakes either state word |
| DeviceFreeze | its own cap table, an atomic load of the NIC's owner word and an atomic store of its frozen word (`net/ring1.ritz`), and its log line under `klog_lock`. A live swap's blackout starts at this call (NETD_LIVE_SWAP.md section 3), so it must not wait for the BSP |
| PagerFaults, ObjectSupply, ObjectReserve, ObjectCleanDone, ObjectRefuse, ObjectDirty | a pager on its own CPU (STORAGE_SERVICE.md 4.2). An object's pages, their states and its dirty list change under the object's leaf lock. A waiter's row changes by compare-and-swap and its wake is §4's. The frames ObjectSupply takes come out of the caller's own page table |
| FaultRecover | its own row |

Everything else is forwarded: PagerServe, PagerGrants, ObjectMake, ObjectNext, ObjectMap (which reads `shm_objects`), ObjectClean, ObjectEvict and ObjectRevoke (which wait for other CPUs, below), Exit, Open, a Close, Read, Fstat or Write that is not an already-open file of this process, a Read or Fstat of a pool fd with no current copy, a Close that must publish or free, a Write that must allocate, Stat, Lstat and Readlink of `/sys`, of a pool path that is not kept or of a tree whose publication gate is closed, getdents and the other directory calls, every namespace mutation, the tty syscalls, Spawn/SpawnArgs/SpawnBg/Wait, IPC and channels, CapGrant/CapRevoke, Input, Fb, Drv{MmioMap,DmaAlloc,DmaFree}, the Net seat (NetInfo, NetAddr, NetPublish, NetAttach), ShmMap, Sync, AcpiPoweroff, Reboot, ClockSettime and Nanosleep. Which of the file calls that list still names can run on the caller is the next section, and it is per call: Read is not a `SYS_LOCAL` number.

#### Open files: the caller reads, the BSP publishes

An AP reads a kfs file it already has open, and it looks a path up when the tree is stable. The BSP is the only writer of the live trees, the kernel heap and the block device. Only the owner writes. An AP never busy-waits on another CPU, so the protocol is not a lock an AP might spin on.

**Who owns which row.** The fd table and the open-file row are the process's `FsProc` (`fs/syscall.ritz`): `FdTable`, `files[256]` of `FsFile`, and the pipe and pty ends. That is the per-process row in the inventory, owned by the CPU the process is on. `fs_current_by_cpu` is that CPU's own current slot. A Read or Fstat of one of its file fds writes only `FsFile.position` (Fstat writes nothing). A pipe end, a pty end and the console are not file fds (`is_fs_fd` is false for them) and stay on the BSP with the tty rows.

The runtime tree's dentry, inode and page cache are the tree itself. `g_kfs_ns` (`Namespace`) and `g_kfs_store` (`MemoryBlobStore`) are that cache. A blob is content-addressed and immutable once stored: a rewrite stores a new blob, and `commit` (`goliath/src/namespace.ritz`) swaps `ns.root` and `release`s the old tree. `data_ptr` in an `FsFile` is the blob's bytes, taken at open, not a pointer into the store's entry array. `namespace_hold` at open keeps that blob's `refs >= 1` until this process's own close, so a later commit cannot free the bytes this fd still reads. The kernel heap those blobs and the fd table live on is BSP-owned, and no path that runs locally on an AP allocates from it.

`/var` and `/home` are not resident: the pool's `Volume` is their only copy (docs/PERSISTENT_TREE.md), read on demand through the block driver `g_kfs_dev`, with a node arena bounded by a budget. Every call that reaches it runs on the BSP: `kfs_pool_*` refuse an AP with Again, and the handler forwards. The root pool's system tree is served the same way. The next two sections are what keeps most calls from reaching it.

**Pool files.** An open of a pool file for reading only, no larger than one record (128 KiB), copies the file onto the kernel heap, and the fd holds the copy (`HeldFile`: the bytes, the stat and a stamp). While the stamp is current, Read, Fstat and Close run on the caller. The copies of all fds together are bounded (`HeldFiles`: 4 MiB and 1024 copies); an fd refused one, a larger file and a writable fd read the pool, forwarded.

Another process's write must be seen by the next Read. `g_pool_gens` counts changes in 4096 atomic words, a file's word chosen by its number, and in one more, `every`, for what may touch any file (a home unlocked or locked, the pool opened again). A stamp is the two values a copy was taken under, and the copy is served only while both are unchanged. That is enough because:

1. The BSP is the pool's only writer, and every change goes through `Persist`, which counts it (`changing`) under its save gate *before* it makes the change. No write has returned to its caller while the old generation still stands, so a Read that begins after a write returned finds the stamp stale.
2. The BSP loads the stamp before it reads the file for the copy, and drops the copy if the stamp moved while it read. A copy is never older than its stamp.
3. The AP copies to the caller first, then loads the generations again (`HeldFile.read`). If they moved it gives no answer and the handler forwards the call. So bytes the BSP wiped meanwhile are never returned.

A Read that overlaps a write may return the bytes from before it, as if it had run first. Files that share a word go stale together, which costs a forward and never a wrong answer. A word per file, not one per pool, because a build writes its objects while it reads its sources. A stale copy is not taken again: that fd forwards until its close.

A copy is plaintext, so it must not outlive a home's key (PERSISTENT_TREE.md §8, "Locked"). Locking a home bumps `every` and then zeroes every held copy, and a copy is zeroed before its memory is freed.

**Pool paths.** A Stat or Lstat the BSP answers for a pool path is kept in `g_pool_paths`, a fixed table of 4096 paths of at most 160 bytes, a missing name (NotFound, or NotDir below a file) too: most of a build's probes are misses. An AP looks there inside the publication gate below; what is not there is forwarded, and kept by that call.

- A change of names (create, publish, remove, rename, link, symlink, mkdir) forgets the path, everything kept below it and its directory, inside the gate and before the pool changes. The gate is closed only when something kept is touched, so a build creating new names seldom stops a reader.
- A change of a file's size, mode or times forgets nothing. An answer that names a file has its stamp, and is served only while that is current.
- A stat that a change of names overtook is not kept: `g_pool_names` is read before the path is resolved and compared after.
- Only a path with no symbolic link before its last name is kept, so the resolver on an AP can tell from the table that a path holds none. A path through a link forwards under the name the caller gave.
- Locking or unlocking a home zeroes the whole table.

**The publication gate.** One gate per live namespace (`g_kfs_ns`, `g_kfs_pns`), two atomic words:

- `gen`, even while the tree is published and odd while the BSP is inside the critical section.
- `readers`, how many walks are inside the tree.

`depth` is a plain word on the BSP, so a commit that calls another commit does not flip `gen` twice. No AP reads it.

A reader, on the CPU that is walking:

1. Load `gen`. An odd value means a writer is in the section: do not walk. The syscall forwards.
2. `atomic_fetch_add` `readers`.
3. Load `gen` again. If it differs from the first load, `atomic_fetch_sub` `readers` and forward. Do not walk. The generation moved, so the walk would race the writer's `release`.
4. Walk. Copy anything the caller keeps (a readlink target) out before leaving. `namespace_stat` already returns its `NsStat` by value.
5. `atomic_fetch_sub` `readers`.

The writer runs only on the BSP, around every goliath call that can put a blob into or free one from a live tree's store: `commit` and `namespace_adopt`, and also `namespace_drop`, `namespace_unhold`, `namespace_put_dir` and `namespace_recount`. Goliath calls a begin/end pair the kernel registers (`namespace_set_publish`); until then the pair is a no-op, and on Linux it stays one. The kernel keys the gate on the namespace's store, not on the namespace (`fs/publish.ritz LiveGate`): `g_kfs_store` is the runtime tree's, and any other store takes none. The pool behind `/var` and `/home` has no gate of its own, since only the BSP reads it; `g_pool_paths` is changed inside the runtime tree's. A fork is not safe to edit beside a reader. It shares its live tree's `MemoryBlobStore`, so the fork's write can grow that store, and `store_grow` frees the entry array and index a reader's walk is probing; dropping the fork frees blobs from the same store. Both close the live tree's gate. Begin adds one to `gen` (it becomes odd) and waits with `cpu_pause` until `readers` is 0, then the commit mutates, including the `release` of the old tree. End adds one to `gen` (even again). The BSP is the only CPU that waits. An AP that finds the gate closed forwards; it does not spin.

A seqlock over the walk is not this protocol. `commit` and `namespace_adopt` free the nodes a reader is still using, and a seqlock notices that only after the use. A ticket lock the AP might spin on breaks the rule that an AP never busy-waits on another CPU. The refcount in the store stays a plain `i32`: the BSP is the only CPU that retains or releases, and a reader of an open file does not touch it because the hold happened at open, on the BSP.

**Which calls run on the caller.** The predicate is per call, in `syscall_handler`, not a `SYS_LOCAL` bit on the number. `syscall_is_local` stays the allowlist. Dispatch does not import the fs layer.

| Call | On the caller when | Still forwarded |
|---|---|---|
| Read | `is_fs_fd`: the bytes are the held blob and this fd's own write buffer, and the only store is `position`. A `/sys` fd's snapshot is that fd's own buffer, held the same way. A pool file whose held copy is current, and a pool directory (refused with IsDir) | a pool file with no current copy; a pipe, a pty, the console, and any fd that is not a file. Those can block on a BSP-owned row. A copy that goes stale after entry forwards from the handler, counted |
| Fstat | `is_fs_fd`: `stat_of_entry` of the `NsStat` taken at open, plus the size this fd would read. No store walk. A pool file: the held copy's stat, while it is current; a pool directory: the open's | a pool file with no current copy, a pipe, a pty, the console |
| Write | `is_fs_fd` and the bytes fit the buffer the fd already has (`reserve_run` returns without `kalloc`: the run sits inside `wbuf_cap` at the buffer's current start). The buffer is this process's `FsFile`, and nothing is published until close or fsync, which are forwarded | the first write, a write that grows or moves the buffer, a pipe, a pty, the console. Each of those needs the kernel heap or a BSP-owned row. The design does not make them local |
| Close | `is_fs_fd` of the runtime tree with nothing to publish or free: no path copy (so not writable), no write buffer, not `/sys`, not a directory, no deferred create (`fs_close_is_local`). The AP frees its own fd row and **parks** the blob's hold in the process's `FsProc.parked` (`fs/parked.ritz`), at most 16. A pool fd that holds a copy, current or not: its handle, its copy and its path are parked the same way | a writable fd (it commits at close), a `/sys` fd (its snapshot is `kfree`d), a directory fd (its path copy is), a pool fd with no copy, a pipe, a pty, the console, and a close that finds the 16 parked holds taken |
| Stat, Lstat, Readlink | the path is not `/sys`, the gate is entered, and the walk does not touch the device. A missing name in a stable tree is a hit: `NotFound` comes from RAM. A Stat or Lstat of a pool path that `g_pool_paths` answers | `/sys` (`sys_stat_of` reads other BSP rows), a gate that is odd or whose generation changes, a pool path that is not kept, and any Readlink of a pool path. The handler forwards itself in those cases, after entry has already counted the call as local, and that forward is counted |
| Open, getdents, mkdir, unlink, chmod, link, symlink, rename, sync, fsync, and the tty calls | never, in this cut | Open allocates from the kernel heap and may create. getdents and the mutations walk or publish under the BSP. Sync and fsync reach the device |

A Write that only fills the existing buffer is the one write this story can keep single-owner. Every other write forwards, and the table says which.

**A parked hold.** `namespace_unhold` writes the blob's refcount and may free the blob, both the BSP's, so the AP's close does not call it. The hold moves from the fd to the process's parked list, a row of the process like the fd table, written only by the CPU the process is on. The BSP settles the list (`fs_settle_parked`, one `namespace_unhold` each) when the process arrives for a forwarded call, in `syscall_handler` right after `sched_forward` and before the handler runs, and in `fs_process_end`. So every forwarded call, and everything after the process's exit, sees each earlier close as done. Between the two the blob is held exactly as if the fd were still open: its bytes stay, and no other process can tell. The list is bounded because Open always forwards: a process parks at most as many holds as it closed since its last forward, and a 17th close forwards and releases its own. The fd's `ns` is always the live runtime namespace (`kfs_get`), which is never dropped, so a parked hold cannot outlive its namespace. A pool fd's hold is its `FileHandle`, its copy and its path: closing the handle is the pool's and freeing the rest the kernel heap's, both the BSP's (`pool_fd_release`).

**What the tests hold.** The host test (`test/test_fs_publish.ritz`) drives this gate, not a copy of the namespace: a reader that has entered is still inside while `readers != 0`, so a writer that mutated then would overlap it; a reader that arrives after the writer has closed and reopened sees the new generation and does not walk; dropping the second load of `gen` lets that reader in, and the test fails on that mutation. `test/test_fs_parked.ritz` drives a parked hold through a real goliath namespace: a rewrite of the path while the hold is parked leaves the old bytes alive, the settle frees them, and a full list refuses the hold. The boot line is `[smp-user] fs OK: cpu K lstat forwarded 0, read forwarded 0, close forwarded 0`: an AP process's N cache-hit Lstat calls, N Reads of a file it already has open and its Close add 0 to those three `/sys/syscall/<nr>/forwarded` counters, and its next forwarded call finds the blob's refcount back where it was before the open. Open and Exit of that process still forward. For the pool, `test/test_file_gens.ritz`, `test/test_held_file.ritz` and `test/test_path_stats.ritz` drive the three tables the kernel uses, and `test/test_persist.ritz` and `test/test_homes.ritz` compare every kept answer with the pool's own after each kind of change. The boot lines are `[smp-user] pool fs OK` and `[smp-user] home lock OK` (§6).

**NetPublish's echo-path bug and its fix (AGAST #6076).** netd's own header comment on `after_pass` and #4877 both said "none of this is on netd's echo path", but NetPublish (226) is forwarded: an AP's call cannot resume until the BSP reaches a safe point, and during a busy-BSP window (interrupts off, the test's `net_busy_bsp_window`) it never does, so netd is stuck inside the syscall for the window and loses the echoes it should be answering. Making NetPublish itself `SYS_LOCAL` was rejected: `addr_publish_page` (`syscall/runtime/net.ritz`) writes `addr_snapshot`, `addr_generation`, `addr_publisher` and `handoff_ready`, every one a Net-seat row the inventory table above marks BSP-owned, and NetAddr reads the same rows on the BSP too; an AP writing them directly while the BSP's NetAddr/NetInfo/exit path touches them would break "only the owner writes" (§2's core doctrine). Instead, the *rows stay BSP-owned and BSP-written* and only the *caller's wait* changes for the non-ready, steady-state publish (`after_pass`): `NetPublishAsync` posts `MBOX_NET_PUBLISH` (`sync/mbox.ritz`) and returns at once; the BSP drains it at its own next safe point and runs the identical `net_publish_for` there, as the sole writer. `net.ritz` gates a second post while the first is undrained (`net_publish_async_pending`, cleared when the BSP drains it) to one in flight per publisher, so the mailbox's "never full" bound still holds. The handoff's *ready* publish (`netd.ritz take_over`, which the kernel deliberately holds until the frame seat moves) is untouched: it still calls the forwarded, blocking `NetPublish`.

**How a forwarded syscall runs: the process goes to the BSP.** A forwarded handler must be able to block (Wait, a tty read), so it cannot run in an IRQ or as a message handler. It runs in the caller itself, on the caller's own kernel stack, which moves to the BSP for the syscall:

1. On the AP, `syscall_handler` sees no `SYS_LOCAL`. It saves the caller's context and switches to the AP's idle context (or another process homed there). Because the outgoing process is leaving this CPU, the switch loads the kernel PML4 instead of keeping a lazy CR3. Only then does the AP set the slot's `on` field to the BSP and post `FORWARD{pid}`.
2. The BSP takes the message at a safe point and makes the process runnable there. Its normal pick switches to it: its CR3, its kernel stack, its TSS `rsp0`. The process continues inside `syscall_handler` and runs the handler, blocking and waking on the BSP like any BSP process.
3. When the handler returns, the process sets `on` back to its home and switches away on the BSP. That switch also loads the kernel PML4 if the BSP has nothing else to run. The BSP then posts `RETURN{pid}`. The home picks it, loads its CR3 and returns to user.

So a process's per-process rows are owned by the CPU it is **on**: its home, except during a forwarded syscall, when it is the BSP. A space is loaded only where its process is on, so the BSP's unmaps during a forwarded call are local `invlpg`s and the freed frames go straight to the BSP's cache. Only one CPU holds the process at a time: the sender is off its stack and out of its space before it publishes the move. User code runs only on the home. The user's SIMD area is per process and saved at the kernel boundary (#5617), so the move carries no live register state.

The cost is two kicks, two switches and two CR3 loads per forwarded syscall, none of them on netd's echo path.

Each forward is counted on the CPU that sends it, per CPU, per process and per syscall: `/sys/cpu/<n>/forwards`, `/sys/proc/<pid>/forwards` and `/sys/syscall/<nr>/forwarded` (`docs/SYS.md`, "Forwarding counters").

**Exit and kills** are forwarded: the process moves to the BSP and exits there exactly as today, so its address space and kernel stack are freed by the BSP, which owns the shared slot. A fault that kills an AP process forwards it in the same way. `sched_exit` ends on the BSP's idle context, so a process never idles on its own stack again.

#### The mailbox

One mailbox per CPU: a multi-producer, single-consumer ring of 16 slots of 64 bytes (one cache line each), in `kernel/src/sync/mbox.ritz`:

```
slot: seq u64 | kind u32 | from u16 | flags u16 | pid u64 | arg[5] u64
```

- **Kinds:** `CALL` and `CALL_DONE` (the AP call, #4879); `UNMAP`, `UNMAP_DONE`, `KERNEL_INVLPG` and `KERNEL_INVLPG_DONE` (#4880); `FORWARD`, `RETURN` and `CAP_INSERT` (#4881); `NET_PUBLISH` (#6076, above), the one kind with no reply at all - the sender posts and returns, never waiting on this CPU's mailbox; `OBJECT` and `OBJECT_DONE`, a file's pages going read-only in, or out of, a space on this CPU (below, §3).
- **Posting** (Vyukov's bounded queue). A producer reserves ticket `t` with `lock xadd` on the ring's tail. It waits until `slot[t % 16].seq == t`, writes the body, then stores `seq = t + 1`. Under x86 TSO stores retire in program order, so the plain store of `seq` after the body is the release. The code still needs a compiler barrier between them.
- **Taking.** The owner reads `slot[head % 16].seq`. It equals `head + 1` once the slot is published. The owner copies the body out, then stores `seq = head + 16` to free the slot. Freeing before the copy would let a producer overwrite the body the owner is still reading.
- **Order:** FIFO by ticket, so FIFO per producer.
- **Never full, by construction.** Each process has at most one `FORWARD` or `RETURN` in flight, and only the BSP sends requests, one at a time, so a mailbox holds at most `MAX_PROCS + 2` messages, plus at most one `NET_PUBLISH` per publisher (`net.ritz` gates a second post while the first is undrained, #6076). 16 covers that, and the producer's wait for a free slot is an assertion (`[mbox] full`), not a path.
- **The kick.** After posting, the producer runs `mfence`, then sends the owner vector 240 (today's AP-call vector, renamed `KICK_VECTOR`), unless the owner is this CPU. The fence matters in x2APIC mode: the kick is a `wrmsr` to the ICR, which is not ordered after the post's plain stores, so without it the owner can take the kick, find the slot unpublished and halt for good (`test_smp_proto.ritz` finds this; its step is `kick.fence`). The handler sends EOI and sets `pc_kick_pending`; it never drains in the IRQ. The mailbox is drained at the owner's next safe point: in #4879 that is the idle loop, whose `hlt` the kick ends. Draining at return to user (a pinned process spinning in user mode) comes with #4881. Running a `CALL` from the idle loop rather than the ISR also means no ISR is in service while the callee waits for its own device interrupt.
- **Safe points:** return to user, the idle loop, a block, and a yield (#4877: a yield already lets other processes change owner state). Never in the middle of kernel code, because a message mutates owner state that the interrupted code may be halfway through changing. This is what makes "only the owner writes" hold against the owner's own IRQs too. Every message handler is short and never blocks: it queues a process, inserts a capability, edits PTEs or runs one AP call.

**No deadlock.** The BSP busy-waits for another CPU: for a `CALL` result, and from #4880 for `UNMAP_DONE`. An AP busy-waits in one case, for the acks of a `KERNEL_INVLPG`: a `kfree` that trims the heap flushes every CPU before the frames go back, and it can run on an AP (#6968). Every reply wait (`mbox_wait_reply`, `tlb_next_reply`, `ap_wait_reply`) answers the `KERNEL_INVLPG`s it meets, so CPUs that wait for each other all get their acks; the flush touches only the waiter's own TLB. Any other request a wait meets is kept for the next drain, never dropped. Waits run with IF=1. A forwarded caller leaves the AP, which goes on to idle, a safe point, so the BSP's other requests are always served.

#### The AP call on the mailbox (the survey's point 2)

`apcall.ritz ap_call_one` posts `CALL{kind}` and waits for its reply. The callee (today `nvme_ap_probe`) uses BSP-owned state: the heap, the NVMe queue state and the serial log. So the BSP *lends* those rows for the call: its wait loop touches nothing but its own mailbox and `cpu_pause`, as it does today. Under a big lock the BSP would have had to release the lock for the wait, and "0 contended" in the boot log would depend on timing. Here there is no lock, so nothing can contend.

#### Non-local exits (the survey's point 3)

`syscall_entry.s smp_test_resume_bsp` returns from a syscall handler straight into boot code. `arch/x86_64/sysret_catch.ritz` does the same from a user fault. A big lock held across entry would leak from both. Under ownership nothing is held across an entry. The one rule: entry keeps no per-CPU state that the exit must unwind. Any later per-CPU depth counter is reset by `smp_test_resume_bsp`. `klog_lock` is never held at a user fault or a syscall exit, so neither path can leak it.

#### The leaf locks

- **`klog_lock`** (`klog.ritz`) covers the ring, COM1 (klog's polled output, and the output ring that `sys_write` fills and the COM1 IRQ drains, through `klog_serial_write`/`klog_serial_drain`) and the console sink (`klog_console_start`, #4868). It is a ticket spinlock taken with IF saved and cleared. One `klog` call is atomic: a line built from several calls can interleave with another CPU's at call boundaries, never inside one. A kernel panic calls `klog_emergency`, after which klog takes the lock only if it is free and writes anyway, so a CPU that died holding it cannot silence the report. The lock is written out in `klog.ritz` rather than taken from `sync/spin.ritz`, so klog stays a leaf: the host tests that log compile klog, serial and io alone.
  - **The host tests (the survey's point 4).** Every host test that logs runs klog as an ordinary user program, where `cli` faults. So the lock's IF save is a switch, `klog_irqsave`, like `drivers/display/fbcon.ritz fbcon_irqsave`, but it starts off: `kernel_main` turns it on as its first step, while IF is still clear. No host test has to remember to turn it off.
- **`pmm_lock`** (`mm/pmm.ritz`, a `sync/spin.ritz` ticket lock) covers the global bitmap and its hints. It is held only for one batch (below) or one `pmm_alloc_contig`/`pmm_alloc_page_high`, never across anything else.

- **An object's lock** (`mm/object.ritz MemObject.lock`) covers that object's page entries, dirty list, counts and list of mappings, for one page or the pages of one leaf of its radix (256). Nothing is allocated, freed or waited for under it and no other lock is taken: frames for the object's own table are taken before it. A fault takes a page's frame, with its new leaf counted, under the lock and writes the leaf right after; the CPU takes no message in between, and a counted page keeps its frame (STORAGE_SERVICE.md 4.2, rule 9).

Lock order, outermost first: `pmm_lock` → `klog_lock` → the console's own lock (`fbcon_write` takes it inside the console sink). An object's lock is taken with none of them held. Nothing else is taken while holding `klog_lock`.

#### Per-CPU frame caches

- **Size.** A stack of up to 64 frames (256 KiB) per CPU, in its per-CPU area.
- **Alloc.** `pmm_alloc_page` pops from this CPU's cache. An empty cache refills 32 frames from the global pool under `pmm_lock`, in one bitmap pass from `pmm_next_free`.
- **Free.** `pmm_free_page` pushes onto this CPU's cache. A cache past 64 returns its oldest 32 to the global pool in one locked pass.
- **Bypass.** `pmm_alloc_contig` and `pmm_alloc_page_high` (DMA, page-table placement) always go to the global pool under the lock.
- **Exit.** Exit is forwarded (§2), so the BSP frees the address space into its own cache, and overflow goes back in batches. An AP's cache changes only through its local Mmap/Munmap and page faults. netd's rings live as long as netd, so its AP's cache sits near empty and refills only at start-up.
- **Accounting.** `pmm_get_free_pages` reports the global count plus every cache's depth. That is a racy sum, fine for the log and the tests. Fault injection (`pmm_fail_allocs_after`) counts at the cache API, so it still fails the Nth allocation whatever cache it came from.

#### The cpu-index hook (the survey's point 5)

`proc_cur`, `fs_current`, the frame caches and the dispatch count are per CPU, so `proc/table.ritz`, `fs/syscall.ritz`, `mm/pmm.ritz` and `syscall/dispatch.ritz` need this CPU's index. Each declares `extern fn cpu_index() -> i32`, the way `proc/waitset.ritz` declares `cap_irq_owner`; `proc/table.ritz` also declares `sync/idle.ritz cpu_kick_if_idle` for its wakes. The kernel supplies `percpu.ritz cpu_index`, which answers 0 until the BSP's GS base is set (only the BSP runs before that, and an AP calls none of these before its own `cpu_bringup`). Each per-CPU slot stores its value plus one, so the zeroed BSS reads as "none" before anything is set.

Every host test that compiles one of those modules supplies the stubs. The pytest harnesses (`projects/ritz/ritz0/tests/test_harland_{process_model,fd_tables,waitset,tty,syscall_dispatch}.py`, and `errno` through `syscall_dispatch`'s runner) append a `CPU_HOOKS` block to the program they build; `process_model`'s makes the CPU index and the kicks visible to its test. harland's `test/test_cap_policy.ritz`, `test_cap_device.ritz`, `test_dma.ritz`, `test_pmm_mb2.ritz` and `test_pmm_cache.ritz` define them directly. `fs/syscall.ritz`'s one `extern fn` is this arch hook: the fs layer still never asks the process layer who runs (`test_harland_fd_tables.py` pins both).

#### Alternative considered: a big kernel lock

A recursive ticket spinlock (`klock`) taken at every asm → Ritz entry and released at every `hlt`. It keeps every subsystem's reasoning unchanged with almost no audit, which is why #4874 chose it first. Rejected because:

- **It ties netd's latency to the BSP's slowest kernel path.** netd on a dedicated core (#4877) still enters the kernel to sleep and to wake. While the BSP holds `klock` through a long syscall (an fs read over NVMe), a device poll with a deadline (`nvme_q_lock`, the AP call's 10 s wait) or a burst of boot-time work, netd's AP spins. That moves the very jitter the dedicated core exists to remove.
- **The AP call (point 2) and the non-local exits (point 3)** each need a special release path. Without one, the lock leaks or the boot log's contention count depends on timing.
- **Leaving it is a long series of carve-outs** (heap, frames, the wake path, a per-syscall opt-out), each needing a measured counter to justify it. Ownership puts the hot paths (wake, frames) in their final shape now. Only the rows an AP actually touches need any thought, and the rest stay BSP-owned with today's code.

The cost of the decision: forwarded syscalls pay a round trip (two kicks, two switches, two CR3 loads), and the `SYS_LOCAL` list must be justified row by row. Both are off netd's echo path.

### 3. Address-space changes across CPUs (owner-side unmap)

With pinning and ownership, a user address space is loaded only on the CPU its process is on (§2). A CPU that a process leaves loads the kernel PML4 before it publishes the move. Without PCID a CR3 load flushes, and harland never sets `PTE_GLOBAL`. So only one CPU can hold a user space's translations, and an unmap needs no broadcast shootdown. It needs the **owner** to do it. With PCID (§ "PCID" below) tagged entries outlive the switch; an unmap still goes to the owner, which flushes its copy and leaves a generation mark every other CPU acts on at its next load of the space.

The cases that unmap from a space homed elsewhere:

- **`mm/shm.ritz shm_detach_expired` and retire** unmap a holder's mapping, and the holder (netd) may be live on its AP.
- **`syscall/runtime/driver.ritz`'s unmap and quarantine of DMA/MMIO leaves** (`vmm_unmap_page_in`, `vmm_quarantine_page_in`) at driver death touch the driver's PML4, and after #4875 the driver is netd.
- **The kernel half** (PML4[256..511], shared by every address space) is live on every CPU. `vmm_unmap_kernel_page` today runs only at boot (guard pages), but any later kernel-half unmap must reach all CPUs.
- **Lazy CR3.** A CPU that goes idle keeps the last process's CR3 loaded when that process stays on it, so netd waking on the same CPU costs no CR3 load. Its PML4 must not be freed while it is still loaded.

Design (#4880, in `kernel/src/mm/tlb.ritz`):

- **Owner-side unmap on request.** The BSP posts `UNMAP{pid, va, pages}` to the CPU the process is on. That CPU handles it at a safe point: it clears the PTEs, then runs `invlpg` for up to 32 pages if the space is loaded there, or reloads CR3 beyond that. Then it posts `UNMAP_DONE`. The BSP waits for it, and *only then* returns the frames to the PMM (they belong to shm and driver objects the BSP owns). If the process is on the BSP, the unmap is local, as today.
  - The entry point is `tlb_unmap_on(cpu, pid, pml4, va, pages, mode)`, `mode` `TLB_CLEAR` or `TLB_QUARANTINE`. `mm/shm.ritz shm_clear_leaves` (ShmMap's rollback, CapRevoke's `shm_unmap`, `shm_detach_expired`) and `syscall/runtime/driver.ritz unmap_run`/`quarantine_leaves` (DrvDmaFree, exit's `drv_dma_process_end`, `driver_quiesce`) call it with `proc/table.ritz proc_on_cpu(pid)`, which is the BSP for every process until #4881 adds `Proc.on`.
  - The message carries the PML4 itself (`arg[1]`), so the owner looks nothing up. Its edit uses the no-flush walkers `vmm_clear_leaf_in`/`vmm_quarantine_leaf_in`, then flushes once through `vmm_flush_space`. Without PCID that is an `invlpg` batch (or CR3 reload) and only when the PML4 is loaded on this CPU; with PCID it targets the space's PCID even when the space is no longer current, because this CPU may still hold its tagged entries. `vmm_unmap_page_in` and `vmm_quarantine_page_in` use it too.
  - The wait has no deadline. Giving up would free a frame another CPU may still reach, so a slow owner gets one `[tlb] still waiting for ...` line and the BSP keeps waiting. This cannot deadlock (below).
- **A move during the request is harmless.** The process may forward to the BSP after `UNMAP` was posted. Its old CPU already dropped the space before it posted `FORWARD`, so it can still edit the PTEs and needs no `invlpg`. The BSP is waiting and takes only `UNMAP_DONE`, so the process cannot run anywhere until the edit is done.
- **The lazy-CR3 drop at exit.** Exit is forwarded, so the home dropped the space when the process left it (§2). The BSP frees it after its own switch away from the exiting process loads another CR3 or the kernel PML4. No cross-CPU "drop" message is needed. `PC_ACTIVE_PML4` per CPU, written on every CR3 load, lets `vmm_free_pml4` assert that no CPU still has the victim loaded.
  - `mm/vmm.ritz pc_active_pml4[cpu]` is written by `vmm_switch_pml4` (every CR3 load goes through it) before the load, by `vmm_init` on the BSP and by `vmm_cpu_init` on an AP (`ap_entry`; the trampoline loads `vmm_kernel_pml4()`). `vmm_get_current_pml4()` reads this CPU's slot, and `vmm_pml4_loaded_on(pml4, except)` scans them all.
  - The walkers' "current table" is per CPU too (`vmm_pml4_phys()`, formerly one global). A `vmm_*_in` call on an AP points only that CPU's walkers at its table, and `vmm_set_walk_pml4` points them without a CR3 load (the host tests).
  - `vmm_load_kernel_pml4()` is the drop: the CPU a process leaves calls it before it publishes the move. Exit already switches to the kernel's PML4 before it frees (`sys_exit_impl`). #4881's FORWARD and RETURN use the same call.
  - The assert does not panic. `vmm_free_pml4` of a PML4 still loaded anywhere (or of the kernel's) logs `[vmm] vmm_free_pml4: PML4 0x... is still loaded on cpu N: not freed` and leaks the tree rather than free it under a live CR3. `tools/test_tier1_boot.sh` fails a boot on that line.
- **A file's pages leave, or go read-only, by the same request** (`mm/pageround.ritz`). A Clean, an Evict or a Revoke of a memory object is a BSP call. It sets the pages' new state under the object's lock, so that no fault maps them again, then posts `OBJECT{pid, id, pml4, va, object, pages and operation}` to the CPU of each mapper in turn and waits for each `OBJECT_DONE`. The CPU clears the leaves that show the leaving pages, or takes the write bit off them, and flushes once (`mm/filemap.ritz filemap_serve`). The mapping may have changed since the request: a leaf is cleared only if it shows the frame the object's page has. An Evict frees the frames after the last answer.
- **Kernel-half unmaps** post `KERNEL_INVLPG{va, pages}` to every started CPU and wait for every acknowledgement before the frame is reused.
  - The entry point is `tlb_unmap_kernel_page(va)`: `vmm_unmap_kernel_page`, which flushes this CPU, then `tlb_kernel_shootdown`. That posts to every CPU first, so they flush in parallel, then takes the acks in any order, each one settling its CPU's request. It asks for a full flush (`pages` 0), because the unmap may have split a 2 MiB page.
  - The boot-time guard pages (`percpu.ritz cpu_stack_alloc`, `syscall/stack.ritz`) stay on plain `vmm_unmap_kernel_page`. Their frames are never reused, and the CPU a guard protects has not started yet, so it loads CR3 afresh. An AP that started earlier is still waiting in `smp_ap_run`, not at a safe point, so it could not answer a `KERNEL_INVLPG`.
- **Harland never sets `PTE_GLOBAL`.** A global entry survives the CR3 load that the lazy-CR3 drop and every flush above rely on. `test_harland_tlb.py` pins that nothing in `kernel/src` uses it.
- **No deadlock.** As in §2: only the BSP waits, and an AP serves its mailbox at every safe point. A netd spinning in user mode is reached by the kick, which drains the mailbox when it interrupts user mode.
- **Mapping needs no message.** x86 caches no not-present translations, so adding a mapping is never shot down. That is why ShmMap and DrvMmioMap can run forwarded: the process is on the BSP, and the BSP owns its space for the call. `vmm_map_page` flushes only when it replaces a present leaf or adds `PTE_USER` to a present upper entry. The boot test below depends on that: its second map must not flush on its own.

**PCID (AGAST #4878, implemented in `mm/vmm.ritz`).** With PCID a CR3 switch keeps the old space's tagged entries (bit 63 of CR3 set), so "dropping" a space no longer flushes it: a forwarded process leaves tagged entries on both its home and the BSP. The invalidation story replaces the owner-only invariant with generations:

- **Gate.** Enabled only when CPUID.01H:ECX[17] (PCID) *and* CPUID.07H:EBX[10] (INVPCID) are set; `vmm_init` (BSP) and `vmm_cpu_init` (each AP) set CR4.PCIDE. Without both, the plain-CR3 path above is unchanged.
- **IDs.** PCID 0 is the kernel's; `vmm_create_user_pml4` assigns a user space one on the BSP (`vmm_pcid_assign`), so `vmm_switch_pml4` on any CPU only looks it up and the live table needs no lock. IDs come from a FIFO free ring of 1..4095, so a released ID is the last reused. `vmm_free_pml4` retires it (`vmm_pcid_release`) before any frame can be reused. A space with no ID (the live table full) is loaded with a flushing CR3: correct, just uncached.
- **Generation.** Every change that can invalidate an *existing* translation bumps the space's generation (`vmm_pcid_changed`): an unmap, a replacement mapping, a permission change. That is the stale mark. Each CPU records per PCID the generation its TLB reflects (`pc_seen`); `vmm_switch_pml4` runs INVPCID type 1 for the PCID when its record is behind, so a space coming back to a CPU that tagged it earlier finds a valid cache if nothing changed and a fresh one if something did.
- **Owner flush.** An unmap flushes the space's PCID on the serving CPU (type 0 per page, or type 1 past 32) and bumps the generation, so every other CPU flushes at its next load. This is the exchange for the speedup: an unmap no longer needs a broadcast shootdown.
- **Kernel half.** A kernel-half translation is copied into every address space and may be tagged under any PCID. `tlb_unmap_kernel_page`'s shootdown therefore invalidates every context (INVPCID type 2) on every CPU, as `vmm_flush_tlb_all` does locally.
- **Interaction with #4880.** `PC_ACTIVE_PML4` still records the CR3 base only; it is the lazy-CR3 assert, not the TLB mask. The generation/seen pair is the per-CPU mask: a CPU is stale for a PCID exactly while its record is behind.
- **Tests.** `test_harland_pcid.py` runs the bookkeeping (allocation, FIFO reuse, generation marks, capacity fallback) in ring 3 and source-pins the gate, CR3 encoding, INVPCID types and the BSP-only live table. The boot test (`tlb_selftest_all`) is the correctness proof when PCID is on: the owner-side UNMAP must make the AP see the remapped frame, and the lazy-reload check must see the AP's generation mark set by another CPU's remap and cleared by the AP's next load (the BSP reads `pc_seen` vs `pcid_gen` directly, so this holds even where a hypervisor flushes CR3 loads and hides the stale-entry read). `tools/test_tier1_boot.sh kvm` (`-accel kvm -cpu host`) runs it on a CPU with the features; the default `Haswell-v1` boot exercises whichever path QEMU exposes, and must stay green either way.

### 4. Wake-ups across CPUs: lock-free

**The state word.** Each process slot's state is one 64-bit atomic word: `{generation: u32, state: u32}`. The generation is bumped each time the slot is reused, so a stale waker cannot wake a slot's next process. Transitions:

| Transition | Who | How |
|---|---|---|
| (new) → RUNNING | BSP at spawn | fill the slot (`on = home`), then publish the word with a locked store, then kick the home |
| RUNNING → BLOCKED | the process itself, on its home | `xchg`, then re-check its wait condition (below) |
| BLOCKED → RUNNING | any CPU (a waker) | `lock cmpxchg` on the whole word. A failed CAS means the process was already RUNNING or the slot was reused: nothing to do |
| RUNNING → ZOMBIE | the process itself, on its home | `xchg` (§2 "Exit") |

**Every wait loops on its condition.** A process that blocks re-checks what it waits for after it is woken, so a spurious wake (two wakers, or a wake meant for an earlier wait) costs one re-check, never correctness.

**Process-level sleep (eventcount).** ShmWait(handle, seen): register as the latch's waiter, `xchg` the state to BLOCKED, then re-read the latch's sequence. If it is no longer `seen`, CAS back to RUNNING and return. Otherwise switch away.

**The notifier.** ShmNotify is a locked RMW on the latch (`lock xadd` on a sequence; today's shm latches OR event bits in with `lock or`, the same kind of op), then a CAS of the registered waiter BLOCKED → RUNNING, then a kick if the waiter's CPU (its `on`) is idle, or runs batch work the waiter goes before (both below). The IRQ latches (`irq_objects`) follow the same pattern, with MSI-X dispatch as the notifier. On TSO both sides do a locked RMW between their store and their load, so at least one side sees the other's store: the sleeper sees the new sequence, or the notifier sees BLOCKED. No wake-up is lost. With a plain store for the sleeper's announce (or the idle CPU's, below), x86's store buffer lets both miss. The notifier's bump needs no lock for this: its `notify.wake` CAS is a locked op that drains the bump before it reads the state, so the model finds no lost wake with a plain bump. It stays locked so two notifiers' bumps both count.

**CPU-level sleep.** Each CPU's idle loop does the same handshake against its own work:

1. With IF=0, `xchg pc_idle, 1`.
2. Re-check: the mailbox non-empty, or any process on this CPU RUNNING? If so, set `pc_idle = 0`, drain the mailbox and run the process. The mailbox comes first: a forwarded process is picked from its published `on` word, not its message, so a CPU that always found one would leave the `FORWARD`s in the ring until it filled and their senders spun. The re-check repeats for the CPU's poll window, `IDLE_POLL_US` (500 µs) or 0 on a busy host (below), before the halt. Each look runs with IF=0, and interrupts open between looks; the last look's miss leaves IF=0, so a kick after it stays pending.
3. Otherwise `sti; hlt`. A kick sent after step 1 is held pending while IF=0. `sti`'s interrupt shadow delivers it right after `hlt` starts, so it is never lost.

A waker that made a process on another CPU RUNNING reads that CPU's `pc_idle` after its CAS, which is a locked op and therefore a full barrier. It sends the kick only if `pc_idle` is 1. Mailbox posts always kick (§2), because they are rare.

**Two classes.** A process is interactive or batch (`Proc.batch`, fixed before it starts). A spawn_io with `SPAWN_BATCH` makes a batch process and its children are batch too; everything else is interactive. `proc_pick_next` takes an interactive process before a batch one, round robin within each class.

- **A wake preempts batch work.** A pick that chooses batch work announces it with a locked op (`xchg proc_runs_batch, 1`), then looks once more for an interactive process, as the idle loop does with `pc_idle`. A waker reads the word after its CAS. If it is 1 and the woken process is interactive, the waker sets the CPU's `proc_repick` word and kicks it: the kick's safe point (§2), or the end of the syscall it landed in, picks again. No other wake to a busy CPU sends an IPI.
- **A wake from the CPU's own interrupt** cannot kick itself with `cpu_kick`. A device interrupt runs on a stack all of them share, so it cannot switch either: `sched_user_irq_end` sends the CPU its own kick vector, which lands on the process's kernel stack as the interrupt returns to user code.
- **Batch work does not starve.** Each tick that finds batch work runnable but not running counts (`proc_tick`). After `BATCH_PATIENCE_TICKS` (10) in a row batch work goes first until the next tick, so beside an interactive process that never sleeps it gets one tick in eleven. In its turn it is not announced, so a wake does not cut the turn short.
- **What this does not do.** Kernel code is not preempted: an interactive process still waits for a compiler's syscall already running on the BSP to end.

**Consequences:**

- **A CPU polls only while the host leaves it alone** (`proc/idlepoll.ritz`). On an oversubscribed host two vCPUs can share one real CPU, and the poll then holds it from the vCPU it waits for: a forwarded syscall took the whole poll and a wake, about 610 µs instead of 20. Each CPU registers for KVM's steal time (`arch/x86_64/steal.ritz`, `/sys/cpu/<n>/steal_ns`). One that lost over 100 µs since it last went idle halts at once for the next 100 ms. TCG and bare metal count no steal time, so a CPU there always polls.
- A process that is already RUNNING gets no IPI. A wake to a busy CPU (not idle) sends none either, unless that CPU runs batch work and the woken process is interactive: the process runs at that CPU's next pick. netd is interactive, so spinning in user mode it is never interrupted by notifies it does not need.
- The BSP-only gates go away (#4881). The three `lapic_is_bsp` tests in `waitset.ritz` become "CAS the owner, kick its CPU if idle", and `waitq_can_park` becomes "a current process on this CPU". The AP call runs on the idle context since #4879, which has no current process, so its driver wait still cannot park; no IRQ handler calls a driver wait.
- **The shm detach sweep stays on the BSP.** It edits BSP-owned shm rows and may post `UNMAP` and wait, so only the BSP runs it: its tick over CPL 3, its idle loop, and a wait collecting on the BSP. A wait on an AP leaves it to the BSP, and the tick over kernel code wakes only holders on the BSP to sweep.
- **A reply wait keeps the moves it meets.** A `FORWARD` or `RETURN` that arrives while the BSP waits for a reply (`mbox_wait_reply`, `tlb_next_reply`, `ap_wait_reply`) is counted as the move it is (`mbox_set_aside`), not dropped as a stray. A `NET_PUBLISH` it meets is kept and served at the next drain, so its sender's one-in-flight gate reopens. A `KERNEL_INVLPG` is answered at once and any other request is kept (`mbox_kept_request`), as "No deadlock" above says.
- **The LAPIC watchdog is per CPU** (`arch/x86_64/lapic_timer.ritz`): each CPU's rides its own tick when that runs, else is a one-shot that hands the timer back to the tick when it stops. Only the BSP's wakes a parked driver wait (`BLOCK_IRQ`).
- **Shm detach timeouts stay on the BSP's tick**, scanned there for every slot and woken through the same CAS and kick. **Wait-set deadlines do not**: `waitset_tick` runs off every CPU's own tick, so a deadline homed on an AP is served by that AP's tick even while the BSP cannot run one at all (a busy-BSP window spinning with interrupts off). A deadline due before a CPU's next tick is met by an early one-shot on that CPU's timer (`lapic_timer.ritz` `deadline_arm`), aimed at park, at every idle look and at every fire; it wakes the sleeper without counting as a tick.
- **An AP's own LAPIC tick** runs while it has two or more live homed processes, to preempt between them, or while any process anywhere holds an armed wait-set deadline, so a deadline can be served even where the BSP's tick cannot reach. `sched_ap_tick_update` re-checks this at every idle-loop look and safe point, not only on an explicit kick, so a newly armed deadline turns the tick on within one idle poll. A lone pinned netd with nothing armed sees no timer interrupts at all. A guest whose `VmTimer` is armed also turns its AP's tick on (`sched_guest_tick`, from the vCPU run loop), and the idle loop's check stops it once the guest has left. So a start of a second process homed there, and a kill of a process running there, kick that CPU even when it is busy (§5).

The other direction (an AP-side event waking a BSP process: netd notifying an app) is the same path, mirrored.

#### The host test of the protocol

`test/test_smp_proto.ritz` (#4879 slice 2) is a small model checker on the host. It models TSO directly: each virtual CPU has a FIFO store buffer that drains at a nondeterministic step or at a locked op or `mfence`, and loads see their own buffer first. It enumerates every interleaving of short op lists that transcribe the kernel code step for step. Each kernel site cites its model step in a comment, and the model's op lists live next to the code they mirror in review.

- **Sleep/wake:** a sleeper (the eventcount ShmWait) and a notifier, then two notifiers. Every final state where the notifier finished must have the sleeper RUNNING, or sitting in `hlt` with a kick pending.
- **CPU idle:** the idle handshake against a waker and a mailbox producer.
- **Batch pick:** a CPU that picks batch work against a waker of its interactive process.
- **Mailbox:** two producers and the consumer on a 2-slot ring, so the ring wraps. No message is lost or duplicated, each body is read whole, and order is FIFO per producer.
- **Mutation-checked.** Each break must turn its own case red: a plain store instead of `xchg` for any announce; the producer storing `seq` before the body; the consumer freeing the slot before it copies the body; the waker not reading `pc_idle` (no kick); `sti` placed before the re-check.

The model checks the protocol, not the compiled kernel. The boot tests (§6) exercise the real code.

### 5. Spawn-time placement

- **Kernel-only API.** `process_spawn_program_on(path, cpu)` sets `Proc.home` in `proc_new_child`, before `proc_start`. The spawn runs on the BSP, which owns the process table. The child first runs on its home CPU, when `proc_start`'s kick reaches it. Its first switch is the trivial move: it has never run, and its rows pass from the BSP to its home when the state word is published.
- **`place_pinned(want)`** returns `want` if it is a started AP. Otherwise it returns the *last* started AP (highest `cpu_map` index with `cpu_map_started`), so the BSP and low CPUs stay for everything else. With no started AP (-smp 1, or every AP failed to boot) it returns the BSP. netd then runs exactly as it does today, which is the fallback #4877 requires.
- **netd (#4877, built).** `net/ring1.ritz ring1_spawn_netd` places netd at `place_pinned(-1)`, "the last AP". It spawns netd held (`process_spawn_program_held`: made, `PROC_NEW`, its rows still the BSP's) and grants it the NIC. It writes `DriverBoot` with `cpu` and `poll_us` (RING2_NET.md "Polling on a dedicated core"), aims the NIC's MSI-X entries at the home's APIC ID (`drivers/nic.ritz nic_msix_aim`), and only then starts it there (`process_start_on`). A plain pinned spawn starts the child at `proc_start`'s kick, before its grants exist. The log says where: `[net-ring1] /bin/netd pid P on cpu K` and `[msix] NIC entries 0-2 aimed at cpu K (APIC ID A) for netd`. An entry no MSI can aim there puts all three back on the BSP, and the BSP's interrupt then wakes netd with a kick. The restart path (#4745) respawns onto the same home, held the same way, where the entries still point. The `\harland\netd-cpu=N` option this section once named is not built: the loader's markers carry no values, and "the last AP" is the only placement.
- **Reserved, not exclusive.** `ring1_spawn_netd` reserves netd's AP (`proc/place.ritz place_reserve`). A user spawn goes there only when every other started CPU carries more runnable processes (below), so netd shares its core only on a machine already busier than it. A later user affinity API must refuse a CPU the kernel reserved.

#### User spawns: the least-loaded CPU (AGAST #5941)

Every process a user spawns (`spawn`, `spawn_args`, `spawn_bg`, `spawn_io`) is homed at spawn, and stays there: placement only, no migration and no balancer.

- **The policy** is `proc/place.ritz place_pick`, a pure function of one snapshot per CPU (`CpuLoad`: started, runnable, reserved), host-tested in `test/test_place.ritz`. It picks the started CPU with the fewest RUNNING processes homed on it. A tie goes to the lowest index, so with nothing else running a process stays on the BSP, where its syscalls are not forwarded: an interactive shell's commands cost what they did before. A reserved CPU (netd's) wins only when its count is strictly below every other started CPU's.
- **The snapshot** is `syscall/runtime/process.ritz spawn_home`, on the BSP, where every spawn runs (spawn is forwarded). It counts `proc_runnable_homed(cpu, skip)` for each started CPU. The BSP is always started, whatever `cpu_map_started` says about it. A blocking spawn (`spawn`, `spawn_args`) leaves the caller out (`skip`): it sleeps until the child exits, so its CPU is the child's.
- **`place-ap`.** A boot with this kernel word homes every user spawn on an AP instead (`place_pick_ap`): the least-loaded started AP that is not isolated, an unreserved one on a tie, the BSP only with no AP. The lx net boot uses it to run lx's guest on netd's AP (`tools/test_lx_linux_boot.sh`).
- **Batch spawns.** A spawn_io with `SPAWN_BATCH` (`Command.batch()` in ritzlib) gets the `place-ap` pick on any boot (`place_home` with `Placement.Batch`). rz sets it for its compile, assemble and link steps, so a guest build leaves the BSP to Prism and the shell; an unflagged spawn still keeps a tie on the BSP. The flag also makes the child batch work, which any interactive process on its CPU goes before (§4). A `place-ap` boot changes only the home. `tools/test_selfbuild_boot.sh` checks that no ritz1, rllvm or rld of the guest's build is homed on the BSP (`/sys/proc/<pid>/home`).
- **What stays on the BSP:** init and the kernel's own spawns (`process_spawn_program`, the boot-test images), and `spawn_traced`, which the debug stub starts on the BSP.
- **Starting on a busy CPU.** `proc_start` used to kick the home only if it idled (§4's rule for a wake). A lone process spinning on an AP has no tick (§4), so a second process placed there would wait for a syscall that might never come. A start homed on another CPU now sets that CPU's `proc_repick` flag and kicks it, busy or not. The kick lands at CPL 3, where `sched_user_safe_point` takes the flag (`proc_take_repick`), starts the AP's tick (two homed processes now) and picks the newcomer. A kick that lands in the kernel leaves the flag for the end of that syscall, and an idle AP's loop finds the process anyway.
- **A kill reaches a busy CPU.** `proc_mark_exit` used to rely on the target's next return to user, which a tickless spinning AP never makes. A RUNNING process on another CPU is now kicked there. The kick's return to user runs `reap_if_marked`, and the process exits with its status.
- **Ctrl-C on the console.** The console's Ctrl-C killed the process its CPU interrupted, if that process was in the foreground. A foreground homed on an AP is never the one the BSP's COM1 or keyboard IRQ interrupts. With a named foreground (`TTY_FG_CHILDREN`, `TTY_FG_PID`), a Ctrl-C the running process does not take now marks the whole foreground to exit (`tty/fg.ritz tty_fg_mark_exit`), as a pseudo-terminal's Ctrl-C already did, even when the IRQ came from the kernel or the idle loop. With no foreground named, nothing changes. `read(0)` returns at once for a process so marked.
- **The cost.** A process on an AP runs its `SYS_LOCAL` calls there and forwards the rest (§2): two moves per forwarded call. Compute gains a CPU. A syscall-heavy process placed away from the BSP pays the forwarding, and only when something else was already running there.

### 6. Boot tests

| Test | Where | Checks |
|---|---|---|
| `test/test_smp_proto.ritz` (host) | the harland host tests (#4879) | the protocol of §4, mutation-checked |
| `[mbox] round trip OK: cpu K answered N pings` | test-tier1, test-smp (#4879) | `init_smp` sends 64 pings to every started AP (more than the 16-slot ring, so it wraps; 8 in flight) and each AP drains its mailbox from its idle loop and replies. At -smp 1 the line is `[mbox] no APs to ping`. Mutations: the AP's drain not replying, and a post without its kick, each turn the boot red. The existing AP-call NVMe line still passes, now over the mailbox |
| `[smp] syscall stacks OK` (existing) | test-smp, test-tier1 | unchanged: the Smp syscall runs locally on every CPU |
| `[tlb] owner unmap OK: cpu N saw the unmap` | test-smp, test-tier1 (#4880) | `apcall.ritz tlb_selftest_all`, on every started AP. A first AP call loads a test PML4 on the AP, maps VA → frame A and reads A's marker. The BSP checks that `PC_ACTIVE_PML4` shows the PML4 loaded there, then posts `UNMAP{va}` and waits for `UNMAP_DONE`. A second AP call maps VA → frame B, which flushes nothing, and reads B's marker. Mutation: the owner skips the `invlpg`, and the second read sees the stale A (`FAIL: cpu N read the stale frame`). At -smp 1 the line is `[tlb] no APs for the owner unmap` |
| `[tlb] kernel invlpg OK: cpu N saw the unmap` | same (#4880) | The AP reads a kernel-half VA mapped to A. The BSP runs `tlb_unmap_kernel_page` (a `KERNEL_INVLPG` to every AP) and maps the VA to B, and the AP must read B. Mutations: the AP skips the flush for `KERNEL_INVLPG`, and this line alone fails |
| `[tlb] lazy reload OK: cpu N saw the unmap` | same (#4878) | The PCID stale mark at the next load. The AP drops the test PML4 (the lazy-CR3 drop) but, with PCID, keeps its tagged entries; the BSP (not the owner, so it flushes nothing there) clears the VA and remaps it to the other frame; the AP loads the space again. Two checks: the BSP sees the AP's generation behind after the remap and no longer behind after the load (`the remap left no stale mark` / `the load did not clear the stale mark`), and the AP reads the new frame. The generation half catches a missing `vmm_pcid_changed` or load-time flush on any CPU; the read half also catches a stale TLB entry where the CPU preserves tagged entries (a hypervisor that flushes CR3 loads makes it pass trivially, and the generation half still runs). Last, the AP loads the kernel PML4 again, and the test PML4 must be loaded nowhere before `vmm_free_pml4`; skip that drop and the assert fires and the boot fails |
| `[smp-user] concurrent syscalls OK: cpu0 N cpuK M, forwarded F` | `\harland\smp-user`, test-smp (2 CPUs), test-tier1 (4) (#4881) | One process on the BSP and one on the last AP each make 100k calls to a forwarded test syscall that bumps a non-atomic BSP-owned counter, and 100k `SYS_LOCAL` calls that bump the CPU's own counter. Both totals are exact and the windows overlap. Every 10 s while they run the BSP logs `[smp-user] progress: N of 200000 forwarded bumps`: each forwarded call is two cross-CPU wakes, and under TCG on a loaded host the test runs for minutes. Mutation: mark the forwarded test syscall `SYS_LOCAL`, and counts are lost |
| `[smp-user] cross-CPU wake OK: woken on cpu K by cpu 0, on cpu 0 by cpu K` | same | Each process gets its shm handle from the kernel after it started, the AP process's by `CAP_INSERT` (exactly one served on K). The AP process parks in ShmWait, the BSP process ShmNotifies once the waiter is parked and its CPU idles, and the wakee resumes on its home CPU; then the reverse, a wake made on an AP. Neither exits before both waits returned (an exit's `PEER_CLOSE` would wake the other from the BSP), and each wait must return within 1 s of its notify, as its 5 s deadline's wake would collect the bit too. Mutations: no kick in the wake, and the boot stalls; a ShmNotify on an AP that wakes nobody (`FAIL: the BSP waiter was woken only by its deadline`); a grant written by the BSP straight into the AP's table (`FAIL: ... (CAP_INSERT)`) |
| `[smp-user] cpu time OK: cpu K busy B%, idle cpu J busy I%` | same | A process spinning on `SYS_LOCAL` calls on the last AP keeps it over 90% busy for 1 s by `proc/cputime.ritz` (`/sys/cpu/K/busy_ns`), while an AP with nothing homed reads under 10%; at 2 CPUs there is no such AP and the idle half is left out. Mutation: drop the idle-entry stamp in `sched_ap_enter`, and the quiet AP reads busy |
| `[smp-user] clock OK: cpu K monotonic forwarded 0, realtime forwarded 0` | same | A process on the BSP and one on the last AP each read CLOCK_MONOTONIC twice. Each read is at least the kernel's `time_ns` from before the spawns, the second is at least the first, and the kernel's read after both exit is at least both. `/sys/syscall/<ClockGettime>/forwarded` does not move, and the AP process's own forward count is its exit alone. The AP then reads CLOCK_REALTIME once: the counter still does not move, and the sample it reports lies between the kernel's `realtime_ns_now` before the spawn and after its exit. Mutation: forward every ClockGettime, and the counter moves; offset the AP's wall clock, and its sample falls outside the kernel's |
| `test/test_fs_publish.ritz` (host) | `./rz test harland` | the publication gate above: a reader that entered overlaps no mutate, a writer waits while `readers != 0`, and a reader that sees the generation change does not walk. The gate is the store's: a fork's write and a fork's drop close the gate of the store they share with the live tree, and a namespace on any other store takes none. Mutation: drop the second load of `gen`, and that reader walks over the writer; key `LiveGate` off another store, and the fork's write leaves the gate open; drop `namespace_drop`'s bracket, and the drop does |
| `test/test_write_local.ritz` (host) | `./rz test harland` | a Write stays on the caller only when `write_stays_in_buffer` (`fs/wcommit.ritz`) finds its bytes inside the buffer the fd already has: past its capacity, before its start, or with no buffer it forwards. Mutation: drop the start check, and a write before the run stays |
| `test/test_fs_parked.ritz` (host) | `./rz test harland` | a parked hold keeps a rewritten file's old bytes until the settle frees them, and a full list refuses a hold. Mutations: a settle that releases nothing, and a park that releases at once, each fail it |
| `[smp-user] fs OK: cpu K lstat forwarded 0, read forwarded 0, close forwarded 0` | same | An AP process Lstats one runtime-tree path N times, Reads an already-open runtime-tree file N times and Closes it. None of `/sys/syscall/<Lstat>/forwarded`, `<Read>` and `<Close>` moves. Then a forwarded `SmpUser` call records the file's blob refcount on the BSP: it must equal the count before the open, and so must the count after the process exits. Open and the process's Exit still forward. Mutations: forward those Lstats, Reads or the Close, and the matching counter moves; drop the settle at forward, and the recorded refcount is one high |
| `[smp-user] pool fs OK: cpu K lstat forwarded 2 of 8, read forwarded 1 of 5, fstat forwarded 1 of 5, close forwarded 0` | same | An AP process Lstats a `/home` file and a missing name four times each: the first of each forwards. It opens the file and Reads and Fstats it four times with no forward; a process on the BSP then appends to it, and the reader's next Fstat and Read forward and see the new size and bytes. Its Close is parked, and once it has exited the held bytes are back where they were. A file then made at the missing name is no longer answered as missing. Mutations: count no file changes, and the reader sees the old file; hold no copy, and the Reads forward; forget no name, and the made file stays missing; free no parked copy, and the held bytes stay up |
| `[smp-user] home lock OK: an open file's copy wiped` | same | A home is unlocked, a file in it held, and the home locked: the copy is no longer served and every byte of it is zero, and a missing name kept for the home is forgotten. Mutations: a lock that wipes no copy, and one that forgets no name |
| `[smp-user] single CPU: pinned spawn ran on the BSP` | an -smp 1 boot (#4881) | the placement fallback |
| `test/test_proc_pick.ritz` (host) | `./rz test harland` | the two classes (§4): interactive before batch, round robin within each, the batch turn and its end, inheritance, and which wakes kick a busy CPU |
| `test_prism_boot.sh`, stage `build` | gate step | the pointer flicked while the guest's `rz build -j 4` builds steven: at most 10% of the arrow's placements late by the session's own time (KVM, and a host that let QEMU run at least 60% of the flicks), and no `[mbox] full` line |
| `test/test_place.ritz` (host) | `./rz test harland` (#5941) | `place_pick`: the BSP on a tie, the least-loaded started CPU, a CPU that did not start skipped, netd's CPU only when every other carries more, and six loops on four CPUs (netd's among them) reaching all four. The process model (`ritz0/tests/test_harland_process_model.py`) holds the kicks: a start homed elsewhere kicks that CPU and leaves one `proc_repick`, and a kill of a process running elsewhere kicks its CPU. Mutation: drop the kill's kick, and that claim fails |
| `[spread_test] PASS: 6 loops on N CPUs` | init's Tier-1 suite, `/test/spread_test` (#5941) | Six `/test/spin` loops through `spawn_io`, each homed at spawn. `/sys/proc/<pid>/cpu` (the APIC ID it last ran on) must cover every started CPU's APIC ID within 5 s. Then each is killed where it runs and collected with 137. `proc_ctl_test`'s kill of a running `/test/spin` now lands on an AP too |
| netd on an AP, its CPU index in the log, an echo answered while the BSP is busy | `tools/test_msix_boot.sh` vtd and e1000e boots (-smp 4), `\harland\netd-busy` (#4877) | `[net-ring1] /bin/netd pid P on cpu 3`, the MSI-X aimed there, `[netd] polling on cpu 3`. Then the `netd-busy` window: the BSP spins with interrupts off for 3 s and `net_latency_wire.py` gets all 10 timed echoes back. Mutations: leave the MSI-X on the BSP, or leave the BSP without an idle context for the return home (netd then stays on the BSP after its first forwarded call), and every echo is lost |

"Two user processes in syscalls at once on two CPUs" now means real concurrency: the AP's `SYS_LOCAL` calls run while the BSP runs its own syscalls, and the forwarded calls prove the BSP serializes what it owns. #4192's `[smp] syscall stacks OK` line still proves raw concurrent SYSCALL entry on distinct stacks.

## Implementation order

Each step lands green at -smp 1, 2 and 4.

1. **#4879: per-CPU state, the lock-free wake, the mailbox, the leaf locks.** Processes still run only on the BSP, so behaviour does not change. The steps:
   - Slot state as the atomic word of §4, with the CAS wake and the eventcount sleep in ShmWait and the IRQ latches.
   - `proc_cur`, `fs_current`, the scheduler counters and the syscall count per CPU, through the `cpu_index` hook (§2 point 5).
   - An idle context per CPU, on its own guard-paged stack (`percpu.ritz CPU_IDLE`, the seventh per-CPU stack), with the idle handshake. `sched_block` with nothing runnable and `sched_exit` switch to it; until `sched_start` makes it, a boot self-test that blocks idles in place as before. The AP's boot-time idle loop runs the same handshake for its mailbox.
   - `sync/mbox.ritz` and `KICK_VECTOR`, with `apcall.ritz` rebuilt on them.
   - The `SYS_LOCAL` flag in the dispatch table, unused while every process is on the BSP.
   - Per-CPU frame caches and `pmm_lock`.
   - `klog_lock` with `klog_irqsave`.
   - The host protocol test.
2. **#4880: owner-side unmap and the lazy-CR3 drop.** `UNMAP`/`UNMAP_DONE`, `KERNEL_INVLPG`, `PC_ACTIVE_PML4`, a CPU loading the kernel PML4 when a process leaves it, and the `vmm_free_pml4` assert. Tested through the AP call, so it needs no AP process. Done: `mm/tlb.ritz`, the per-CPU `mm/vmm.ritz` state, and the shm and driver unmaps routed through `proc_on_cpu`. #4881 makes `proc_on_cpu` read `Proc.on`, and calls `vmm_load_kernel_pml4` in FORWARD and RETURN.
3. **#4881: APs run pinned processes on this model.** The pieces:
   - `Proc.home` and the per-CPU pick.
   - The AP idle loop on the scheduler.
   - The AP tick, only when needed.
   - `Proc.on`, syscall forwarding (`FORWARD`/`RETURN`, Exit and kills included) and `CAP_INSERT`.
   - The BSP gates dropped.
   - `process_spawn_program_on`/`place_pinned`.
   - The `\harland\smp-user` boot tests.

   Landed in slices. The first: `Proc.home` and `Proc.on` with the per-CPU pick (`proc/table.ritz`), the AP idle loop on the scheduler (`proc/sched.ritz sched_ap_enter`), the AP tick, forwarding (`sched_forward`/`sched_return_home`, finished on the idle context by `sched_finish_move`; Exit and kills forward in `sys_exit_impl`), the mailbox drain at return to user (`sched_user_safe_point`), `process_spawn_program_on`/`place_pinned`, and boot tests (a) and (c) (`syscall/runtime/smp_user.ritz`, `kernel/smp_user_stub.s`). The second: the BSP gates dropped (`proc/waitq.ritz`, `proc/waitset.ritz`), `CAP_INSERT` (`cap/table.ritz`, `sync/mbox.ritz`), the detach sweep kept on the BSP, and boot test (b). Still to come: the `\harland\pin-cpu=N` boot option.

Then #4877 (netd on its own AP) built on all three, and on #4876's batched wait. It found two gaps in #4881 and closed them. A pid 1 kernel wait that yields never reached a safe point, so a FORWARD waited; `sched_yield` now drains the mailbox, since a yield already lets other processes change owner state. And a move off a CPU with no idle context was a no-op, so the BSP, before `sched_start`, could not send a forwarded process home; `sched_move` now makes the idle context.
