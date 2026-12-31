#!/usr/bin/env python3
"""Fail if vector code is reachable from a handler that resumes ring-0 code.

The kernel keeps no vector state of its own: irq_common and isr_common
(kernel/isr_stubs.s) save a process's XMM/YMM only when the interrupted CS
is ring 1 or 3. An interrupt or exception that lands in ring-0 code and
returns to it must therefore run no instruction that writes a vector
register, or the interrupted code loses the values it had there. Kernel
vector code runs inside a VectorSection, with interrupts off; what this
guards against is compiler-generated SSE that a handler can reach.

It walks the linked kernel's call graph from ROOTS, through direct calls and
through the indirect calls HOOKS lists, and does not follow the calls in
SAVED (they run only when a process was interrupted, after the save) or
NO_RESUME (the interrupted ring-0 code never runs again). A function on the
way that touches %xmm, %ymm, %zmm or the vector state fails the check, with
its call path. So does a reachable indirect call HOOKS does not list, a
listed name the image no longer has, and a SAVED or NO_RESUME entry the
image passes without: a stale list would pass anything, and an entry nothing
needs would let vector code under it through unseen.
indium/tools/build_os.sh runs it on every harland.elf it stages.

    check_ring0_simd.py KERNEL.elf    exit 0 clean, 1 found, 2 error
"""

import re
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Set, Tuple

# What irq_common, isr_common and PARANOID_BODY call once the frame is pushed.
ROOTS: Tuple[str, ...] = ("irq_handler", "exception_handler", "cpu_event_handler")

# Called only when the interrupted code was a process, so after
# simd_save_current: each with the guard at its call site.
SAVED: Mapping[str, str] = {
    "sched_user_safe_point": "exceptions.ritz, the mailbox kick: `if cs & 3 != 0`",
    "shm_detach_expired": "proc/sched.ritz sched_tick_global: `if from_user`",
    "frames_taken_back": "exception_handler's OutOfMemory arm: `if from_process(cs)`",
    "file_page_fault": "exception_handler: `from_process(cs) and file_page_fault(frame)`",
    "rdb_trap": "exception_handler: `cs & 3 != 0 and rdb_trap(..)`",
    "simd_trap_catch": "tests the frame's CS itself; armed only by the simd-trap self-test",
}

# After these the interrupted ring-0 code never runs again.
NO_RESUME: Mapping[str, str] = {
    "process_kill_current": "the process dies, a fault on its syscall's IRETQ included",
    "panic_screen_log_tail": "the panic path, which halts",
    "klog_crash_export": "runs after the halt banner",
}

# The functions a handler reaches that call through a pointer, and what the
# kernel ever stores there.
_KLOG_HOOKS = ("fbcon_write", "time_ns")  # klog_console_start, klog_clock
_PERSIST_CLOCKS = ("time_ns", "kfs_clock")  # kfs.ritz persist_new
HOOKS: Mapping[str, Tuple[str, ...]] = {
    "klog_soon": _KLOG_HOOKS,
    "klog_write_locked": _KLOG_HOOKS,
    "klog_bytes_locked": _KLOG_HOOKS,
    "klog_drain_by": _KLOG_HOOKS,
    "CpuTimer_arm_deadline": ("lapic_timer_current",),
    "Persist_scrub_due": _PERSIST_CLOCKS,
    "Persist_window_passed": _PERSIST_CLOCKS,
    "Persist_work_due": _PERSIST_CLOCKS,
    "home_keys_wipe_all": ("homes_wipe_keys",),  # fs/homes.ritz
    "pmm_reclaimed": ("reclaim_frames",),  # syscall/runtime/process.ritz
}

_FN = re.compile(r"^[0-9a-f]+ <(.+)>:$")
_INSN = re.compile(r"^\s*[0-9a-f]+:\t(.+)$")
# A call, or any jump, conditional ones included, to another function's
# start: `jne <fn>` is a tail call as surely as `jmp <fn>`. A jump inside a
# function reads `<fn+0x..>`, which the `[^>+]` excludes.
_DIRECT = re.compile(r"\b(?:call\w*|j\w+)\s+[0-9a-f]+ <([^>+]+)>")
# A call through a register or memory, or a tail call through a register.
# `jmp *table(,%reg,8)` is a switch's jump table inside one function.
_INDIRECT = re.compile(r"\bcall\s+\*|\bjmp\s+\*%")
_VECTOR = re.compile(r"%[xyz]mm\d|\b(?:fxrstor|xrstor|ldmxcsr)")
# A Ritz symbol's module hash: `Persist_work_due__708fc8cab1eacbe7`.
_HASH = re.compile(r"__[0-9a-f]{8,}$")


class StaleList(Exception):
    """A name the lists give that the image does not have, or no longer
    matches what they say about it."""


@dataclass
class Function:
    calls: Set[str] = field(default_factory=set)
    indirect: Optional[str] = None  # its first indirect call
    vector: Optional[str] = None  # its first vector instruction


