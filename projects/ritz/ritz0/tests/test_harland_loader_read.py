"""The UEFI loader reads a file the whole way, however many firmware reads it
takes.

EFI_FILE_PROTOCOL.Read fills at most the buffer it is given and reports how
many bytes it read; one call is not a promise of the whole file. The loader
read `kernel.elf` and `initramfs.tar` with a single call and checked only the
status, so on a firmware whose FAT driver returns a short read the tail of the
buffer stayed as AllocatePages left it: an ELF whose header is valid but whose
symbol table (the loader finds `kernel_main` there) is not, so the boot stops
after the loader's GOP test pattern with nothing on screen.

`boot_abi.file_read.read_exactly` is the loop the loader uses: ask again from
where the last read stopped, and fail when the file ends early. These checks
drive it through a fake firmware read that returns short counts, ends early,
or fails.
"""

import pytest

from test_harland_syscall_dispatch import _run


READ_PROGRAM = """\
import ritzlib.option
import ritzlib.result
import boot_abi.file_read { ReadError, read_exactly }

# EFI_NOT_FOUND, as a firmware read may return it.
const READ_FAILED: u64 = 0x800000000000000E

var g_src: [64]u8
var g_dst: [64]u8
var g_offset: u64 = 0
var g_calls: u64 = 0
var g_limit: u64 = 0                          # bytes one call may return (0: all)
var g_fail_at: u64 = 0xFFFFFFFFFFFFFFFF       # call index that fails
var g_end_at: u64 = 0xFFFFFFFFFFFFFFFF        # call index that returns EOF

# The fake firmware read: fills from g_src[g_offset..], at most g_limit bytes,
# or fails / ends at the configured call.
fn fake_read(file: u64, size: *u64, buf: u64) -> u64
    let call: u64 = g_calls
    g_calls = g_calls + 1
    if call == g_fail_at
        return READ_FAILED
    if call == g_end_at
        *size = 0
        return 0
    var n: u64 = *size
    if g_limit != 0 and n > g_limit
        n = g_limit
    let src: *u8 = @g_src[0]
    var k: u64 = 0
    while k < n
        *((buf + k) as *u8) = *(src + g_offset + k)
        k = k + 1
    g_offset = g_offset + n
    *size = n
    0

fn reset()
    g_offset = 0
    g_calls = 0
    g_limit = 0
    g_fail_at = 0xFFFFFFFFFFFFFFFF
    g_end_at = 0xFFFFFFFFFFFFFFFF
    let src: *u8 = @g_src[0]
    let dst: *u8 = @g_dst[0]
    var i: u64 = 0
    while i < 64
        *(src + i) = (i * 7 + 3) as u8
        *(dst + i) = 0
        i = i + 1

fn same(n: u64) -> bool
    let src: *u8 = @g_src[0]
    let dst: *u8 = @g_dst[0]
    var i: u64 = 0
    while i < n
        if *(dst + i) != *(src + i)
            return false
        i = i + 1
    true

fn main() -> i32
    # 1. A firmware read that returns everything at once takes one call.
    reset()
    match read_exactly(fake_read, 0, @g_dst[0] as u64, 8)
        Ok(n) =>
            if n != 8 or g_calls != 1 or not same(8)
                return 1
        Err(_) =>
            return 2
    # 2. Short reads are asked again: three calls of at most 3 bytes read 8.
    reset()
    g_limit = 3
    match read_exactly(fake_read, 0, @g_dst[0] as u64, 8)
        Ok(n) =>
            if n != 8 or g_calls != 3 or not same(8)
                return 3
        Err(_) =>
            return 4
    # 3. A file that ends after 3 of 8 bytes is a short read, not success.
    reset()
    g_limit = 3
    g_end_at = 1
    match read_exactly(fake_read, 0, @g_dst[0] as u64, 8)
        Ok(_) => return 5
        Err(e) =>
            match e
                ReadError.Short => pass
                ReadError.Failed(_) => return 6
    # 4. A failed read reports the firmware's status.
    reset()
    g_limit = 3
    g_fail_at = 1
    match read_exactly(fake_read, 0, @g_dst[0] as u64, 8)
        Ok(_) => return 7
        Err(e) =>
            match e
                ReadError.Failed(st) =>
                    if st != READ_FAILED
                        return 8
                ReadError.Short => return 9
    # 5. An empty file makes no call.
    reset()
    match read_exactly(fake_read, 0, @g_dst[0] as u64, 0)
        Ok(n) =>
            if n != 0 or g_calls != 0
                return 10
        Err(_) =>
            return 11
    0
"""


@pytest.mark.integration
def test_read_exactly_loops_over_short_firmware_reads(tmp_path):
    rc = _run(
        "ritz0",
        tmp_path,
        READ_PROGRAM,
        ["boot_abi.file_read", "ritzlib.result", "ritzlib.option"],
    )
    assert rc == 0, f"read_exactly check {rc} failed (see READ_PROGRAM)"
