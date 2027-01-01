"""The Acer laptop boot stick target and its QEMU rehearsal (AGAST #5294).

`make -C projects/harland laptop-img` runs tools/build_laptop_image.sh, which
puts the UEFI loader, the kernel, the Indium image and the boot command line
Indium's `-- mode=shell` on a GPT + FAT32 ESP; `make test-laptop` boots that exact
image as the Acer will. `make laptop-prism-img` builds the same stick with
LAPTOP_MODE=prism: `make prism`'s command line and the loader's
splash on the ESP (AGAST #6308); `make test-laptop-prism` logs in to that
desktop on the Acer machine.
The rehearsal itself needs QEMU and a full OS build, so its real proof is the
make target; these tests pin the wiring and assemble the image against a fake
OS layer, with no QEMU or compiler.
"""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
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
    assert "'l s spc slash s r c slash r z ret'" in script
    assert "'e c h o spc h i ret'" in script


@pytest.mark.parametrize("script", ["test_laptop_boot.sh", "test_laptop_klog_boot.sh", "test_laptop_prism_boot.sh"])
def test_the_rehearsals_have_no_network(script):
    # QEMU adds a NIC to a machine that names none; Harland drives none of
    # the Acer's.
    boots = [b for b in (HARLAND / "tools" / script).read_text().split("qemu-system-x86_64 -audio none")[1:]]
    assert boots
    for boot in boots:
        assert "-nic none" in boot.split("-device", 1)[0], script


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


@pytest.mark.integration
def test_indium_names_the_stick_s_tar_and_boot_lines():
    # The fake Indium below stands in for these: the tar without the root
    # pool, and each mode's boot line, which carries no root= of its own.
    indium = HARLAND.parent / "indium"
    mk = (indium / "Makefile").read_text()
    assert "\nINDIUM_TAR = $(BUILD_DIR)/indium-initramfs.tar\n" in mk
    assert "\nBOOT_SPLASH_STAMP = $(BOOT_SPLASH_DIR)/.stamp\n" in mk
    for mode, word in (("shell", "mode=shell"), ("prism", "mode=prism")):
        r = subprocess.run(["make", "-s", "--no-print-directory", "-C", str(indium), f"print-{mode}-cmdline"],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        line = r.stdout.strip()
        assert f"-- {word}" in line and "root=" not in line, line


def _fake_tree(tmp_path):
    root = tmp_path / "repo"
    tools = root / "projects" / "harland" / "tools"
    inv = root / "projects" / "harland" / "inventory"
    tools.mkdir(parents=True)
    inv.mkdir(parents=True)
    shutil.copy(HARLAND / "tools" / "build_laptop_image.sh", tools / "build_laptop_image.sh")
    # A fake Indium: the image's tar and the loader's splash, from the OS layer
    # it is given, each recording that layer, and each mode's boot line.
    # `image` also packs the root pool, which the stick does not boot.
    (root / "projects" / "indium").mkdir(parents=True)
    (root / "projects" / "indium" / "Makefile").write_text(
        "image:\n"
        "\t@echo 'the stick packs no root pool' >&2; exit 1\n"
        "$(BUILD_DIR)/indium-initramfs.tar:\n"
        "\t@mkdir -p $(@D)\n"
        "\t@echo 'indium image of $(OS_LAYER)' > $@\n"
        "$(BUILD_DIR)/art/boot-splash/.stamp:\n"
        "\t@mkdir -p $(@D)\n"
        "\t@echo splash > $(@D)/splash-1080.xrgb\n"
        "\t@touch $@\n"
        "print-shell-cmdline:\n"
        "\t@echo '-- mode=shell from-indium'\n"
        "print-prism-cmdline:\n"
        "\t@echo 'quiet -- mode=prism from-indium'\n")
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
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert str(img) in r.stdout and "bytes" in r.stdout

    files = _load_esp_image(esp_path).read_files(img)
    assert files["EFI/BOOT/BOOTX64.EFI"] == b"MZ-loader"
    assert files["harland/kernel.elf"] == b"\x7fELF-kernel"
    assert "README.TXT" not in files, "the laptop stick carries no inventory README"
    # The kernel's log: the marker that asks for it, and a file that holds the
    # whole ring of a laptop: only a machine with many CPUs grows it.
    ring = re.search(r"^pub const RING_BUFFER_SIZE: u64 = (\d+)$",
                     (HARLAND / "kernel/src/klog.ritz").read_text(), re.M)
    assert "harland/kernel-log" in files
    assert files["harland/kernel.log"] == bytes(int(ring.group(1)))
    # Indium's image of the staged OS layer, byte for byte.
    assert files["harland/initramfs.tar"] == f"indium image of {tools.parent / 'out'}\n".encode()
    # Init's mode is the boot command line's: the stick boots to rzsh.
    assert files["harland/cmdline"] == b"-- mode=shell from-indium\n"
    assert not [n for n in files if "splash" in n], "a splash would hide the loader's stage ladder"


# The Prism stick (LAPTOP_MODE=prism, `make laptop-prism-img`): the same ESP
# with the loader's boot splash and the command line init reads as the desktop.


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


@pytest.mark.integration
def test_build_laptop_image_prism_mode_ships_the_desktop(tmp_path):
    tools, esp_path, required = _fake_tree(tmp_path)
    assert "prism_session" in required, "the Prism stick insists on the v1 desktop"
    img = tmp_path / "laptop-prism.img"
    r = subprocess.run(["bash", str(tools / "build_laptop_image.sh"), str(img)],
                       capture_output=True, text=True, env={**os.environ, "LAPTOP_MODE": "prism"})
    assert r.returncode == 0, r.stdout + r.stderr

    files = _load_esp_image(esp_path).read_files(img)
    # `make prism`'s own line, not a second copy of it.
    assert files["harland/cmdline"] == b"quiet -- mode=prism from-indium\n"
    assert files["harland/splash-1080.xrgb"] == b"splash\n"
    assert files["harland/initramfs.tar"].startswith(b"indium image of ")


@pytest.mark.integration
def test_build_laptop_image_refuses_an_unknown_mode(tmp_path):
    tools, _, _ = _fake_tree(tmp_path)
    r = subprocess.run(["bash", str(tools / "build_laptop_image.sh"), str(tmp_path / "x.img")],
                       capture_output=True, text=True,
                       env={**os.environ, "LAPTOP_MODE": "kiosk"})
    assert r.returncode == 3, r.stdout + r.stderr
    assert "LAPTOP_MODE" in r.stderr
    assert not (tmp_path / "x.img").exists()
