# POSIX on Harland: the strategy

| | |
|---|---|
| Status | Decided (PX-D1 to PX-D4 on 2026-12-06, PX-D9 and PX-D10 on 2026-12-07, Aaron). PX-D5 to PX-D8 open (§6) |
| Date | 2026-12-07 |
| Audience | Harland kernel, ritzlib, lx |
| Design | [`POSIX_PERSONALITY.md`](POSIX_PERSONALITY.md): the hypervisor, lxk, the native ABI and the stages |
| Tracking | AGAST epic #6037 (§5) |

Harland has two worlds, and they don't mix.

- **Native Ritz** is what Harland is for. A program holds the capabilities
  it was granted and nothing else, talks to the kernel through typed
  handles and `Result`s, and names its text with `StrView`. It never sees
  POSIX.
- **POSIX** is a subsystem, **lx**, that runs unmodified Linux x86-64
  binaries and is binary compatible and fully POSIX compliant. It exists so
  software written elsewhere (`make`, `git`, Python, a C compiler, the
  shell utilities) runs on Harland unchanged. It is a guest, and it lives
  inside a native process's capabilities.

This replaces the first version of this document, which planned POSIX at
the source level: POSIX-shaped calls in ritzlib, an `fd` compatibility
layer and a `fork` that returns `ENOSYS`. That would have put POSIX in
every Ritz program and still not run a single Linux binary. lx does the
opposite.

## 1. Why native Ritz doesn't use POSIX

POSIX's model is the one Harland was built to replace:

| Area | POSIX | Native Ritz on Harland |
|---|---|---|
| Authority | Ambient: a process can try anything its uid allows, and mode bits decide | Granted: a process holds capabilities, each with rights, and a spawn passes exactly the ones the child gets ([`USERS.md`](USERS.md), [`KERNEL_CONTRACT.md`](KERNEL_CONTRACT.md)) |
| Identity | uid, gid, root, setuid | No kernel users and no root. authd knows users; the kernel knows jobs (USERS.md U-D1, U-D2) |
| Files | Owner and mode bits | Neither. A file belongs to its dataset, and keys protect it (U-D6) |
| Handles | `int` file descriptors of any kind, inherited by default | Typed handles that are capabilities, passed only when granted |
| Errors | `-1` and a global `errno` | `Result<T, E>` with a named error enum (STANDARD.md S-RESULT-1) |
| Text | NUL-terminated `char *` | `StrView` and `String`, pointer and length (S-TEXT-1) |
| Processes | `fork`, then `exec`, inheriting everything | One spawn with explicit I/O, environment, job and capabilities |
| Notification | Asynchronous signals | Messages and wait sets, read at points the program chooses |

A Ritz program gets none of the POSIX forms on Harland, and that is the
point (PX-D10). If native Ritz lacks something a program needs, the fix is
a native API in ritzlib, not a POSIX one.

## 2. What lx is

lx is a Linux-compatible kernel, **lxk**, written in freestanding Ritz. It
runs at guest ring 0 under Harland's hypervisor, with Linux programs at
guest ring 3 (PX-D2). A Linux syscall is a trap inside the VM and never
reaches Harland. lxk reaches the host through hypercalls that *are* native
syscalls of the lx host process, so everything a Linux program does is
bounded by that process's capabilities.

- **Binary compatible** (PX-D1): unmodified x86-64 ELF binaries built for
  Linux, static musl first, then Alpine's dynamically linked packages.
  There is no recompiling and no POSIX source layer.
- **Fully POSIX compliant** (PX-D9): every POSIX.1-2024 system interface a
  conforming program may use behaves as POSIX says: `fork`, `exec`,
  signals, threads, file modes, uids, ttys, sockets. Conformance is
  measured, not claimed: the Open POSIX Test Suite runs in full under lx in
  a boot test (L9). Linux-only interfaces beyond POSIX are implemented as
  far as real programs need them (the L8 list).
