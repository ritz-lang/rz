#!/usr/bin/env python3
"""Dump a hung Harland guest's interrupt and scheduler state.

A boot test calls this when its guest stalls, while QEMU is still up, so a
rare hang names its cause from one occurrence. It reads the kernel's globals
out of guest memory through the QEMU monitor (HMP ``x``) at the addresses the
kernel ELF's symbol table gives, and prints two readings ``--gap`` seconds
apart:

* interrupts: each CPU's IRQ count (``irq_cpu_counts``), every vector that
  has fired (``irq_vector_counts``) with its change between the readings,
  and each CPU's ``info lapic``. A count that climbs on a CPU spinning with
  IF=0 is an interrupt storm.
* scheduling, read twice ``--gap`` seconds apart so a stuck state shows
  apart from one caught mid-change: every live process slot (pid, state,
  block, home, on, ``proc_slot_used``, name), and per CPU
  ``proc_cur_by_cpu``, ``mbox_draining``, ``pc_kick_pending``,
  ``sched_move_slot``, ``proc_next_by_cpu``, ``proc_rank_to_beat``,
  ``proc_repick`` and ``pc_idle``. A runnable slot that nothing runs is a
  lost wake; a running one with ``used 0`` is invisible to every pick.
  ``proc_next_pid`` dates the reading: the next pid the kernel will give.
  For each slot blocked on a page (and any pager_client), its
  ``page_waits`` row: the turn moving between readings is a slow storer,
  a fixed turn names where the wait stopped (Asked, Delivered, Answered).
* stacks: for each CPU in kernel mode, its RIP and up to STACK_FRAMES
  return addresses from the RBP chain, symbolised: the loop a busy CPU is in.

The image has no type information, so PROC_LAYOUT pins where the fields of
proc/table.ritz's ProcObject are; test/test_proc_layout.ritz fails when the struct moves.

Usage: stall_dump.py KERNEL_ELF MONITOR_SOCKET [--cpus N] [--gap SECONDS]
Exit 0 after a dump, 1 when the monitor or the symbols could not be read.
"""

from __future__ import annotations

import argparse
import itertools
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Protocol

# proc/table.ritz's ProcObject, a Proc and its ExecContext, which a slot's
# word in proc_objects points at: byte offsets of the fields read here, and
# its size. Checked by test/test_proc_layout.ritz.
PROC_LAYOUT = {
    "pid": 0,
    "name": 72,
    "name_len": 104,
    "word": 752,
    "home": 780,
    "on": 784,
    "block": 796,
    "size": 856,
}
PROC_NAME_MAX = 32

# proc/table.ritz's PROC_* states and BLOCK_* reasons.
STATES = {0: "free", 1: "running", 2: "blocked", 3: "zombie"}
BLOCKS = {0: "none", 1: "child", 2: "tty", 3: "irq", 4: "wait", 5: "pipe", 6: "pty", 7: "job",
          8: "vcpu", 9: "pool", 10: "page", 11: "trace"}

# The kernel globals read, by their unmangled name.
SYMBOLS = (
    "proc_objects",
    "proc_cur_by_cpu",
    "irq_cpu_counts",
    "irq_vector_counts",
    "mbox_draining",
    "mbox_head",
    "mbox_tail",
    "pc_kick_pending",
    "sched_move_slot",
    "proc_slot_used",
    "proc_next_by_cpu",
    "proc_rank_to_beat",
    "proc_repick",
    "pc_idle",
    "proc_pids",
    "page_waits",
)

# mm/pagewait.ritz's PageWait: byte offsets and the stride between rows,
# and its Status states (the low byte of `status`; the turn is above it).
PAGE_WAIT_LAYOUT = {"object": 0, "page": 8, "store": 16, "pager": 24, "errno": 32,
                    "status": 40, "stride": 48}
WAIT_STATES = {0: "Idle", 1: "Asked", 2: "Delivered", 3: "Answered", 4: "Refused"}
BLOCK_PAGE = 10
# Always shown, blocked or not: pager_test's storer.
WATCHED_NAMES = ("pager_client",)

# Return addresses followed up a kernel RBP chain.
STACK_FRAMES = 8
# Seconds between a report's two readings.
STALL_GAP_S = 2.0
# `info registers` fields a stack walk starts from.
REG_FIELD = re.compile(r"\b(RIP|RBP|RSP)=([0-9a-f]{16})")
CS_FIELD = re.compile(r"^CS =([0-9a-f]{4})", re.M)
KERNEL_HALF = 0xFFFF800000000000

