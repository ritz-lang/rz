"""Where a raw syscall or an `asm` block may stand outside ritzlib, the kernel and the compiler.

Everything else reaches the machine through ritzlib: `ritzlib.sys` and its
wrappers for a syscall, `ritzlib.cpu` for the TSC, CPUID, XCR0, `pause` and the
optimisation barriers. Each entry here gives the reason that does not apply.

Two checks read these lists, and each fails on an entry that no longer
offends, so they only shrink:

    tools/test_raw_syscall.py     SYSCALL_PROBES: syscallN calls and SYS_* names
    tools/check_duplicates.py     both: its raw-syscall kind (syscallN and asm)
"""

from __future__ import annotations

# Files that invoke a raw syscall number on purpose, by repo-relative path.
SYSCALL_PROBES = {
    "projects/harland/tier1/src/cap_child.ritz":
        "checks the integer the kernel returns for each refused call; a wrapper would test the wrapper",
    "projects/harland/tier1/src/cap_display_child.ritz":
        "checks the integer the kernel returns for a refused FB_MAP",
    "projects/harland/tier1/src/cap_fs_child.ritz":
        "checks the integer the kernel returns for a refused CAP_REVOKE",
    "projects/harland/tier1/src/cap_input_child.ritz":
        "checks the integer the kernel returns for each refused input call",
    "projects/harland/tier1/src/cap_ipc_child.ritz":
        "checks the integer the kernel returns for each refused IPC call",
    "projects/harland/tier1/src/drv_refuse_test.ritz":
        "checks the integer the kernel returns for each refused driver call",
    "projects/harland/tier1/src/file_start_test.ritz":
        "checks the integer the kernel returns for each FileStart, refused or under way",
    "projects/harland/tier1/src/minimal_syscall.ritz":
        "the smallest ring-3 program: one exit syscall in asm, no ritzlib at all",
    "projects/harland/tier1/src/ns_view_child.ritz":
        "checks the integer the kernel returns for each FirstLink, refused or answered",
    "projects/harland/tier1/src/readdir64_child.ritz":
        "checks the integer the kernel returns for MKDIR at the raw ABI",
    "projects/harland/tier1/src/ring_guard_test.ritz":
        "maps the storage ring itself, for ritzlib never stores to the pages this checks are read-only",
    "projects/harland/tier1/src/spawn_caps_child.ritz":
        "checks the integer the kernel returns for a refused FB_MAP after spawn",
    "projects/harland/tier1/src/tool_io.ritz":
        "the tier-1 tools' MKDIR, checked at the raw ABI",
    "projects/ritz/ritz0/test/test_level11.ritz":
        "calls the syscall intrinsic at that compiler level",
    "projects/ritz/ritz0/test/test_level14.ritz":
        "calls the syscall intrinsic at that compiler level",
    "projects/ritz/ritz0/test/test_level6.ritz":
        "calls the syscall intrinsic at that compiler level",
}

# Paths (a trailing `/` takes the directory) whose `asm` is the point.
ASM_ALLOWED = {
    "projects/cryptosec/test/support/ct_trace.ritz":
        "a single-step tracer for constant-time tests: the int3 that starts it, and rt_sigreturn's trampoline",
    "projects/harland/boot/":
        "the UEFI loader: ring 0 before the kernel, control registers and the jump into it",
    "projects/harland/boot_abi/src/portio.ritz":
        "the ring-0 port I/O and interrupt window the loader and the kernels share, one asm function each",
    "projects/harland/inventory/":
        "HWINV.EFI, a UEFI application at ring 0: its fatal hook stops the CPU with cli; hlt",
    "projects/harland/tier1/src/fault_child.ritz":
        "a ring-3 read of address 0 the compiler can neither fold nor drop: the fault is the test",
    "projects/harland/tier1/src/live_exit_child.ritz":
        "a ring-3 read of address 0 the compiler can neither fold nor drop: the fault is the test",
    "projects/harland/tier1/src/trunc_kill_child.ritz":
        "a ring-3 read of address 0 the compiler can neither fold nor drop: the fault is the test",
    "projects/harland/tier1/src/span_args.ritz":
        "reads the entry frame pointer to check the kernel's process-entry ABI",
    "projects/lx/lib/vdso.ritz":
        "the vDSO lxk maps into every program: position-independent code that runs outside lxk's image",
    "projects/lx/src/lxk.ritz":
        "lxk, a guest kernel: long-mode entry, its syscall entry point and vmmcall",
    "projects/wx/ntk/":
        "ntk, a guest kernel: long-mode entry, hlt and vmmcall",
    "projects/rllvm/corpus-src/":
        "rllvm's codegen corpus: each asm block is a case of the inline-asm lowering under test",
}


def allowed(path: str) -> bool:
    """True when `path` may hold a raw syscall or an asm block."""
    return path in SYSCALL_PROBES or any(
        path == entry or (entry.endswith("/") and path.startswith(entry)) for entry in ASM_ALLOWED)
