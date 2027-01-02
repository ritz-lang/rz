# /sys: the kernel's read-only view (AGAST #5096)

`/sys` is the third tree of `fs/route.ritz` (`Tree.Sys`). Everything at or
below it is generated when it is read, never stored, and it is read-only: a
write, create, truncate, unlink or rename under `/sys` fails with
`Errno.Perm` (`-1`). Reading it needs no new syscall — `open`, `read`,
`stat`, `getdents64` and `readdir` are the same calls every other tree uses.

A file's text is **one value with a trailing newline**. `open` snapshots it
into the fd: a read after the live data changes (the log grows, a process
exits) still sees the value taken at open, so one read sees one consistent
result. A directory has no value; `getdents64` and `readdir` list its live
children.

The table below is the specification. It is copied from
`kernel/src/fs/sys.ritz`'s `SYS_TABLE`, and
`ritz0/tests/test_harland_sys_doc.py` fails if the two drift — the module
and this page name the same files, kinds, formats and one-line descriptions.

| Path | Kind | Format | Value |
|------|------|--------|-------|
| `/sys` | Dir | Dir | the kernel view's root |
| `/sys/klog` | File | Klog | the whole kernel log ring, oldest first (dmesg) |
| `/sys/names` | File | Names | one line per service name: the name, its state (serving, frozen, adopting or orphaned), its server's pid and its standby's |
| `/sys/proc` | Dir | Dir | table, then one directory per live process, named by pid |
| `/sys/proc/table` | File | ProcTable | one line per process listed: pid, ppid, job, state, cpu_ns, mem_bytes (- when unknown), io_read_bytes, io_write_bytes, syscalls, forwards, name, cmdline, tab-separated; a byte below 0x20 in name or cmdline is a space |
| `/sys/proc/<pid>` | Dir | Dir | a process's files: name, pid, ppid, state, cwd, cpu, cmdline, job, cpu_ns, mem_bytes, io_read_bytes, io_write_bytes, forwards, home, syscalls, class |
| `/sys/proc/<pid>/name` | File | ProcName | the process's name |
| `/sys/proc/<pid>/pid` | File | ProcPid | the process's pid |
| `/sys/proc/<pid>/ppid` | File | ProcPpid | the pid of its parent, 0 for init |
| `/sys/proc/<pid>/state` | File | ProcState | NEW, RUNNING, BLOCKED or ZOMBIE |
| `/sys/proc/<pid>/cwd` | File | ProcCwd | the process's working directory |
| `/sys/proc/<pid>/cpu` | File | ProcCpu | the APIC ID of the CPU it last ran on |
| `/sys/proc/<pid>/cmdline` | File | ProcCmdline | its arguments, NUL-separated; empty when spawned with none |
| `/sys/proc/<pid>/job` | File | ProcJob | the id of the job it belongs to, set at spawn; 1 is init's root job |
| `/sys/proc/<pid>/cpu_ns` | File | ProcCpuNs | ns it has run on a CPU since it started, the hypervisor's steal left out |
| `/sys/proc/<pid>/mem_bytes` | File | ProcMemBytes | bytes of RAM its own pages hold now, not shared or device memory |
| `/sys/proc/<pid>/io_read_bytes` | File | ProcIoReadBytes | file bytes it has read since it started |
| `/sys/proc/<pid>/io_write_bytes` | File | ProcIoWriteBytes | file bytes it has written since it started |
| `/sys/proc/<pid>/forwards` | File | ProcForwards | syscalls it made on an AP that were forwarded to the BSP |
| `/sys/proc/<pid>/home` | File | ProcHome | the index of the CPU it is homed on, set at spawn; its user code runs only there. Batch work's may change |
| `/sys/proc/<pid>/syscalls` | File | ProcSyscalls | syscalls it has made since it started; flat while it busy-polls |
| `/sys/proc/<pid>/class` | File | ProcClass | service, interactive or batch: how soon it runs, set at spawn |
| `/sys/cpu` | Dir | Dir | one directory per CPU, plus count and table |
| `/sys/cpu/count` | File | CpuCount | the CPUs the MADT recorded |
| `/sys/cpu/table` | File | CpuTable | one line per CPU: cpu, apic_id, started, busy_ns, idle_ns, tab-separated |
| `/sys/cpu/<n>` | Dir | Dir | a CPU's files: apic_id, started, busy_ns, idle_ns, steal_ns, isolated, forwards, wakes, kicks, stretch, stretches, over_budget, forward_kinds, time |
| `/sys/cpu/<n>/apic_id` | File | CpuApicId | that CPU's Local APIC ID |
| `/sys/cpu/<n>/started` | File | CpuStarted | 1 once the CPU has started, else 0 |
| `/sys/cpu/<n>/busy_ns` | File | CpuBusyNs | ns busy since the CPU joined the scheduler |
| `/sys/cpu/<n>/idle_ns` | File | CpuIdleNs | ns idle since the CPU joined the scheduler |
| `/sys/cpu/<n>/steal_ns` | File | CpuStealNs | ns the hypervisor kept the CPU from running when it could; 0 where none counts it |
| `/sys/cpu/<n>/isolated` | File | CpuIsolated | 1 if the boot line isolated the CPU (isolate=), else 0 |
| `/sys/cpu/<n>/forwards` | File | CpuForwards | syscalls made on it that were forwarded to the BSP; 0 on the BSP |
| `/sys/cpu/<n>/wakes` | File | CpuWakes | `switch=N kick=N wait=N`: the wakes of processes on it since boot, by path: run next on a CPU the waker lent, a kick to pick again at once, or none until its next pick |
| `/sys/cpu/<n>/kicks` | File | CpuKicks | `user=N user_ns=N idle=N idle_ns=N kernel=N kernel_ns=N`: kick IPIs taken since boot and their summed time from the sender's ICR write to the handler, by where each landed; kernel ones may include time with interrupts off |
| `/sys/cpu/<n>/stretch` | File | CpuStretch | `ns=N site=S`: the longest stretch since boot the CPU ran kernel code without a switch point, from an entry from user mode or a switch onto a process until its return to user mode, its next switch, a point where it could have switched, or idle, less the time the hypervisor kept the CPU, and what it was for: `syscall:<nr>`, `forward:<nr>` (a forwarded call, on the CPU it came from or the BSP serving it), `vector:<n>` (an interrupt or exception from user mode, or the longest interrupt handler when handlers took more than half of the stretch) or `kernel`; a resumed process's stretch carries the site of the call it resumes, and time in a guest counts; `ns=0 site=kernel` before the first |
| `/sys/cpu/<n>/stretches` | File | CpuStretches | one line a duration bucket, `from_ns=F count=N site=S`: the stretches (as in stretch) since boot whose length is at least F ns and under the next line's F, the last line's unbounded; S is the site of the last one counted, `kernel` while N is 0. The second line's F is the 100 us budget and each line after doubles it, so the lines from the second count the stretches over budget; counts only rise, and a window's are the difference of two reads |
| `/sys/cpu/<n>/over_budget` | File | CpuOverBudget | one line a site over budget, `site=S count=N longest_ns=N`: the stretches (as in stretch) of at least the 100 us budget since boot, by what they were for, and the longest of them, in the order the sites first went over; the last of 64 lines also counts every site past the table, under the site of its longest. Counts only rise; `site=kernel count=0 longest_ns=0` before the first |
| `/sys/cpu/<n>/forward_kinds` | File | CpuForwardKinds | one line a count, `<call> <kind> N`: the Reads, Writes and Closes made on the CPU and forwarded to the BSP, by the kind of fd each named (`console`, `pipe`, `pty`, `null`, `pool_op`, `pool_file`, `pool_dir`, `sys`, `runtime_file`, `closed`), then `open <branch> N` on the BSP's file only: the forwarded Opens and Openats by the branch of the open they took (`refused`, `passage`, `null`, `sys`, `pool`, `runtime_dir`, `runtime_create`, `runtime_file`); counts only rise |
| `/sys/cpu/<n>/time` | File | CpuTime | `user=N syscall=N forward=N vector=N kernel=N irq=N idle_irq=N`, in ns since boot: time in user mode, then in stretches (as in stretch) for its own processes' system calls, for forwarded ones, for exceptions and interrupts from user mode and for no user cause, each less the interrupt handlers inside it, which are irq; idle_irq is handlers on the idle context, which idle_ns includes. Only finished spans count. On the BSP's file, then one `call=<nr> ns=N` line per syscall with forwarded time: the part of forward serving that call; counts only rise |
| `/sys/mem` | Dir | Dir | the memory counters |
| `/sys/mem/free_pages` | File | MemFreePages | pages free now |
| `/sys/mem/total_pages` | File | MemTotalPages | pages the allocator manages |
| `/sys/mem/free_bytes` | File | MemFreeBytes | free_pages times 4096 |
| `/sys/mem/heap_used` | File | MemHeapUsed | kernel heap bytes mapped |
| `/sys/mem/low_water` | File | MemLowWater | the fewest pages free at once since boot |
| `/sys/mem/heap_uses` | File | MemHeapUses | heap_used split by what holds it, `name=bytes` a space apart: ram_files (RAM-tree file and directory contents), ram_nodes (the rest of the RAM tree's store: its slot table, index, name cells and scratch), boot_files (initramfs files adopted in place), held_files (copies of pool files held open), goliath (the pools' record caches and loaded tree nodes, at 16 KiB a node), ritzlib (the rest of ritzlib's heap: kernel Vecs, Strings and maps, its slabs' free room included), tables (per-process fs state, fd tables, cap tables), other (every other block, freed arena space not yet trimmed included) and free (arena bytes free now) |
| `/sys/pool` | Dir | Dir | the kernel's fixed-size pools, one file each: `<in use> <cap>` |
| `/sys/pool/pipes` | File | PoolPipes | pipes open, and the most there can be |
| `/sys/pool/procs` | File | PoolProcs | process slots taken, zombies included, and the most there can be |
| `/sys/pool/jobs` | File | PoolJobs | jobs live or ending, the root job included, and the most there can be |
| `/sys/pool/exchanges` | File | PoolExchanges | app exchanges whose app still holds its handle, and the most there can be |
| `/sys/pool/shm` | File | PoolShm | shared memory objects in use, and the most there can be |
| `/sys/pool/channels` | File | PoolChannels | IPC channels open, and every process's quota of them together |
| `/sys/pci` | Dir | Dir | one directory per device, named by PCI address |
| `/sys/pci/<addr>` | Dir | Dir | a device's files: vendor, device, class, driver, irq |
| `/sys/pci/<addr>/vendor` | File | PciVendor | the vendor ID, hexadecimal |
| `/sys/pci/<addr>/device` | File | PciDevice | the device ID, hexadecimal |
| `/sys/pci/<addr>/class` | File | PciClass | class, subclass and prog_if, hexadecimal |
| `/sys/pci/<addr>/driver` | File | PciDriver | the driver bound to it, or none |
| `/sys/pci/<addr>/irq` | File | PciIrq | the device's interrupt line |
| `/sys/irq` | Dir | Dir | the interrupt view |
| `/sys/irq/ioapic_pins` | File | IrqIoapicPins | the I/O APIC's redirection-entry count |
| `/sys/irq/nic_vector` | File | IrqNicVector | the ring NIC's vector, 0 with no NIC |
| `/sys/irq/nic_driver` | File | IrqNicDriver | the ring NIC's driver kind, or none |
| `/sys/irq/<n>` | Dir | Dir | one directory per interrupt vector, with its count |
| `/sys/irq/<n>/count` | File | IrqVectorCount | interrupts delivered on that vector |
| `/sys/boot` | Dir | Dir | what this boot was started with |
| `/sys/boot/cmdline` | File | BootCmdline | the boot command line, empty when there was none |
| `/sys/boot/progress` | File | BootProgress | step and total, how far the boot has got: the kernel's stages, one step per service init starts, the session ready |
| `/sys/boot/version` | File | BootVersion | the kernel's image version line: `Harland <version> (<build id>)` |
| `/sys/boot/entry_ns` | File | BootEntryNs | CLOCK_MONOTONIC's reading, in ns, when the loader handed over to the kernel |
| `/sys/boot/dma` | File | BootDma | `isolated` when DMA is translated and each device the kernel hands out has a private domain, `trusted` on a machine without translation, where a device's one owner aims its DMA at physical addresses |
| `/sys/storage` | Dir | Dir | the saves of /var and /home to the storage device, and its scrub |
| `/sys/storage/saves` | File | StorageSaves | saves that returned Ok since boot, the mount's own included |
| `/sys/storage/last_save_ns` | File | StorageLastSaveNs | ns the last of them took, 0 before the first |
| `/sys/storage/last_save_bytes` | File | StorageLastSaveBytes | pool bytes the last of them made durable: all written since the save before |
| `/sys/storage/subtrees` | File | StorageSubtrees | `/var /home` with the storage pool mounted, else empty |
| `/sys/storage/state` | File | StorageState | none, plain (not yet mounted), locked (encrypted, waiting for its key), setup (waiting for first-boot setup), mounted, read-only (the pool's newest state or its intent log is damaged), or unusable (the mount refused the device) |
| `/sys/storage/scrub_passes` | File | StorageScrubPasses | scrub passes of the pool that ended since it was mounted |
| `/sys/storage/scrub_txg` | File | StorageScrubTxg | the pool's newest group when the last of them ended, 0 before the first |
| `/sys/storage/scrub_blocks` | File | StorageScrubBlocks | blocks it visited, every copy of each counted |
| `/sys/storage/scrub_repaired` | File | StorageScrubRepaired | bad copies it rewrote from a good one |
| `/sys/storage/scrub_damaged` | File | StorageScrubDamaged | file records it newly found no good copy of |
| `/sys/storage/scrub_lost` | File | StorageScrubLost | tree nodes, log blocks and records of locked homes it found no good copy of |
| `/sys/storage/damage` | File | StorageDamage | every damaged record of a file, `<offset> <path>` a line, a home's file as `/home/<user> (inode N)` while the home is open: a read of it is EIO until it is written again; then the files a lost tree node held |
| `/sys/storage/io` | File | StorageIo | what the storage device was asked for since boot, a line a kind: `reads <calls> sectors <512-byte sectors> ns <time in the driver>`, `writes` the same, `flushes <calls> ns <time>`; all zero without a device |
| `/sys/storage/crypt` | File | StorageCrypt | what encryption has cost since boot, a line a tally of `<what> <way> calls <n> bytes <n> ns <n> slowest_ns <n>`: `disk <cipher>` encrypt and decrypt (or `disk none`), then node, space, data and log seal and open; scrub and mount seal and open, the part of those the pool's scrub and its mounts made; `cache hits <n> misses <n> reopens <n>` for the pool's file records, reopens being sealed ones opened again; then `dataset <name> <plain|pool-key|own-key|locked>` seal and open for each loaded dataset, `/` the system one |
| `/sys/vm` | Dir | Dir | the virtual machine host |
| `/sys/vm/backend` | File | VmBackend | the hardware virtualization guests run on: svm, vmx, or none when the CPU offers neither |
| `/sys/syscall` | Dir | Dir | one directory per registered syscall, named by its number |
| `/sys/syscall/<nr>` | Dir | Dir | a syscall's files: count, forwarded |
| `/sys/syscall/<nr>/count` | File | SyscallCount | its dispatches since boot, on any CPU |
| `/sys/syscall/<nr>/forwarded` | File | SyscallForwarded | those of them made on an AP and forwarded to the BSP |
| `/sys/job` | Dir | Dir | one directory per job, named by id; 1 is init's root job |
| `/sys/job/<id>` | Dir | Dir | a job's files: mem_bytes, mem_max, cpu_ns, procs, oom_kills; each counts the jobs under it too |
| `/sys/job/<id>/mem_bytes` | File | JobMemBytes | bytes of RAM its processes' own pages hold now |
| `/sys/job/<id>/mem_max` | File | JobMemMax | its memory limit in bytes, or none: a page past it ends the process that asked, exit 137 |
| `/sys/job/<id>/cpu_ns` | File | JobCpuNs | ns its processes have run on a CPU, the exited ones' included |
| `/sys/job/<id>/procs` | File | JobProcs | its live processes |
| `/sys/job/<id>/oom_kills` | File | JobOomKills | its processes ended at its memory limit or one above it |

`<pid>` is a decimal pid, `<n>` a decimal CPU index (or an IDT vector,
0..255, under `/sys/irq`), `<addr>` a PCI address as sysfs spells it
(`0000:00:03.0`), `<nr>` a syscall's decimal native number
(`group << 8 | index`, `ritzlib.harland.abi`), and `<id>` a job's id.
A job's limits are set with `job_set_limits` (SUPERVISOR.md §26.4).

`/sys/proc/<pid>/cwd` is the working directory `getcwd` returns for that
process. `/sys/proc/<pid>/cpu` is the Local APIC ID of the CPU its last
switch ran it on. `/sys/proc/<pid>/cmdline` is the argv it was spawned
with, `argv[0]` included, each argument separated from the next by a NUL
(`sleep 5` reads the bytes `sleep`, NUL, `5`, newline). The kernel keeps
the first 256 bytes; a longer line keeps its first 253 and ends in `...`. A
process the kernel started with no arguments (init, netd) has an empty
cmdline: show its name. `/sys/proc/<pid>/job` is the id of the job the
process belongs to (`USERS.md` part 2): set when it is spawned, never
changed after, and not something the process can write, so it is how
another process learns which job a pid is in. Ids are never reused.
`/sys/proc/<pid>/cpu_ns` is the time the process has spent on a CPU, in
user mode or in a syscall, from the scheduler's TSC stamps at each switch
(`proc/runclock.ritz`): a process parked in a wait does not add to it, so
two reads a few seconds apart tell a waiting process from a spinning one,
and neither does time the hypervisor kept its CPU from running
(`/sys/cpu/<n>/steal_ns`). It is the process's CLOCK_THREAD_CPUTIME_ID
and CLOCK_PROCESS_CPUTIME_ID (`proc/cpu_clock.ritz`).
`/sys/proc/<pid>/mem_bytes` is the RAM its own pages hold now: vmm counts
each frame mapped into, faulted into or cleared from its address space
(`mm/vmm.ritz`, "Resident pages"), and skips MMIO and shared memory, which
is not the process's to free. `io_read_bytes` and `io_write_bytes` count
what read and write on its file descriptors moved; pipes, ptys and the
console are not files and do not count. `/sys/proc/<pid>/syscalls` is
every syscall the process has made that reached a handler, local or
forwarded (`syscall/dispatch.ritz` counts it on the process's row): a
server that busy-polls its own queue reads the same value twice. All five
are totals: a monitor takes the difference of two reads for a rate.
`/sys/pci/<addr>/irq` is the function's interrupt
line from config space (`0xff` when firmware assigned none); a device using
MSI-X raises its own vectors instead. `/sys/irq/<n>/count` counts each
delivery of IDT vector `n` at dispatch, so it moves on the timer vector
(32) even with no driver involved.

Each file under `/sys/pool` is one of the kernel's fixed-size tables, as
`<in use> <cap>` and a newline, the shape of `/sys/boot/progress`: `pipes`
(`fs/pipe.ritz`), `procs` (`proc/table.ritz`'s slots, a zombie's included
until it is reaped), `jobs` (`proc/job.ritz`, ending jobs included),
`exchanges` (`syscall/runtime/net.ritz`'s app exchanges whose app still
holds its handle), `shm` (`mm/shm.ritz`'s objects, a retired one included
until its last mapping goes) and `channels` (`ipc/channel.ritz`). When a
pool's count reaches its cap the next create of that kind fails, so a count
that only rises across repeated runs of the same work is a leak.

`/sys/boot/cmdline` is the command line the loader handed the kernel
(`boot_options.ritz`'s `boot_cmdline`), verbatim, so a value of just `\n`
means the boot had none. `/bin/init` reads its own arguments from it: the
words after `--`.

`/sys/boot/progress` is `step total` and a newline. The kernel raises the
step through its stages (loader, core, drivers, filesystems, `boot_stage.ritz`);
init raises it once per service it starts and to the total when the session
is ready, with the `BootProgress` syscall (0xB11), which needs init's POWER
capability. The step only rises and never passes the total.
`ritzlib.boot_progress` holds the accounting both sides share.

`/sys/boot/version` is the kernel's own copy of the Indium image version,
`Harland <version> (<build id>)` and a newline, the line the boot banner
prints (`build_version.ritz`). The image build stamps it into harland.elf
(`projects/indium/tools/indium_version.py stamp-kernel`); an unstamped
kernel reports `Harland 0.0.0-unstamped (unstamped)`. `uname` reads it, and
init compares it with `/etc/os-release`, so a kernel from another build
than the initramfs shows.

`/sys/boot/entry_ns` is CLOCK_MONOTONIC's reading, in nanoseconds, when the
kernel reached its loader stage (`boot_stage_loader`, right after its banner).
The monotonic clock counts from the CPU's reset, so the reading is the
firmware's and the loader's time; a later reading less this one is the time
since the kernel started. init's boot
suites print it as each suite's `BOOT secs=` (projects/indium
`src/boot_suite.ritz`).

`/sys/storage` counts the saves of the persistent subtrees (`/var` and
`/home`, two directories of one pool, which `subtrees` names) to the
storage device: every save that returned Ok, whether a close's debounced
save, an `O_SYNC` close's or the power-off one, timed on the kernel's monotonic clock around
its image write (only the blobs that changed since the last save, unless
it wrote the whole tree afresh: goliath's `block_store.ritz`) and its
flushes. A failed save leaves all three as
they were. Without a storage device they stay 0. Reading `last_save_ns`
right after a save to `/home` returns is how `test_prism_boot.sh` times a
save without the noise of the shell around it.

The `scrub_*` files are what the last background scrub pass to end since the
mount found; all are 0 until one does, a day of use on the default pace
([`PERSISTENT_TREE.md`](PERSISTENT_TREE.md) §7). A pass counts the steps
earlier boots took of it. `scrub_damaged` counts the records that pass was
the first to note; `damage` is all of them, whoever met them first, one
line each: the byte the record starts at in the file, a space, and the
path with any control byte as `?`, or `(unlinked inode N)` for a file only
an open handle still reaches. A file of a home is `/home/<user> (inode N)`
there and in the log, as every program reads both and a home's file names
are sealed; N is the inode a stat of the file gives. After the records come
the files of each tree node the scrub found no good copy of, at offset 0:
a path each, `(inodes A to B)` for those it can't name, and for a home
`/home/<user> (inodes A to B)`. The scrub reads a locked home without its
key: its bad record is counted in `scrub_lost` and listed as
`/home/<user> (locked)`, and the first read of it with the key notes the
file. The records of a locked home noted earlier are not listed. The file is
empty when nothing is damaged.

`/sys/vm/backend` names the hardware virtualization the VM host runs its
guests on, from CPUID at first use (`vm/backend.ritz`): `svm` when the CPU
offers AMD SVM, `vmx` when it offers Intel VMX with EPT and no SVM, and
`none` when it offers neither, in which case creating a vCPU fails.

## Forwarding counters

A syscall made on an AP that is not `SYS_LOCAL` is forwarded: its process
moves to the BSP for the call and back (`docs/SMP_USER.md` §2). The kernel
counts each one, on the caller's CPU, before it moves
(`proc/forwards.ritz`). `/sys/cpu/<n>/forwards` is the forwards made on CPU
`n` (always 0 on the BSP, which forwards nothing), `/sys/proc/<pid>/forwards`
those the process made, and `/sys/syscall/<nr>/count` and `forwarded` one
syscall's dispatches on any CPU and how many of them were forwarded. A
`SYS_LOCAL` call counts in `count` only. An `Exit` from an AP counts as a
forward. `/sys/syscall` lists the registered syscalls by number, so

    for n in $(ls /sys/syscall); do echo "$n $(cat /sys/syscall/$n/forwarded)"; done

shows which syscalls a workload sends to the BSP. The numbers are
`ritzlib.harland.abi`'s `Syscall` values in decimal (`Read`, 0x101, is 257).

## Syscall totals

`/sys/proc/<pid>/syscalls` counts every syscall that process has made
since it started, in the process table, apart from the per-process event
ring ([TRACING.md](TRACING.md)), so it includes calls the ring dropped. It is
not the capability-gated event ring, and it is not a forwarding counter.
`/sys/proc/table` holds the same total and the process's `forwards` beside
it; dash's CALLS/s column is the difference between two reads of that table.

## The driver a PCI device is bound to

`/sys/pci/<addr>/driver` is the program or kernel library that owns the
device: `netd` for the ring NIC the translating boot hands `/bin/netd`
(`net/ring1.ritz`); `virtio-blk`, `virtio-input`, `virtio-console`,
`virtio-rng`, `virtio-gpu` or `virtio-net` for the kernel's own virtio
drivers; `e1000e` and `ena` for those drivers; and `none` otherwise.

## Who may read it

Reading `/sys` needs `CAP_TYPE_NAMESPACE` with `CAP_RIGHT_READ`, the same
right every file read needs, so a program the kernel gives no filesystem
access reads nothing there. Within the process table the rule is:

* a process always sees its own `/sys/proc/<pid>` — listing `/sys/proc`
  includes it and the visibility filter never hides it;
* any other process appears when the reader holds `CAP_TYPE_NAMESPACE`
  `READ`.

`fs/sysdata.ritz` applies the filter with the reader's pid, so the guarantee
holds inside the tree: a process is never hidden from itself, whatever its
other rights. Reaching `/sys` at all still needs the namespace `READ` the
syscall layer checks, as every file read does.

A login session holds no capability over all of `/sys`: its view
(`authd/lib/view.ritz`) has `/sys/boot`, `/sys/proc`, `/sys/cpu`, `/sys/mem`,
`/sys/net/links`, `/sys/net/procs`, `/sys/pool` and `/sys/vm`, read-only. It
reads every process's entry and `/sys/proc/table`, the CPU and memory
counters, the bytes each interface and process moved, how full the kernel's
pools are and the virtual machine backend, and nothing else here.

## Examples

```text
$ cat /sys/proc/1/name
init
$ ls /sys/pci
0000:00:03.0
0000:00:04.0
$ cat /sys/pci/0000:00:04.0/driver
netd
$ ps
PID	PPID	STATE	NAME
1	0	RUNNING	init
2	1	RUNNING	rzsh
$ cat /sys/klog          # the whole kernel log, as dmesg
```

`/bin/ps` (`projects/indium/user/ps.ritz`) is `/sys/proc` walked with
`open`, `getdents64` and `read`.

## Service-owned subtrees

Everything above is the kernel's own state. A service can also own a `/sys`
prefix, whose reads the kernel forwards to it over IPC instead of copying
the service's state into the kernel: `open`, `read`, `stat`, `getdents64`
and `readdir` all work as usual, and a service that exited or does not
answer gives an `Errno`, never a hang. One owner per prefix, registered with
`sysfs_register` (AGAST #5097); the design and protocol are
[`VFS.md`](VFS.md).

netd owns `/sys/net`: `eth0`'s `addr`, `mac`, `rx_packets`, `tx_packets`,
`rx_bytes`, `tx_bytes`, `rx_otherhost` and `drops`, plus `version` (the running netd's), `arp`,
`ndp`, `sockets`, `tcp`, `procs` and `links` (one `name rx_bytes rx_packets tx_bytes tx_packets drops` line per
interface, for a monitor that reads them every refresh). Its formats
are the table in [`VFS.md`](VFS.md). A registered prefix is a child of the
directory above it, so `ls /sys` names `net` while netd serves it — the
listing and the lookup read the same registry.

resolvd owns `/sys/net/dns`, a mount nested in netd's: the longest prefix
serves a path, and `ls /sys/net` shows `dns/`. Its files are the table in
[`DNS.md`](DNS.md) ("Status").