PROMPT = b"(qemu) "
MANGLE = re.compile(r"__[0-9a-f]{8}$")
# The `info lapic` lines that say what interrupts a CPU takes: its timer, and
# what is in service, requested and its priority.
LAPIC_KEEP = re.compile(r"^(LVTT|Timer|ISR|IRR|APR)\b")
X_LINE = re.compile(r"^([0-9a-f]+):((?:\s+0x[0-9a-f]+)+)\s*$")


@dataclass(frozen=True)
class Symbol:
    addr: int
    size: int


def parse_symbols(nm_text: str) -> dict[str, Symbol]:
    """The SYMBOLS in `nm -S` output, keyed by name without the Ritz hash."""
    found: dict[str, Symbol] = {}
    for line in nm_text.splitlines():
        parts = line.split()
        if len(parts) != 4:
            continue
        addr, size, _kind, name = parts
        base = MANGLE.sub("", name)
        if base in SYMBOLS:
            found[base] = Symbol(int(addr, 16), int(size, 16))
    return found


def parse_x(text: str) -> bytes:
    """The bytes an HMP `x /Nxg` answer shows, in address order."""
    out = bytearray()
    for line in text.replace("\r", "").splitlines():
        m = X_LINE.match(line.strip())
        if m:
            for word in m.group(2).split():
                out += int(word, 16).to_bytes(8, "little")
    return bytes(out)


