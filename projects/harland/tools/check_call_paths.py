#!/usr/bin/env python3
"""Fail if a kernel calls, from where it runs, what that place cannot hold.

Each rule names entry functions and a function none of them may reach:

- irq_handler runs on the CPU's IRQ and tick stacks (IST2, IST3: 4 KiB
  each, arch/x86_64/percpu.ritz). A process's exit closes its files and
  may commit them to the pool, many times deeper than that: run there it
  overflows the IRQ stack into its guard page and the CPU double-faults.
  An IRQ that ends the process it interrupted (a Ctrl-C) marks it
  PROC_REAP; the interrupt's return to user exits it on the process's own
  kernel stack (syscall_entry.s reap_if_marked).
- exception_handler runs with interrupts off (every exception vector is
  an interrupt gate), and #SS on an IST stack. A process's
  fault becomes its exit only through exit_on_own_stack (syscall_entry.s),
  which leaves that stack for the top of the process's own kernel stack and
  turns interrupts on, as reap_if_marked does: the exit's file commits copy
  and map whole files, and must not do it with interrupts off.
- cpu_event_handler takes an NMI or a #MC, which say nothing of the process
  they interrupted: it may not end it, on its own stack either. One that did
  would also leave the NMI stub without its IRETQ (isr_stubs.s isr_stub_2):
  the CPU's next NMI would be taken for nested in it and lost.
- Stat, Lstat, Readlink, FirstLink and an Open's look for a file it can open
  there (open_file_here) run on the caller's CPU, an AP too
  (syscall/callsite.ritz), during a read of the runtime tree, where nothing
  allocates: a kalloc may wait for the BSP, which may be waiting for that
  read (docs/SMP_USER.md section 2, "two drains"). So their path stays on the stack:
  user_path_in, which puts it on the heap, is for the calls the BSP serves.

Those calls' walks are each a read of the tree: READERS call kfs_read_enter
and kfs_read_leave themselves. A walk outside the two finds blocks the BSP
has already freed, which no answer shows until one is used again.

This reads the linked binary's direct calls and jumps, so a path that grows
fails whichever compiler built the kernel. Calls through a pointer are not
followed.

    check_call_paths.py BINARY    exit 0 clean, 1 a path or an open walk found, 2 error
"""

import re
import subprocess
import sys
from collections import deque
from typing import Dict, List, NamedTuple, Set, Tuple


class Rule(NamedTuple):
    entries: Tuple[str, ...]    # by name before the compiler's module suffix
    banned: str
    what: str                   # the FAIL line's words for a path found
    through: Tuple[str, ...] = ()   # where the search stops: these make it safe


RULES = (
    Rule(("irq_handler",), "sys_exit_impl", "an IRQ handler runs a process's exit"),
    Rule(("sys_stat_handler", "sys_lstat_handler", "sys_readlink_handler", "sys_first_link_handler",
          "open_file_here"),
         "user_path_in", "a call an AP makes during a read of the runtime tree puts its path on the heap"),
    Rule(("exception_handler",), "sys_exit_impl", "a fault exits on the handler's stack with interrupts off",
         through=("exit_on_own_stack",)),
    Rule(("cpu_event_handler",), "exit_on_own_stack", "an NMI or #MC ends the process it interrupted"),
    Rule(("cpu_event_handler",), "sys_exit_impl", "an NMI or #MC runs a process's exit"),
)

# What walks the runtime tree on an AP, and the calls that keep what it finds.
READERS = ("stat_path", "sys_readlink_handler", "sys_first_link_handler", "open_file_here",
           "image_program", "open_served_off_bsp")
BRACKET = ("kfs_read_enter", "kfs_read_leave")

_FN = re.compile(r"^[0-9a-f]+ <(.+)>:$")
_CALL = re.compile(r"\b(?:call|jmp)\w*\s+[0-9a-f]+ <([^>+]+)>")


class NoEntry(Exception):
    """The binary has no function a rule starts from: nothing was checked."""


def call_graph(disassembly: str) -> Dict[str, Set[str]]:
    """{function: the functions it calls or jumps to directly}."""
    graph: Dict[str, Set[str]] = {}
    fn = None
    for line in disassembly.splitlines():
        m = _FN.match(line)
        if m:
            fn = m.group(1)
            graph.setdefault(fn, set())
            continue
        if fn is None:
            continue
        c = _CALL.search(line)
        if c and c.group(1) != fn:
            graph[fn].add(c.group(1))
    return graph


def named(symbol: str, name: str) -> bool:
    """Whether `symbol` is `name`, with or without its module suffix."""
    return symbol == name or symbol.startswith(name + "__")


def symbols(graph: Dict[str, Set[str]], name: str) -> List[str]:
    """The binary's functions called `name`. NoEntry when it has none."""
    found = sorted(s for s in graph if named(s, name))
    if not found:
        raise NoEntry(name)
    return found


def open_walks(graph: Dict[str, Set[str]]) -> List[Tuple[str, str]]:
    """Each (reader, call of BRACKET it does not make)."""
    return [(fn, call) for reader in READERS for fn in symbols(graph, reader)
            for call in BRACKET if not any(named(c, call) for c in graph[fn])]


def banned_paths(graph: Dict[str, Set[str]], rule: Rule) -> List[List[str]]:
    """The shortest call path from the rule's entries to each banned
    function they reach, not past the rule's `through`. NoEntry when an
    entry is not in the binary."""
    starts: List[str] = []
    for entry in rule.entries:
        starts.extend(symbols(graph, entry))
    came_from: Dict[str, str] = {s: "" for s in starts}
    queue = deque(starts)
    paths: List[List[str]] = []
    while queue:
        fn = queue.popleft()
        if named(fn, rule.banned):
            path = [fn]
            while came_from[path[-1]]:
                path.append(came_from[path[-1]])
            paths.append(path[::-1])
            continue
        if any(named(fn, safe) for safe in rule.through):
            continue
        for callee in sorted(graph.get(fn, ())):
            if callee not in came_from:
                came_from[callee] = fn
                queue.append(callee)
    return paths


def main(argv: List[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    try:
        dis = subprocess.run(["objdump", "-d", "--no-show-raw-insn", argv[1]],
                             capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"check_call_paths: objdump failed on {argv[1]}: {e}", file=sys.stderr)
        return 2
    graph = call_graph(dis)
    try:
        fails = [f"{rule.what}: {' -> '.join(path)}" for rule in RULES for path in banned_paths(graph, rule)]
        fails += [f"{fn} walks the runtime tree without {call}" for fn, call in open_walks(graph)]
    except NoEntry as e:
        print(f"check_call_paths: {argv[1]} has no {e}", file=sys.stderr)
        return 2
    for fail in fails:
        print(f"FAIL: {fail}")
    if fails:
        return 1
    print(f"check_call_paths: {argv[1]}: no entry reaches what its rule bans")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
