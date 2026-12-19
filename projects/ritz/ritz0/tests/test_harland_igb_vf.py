"""The kernel's quiesce of one igb virtual function (drivers/igb_vf.ritz,
drivers/nic_reset.ritz, syscall/runtime/driver.ritz).

A VF given to a process by VfGrant is that process's device: when it goes,
driver_quiesce masks the VF's causes and resets it through the kernel's own
mapping of its BAR0, and, the VF not being the ring NIC, leaves netd's link
snapshot and frame seat alone (no driver_gone). The test compiles the real
igb_vf.ritz and nic_reset.ritz into a host program, with a fake register
window and doubles for the TSC deadline and cpu_pause, and checks:

* igb_vf_mask writes all ones to the VF's EIMC;
* igb_vf_reset masks, sets CTRL.RST, polls it until it reads clear, masks
  again: Done; when CTRL.RST never clears it stops at the deadline: Stuck;
* NicReset.is_vf is true for an IgbVf only.

driver.ritz has no host harness (it imports most of the kernel), so its
use of them is pinned by source: the reset and quiet arms, and driver_gone
gated on is_vf on both quiesce paths.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import fast_link
from ritz0_inproc import run_ritz0

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
HARLAND = RITZ_ROOT.parent / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"
DRIVER = KERNEL_SRC / "syscall" / "runtime" / "driver.ritz"

REAL = {
    "drivers/igb_vf.ritz": KERNEL_SRC / "drivers" / "igb_vf.ritz",
    "drivers/nic_reset.ritz": KERNEL_SRC / "drivers" / "nic_reset.ritz",
}

# A deadline passes after DEADLINE_CHECKS checks of it.
TSC = """\
const DEADLINE_CHECKS: u64 = 50

var checks: u64 = 0

pub fn deadline_after_us(us: u64) -> u64
    checks = 0
    us

pub fn deadline_passed(deadline: u64) -> bool
    checks = checks + 1
    checks > DEADLINE_CHECKS
"""

IO = """\
pub fn cpu_pause()
    pass
"""

DOUBLES = {
    "arch/x86_64/tsc.ritz": TSC,
    "io.ritz": IO,
}


def _compile(tmp_path, path, name, extra=()):
    ll = tmp_path / f"{name}.ll"
    env = dict(os.environ, RITZ_PATH=f"{tmp_path / 'tree'}:{RITZ_ROOT}:{tmp_path}")
    proc = run_ritz0([str(path), "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
    assert proc.returncode == 0 and ll.exists(), f"ritz0 rejected {name}:\n{proc.stdout}{proc.stderr}"
    return ll


def _run(tmp_path, src):
    """Compile the real modules and the doubles with `src`, link, run: the exit status."""
    tree = tmp_path / "tree"
    sources = dict(DOUBLES)
    sources.update({rel: path.read_text() for rel, path in REAL.items()})
    for rel, text in sources.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(text)
    (tmp_path / "t.ritz").write_text(src)
    objs = [str(_compile(tmp_path, tmp_path / "t.ritz", "t"))]
    objs += [str(_compile(tmp_path, tree / rel, rel[:-5].replace("/", "_"), ("--no-runtime",)))
             for rel in sources]
    exe = tmp_path / "t"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                            "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60, check=False).returncode


# Exit status: the number of the first claim that failed, 0 if all held.
PROGRAM = """\
import drivers.igb_vf { VfRegs, VfReset, igb_vf_mask, igb_vf_reset }
import drivers.nic_reset { NicReset }

const CTRL: u32 = 0x0000
const EIMC: u32 = 0x1528
const RST: u32 = 0x0400_0000
const ALL: u32 = 0xFFFFFFFF

# The VF's CTRL and EIMC and every write's offset, in order. CTRL.RST
# reads clear at once, as QEMU's VTCTRL does, unless `sticks`. `rst` is
# what CTRL was last written with.
struct FakeVf
    ctrl: u32
    eimc: u32
    rst: u32
    sticks: bool
    writes: [8]u32
    write_count: u32

