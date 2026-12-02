#!/usr/bin/env python3
"""Build a UEFI boot disk image with explicit per-step timing/logging.

Usage:
  mkuefi.py <image> <bootloader> <kernel> <startup_nsh> [<initramfs_tar>]

The image is a FAT32 filesystem holding /EFI/BOOT/BOOTX64.EFI,
/harland/kernel.elf and /startup.nsh, plus /harland/initramfs.tar when given:
BOOTX64.EFI reads it and hands it to the kernel in BootInfo (AGAST #4253), so
the disk boots without a virtio-blk initramfs disk. /harland/crash.log is
CRASH_LOG_BYTES of zeros: the kernel writes its crash ring over that file's
sectors when it panics (harland docs/CRASH_EXPORT.md "The boot stick"),
so a stick dd'd from this image keeps the log of its last panic. Its size
follows its payload (volume_size_mib): 64 MiB, or more when the files need
it. It is zero-filled with a sparse
truncate, not `dd if=/dev/zero`, which hung the build (AGAST #2748).

The image is built under a temporary name and renamed into place only when
every step succeeded, so a failed build never leaves a half-written disk
that make would treat as up to date.

Environment: UEFI_STEP_TIMEOUT (seconds per step, default 120),
UEFI_TRACE=0 to stop echoing each command.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path


# The crash file the kernel overwrites on a panic: allocated here, never
# grown by the kernel (drivers/usb/msc.ritz writes at most 64 KiB).
CRASH_LOG_BYTES = 32768


def log(msg: str) -> None:
    print(f"[mkuefi] {msg}", flush=True)


def run_step(
    label: str,
    cmd: list[str],
    timeout_s: int,
    trace: bool,
    env: Mapping[str, str] | None = None,
) -> None:
    start = time.time()
    log(f"start: {label}")
    if trace:
        log("cmd: " + " ".join(cmd))
    subprocess.run(cmd, check=True, timeout=timeout_s, env=env)
    elapsed = int(time.time() - start)
    log(f"done: {label} ({elapsed}s)")


def create_zero_image(image: Path, size_mib: int, trace: bool) -> None:
    start = time.time()
    log("start: zero image")
    if trace:
        log(f"cmd: python-zero-fill of={image} size={size_mib}MiB")
    with image.open("wb") as fp:
        fp.truncate(size_mib * 1024 * 1024)
    elapsed = int(time.time() - start)
    log(f"done: zero image ({elapsed}s)")


# The smallest volume, and what a payload gets beyond its own bytes: FAT32's
# two tables, its reserved sectors and per-file cluster slack.
MIN_VOLUME_MIB = 64
FAT_OVERHEAD_PERCENT = 10
SLACK_MIB = 8
MIB = 1024 * 1024


def volume_size_mib(payload_bytes: int) -> int:
    """The boot volume's size in MiB for files totalling `payload_bytes`."""
    need = payload_bytes * (100 + FAT_OVERHEAD_PERCENT) // 100 + SLACK_MIB * MIB
    return max(MIN_VOLUME_MIB, -(-need // MIB))


def find_mkfs_vfat() -> str:
    """mkfs.vfat lives in /usr/sbin or /sbin, often not on a user's PATH."""
    found = shutil.which("mkfs.vfat")
    if found:
        return found
    for d in ("/usr/sbin", "/sbin"):
        candidate = Path(d) / "mkfs.vfat"
        if candidate.exists():
            return str(candidate)
    raise FileNotFoundError("mkfs.vfat not found on PATH, /usr/sbin or /sbin (install dosfstools)")


def main() -> int:
    if len(sys.argv) not in (5, 6):
        print(
            "usage: mkuefi.py <image> <bootloader> <kernel> <startup_nsh> [<initramfs_tar>]",
            file=sys.stderr,
        )
        return 2

    image = Path(sys.argv[1])
    bootloader = Path(sys.argv[2])
    kernel = Path(sys.argv[3])
    startup_nsh = Path(sys.argv[4])
    initramfs = Path(sys.argv[5]) if len(sys.argv) == 6 else None

    work = image.with_name(image.name + ".tmp")
    try:
        build(work, bootloader, kernel, startup_nsh, initramfs)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        work.unlink(missing_ok=True)
        log(f"FAILED: {exc}")
        return 1
    except BaseException:
        work.unlink(missing_ok=True)
        raise
    os.replace(work, image)
    log(f"created: {image}")
    return 0


def build(
    image: Path,
    bootloader: Path,
    kernel: Path,
    startup_nsh: Path,
    initramfs: Path | None = None,
) -> None:
    timeout_s = int(os.environ.get("UEFI_STEP_TIMEOUT", "120"))
    trace = os.environ.get("UEFI_TRACE", "1") == "1"

    mtools_env = os.environ.copy()
    mtools_env["MTOOLS_SKIP_CHECK"] = "1"

    files = [bootloader, kernel, startup_nsh] + ([initramfs] if initramfs else [])
    size_mib = volume_size_mib(sum(f.stat().st_size for f in files))
    log(f"volume: {size_mib} MiB")
    create_zero_image(image, size_mib, trace)
    run_step("mkfs vfat", [find_mkfs_vfat(), "-F", "32", "-I", str(image)], timeout_s, trace)

    run_step("mkdir EFI", ["mmd", "-i", str(image), "::/EFI"], timeout_s, trace, env=mtools_env)
    run_step("mkdir EFI/BOOT", ["mmd", "-i", str(image), "::/EFI/BOOT"], timeout_s, trace, env=mtools_env)
    run_step("mkdir harland", ["mmd", "-i", str(image), "::/harland"], timeout_s, trace, env=mtools_env)

    run_step(
        "copy BOOTX64.EFI",
        ["mcopy", "-i", str(image), str(bootloader), "::/EFI/BOOT/BOOTX64.EFI"],
        timeout_s,
        trace,
        env=mtools_env,
    )
    run_step(
        "copy kernel",
        ["mcopy", "-i", str(image), str(kernel), "::/harland/kernel.elf"],
        timeout_s,
        trace,
        env=mtools_env,
    )
    run_step(
        "copy startup.nsh",
        ["mcopy", "-i", str(image), str(startup_nsh), "::/startup.nsh"],
        timeout_s,
        trace,
        env=mtools_env,
    )
    crash_log = image.with_name(image.name + ".crash.log")
    try:
        crash_log.write_bytes(bytes(CRASH_LOG_BYTES))
        run_step(
            "reserve crash.log",
            ["mcopy", "-i", str(image), str(crash_log), "::/harland/crash.log"],
            timeout_s,
            trace,
            env=mtools_env,
        )
    finally:
        crash_log.unlink(missing_ok=True)
    if initramfs is not None:
        run_step(
            "copy initramfs",
            ["mcopy", "-i", str(image), str(initramfs), "::/harland/initramfs.tar"],
            timeout_s,
            trace,
            env=mtools_env,
        )


if __name__ == "__main__":
    # Keep mtools checks disabled for regular image files.
    os.environ.setdefault("MTOOLS_SKIP_CHECK", "1")
    raise SystemExit(main())
