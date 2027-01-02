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

harland/tools/esp_disk.sh boots a directory as such an image. No boot the gate
runs may hand the firmware an initramfs through QEMU's `fat:` directory.

Run with:
    python3 -m pytest projects/ritz/tools/test_harland_esp_image.py -q
"""

from __future__ import annotations

import re
import subprocess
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


def test_read_prints_one_file_and_fails_on_a_missing_one(image, capsysbinary):
    assert esp_image.main(["read", str(image), "harland/kernel.elf"]) == 0
    assert capsysbinary.readouterr().out == b"\x7fELF-kernel"
    assert esp_image.main(["read", str(image), "harland-boot.log"]) == 1
    assert b"harland-boot.log" in capsysbinary.readouterr().err


def test_put_adds_and_replaces_keeping_the_others_the_label_and_size(image, tmp_path):
    before = image.stat().st_size
    label_before = esp_image.partition_bytes(image)[71:82]
    marker = tmp_path / "empty"
    marker.write_bytes(b"")
    assert esp_image.main(["put", str(image), "harland/fault-kernel-reserve", str(marker)]) == 0
    new = tmp_path / "log"
    new.write_bytes(b"=== boot @0 ===\nfatal: reserve\n")
    assert esp_image.main(["put", str(image), "harland-boot.log", str(new)]) == 0
    new.write_bytes(b"=== boot @1 ===\n")
    assert esp_image.main(["put", str(image), "harland-boot.log", str(new)]) == 0

    files = esp_image.read_files(image)
    assert files["harland/fault-kernel-reserve"] == b""
    assert files["harland-boot.log"] == b"=== boot @1 ===\n", "put replaces"
    assert files["EFI/BOOT/BOOTX64.EFI"] == b"MZ-loader"
    assert files["harland/kernel.elf"] == b"\x7fELF-kernel"
    assert files["harland/initramfs.tar"] == b"tar-bytes-here"
    assert image.stat().st_size == before, "put rewrites in place, same image size"
    assert esp_image.partition_bytes(image)[71:82] == label_before, "volume label survives"


MIB = 1024 * 1024


def test_build_without_a_size_fits_the_files_with_room_for_the_log(tmp_path):
    # The laptop stick's initramfs (the whole OS /bin) outgrew the old fixed
    # 64 MiB image, and `build` failed with "image full" before QEMU started.
    src = tmp_path / "big.tar"
    src.write_bytes(bytes(80 * MIB))
    out = tmp_path / "stick.img"
    assert esp_image.main(["build", str(out), "--no-readme",
                           "--file", f"harland/initramfs.tar={src}"]) == 0
    assert esp_image.read_files(out)["harland/initramfs.tar"] == src.read_bytes()

    files = {"harland/initramfs.tar": src.read_bytes()}
    mib = out.stat().st_size // MIB
    assert esp_image.FREE_MIB >= 1, "the loader's log needs room on the stick"
    assert esp_image.free_bytes(mib, files) >= esp_image.FREE_MIB * MIB
    assert esp_image.free_bytes(mib - 1, files) < esp_image.FREE_MIB * MIB, "smallest fit"

    tiny, small = tmp_path / "tiny.efi", tmp_path / "small.img"
    tiny.write_bytes(b"MZ")
    assert esp_image.main(["build", str(small), "--efi", str(tiny)]) == 0
    assert small.stat().st_size == esp_image.MIN_SIZE_MIB * MIB, "small payloads keep the floor"


def test_build_writes_the_image_without_copies_of_its_payload(tmp_path):
    # The selfbuild boot's ESP carries a ~400 MiB initramfs, and the gate
    # builds three such images at once: building one holds its payload once
    # (the caller's bytes), never an image-sized buffer beside it.
    import tracemalloc
    payload = bytes(48 * MIB)
    files = {"harland/initramfs.tar": payload}
    out = tmp_path / "big.img"
    tracemalloc.start()
    try:
        esp_image.build_image(out, files, size_mib=esp_image.fit_size_mib(files))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 8 * MIB, f"build_image allocated {peak // MIB} MiB for a 48 MiB payload"
    assert esp_image.read_files(out)["harland/initramfs.tar"] == payload


def test_build_dir_puts_a_directory_tree_on_the_esp(tmp_path, capsys):
    """Indium's boot volumes are directories of links: --dir follows them."""
    kernel = tmp_path / "kernel.elf"
    kernel.write_bytes(b"\x7fELF-kernel")
    tree = tmp_path / "volume"
    (tree / "harland").mkdir(parents=True)
    (tree / "harland/kernel.elf").symlink_to(kernel)
    (tree / "harland/splash-1600x900.xrgb").write_bytes(b"pixels")
    (tree / "startup.nsh").write_bytes(b"@echo -off\n")
    out = tmp_path / "volume.img"
    assert esp_image.main(["build", str(out), "--no-readme", "--dir", str(tree)]) == 0
    assert esp_image.read_files(out) == {
        "harland/kernel.elf": b"\x7fELF-kernel",
        "harland/splash-1600x900.xrgb": b"pixels",
        "startup.nsh": b"@echo -off\n",
    }

    # A tree it cannot read whole builds nothing.
    (tree / "dangling").symlink_to(tmp_path / "absent")
    for broken in (tree, tmp_path / "no-such-directory"):
        refused = tmp_path / "refused.img"
        with pytest.raises(SystemExit):
            esp_image.main(["build", str(refused), "--no-readme", "--dir", str(broken)])
        assert f"--dir {broken}: " in capsys.readouterr().err
        assert not refused.exists()


