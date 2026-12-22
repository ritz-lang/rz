"""The Acer laptop boot stick target and its QEMU rehearsal (AGAST #5294).

`make -C projects/harland laptop-img` runs tools/build_laptop_image.sh, which
puts the UEFI loader, the kernel, the initramfs (rzsh, ls, rz) and the boot
command line `-- mode=shell` on a GPT + FAT32 ESP; `make test-laptop` boots that exact image as the Acer will.
`make laptop-prism-img` builds the same stick with LAPTOP_MODE=prism: the
command line `-- mode=prism-session`, the v1 desktop's art in the initramfs
and the loader's splash on the ESP (AGAST #6308); `make test-laptop-prism`
logs in to that desktop on the Acer machine.
The rehearsal itself needs QEMU and a full OS build, so its real proof is the
make target; these tests pin the wiring and assemble the image against a fake
OS layer, with no QEMU or compiler.
"""

import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

HARLAND = Path(__file__).resolve().parents[3] / "harland"

pytestmark = pytest.mark.unit


def _load_esp_image(path):
    spec = importlib.util.spec_from_file_location("laptop_esp_image", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_makefile_has_the_laptop_targets_and_lists_them():
    mk = (HARLAND / "Makefile").read_text()
    assert "\nlaptop-img:\n" in mk
    assert "\ntest-laptop:\n" in mk
    assert "tools/build_laptop_image.sh" in mk
    assert "tools/test_laptop_boot.sh" in mk
    help_text = mk.split("help:", 1)[1]
    assert "laptop-img" in help_text and "test-laptop" in help_text


def test_the_rehearsal_boots_the_image_file_with_the_acer_machine():
    script = (HARLAND / "tools/test_laptop_boot.sh").read_text()
    # The exact image, not a vvfat directory.
    assert "file=\"$IMAGE\"" in script
    assert "fat:rw:" not in script
    # The Acer: q35 with no PS/2, 8 threads, AMD-Vi, a USB keyboard, no COM1.
    for flag in ("-machine q35,i8042=off", "-smp 8", "amd-iommu,intremap=on,xtsup=on",
                 "-device usb-kbd", "-serial none"):
        assert flag in script, flag
    # The commands Aaron types, and the framebuffer check over QMP.
    assert "fbcon_screen.py" in script
    assert "'l s spc slash ret'" in script
    assert "'e c h o spc h i ret'" in script


@pytest.mark.integration
def test_make_laptop_img_leaves_the_size_to_the_files():
    env = {k: v for k, v in os.environ.items() if k != "LAPTOP_MIB"}
    r = subprocess.run(["make", "-n", "-C", str(HARLAND), "laptop-img"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    build = [line.split() for line in r.stdout.splitlines() if "build_laptop_image.sh" in line]
    assert [len(words) for words in build] == [3], "bash, the script and the image: no size"


def test_the_keyboardless_rehearsal_has_no_keyboard_and_reads_the_stick_back():
    mk = (HARLAND / "Makefile").read_text()
    assert "\ntest-laptop-klog:\n" in mk
    assert "test-laptop-klog" in mk.split("help:", 1)[1]
    script = (HARLAND / "tools/test_laptop_klog_boot.sh").read_text()
    assert "-machine q35,i8042=off" in script and "-serial none" in script
    assert "-device usb-kbd" not in script
    assert "harland/kernel.log" in script


def _fake_tree(tmp_path):
    root = tmp_path / "repo"
    tools = root / "projects" / "harland" / "tools"
    inv = root / "projects" / "harland" / "inventory"
    tools.mkdir(parents=True)
    inv.mkdir(parents=True)
    for f in ("build_laptop_image.sh", "mkinitramfs.py"):
        shutil.copy(HARLAND / "tools" / f, tools / f)
    # mkinitramfs.py names the image's version (INDIUM_VERSION here: no git).
    (root / "projects" / "indium" / "tools").mkdir(parents=True)
    shutil.copy(HARLAND.parent / "indium" / "tools" / "indium_version.py",
                root / "projects" / "indium" / "tools" / "indium_version.py")
    esp_path = inv / "esp_image.py"
    shutil.copy(HARLAND / "inventory" / "esp_image.py", esp_path)
    # A fake OS layer: what build_os.sh stages in out/<compiler>/<profile>/.
    (tools / "os_out.sh").write_text(
        'HARLAND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"\n'
        'OUT_DIR="$HARLAND_DIR/out"\n'
        'KERNEL_ELF="$OUT_DIR/harland.elf"\n'
        'LOADER_EFI="$OUT_DIR/BOOTX64.EFI"\n'
        'INITRAMFS_BIN="$OUT_DIR/initramfs"\n'
        'INITRAMFS_TEST="$OUT_DIR/initramfs-test"\n'
        'os_out_build() { :; }\n')
    out = root / "projects" / "harland" / "out"
    (out / "initramfs").mkdir(parents=True)
    (out / "harland.elf").write_bytes(b"\x7fELF-kernel")
    (out / "BOOTX64.EFI").write_bytes(b"MZ-loader")
    # The ELFs the build script insists on, read from the script itself so this
    # test does not name the OS packages (ritz0_scope.py's NEVER_READ set).
    script = (HARLAND / "tools" / "build_laptop_image.sh").read_text()
    required = re.findall(r'"\$INITRAMFS_BIN/([A-Za-z0-9_]+)\.elf"', script)
    assert required, "build_laptop_image.sh names the ELFs it requires"
    for name in required:
        (out / "initramfs" / f"{name}.elf").write_bytes(b"ELF-" + name.encode())
    return tools, esp_path, required


@pytest.mark.integration
def test_build_laptop_image_assembles_the_esp(tmp_path):
    tools, esp_path, required = _fake_tree(tmp_path)
    img = tmp_path / "laptop.img"
    r = subprocess.run(["bash", str(tools / "build_laptop_image.sh"), str(img), "48"],
                       capture_output=True, text=True,
                       env={**os.environ, "INDIUM_VERSION": "1.0.0-dev+0123456789ab"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert str(img) in r.stdout and "bytes" in r.stdout

    files = _load_esp_image(esp_path).read_files(img)
    assert files["EFI/BOOT/BOOTX64.EFI"] == b"MZ-loader"
    assert files["harland/kernel.elf"] == b"\x7fELF-kernel"
    assert "README.TXT" not in files, "the laptop stick carries no inventory README"
    # The kernel's log: the marker that asks for it, and a file that holds the
    # whole ring, since the kernel never grows it.
    ring = re.search(r"^pub const RING_BUFFER_SIZE: u64 = (\d+)$",
                     (HARLAND / "kernel/src/klog.ritz").read_text(), re.M)
    assert "harland/kernel-log" in files
    assert files["harland/kernel.log"] == bytes(int(ring.group(1)))
    with tarfile.open(fileobj=io.BytesIO(files["harland/initramfs.tar"])) as tar:
        names = set(tar.getnames())
    assert "./bin/init" in names, "the default init is /bin/init"
    # Init's mode is the boot command line's: the stick boots to rzsh.
    assert files["harland/cmdline"] == b"-- mode=shell\n"
    for name in required:
        assert f"./bin/{name}" in names, name


# The Prism stick (LAPTOP_MODE=prism, `make laptop-prism-img`): the same ESP
# with the v1 desktop's art in the initramfs, the loader's boot splash on the
# ESP and the command line init reads as the desktop.

INDIUM = HARLAND.parent / "indium"


def test_the_makefile_has_the_prism_stick_targets_and_lists_them():
    mk = (HARLAND / "Makefile").read_text()
    assert "\nlaptop-prism-img:\n" in mk
    assert "\ntest-laptop-prism:\n" in mk
    assert "LAPTOP_MODE=prism" in mk
    assert "tools/test_laptop_prism_boot.sh" in mk
    help_text = mk.split("help:", 1)[1]
    assert "laptop-prism-img" in help_text and "test-laptop-prism" in help_text


def test_the_prism_rehearsal_boots_the_image_on_the_acer_machine_into_the_desktop():
    script = (HARLAND / "tools/test_laptop_prism_boot.sh").read_text()
    assert "LAPTOP_MODE=prism" in script
    assert "file=\"$IMAGE\"" in script
    assert "fat:rw:" not in script
    # The Acer as test_laptop_boot.sh rehearses it, on the GOP alone: its
    # Radeon has no driver, so the session draws on the firmware's frame.
    for flag in ("-machine q35,i8042=off", "-smp 8", "-device usb-kbd",
                 "-serial none", "-device VGA,edid=on"):
        assert flag in script, flag
    assert "virtio-gpu" not in script
    # The v1 session's harness, on its short laptop scenario.
    assert "prism_session.py" in script and "--laptop" in script


def _fake_prism_tree(tmp_path):
    """_fake_tree plus the art tools and assets the Prism stick converts."""
    tools, esp_path, required = _fake_tree(tmp_path)
    root = tools.parents[2]
    itools = root / "projects" / "indium" / "tools"
    for f in ("prism_art.py", "splash_art.py"):
        shutil.copy(INDIUM / "tools" / f, itools / f)
    for f in ("splash_screen.py", "fbcon_screen.py"):
        shutil.copy(HARLAND / "tools" / f, tools / f)
    (root / "projects" / "harland" / "boot_abi" / "src").mkdir(parents=True)
    shutil.copy(HARLAND / "boot_abi" / "src" / "splash.ritz",
                root / "projects" / "harland" / "boot_abi" / "src" / "splash.ritz")
    shutil.copytree(INDIUM / "assets", root / "projects" / "indium" / "assets")
    return tools, esp_path, required


@pytest.mark.integration
def test_build_laptop_image_prism_mode_ships_the_desktop(tmp_path):
    tools, esp_path, required = _fake_prism_tree(tmp_path)
    assert "prism_session" in required, "the Prism stick insists on the v1 desktop"
    img = tmp_path / "laptop-prism.img"
    r = subprocess.run(["bash", str(tools / "build_laptop_image.sh"), str(img)],
                       capture_output=True, text=True,
                       env={**os.environ, "INDIUM_VERSION": "1.0.0-dev+0123456789ab",
                            "LAPTOP_MODE": "prism"})
    assert r.returncode == 0, r.stdout + r.stderr

    files = _load_esp_image(esp_path).read_files(img)
    # init dispatches on the word the laptop image boots.
    assert files["harland/cmdline"] == b"-- mode=prism-session\n"
    # The loader's boot splash, every size its table lists.
    splashes = sorted(n for n in files if re.fullmatch(r"harland/splash-\d+\.xrgb", n))
    assert splashes, sorted(files)
    with tarfile.open(fileobj=io.BytesIO(files["harland/initramfs.tar"])) as tar:
        names = set(tar.getnames())
        wallpaper = tar.extractfile("./usr/share/indium/indium-wallpaper.png").read()
        splash = tar.extractfile("./usr/share/indium/indium.xrgb").read()
    assert "./bin/init" in names
    assert "./bin/prism_session" in names
    assert wallpaper == (INDIUM / "assets" / "indium-wallpaper.png").read_bytes()
    assert len(splash) > 8, "the session's splash is the decoded art"


@pytest.mark.integration
def test_build_laptop_image_refuses_an_unknown_mode(tmp_path):
    tools, _, _ = _fake_tree(tmp_path)
    r = subprocess.run(["bash", str(tools / "build_laptop_image.sh"), str(tmp_path / "x.img")],
                       capture_output=True, text=True,
                       env={**os.environ, "LAPTOP_MODE": "kiosk"})
    assert r.returncode == 3, r.stdout + r.stderr
    assert "LAPTOP_MODE" in r.stderr
    assert not (tmp_path / "x.img").exists()
