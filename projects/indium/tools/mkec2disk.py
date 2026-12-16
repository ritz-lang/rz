#!/usr/bin/env python3
"""Build the EC2 boot disk, and the release disk, without root.

    mkec2disk.py OUT.img BOOTX64.EFI kernel.elf initramfs.tar [--size-mib N]
                 [--cmdline TEXT] [--net-responder]

The release disk (`build_release`, called by `indium_build.py release`)
holds the four boot files alone, BOOTX64.EFI, kernel.elf, initramfs.tar and
harland/cmdline, sized to fit them, with GUIDs and a FAT volume id derived
from the release's version: one version packs the same bytes every time.

The EC2 disk is a GPT with one EFI System Partition from 1 MiB to the end,
FAT32, the smallest disk that holds its files unless --size-mib says
otherwise, holding

    /EFI/BOOT/BOOTX64.EFI     the removable-media default path EC2's UEFI boots
    /harland/kernel.elf
    /harland/initramfs.tar    BOOTX64.EFI hands it to the kernel (AGAST #4253)
    /startup.nsh              the UEFI shell fallback
    /harland/net-selftest     asks the kernel for its pre-init NIC self-tests
                              (AGAST #1851: on EC2 that is where ENA runs)
    /harland/net-responder    adds the bounded peer-ping window, when asked
                              (only the acceptance boot; AGAST #1851)
    /harland/cmdline          the boot command line, when given: kernel
                              words, then init's after `--`

Task rooms have no sudo (the "no new privileges" flag), no mtools and no
dosfstools (which lives in /usr/sbin, off a room's PATH). harland's
inventory/esp_image.py writes the GPT and the FAT32 in pure Python, long
names included, so the whole disk is built here without a helper binary.

The image is built under a temporary name and renamed into place only when
every step succeeded, so make never sees a half-written disk as up to date.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "harland" / "inventory"))

import esp_image  # noqa: E402

STARTUP_NSH = b"@echo -off\r\nFS0:\\EFI\\BOOT\\BOOTX64.EFI\r\n"


def boot_files(efi: Path, kernel: Path, initramfs: Path,
               cmdline: str | None) -> dict[str, bytes]:
    """The ESP's boot files: the loader at the removable-media path, the
    kernel, the initramfs and, when given, the command line."""
    files = {
        "EFI/BOOT/BOOTX64.EFI": Path(efi).read_bytes(),
        "harland/kernel.elf": Path(kernel).read_bytes(),
        "harland/initramfs.tar": Path(initramfs).read_bytes(),
    }
    if cmdline is not None:
        files["harland/cmdline"] = cmdline.encode() + b"\n"
    return files


def _write(out: Path, files: dict[str, bytes], size_mib: int, ids: esp_image.EspIds) -> None:
    out = Path(out)
    tmp = out.with_name(out.name + ".tmp")
    esp_image.build_image(tmp, files, size_mib=size_mib, ids=ids)
    tmp.replace(out)


def build(out: Path, efi: Path, kernel: Path, initramfs: Path, size_mib: int | None = None,
          net_responder: bool = False, cmdline: str | None = None) -> None:
    files = boot_files(efi, kernel, initramfs, cmdline)
    files["STARTUP.NSH"] = STARTUP_NSH
    # EC2 is where ENA lives, so the EC2 image asks for the pre-init NIC
    # self-tests (without the marker the kernel leaves the NIC alone).
    files["harland/net-selftest"] = b""
    if net_responder:
        # The acceptance boot only: keep polling for a peer instance's ping.
        files["harland/net-responder"] = b""
    _write(out, files, size_mib or esp_image.fit_size_mib(files), esp_image.DEFAULT_IDS)


def build_release(out: Path, efi: Path, kernel: Path, initramfs: Path, cmdline: str,
                  version: str) -> None:
    """The release disk: the four boot files alone, the smallest image that
    holds them, its ids derived from `version`."""
    files = boot_files(efi, kernel, initramfs, cmdline)
    _write(out, files, esp_image.fit_size_mib(files), esp_image.EspIds.derived(version))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the EC2 boot disk (GPT + FAT32 ESP), rootless")
    ap.add_argument("out", type=Path)
    ap.add_argument("efi", type=Path)
    ap.add_argument("kernel", type=Path)
    ap.add_argument("initramfs", type=Path)
    ap.add_argument("--size-mib", type=int,
                    help="the disk's size (default: the smallest that holds the files)")
    ap.add_argument("--net-responder", action="store_true",
                    help="also arm the bounded peer-ping window (AGAST #1851)")
    ap.add_argument("--cmdline", metavar="TEXT",
                    help="write TEXT as harland/cmdline, the boot command line "
                         "(e.g. '-- mode=shell': init starts rzsh)")
    a = ap.parse_args(argv)
    build(a.out, a.efi, a.kernel, a.initramfs, a.size_mib, a.net_responder, a.cmdline)
    extras = ["net-selftest"]
    if a.net_responder:
        extras.append("net-responder")
    if a.cmdline is not None:
        extras.append(f"cmdline '{a.cmdline}'")
    print(f"Created: {a.out} (GPT + ESP: BOOTX64.EFI, harland/kernel.elf, "
          f"harland/initramfs.tar, {', '.join(extras)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
