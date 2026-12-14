"""projects/harland/tools/stall_dump.py: what a hung boot prints.

A rare TCG hang (AGAST #6296) did not recur in ~200 boots, so the boot
watcher reads the kernel's interrupt and scheduler state while the guest is
still up. These tests pin the decoding against synthetic `nm` and HMP output,
that the Proc offsets the tool reads are the ones test/test_proc_layout.ritz
checks against the real struct, and that the tier1 watcher runs it on a stall.

Run with:
    python3 -m pytest projects/ritz/tools/test_harland_stall_dump.py -q
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from case_table import assert_rows  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
HARLAND = REPO / "projects" / "harland"
TOOL = HARLAND / "tools" / "stall_dump.py"

pytestmark = pytest.mark.unit


def _load():
    spec = importlib.util.spec_from_file_location("stall_dump", TOOL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["stall_dump"] = mod     # dataclasses look their module up
    spec.loader.exec_module(mod)
    return mod


sd = _load()


def _slot(pid: int, state: int, gen: int, block: int, home: int, on: int, name: bytes) -> bytes:
    lay = sd.PROC_LAYOUT
    p = bytearray(lay["stride"])
    p[lay["pid"]:lay["pid"] + 8] = pid.to_bytes(8, "little")
    p[lay["word"]:lay["word"] + 8] = ((gen << 32) | state).to_bytes(8, "little")
    p[lay["block"]] = block
    p[lay["home"]:lay["home"] + 4] = home.to_bytes(4, "little", signed=True)
    p[lay["on"]:lay["on"] + 4] = on.to_bytes(4, "little")
    p[lay["name"]:lay["name"] + len(name)] = name
    p[lay["name_len"]] = len(name)
    return bytes(p)


def _symbols_are_found_under_their_mangled_names():
    """Symbols are found under their mangled names."""
    nm = (
        "ffffffff8066b710 0000000000015800 B procs__52b33cea\n"
        "ffffffff80542418 0000000000000200 B irq_cpu_counts__a5d006f2\n"
        "ffffffff80100000 0000000000000010 T procs_helper__11111111\n"
        "                 U undefined_thing\n"
    )
    syms = sd.parse_symbols(nm)
    assert syms == {
        "procs": sd.Symbol(0xFFFFFFFF8066B710, 0x15800),
        "irq_cpu_counts": sd.Symbol(0xFFFFFFFF80542418, 0x200),
    }


def _hmp_x_output_becomes_little_endian_bytes():
    """HMP `x` output becomes little endian bytes."""
    text = (
        "x /3xg 0xffffffff80542418\r\n"
        "ffffffff80542418: 0x0000000000000102 0x0000000000000003\r\n"
        "ffffffff80542428: 0xffffffffffffffff\r\n"
        "(qemu) "
    )
    buf = sd.parse_x(text)
    assert sd.ints(buf, 8, 3) == [0x102, 3, 2**64 - 1]
    assert sd.ints(buf, 4, 2) == [0x102, 0]
    assert sd.ints(buf[16:], 4, 1, signed=True) == [-1]


def _live_slots_decode_and_free_ones_are_skipped():
    """Live slots decode and free ones are skipped."""
    buf = (
        _slot(1, 2, 5, 3, 0, 0, b"init")
        + _slot(0, 0, 9, 0, 0, 0, b"")
        + _slot(7, 1, 1, 0, 3, 0, b"netd")
    )
    slots = sd.decode_procs(buf)
    assert slots == [
        sd.Slot(index=0, pid=1, state=2, generation=5, block=3, home=0, on=0, name="init"),
        sd.Slot(index=2, pid=7, state=1, generation=1, block=0, home=3, on=0, name="netd"),
    ]
    lines = sd.format_slots(slots)
    assert "pid    1 blocked  block irq" in lines[0]
    assert "pid    7 running  block -     home  3 on  0" in lines[1]


def _per_cpu_lines_show_slots_not_slot_plus_one():
    """Per cpu lines show slots not slot plus one."""
    lines = sd.format_per_cpu(2, [1, 0], [0, 1], [1, 0], [0, 4])
    assert lines == [
        "cpu 0: cur slot   0 draining 0 kick_pending 1 move slot  -1",
        "cpu 1: cur slot  -1 draining 1 kick_pending 0 move slot   3",
    ]


def _irq_lines_show_the_climb_between_readings():
    """Irq lines show the climb between readings."""
    vec_a = [0] * 256
    vec_b = [0] * 256
    vec_a[32], vec_b[32] = 10, 10
    vec_a[0x41], vec_b[0x41] = 100, 90100
    lines = sd.format_irqs(2, ([5, 100], vec_a), ([5, 90100], vec_b), 3.0)
    assert lines == [
        "cpu 0: irqs 5 (+0 in 3s)",
        "cpu 1: irqs 90100 (+90000 in 3s)",
        "vector  32: 10 (+0)",
        "vector  65: 90100 (+90000)",
    ]


def _info_lapic_keeps_the_timer_and_interrupt_state():
    """Info lapic keeps the timer and interrupt state."""
    answer = (
        "info lapic\r\n"
        "dumping local APIC state for CPU 3\r\n"
        "\r\n"
        "LVT0\t 0x00010000 active-hi edge  masked     Fixed  (vec 0)\r\n"
        "LVTT\t 0x00020020 active-hi edge     periodic     Fixed  (vec 32)\r\n"
        "Timer\t DCR=0x3 (divide by 16) initial_count = 626356 current_count = 624895\r\n"
        "ISR\t 32\r\n"
        "IRR\t (none)\r\n"
        "APR 0x00 TPR 0x00 DFR 0x0f LDR 0x00 PPR 0x20\r\n"
        "(qemu) "
    )
    assert sd.lapic_state(answer) == [
        "LVTT 0x00020020 active-hi edge periodic Fixed (vec 32)",
        "Timer DCR=0x3 (divide by 16) initial_count = 626356 current_count = 624895",
        "ISR 32",
        "IRR (none)",
        "APR 0x00 TPR 0x00 DFR 0x0f LDR 0x00 PPR 0x20",
    ]


def _proc_layout_is_the_one_the_ritz_layout_test_checks():
    """Proc layout is the one the ritz layout test checks."""
    text = (HARLAND / "test" / "test_proc_layout.ritz").read_text()
    pinned = {
        m.group(2): int(m.group(1))
        for m in re.finditer(r'== (\d+), "([a-z_]+)"', text)
    }
    stride = int(re.search(r'== (\d+), "the stride between slots"', text).group(1))
    expected = {k: v for k, v in sd.PROC_LAYOUT.items() if k != "stride"}
    assert {k: pinned[k] for k in expected} == expected
    assert stride == sd.PROC_LAYOUT["stride"]


def _the_tier1_watcher_dumps_kernel_state_on_a_stall():
    """The tier1 watcher dumps kernel state on a stall."""
    script = (HARLAND / "tools" / "test_tier1_boot.sh").read_text()
    m = re.search(r'if \[ "\$stalled" = 1 \]; then\n(.*?)\n        fi', script, re.S)
    assert m, "the no-verdict branch checks for a stall"
    assert 'tools/stall_dump.py" --cpus "$SMP_NCPUS"' in m.group(1)
    assert '"$KERNEL_ELF" "$SOCK_DIR/$name-mon.sock"' in m.group(1)


class _FakeHmp:
    """A monitor whose guest memory is `memory` (address to bytes) and
    whose every other answer is `info lapic`'s timer line."""

    def __init__(self, memory: dict[int, bytes]):
        self.memory = memory

    def run(self, cmd: str) -> str:
        m = re.match(r"x /(\d+)xg (0x[0-9a-f]+)", cmd)
        if m is None:
            return "LVTT\t 0x00020020 active-hi edge     periodic     Fixed  (vec 32)\r\n"
        words, addr = int(m.group(1)), int(m.group(2), 16)
        data = self.memory.get(addr, b"").ljust(words * 8, b"\0")
        cells = " ".join(f"{int.from_bytes(data[i:i + 8], 'little'):#018x}"
                         for i in range(0, words * 8, 8))
        return f"{addr:016x}: {cells}\r\n"


