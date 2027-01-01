"""The kernel calls nothing its call site cannot hold (projects/harland/tools/check_call_paths.py).

Five rules, each read from the linked kernel's direct calls, so a path that
grows fails the build whichever compiler made it:

- No IRQ handler runs a process's exit. The handlers run on 4 KiB IST stacks
  (arch/x86_64/percpu.ritz), and an exit that closes and commits files runs
  far deeper: there it overflows into the guard page and the CPU
  double-faults. An IRQ that ends a process marks it PROC_REAP, and the
  return to user exits it on its own kernel stack (syscall_entry.s
  reap_if_marked).
- Stat, Lstat, Readlink, FirstLink and an Open's look for a shipped file, which
  run on the caller's AP during a read of the runtime tree, keep their path on the
  stack: nothing allocates there (docs/SMP_USER.md section 2), and
  user_path_in puts the path on the heap.
- Each of those walks is between kfs_read_enter and kfs_read_leave, or the BSP
  may free what it is reading.
- A process's fault becomes its exit only through exit_on_own_stack: the
  exception handler runs with interrupts off, on an IST stack for some
  vectors, and an exit commits whole files. The trampoline moves to the top
  of the process's own kernel stack and turns interrupts on first.
- An NMI or a #MC never ends the process it interrupted, exit_on_own_stack
  included: its handler returns through the stub's IRETQ, or halts.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
TOOLS = REPO / "projects/harland/tools"
CHECK = TOOLS / "check_call_paths.py"
BUILD_OS = REPO / "projects/indium/tools/build_os.sh"

sys.path.insert(0, str(TOOLS))
import check_call_paths  # noqa: E402
from case_table import assert_rows  # noqa: E402

# The path calls an AP runs, each keeping its path on the stack.
STAT_ON_STACK = """
ffffffff80007000 <sys_stat_handler>:
ffffffff80007000:\tcall   ffffffff80007080 <stat_path__b80e7c22>
ffffffff80007080 <stat_path__b80e7c22>:
ffffffff80007080:\tcall   ffffffff80007900 <kfs_read_enter>
ffffffff80007085:\tcall   ffffffff80007100 <stat_body__b80e7c22>
ffffffff8000708a:\tcall   ffffffff80007910 <kfs_read_leave>
ffffffff80007100 <stat_body__b80e7c22>:
ffffffff80007100:\tcall   ffffffff80007200 <user_path_following>
ffffffff80007200 <user_path_following>:
ffffffff80007200:\tret
ffffffff80007300 <sys_lstat_handler>:
ffffffff80007300:\tcall   ffffffff80007080 <stat_path__b80e7c22>
ffffffff80007400 <sys_readlink_handler>:
ffffffff80007400:\tcall   ffffffff80007900 <kfs_read_enter>
ffffffff80007405:\tcall   ffffffff80007910 <kfs_read_leave>
ffffffff80007480 <sys_first_link_handler>:
ffffffff80007480:\tcall   ffffffff80007900 <kfs_read_enter>
ffffffff80007485:\tcall   ffffffff80007490 <user_path_exact>
ffffffff8000748a:\tcall   ffffffff80007910 <kfs_read_leave>
ffffffff80007490 <user_path_exact>:
ffffffff80007490:\tret
ffffffff80007700 <image_file_of__b108f1bd>:
ffffffff80007700:\tcall   ffffffff80007800 <user_path_checked>
ffffffff80007800 <user_path_checked>:
ffffffff80007800:\tret
ffffffff80007500 <sys_mkdir_handler>:
ffffffff80007500:\tcall   ffffffff80007600 <user_path_in>
ffffffff80007600 <user_path_in>:
ffffffff80007600:\tret
ffffffff80007900 <kfs_read_enter>:
ffffffff80007900:\tret
ffffffff80007910 <kfs_read_leave>:
ffffffff80007910:\tret
ffffffff80007a00 <open_image_here__b108f1bd>:
ffffffff80007a00:\tcall   ffffffff80007900 <kfs_read_enter>
ffffffff80007a05:\tcall   ffffffff80007910 <kfs_read_leave>
ffffffff80007b00 <image_program__b108f1bd>:
ffffffff80007b00:\tcall   ffffffff80007900 <kfs_read_enter>
ffffffff80007b05:\tcall   ffffffff80007910 <kfs_read_leave>
ffffffff80007c00 <open_served_off_bsp__b108f1bd>:
ffffffff80007c00:\tcall   ffffffff80007900 <kfs_read_enter>
ffffffff80007c05:\tcall   ffffffff80007910 <kfs_read_leave>
""" + """
ffffffff80008000 <exception_handler>:
ffffffff80008000:\tcall   ffffffff80008100 <process_kill_current>
ffffffff80008100 <process_kill_current>:
ffffffff80008100:\tjmp    ffffffff80008200 <exit_on_own_stack>
ffffffff80008200 <exit_on_own_stack>:
ffffffff80008200:\tcall   ffffffff80008300 <process_fault_exit>
ffffffff80008300 <process_fault_exit>:
ffffffff80008300:\tcall   ffffffff80004000 <sys_exit_impl__b108f1bd>
ffffffff80009000 <cpu_event_handler>:
ffffffff80009000:\tcall   ffffffff80009100 <nmi_note>
ffffffff80009100 <nmi_note>:
ffffffff80009100:\tret
"""

# `objdump -d --no-show-raw-insn` of a kernel whose COM1 Ctrl-C exits the
# process from the handler, and one whose handler only marks it.
EXITS_IN_IRQ = """
ffffffff80001000 <irq_handler>:
ffffffff80001000:\tpush   %rbp
ffffffff80001001:\tcall   ffffffff80002000 <tty_console_irq_kill>
ffffffff80001006:\tret