- **POSIX inside, capabilities outside.** lxk keeps POSIX's model *within*
  the VM: Linux processes see uids, mode bits and signals. None of it
  leaks out. The session's user is uid 1000, `/etc/passwd` is generated
  from authd, and the mode bits lxk reports are its own. What a Linux
  process can actually reach is whatever the lx host process was granted.
  A Linux binary running as "root" inside lx holds no more authority than
  the island it runs in.
- **Interop at the edges.** A Linux program started from rzsh gets the
  shell's stdin, stdout and stderr as host handles, so pipes work across
  the boundary. The session's launcher sends a non-native ELF to the
  session's lx island; a native ELF carries a `.note.harland` ABI note and
  runs natively (A3).

## 3. The native ABI stops copying Linux

Today Harland's syscall numbers are partly Linux's (`Read = 0`,
`Openat = 257`) and its `Stat` is Linux's `struct stat`. That was a
bootstrap convenience, and it is the first thing to go (PX-D3).

- One module, `ritzlib.harland.abi` (PX-D6, proposed), owns the native
  ABI: the `Syscall` enum numbered by subsystem, `Errno`, Harland's `Stat`
  (with no uid, gid or mode) and every struct that crosses the boundary.
  The kernel, ritzlib's Harland backend and lxk's hypercall layer all
  import it. A1 designs it, A2 renumbers everything in one flag day, and A3
  adds the ELF note.
- Linux numbers and structs live in exactly two places: inside lxk, and in
  ritzlib's Linux backend for hosted Ritz.
- V0 measured SVM as the first hypervisor backend: QEMU TCG with SVM and
  nested paging takes a VMMCALL exit (POSIX_PERSONALITY.md §3). VMX was
  not measured on that host.

## 4. Ritz on other systems (hosted)

Ritz also runs on Linux today, and that keeps working (PX-D4). ritzlib has
three tiers:

| Tier | What | Who imports it |
|---|---|---|
| Portable API | `ritzlib.fs`, `io`, `process`, `time`, `net`, ... with the same signatures on every target | applications |
| Platform backend | `ritzlib.sys` and the `[[target_os]]` code behind the portable API | ritzlib only |
| Platform-only extras | `ritzlib.harland.*` (capabilities, channels, jobs, VMs) and `ritzlib.linux.*` (epoll, io_uring) | programs that are deliberately not portable |