def base_name(symbol: str) -> str:
    """`symbol` without the module hash Ritz appends."""
    return _HASH.sub("", symbol)


def disassemble(path: str) -> str:
    """`objdump -d` of `path`. Raises OSError or CalledProcessError."""
    return subprocess.run(
        ["objdump", "-d", "--no-show-raw-insn", path],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def parse(disassembly: str) -> Dict[str, Function]:
    """Each function of `objdump -d` output, by symbol."""
    graph: Dict[str, Function] = {}
    name: Optional[str] = None
    for line in disassembly.splitlines():
        m = _FN.match(line)
        if m:
            name = m.group(1)
            graph[name] = Function()
            continue
        m = _INSN.match(line)
        if name is None or not m:
            continue
        text = " ".join(m.group(1).split())
        fn = graph[name]
        d = _DIRECT.search(text)
        if d and d.group(1) != name:
            fn.calls.add(d.group(1))
        if fn.indirect is None and _INDIRECT.search(text):
            fn.indirect = text
        if fn.vector is None and _VECTOR.search(text):
            fn.vector = text
    return graph


def _symbols(graph: Mapping[str, Function], base: str) -> List[str]:
    found = [s for s in graph if base_name(s) == base]
    if not found:
        raise StaleList(f"{base} is not in the image")
    return found


def problems(
    graph: Mapping[str, Function],
    roots: Iterable[str],
    saved: Iterable[str],
    no_resume: Iterable[str],
    hooks: Mapping[str, Tuple[str, ...]],
) -> List[str]:
    """Each vector use and each unlisted indirect call a root reaches, as
    one line naming its call path. Raises StaleList for a listed name the
    image lacks, a hook caller with no indirect call, or, on an image that
    passes, a SAVED or NO_RESUME entry that guards nothing."""
    saved = list(saved)
    entries = {base: _symbols(graph, base) for base in saved + list(no_resume)}
    targets: Dict[str, List[str]] = {}
    for caller, callees in hooks.items():
        for symbol in _symbols(graph, caller):
            if graph[symbol].indirect is None:
                raise StaleList(
                    f"{caller} is listed in HOOKS but calls through no pointer"
                )
            targets[symbol] = [t for c in callees for t in _symbols(graph, c)]

    roots = list(roots)
    stops = {s for symbols in entries.values() for s in symbols}
    found = _walk(graph, roots, stops, targets)
    if found:
        return found
    # A stop is needed only if the walk finds something once it is gone.
    for base, symbols in entries.items():
        if not _walk(graph, roots, stops.difference(symbols), targets):
            listed = "SAVED" if base in saved else "NO_RESUME"
            raise StaleList(
                f"{base} in {listed} guards nothing: no vector code or unlisted "
                "indirect call is reached through it; delete it"
            )
    return found


def _walk(
    graph: Mapping[str, Function],
    roots: Iterable[str],
    stops: Set[str],
    targets: Mapping[str, List[str]],
) -> List[str]:
    """What problems() reports, for the walk from `roots` that does not
    enter `stops` and follows each hook caller to its `targets`."""
    parent: Dict[str, Optional[str]] = {}
    todo: List[str] = []
    for base in roots:
        for symbol in _symbols(graph, base):
            parent[symbol] = None
            todo.append(symbol)
    found: List[str] = []
    while todo:
        name = todo.pop()
        fn = graph[name]
        if fn.vector is not None:
            found.append(f"{_path(parent, name)}: {fn.vector}")
        if fn.indirect is not None and name not in targets:
            found.append(
                f"{_path(parent, name)}: an indirect call HOOKS does not list: "
                f"{fn.indirect}"
            )
        for callee in sorted(fn.calls | set(targets.get(name, []))):
            if callee in stops or callee in parent or callee not in graph:
                continue
            parent[callee] = name
            todo.append(callee)
    return sorted(found)


def _path(parent: Mapping[str, Optional[str]], name: str) -> str:
    chain = []
    at: Optional[str] = name
    while at is not None:
        chain.append(base_name(at))
        at = parent[at]
    return " -> ".join(reversed(chain))


def check(path: str) -> int:
    try:
        graph = parse(disassemble(path))
        found = problems(graph, ROOTS, SAVED, NO_RESUME, HOOKS)
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"check_ring0_simd: objdump failed on {path}: {e}", file=sys.stderr)
        return 2
    except StaleList as e:
        print(
            f"check_ring0_simd: {path}: the lists in {__file__} are stale: {e}",
            file=sys.stderr,
        )
        return 2
    if not found:
        print(f"check_ring0_simd: {path}: no vector code under a ring-0 handler")
        return 0
    print(
        f"FAIL: {path}: {len(found)} vector use(s) or unlisted indirect call(s) under an "
        "interrupt or exception handler that resumes ring-0 code, which saves no vector state"
    )
    for line in found[:20]:
        print(f"  {line}")
    if len(found) > 20:
        print(f"  ... and {len(found) - 20} more")
    return 1


def main(argv: List[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    return check(argv[1])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