def test_an_explicit_size_too_small_is_refused_with_the_size_needed(tmp_path, capsys):
    src = tmp_path / "big.tar"
    src.write_bytes(bytes(80 * MIB))
    with pytest.raises(SystemExit):
        esp_image.main(["build", str(tmp_path / "s.img"), "--size-mib", "64",
                        "--file", f"harland/initramfs.tar={src}"])
    assert "--size-mib" in capsys.readouterr().err


# --- harland/tools/esp_disk.sh ------------------------------------------------

ESP_DISK_SH = REPO / "projects/harland/tools/esp_disk.sh"


def _esp_disk(*args: str) -> subprocess.CompletedProcess:
    """Source the helper, run `esp_disk ARGS`, print ESP_DISK a word a line."""
    return subprocess.run(
        ["bash", "-uc", '. "$0"; esp_disk "$@" || exit; printf "%s\\n" "${ESP_DISK[@]}"',
         str(ESP_DISK_SH), *args],
        capture_output=True, text=True, timeout=60)


@pytest.mark.integration
def test_esp_disk_boots_a_directory_as_a_fat32_image(tmp_path):
    esp = tmp_path / "esp"
    (esp / "harland").mkdir(parents=True)
    (esp / "harland/kernel.elf").write_bytes(b"\x7fELF-kernel")
    (tmp_path / "image.tar").write_bytes(b"tar-bytes-here")
    (esp / "harland/initramfs.tar").symlink_to(tmp_path / "image.tar")
    drive = ["-drive", f"file={esp}.img,format=raw,if=none,id=esp,snapshot=on"]

    r = _esp_disk(str(esp))
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [*drive, "-device", "virtio-blk-pci,drive=esp,bootindex=0"]
    assert esp_image.read_files(f"{esp}.img") == {
        "harland/kernel.elf": b"\x7fELF-kernel",
        "harland/initramfs.tar": b"tar-bytes-here",
    }

    r = _esp_disk(str(esp), "ide-hd,bus=ide.0")
    assert r.stdout.splitlines() == [*drive, "-device", "ide-hd,bus=ide.0,drive=esp,bootindex=0"]

    r = _esp_disk(str(tmp_path / "missing"))
    assert r.returncode == 1 and r.stdout == ""
    assert "FAIL: building the boot disk" in r.stderr


def test_boots_that_need_a_disk_image_esp_have_one():
    """OVMF reads a 364 MB TAR out of a `fat:` directory in 12-63 s, and out
    of a FAT32 image on virtio-blk in 1-2 s. And QEMU aborts when the loader
    starts its full log over on a `fat:rw:` directory, which one ESP reaches
    at about its 17th boot."""
    workflow = (REPO / ".github/workflows/main.yml").read_text()
    gate = {name: (REPO / name).read_text()
            for name in set(re.findall(r"projects/[\w./-]+\.sh", workflow))
            if (REPO / name).is_file()}
    on_esp = {name for name, text in gate.items() if "harland/initramfs.tar" in text}
    assert {"projects/harland/tools/test_esp_initramfs_boot.sh",
            "projects/indium/tools/test_prism_ping_boot.sh"} <= on_esp
    assert sorted(name for name in on_esp if "fat:rw" in gate[name]) == []
    for script in ("test_g2_powercut_boot.sh", "test_intent_log_boot.sh"):
        text = (REPO / "projects/harland/tools" / script).read_text()
        assert "fat:" not in text and '"${ESP_DISK[@]}"' in text, script