def ints(buf: bytes, width: int, count: int, signed: bool = False) -> list[int]:
    return [
        int.from_bytes(buf[i * width:(i + 1) * width], "little", signed=signed)
        for i in range(min(count, len(buf) // width))
    ]


@dataclass(frozen=True)
class Slot:
    index: int
    pid: int
    state: int
    generation: int
    block: int
    home: int
    on: int
    name: str
    used: int | None = None     # proc_slot_used[index], when it was read


def decode_proc(index: int, p: bytes, used: int | None = None) -> Slot | None:
    """Slot `index`, from the ProcObject bytes `p` its word points at and its
    `used` word (proc_slot_used) when given; None when its state is free."""
    lay = PROC_LAYOUT
    word = int.from_bytes(p[lay["word"]:lay["word"] + 8], "little")
    state = word & 0xFFFFFFFF
    if state == 0:
        return None
    name_len = min(p[lay["name_len"]], PROC_NAME_MAX)
    return Slot(
        index=index,
        pid=int.from_bytes(p[lay["pid"]:lay["pid"] + 8], "little"),
        state=state,
        generation=word >> 32,
        block=p[lay["block"]],
        home=int.from_bytes(p[lay["home"]:lay["home"] + 4], "little", signed=True),
        on=int.from_bytes(p[lay["on"]:lay["on"] + 4], "little"),
        name=p[lay["name"]:lay["name"] + name_len].decode(errors="replace"),
        used=used,
    )


def read_slots(mon: HmpRunner, syms: dict[str, Symbol]) -> list[Slot]:
    """Every slot whose state is not free. A slot no process ever took has no
    object."""
    objects = read_symbol(mon, syms["proc_objects"])
    used = ints(read_symbol(mon, syms["proc_slot_used"]), 4, syms["proc_slot_used"].size // 4)
    slots = []
    for i, addr in enumerate(ints(objects, 8, len(objects) // 8)):
        if addr == 0:
            continue
        p = read_symbol(mon, Symbol(addr, PROC_LAYOUT["size"]))
        if len(p) < PROC_LAYOUT["size"]:
            continue
        slot = decode_proc(i, p, used[i] if i < len(used) else None)
        if slot is not None:
            slots.append(slot)
    return slots


def format_slots(slots: list[Slot]) -> list[str]:
    lines = []
    for s in slots:
        block = BLOCKS.get(s.block, str(s.block)) if s.state == 2 else "-"
        used = "" if s.used is None else f"used {s.used} "
        lines.append(
            f"slot {s.index:3} pid {s.pid:4} {STATES.get(s.state, str(s.state)):8} "
            f"block {block:5} home {s.home:2} on {s.on:2} {used}gen {s.generation} {s.name}"
        )
    return lines


@dataclass(frozen=True)
class PerCpu:
    """Each CPU's scheduler words, indexed by CPU. proc_cur_by_cpu,
    sched_move_slot and proc_next_by_cpu hold slot + 1."""
    cur: list[int]
    draining: list[int]
    kick: list[int]
    move: list[int]
    next: list[int]
    rank: list[int]
    repick: list[int]
    idle: list[int]
    queued: list[int]       # mailbox messages posted and not yet taken (mbox_queued)


def mbox_queued(head: list[int], tail: list[int]) -> list[int]:
    """Each CPU's mailbox messages posted (sync/mbox.ritz mbox_tail) and not
    taken (mbox_head). A process moved to a CPU is `on` it from before the
    post, so a FORWARD the BSP never took reads `on 0` as a forwarded call
    it is running does; this tells them apart."""
    return [t - h for h, t in zip(head, tail)]


def format_per_cpu(cpus: int, st: PerCpu) -> list[str]:
    """One line per CPU, slots shown as slots, not slot + 1."""
    lines = []
    for c in range(cpus):
        lines.append(
            f"cpu {c}: cur slot {st.cur[c] - 1:3} draining {st.draining[c]} "
            f"kick_pending {st.kick[c]} mbox queued {st.queued[c]} move slot {st.move[c] - 1:3} "
            f"next slot {st.next[c] - 1:3} rank_to_beat {st.rank[c]} repick {st.repick[c]} "
            f"idle {st.idle[c]}"
        )
    return lines


def format_irqs(cpus: int, first: tuple[list[int], list[int]],
                second: tuple[list[int], list[int]], gap: float) -> list[str]:
    """IRQ counts per CPU and per fired vector, with the change over `gap` s."""
    (cpu_a, vec_a), (cpu_b, vec_b) = first, second
    lines = [
        f"cpu {c}: irqs {cpu_b[c]} (+{cpu_b[c] - cpu_a[c]} in {gap:g}s)" for c in range(cpus)
    ]
    for v, count in enumerate(vec_b):
        if count:
            lines.append(f"vector {v:3}: {count} (+{count - vec_a[v]})")
    return lines


class Monitor:
    """An HMP session on a QEMU monitor socket."""

    def __init__(self, path: str, timeout: float = 10.0):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(timeout)
        self.sock.connect(path)
        self._until_prompt()

    def _until_prompt(self) -> str:
        out = b""
        while not out.endswith(PROMPT):
            chunk = self.sock.recv(65536)
            if not chunk:
                break
            out += chunk
        return out.decode(errors="replace")

    def run(self, cmd: str) -> str:
        self.sock.sendall((cmd + "\n").encode())
        return self._until_prompt()


class HmpRunner(Protocol):
    """What a dump needs of a monitor: an HMP command's answer. Monitor is
    one; a boot test's QMP session (QmpHmp) is another."""

    def run(self, cmd: str) -> str: ...


def read_symbol(mon: HmpRunner, sym: Symbol, size: int | None = None) -> bytes:
    """`size` bytes (the symbol's own size by default) at `sym` in guest memory."""
    n = size if size is not None else sym.size
    words = max(1, (n + 7) // 8)
    return parse_x(mon.run(f"x /{words}xg {sym.addr:#x}"))[:n]


def nm_text(elf: str) -> str:
    nm = shutil.which("nm") or shutil.which("llvm-nm")
    if nm is None:
        raise RuntimeError("no nm or llvm-nm on PATH")
    return subprocess.run([nm, "-S", elf], check=True, capture_output=True, text=True).stdout


def irq_reading(mon: HmpRunner, syms: dict[str, Symbol], cpus: int) -> tuple[list[int], list[int]]:
    return (ints(read_symbol(mon, syms["irq_cpu_counts"]), 8, cpus),
            ints(read_symbol(mon, syms["irq_vector_counts"]), 8, 256))


def lapic_state(answer: str) -> list[str]:
    """The timer and interrupt-state lines of an HMP `info lapic` answer."""
    return [
        " ".join(line.split())
        for line in answer.replace("\r", "").splitlines()
        if LAPIC_KEEP.match(line)
    ]


def lapic_lines(mon: HmpRunner, cpus: int) -> list[str]:
    lines = []
    for c in range(cpus):
        mon.run(f"cpu {c}")
        lines.append(f"cpu {c}:")
        lines += ["  " + line for line in lapic_state(mon.run("info lapic"))]
    mon.run("cpu 0")
    return lines


def kernel_state(elf: str, mon: HmpRunner, cpus: int, gap: float) -> list[str]:
    """The dump's lines: interrupts and each CPU's LAPIC read twice, `gap`
    seconds apart, then every live process slot and each CPU's scheduler
    state. One line naming them when the ELF lacks a symbol the dump reads."""
    nm = nm_text(elf)
    syms = parse_symbols(nm)
    missing = [s for s in SYMBOLS if s not in syms]
    if missing:
        return [f"stall dump: no symbol for {', '.join(missing)} in {elf}"]
    first = irq_reading(mon, syms, cpus)
    lapic_first = lapic_lines(mon, cpus)
    time.sleep(gap)
    second = irq_reading(mon, syms, cpus)
    lapic_second = lapic_lines(mon, cpus)
    out = ["interrupts (H1):"]
    out += ["  " + line for line in format_irqs(cpus, first, second, gap)]
    out += ["  info lapic, first reading:"] + ["    " + line for line in lapic_first]
    out += [f"  info lapic, {gap:g}s later:"] + ["    " + line for line in lapic_second]
    out.append("stacks, kernel mode:")
    out += ["  " + line for line in stack_lines(mon, text_symbols(nm), cpus)]
    out.append("scheduling (H3), first reading:")
    out += ["  " + line for line in scheduling_lines(mon, syms, cpus)]
    time.sleep(gap)
    out.append(f"scheduling (H3), {gap:g}s later:")
    out += ["  " + line for line in scheduling_lines(mon, syms, cpus)]
    return out


def scheduling_lines(mon: HmpRunner, syms: dict[str, Symbol], cpus: int) -> list[str]:
    """The first pid no CPU has taken, every live slot, then each CPU's
    scheduler words, as read now."""
    next_batch = ints(read_symbol(mon, syms["proc_pids"], 8), 8, 1)
    head = [f"proc_pids next_batch {next_batch[0] if next_batch else '?'}"]
    slots = read_slots(mon, syms)
    lines = format_slots(slots)
    lines += format_page_waits(slots, read_symbol(mon, syms["page_waits"]))
    st = PerCpu(
        cur=ints(read_symbol(mon, syms["proc_cur_by_cpu"]), 4, cpus, signed=True),
        draining=ints(read_symbol(mon, syms["mbox_draining"]), 1, cpus),
        kick=ints(read_symbol(mon, syms["pc_kick_pending"]), 4, cpus),
        move=ints(read_symbol(mon, syms["sched_move_slot"]), 4, cpus, signed=True),
        next=ints(read_symbol(mon, syms["proc_next_by_cpu"]), 4, cpus, signed=True),
        rank=ints(read_symbol(mon, syms["proc_rank_to_beat"]), 4, cpus),
        repick=ints(read_symbol(mon, syms["proc_repick"]), 4, cpus),
        idle=ints(read_symbol(mon, syms["pc_idle"]), 4, cpus),
        queued=mbox_queued(ints(read_symbol(mon, syms["mbox_head"]), 8, cpus),
                           ints(read_symbol(mon, syms["mbox_tail"]), 8, cpus)),
    )
    return head + lines + format_per_cpu(cpus, st)


def format_page_waits(slots: list[Slot], rows: bytes) -> list[str]:
    """The page_waits row of each slot blocked on a page, and of any
    WATCHED_NAMES slot."""
    lay = PAGE_WAIT_LAYOUT
    lines = []
    for s in slots:
        on_page = s.state == 2 and s.block == BLOCK_PAGE
        if not on_page and s.name not in WATCHED_NAMES:
            continue
        r = rows[s.index * lay["stride"]:(s.index + 1) * lay["stride"]]
        if len(r) < lay["stride"]:
            lines.append(f"page_wait slot {s.index:3} {s.name}: not read")
            continue
        word = lambda f: int.from_bytes(r[lay[f]:lay[f] + 8], "little")
        status = word("status")
        errno = int.from_bytes(r[lay["errno"]:lay["errno"] + 8], "little", signed=True)
        lines.append(
            f"page_wait slot {s.index:3} {s.name}: object {word('object'):#x} page {word('page')} "
            f"store {r[lay['store']]} pager {word('pager'):#x} errno {errno} "
            f"turn {status >> 8} state {WAIT_STATES.get(status & 0xFF, str(status & 0xFF))}"
        )
    return lines


def text_symbols(nm: str) -> list[tuple[int, str]]:
    """Every code symbol in `nm -S` output, by address, its Ritz hash cut."""
    found = []
    for line in nm.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[-2] in ("T", "t", "W", "w"):
            found.append((int(parts[0], 16), MANGLE.sub("", parts[-1])))
    return sorted(found)


def symbolise(table: list[tuple[int, str]], addr: int) -> str:
    """`name+0xoff` for addr, or its hex when no symbol is at or below it."""
    lo, hi = 0, len(table)
    while lo < hi:
        mid = (lo + hi) // 2
        if table[mid][0] <= addr:
            lo = mid + 1
        else:
            hi = mid
    if lo == 0:
        return f"{addr:#x}"
    base, name = table[lo - 1]
    return f"{name}+{addr - base:#x}"


def stack_lines(mon: HmpRunner, table: list[tuple[int, str]], cpus: int) -> list[str]:
    """Each CPU in kernel mode: RIP, then the return addresses up its RBP
    chain, symbolised. A CPU in user mode gets one line saying so."""
    lines = []
    for c in range(cpus):
        mon.run(f"cpu {c}")
        regs = mon.run("info registers")
        fields = dict(REG_FIELD.findall(regs))
        cs = CS_FIELD.search(regs)
        if "RIP" not in fields or cs is None:
            lines.append(f"cpu {c}: no registers")
            continue
        rip, rbp = int(fields["RIP"], 16), int(fields.get("RBP", "0"), 16)
        if int(cs.group(1), 16) & 3:
            lines.append(f"cpu {c}: user mode, RIP {rip:#x}")
            continue
        frames = [symbolise(table, rip)]
        for _ in range(STACK_FRAMES):
            if rbp < KERNEL_HALF or rbp % 8:
                break
            words = ints(parse_x(mon.run(f"x /2xg {rbp:#x}")), 8, 2)
            if len(words) < 2 or words[1] == 0:
                break
            frames.append(symbolise(table, words[1]))
            if words[0] <= rbp:
                break
            rbp = words[0]
        lines.append(f"cpu {c}: " + " < ".join(frames))
    mon.run("cpu 0")
    return lines


def smp_cpus(qemu: list[str]) -> int:
    """The CPUs QEMU's `-smp` gives (the spec's leading number), 1 without one."""
    for flag, spec in itertools.pairwise(qemu):
        if flag == "-smp":
            m = re.match(r"(?:cpus=)?(\d+)", spec)
            if m:
                return int(m.group(1))
    return 1


def vcpu_lines(registers: str) -> list[str]:
    """Each vCPU's `RIP=` line from HMP `info registers -a`, after its
    `CPU#n`: where each one is, and whether it is halted (HLT=1)."""
    out: list[str] = []
    cpu = ""
    for line in registers.replace("\r", "").splitlines():
        if line.startswith("CPU#"):
            cpu = line.strip()
        elif "RIP=" in line:
            out.append(f"{cpu} {line.strip()}")
    return out


class QmpSession(Protocol):
    """A QMP session that passes HMP commands on (fbcon_screen.Qmp)."""

    def hmp(self, command: str, cpu: int = 0) -> str: ...


class QmpHmp:
    """The dump's monitor over a QMP session: its HMP commands go through
    human-monitor-command. That forgets `cpu N` at once, so the CPU is kept
    here and given with each command."""

    def __init__(self, qmp: QmpSession):
        self.qmp = qmp
        self.cpu = 0

    def run(self, cmd: str) -> str:
        if cmd.startswith("cpu "):
            self.cpu = int(cmd.removeprefix("cpu "))
            return ""
        return self.qmp.hmp(cmd, self.cpu)


def stall_report(qmp: QmpSession, kernel_elf: str | None, cpus: int,
                 gap: float = STALL_GAP_S) -> list[str]:
    """Where a stopped guest's vCPUs are and, given the kernel's ELF, the
    dump's reading of its interrupts and scheduler, from a boot test's own
    QMP session."""
    lines = vcpu_lines(qmp.hmp("info registers -a"))
    if kernel_elf is not None:
        try:
            lines += kernel_state(kernel_elf, QmpHmp(qmp), cpus, gap)
        except (OSError, RuntimeError, subprocess.CalledProcessError) as e:
            lines.append(f"stall dump: {e}")
    return lines


def dump(elf: str, sock: str, cpus: int, gap: float) -> int:
    lines = kernel_state(elf, Monitor(sock), cpus, gap)
    print("\n".join(lines))
    return 1 if lines[0].startswith("stall dump:") else 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("elf")
    ap.add_argument("socket")
    ap.add_argument("--cpus", type=int, default=4)
    ap.add_argument("--gap", type=float, default=3.0)
    args = ap.parse_args(argv)
    try:
        return dump(args.elf, args.socket, args.cpus, args.gap)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as e:
        print(f"stall dump: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
