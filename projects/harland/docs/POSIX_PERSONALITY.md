# POSIX on Harland: the lx personality

Harland runs unmodified Linux x86-64 binaries, starting with static musl
builds, inside **lx**: a small Linux-compatible kernel written in Ritz that
runs as a hardware-virtualized guest. The Harland kernel learns to run a VM.
It never learns what Linux is.

This is lx's design. The strategy, the decisions and the AGAST map are in
[`POSIX_STRATEGY.md`](POSIX_STRATEGY.md): native Ritz never uses POSIX,
and lx is binary compatible and fully POSIX compliant (PX-D9, PX-D10).
`SYSCALL_ABSTRACTION.md` (the draft syscall facade) is superseded and kept
for history.

## 1. Decisions so far

| # | Decision | By |
|---|---|---|
| PX-D1 | The target is **Linux x86-64 binaries** built elsewhere (static musl first, then Alpine packages), not POSIX source compatibility. There is no C toolchain on Harland yet, and lx doesn't need one. The Ritz C compiler is separate work that runs in parallel. | Aaron |
| PX-D2 | **Option E only.** lx runs at guest ring 0 under Harland's hypervisor; Linux programs run at guest ring 3. There is no syscall-redirection primitive and no lx running as a native process (options C and D). A full Linux VM (F) is a separate, general-purpose idea and is not this epic. | Aaron |
| PX-D3 | **Harland's native ABI stops copying Linux.** The syscall numbers are a Ritz enum designed for Ritz, `Stat` is Harland's own, and Linux numbers live only inside lx and in ritzlib's Linux backend. | Aaron |
| PX-D4 | **Hosted Ritz** (Ritz programs on Linux) keeps working through ritzlib's portable layer (§5). | Aaron |

The goal, in Aaron's words: take languages and tools that expect POSIX,
build them, and run them on this OS. The milestone that proves it is lx
running `make`, `git`, Python and a C compiler from Alpine, and building
a project with them (stage L8).

## 2. Shape

```
 Harland session (a job, USERS.md)
 ├── native processes: rzsh, Prism apps, ...
 └── lx island (a job)
     └── lx host process (native, small)
         └── VM: guest physical memory = the host process's own memory
             ├── guest ring 0: lxk (the lx kernel, freestanding Ritz)
             └── guest ring 3: Linux processes (busybox, make, python, ...)
```

- **lxk** is the Linux-compatible kernel. It implements Linux syscalls with
  Linux numbers and structs: file descriptor tables, `fork` (copy-on-write
  in its own guest page tables), `execve`, signals, futexes, `/proc`,
  `clone` threads. A Linux syscall is a guest ring 3 → ring 0 transition
  and **never leaves the VM**. That makes futexes, signals and `fork` fast,
  and it's why E beats C and D.
- **The lx host process** is a small native program. It creates the VM,
  loads lxk and the first Linux binary into guest memory, and runs the
  vCPUs. It holds the island's capabilities.
- **One island per session** (PX-D5). Every Linux process of a
  login runs inside one lxk, so pipes, `fork`, `ps` and job control between
  Linux processes stay inside the VM. A native shell that starts a Linux
  binary asks the session's island to `execve` it.

## 3. The hypervisor (Harland kernel)

**A VM is part of a process.** The kernel gains two capability types:

| Type | Rights | What it is |
|---|---|---|
| VM | CREATE_VCPU, MAP, DESTROY | guest physical memory and the nested page table (EPT on Intel, NPT on AMD) |
| VCPU | RUN, REGS, INJECT | one virtual CPU; running it is a thread of the owning process |

- **Guest memory is the owner's own memory.** MAP places a range of the
  host process's anonymous memory at a guest physical address. The kernel
  never grants a guest more than its owner already has: a page the owner
  cannot write is read-only to the guest, and the owner cannot unmap a
  range a live VM maps (Busy).
- **A hypercall is a syscall of the owning process.** When lxk executes
  `vmcall` (or `vmmcall`), the kernel takes the VM exit and dispatches
  it through the ordinary native syscall table, with the owning process's
  capabilities. Only guest CPL 0 may make one: from guest user code the
  instruction raises #UD. Only the calls `vm/hcall.ritz` names are
  dispatched, no VM or vCPU call among them; any other number returns
  NoSys. Buffer addresses are guest physical, and the kernel
  translates them through the VM's memory map. So lxk opens files, talks to
  netd and reads the tty with the **same native ABI** as any Ritz program,
  bounded by the same capabilities. No userspace monitor sits on the path,
  and there is no device emulation.
- **Other exits:** HLT blocks the vCPU thread until an interrupt is
  injected. External interrupts are handled by the host, which then
  reschedules. A triple fault or an unexpected exit ends the VM, and the
  owner sees an error from RUN.
- **Timers:** a paravirtual one-shot timer, set by hypercall and injected
  as an interrupt vector. No emulated APIC, PIT or HPET.
- **SMP:** one host thread per vCPU. lxk schedules Linux threads across
  its vCPUs.

**Two backends behind one interface:**

