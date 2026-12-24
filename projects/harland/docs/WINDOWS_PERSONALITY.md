# Windows on Harland: the wx personality

Harland runs unmodified Windows x86-64 programs inside **wx**: a
Windows-flavoured kernel written in Ritz, **ntk**, that runs as a
hardware-virtualized guest on the same hypervisor as lx
(`POSIX_PERSONALITY.md`). Above ntk run Wine's Windows-side DLLs and the
program itself. There is no Linux anywhere in the stack, and the Harland
kernel never learns what Windows is.

## 1. Decisions so far

| # | Decision | By |
|---|---|---|
| WX-D1 | The target is **unmodified Windows x86-64 programs** (PE files built elsewhere), not Win32 source compatibility. 32-bit programs come later through WoW64. | Aaron |
| WX-D2 | **ntk, directly.** A Windows-flavoured guest kernel in Ritz at guest ring 0 under Harland's hypervisor; Windows programs at guest ring 3. Wine running on lx is not a stepping stone, and a real Windows VM is out of scope. | Aaron |
| WX-D3 | **Apps and games in parallel.** The apps track (console, then GDI and windows on Prism) and the games track (Direct3D through DXVK and VKD3D-Proton on Harland's Vulkan) are filed together and scheduled independently. | Aaron |
| WX-D4 | **Names:** `wx` for the personality and its host program, `ntk` for the guest kernel. | Aaron |
| WX-D5 | **We fork Wine and publish our changes.** Wine is LGPL-2.1; our changes to its Windows-side DLLs are published as Wine practice expects. | Aaron |

WX-D6 to WX-D12, which settle details of the design, are in §7.

The goal: the Windows programs Aaron runs under Proton on Linux (tools
and games) run on Harland, in Prism windows, with waits and graphics at
native speed.

## 2. Why ntk and not Wine on lx

Wine is two halves since Wine 7–8:

- **The Windows half**: `kernel32`, `user32`, `gdi32`, `advapi32`, the
  PE side of `ntdll` and `win32u`, and the rest. Millions of lines, built
  as real PE DLLs, never calling the host OS.
- **The host half**: `ntdll.so`, `win32u.so`, the Unix sides of
  `winevulkan` and the audio and display drivers, and `wineserver`, the
  process that holds the kernel objects Windows shares between processes
  (handles, waits, message queues, the registry). The two halves meet at
  one gate, `__wine_syscall_dispatcher` / `__wine_unix_call`.

Wine spent 30 years imitating a Windows kernel on Unix: wineserver round
trips for every wait, then esync, fsync and finally `/dev/ntsync` in
Linux 6.14; signals for structured exceptions; Syscall User Dispatch to
catch programs that make `syscall` themselves; a preloader to hold low
addresses. On Harland we own the kernel under the program, so the host
half becomes **a real kernel with the Windows object model**:

- a Windows wait is one guest ring 3 → ring 0 transition, with no
  server process;
- a program that executes `syscall` with a Windows number lands in ntk,
  exactly as on Windows;
- exceptions are dispatched by ntk the way Windows does it, with no
  signal translation;
- WoW64 is a 32-bit code segment in ntk's GDT.

We keep everything above the gate. We replace everything below it.

## 3. Shape

```
 Harland session (a job, USERS.md)
 ├── native processes: rzsh, Prism apps, ...
 ├── lx island (a job)
 └── wx island (a job)
     └── wx host process (native, small)
         └── VM: guest physical memory = the host process's own memory
             ├── guest ring 0: ntk (freestanding Ritz)
             │     Nt* syscalls, objects and handles, waits, APCs, sections,
             │     threads, SEH dispatch, the registry,
             │     NtUser*/NtGdi* (win32k), the unix-call handlers
             └── guest ring 3: Wine's PE DLLs (our fork) + app.exe
```

- **The wx host process** creates the VM, loads ntk, maps the PE DLLs and
  the first program, and runs the vCPUs. It holds the island's
  capabilities. It is lx's host program with a different guest; the two
  share the VM plumbing in a library rather than by copy.
- **ntk reaches the host by hypercall**, which is a native syscall of the
  owning process (`POSIX_PERSONALITY.md` §3). Files, netd, the tty, time,
  random, Prism and the GPU all go through the native ABI and are bounded
  by the island's capabilities. ntk emulates no devices.
- **One island per session** (WX-D6), as lx does: processes of
  one login share handles by name, the registry hive and window stations.

## 4. ntk

ntk is freestanding Ritz and follows `.claude/rules/ritz-freestanding.md`.
It reuses what lx and Harland already have where it isn't Linux-shaped:
page tables, the scheduler's structures, copy-on-write, the hypercall
ring, futex-style wait queues.

| Area | How |
|---|---|
| Syscall entry | Windows x64 convention: number in `eax`, args in `r10, rdx, r8, r9` + stack. One pinned table (WX-D7). Our fork's `ntdll.dll` and `win32u.dll` thunks execute a real `syscall` instead of Wine's dispatcher. |
| Objects | One object manager: typed handles, reference counts, a named namespace (`\BaseNamedObjects`, `\Device`, `\??`), security descriptors reduced to what Harland's capabilities can express (USERS.md). |
| Waits | `NtWaitForSingleObject` / `NtWaitForMultipleObjects` (any/all), events, mutants, semaphores, timers, alertable waits and APCs: native in ntk. |
| Memory | `NtAllocateVirtualMemory`, `NtProtectVirtualMemory`, sections (image and data), views, `KUSER_SHARED_DATA` at `0x7ffe0000`. Image sections are filled by hypercall reads into ntk's page cache. |
| Processes, threads | `NtCreateUserProcess`, `NtCreateThreadEx`, TEB/PEB, the GS base per thread, threads across vCPUs. |
| Exceptions | ntk builds the `CONTEXT` and `EXCEPTION_RECORD` and hands them to `KiUserExceptionDispatcher` in ntdll, as Windows does. |
| Files | `NtCreateFile` / `NtReadFile` / `NtQueryDirectoryFile` over host handles. Drive letters map to session mounts; `C:` is the island's prefix dataset. Case-insensitive lookup lives in ntk. |
| Registry | Hives are files on one Goliath dataset per island, snapshotted with it (WX-D8). |
| win32k | `NtUser*` / `NtGdi*`: window stations, windows, message queues, input, the DC and GDI objects. Each top-level window is a Prism toplevel (`prismd` connection, damage, focus). |
| Unix calls | `__wine_unix_call` from PE DLLs that keep a host side (`winevulkan`, audio, the display driver) becomes an ntk call with the same function table, implemented in Ritz. |

**Out of scope:** kernel-mode drivers, anti-cheat (EAC and BattlEye
support Proton by their vendors' choice; a third platform won't get it),
DRM that inspects the kernel, Windows services that need the SCM's full
model before a program needs it, and full Windows compatibility. The bar
is the program list in each track's milestone.

## 5. The two tracks

### 5.1 Apps

Console programs first, then a GDI window, then real applications:
`cmd.exe` and a MinGW "hello", 7-Zip, Notepad++, an installer (NSIS or
Inno Setup). `winetest`, Wine's conformance suite with thousands of
tests, is the oracle: its `ntdll`, `kernel32` and `user32` results under
ntk must match its results under Wine on Linux, test by test, with every
difference explained (stage N8).

### 5.2 Games

Direct3D 9/10/11 becomes Vulkan through DXVK and Direct3D 12 through
VKD3D-Proton, both built as PE DLLs. They call `winevulkan.dll`. Under
ntk, `winevulkan`'s host side is a Ritz Vulkan driver that encodes Venus
commands with Prism's encoder (`prism/src/gpu/venus_cs.ritz`) and submits
them with `GpuSubmit` / `GpuMap`, the GPU syscalls #6327 added. No Mesa
and no Linux userland.

DXVK needs Vulkan 1.3 and a long list of extensions. Whatever the host's
Venus exposes is the ceiling; G1 measures it. Audio goes through
`audio`'s mixer by a unix-call handler (`winealsa`'s place). Input goes
through Prism's DisplayPort events, with XInput mapped later.

