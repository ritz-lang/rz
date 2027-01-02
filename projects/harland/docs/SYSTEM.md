# Harland and Indium: the system in a few pages

A quick reference to how the OS works, for a person or an agent who has not
read the kernel. Harland is the kernel and its loader (`projects/harland`);
Indium is the distribution built on it (`projects/indium`); Prism is the
desktop (`projects/prism`). Every claim here was checked against the code at
the time of writing and links to the source or to the normative document.
When this page and the code disagree, the code wins and this page is fixed.
The last section lists the older documents that disagree with the code.

Paths are relative to this file. `K/` stands for `../kernel/src/`.

## 1. The kernel's shape

**One x86-64 kernel, two privilege levels.** The kernel runs at CPL 0. Every
other process runs at CPL 3, in its own address space; that includes the
drivers and services. The "ring 1" (driver) and "ring 2" (service) of the
older documents are *tiers*: a tier is the set of capabilities a process is
granted at spawn, not a CPU ring (decision D8, [`RING1_DRIVER.md`](RING1_DRIVER.md);
[`ARCHITECTURE.md`](ARCHITECTURE.md), "Ring Model"). It is not a strict
microkernel. Storage, audio, USB, display, the filesystem and a fallback
network stack live in ring 0; the network driver and the TCP/IP stack do not
(section 4).

### Boot

1. **The loader.** `BOOTX64.EFI` is a UEFI application written in Ritz
   ([`../boot/src/main.ritz`](../boot/src/main.ritz)). It reads
   `\harland\kernel.elf`, `\harland\initramfs.tar` and the optional command
   line `\harland\cmdline` from its boot volume. It then hands the kernel a
   `HarlandBootInfo` ([`../boot_abi/src/handoff.ritz`](../boot_abi/src/handoff.ritz)).
   A Multiboot2/GRUB entry also exists ([`../kernel/boot.s`](../kernel/boot.s)).
   The kernel is linked at `0xFFFFFFFF80000000`.
2. **`kernel_main`** ([`K/main.ritz`](../kernel/src/main.ritz)) initialises
   the following, in order:
   - CPU tables, physical and virtual memory, the TSC, the display and the
     devices;
   - the namespace: kfs, then the initramfs, then the persistent subtree;
   - SMP, USB, HDA, IPC and capabilities.

   It then enters `syscall_init`. In a `boot-test` boot it runs the
   self-tests first.
3. **PID 1** is `/bin/init`, or the program named by `init=PATH` on the
   command line ([`K/boot_line.ritz`](../kernel/src/boot_line.ritz)). It is
   ELF-loaded from the root pool, or from the initramfs without `root=`, at
   `0x100000000`.

The command line has the form `kernel words -- init words`. The kernel words
are the boot flags (`boot-test`, `klog-dump`, `storage-format`, ...) and
`service-disk=BB:DD.F`, a disk's controller (virtio, NVMe or AHCI) left for a
service to own (
[`K/boot_options.ritz`](../kernel/src/boot_options.ritz)). One splitter,
[`../boot_abi/src/cmdline.ritz`](../boot_abi/src/cmdline.ritz), serves both
the kernel and init. Userland reads the whole line at `/sys/boot/cmdline`.
The grammar is in [DISTRIBUTION.md §7.4](../../indium/docs/DISTRIBUTION.md).

### Kernel image

`harland.elf` is built at `-O1` (`[profile.debug]` in `ritz.toml`; set
`opt-level = 0` there to debug at `-O0`). Every build prints where the image
ends: `tools/kernel_headroom.py`, run by `make kernel`.

Where the image loads is the loader's choice. The boot sections stay at 1 MiB.
The higher half (`.text`, `.rodata`, `.data`, `.bss`) loads at its linked
physical address while firmware lets the loader claim that range. OVMF keeps
ACPI NVS from physical 8 MiB, so an image that ends past it is refused there:
the loader then allocates the higher half's pages wherever firmware has room
and maps them at the same virtual addresses with 4 KiB page tables
([`../boot/src/main.ritz`](../boot/src/main.ritz), `relocate_kernel`). The
image is bounded by the 1 GiB window below the kernel heap
(`kernel/linker.ld`), not by 8 MiB. `tools/test_esp_initramfs_boot.sh big`
pads `.bss` 6 MiB past the line and boots it under OVMF. The GRUB entry
loads at the linked address and has no relocation.

Image end, debug `harland.elf`, headroom below physical 8 MiB:

| Step | Image end | Headroom |
|---|---|---|
| `-O0`, static tables (train 5) | `0x7fe180` | 7,808 B |
| `-O1` | `0x6cb180` | 1,265,280 B |
| ptys and pipes allocated on open | `0x541580` | 2,878,080 B |

### Processes