| Backend | Where it runs | Role |
|---|---|---|
| **SVM** (AMD) | QEMU TCG, which emulates SVM and nested paging; AMD hardware | Runs everywhere, including Aaron's WSL2 (no KVM) and CI. Correctness first. |
| **VMX** (Intel) | Intel hardware (Aaron's i7-5930K has VT-x with EPT); skronks if their KVM passes VT-x through to Harland | Speed |

**V0, measured 2026-12-09.** The probe is
`projects/harland/tools/v0_probe` (`v0.S`, `v0.ld`): a freestanding
multiboot ELF. It does not boot the Harland kernel. QEMU `-kernel` loads a
32-bit image, so the probe stays in protected mode, turns on PAE paging,
and lets TCG walk those tables as the guest's nested page tables. Two
boots of `qemu-system-x86_64 -accel tcg -cpu qemu64,+svm,+npt` agree on
the exit. The first printed:

```
cpuid vmx=0
cpuid ept=0
cpuid svm=1
cpuid npt=1
vmrun guest=vmmcall
vmrun exit=0x0000000000000081
vmrun info=0x0000000000000000 0000000000000000
vmrun reason=vmmcall
vmrun basis=rdtsc
vmrun cycles=0x00000000000465F8
vmrun cycles_dec=288248
```

CPUID reports SVM and NPT. `VMRUN` of a guest whose body is `vmmcall`
returns exit `0x81`, reason `vmmcall`, with both exit-info words zero.
The round trip is `rdtsc` around that `VMRUN`: 288248 cycles. The second
boot printed the same reason and the same basis; its count was 306638
cycles (`0x000000000004ADCE`). The count moves between boots. The exit reason does
not. QEMU's `isa-debug-exit` turns the probe's port write of `0x10` into
process status 33, `(0x10 << 1) | 1`. That status means the probe
finished.

**VMX was not measured on this host.** `/proc/cpuinfo` has neither `svm`
nor `vmx`. `/dev/kvm` exists, and `qemu-system-x86_64 -accel kvm -cpu host`
fails with `Could not access KVM kernel module: No such device`. TCG does
not implement VMX: the same boots report `vmx=0` and `ept=0`. The probe
contains a VMX/EPT sequence, and these boots never entered it, so that
sequence has no cost to record.

V2 adds the VMX controls and a 4KB EPT walk beside that SVM path. The
control words and the page-table encodings are pure and checked on the
host. The launch path is selected when SVM is absent and CPUID reports
VMX and EPT. The exit controls ask for a 64-bit host and a host EFER
load: the probe left both clear because it ran in protected mode. This
host still has no VMLAUNCH, so no exit cost is recorded.

**The first backend is SVM.** V0 ran it: TCG with SVM and nested paging,
a `VMMCALL` exit, and a measured `rdtsc` cost. VMX stays the second
backend (V2) until a host that exposes VT-x and EPT records its own cost.
The rest of the design does not depend on that order.

`LARB_PROPOSAL_VIRTUALIZATION.md` (nested Harland, live patching) builds on
the same core. lx needs none of its device emulation.

**A guest kernel stays inside its VM.** Nested paging covers memory; the
instructions that reach the host another way each exit, and
`kernel/src/vm/contain.ritz` names them and gives the answer, the same on
both backends:

| The guest runs | It gets |
|---|---|
| `rdmsr`, `wrmsr` of an MSR every entry and exit switches (FS, GS, the syscall MSRs) | its own, with no exit |
| `rdmsr`, `wrmsr` of EFER | its own, without SVM's `SVME`; on SVM each access exits |
| `rdmsr`, `wrmsr` of PAT | its own on SVM; `#GP` on VMX |
| any other MSR, `rdpmc`, `ins`, `outs`, CR8 on VMX | `#GP` |
| `in`, `out` | an empty bus: all ones, and nothing |
| `xsetbv` | `#GP`, unless it is the XCR0 the host runs |
| `invd`, `wbinvd`, `monitor`, `mwait` | nothing happens, but for `wbinvd` on a CPU that offers no exit for it (a VMX one under Hyper-V): it writes the caches back, and no data changes |
| `vmrun`, `vmload`, `vmsave`, `stgi`, `clgi`, `skinit`, `invlpga`, the VMX instructions | `#UD` |

**CR2 is the guest's own.** A VMCB holds the guest's CR2; a VMCS does not, and
a page fault of the host's own between a guest's fault and its handler would
overwrite it. So the host keeps each VMX vCPU's CR2 and writes it back before
each entry.

**A guest kernel does not keep the CPU.** The host's tick exits any guest,
one that spins with interrupts off included, with two exceptions: a `#AC`
whose ring-3 handler has a misaligned stack, and a `#DB` whose frame lands on
a breakpoint. Each is raised again by its own delivery, and the CPU starts
over without taking an interrupt (the class of CVE-2015-5307 and
CVE-2015-8104). So both exit, and the host raises them in the guest. It takes
its own interrupts before each such entry: the entry's injection faults again
before the CPU would take one. Without that, a looping guest left the host
1 tick of 47. The loop then costs what any busy guest does. A hypervisor
under Harland may intercept both for its own guests, which hides the lost
ticks but still never ends the run.

Boot test `vm-contain` runs a guest for each on the machine's backend, but
skips the `#DB` loop on QEMU's TCG, which can abort on it. CR8
has no 32-bit encoding on Intel, so only the host tests cover it.

## 4. lxk (the lx kernel)

lxk is freestanding Ritz and follows `.claude/rules/ritz-freestanding.md`.
It can reuse Harland's kernel libraries (page tables, the ELF loader, the
scheduler's data structures) where they are not tied to Harland's
hardware.

| Area | How |
|---|---|
| Files | Linux fd table → host handles via hypercall. Paths resolve through the session's mounts, so USERS.md's namespaces apply unchanged. `mmap` of a file: lxk's own page cache, filled by hypercall reads. A truncate makes each shared page past the new end fault with SIGBUS, as Linux does; a page a truncate cut reads zeros again once the file grows past it. Unlike Linux, a page a private mapping already copied stays readable past a truncate, and a page that was past the end when it was mapped stays SIGBUS when the file grows. |
| Processes | `fork`: copy-on-write in the guest page tables. `execve`: lxk's ELF loader. `wait4`, process groups, sessions: all inside lxk. |
| Signals | lxk writes the frame on the Linux stack and resumes. `rt_sigreturn` is just a syscall. With `LX_FAULTS` set in `linux`'s or `lx`'s environment, lxk names each program its own fault kills, with the address and instruction, on stderr. |
| Threads | `clone` with thread flags, futexes in lxk, threads spread over vCPUs. |
| Identity | uid and gid are made up. The session's user has the id of their authd account, `/etc/passwd` and `/etc/group` are generated from authd. That's all uids were ever good for (USERS.md). |
| tty | termios and ioctls are translated to Harland's tty calls. The pty is Harland's own. |
| Sockets | Passed to netd over the native ABI. A connection or datagram to 127/8, 0.0.0.0, `::1` or `::` stays in lxk, as Linux's loopback. `::1` is the guest's one IPv6 address (`lo` has it in rtnetlink and `/proc/net/if_inet6`); eth0 is IPv4 alone, so any other IPv6 address answers as on a Linux host with only `::1`: ENETUNREACH, or EINVAL for a link-local one with no scope. IPv4 and `::1` never cross: only a socket on `::` hears both, and with IPV6_V6ONLY `::1` alone. IP_FREEBIND does not lift EADDRNOTAVAIL for an IPv6 address. A bind to port 0 picks the port at bind (Linux's 32768-60999), and a listen on 0.0.0.0 asks netd for that same port, so a port netd already has shows as EADDRINUSE at `listen`, not at `bind`; one another of the guest's sockets holds shows at `bind`. A datagram socket on `::` or 0.0.0.0 hears the guest's own datagrams and netd's. Bound to a port by number, netd has the port from the bind on; bound to port 0, or by its first send, netd has it from the first send to outside the guest, so nothing outside reaches the socket before that (and that send leaves from another port when netd's is taken). With no netd yet this boot (`NetAddr` answers `NoEnt`), a listen on 0.0.0.0 is this machine's alone, and lxk says so once on its log (`listening on this machine only: no network service has started`). It stays local for good, even if netd starts later; a netd that is only late, restarting or swapped keeps the listen waiting for it, then ENETDOWN. A bind takes only an address the guest has (0.0.0.0, 127/8, eth0's, a multicast group, a broadcast address), or any with IP_FREEBIND; else EADDRNOTAVAIL, ahead of an earlier bind's EINVAL. An accepted socket has its listener's options. A socket's multicast groups (IP_ADD_MEMBERSHIP, MCAST_JOIN_GROUP and their leaves) are its own record, refused as Linux refuses them; an accepted socket has none, and they change what reaches the guest in no way. SO_PEERCRED names what Linux names: a unix listener's own process, the listener for its client, the client for the socket that accepts it, the maker for a socketpair; any other socket, a unix one whose server is outside the guest among them, gives pid 0 and ids of -1. MSG_MORE holds an IP stream's bytes on loopback, and an IP datagram's on any route, until a send without it; a stream through netd sends them at once. |
| Time, random | Native `ClockGettime` and `GetRandom` hypercalls. A Linux program under lx reads the clock through a vDSO (`projects/lx/lib/vdso.ritz`). |
| `/proc`, `/sys`, `/dev` | Synthesized by lxk: as much as busybox, Python and git need. |

**Blocking:** a hypercall that waited would stop its vCPU, and lx with it,
which serves every vCPU's calls. So no hypercall of lxk's waits for a peer,
and a file's `read`, `write` and `fsync` do not wait for the disk:

- a read uses `ReadNow` and a write uses `WriteNow`. When the
  stream has nothing to read or no room, lxk posts a wait on the hypercall
  ring (`libvm.hyring`: input, room or a timer, on 16 slots), gives the vCPU
  to another task, and runs the call again once the wait is over. A blocking
  write keeps the count it has written across those runs.
- a call on a host file uses `FileStart` (§5.1). One the pool's thread
  makes comes back as an fd that has input once the call is done: lxk posts
  a wait for it on the ring and runs the call again then, for its result.
  The ring slot owns that fd and lxk closes it when the slot is over, also
  when the task was killed meanwhile. The bytes travel in kernel memory, so
  nothing of the guest's is touched while the disk is at work, and lxk
  copies a read's out when its task runs again.
- one task at a time has a call under way on an open host file. The others,
  and a `close`, `dup2`, `lseek` or `ftruncate` of it, wait for their turn.
  A call's runs of 256 KiB follow each other with nothing of the same open
  file between them. Another open of the file, a second process's say, may
  come between two runs.
- a program's first touch of a page of its image reads the file the same way:
  the task waits, and faults again once the read is done. Threads that touch
  the page meanwhile wait their turn, or find it there. A page the page cache
  has is mapped without a wait, with those around it that the cache has too.
- a caught signal does not interrupt such a call: its handler runs once the
  call is over, as after Linux's disk waits. A kill ends the task at once,
  and the host finishes what it had begun, a run of a write whole.
- lx sleeps in one `ShmWait` over everything it serves: the streams on the
  ring, netd's exchange, the terminal, and the VM itself, for a vCPU that
  halts or makes a call. When a wait ends it completes the slot and, if a
  vCPU sleeps in `VmIdle`, wakes it with `VcpuInject`.
- a guest posts and runs on. lx reads the ring at a vCPU's park, so a vCPU
  with nothing to run parks once after a post, and a busy one at the end of
  its slice.

What still waits for the disk in place, and stops the vCPU for as long:
`exec`'s own reads of a file, a system call that is the first to touch an
image page, a traced program's page faults, `msync` and the write-back of a
shared mapping, `io_uring`'s file operations, calls on paths (`open`, `stat`,
`rename`, `link`), the end of a process with a call under way on a file it
has open, and a file call when the kernel has no room to start one more.
A served hypercall can also wait while `kpool` computes: both run on the
boot CPU, and checking a 128 KiB record is one stretch of it: 0.37 ms on a
2014 Intel i7-5930K, 9.5 ms under TCG.

**Ends:** a process is reported to its parent, which may then reap it and so
free its page tables, only once no other vCPU has those tables loaded. A
live process that shares them (`CLONE_VM`) delays nothing: they go with the
last process on them. A thread killed while it runs on another vCPU ends
there, at that vCPU's IPI.

**File identity:** the host has no inode numbers, so lxk keys a file by
its path (`lib.names` keeps the hard links of one file on one key). A
rename of a directory gives each file open or mapped under it the key of
its new path, through the name the file was first opened by. A file first
opened by a hard link outside the directory misses that: its name inside
the directory keeps the old path's row, and an open of the new path is
another file. In a login's Alpine root the bound home is a mount of its
own, and its files' numbers say so: a rename or a link into it or out of it
is `EXDEV`, as across any two mounts on Linux.

**Interop:** a Linux process started from rzsh gets the shell's stdin,
stdout and stderr as host handles, so `ls | lx grep foo` works across the
boundary.

**Out of scope:** graphical Linux apps (a Wayland bridge into Prism is its
own epic), Linux kernel modules, `ptrace` of Linux processes by native
tools, and Linux-only interfaces beyond what L8's programs need. POSIX
itself is not optional: L9 runs the Open POSIX Test Suite in full.

## 5. The native ABI and hosted Ritz

### 5.1 One source for the native ABI

This is the native contract, and it is the live numbering. The same text
is the plan section of [`KERNEL_CONTRACT.md`](KERNEL_CONTRACT.md). ABI
version 1 is this section. A binary with no `.note.harland` note is not
version 1.

**The module is `ritzlib.harland.abi`.** PX-D6 is decided: the kernel
already imports ritzlib, and ritzlib must not import harland, so the
native numbers live in ritzlib. `enum Syscall`, `enum SyscallGroup`,
`enum FileKind` and `Timespec` are that module. It imports nothing.
`Errno` stays in `ritzlib.errno`, shared by both targets, and is not
renumbered.

`syscall/numbers.ritz` re-exports `Syscall`. It is not a second enum.
ritzlib's Harland `const SYS_*` are those discriminants written as
integers, because a const initializer cannot name an enum variant.
`ritz0/tests/test_harland_syscall_dispatch.py` checks each integer
against the enum, and checks that every discriminant is at least `0x100`.
Linux's `const SYS_*` stay the x86_64 numbers.

The kernel's file record is `ritzlib.harland.stat` `Stat`. `ritzlib.sys`
does not import it, so Linux's `struct stat` can stay in that file beside
a field-identical Harland struct. The methods shared code calls live on
the Harland struct. A console, a pipe, a pty and a directory report
`size` 0. There is no owner. `perm` holds the permission bits the entry
was made with, and `type_mode()` returns the kind's type bits with them.

Dispatch stores `group * 32 + index` in a 512-entry table. Group 0, an
index of 0, a group of 16 or more, and an index of 32 or more are
`Errno.NoSys`. The handler is selected by the `Syscall` value.

**Numbered by subsystem.** A variant's value is `group << 8 | index`, and
`index` starts at 1, so a value below 256 is not a native syscall. A
leftover Linux number then fails the dispatch instead of calling some
other operation. `Read` is `0x101`. The Linux-like table is not live.

```ritz
pub enum SyscallGroup: u64
    File = 1
    Process = 2
    Ipc = 3
    Cap = 4
    Time = 5
    Tty = 6
    Display = 7
    Driver = 8
    Net = 9
    Shm = 10
    System = 11
    Vm = 12
    Debug = 15
```

`Was` is the discriminant this value replaced. `Value` is the live
number, `(group << 8) | index`.

File (group 1), 37 calls:

| Call | Was | Index | Value |
|---|---:|---:|---:|
| Read | 0 | 1 | 0x101 |
| Write | 1 | 2 | 0x102 |
| Open | 2 | 3 | 0x103 |
| Close | 3 | 4 | 0x104 |
| Stat | 4 | 5 | 0x105 |
| Fstat | 5 | 6 | 0x106 |
| Lseek | 8 | 7 | 0x107 |
| Poll | 7 | 8 | 0x108 |
| Readdir | 17 | 9 | 0x109 |
| Getdents64 | 217 | 10 | 0x10A |
| Ftruncate | 77 | 11 | 0x10B |
| Rename | 82 | 12 | 0x10C |
| Mkdir | 83 | 13 | 0x10D |
| Rmdir | 84 | 14 | 0x10E |
| Link | 86 | 15 | 0x10F |
| Unlink | 87 | 16 | 0x110 |
| Statfs | 137 | 17 | 0x111 |
| Utimensat | 280 | 18 | 0x112 |
| Openat | 257 | 19 | 0x113 |
| Mkdirat | 258 | 20 | 0x114 |
| Sync | 162 | 21 | 0x115 |
| Pipe | 29 | 22 | 0x116 |
| Getcwd | 26 | 23 | 0x117 |
| Chdir | 27 | 24 | 0x118 |
| Symlink | — | 25 | 0x119 |
| Readlink | — | 26 | 0x11A |
| Lstat | — | 27 | 0x11B |
| Fsync | — | 28 | 0x11C |
| Chmod | — | 29 | 0x11D |
| Fchmod | — | 30 | 0x11E |
| Unlinkat | — | 31 | 0x11F |
| Symlinkat | — | 32 | 0x120 |
| Fcntl | — | 33 | 0x121 |
| WriteNow | — | 34 | 0x122 |
| ReadNow | — | 35 | 0x123 |
| FileStart | — | 36 | 0x124 |
| FirstLink | — | 37 | 0x125 |
| StoreRing | — | 38 | 0x126 |
| StoreRingWait | — | 39 | 0x127 |

`WriteNow(fd, buf, len)` is `Write` that never waits for room: a pipe or a
pty with none is `-EAGAIN`, one with too little takes what fits, and any
other fd is written as `Write` does. `ReadNow(fd, buf, len)` is `Read` that
never waits for input: a pipe, a pty or the console with none is `-EAGAIN`.

`FileStart(fd | kind << 32, buf, len, at)` reads (kind 0), writes (1) or syncs
(2) a file without waiting for the disk. `at` is where in the file, or -1 for
its position, which the call then moves. A call made in place, a read the
open file's own copy answers or one on a stream, returns its count, as `Read`
and `Write` do. Any other goes to the pool's thread and returns `1 << 32 | op`
as soon as it is queued, before the thread starts it: `op` is a new fd,
readable for `Poll` and `ShmWait` once the call is done. Then
`ReadNow(op, buf, len)` gives the result and a read's bytes (`-EAGAIN` before),
and `Close(op)` lets go of it.

- One call moves at most 256 KiB: a longer one is short.
- An open file is at one call at a time. A `FileStart` that finds it at
  another returns an `op` that ends with that one, and whose result is
  `-EBUSY`: start the call again. Every other call on the file waits.
- The call goes on when the file, `op` or the process is closed or ends.
- `op` is no file: a `FileStart` on it, of any kind, is `-EBADF`, whether its
  call is under way or done.
- At most 64 calls are held at once, 32 of them one process's, each until its
  result is let go of. Past that, or with no memory or fd for it, the call is
  made in place and waits.

Process (group 2), 17 calls:

| Call | Was | Index | Value |
|---|---:|---:|---:|
| Exit | 20 | 1 | 0x201 |
| Spawn | 21 | 2 | 0x202 |
| Wait | 22 | 3 | 0x203 |
| Getpid | 23 | 4 | 0x204 |
| Yield | 24 | 5 | 0x205 |
| SpawnArgs | 25 | 6 | 0x206 |
| SpawnBg | 28 | 7 | 0x207 |
| SpawnIo | 90 | 8 | 0x208 |
| SpawnTraced | 99 | 9 | 0x209 |
| WaitNohang | 91 | 10 | 0x20A |
| Kill | 92 | 11 | 0x20B |
| JobCreate | 245 | 12 | 0x20C |
| JobKill | 246 | 13 | 0x20D |
| JobList | 247 | 14 | 0x20E |
| ProcessAncestry | — | 15 | 0x20F |
| WaitAny | — | 16 | 0x210 |
| JobSetLimits | — | 17 | 0x211 |
| GroupKill | — | 18 | 0x212 |
| SpawnStart | — | 19 | 0x213 |
| JobOpen | — | 20 | 0x214 |

Ipc (group 3): `IpcSend` 30 → `0x301`, `IpcRecv` 31 → `0x302`,
`IpcClose` 33 → `0x303`, `ChannelCreate` 100 → `0x304`.

Cap (group 4): `CapGrant` 40 → `0x401`, `CapRevoke` 41 → `0x402`,
`CapDerive` 42 → `0x403`, `CapInfo` 43 → `0x404`, `CapCheck` 44 → `0x405`.

Time (group 5): `Nanosleep` 93 → `0x501`, `ClockGettime` 94 → `0x502`,
`ClockSettime` 95 → `0x503`.

Tty (group 6): `TtySetfg` 16 → `0x601`, `TtyGetattr` 18 → `0x602`,
`TtySetattr` 19 → `0x603`, `PtyOpen` 96 → `0x604`,
`TtyGetwinsize` 97 → `0x605`, `TtySetwinsize` 98 → `0x606`,
`TtyAttach` 110 → `0x607`.

Display (group 7): `FbInfo` 210 → `0x701`, `FbMap` 211 → `0x702`,
`FbEpoch` 212 → `0x703`, `IvshmemMap` 213 → `0x704`.

Driver (group 8): `DrvIrqWait` 220 → `0x801`, `DrvMmioMap` 221 → `0x802`,
`DrvDmaAlloc` 222 → `0x803`, `DrvDmaFree` 223 → `0x804`,
`DrvNotifyWait` 231 → `0x805`, `InputPoll` 50 → `0x806`,
`InputRead` 51 → `0x807`, `InputAxis` 52 → `0x808`.

Net (group 9): `NetInfo` 224 → `0x901`, `NetAddr` 225 → `0x902`,
`NetPublish` 226 → `0x903`, `NetAttach` 228 → `0x904`,
`NetPublishAsync` 236 → `0x905`, `ResolverServe` 237 → `0x906`,
`ResolverAttach` 238 → `0x907`, `ResolverNarrow` 239 → `0x908`.

Calls added since have only a grouped number: `ServiceServe` `0x305`,
`ServiceHandover` `0x306`, `ServiceConnect` `0x307`, `ServiceHold` `0x308`,
`ServiceRelease` `0x309`, `ServiceLimit` `0x30A` (group 3),
`ServiceNarrow` `0x408` (group 4).

Shm (group 10): `ShmMap` 227 → `0xA01`, `ShmWait` 229 → `0xA02`,
`ShmNotify` 230 → `0xA03`, `ShmCreate` 235 → `0xA04`.

System (group 11), 25 calls:

| Call | Was | Index | Value |
|---|---:|---:|---:|
| Mmap | 9 | 1 | 0xB01 |
| Munmap | 11 | 2 | 0xB02 |
| AcpiPoweroff | 200 | 3 | 0xB03 |
| Reboot | 201 | 4 | 0xB04 |
| GetRandom | 232 | 5 | 0xB05 |
| SysfsRegister | 233 | 6 | 0xB06 |
| PcmPlay | 234 | 7 | 0xB07 |
| BlockKeyInstall | 240 | 8 | 0xB08 |
| BlockKeyWipe | 241 | 9 | 0xB09 |
| ProfStart | 242 | 10 | 0xB0A |
| ProfStop | 243 | 11 | 0xB0B |
| ProfDrain | 244 | 12 | 0xB0C |
| PcmOpen | — | 13 | 0xB0D |
| PcmWrite | — | 14 | 0xB0E |
| PcmStatus | — | 15 | 0xB0F |
| PcmClose | — | 16 | 0xB10 |
| BootProgress | — | 17 | 0xB11 |
| BlockHeaderRead | — | 18 | 0xB12 |
| TraceRead | — | 19 | 0xB13 |
| HomeKeyLoad | — | 20 | 0xB14 |
| BlockHeaderWrite | — | 21 | 0xB15 |
| BlockSetupFinish | — | 22 | 0xB16 |
| SetupAnswers | — | 23 | 0xB17 |
| TraceAttach | — | 24 | 0xB18 |
| TraceDetach | — | 25 | 0xB19 |
| TpmTransact | — | 26 | 0xB1A |
| PoolTpmStore | — | 27 | 0xB1B |

Vm (group 12), twelve calls. Dispatch stores `group * 32 + index`, so
`0xC01` is slot 385 of the 512-entry table.

| Call | Was | Value |
|---|---:|---:|
| VmCreate | 262 | 0xC01 |
| VcpuCreate | 263 | 0xC02 |
| VmMap | 264 | 0xC03 |
| VmDestroy | 265 | 0xC04 |
| VcpuRun | 266 | 0xC05 |
| VcpuRegs | 267 | 0xC06 |
| VcpuInject | 268 | 0xC07 |
| VmTimer | 269 | 0xC08 |
| VcpuStart | — | 0xC09 |
| VcpuWait | — | 0xC0A |
| VmIpi | — | 0xC0B |
| VmIdle | — | 0xC0C |
| VcpuIrq | — | 0xC0D |

`VmCreate` needs CREATE on a HYPERVISOR capability and returns a VM
handle; a process holds at most two VMs (`-EAGAIN` beyond), and its exit
destroys them. `VmDestroy` ends every handle to the VM and its vCPUs: a
later VM in the same slot has a new id. `VcpuCreate(vm)` needs CREATE on that VM
and returns a VCPU handle. `VmMap(vm, gpa, user, len)` needs WRITE.
It takes the caller's own pages, device registers the caller maps, and
shared memory: one object a call, which the VM then holds, so its pages stay
until the VM is destroyed even if the caller's handle is revoked. A file's
page, a shared program page, a DMA run lent by another process or the
caller's own storage ring (`StoreRing`) is `-EFAULT`. While the VM lives, `Munmap` of those pages and a `MAP_FIXED`
`Mmap` over them are `-EBUSY`.
`VmDestroy(vm)` needs DELETE. `VcpuRun(vcpu)` needs EXECUTE and returns 0
when the guest halts, or an errno when the VM has ended. `VcpuRegs(vcpu,
op, value)` needs READ: op 0 reads the guest rax, op 1 sets rip from
value. `VcpuInject(vcpu, vector)` needs SEND. `VcpuIrq(vcpu, irq, vector)` needs
SEND and an IRQ handle: from then on each of that device's interrupts goes
into the vCPU as `vector`, waking it from `VmIdle` or kicking its CPU out of
the guest; vector 0 ends it. `VmTimer(vector, cycles)`
succeeds only while a hypercall of that vCPU is being dispatched; a guest's
VmTimer is served on its vCPU's CPU and never reaches the table.
`VcpuStart(vcpu)` needs EXECUTE: the vCPU runs from a runner on a CPU of
its own (off the caller's home when another is started), as that CPU's
idle work, until it halts; a restart after a halt runs it on. A
hypercall it makes is served by the caller inside `VcpuWait`.
`VcpuWait(vm, mode)` needs CREATE on the VM and returns the ordinal of a
started vCPU that halted (vCPUs count from 0 in creation order), or the
errno one ended with; each halt is reported once. `mode` 0 waits for one;
1 serves the calls waiting now and returns `-EAGAIN` when none has halted,
and any other mode is `-EINVAL`. A `ShmWait` whose sources list the VM says
when to look again. `VcpuInject` reaches a started vCPU too, as `VmIpi`
does. On VMX `VcpuStart` is `-ENOSYS`. `VmIpi(ordinal,
vector)` and `VmIdle()` are a guest's: `VmIpi` injects `vector` into a
sibling vCPU, waking it from `VmIdle` or kicking its CPU out of the guest,
and `VmIdle` sleeps until one arrives (it may return early). A process
calling either gets `-EINVAL`.

Debug (group 15): `DebugPrint` 255 → `0xF01`, `Smp` 254 → `0xF02`,
`SmpUser` 253 → `0xF03`, `SmpUserLocal` 252 → `0xF04`. `Smp`, `SmpUser`
and `SmpUserLocal` are kernel self-tests. They share this numbering so
the dispatcher has one table. A user program does not call them.
`PanicTest` `0xF05` (new, no old number) panics the kernel, only on a
boot with the kernel word `panic-on-request` (`-ENOSYS` otherwise).

That is 24 + 14 + 4 + 5 + 3 + 7 + 4 + 8 + 8 + 4 + 12 + 4 = 97, plus the
twelve Vm calls above: 109 live numbers. The 97 are the A1 inventory.

**Dispatch matches the value.** `syscall_dispatch` turns `rax` into the
slot `group * 32 + index` and calls the handler registered for that
`Syscall`. A number with no slot, or a slot with no handler, is
`Errno.NoSys`. ritzlib returns `Result<T, Errno>` one layer up, as it
already must (STANDARD.md S-RESULT-1).

**Harland's `Stat`.** The native record replaces Linux's `struct stat`.
It has no `uid`, no `gid` and no `mode` (USERS.md U-D6). The kernel keeps
one file clock (`kfs_clock`) and reports that one time. The methods on
ritzlib's Harland `Stat` repeat it as atime, mtime and ctime.

```ritz
pub enum FileKind: u8
    None = 0
    File = 1
    Dir = 2
    Console = 3
    Pipe = 4
    Pty = 5

pub struct Stat
    kind: FileKind
    size: u64            # bytes; 0 for a directory, a console, a pipe, a pty
    dataset: u64         # the dataset the file lives in; 0 when it has none
    ino: u64             # stable within that dataset; 0 when it has none
    modified: Timespec   # the one file clock
```

`Timespec` stays `tv_sec: i64`, `tv_nsec: i64`
(`kernel/src/syscall/runtime/time.ritz`). `dataset` is 0 for a console, a
pipe, a pty, and for a namespace entry until the namespace reports a
dataset id. Today's `stat_record` writes `st_ino` 0; `ino` stays 0 until
the namespace has one. `getdents64`'s `d_ino` (directory index plus one)
is a different field and is not this `ino`. Linux's `struct stat` exists
only inside lxk and in ritzlib's Linux backend. lxk expands the one
`modified` time into Linux atime, mtime and ctime, and invents the uid,
gid and mode it shows its guests.

**The other boundary records keep their layout.** `Timespec` lives in
`ritzlib.harland.abi`. These stay where they are: `Winsize` (four `u16`,
`ritzlib/sys.ritz`), `TtyAttrs`, `Statfs` (the fifteen `i64` counts
`ritzlib.fs` reads), `SpawnStdio`, `SpawnCaps` (`SPAWN_CAP_MAX` is 32),
`SpawnIo`, `PipeFds`, `PtyFds`, `NetInfo`, `NetAddr` (`driver_abi`
`link.ritz`), `DmaAlloc`, `FbInfo` (24 bytes), `CapInfo`, `MsgHeader`,
`Dirent`. `Getdents64` keeps filling Linux's `linux_dirent64` until the
follow-up below replaces that pair.

**`Errno` keeps its values.** Each existing discriminant stays the negated
Linux number (`Perm = -1` through `NotEmpty = -39`, with the same gaps).
Those values are not syscall numbers, both backends already share them,
and A2 does not renumber them. Spawn returns one Harland-only variant:

```ritz
NotNative = -256    # an ELF with no .note.harland note, or a note of another version
```

`-256` collides with no Linux errno. The kernel enum carries it, and
`ritz0/test_harland_errno.py` checks it beside the Linux numbers.
ritzlib has no constant for it.

**The ELF note.** A native ELF carries a `.note.harland` note. `namesz` is
8 and the name is `Harland\0`. `descsz` is 4. `type` is 1. The descriptor
is a little-endian `u32`, the ABI version. Version 1 is this section.
`VersionInfo.major` tracks the same number. KERNEL_CONTRACT.md's header
is ABI version 1. A binary with no note is not version 1. A scripted
freestanding link emits the note, and spawn refuses an ELF without a
version-1 note, returning `Errno.NotNative`.
The session's launcher then sends that binary to the lx island.

**A flag day renumbers, and does not merge.** Every binary in the image is
built from this tree, so A2 renumbers the kernel, ritzlib and every user
program in one change. Behaviour stays. These pairs are the same operation
twice and are later cards, not part of A2: `Open`/`Openat`,
`Mkdir`/`Mkdirat`, `Unlink`/`Unlinkat`, `Symlink`/`Symlinkat`,
`Readdir`/`Getdents64`, and the five spawn calls
`Spawn`, `SpawnArgs`, `SpawnBg`, `SpawnIo`, `SpawnTraced`.

PX-D6 is decided: the module is `ritzlib.harland.abi`. PX-D5 (#6058),
PX-D7 (#6060) and PX-D8 (#6061) stay open. This design raises no new
question.

### 5.2 Hosted Ritz: three tiers in ritzlib

"Hosted" means Ritz running on someone else's OS (Linux today, others
later). "Native" means Ritz on Harland. "Freestanding" means the Harland
kernel, Indium and lxk.

| Tier | Modules | Who imports it |
|---|---|---|
| **Portable API** | `ritzlib.fs`, `io`, `process`, `time`, `net`, `random`, `path`, ... Results with named error enums, the same signature on every target | applications |
| **Platform backend** | `ritzlib.sys` and the `[[target_os]]` code behind the portable API: Linux numbers for hosted, `ritzlib.harland.abi` for native | ritzlib only |
| **Platform-only extras** | `ritzlib.harland.*` (capabilities, channels, jobs, shm, VM) and `ritzlib.linux.*` (epoll, io_uring, ...), each gated by `[[target_os]]` | programs that are deliberately not portable |

The rule: application code never calls `syscall0`..`syscall6` (or
`__syscall0`..`__syscall6`) and never names a raw `SYS_*` constant from
`ritzlib/sys.ritz`. H1's check is
`projects/ritz/tools/test_raw_syscall.py`, collected by
`make -C projects/ritz tools-unit`. It fails when a file outside ritzlib
newly does either, and it fails when the allowlist still names a file
that no longer does. The allowlist only shrinks. A kernel `SYS_LOCAL`,
a `SYS_PAGE_BYTES`, or any other name that `ritzlib/sys.ritz` does not
declare as `const SYS_*`, is not a raw syscall number and the check
leaves it alone.
H2 moved the application callers onto the portable API, adding what it
lacked. The remainder stays. The ten Harland tier-1 children invoke a raw
number and check the integer the kernel returns, and the three ritz0
level tests exercise the syscall intrinsic at that compiler level. ritz1
is not on the list.

**A test oracle for free.** A Ritz program built for `x86_64-linux` is a
Linux binary, so it runs under lx too. Once lx can run it, the hosted test
suite run under lx must give the same results as on Linux (stage L7).
That's a large, real-world conformance suite we already have.

## 6. Stages

| Stage | What | Label | Needs |
|---|---|---|---|
| V0 | Spike: does QEMU TCG run an SVM guest with nested paging? Does KVM on a skronk pass VT-x through to Harland? Measure VM-exit cost on each. Pick the first backend. | code | |
| V1 | Kernel: VM and VCPU capabilities, guest memory from the owner's memory, the first backend, hypercall = owner's syscall, HLT, injected one-shot timer. A tiny freestanding Ritz guest prints through a hypercall. | heavy | V0 |
| V2 | Kernel: the second backend, the same tests | heavy | V1 |
| A1 | Native ABI design: `ritzlib.harland.abi`, grouped numbering, Harland `Stat`, the `.note.harland` note, contract version | code | |
| A2 | Flag day: renumber kernel, ritzlib and every user program; delete the duplicate table and its diff test | heavy | A1 |
| A3 | The ELF ABI note: the linker emits it, spawn refuses ELFs without it | heavy | A2 |
| H1 | The portable-tier rule: a check that application code makes no raw syscalls, with today's allowlist | code | |
| H2 | Move the allowlisted files to the portable API | code | H1 |
| L1 | lxk boots in the VM: long mode, guest page tables, loads a static ELF, ring 3, `write` and `exit_group`. A static musl "hello" prints on the Harland console. | heavy | V1 |
| L2 | Files and memory: fd table over host handles, `brk`, anonymous `mmap`, `getdents64`, `stat`, `uname`, a minimal `/proc`. Busybox `ls`, `cat` and `sh -c` work. | heavy | L1, A2 |
| L3 | Processes: `fork`, `execve`, `wait4`, pipes, signals, ptys and job control; the launcher (spawn of a non-native ELF goes to the session's island); `/etc/passwd` from authd. Interactive busybox `ash` in the Prism terminal. | heavy | L2, A3 |
| L4 | Threads: `clone` threads, futexes, several vCPUs, the async hypercall ring. A multithreaded test program and Python's threading tests. | heavy | L3 |
| L5 | `mmap` of files, dynamic linking with `ld-musl`. Alpine's dynamically linked packages run. | heavy | L3 |
| L6 | Sockets through netd: TCP, UDP, DNS. `wget` and `git clone` over HTTPS. | heavy | L2 |
| L7 | Conformance: the hosted Ritz test suite under lx matches Linux; a chosen subset of the Linux Test Project | code | L4, L5 |
| L8 | Milestone: `make`, `git`, Python and a C compiler from Alpine run under lx and build a real project | heavy | L4, L5, L6 |
| L9 | Conformance goal: the Open POSIX Test Suite in full, plus the POSIX shell and utilities, with zero unexplained failures | heavy | L7 |

The A and H tracks can start now and don't depend on the hypervisor.
V0 can also start now.

## 7. Decisions

All four were decided as proposed (Aaron, 2026-12-10). PX-D6 put the
native ABI module in `ritzlib.harland.abi`.

| # | Question | Decision |
|---|---|---|
| PX-D5 | One lx island per session, or one per launch? | Per session: Linux processes share pipes, `/tmp` and job control. A separate island stays possible for a sandboxed launch. |
| PX-D7 | Names | `lx` for the personality and the host program, `lxk` for the guest kernel |
| PX-D8 | Where do Linux binaries come from? | Alpine packages unpacked into a dataset at image build time to start. A package manager (`apk` under lx, or a Ritz one) comes after L6. |