G6's games, in order (WX-D12): Factorio and **ARK: Survival Evolved** (Unreal
Engine 4, Direct3D 11) through Steam, then StarCraft II through the Battle.net
launcher. The launchers run under wx too, and both embed Chromium. ARK's
BattlEye guards only official servers, so single-player and unofficial servers
are in scope.

## 6. Stages

| Stage | What | Label | Needs |
|---|---|---|---|
| W0 | The wx host program: share the VM plumbing with lx as a library, boot a stub ntk that prints through a hypercall | heavy | |
| W1 | Wine fork: build Wine's PE side with MinGW on the build host, with `ntdll.dll` / `win32u.dll` thunks that execute a real `syscall`; pin the Wine version and the Windows syscall table (WX-D7); publishing waits (WX-D11) | code | |
| N1 | ntk loads a PE: sections, TEB/PEB, GS base, `KUSER_SHARED_DATA`, `NtWriteFile` to the console, `NtTerminateProcess`. A MinGW "hello" prints on the Harland console. | heavy | W0, W1 |
| N2 | Objects and waits: the object manager, handles, the namespace, events, mutants, semaphores, timers, any/all waits, APCs | heavy | N1 |
| N3 | Memory and files: virtual memory, sections and views, `NtCreateFile` and friends over host handles, drive letters, case-insensitive lookup | heavy | N1 |
| N4 | Processes and threads: `NtCreateUserProcess`, threads across vCPUs, SEH dispatch. `cmd.exe` runs `dir` and a batch file in the Prism terminal. | heavy | N2, N3 |
| N5 | The registry on a dataset; `advapi32` reads and writes it | heavy | N2 |
| N6 | win32k on Prism, part 1: window stations, windows as Prism toplevels, message queues, keyboard and pointer input | heavy | N4 |
| N7 | win32k, part 2: DCs, GDI objects, text through the WX-D10 renderer. Notepad and a GDI test program draw correctly. | heavy | N6 |
| N8 | Conformance: `winetest` for `ntdll`, `kernel32`, `user32`, `gdi32` under ntk matches Wine on Linux, differences explained | code | N7, N5 |
| N9 | Apps milestone: 7-Zip, Notepad++ and an NSIS installer install and run | heavy | N8 |
| G1 | Spike: what Vulkan version and extensions does Harland's Venus path expose today? Gap list against DXVK's and VKD3D-Proton's requirements. | code | |
| G2 | `winevulkan` host side in Ritz over `venus_cs` and `GpuSubmit` / `GpuMap`; `vkcube.exe` (a Windows build) draws in a Prism window | heavy | N6, G1 |
| G3 | DXVK: a Direct3D 11 sample, then a D3D9 one, draw through Vulkan | heavy | G2 |
| G4 | VKD3D-Proton: a Direct3D 12 sample draws | heavy | G3 |
| G5 | Audio and game input: an audio unix-call handler over `audio`'s mixer; XInput over Prism events | heavy | N6 |
| G6 | Games milestone: Factorio, ARK: Survival Evolved and StarCraft II are playable, each started from its launcher (WX-D12) | heavy | G3, G5 |
| N10 | WoW64: 32-bit programs, a 32-bit code segment, the thunks | heavy | N9 |