Application code never makes a raw syscall (H1 enforces it, H2 moves
today's callers). On Linux, the portable API is implemented with POSIX
calls, because that is what Linux offers. That is ritzlib's business, not
the program's.

A Ritz program built for `x86_64-linux` is a Linux binary, so it also runs
under lx. That gives lx a large conformance suite for free (L7): the hosted
Ritz tests must give the same results under lx as on Linux. That is a test
oracle, not a way to ship Ritz programs. On Harland, Ritz programs are
native.

## 5. The work

Epic **#6037**: four milestones, then the two goals. Status is AGAST's on
2026-12-07; AGAST is the source of truth.

**V: the hypervisor (#6038).** VM and VCPU capabilities; guest memory is the
owner's own memory; a hypercall is a syscall of the owning process.

| Card | What | Needs | Status |
|---|---|---|---|
| #6042 | V0 spike: SVM under QEMU TCG, VT-x under KVM, VM-exit cost; pick the first backend | | ready |
| #6043 | V1 VM and VCPU capabilities, first backend, hypercall dispatch, HLT, one-shot timer; a tiny guest prints | V0 | pending |
| #6044 | V2 the second backend, same tests | V1 | pending |

**A: Harland's own native ABI (#6039).**

| Card | What | Needs | Status |
|---|---|---|---|
| #6045 | A1 design `ritzlib.harland.abi`: grouped `Syscall`, `Errno`, Harland `Stat`, `.note.harland`, contract version | | ready |
| #6046 | A2 flag day: one ABI module, renumbered by subsystem, Harland `Stat`; delete the duplicate table | A1 | pending |
| #6047 | A3 the ELF ABI note; spawn refuses a foreign ELF (`NotNative`) | A2 | pending |

**H: hosted Ritz (#6040).**

| Card | What | Needs | Status |
|---|---|---|---|
| #6048 | H1 a check that application code makes no raw syscalls, starting from today's allowlist | | ready |
| #6049 | H2 move every allowlisted caller to the portable API | H1 | pending |

**L: lx (#6041).**

| Card | What | Needs | Status |
|---|---|---|---|
| #6050 | L1 lxk boots: long mode, guest page tables, static ELF, ring 3; musl "hello" on the console | V1 | pending |
| #6051 | L2 files and memory: fd table over host handles, `brk`, `mmap`, `getdents64`, `stat`, minimal `/proc`; busybox `ls`, `cat`, `sh -c` | L1, A2 | pending |
| #6052 | L3 processes: `fork`, `execve`, `wait4`, pipes, signals, ptys, job control; the launcher; busybox `ash` in Prism | L2, A3 | pending |
| #6053 | L4 threads: `clone`, futexes, several vCPUs, async hypercall ring | L3 | pending |
| #6054 | L5 file `mmap` and dynamic linking with `ld-musl`; Alpine's packages | L3 | pending |
| #6055 | L6 sockets through netd: TCP, UDP, DNS; `wget`, `git clone` over HTTPS | L2 | pending |
| #6056 | L7 conformance: the hosted Ritz suite under lx matches Linux; an LTP subset | L4, L5 | pending |
| #6057 | L8 **goal**: `make`, `git`, Python and a C compiler from Alpine build a real project under lx | L4, L5, L6 | pending |
| #6092 | L9 **goal**: the Open POSIX Test Suite in full, plus the POSIX shell and utilities, with zero unexplained failures | L7 | pending |

V0, A1 and H1 can start today. The A and H tracks don't depend on the
hypervisor.

## 6. Decisions

| # | Decision | Status |
|---|---|---|
| PX-D1 | The target is Linux x86-64 binaries built elsewhere, not POSIX source compatibility | Decided |
| PX-D2 | lx runs as a guest kernel under Harland's hypervisor (option E). No syscall redirection, no in-process personality | Decided |
| PX-D3 | Harland's native ABI stops copying Linux | Decided |
| PX-D4 | Hosted Ritz keeps working through ritzlib's portable tier | Decided |
| PX-D5 (#6058) | One lx island per session, or one per launch? | Open. Proposed: per session |
| PX-D6 (#6059) | The native ABI module lives in ritzlib as `ritzlib.harland.abi` | Open. Proposed |
| PX-D7 (#6060) | Names: `lx` for the subsystem and host program, `lxk` for the guest kernel | Open. Proposed |
| PX-D8 (#6061) | Linux binaries come from Alpine packages unpacked at image build; a package manager after L6 | Open. Proposed |
| PX-D9 | lx is binary compatible and fully POSIX compliant, measured by the Open POSIX Test Suite (L9) | Decided |
| PX-D10 | Ritz programs never use the POSIX subsystem. Native Ritz is capability grants, typed handles and `Result`s; ritzlib has no POSIX layer for Harland | Decided |

## 7. Not doing

- **POSIX in native Ritz:** no `fork`, no `errno`, no signals, no uid or
  mode bits, no POSIX shim in ritzlib's Harland backend (PX-D10).
- **Syscall redirection or a POSIX personality inside a native process**
  (PX-D2): Linux syscalls stay inside the VM.
- **Graphical Linux apps** (a Wayland bridge into Prism is its own epic),
  Linux kernel modules, and `ptrace` of Linux processes by native tools.
- **Full Linux compatibility for its own sake:** POSIX in full (L9), and
  Linux-only interfaces as far as real programs need them (L8).

[`SYSCALL_ABSTRACTION.md`](SYSCALL_ABSTRACTION.md) (the draft syscall
facade) is superseded by §3 and kept for history.
