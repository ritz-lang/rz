"""virtio-blk and virtio-input signal through MSI-X; blk waits sleep on it (AGAST #3631).

#1852 put virtio-net on MSI-X, but virtio-blk and virtio-input stayed on
(polled) INTx, and a block request spun on the used ring until its TSC
deadline. Now:

  * both drivers give their device one MSI-X vector (drivers/virtio/vmsix.ritz):
    table entry 0, programmed with an allocated vector, named as the queue's
    vector (queue_msix_vector: legacy offset 22, modern common_cfg 0x1A) and
    the config-change vector (msix_config: legacy 20, modern 0x10). On the
    legacy transport that moves the device config to offset 24, so MSI-X goes
    on before blk reads its capacity;
  * a block request issued with IF=1 sleeps on that vector between checks of
    the used ring (drivers/irq_wait.ritz, NVMe's sleep made common); one
    issued with IF=0 (boot) still polls and must not hlt. Where the wait
    queue can park the process it does, so other processes run while the
    disk works (AGAST #6089: the device's lock keeps a second caller off its
    DMA page); where it can't, it sleeps in sti;hlt.

The test compiles the real blk.ritz / input.ritz, virtio/common.ritz,
virtio/vmsix.ritz and irq_wait.ritz against the stand-ins of
test_harland_virtio_blk_timeout.py: a legacy virtio device whose MSI-X table,
IF flag and sti;hlt are simulated. In "irq-only" mode the device completes a
request only while the CPU sleeps in sti_hlt, so a driver that spins instead
times out. Exit codes name the failed claim (CHECKS). The QEMU boot
(tools/test_msix_boot.sh) checks the same on the modern transport.
"""

import pytest

from test_harland_virtio_blk_timeout import REAL, _run

pytestmark = pytest.mark.integration

BLK_CHECKS = {
    1: "virtio_blk_init found no device",
    2: "the disk did not get an MSI-X vector",
    3: "capacity read from the pre-MSI-X config offset: MSI-X went on after "
       "the config read",
    4: "the request queue was not pointed at MSI-X table entry 0",
    5: "config changes were not routed to MSI-X table entry 0",
    6: "MSI-X table entry 0 was not programmed with the disk's vector",
    7: "with no interrupt remapping the disk's MSI-X entry was set again",
    8: "with interrupt remapping on the disk's MSI-X entry was not set again",
    9: "the disk lost its vector when its entry was set again",
    10: "with IF=1 a read whose completion arrives by interrupt failed: the "
        "wait spun on the used ring instead of sleeping on the vector",
    11: "the interrupt-driven read returned the wrong data",
    12: "the interrupt-driven read never slept in sti;hlt",
    13: "the interrupt-driven read was not counted as a vector wait",
    14: "the disk's vector delivered no interrupt",
    15: "where it could not park, the wait parked anyway",
    16: "where the wait queue could park the process, a read failed",
    17: "where the wait queue could park the process, the wait did not: the "
        "CPU stayed in sti;hlt and no other process ran while the disk worked",
    20: "with IF=0 the read slept in sti;hlt (boot code must poll)",
    21: "with IF=0 a read whose completion needs an interrupt did not time out",
    22: "after the IF=0 timeout, a read with IF=1 failed",
    23: "after the IF=0 timeout, a read with IF=1 returned the wrong data",
    30: "a disk without MSI-X has a vector",
    31: "a disk without MSI-X failed a read",
}