W0, W1 and G1 can start now. The games track joins the apps track at N6:
it needs windows before it can draw into them.

## 7. Design questions, decided

Aaron decided WX-D6, D7, D11 and D12 on 2026-12-22, and WX-D8, D9 and D10 on
2026-12-23, when he also confirmed ARK: Survival Evolved for WX-D12.

| # | Question | Decided |
|---|---|---|
| WX-D6 | One wx island per session, or one per launch? | Per session, as lx (PX-D5). A sandboxed island per launch stays possible. |
| WX-D7 | Which Windows syscall table and which Wine version? | Windows 10 22H2's numbers, so programs that make `syscall` themselves work; our `ntdll.dll` thunks use the same table, not Wine's own numbering. The current Wine stable release, rebased once a year. |
| WX-D8 | Where does the registry live? | One Goliath dataset per island, hives as files, snapshotted with the island. |
| WX-D9 | Where do Windows programs come from? | Their own installers, run inside wx onto the island's `C:` dataset. Steam and Battle.net install G6's games this way. No package manager until N9. |
| WX-D10 | What draws text, now that ntk replaces `win32u`'s host half and its FreeType? | A Ritz text renderer shared with Iris, not a FreeType port. N7 draws text through it. |
| WX-D11 | Where does the Wine fork live, and when is it published? | In `projects/rosetta`, as our changes on a pinned upstream commit. Published only if wx is ever distributed, which is when the LGPL's obligations start. |
| WX-D12 | Which games are G6's target? | Factorio and ARK: Survival Evolved through Steam, StarCraft II through Battle.net (§5.2). Aaron's own accounts supply the files; nothing is redistributed. |