impl VfRegs for FakeVf
    fn rd(self: @FakeVf, off: u32) -> u32
        if off != CTRL
            return 0
        self.ctrl

    fn wr(self: @&FakeVf, off: u32, v: u32)
        if self.write_count < 8
            self.writes[self.write_count] = off
            self.write_count = self.write_count + 1
        if off == EIMC
            self.eimc = v
        if off == CTRL
            self.rst = v
            self.ctrl = if self.sticks then v else v & ~RST

fn fake(sticks: bool) -> FakeVf
    FakeVf { ctrl: 0x40, eimc: 0, rst: 0, sticks: sticks, writes: [0; 8], write_count: 0 }

fn done(r: VfReset) -> bool
    match r
        Done => true
        Stuck => false

fn main() -> i32
    # 1: the mask is EIMC all ones, and nothing else
    var masked: FakeVf = fake(false)
    igb_vf_mask(@&masked)
    if masked.eimc != ALL or masked.write_count != 1 or masked.writes[0] != EIMC
        return 1
    # 2: a reset that clears: masked, CTRL.RST written with CTRL's other
    # bits kept, read back clear, masked again
    var clears: FakeVf = fake(false)
    let ok: VfReset = igb_vf_reset(@&clears)
    if not done(ok)
        return 2
    if clears.write_count != 3 or clears.writes[0] != EIMC or clears.writes[1] != CTRL or clears.writes[2] != EIMC
        return 2
    if clears.eimc != ALL or clears.rst != (RST | 0x40) or (clears.ctrl & RST) != 0
        return 2
    # 3: CTRL.RST that never reads clear: Stuck, at the deadline
    var stuck: FakeVf = fake(true)
    let never: VfReset = igb_vf_reset(@&stuck)
    if done(never) or (stuck.ctrl & RST) == 0
        return 3
    # 4: only an IgbVf is a VF
    if not NicReset.IgbVf(0x1000).is_vf()
        return 4
    if NicReset.Igb(0x1000).is_vf() or NicReset.E1000e(0x1000, 0x10D3).is_vf() or NicReset.Virtio(0x1000).is_vf()
        return 4
    0
"""

CLAIMS = {
    1: "igb_vf_mask writes EIMC all ones", 2: "a reset that clears: mask, CTRL.RST, mask",
    3: "a reset that never clears is Stuck", 4: "NicReset.is_vf",
}


@pytest.mark.integration
def test_igb_vf_reset_and_mask_on_a_fake(tmp_path):
    rc = _run(tmp_path, PROGRAM)
    assert rc == 0, f"igb_vf claim failed: {CLAIMS.get(rc, f'exit {rc}')}"


def _fn_body(src, name):
    m = re.search(rf"^(?:pub )?fn {name}\(.*?(?=^\S)", src + "\nEND", re.M | re.S)
    assert m, f"no fn {name}"
    return m.group(0)


@pytest.mark.unit
def test_driver_resets_a_vf_and_spares_the_link():
    """A VF's quiesce is its own reset and mask; neither quiesce path runs
    driver_gone (the ring NIC's snapshot and frame seat) for a VF."""
    src = DRIVER.read_text()
    assert "NicReset.IgbVf(regs)" in _fn_body(src, "device_reset")
    quiet = _fn_body(src, "device_quiet")
    assert "NicReset.IgbVf(regs)" in quiet and "igb_vf_mask(@&vf)" in quiet
    whole = _fn_body(src, "driver_quiesce")
    assert "owned_nic = owned_nic or not drv_devices[i].reset.is_vf()" in whole
    assert re.search(r"if owned_nic\n\s+driver_gone\(pid\)", whole)
    one = _fn_body(src, "driver_quiesce_object")
    assert re.search(r"if not drv_devices\[slot\]\.reset\.is_vf\(\)\n\s+driver_gone\(pid\)", one)