BLK_PROGRAM = """\
import drivers.virtio.blk { VirtioBlkDevice, virtio_blk_init, virtio_blk_read, virtio_blk_msix_vector, virtio_blk_irq_count, virtio_blk_irq_wait_count, virtio_blk_remap_irqs }
import drivers.iommu.ir { fake_ir_on }
import io { fake_msix_present, fake_msix_set_entry, fake_msix_entry_vector, fake_cfg_vector, fake_queue_vector, fake_cpu_halts, fake_cpu_set_if, fake_dev_irq_only, fake_waitq_allow, fake_waitq_parks }

var g_buf: [512]u8

fn holds_sector(sector: u64) -> bool
    var i: u64 = 0
    while i < 512
        if g_buf[i as i32] != ((sector * 7 + i) & 255) as u8
            return false
        i = i + 1
    true

fn main() -> i32
    fake_msix_present(true)
    let dev: *VirtioBlkDevice = virtio_blk_init(None)
    if dev == 0 as *VirtioBlkDevice
        return 1
    let vec: u8 = virtio_blk_msix_vector(0)
    if vec == 0
        return 2
    if (*dev).capacity != 64
        return 3
    if fake_queue_vector(0) != 0
        return 4
    if fake_cfg_vector() != 0
        return 5
    if fake_msix_entry_vector(0) != vec
        return 6
    fake_msix_set_entry(0, 0)
    virtio_blk_remap_irqs()
    if fake_msix_entry_vector(0) != 0
        return 7
    fake_ir_on()
    virtio_blk_remap_irqs()
    if fake_msix_entry_vector(0) != vec
        return 8
    if virtio_blk_msix_vector(0) != vec
        return 9

    let buf: *u8 = @g_buf[0]
    fake_dev_irq_only(true)
    fake_cpu_set_if(true)
    if virtio_blk_read(dev, 3, 1, buf) != 0
        return 10
    if not holds_sector(3)
        return 11
    if fake_cpu_halts() == 0
        return 12
    if virtio_blk_irq_wait_count() != 1
        return 13
    if virtio_blk_irq_count(0) == 0
        return 14
    if fake_waitq_parks() != 0
        return 15
    fake_waitq_allow(true)
    let slept: u64 = fake_cpu_halts()
    if virtio_blk_read(dev, 4, 1, buf) != 0
        return 16
    if fake_waitq_parks() == 0 or fake_cpu_halts() != slept
        return 17

    fake_cpu_set_if(false)
    let halts: u64 = fake_cpu_halts()
    let r: i32 = virtio_blk_read(dev, 6, 1, buf)
    if fake_cpu_halts() != halts
        return 20
    if r != -3
        return 21
    fake_cpu_set_if(true)
    if virtio_blk_read(dev, 5, 1, buf) != 0
        return 22
    if not holds_sector(5)
        return 23
    0
"""

POLLED_PROGRAM = """\
import drivers.virtio.blk { VirtioBlkDevice, virtio_blk_init, virtio_blk_read, virtio_blk_msix_vector }
import io { fake_cpu_set_if }

var g_buf: [512]u8

fn main() -> i32
    fake_cpu_set_if(true)
    let dev: *VirtioBlkDevice = virtio_blk_init(None)
    if dev == 0 as *VirtioBlkDevice
        return 1
    if virtio_blk_msix_vector(0) != 0
        return 30
    if virtio_blk_read(dev, 3, 1, @g_buf[0]) != 0
        return 31
    0
"""

INPUT_CHECKS = {
    1: "virtio_input_init did not bring up the one device",
    2: "the input device did not get an MSI-X vector",
    3: "the event queue was not pointed at MSI-X table entry 0",
    4: "config changes were not routed to MSI-X table entry 0",
    5: "MSI-X table entry 0 was not programmed with the device's vector",
    6: "the status queue was given a vector (only the event queue signals)",
    7: "a device that is not there has a vector",
    8: "the device's vector was not handed to the wake registration once",
    9: "with interrupt remapping on the device's MSI-X entry was not set again",
}