| | |
|---|---|
| Table | `MAX_PROCS = 512`, one shared table ([`K/proc/table.ritz`](../kernel/src/proc/table.ritz)) |
| States | NEW, RUNNING, BLOCKED (child, tty, irq, wait, pipe, pty, job, vcpu, pool), ZOMBIE, FREE |
| Kernel threads | one, `kpool`, the storage pool's (§3), which also makes the file calls `FileStart` hands it: a slot of the table with no pid, so nothing lists, waits for or kills it ([`K/fs/pool_thread.ritz`](../kernel/src/fs/pool_thread.ritz)) |
| Threads | none; a process is one thread. Its vCPUs can run elsewhere: a started vCPU runs from a kernel runner on its own CPU (§1) |
| Creation | **spawn only, no `fork`/`exec`**: `Spawn`, `SpawnArgs`, `SpawnBg`, `SpawnIo` (with chosen fds; with `SPAWN_STOPPED` the child waits for its parent's `SpawnStart`), `SpawnTraced` ([`K/syscall/runtime/process.ritz`](../kernel/src/syscall/runtime/process.ritz)) |
| Waiting | `Wait`, `WaitNohang`; an orphan is detached and leaves no zombie |
| Killing | **no signals**: `Kill(child)` makes the child exit with status 137 at its next return to user |
| Jobs | nested process groups, `MAX_JOBS = 256`. Init owns the root job. `JobCreate`, `JobKill` and `JobList` need the job capability's CREATE, KILL and INSPECT rights. `JobOpen` (0x214, INSPECT) gives a handle on a live job made directly under the one held, by its id, with that handle's rights when it has CREATE and the caller is in no group (else INSPECT only): how a successor takes up the jobs it made. `JobSetLimits` (KILL) puts a memory limit, a CPU weight and a process limit on a job, each charged to every job above it: a page past the memory limit ends the process that asked, exit 137 and `[oom] job <id> at its limit`; a spawn past `procs_max` is `Again`. `/sys/job/<id>/` gives what it holds (SUPERVISOR.md §26.4). A spawn with `SPAWN_GROUP` puts its child in a *group*, a job no handle names, which bounds killing and never authority: its creator ends it with `GroupKill` (0x212) by the child's pid; it is freed once empty, and may not take the last 64 slots. A group's processes count against the limits of every job above it and run on its job's CPU share ([`K/proc/job.ritz`](../kernel/src/proc/job.ritz)) |
| Native check | a program must carry a `.note.harland` ELF note, or spawn fails with `NotNative` ([`K/loader/image.ritz`](../kernel/src/loader/image.ritz)) |

### Address spaces

Each process has its own PML4. Entries 0-255 are the process's own; 256-511
are copies of the kernel half with the user bit clear
([`K/mm/vmm.ritz`](../kernel/src/mm/vmm.ritz)). PCIDs are used.

| Region | Where |
|---|---|
| Program image (PIE, `R_X86_64_RELATIVE` only) | from 4 GiB |
| `mmap` (anonymous, private, demand-paged) | from `0x80_0000_0000` up ([`K/syscall/runtime/memory.ritz`](../kernel/src/syscall/runtime/memory.ritz)) |
| Files' pages (`ObjectMap`) | in the `mmap` region: pages of a memory object, filled by its pager process, shared by every mapper ([`K/mm/object.ritz`](../kernel/src/mm/object.ritz), [`STORAGE_SERVICE.md`](STORAGE_SERVICE.md) 4.2) |
| User stack | 8 MiB of demand pages below `0x7FFF_FFFF_F000`, a 1 MiB guard gap under it ([`USER_STACK.md`](USER_STACK.md)) |
| Driver and shared-memory windows | PML4 slots 251-253 |
| Kernel physmap, MMIO window | PML4 256, 257 |
| Kernel heap | 512 GiB at `0xFFFF_8100_0000_0000` (PML4[258]): a small-block arena that merges freed neighbours, and blocks of 128 KiB and up on pages of their own that kfree gives back to the PMM ([`K/mm/heap.ritz`](../kernel/src/mm/heap.ritz)) |

Processes running one program of the runtime tree share its read-only pages
([`K/loader/shared.ritz`](../kernel/src/loader/shared.ritz)): the first spawn
copies them into frames the program owns, and later ones map those. Programs
nobody runs keep at most 1/32 of RAM, given back before an allocation fails.
A program in a storage pool (`/home`, `/var`) is loaded whole each time. A
page a relocation or a breakpoint writes is copied for that process first.

Every user pointer a syscall takes is checked: canonical lower half, no
wraparound, user (and, for writes, writable) on every page
([`K/mm/uptr.ritz`](../kernel/src/mm/uptr.ritz)). CR0.WP is set, so the
kernel can't write a read-only user page either. Every CPU that has them runs
with CR4.SMEP, so the kernel can't execute a user page, and CR4.UMIP, so a
process can't read CR0 or where the kernel's GDT, IDT, LDT and TSS are
([`K/arch/x86_64/user_guard.ritz`](../kernel/src/arch/x86_64/user_guard.ritz)).
With CR4.SMAP the kernel faults on a user page too, except inside the copies
of [`K/mm/user.ritz`](../kernel/src/mm/user.ritz), which every load and store
to a checked buffer goes through: new kernel code calls `user_load`,
`user_store` or `user_copy`, and never dereferences a user pointer.
Every boot logs which of the three all its CPUs hold, read from CR4:
`[cpu-state] guards on: SMEP SMAP UMIP; 4 CPUs`.
Physical memory is a 4 KiB bitmap allocator with per-CPU caches
([`K/mm/pmm.ritz`](../kernel/src/mm/pmm.ritz)).

### Scheduling and SMP

The scheduler is preemptive within three classes (service, interactive,
batch; SMP_USER.md section 4): in a class, each CPU gives the jobs with a
runnable process a share in proportion to their CPU weight (default 100),
and round robin within a job ([`K/proc/table.ritz`](../kernel/src/proc/table.ritz)),
at `SCHED_HZ = 100`, a 10 ms
LAPIC tick ([`K/proc/sched.ritz`](../kernel/src/proc/sched.ritz)). A sleep or
wait-set deadline due between two ticks does not wait for the next one: a
CPU whose tick runs takes an early one-shot to it, then one back to the
tick's phase
([`K/arch/x86_64/lapic_timer.ritz`](../kernel/src/arch/x86_64/lapic_timer.ritz)).
Only ring 3 is preempted. The kernel is never preempted, and a syscall leaves the CPU only
by blocking.

- **CPUs:** up to 256 (`MAX_CPUS`). A process is placed at spawn on the least-loaded CPU
  ([`K/proc/place.ritz`](../kernel/src/proc/place.ritz)) and picked from that
  CPU's run queue ([`K/proc/runq.ritz`](../kernel/src/proc/runq.ritz)). Waiting
  batch work moves to an idle or less busy AP; interactive processes and
  services never migrate ([SMP_SCALE.md](SMP_SCALE.md) section 4.6).
- **Syscalls on an AP:** those not marked local are forwarded to the BSP
  ([`K/syscall/dispatch.ritz`](../kernel/src/syscall/dispatch.ritz)).
- **Design:** [`SMP_USER.md`](SMP_USER.md).

### The syscall ABI

| | |
|---|---|
| Entry | `syscall`; return by `sysretq` (`iretq` for a non-canonical return address) ([`../kernel/syscall_entry.s`](../kernel/syscall_entry.s)) |
| Registers | number in `rax`; arguments in `rdi`, `rsi`, `rdx`, `r10`. **Four arguments**: `r8`/`r9` are not passed to handlers |
| Result | `rax`; an error is a negated Linux errno ([`K/syscall/errno.ritz`](../kernel/src/syscall/errno.ritz)), plus `NotNative = -256`; an unknown number is `-ENOSYS` |
| Numbering | Harland's own, **not Linux's**: `group << 8 \| index`, index from 1. 140 calls in 13 groups |
| One definition | [`ritzlib/harland/abi.ritz`](../../ritz/ritzlib/harland/abi.ritz) (`Syscall`, `SyscallGroup`); the kernel imports it |

| Group | Number | Examples |
|---|---|---|
| File | `0x1xx` | `Read` 0x101, `Write` 0x102, `Open` 0x103, `Getdents64` 0x10A, `Pipe` 0x116, `Chdir` 0x118 |
| Process | `0x2xx` | `Exit` 0x201, `Spawn` 0x202, `Wait` 0x203, `Kill` 0x20B, `JobCreate` 0x20C |
| Ipc | `0x3xx` | `IpcSend` 0x301, `IpcRecv` 0x302, `ChannelCreate` 0x304, `ServiceConnect` 0x307, `ServiceLimit` 0x30A, `ServiceFreeze` 0x30B, `ServiceThaw` 0x30C, `ServiceAdopt` 0x30D, `ServiceActivate` 0x30E, `ServiceKeep` 0x30F |
| Cap | `0x4xx` | `CapGrant` 0x401, `CapRevoke` 0x402, `CapDerive` 0x403, `NsNarrow` 0x406, `CapClose` 0x407, `ServiceNarrow` 0x408, `ServiceMount` 0x409 |
| Time | `0x5xx` | `Nanosleep` 0x501, `ClockGettime` 0x502 |
| Tty | `0x6xx` | `TtySetfg` 0x601, `PtyOpen` 0x604, `TtyAttach` 0x607 |
| Display | `0x7xx` | `FbInfo` 0x701, `FbMap` 0x702, `FbPresent` 0x707 |
| Driver | `0x8xx` | `DrvIrqWait` 0x801, `DrvMmioMap` 0x802, `DrvDmaAlloc` 0x803, `InputPoll` 0x806 |
| Net | `0x9xx` | `NetAttach` 0x904, `ResolverServe` 0x906, `WifiAttach` 0x90A |
| Shm | `0xAxx` | `ShmMap` 0xA01, `ShmWait` 0xA02, `ShmCreate` 0xA04 |
| System | `0xBxx` | `Mmap` 0xB01, `AcpiPoweroff` 0xB03, `GetRandom` 0xB05, `SysfsRegister` 0xB06, `PcmPlay` 0xB07 |
| Vm | `0xCxx` | `VmCreate` 0xC01, `VcpuRun` 0xC05 |
| Dataset | `0xDxx` | `DatasetClone` 0xD01, `DatasetConfirm` 0xD03, `DatasetReady` 0xD06, `TreeClone` 0xD09 |
| Pager | `0xExx` | `PagerServe` 0xE01, `ObjectSupply` 0xE06, `ObjectMap` 0xE0E |
| Debug | `0xFxx` | `DebugPrint` 0xF01 |

Programs do not issue syscalls by hand. They call ritzlib (section 6).

### IPC and waiting

- **Channels** come in pairs of endpoints. Each endpoint queues 16 messages
  of up to 4080 bytes (plus a 16-byte header), and a process
  may make 256 channels
  ([`K/ipc/channel.ritz`](../kernel/src/ipc/channel.ritz)). Send and receive
  never block; an empty receive is `-EAGAIN`, and a send that claims more
  than 4080 bytes is `-EINVAL`. Capability handles do not travel in
  messages. The kernel zeroes its copy of a message before freeing it, so
  a key or a passphrase can be sent this way.
- **Bulk data** goes through shared memory: `ShmCreate`/`ShmMap`, with a
  fixed table of objects ([`K/mm/shm.ritz`](../kernel/src/mm/shm.ritz)). Its
  latches are `ShmWait`/`ShmNotify`. Driver and service rings are SPSC rings
  in such regions ([`RING1_DRIVER.md`](RING1_DRIVER.md)).
- **One wait:** a process blocks on a set of IRQ latches, a deadline, pipes,
  the console, shm latches, channels, the input device and its own pipe and
  pty fds ([`K/proc/waitset.ritz`](../kernel/src/proc/waitset.ritz);
  ritzlib's `Watch`). An idle process parks there until its next real
  deadline; `/bin/sysrate` shows the rate of any that does not.

### Terminals and VMs

The console is COM1 plus a framebuffer console. Each terminal has its own
line discipline and a foreground process for Ctrl-C
([`K/tty/`](../kernel/src/tty/), [`TTY.md`](TTY.md)). There are up to 64
ptys.

The kernel is also a hypervisor (`Vm*` calls,
[`K/vm/`](../kernel/src/vm/)). The SVM (AMD) and VMX
(Intel) backends run the same guest, chosen by CPUID at the first vCPU (SVM
wins when both exist); the boot test passes on each
(`tools/boot_suite.sh lx` for SVM, under TCG; `tools/test_vm_boot.sh` for VMX, and with `LX_BACKEND=svm-kvm` for SVM, under KVM). A guest's
hypercalls run as syscalls of the process that owns it. An SVM vCPU runs on the CPU that
calls it, the process's home, several at once; a VMX one moves to the BSP. A host interrupt
or NMI never reaches a guest: it exits the guest, the run loop takes it in a host interrupt
window, and every guest register and its x87/SSE/AVX state come back to it unchanged
(`vm-smp-intr` boot test: kicks to an AP while its guest spins with IF set). A guest's
timer goes in at an entry, so the CPU's tick runs while one is armed, on an AP too
(`vm-ap-timer`).
`VcpuStart` runs an SVM vCPU from a **runner** instead: the vCPU is the idle work of a
CPU of its own, with no process loaded there, so a process or a mailbox message on that
CPU takes it back at the next exit. A halt, or a hypercall only the owner's space can
serve, parks it; the owner's `VcpuWait` serves the call and reports the halt, and its
`ShmWait` can list the VM, to wait for that and for its own fds at once
(`vm-runner-wake` boot test). A guest's
`VmTimer`, `VmIpi` (inject into a sibling vCPU, kicking its CPU; like every injected
vector it waits for the guest's IF) and `VmIdle` (sleep until one comes; it returns at
once while one is pending, so an idle loop sets IF to take it) are served on the vCPU's
own CPU (`vm-runner` boot test: two siblings on two APs take turns by IPI). So is a
`ClockGettime` of the wall or a monotonic clock: a guest kernel reads it with its locks
held, and the owner may be busy with a sibling's call (`vm-runner-clock`). A runner
enters and leaves a vCPU with no lock, so no other CPU's turn at the slot tables delays
it (`vm-runner-lock`).
`VcpuIrq` binds a device interrupt the owner holds to a vCPU: each one goes in the same
way (`lx run --net vf`, `tools/test_lx_vf_boot.sh`).
lx runs each of its vCPUs this way, all at once when each has a runner CPU of its own:
a new thread takes the next vCPU, and lxk's page-table changes reach a sibling running
the changed tables by IPI before the call returns, another process's too when a memfd it
maps is truncated (the lx suite's `smp`: four threads on four vCPUs, a futex ping-pong,
an mprotect, an ftruncate and a fork, each against a task on another vCPU; an idle vCPU
makes no exits).

## 2. Isolation and capabilities

Authority is a per-process table of 64 capabilities
([`K/cap/table.ritz`](../kernel/src/cap/table.ritz)). A handle is an index
and a generation, so a stale handle is refused.

**Types** ([`K/cap/types.ritz`](../kernel/src/cap/types.ritz)):

| Group | Types |
|---|---|
| Resources | MEMORY, CHANNEL, NAMESPACE (the filesystem), FILE, SHM, SERVICE, JOB, RESOLVER, NETWORK (attach to the network service), CLOCK |
| Devices | IRQ, IOPORT, MMIO, BLOCK |
| The machine | POWER (power off, reboot), DISPLAY (map the framebuffer), INPUT (read keyboard and pointer) |
| Virtualisation | VM, VCPU |
| Storage | PAGER (fill the memory objects of one name) |

**Rights:** READ, WRITE, EXECUTE, GRANT, DERIVE, SEND, RECV, SPAWN, KILL,
CREATE, DELETE, LIST, PUBLISH and INSPECT.

### Who gets what

- **Init** is bootstrapped with POWER, DISPLAY, CHANNEL, NAMESPACE, RESOLVER,
  INPUT (READ and GRANT), the root JOB, HYPERVISOR, CLOCK, SERVICE on netd,
  DATASET, PAGER and NETWORK. It seeds PAGER to svcd, for the storage service, and to
  `run=/bin/storeprobe`.
- **A spawned child** gets:
  - the handles its parent seeds: at most 32, each held with GRANT, none a
    device type;
  - CHANNEL (create only), NAMESPACE, RESOLVER and NETWORK, inherited;
  - in a console session, the session's GPU, inherited: init and authd
    seed it into the session's first process with CAP_RIGHT_INHERIT, and
    authd is the only service svcd lends it to. A Prism session's root holds the
    GPU without INHERIT: a program asks it for the GPU on its
    session-control line and gets a WRITE-only copy when the app registry
    lists `gpu` for it (prism `broker/session.ritz`);
  - in a console session, the session's AUDIO, inherited the same way. A
    Prism app gets AUDIO only when its registry line lists `audio`;
  - in a console or ssh session, what the account's bundle grants (POWER,
    CLOCK, HYPERVISOR, INSPECT on netd), inherited the same way. A Prism
    app is started with exact capabilities: those of the grants its
    registry line lists, and all it starts inherits them
    ([`USERS.md`](USERS.md), "What an account's sessions may do");
  - in a Prism session, the session's line, a channel endpoint granted with
    CAP_RIGHT_INHERIT, inherited without GRANT: on it a program asks for its
    own display connection (prism `broker/line.ritz`).

  DISPLAY and INPUT are **never inherited**; a parent must seed them
  explicitly. Init seeds both to the display server. POWER and CLOCK are
  inherited only as a session's, like its GPU: init lends them, with
  HYPERVISOR and SERVICE on netd, to svcd for authd and sshd, which start
  login sessions, and gives the `mode=shell` console what an
  administrator's session has
  ([`../../indium/src/init_modes.ritz`](../../indium/src/init_modes.ritz)).
- **Device capabilities** (IRQ, MMIO, BLOCK) and SHM objects are made
  only by the kernel. Device capabilities cannot be passed on. That is how
  `/bin/netd` alone owns the NIC.
- **Delegation:** `CapGrant` copies a handle to another pid with the
  intersection of the rights, and needs GRANT and JOB GRANT on the
  target's job ([`USERS.md`](USERS.md) has the one exception). `CapDerive` narrows a handle.
  `CapRevoke` drops the caller's handle and every copy granted or seeded
  from it, transitively, and so does the caller's exit, except for an
  anonymous shm object (`ShmCreate`): it lives while any table holds a
  handle, so its holders keep their copies, mapped, after its creator
  exits (a renderer's frame stays the Prism session's until the session
  lets it go). `CapClose` drops the caller's handle alone: what a process
  that hands a capability on calls.

### What a process can reach

- **Its memory, fds and capabilities are its own:**
  - a private page table, with every user pointer checked;
  - its own fd table (256 entries);
  - its own capability table.

  Each one is pinned by a Tier-1 test
  ([`../tier1/src/`](../tier1/src/) `fd_isolation_child`, `cap_*_child`,
  `spawn_caps_*`).
- **Gated by capability type:**
  - files: NAMESPACE;
  - power: POWER;
  - `FbMap`, `FbPresent`: DISPLAY;
  - input: INPUT;
  - setting the clock: CLOCK;
  - IPC: CHANNEL.

  The check is by type and right, not object (`cap_process_has`), except
  for files: a NAMESPACE names a subtree, and a path syscall needs one whose
  subtree reaches the resolved path with every right it needs
  ([`K/cap/namespace.ritz`](../kernel/src/cap/namespace.ritz)). `NsNarrow`
  makes a capability for a subdirectory with fewer rights; one narrowed
  from the whole tree is a mount, which no narrower capability above it
  reaches. A login session gets seventeen ([`../../authd/lib/view.ritz`](../../authd/lib/view.ritz)):
  `/bin`, `/etc`, `/share`, `/sys/boot`, `/sys/proc`, `/lib`, `/src`,
  `/sys/cpu`, `/sys/mem`, `/sys/net/links`, `/sys/net/procs`, `/sys/pool`,
  `/sys/vm`, `/run/etc` and `/var/etc` read-only, `/dev` and its home
  read-write; an ssh login has `/tmp` read-write too. authd and sshd add
  `/run/authd/owners/<id>` read-only, the record of whose session it is. The
  directories above a mount (`/`, `/home`, `/sys`, `/sys/net`, `/run`,
  `/run/authd/owners`, `/var`) can be listed, stat'ed and entered, and show
  only the names that lead to a mount.
- **Not gated today:** which binary in the namespace a spawn may start
  (spawning needs JOB SPAWN, not a per-binary right), and `FbInfo`.
  `VmCreate` needs HYPERVISOR, which init holds and spawn inherits like
  RESOLVER, so a kernel-spawned process cannot make a VM, and an exact-caps
  spawn (SPAWN_EXACT_CAPS) without it as a seed starts a child that cannot.
  Every session of an account granted it holds it, on the console, over ssh
  and in Prism's terminal (`adduser --hypervisor`, or `grant --hypervisor`
  for an account there is; first-boot setup grants the first password
  account); in any other login `linux` and `lx` refuse, by
  name.
