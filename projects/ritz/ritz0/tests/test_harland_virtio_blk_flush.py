"""virtio-blk flushes, batches, and gives the CPU away while the disk works (AGAST #6089).

A save into /home (or /var) froze the whole Prism session for 20-30 s per
file: goliath wrote its image one 512-byte request at a time, the driver
accepted no device features, so QEMU ran the disk write-through and synced
the host file after every request, and each request held its CPU until it
completed. Now:

  * the driver takes VIRTIO_BLK_F_FLUSH when the device offers it, and
    virtio_blk_flush sends VIRTIO_BLK_T_FLUSH (header and status, no data);
    a device that does not offer it is write-through and gets no request;
  * a transfer longer than the DMA window is split into window-sized
    requests (127 sectors with the usual 16-page window), each one request;
  * a request polled with IF=1 by a process yields its CPU between polls
    (sched_yield), so other processes run while the disk works.
    test_harland_virtio_msix_wait.py covers the MSI-X wait, which parks.

The test compiles the real blk.ritz against the stand-ins of
test_harland_virtio_blk_timeout.py: a legacy virtio-blk device whose
features, flushes, write sizes and the scheduler's yields are recorded.
Exit codes name the failed claim (CHECKS). The QEMU boot
(tools/test_msix_boot.sh) checks the flush on the modern transport, and
indium's test_prism_boot.sh times a 1 MiB save into /home.
"""

import pytest

from test_harland_virtio_blk_timeout import _run

pytestmark = pytest.mark.integration

VIRTIO_BLK_F_FLUSH = 512
WINDOW_SECTORS = 127
LONG_WRITE_SECTORS = 300

CHECKS = {
    1: "virtio_blk_init found no device",
    2: "the device offered VIRTIO_BLK_F_FLUSH and the driver did not take it",
    3: "virtio_blk_flush failed on a device that flushes",
    4: "virtio_blk_flush sent no flush request (or more than one)",
    5: "a flush went out before any flush was asked for",
    10: f"a {LONG_WRITE_SECTORS}-sector write failed",
    11: f"a {LONG_WRITE_SECTORS}-sector write was not "
        f"ceil({LONG_WRITE_SECTORS} / {WINDOW_SECTORS}) requests",
    12: "the last request of the long write did not carry the remainder",
    20: "the driver took VIRTIO_BLK_F_FLUSH from a device that does not offer it",
    21: "virtio_blk_flush failed on a write-through device",
    22: "virtio_blk_flush sent a request to a device that has no flush",
    30: "a polled read with IF=1 by a process failed",
    31: "a polled read with IF=1 by a process never yielded its CPU",
    32: "a polled read with IF=0 (boot) yielded its CPU",
}

FLUSH_PROGRAM = f"""\
import drivers.virtio.blk {{ VirtioBlkDevice, virtio_blk_init, virtio_blk_write, virtio_blk_flush }}
import io {{ fake_dev_offer, fake_dev_accepted, fake_dev_flushes, fake_dev_writes, fake_dev_write_sectors }}

var g_buf: [{LONG_WRITE_SECTORS * 512}]u8

fn main() -> i32
    fake_dev_offer({VIRTIO_BLK_F_FLUSH})
    let dev: *VirtioBlkDevice = virtio_blk_init(None)
    if dev == 0 as *VirtioBlkDevice
        return 1
    if fake_dev_accepted() != {VIRTIO_BLK_F_FLUSH}
        return 2
    if fake_dev_flushes() != 0
        return 5
    if virtio_blk_flush(dev) != 0
        return 3
    if fake_dev_flushes() != 1
        return 4
    if virtio_blk_write(dev, 8, {LONG_WRITE_SECTORS}, @g_buf[0]) != 0
        return 10
    if fake_dev_writes() != {-(-LONG_WRITE_SECTORS // WINDOW_SECTORS)}
        return 11
    if fake_dev_write_sectors() != {LONG_WRITE_SECTORS % WINDOW_SECTORS}
        return 12
    0
"""

WRITE_THROUGH_PROGRAM = """\
import drivers.virtio.blk { VirtioBlkDevice, virtio_blk_init, virtio_blk_flush }
import io { fake_dev_accepted, fake_dev_flushes }

fn main() -> i32
    let dev: *VirtioBlkDevice = virtio_blk_init(None)
    if dev == 0 as *VirtioBlkDevice
        return 1
    if fake_dev_accepted() != 0
        return 20
    if virtio_blk_flush(dev) != 0
        return 21
    if fake_dev_flushes() != 0
        return 22
    0
"""

# No MSI-X, so the wait polls; irq-only, so the device answers only when the
# driver lets something else run (the stand-in's sched_yield services it).
YIELD_PROGRAM = """\
import drivers.virtio.blk { VirtioBlkDevice, virtio_blk_init, virtio_blk_read }
import io { fake_cpu_set_if, fake_waitq_allow, fake_dev_irq_only, fake_sched_yields }

var g_buf: [512]u8

fn main() -> i32
    let dev: *VirtioBlkDevice = virtio_blk_init(None)
    if dev == 0 as *VirtioBlkDevice
        return 1
    fake_waitq_allow(true)
    fake_cpu_set_if(false)
    if virtio_blk_read(dev, 2, 1, @g_buf[0]) != 0
        return 30
    if fake_sched_yields() != 0
        return 32
    fake_cpu_set_if(true)
    fake_dev_irq_only(true)
    if virtio_blk_read(dev, 3, 1, @g_buf[0]) != 0
        return 30
    if fake_sched_yields() == 0
        return 31
    0
"""


@pytest.mark.parametrize(
    "program",
    [FLUSH_PROGRAM, WRITE_THROUGH_PROGRAM, YIELD_PROGRAM],
    ids=["flush-and-batch", "write-through", "polled-wait-yields"],
)
def test_blk_flush_batch_and_yield(tmp_path, program):
    rc = _run(tmp_path, program)
    assert rc == 0, f"check {rc}: {CHECKS.get(rc, 'crashed or unknown exit code')}"