INPUT_PROGRAM = """\
import drivers.virtio.input { virtio_input_init, virtio_input_msix_vector, virtio_input_remap_irqs }
import drivers.iommu.ir { fake_ir_on }
import io { fake_msix_present, fake_msix_set_entry, fake_msix_entry_vector, fake_cfg_vector, fake_queue_vector }

var g_woken: u8 = 0
var g_wakes: i32 = 0

# What main.ritz passes is waitset_input_vector: here, a record of the call.
fn note_vector(vector: u8)
    g_woken = vector
    g_wakes = g_wakes + 1

fn main() -> i32
    fake_msix_present(true)
    if virtio_input_init(note_vector) != 1
        return 1
    let vec: u8 = virtio_input_msix_vector(0)
    if vec == 0
        return 2
    if g_wakes != 1 or g_woken != vec
        return 8
    if fake_queue_vector(0) != 0
        return 3
    if fake_cfg_vector() != 0
        return 4
    if fake_msix_entry_vector(0) != vec
        return 5
    if fake_queue_vector(1) != 0xFFFF
        return 6
    if virtio_input_msix_vector(1) != 0
        return 7
    fake_msix_set_entry(0, 0)
    fake_ir_on()
    virtio_input_remap_irqs()
    if fake_msix_entry_vector(0) != vec or virtio_input_msix_vector(0) != vec
        return 9
    0
"""

INPUT_PENDING_CHECKS = {
    1: "virtio_input_pending with no device",
    2: "virtio_input_init failed",
    3: "a fresh device reported an event pending",
    4: "an edge posted before the first read was queued",
    5: "the first read of an empty console queue was not Empty",
    6: "a queued edge was not pending",
    7: "the queued edge did not read back",
    8: "a read edge stayed pending",
}

# What a wait under WAIT_INPUT reads: whether a record waits on the virtio
# device or the console keyboard's queue (syscall/runtime/input.ritz
# input_records_pending picks between them).
INPUT_PENDING_PROGRAM = """\
import drivers.virtio.input { virtio_input_init, virtio_input_pending }
import drivers.input.console {
    ConsolePoll, console_block, console_key_read, console_keyboard_up,
    console_keys_pending, input_post_key,
}
import io { fake_msix_present }

const KEY_A: u16 = 30

fn no_wake(vector: u8)
    pass

fn main() -> i32
    if virtio_input_pending()
        return 1
    fake_msix_present(true)
    if virtio_input_init(no_wake) != 1
        return 2
    if virtio_input_pending()
        return 3
    # The console keyboard's queue, as on a machine with no virtio keyboard.
    console_block(false)
    console_keyboard_up()
    input_post_key(KEY_A, true)
    if console_keys_pending()
        return 4
    match console_key_read()
        ConsolePoll.Empty => pass
        ConsolePoll.Event(_) => return 5
        ConsolePoll.NoDevice => return 5
    input_post_key(KEY_A, true)
    if not console_keys_pending()
        return 6
    match console_key_read()
        ConsolePoll.Event(_) => pass
        ConsolePoll.Empty => return 7
        ConsolePoll.NoDevice => return 7
    if console_keys_pending()
        return 8
    0
"""

# input.ritz reads console modifier events (the console queue is its own
# module) and classifies its devices with drivers/input/evdev.ritz.
INPUT_REAL = ["drivers/virtio/input.ritz", "drivers/input/console.ritz", "drivers/input/evdev.ritz"] + \
             [r for r in REAL if r != "drivers/virtio/blk.ritz"]


def test_blk_request_sleeps_on_its_msix_vector(tmp_path):
    rc = _run(tmp_path, BLK_PROGRAM)
    assert rc == 0, f"check {rc}: {BLK_CHECKS.get(rc, 'crashed or unknown exit code')}"


def test_blk_without_msix_still_polls(tmp_path):
    rc = _run(tmp_path, POLLED_PROGRAM)
    assert rc == 0, f"check {rc}: {BLK_CHECKS.get(rc, 'crashed or unknown exit code')}"


def test_input_event_queue_signals_msix_entry_0(tmp_path):
    rc = _run(tmp_path, INPUT_PROGRAM, real=INPUT_REAL)
    assert rc == 0, f"check {rc}: {INPUT_CHECKS.get(rc, 'crashed or unknown exit code')}"


def test_input_pending_reads_the_device_and_the_console_queue(tmp_path):
    rc = _run(tmp_path, INPUT_PENDING_PROGRAM, real=INPUT_REAL)
    assert rc == 0, f"check {rc}: {INPUT_PENDING_CHECKS.get(rc, 'crashed or unknown exit code')}"