- **No users.** A process has no uid or gid. Mode bits are stored and shown
  by `stat` but not enforced.
  - [`USERS.md`](USERS.md) is the plan for accounts on top of capabilities.
  - [`../../authd`](../../authd) (accounts, Argon2id) runs in `mode=prism-v2`
    and `mode=login`: a login starts the `session` process in a new job
    under `users`, exact-caps, with the account's view.
  - The v1 desktop's login is still one built-in account, `harland`.
- **Sandboxes:** a sandbox is a process spawned with fewer capabilities;
  there is no separate jail mechanism. The following are designs, not code:
  - containers ([`OCI.md`](OCI.md));
  - service supervision ([`SUPERVISOR.md`](SUPERVISOR.md));
  - per-process namespaces beyond subtree capabilities
    ([`design/NAMESPACE_AND_STORAGE.md`](design/NAMESPACE_AND_STORAGE.md)).

## 3. Filesystems

Userspace sees one tree. The kernel's kfs routes each path to one of five
trees ([`K/fs/route.ritz`](../kernel/src/fs/route.ritz)):

| Tree | Paths | Backing | Survives reboot |
|---|---|---|---|
| Runtime | `/` and everything not below | RAM: the initramfs, plus what processes write. `/bin`, `/lib`, `/share`, `/src` and `/etc` are the shipped image, read-only (EROFS). `/tmp` (mode 01777, `TMPDIR` for every process) and `/run` live here, each capped at 1/8 of RAM (ENOSPC) | no |
| System | `/bin`, `/lib`, `/share`, `/src`, `/test`, when the boot config's `root=<pool id>` names a disk that holds that pool | the dataset a Goliath 2 pool's boot item names, mounted read-only before PID 1, read on demand, until an update is confirmed: then the new one, at once. `/booted` stays the one the boot chose, whose `/etc` is copied into the runtime tree at mount. No disk: PID 1 is the rescue shell `/boot/bin/sh` ([`ROOT_POOL.md`](ROOT_POOL.md)) | yes (read-only) |
| Staged | `/staged`, for the holder of `DatasetOpen`'s capability | a clone of the system's dataset, written until it is confirmed, and so becomes System and the next boot's ([`ROOT_POOL.md`](ROOT_POOL.md) section 3) | once confirmed, as System |
| Persist | `/var` and `/home`, both, as the two top-level directories of one pool | a Goliath 2 pool on storage device 1 (block device 1, or the first disk after the root pool's), read on demand: RAM holds a bounded cache, never the tree ([`PERSISTENT_TREE.md`](PERSISTENT_TREE.md)) | yes |
| Sys | `/sys` | generated on read by the kernel and by registered services | n/a |

- **kfs is goliath**, the content-addressed store
  ([`../../goliath`](../../goliath)), bound to the kernel
  ([`K/fs/kfs.ritz`](../kernel/src/fs/kfs.ritz),
  [`GOLIATH_INTEGRATION.md`](GOLIATH_INTEGRATION.md)). Disks are counted
  in one list, virtio first, then NVMe, then AHCI; storage is the second
  disk of that list once the root pool's is taken out of it
  ([`K/fs/root_disk.ritz`](../kernel/src/fs/root_disk.ritz)).
- **Claiming a disk:** kfs adopts a disk that already holds a goliath image
  or is blank (nothing where the headers and the pool labels go); any other
  disk is used only with `storage-format`, or `ebs-data-format` for the
  release AMI's own data volume, and a pool whose labels are all
  damaged is never formatted; with `first-boot` a blank one waits for setup
  ([`K/fs/storage_claim.ritz`](../kernel/src/fs/storage_claim.ritz)).
- **Layout** ([`K/fs/layout.ritz`](../kernel/src/fs/layout.ritz)): the
  pool's root holds `var` and `home` and nothing else, so a persistent
  path names the same entry in the pool. Both are directories of the
  pool's system dataset; `/home/<user>` is a dataset of its own under the
  user's key, from the first login that hands the kernel that key, and
  reads as locked (`EACCES`) while no session holds it
  ([`PERSISTENT_TREE.md`](PERSISTENT_TREE.md) §8). A directory below
  either can be made a dataset too, a tree (§10, `ritzlib.subtree`). A
  pool from before both persisted holds one subtree at its root; the mount
  moves it, once, under `/var`, or under `/home` when the command line
  still carries the older `home-mount` word, which routes nothing now.
  `/sys/storage/subtrees` reads `/var /home` while the pool is mounted.
- **Saving** ([`K/fs/persist.ritz`](../kernel/src/fs/persist.ritz)):
  - a write reaches the pool's open group at once; a truncating open's
    writes go to a shadow file its last close moves over the path, so a
    save is the old file or the new one;
  - the open group commits debounced, every 5 s, sooner past its dirty or
    log limit: at a close or an exit, and in the pool's kernel thread, which
    the BSP's tick wakes once a commit is owed and due, whatever programs
    do. A power cut loses at most the changes of the last 5 s and the
    commit under way; a file made and written across a commit may be there
    with part of its bytes for that long. An idle machine that owes no
    commit writes nothing;
  - closing an `O_SYNC` file is a durable commit;
  - power-off and reboot save;
  - a save writes only what changed.
- **Scrub:** the same thread steps a background scrub that reads every copy
  the pool holds, a pass a day (`scrub-pass=SECONDS`), and rewrites a bad
  one from a good one, or a tree node from memory. A file record with no
  good copy reads `EIO`; it, and the files of a tree node with none, are
  logged by path (a home's by inode) and listed in `/sys/storage/damage`
  ([`PERSISTENT_TREE.md`](PERSISTENT_TREE.md) §7).
- **Speed:** [`DISK_PERFORMANCE.md`](DISK_PERFORMANCE.md) has each layer's
  MB/s and IOPS, where the time goes, and the runner that measures them
  (`projects/rperf/tools/disk_layers.sh`).
- **Encryption:** a full-disk-encryption layer
  ([`FULL_DISK_ENCRYPTION.md`](FULL_DISK_ENCRYPTION.md),
  `crypt_block.ritz`, `BlockKeyInstall`) is implemented and self-tested.
  One kernel boots both kinds of disk: at boot
  [`K/fs/storage_detect.ritz`](../kernel/src/fs/storage_detect.ritz) reads
  the first sector of the volume's primary and backup header regions, and
  the FDE header magic in either makes it encrypted (a damaged header too,
  so it is never taken for a foreign disk or formatted). An encrypted volume
  logs `[..] Persistent storage (encrypted; waiting for the volume key)` and mounts once `BlockKeyInstall` has the key. So does a pool sealed under a
  machine key, which its labels name (`(sealed pool; waiting for the machine
  key)`, [`K/fs/sealed_pool.ritz`](../kernel/src/fs/sealed_pool.ritz)); its key may be
  in the machine's TPM, which opens it on a boot like the last with nobody
  typing ([`K/drivers/tpm/`](../kernel/src/drivers/tpm/tpm.ritz), "Unlock by TPM" there). Any other
  disk mounts at boot. `/sys/storage/state` reads `none`, `plain`,
  `locked`, `setup` (a blank disk held for first-boot setup,
  [`FIRST_BOOT.md`](../../indium/docs/FIRST_BOOT.md)), `mounted`, `read-only` (the pool's newest state or its intent
  log is damaged) or `unusable`.
- **The initramfs** is a USTAR archive, committed into the runtime tree at
  boot ([`K/fs/initramfs.ritz`](../kernel/src/fs/initramfs.ritz),
  [`../tools/mkinitramfs.py`](../tools/mkinitramfs.py)).
- **`/sys`** ([`SYS.md`](SYS.md), [`K/fs/sys.ritz`](../kernel/src/fs/sys.ritz)):
  - it is read-only: write, create, unlink and rename are refused;
  - opening a file snapshots its value;
  - the kernel serves `klog`, `proc/<pid>/*`, `cpu`, `mem`, `pci`, `irq`,
    `boot/cmdline` and `storage/*`;
  - a ring-3 service can serve a prefix with `SysfsRegister`: netd serves
    `/sys/net` and resolvd `/sys/net/dns`. The request/reply page is
    [`../sys_abi`](../sys_abi).
- **Not present:** `/dev` and `/proc` (devices are capabilities, process
  data is `/sys/proc`), and a mount table. `fs/vfs.ritz` is a stub that
  supplies only flags.
- **Pipes** buffer 4 KiB each, with at most 256 system-wide
  ([`K/fs/pipe.ritz`](../kernel/src/fs/pipe.ritz)). [`VFS.md`](VFS.md) has
  the layering.

## 4. Devices, drivers and the network

**In the kernel** ([`K/drivers/`](../kernel/src/drivers/)):

| Area | Drivers |
|---|---|
| Buses and platform | PCI (port I/O and ECAM), MSI/MSI-X, the IOMMU (VT-d and AMD-Vi, interrupt remapping and DMA domains), ACPI (MADT, FADT, S5 power-off), CMOS RTC |
| Storage | virtio-blk, AHCI ([`AHCI.md`](AHCI.md)), NVMe |
| Audio | HDA, one output stream, `PcmPlay` ([`HDA.md`](HDA.md)) |
| USB | xHCI, hubs, the HID boot keyboard, and mass storage for the crash file only ([`USB.md`](USB.md), [`CRASH_EXPORT.md`](CRASH_EXPORT.md)) |
| Input | i8042 keyboard, virtio-input |
| Display | the UEFI GOP framebuffer and console, virtio-gpu scanout, the NVIDIA display claim ([`NVIDIA.md`](NVIDIA.md)) |
| Network | virtio-net and ENA, for the in-kernel stack on a `crash-export` boot without translation only |

**In ring 3: the network.** The kernel hands the one NIC (virtio-net, else
e1000e, else igb, else ENA) to `/bin/netd`, which it spawns itself ([`K/drivers/nic.ritz`](../kernel/src/drivers/nic.ritz),
[`K/net/ring1.ritz`](../kernel/src/net/ring1.ritz)). netd holds the NIC's MMIO,
IRQ and DMA capabilities: in the NIC's private DMA domain where the IOMMU
translates, and with DMA it is trusted to aim where nothing translates (a
legacy BIOS boot, EC2: [`RING1_DRIVER.md`](RING1_DRIVER.md) "Trusted DMA";
`/sys/boot/dma` says `isolated` or `trusted`). The driver is a library
linked into it
([`../nic/src/`](../nic/src/)), and netd runs the TCP/IP stack
([`../netstack/src/`](../netstack/src/): IPv4/IPv6, ARP/NDP, DHCP, SLAAC,
ICMP, UDP, TCP). Applications reach it through
[`../libnet`](../libnet) (`NetAttach`, shared rings). DNS is its own service,
`resolvd` ([`DNS.md`](DNS.md)). Design: [`RING2_NET.md`](RING2_NET.md),
[`TCP.md`](TCP.md), [`E1000E.md`](E1000E.md), [`ENA.md`](ENA.md),
[`WIFI.md`](WIFI.md) (so far `wifid` scans, on a simulated radio).

**The kernel's own stack** (eth, ARP, IP, ICMP, UDP and DHCP, with no TCP:
[`K/net/`](../kernel/src/net/)) drives a virtio-net or an ENA only on an
untranslated `crash-export` boot, whose panic path sends the crash ring.
`ping` there fails with `NetAttach: NoDev`.

## 5. How POSIX fits

Harland is POSIX-*shaped*, not POSIX. The strategy is
[`POSIX_STRATEGY.md`](POSIX_STRATEGY.md); the Linux personality is
[`POSIX_PERSONALITY.md`](POSIX_PERSONALITY.md).

| POSIX-shaped | Deliberately not |
|---|---|
| small-integer fds; `open`/`read`/`write`/`lseek`/`poll`/`getdents64`/`openat`; pipes; a cwd | no `fork`/`exec`: `spawn`, with the parent choosing each child's fds and capabilities |
| ttys and ptys with termios-like attributes and a foreground process | no signals: `Kill` is SIGKILL's effect (status 137) and Ctrl-C is the tty's |
| `mmap`/`munmap` (anonymous) | no uid/gid/root: capabilities instead |
| errno values are Linux's numbers | syscall numbers are not Linux's |
| a `stat` with POSIX mode bits | the bits are not enforced |
| | no `/dev` or `/proc`; no shared libraries or dynamic linker; every program is a static PIE |

- **The ritzlib layer.** A program calls ritzlib (`ritzlib.fs`,
  `ritzlib.process`, `ritzlib.tty`, `ritzlib.cap`, `ritzlib.ipc`, ...).
  - The OS split is by attribute, in the same files: each definition carries
    `[[target_os = "linux"]]` or `[[target_os = "harland"]]`. For example,
    [`ritzlib/sys.ritz`](../../ritz/ritzlib/sys.ritz) holds both syscall
    tables.
  - Application code never issues a raw syscall; a ratchet,
    `projects/ritz/tools/test_raw_syscall.py`, enforces it.
  - ritzlib has no POSIX shim on Harland.
- **The Linux target.** Most programs build for both OSes. A package's
  `[[bin]]` names its `target_os`, e.g. `rzsh` for Harland and `rzsh.linux`
  for Linux. The compiler toolchain (ritz1, rllvm, razm, rld, rz) is built
  for Linux too, to bootstrap.
- **Running Linux programs on Harland.** [`../../lx`](../../lx) is the
  personality:
  - `lx` is a native program that creates a VM and runs `lxk`, a small
    Linux-ABI guest kernel written in Ritz (not Linux), with the Linux
    binaries at guest ring 3;
  - the VM itself (boot memory, vCPUs, the run loop, the hypercall ring) is
    [`../libvm`](../libvm), which knows nothing of Linux: `lx` answers its
    guest's own requests through `libvm.serve`'s `ExitHandler`;
  - `linux` opens an Alpine shell; `linux CMD...` runs one command. Both run
    as the login's account, by its name and id
    ([`../../authd/lib/session_owner.ritz`](../../authd/lib/session_owner.ritz)).
    `linux --root [CMD...]` runs as the Alpine root's own root, which
    installs packages: `linux --root apk add tree`. Each
    is a port on netd's lx0 bridge, with an address of its own, and
    `linux -p HOST:GUEST` publishes a port of it on the host
    ([`OCI.md`](OCI.md) section 5);
  - the Alpine root is the login's `$HOME/.linux/alpine`; `linux` refuses to
    start when `HOME` is unset or not a directory in `/home`;
  - the guest sees the login's home at the same path and nothing else of the
    host's `/home`, which a login cannot reach.
- **Running Windows programs on Harland.** [`../../wx`](../../wx) is the
  start of the personality: `wx` creates a VM on `libvm` and runs `ntk`, a
  guest kernel written in Ritz. ntk loads a PE32+ program and
  `/lib/wx/ntdll.dll`, makes its PEB, TEB and `KUSER_SHARED_DATA`, and enters
  ntdll's `LdrInitializeThunk` at guest ring 3 (`tools/test_wx_boot.sh`). Its
  syscalls come in through `ntk/traps.ritz`: `NtTerminateProcess` is there,
  and each other one is named once on the console and returns
  `STATUS_NOT_IMPLEMENTED`, so no Windows program runs to its own code yet.

## 6. Indium, the distribution

[`DISTRIBUTION.md`](../../indium/docs/DISTRIBUTION.md) is the design. Its
section 2 records the state before the work, not today's. Indium owns the
image, `/bin/init`, `/etc` and the layout. Other projects own the programs.

- **What ships.** Every `[[bin]]` with `target_os = "harland"` in a
  workspace package ships at `/bin/<name>`. Exceptions sit next to the
  binary, in `[indium]` and `[bin.X.indium]` tables (`install`, `aliases`,
  `ship = false`). `projects/indium/tools/indium_build.py plan` prints the
  result.
- **One image** boots every mode: one system tree, one kernel and one
  loader. `make shell` and `make prism` boot the tree as the root pool, a
  read-only disk of its own; the release, EC2 and laptop disks boot it as
  `initramfs.tar`. The test image adds a `/test` layer.
- **Build:**
  - `make -C projects/indium shell` / `prism` build the image and boot it
    in QEMU;
  - `projects/indium/tools/build_os.sh` is the CI build;
  - [`IMAGE_SIZE.md`](../../indium/docs/IMAGE_SIZE.md) covers the image's
    size.
- **Release:** one version for the whole image (`indium-v<ver>` tags;
  `/etc/os-release`, `/sys/boot/version`, `uname`).
  [`RELEASE.md`](../../indium/docs/RELEASE.md) is how one is cut, published
  and verified; each release's notes are in
  [`release-notes/`](../../indium/release-notes/).

| Path | Holds |
|---|---|
| `/bin` | every shipped program, all static PIE: `init`, `rzsh`, coreutils, `netd`, `resolvd`, `wifid`, `prismd`, `ritz1`, `rz`, `lx`, ... |
| `/test` | Tier-1 fixtures and boot checks (test image only) |
| `/etc` | the image's defaults, read-only: `hostname`, `motd`, the CA bundle, `localtime`, and the starter files of `/etc/skel`, which no session sees. A file in `/var/etc` (kept) or `/run/etc` (until reboot) overrides the one at the same path ([`PERSISTENT_TREE.md` §9](PERSISTENT_TREE.md#9-etc-read-only-defaults-layered-overrides)) |
| `/run` | RAM: the services' newest log lines, svcd's binary copies and requests, and `/run/etc` |
| `/share` | `zoneinfo`, fonts, `indium` art, the Alpine minirootfs `linux` unpacks (`linux/`; the release and its sha256 are pinned in `tools/alpine_tree.py`) |
| `/lib`, `/share/ritzlib`, `/src/rz` | the dev-box layer: runtime objects and linker scripts, ritzlib, and the monorepo, so the system can rebuild itself. Read-only: build in a copy under `/home`, as the boot tests do in `/home/harland/rz` ([`tools/work_tree.sh`](../tools/work_tree.sh)) |
| `/tmp` | RAM scratch |
| `/var` or `/home` | the persistent subtree (section 3) |

**Libraries** are Ritz modules compiled into each binary; there is no
`/lib/*.so`. The `/lib` objects are inputs for building programs on the box.

**The boot disk** is a FAT32 EFI System Partition holding:
- `/EFI/BOOT/BOOTX64.EFI`;
- `/harland/kernel.elf`;
- `/harland/initramfs.tar`, the system tree, or beside a root pool only the
  rescue shell ([`ROOT_POOL.md`](ROOT_POOL.md));
- `/harland/cmdline`.

For QEMU it is an image per mode; for EC2 it is a GPT disk
([`../../indium/tools/mkec2disk.py`](../../indium/tools/mkec2disk.py)).

**Init** ([`../../indium/src/init.ritz`](../../indium/src/init.ritz),
[`boot_mode.ritz`](../../indium/src/boot_mode.ritz)) reads its words after
`--` and becomes one of these:

| Words | What runs |
|---|---|
| `mode=shell` | `rzsh` on the console, seeded POWER |
| `mode=prism` / `prism-session` | the v1 desktop |
| `mode=prism-v2` | the split session: prismd and prism-session; svcd runs authd |
| `mode=login` | `/bin/login` on the console; svcd runs authd, and a login runs rzsh in its session's job |
| `mode=test [suite=NAME]` (the default) | the Tier-1 suite, then power-off |
| `run=PATH ARGS...` | one program, then power-off |
| `mode=prismd` / `client=PATH ARGS...` | prismd and one client (`prism_client`, or `PATH`), then power-off |

An unknown word powers off rather than boot the wrong mode. Beside
every mode people work in, `mode=unlock` (the encrypted disk's `prism-v2`)
included, init keeps svcd running, and restarts nothing else. svcd starts the
services of `/etc/services`: netd, resolvd, wifid, where people log in authd,
which is swapped with sessions open (SUPERVISOR.md §3.2), and, for its first
client, updated. It restarts them when they crash
([`SUPERVISOR.md`](SUPERVISOR.md) §4.2). The kernel starts the first netd, and
svcd's takes over from it.

## 7. Prism: display and session

[`ARCHITECTURE_V2.md`](../../prism/docs/ARCHITECTURE_V2.md) is the design.

- **The framebuffer.** The kernel owns the scanout (GOP or virtio-gpu).
  `FbMap` maps it into a process that holds DISPLAY (WRITE). Ownership is a
  stack: when the last holder exits, the kernel console takes the screen
  back ([`K/drivers/display/`](../kernel/src/drivers/display/)). On
  virtio-gpu a 30 Hz tick copies the whole frame to the host until the
  owner calls `FbPresent(x, y, w, h)` once its frame is whole: the kernel
  then transfers that rectangle, waits for the host, flushes it, and the
  tick stands down for that display epoch, so no half-painted frame is
  shown and nothing is copied while the screen is still. Only the top of
  the stack presents: a client mapped over the caller keeps the tick on,
  and the caller's present shows nothing. Input
  (`InputPoll`/`InputRead`) needs INPUT. Only init holds either at boot, and
  it seeds them to exactly one process.
- **v1** (`mode=prism`, today's default desktop) is one process,
  `/bin/prism_session`. It draws the splash, the login, the wallpaper, tiled
  terminals and the ALT chords, holding DISPLAY and INPUT itself.
- **v2** (`mode=prism-v2`) separates the parts by capability:
  - `/bin/prismd`, the display server, gets DISPLAY and INPUT;
  - `/bin/prism-session`, the seat, gets the other end of a broker channel
    (`Ready`, `Connect`, `Revoke`) and CONNECT on authd's login and seat names, for
    its logins and for the seat line;
  - it runs `/bin/prism-greeter`, which logs a name and password in
    through authd and exits;
  - authd starts `/bin/session` in the login's job, which starts the
    session's programs and asks prism-session for their display
    connections; the session ending its job is the logout, and the greeter
    comes back.

  Each client talks to prismd over its own IPC channel (`MSG_DISPLAY`
  messages: surfaces with roles Toplevel, Fullscreen, Popup, Layer and
  Cursor). Pixels go through shared-memory buffers that prismd creates and
  grants. If a v2 binary or grant is missing, init falls back to v1. The
  window manager, launcher and opener processes are designed and not yet
  built.
- **Login** in v2 goes through authd ([`USERS.md`](USERS.md), "Login");
  the v1 desktop still checks one built-in account (`harland`/`harland`,
  `projects/prism/src/auth/account.ritz`).

## 8. Where older documents disagree with the code

These were found while writing this page and are left for the owning tickets.
The code is right in each case.

- **Old flat syscall numbers.** These documents predate the `group << 8 |
  index` renumbering: [`KERNEL_CONTRACT.md`](KERNEL_CONTRACT.md) (its
  section numbers, e.g. CapGrant 40, InputPoll 50), [`SMP_USER.md`](SMP_USER.md),
  [`VFS.md`](VFS.md) (233), [`TTY.md`](TTY.md) (110),
  [`RING2_NET.md`](RING2_NET.md) and [`NETWORK_DESIGN.md`](NETWORK_DESIGN.md)
  (224-228), and prism's `ARCHITECTURE_V2.md` (InputPoll 50). Some kernel
  comments do too: `mm/shm.ritz`, `fs/block_key.ritz`.
- **[`KERNEL_CONTRACT.md`](KERNEL_CONTRACT.md):**
  - it says `r8`/`r9` carry arguments 5-6; they do not;
  - it says IPC blocks; it does not;
  - it says revoke cascades; it does not;
  - it gives the process limit as 32; it is 128;
  - it documents `SYS_IPC_CALL` and `sys_version`, which do not exist.
- **[`../DESIGN.md`](../DESIGN.md) and [`../README.md`](../README.md):** they
  describe copy-on-write `fork`, a priority O(1) scheduler with per-CPU run
  queues, and synchronous L4-style IPC. None of these is the code.
- **[`ARCHITECTURE.md`](ARCHITECTURE.md):** it says the return path is
  `iretq` (it is `sysretq`) and that `SMP_USER.md` designs a big kernel lock
  (it rejects one).
- **[`GOLIATH_INTEGRATION.md`](GOLIATH_INTEGRATION.md):** it says nothing
  saves after boot and that a save writes the whole subtree; neither is
  true.
- **Stale status lines.** These still read "design" or "draft" for built
  code: [`RING2_NET.md`](RING2_NET.md), [`TCP.md`](TCP.md),
  [`AHCI.md`](AHCI.md) and [`DNS.md`](DNS.md).
  [`NETWORK_DESIGN.md`](NETWORK_DESIGN.md) draws a separate NIC driver
  process and an in-kernel TCP.
- **The device list in `/sys`.** [`SYS.md`](SYS.md) and the code that fills
  it both list virtio-console, virtio-rng and e1000e as kernel drivers. No
  such kernel drivers exist.
- **[`USERS.md`](USERS.md) and [`SUPERVISOR.md`](SUPERVISOR.md):** they
  predate jobs (JOB has replaced PROCESS, and SPAWN and KILL are checked).
- **[`POSIX_STRATEGY.md`](POSIX_STRATEGY.md):** its stage table and open
  decisions predate lx, `NotNative` and the decisions recorded in
  [`POSIX_PERSONALITY.md`](POSIX_PERSONALITY.md).
- **Prism:**
  - `ARCHITECTURE_V2.md`'s prerequisites table predates channel
    capabilities, `ShmCreate`, 128 processes and 64 ptys;
  - its protocol list omits `CreateBuffer` and `DisplayChanged`;
  - prism's `README.md` describes an API that does not exist and says
    there is no display server.