def _kernel_state_reads_guest_memory_through_any_runner():
    """Kernel state reads guest memory through any runner: prism_session.py
    runs the dump over QMP, not the tool's own monitor socket."""
    nm = "".join(
        f"{0x1000 * (i + 1):016x} {sd.PROC_LAYOUT['stride']:016x} B {name}__0badc0de\n"
        for i, name in enumerate(sd.SYMBOLS)
    )
    procs = sd.SYMBOLS.index("procs")
    mon = _FakeHmp({0x1000 * (procs + 1): _slot(9, 2, 1, 4, 2, 2, b"dash")})
    nm_text = sd.nm_text
    try:
        sd.nm_text = lambda elf: nm
        lines = sd.kernel_state("kernel.elf", mon, 2, 0.0)
        sd.nm_text = lambda elf: ""
        missing = sd.kernel_state("kernel.elf", mon, 2, 0.0)
    finally:
        sd.nm_text = nm_text
    assert lines[0] == "interrupts (H1):"
    assert any("LVTT" in line for line in lines)
    assert "scheduling (H3):" in lines
    assert any("pid    9 blocked  block wait" in line and "dash" in line for line in lines)
    assert missing[0].startswith("stall dump: no symbol for procs")


CHECKS = [
    ("symbols are found under their mangled names", (_symbols_are_found_under_their_mangled_names,)),
    ("hmp x output becomes little endian bytes", (_hmp_x_output_becomes_little_endian_bytes,)),
    ("live slots decode and free ones are skipped", (_live_slots_decode_and_free_ones_are_skipped,)),
    ("per cpu lines show slots not slot plus one", (_per_cpu_lines_show_slots_not_slot_plus_one,)),
    ("irq lines show the climb between readings", (_irq_lines_show_the_climb_between_readings,)),
    ("info lapic keeps the timer and interrupt state", (_info_lapic_keeps_the_timer_and_interrupt_state,)),
    ("proc layout is the one the ritz layout test checks", (_proc_layout_is_the_one_the_ritz_layout_test_checks,)),
    ("the tier1 watcher dumps kernel state on a stall", (_the_tier1_watcher_dumps_kernel_state_on_a_stall,)),
    ("kernel state reads guest memory through any runner", (_kernel_state_reads_guest_memory_through_any_runner,)),
]


def test_stall_dump():
    """Decoding, the pinned Proc layout and the tier1 wiring, one row each."""
    assert_rows(lambda check: check(), CHECKS)