ffffffff80002000 <tty_console_irq_kill>:
ffffffff80002000:\tjmp    ffffffff80003000 <process_kill_current>

ffffffff80003000 <process_kill_current>:
ffffffff80003000:\tcall   ffffffff80004000 <sys_exit_impl__b108f1bd>
ffffffff80003005:\tret

ffffffff80004000 <sys_exit_impl__b108f1bd>:
ffffffff80004000:\tcall   *%rax
ffffffff80004002:\tret
""" + STAT_ON_STACK

MARKS_IN_IRQ = """
ffffffff80001000 <irq_handler>:
ffffffff80001000:\tcall   ffffffff80002000 <tty_console_irq_kill>
ffffffff80001005:\tret

ffffffff80002000 <tty_console_irq_kill>:
ffffffff80002000:\tcall   ffffffff80005000 <proc_mark_exit_as>
ffffffff80002005:\tret

ffffffff80005000 <proc_mark_exit_as>:
ffffffff80005000:\tret

ffffffff80006000 <syscall_handler>:
ffffffff80006000:\tcall   ffffffff80004000 <sys_exit_impl__b108f1bd>

ffffffff80004000 <sys_exit_impl__b108f1bd>:
ffffffff80004000:\tret
""" + STAT_ON_STACK

# The same, with stat's body taking its path from the heap.
STAT_ON_HEAP = MARKS_IN_IRQ.replace("call   ffffffff80007200 <user_path_following>",
                                    "call   ffffffff80007600 <user_path_in>")

# The same, with an Open's look for a shipped file doing so.
OPEN_ON_HEAP = MARKS_IN_IRQ.replace("call   ffffffff80007800 <user_path_checked>",
                                    "call   ffffffff80007600 <user_path_in>")

# The same, with FirstLink doing so.
FIRST_LINK_ON_HEAP = MARKS_IN_IRQ.replace("call   ffffffff80007490 <user_path_exact>",
                                          "call   ffffffff80007600 <user_path_in>")

# The same, with its walk outside any read of the tree.
FIRST_LINK_OPEN = MARKS_IN_IRQ.replace("ffffffff80007480:\tcall   ffffffff80007900 <kfs_read_enter>\n", "")

# The same, with the fault handler's kill calling the exit on its own stack.
EXITS_IN_FAULT = MARKS_IN_IRQ.replace("jmp    ffffffff80008200 <exit_on_own_stack>",
                                      "call   ffffffff80004000 <sys_exit_impl__b108f1bd>")

# The same, with the NMI's handler killing the process it interrupted.
KILLS_IN_NMI = MARKS_IN_IRQ.replace("call   ffffffff80009100 <nmi_note>",
                                    "call   ffffffff80008100 <process_kill_current>")
# The same, with it running the exit itself.
EXITS_IN_NMI = MARKS_IN_IRQ.replace("call   ffffffff80009100 <nmi_note>",
                                    "call   ffffffff80004000 <sys_exit_impl__b108f1bd>")

IRQ, AP_PATH, FAULT, EVENT_KILL, EVENT_EXIT = check_call_paths.RULES


def paths(dis: str, rule: check_call_paths.Rule) -> list:
    return check_call_paths.banned_paths(check_call_paths.call_graph(dis), rule)


# The IRQ rule stops nowhere: an IRQ may interrupt the kernel, and
# abandoning its frame for the top of the stack would drop what it
# interrupted, so exit_on_own_stack is no way out for it.
KILLS_IN_IRQ = MARKS_IN_IRQ.replace("call   ffffffff80005000 <proc_mark_exit_as>",
                                    "call   ffffffff80008100 <process_kill_current>")

# (row, disassembly, rule, the paths it reports).
PATHS = (
    ("an IRQ that exits", EXITS_IN_IRQ, IRQ,
     [["irq_handler", "tty_console_irq_kill", "process_kill_current", "sys_exit_impl__b108f1bd"]]),
    # The exit is reached from syscall_handler, never from irq_handler.
    ("an IRQ that only marks", MARKS_IN_IRQ, IRQ, []),
    ("an IRQ through the trampoline", KILLS_IN_IRQ, IRQ,
     [["irq_handler", "tty_console_irq_kill", "process_kill_current", "exit_on_own_stack",
       "process_fault_exit", "sys_exit_impl__b108f1bd"]]),
    # The shortest path, found once: lstat shares stat's body.
    ("an AP path on the heap", STAT_ON_HEAP, AP_PATH,
     [["sys_stat_handler", "stat_path__b80e7c22", "stat_body__b80e7c22", "user_path_in"]]),
    ("an AP open's path on the heap", OPEN_ON_HEAP, AP_PATH,
     [["image_file_of__b108f1bd", "user_path_in"]]),
    ("an AP first_link's path on the heap", FIRST_LINK_ON_HEAP, AP_PATH,
     [["sys_first_link_handler", "user_path_in"]]),
    # mkdir is forwarded to the BSP, so its user_path_in is no finding.
    ("an AP path on the stack", MARKS_IN_IRQ, AP_PATH, []),
    ("a fault exit on the handler's stack", EXITS_IN_FAULT, FAULT,
     [["exception_handler", "process_kill_current", "sys_exit_impl__b108f1bd"]]),
    # exit_on_own_stack leaves the handler's stack and turns interrupts on:
    # the search stops there, though the exit is reached beyond it.
    ("a fault exit through the trampoline", MARKS_IN_IRQ, FAULT, []),
    ("an NMI that kills", KILLS_IN_NMI, EVENT_KILL,
     [["cpu_event_handler", "process_kill_current", "exit_on_own_stack"]]),
    ("an NMI that exits", EXITS_IN_NMI, EVENT_EXIT, [["cpu_event_handler", "sys_exit_impl__b108f1bd"]]),
    ("an NMI that only counts", MARKS_IN_IRQ, EVENT_KILL, []),
)


@pytest.mark.unit
def test_each_rule_reports_the_shortest_path_to_what_it_bans():
    def check(dis, rule, want):
        assert paths(dis, rule) == want

    assert_rows(check, [(name, (dis, rule, want)) for name, dis, rule, want in PATHS])


@pytest.mark.unit
def test_a_kernel_missing_an_entry_is_an_error_not_a_pass():
    """A renamed handler would otherwise pass every kernel unchecked."""
    with pytest.raises(check_call_paths.NoEntry):
        paths("ffffffff80006000 <syscall_handler>:\n", IRQ)
    with pytest.raises(check_call_paths.NoEntry):
        paths(MARKS_IN_IRQ.replace("sys_readlink_handler", "sys_readlink2"), AP_PATH)
    with pytest.raises(check_call_paths.NoEntry):
        paths(MARKS_IN_IRQ.replace("<exception_handler>", "<exception_handler2>"), FAULT)
    with pytest.raises(check_call_paths.NoEntry):
        paths(MARKS_IN_IRQ.replace("<cpu_event_handler>", "<cpu_event_handler2>"), EVENT_KILL)


@pytest.mark.unit
def test_a_walk_of_the_tree_outside_a_read_is_found():
    def walks(dis):
        return check_call_paths.open_walks(check_call_paths.call_graph(dis))

    assert walks(MARKS_IN_IRQ) == []
    assert walks(FIRST_LINK_OPEN) == [("sys_first_link_handler", "kfs_read_enter")]
    with pytest.raises(check_call_paths.NoEntry):
        walks(MARKS_IN_IRQ.replace("<image_program__", "<image_program2__"))


@pytest.mark.unit
def test_build_os_checks_the_staged_kernel():
    assert 'check_call_paths.py" "$OUT_DIR/harland.elf"' in BUILD_OS.read_text()


# (row, disassembly, exit status, a line the script must print).
RUNS = (
    ("an IRQ exit", EXITS_IN_IRQ, 1, "FAIL: an IRQ handler runs a process's exit: irq_handler -> tty_console_irq_kill"),
    ("stat on the heap", STAT_ON_HEAP, 1, "FAIL: a call an AP makes during a read of the runtime tree puts its path on the heap: sys_stat_handler -> "),
    ("a fault exit", EXITS_IN_FAULT, 1,
     "FAIL: a fault exits on the handler's stack with interrupts off: exception_handler -> process_kill_current"),
    ("an NMI kill", KILLS_IN_NMI, 1, "FAIL: an NMI or #MC ends the process it interrupted: cpu_event_handler -> "),
    ("a walk outside a read", FIRST_LINK_OPEN, 1,
     "FAIL: sys_first_link_handler walks the runtime tree without kfs_read_enter"),
    ("clean", MARKS_IN_IRQ, 0, "no entry reaches what its rule bans"),
)


@pytest.mark.integration
def test_check_call_paths_exit_status(tmp_path):
    """The script disassembles its argument; a fake objdump prints the row's."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    objdump = bin_dir / "objdump"
    objdump.write_text(f"#!/bin/sh\ncat {tmp_path / 'dis.txt'}\n")
    objdump.chmod(0o755)
    kernel = tmp_path / "harland.elf"
    kernel.write_bytes(b"")

    def check(dis, status, want):
        (tmp_path / "dis.txt").write_text(dis)
        r = subprocess.run([sys.executable, "-I", str(CHECK), str(kernel)], capture_output=True, text=True,
                           timeout=60, env={"PATH": f"{bin_dir}:/usr/bin:/bin"})
        assert r.returncode == status, r.stdout + r.stderr
        assert want in r.stdout, r.stdout

    assert_rows(check, [(name, (dis, status, want)) for name, dis, status, want in RUNS])
