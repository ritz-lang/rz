# Wine's DLLs for ntk

ntk runs Wine's Windows-side DLLs. This directory builds them from our Wine
fork, [`projects/rosetta`](../../rosetta/README.md), and holds the syscall
numbers ntk answers to.

```bash
./rz build wx
projects/wx/wine/build.sh projects/wx/build/debug/wx-syscalls
```

The result is `projects/wx/build/wine/x86_64-windows/`: every PE file of Wine
and a `MANIFEST` with the fork commit, the compiler and each file's sha256. It takes
about two minutes with 24 jobs. The same MinGW gives the same bytes in any
directory. It needs `x86_64-w64-mingw32-gcc`, `gcc`, `make`, `flex`, `bison`,
`perl` and `python3`; `RZ_WINE_URL` fetches the pinned commit from another
repository, such as a local clone.

`toolchain.sh` is the one list of what to install for wx: MinGW for x86-64 and
i686, `flex`, `bison`, and `meson` and `glslang` for DXVK and VKD3D-Proton. CI's
setup action and the rz hosts both use it:

```bash
sudo apt-get install -y --no-install-recommends $(projects/wx/wine/toolchain.sh packages)
projects/wx/wine/toolchain.sh check
```

| File | What |
|---|---|
| `syscalls.tsv` | the syscall table, the one source of every number |
| `build.sh` | makes the fork with rosetta's `prepare.sh`, builds its PE files, then `check_thunks.py` on them |
| `toolchain.sh` | the packages wx builds with, and a check that they work |
| `check_thunks.py` | disassembles `ntdll.dll` and `win32u.dll`: each thunk is Windows' own, with the table's number |

## The syscall table

`syscalls.tsv` has every call of Windows 10 22H2 at Windows' number, from
[j00ru/windows-syscalls](https://github.com/j00ru/windows-syscalls) at
`8a6806ac9148633e8afbbdb42e6002930b002741`, and the calls only Wine has at
0x0800 (`ntdll`) and 0x1800 (`win32u`) onwards, past any Windows number. The
third column says which of Wine's DLLs call it: `native`, `wow64` (the 32-bit
DLL alone, served by `wow64.dll` and never seen by the kernel) or `-`.

`wx-syscalls` writes it into Wine's two headers and into `../lib/`, as the
enums `NtCall` and `Win32kCall` that ntk matches on, each with a `name()` for
its log.

22H2 and 21H2 share a table. 2004 to 21H1 do not: 21H2 added
`NtCopyFileChunk` at 0xa3 and `NtQueueApcThreadEx2`, and the calls after them
moved.

## What the thunks need from the kernel

- Bit 0 of `0x7ffe0308` (`KUSER_SHARED_DATA.SystemCall`) clear. With it set a
  thunk makes the call with `int $0x2e`, as on Windows.
- `__wine_unix_call_dispatcher`, a function pointer `ntdll.dll` exports, set
  before any code in it runs. Calls to a DLL's Unix side go through it and not
  through a syscall.

## Changing the table

For another Windows version, run `import` on an unpatched checkout of rosetta's
`WINE_COMMIT` with that CSV column's name.

```bash
wx-syscalls import windows-syscalls/x64/csv "Windows 10 (22H2)" WINE_DIR projects/wx/wine/syscalls.tsv
wx-syscalls ritz projects/wx/wine/syscalls.tsv projects/wx/lib
```

The table's numbers are part of the fork, so its commit changes too: see
rosetta's README, "Changing the pin".
