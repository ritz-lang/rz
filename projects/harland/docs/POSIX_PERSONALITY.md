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
- **One island per session** (proposed, PX-D5). Every Linux process of a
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
  never grants a guest more than its owner already has.
- **A hypercall is a syscall of the owning process.** When lxk executes
  `vmcall` (or `vmmcall`), the kernel takes the VM exit and dispatches
  it through the ordinary native syscall table, with the owning process's
  capabilities. Buffer addresses are guest physical, and the kernel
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

Stage V0 measures both and settles the order. The rest of the design
doesn't depend on which one comes first.

`LARB_PROPOSAL_VIRTUALIZATION.md` (nested Harland, live patching) builds on
the same core. lx needs none of its device emulation.

## 4. lxk (the lx kernel)

lxk is freestanding Ritz and follows `.claude/rules/ritz-freestanding.md`.
It can reuse Harland's kernel libraries (page tables, the ELF loader, the
scheduler's data structures) where they are not tied to Harland's
hardware.

| Area | How |
|---|---|
| Files | Linux fd table → host handles via hypercall. Paths resolve through the session's mounts, so USERS.md's namespaces apply unchanged. `mmap` of a file: lxk's own page cache, filled by hypercall reads. |
| Processes | `fork`: copy-on-write in the guest page tables. `execve`: lxk's ELF loader. `wait4`, process groups, sessions: all inside lxk. |
| Signals | lxk writes the frame on the Linux stack and resumes. `rt_sigreturn` is just a syscall. |
| Threads | `clone` with thread flags, futexes in lxk, threads spread over vCPUs. |
| Identity | uid and gid are made up. The session's user is uid 1000, `/etc/passwd` and `/etc/group` are generated from authd. That's all uids were ever good for (USERS.md). |
| tty | termios and ioctls are translated to Harland's tty calls. The pty is Harland's own. |
| Sockets | Passed to netd over the native ABI. |
| Time, random | Native `ClockGettime` and `GetRandom` hypercalls. A vDSO for `clock_gettime` comes later. |
| `/proc`, `/sys`, `/dev` | Synthesized by lxk: as much as busybox, Python and git need. |

**Blocking:** a hypercall that blocks blocks only its vCPU. At first lxk
runs as many vCPUs as it needs, so other Linux threads keep running. An
asynchronous hypercall ring is a later optimization (L4).

**Interop:** a Linux process started from rzsh gets the shell's stdin,
stdout and stderr as host handles, so `ls | lx grep foo` works across the
boundary.

**Out of scope:** graphical Linux apps (a Wayland bridge into Prism is its
own epic), Linux kernel modules, `ptrace` of Linux processes by native
tools, and Linux-only interfaces beyond what L8's programs need. POSIX
itself is not optional: L9 runs the Open POSIX Test Suite in full.

## 5. The native ABI and hosted Ritz

### 5.1 One source for the native ABI

Today the kernel's `enum Syscall: u64` (`kernel/src/syscall/numbers.ritz`)
and ritzlib's `SYS_*` constants (`ritzlib/sys.ritz`) are two copies, kept
in step by a test. Many numbers are Linux's (`Read = 0`, `Mmap = 9`,
`Openat = 257`), and `Stat` is Linux's `struct stat`.

Proposed (A1 designs it, A2 does it):

- **One module owns the ABI**, imported by the kernel, ritzlib's Harland
  backend and lxk's hypercall layer: `enum Syscall`, `Errno`, and every
  struct that crosses the boundary. It lives in ritzlib (proposed
  `ritzlib.harland.abi`, PX-D6), because the kernel already imports
  ritzlib and ritzlib must not import harland. The duplicate table and its
  diff test are deleted.
- **Numbered by subsystem**, so that numbers mean something and nobody is
  tempted to match Linux. A variant's value is `group << 8 | index`:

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

  The kernel dispatches with `match Syscall.from(rax)`. ritzlib returns
  `Result<T, Errno>` one layer up, as it already must (STANDARD.md
  S-RESULT-1).
- **Harland's own structs.** `Stat` gets a kind enum, size, a dataset id,
  an inode and nanosecond times, with no uid, gid or mode bits
  (USERS.md U-D6). Linux's `struct stat` exists only inside lxk and
  ritzlib's Linux backend.
- **Binaries say which ABI they use.** A native ELF carries a
  `.note.harland` note with the ABI version. Spawn refuses an ELF
  without it (`Errno.NotNative`), and the session's launcher sends that
  binary to the lx island. KERNEL_CONTRACT.md gets the version bump.
- **A flag day, with renumbering only.** Every binary in the image is
  built from this tree, so A2 renumbers the kernel, ritzlib and every user
  program in one change, with no behaviour change. Merging duplicates
  (`Open`/`Openat`, `Readdir`/`Getdents64`, the four `Spawn*` calls) is
  separate follow-up work, one card each.

### 5.2 Hosted Ritz: three tiers in ritzlib

"Hosted" means Ritz running on someone else's OS (Linux today, others
later). "Native" means Ritz on Harland. "Freestanding" means the Harland
kernel, Indium and lxk.

| Tier | Modules | Who imports it |
|---|---|---|
| **Portable API** | `ritzlib.fs`, `io`, `process`, `time`, `net`, `random`, `path`, ... Results with named error enums, the same signature on every target | applications |
| **Platform backend** | `ritzlib.sys` and the `[[target_os]]` code behind the portable API: Linux numbers for hosted, `ritzlib.harland.abi` for native | ritzlib only |
| **Platform-only extras** | `ritzlib.harland.*` (capabilities, channels, jobs, shm, VM) and `ritzlib.linux.*` (epoll, io_uring, ...), each gated by `[[target_os]]` | programs that are deliberately not portable |

The rule: application code never calls `syscallN` or names a `SYS_*`.
Today about 50 files outside ritzlib do. H1 adds a check that fails on
new ones and starts from today's list as an allowlist that must shrink.
H2 moves those files to the portable API, adding what it lacks. The
compiler's own use of `ritzlib.sys` (ritz0, ritz1) moves too, since it is a
hosted program like any other.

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

## 7. Open questions

| # | Question | Proposed |
|---|---|---|
| PX-D5 | One lx island per session, or one per launch? | Per session: Linux processes share pipes, `/tmp` and job control. A separate island stays possible for a sandboxed launch. |
| PX-D6 | Where does the native ABI module live? | `ritzlib.harland.abi`: the kernel already imports ritzlib, and ritzlib must not import harland. |
| PX-D7 | Names | `lx` for the personality and the host program, `lxk` for the guest kernel |
| PX-D8 | Where do Linux binaries come from? | Alpine packages unpacked into a dataset at image build time to start. A package manager (`apk` under lx, or a Ritz one) comes after L6. |
