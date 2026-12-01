#!/usr/bin/env python3
"""The ESP image tool reads and updates a stick in place (AGAST #5452).

harland's loader writes \\harland-boot.log to the boot ESP, and the laptop boot
test must read that file back off the produced image and add a fault marker to
a copy of it. projects/harland/inventory/esp_image.py already builds an image
and lifts every file back out (extract); these pin the two thin operations the
test needs on top of that:

  * `read IMG PATH` prints one file's bytes and fails (exit 1) when it is not
    on the ESP, so a shell test can `... read "$img" harland-boot.log`;
  * `put IMG DEST SRC` adds or replaces one file, keeping every other file,
    the FAT volume label and the image size, so the test can take the built
    laptop.img, put a `harland/fault-kernel-reserve` marker on it and boot it
    into the deliberately-failed path.

Run with:
    python3 -m pytest projects/ritz/tools/test_harland_esp_image.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
INVENTORY = REPO / "projects" / "harland" / "inventory"
sys.path.insert(0, str(INVENTORY))

import esp_image  # noqa: E402

# FAT32 needs >= 65525 clusters; at 512-byte clusters that is ~34 MiB.
SIZE_MIB = 36


def _builder(out: Path, files: dict[str, bytes], label: str = "RITZBOOT") -> Path:
    esp_image.build_image(out, files, size_mib=SIZE_MIB,
                          label=esp_image._label_bytes(label))
    return out


@pytest.fixture
def image(tmp_path: Path) -> Path:
    return _builder(tmp_path / "stick.img", {
        "EFI/BOOT/BOOTX64.EFI": b"MZ-loader",
        "harland/kernel.elf": b"\x7fELF-kernel",
        "harland/initramfs.tar": b"tar-bytes-here",
    })


def test_read_prints_one_files_bytes(image, capsysbinary):
    rc = esp_image.main(["read", str(image), "harland/kernel.elf"])
    captured = capsysbinary.readouterr()
    assert rc == 0
    assert captured.out == b"\x7fELF-kernel"


def test_read_of_a_missing_file_exits_nonzero(image, capsys):
    assert esp_image.main(["read", str(image), "harland-boot.log"]) == 1
    assert "harland-boot.log" in capsys.readouterr().err


def test_put_adds_a_file_and_keeps_the_others(image, tmp_path, capsys):
    marker = tmp_path / "empty"
    marker.write_bytes(b"")
    assert esp_image.main(["put", str(image), "harland/fault-kernel-reserve", str(marker)]) == 0

    files = esp_image.read_files(image)
    assert files["harland/fault-kernel-reserve"] == b""
    assert files["EFI/BOOT/BOOTX64.EFI"] == b"MZ-loader"
    assert files["harland/kernel.elf"] == b"\x7fELF-kernel"
    assert files["harland/initramfs.tar"] == b"tar-bytes-here"


def test_put_replaces_a_file_and_keeps_the_label_and_size(image, tmp_path):
    before = image.stat().st_size
    label_before = esp_image.partition_bytes(image)[71:82]
    new = tmp_path / "log"
    new.write_bytes(b"=== boot @0 ===\nfatal: reserve\n")
    assert esp_image.main(["put", str(image), "harland-boot.log", str(new)]) == 0

    files = esp_image.read_files(image)
    assert files["harland-boot.log"].startswith(b"=== boot @0 ===")
    assert image.stat().st_size == before, "put rewrites in place, same image size"
    assert esp_image.partition_bytes(image)[71:82] == label_before, "volume label survives"
