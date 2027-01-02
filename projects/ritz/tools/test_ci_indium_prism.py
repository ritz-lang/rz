#!/usr/bin/env python3
"""CI and the Makefile: `make -C projects/indium prism` boots into Prism
with a display and no serial console (AGAST #5115).

What the ticket asks for, and what these pin:

  * projects/indium/Makefile's `prism` target boots the translating machine
    (#5086: q35, intel-iommu, NET_DEV, so netd still starts), a real QEMU
    display (QEMU_DISPLAY overridable, never forced to `-display none`) and
    NO serial device (`-serial none`): the kernel then takes its no-COM1
    path (framebuffer console) and does no byte-at-a-time COM1 port writes,
    each a VM exit. PRISM_LOG=1 routes COM1 to a host file for debugging,
    still never to stdio.
  * the `prism` target boots the devices test_prism_boot.sh's machine
    boots, the virtio keyboard the gate types its login into included
    (AGAST #5650): the window a person types into is the machine the gate
    proved, not QEMU's bare PS/2 keyboard.
  * the image is the one Indium image `make shell` boots too
    (docs/DISTRIBUTION.md section 7): prism's boot volume links it and says
    `quiet -- mode=prism` in harland/cmdline (`quiet` keeps the loader's splash, which only this volume carries), and indium's /bin/init, reading that at /sys/boot/cmdline, takes
    its Prism mode
    (projects/indium/src/init_modes.ritz): it starts the Prism session
    (/bin/prism_session) and does not itself start a shell. prism_demo and
    hello_gfx stay staged; hello_gfx stays a Tier-1 fixture in /test (AGAST
    #5092).
  * projects/indium/tools/test_prism_boot.sh boots the image headless and
    reads the session back from QMP screendumps
    (projects/indium/tools/prism_session.py): splash, login for harland,
    then a terminal that runs echo, then /bin/prism_demo, whose frame owns
    the screen until the next key (AGAST #5444). init starts the session
    and runs no other program: rz, ssh, scp, ssh-keygen, deckard and grab are in
    the initramfs, the shell runs their help, and the serial-file boot's log
    carries none of their output.
  * the boot's GOP mode is 1600x900 (AGAST #5459): QEMU advertises it in
    the VGA device's EDID, OVMF selects it before the loader, and the boot
    driver refuses a screendump under 1400x900. GOP_WIDTH/GOP_HEIGHT are
    Make variables, so a person or a test can raise the mode.
  * the gate runs that boot, with a timeout, consuming the one OS build in
    out/<compiler>/<profile>/ (AGAST #5062) and uploading its screenshot.

The paths below are spelled out so smoke-plan.sh maps a diff that touches
projects/indium/Makefile, projects/indium/src/init_modes.ritz,
projects/indium/tools/indium_build.py, projects/indium/ritz.toml,
projects/indium/tools/test_prism_boot.sh,
projects/indium/tools/test_prism_ping_boot.sh,
projects/indium/tools/prism_frame.py or
projects/indium/tools/prism_session.py to ci:test_ci_indium_prism.py.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_indium_prism.py -q
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402
from case_table import assert_rows  # noqa: E402

REPO = ci_local.REPO_ROOT
PROJECTS = REPO / "projects"
INDIUM = PROJECTS / "indium"
sys.path.insert(0, str(INDIUM / "tools"))
import indium_build  # noqa: E402

MAKEFILE = INDIUM / "Makefile"
INIT = INDIUM / "src" / "init_modes.ritz"
# mode=prism-v2's split session, which init_modes.ritz's helpers start.
INIT_SPLIT = INDIUM / "src" / "init_split.ritz"


def _init_text() -> str:
    """init's mode modules: the shared helpers and simple modes, then the
    split session."""
    return INIT.read_text() + "\n" + INIT_SPLIT.read_text()


BOOT_SCRIPT = INDIUM / "tools" / "test_prism_boot.sh"
HDA_QEMU = INDIUM.parent / "harland" / "tools" / "hda_qemu.sh"
FRAME_TOOL = INDIUM / "tools" / "prism_frame.py"
README = INDIUM / "README.md"
WORKFLOW = ci_local.WORKFLOW

# The translating machine's one device line, the same pins
# test_ci_indium_run.py keeps for the other hand-run targets.
NET_DEV = ("virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,"
           "rx_queue_size=1024,iommu_platform=on")
IOMMU = "-device intel-iommu,intremap=on,eim=on"
MACHINE = "-machine q35,kernel-irqchip=split"

# The Prism boot's GOP mode: QEMU advertises it in the display
# device's EDID. The loader walks the firmware's modes and sets the largest
# direct-colour one within 1920x1080, and the session draws
# its font 1:1 at that size. The boot asks for 1600x900 and the driver
# refuses anything under 1400x900.
GOP_WIDTH = 1600
GOP_HEIGHT = 900
GOP_MIN_WIDTH = 1400
GOP_MIN_HEIGHT = 900
# `make prism`'s display: a 2D virtio-gpu at the GOP mode, so
# the window resizes the guest live, beside no std VGA. GPU=vga is the
# GOP-only fallback, GPU=venus the vulkan stage's Venus device.
VGPU_DEV = f"virtio-gpu-pci,edid=on,xres={GOP_WIDTH},yres={GOP_HEIGHT},hostmem=256M"
VGA_DEV = f"VGA,edid=on,xres={GOP_WIDTH},yres={GOP_HEIGHT}"
VENUS_DEV = ("virtio-gpu-gl-pci,edid=on,xres=1920,yres=1080,blob=on,"
             "hostmem=1024M,venus=on")
# The keyboard the display server reads key events from: the one the gate's
# Prism boot types its login into. `romfile=` keeps OVMF from scanning it.
KEYBOARD_DEV = "virtio-keyboard-pci,romfile="

BOOT_SCRIPT_PATH = "projects/indium/tools/test_prism_boot.sh"


def _make(target: str, *, dry_run: bool = True, force: bool = False,
          extra: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
    cmd = ["make", "--no-print-directory", "-C", str(INDIUM)]
    if dry_run:
        cmd.append("-n")
    if force:
        cmd.append("-B")
    cmd += [target, "OVMF_CODE=/x/OVMF_CODE.fd", "QEMU_DISPLAY="]
    cmd += list(extra)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180)


def _qemu_line(recipe: str) -> str:
    """The QEMU command in a `make -n` recipe, joined across continuations."""
    lines = recipe.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln.lstrip().startswith("qemu-system-x86_64")]
    assert len(starts) == 1, f"expected one QEMU command, found {len(starts)}:\n{recipe}"
    i = starts[0]
    parts = [lines[i]]
    while parts[-1].rstrip().endswith("\\"):
        i += 1
        parts.append(lines[i])
    return " ".join(p.strip().rstrip("\\").strip() for p in parts)


# --------------------------------------------------------------------------
# The Makefile target
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_prism_target_boots_the_translating_machine_on_a_display():
    """AGAST #5115: #5086's machine (netd still starts), and QEMU's default
    display, which QEMU_DISPLAY can override."""
    r = _make("prism")
    assert r.returncode == 0, r.stderr
    qemu = _qemu_line(r.stdout)
    assert MACHINE in qemu, qemu
    assert IOMMU in qemu, qemu
    assert qemu.index("intel-iommu") < qemu.index("virtio-blk-pci"), qemu
    assert f"-device {NET_DEV}" in qemu, qemu
    assert "iommu_platform=on" in qemu and "disable-legacy=on" in qemu
    # Prism's boot volume, not the shell's or the BIOS image.
    assert "file=build/boot/prism.img,format=raw,if=none,id=boot,readonly=on" in qemu, qemu
    assert "build/boot/shell" not in qemu and "indium.iso" not in qemu, qemu
    assert "-cdrom" not in qemu, qemu
    # The GOP mode is the virtio-gpu's EDID, and QEMU's default std VGA
    # is off.
    assert f"-vga none -device {VGPU_DEV}" in qemu, qemu
    assert "-vga std" not in qemu and "VGA," not in qemu, qemu
    # KVM where QEMU starts under it, else TCG: the line runs
    # through tools/prism_qemu.sh, which appends harland's accel.sh choice,
    # and names no accelerator or CPU of its own.
    # Its TCG CPU is harland's SVM CPU with BMI1, so lx has a guest backend.
    assert "./tools/prism_qemu.sh qemu64,+svm,+npt," in r.stdout, r.stdout
    assert "+bmi1" in r.stdout.split("./tools/prism_qemu.sh ")[1].split()[0], r.stdout
    words = qemu.split()
    assert not {"-cpu", "-accel", "-enable-kvm"} & set(words), qemu
    for accel, args in (("kvm", "-accel kvm -cpu host"), ("tcg", "-accel tcg -cpu Haswell-v1")):
        run = subprocess.run(
            ["bash", str(INDIUM / "tools" / "prism_qemu.sh"), "Haswell-v1", "echo", "qemu"],
            capture_output=True, text=True, check=False,
            env={"PATH": "/usr/bin:/bin", "ACCEL": accel},
        )
        assert run.returncode == 0, run.stderr
        assert run.stdout.splitlines()[-1] == f"qemu {args}", run.stdout


def _print_prism_video(*extra: str) -> list[str]:
    """`make print-prism-video`'s words: the display device line `make
    prism` boots with, which test_prism_boot.sh reads too."""
    r = subprocess.run(["make", "-s", "--no-print-directory", "-C", str(INDIUM),
                        "print-prism-video", *extra],
                       capture_output=True, text=True, timeout=60, check=True)
    return r.stdout.split()


def _boot_script_devices() -> list[str]:
    """The `-device` values of test_prism_boot.sh's shared machine, its
    head, `make prism`'s display and its tail
    (`qemu_machine=("${machine_head[@]}" "${VGPU_VIDEO[@]}" ...)`), with the
    script's NIC variable expanded."""
    text = BOOT_SCRIPT.read_text()
    assert ('qemu_machine=("${machine_head[@]}" "${VGPU_VIDEO[@]}" "${machine_tail[@]}")'
            in text), "the shared machine is the head, make prism's display and the tail"
    assert 'read -r -a VGPU_VIDEO <<< "$(prism_video)"' in text, text
    devices = []
    for name in ("machine_head", "machine_tail"):
        start = text.index(f"\n{name}=(")
        block = text[start:text.index("\n)", start)]
        devices += [value.replace("$NIC_DEV", NET_DEV)
                    for value in re.findall(r'-device "([^"]+)"', block)]
        if '"${hda_devices[@]}"' in block:
            # The HD Audio devices come from harland/tools/hda_qemu.sh, the
            # definition `make prism` uses too.
            hda = subprocess.run(["bash", str(HDA_QEMU), "snd0"], capture_output=True,
                                 text=True, check=True).stdout.splitlines()
            devices += [hda[i + 1] for i, w in enumerate(hda) if w == "-device"]
    video = _print_prism_video()
    devices += [video[i + 1] for i, w in enumerate(video) if w == "-device"]
    return devices


def _qemu_devices(qemu: str) -> list[str]:
    """The `-device` values of an expanded QEMU command line, in order."""
    return re.findall(r"-device (\S+)", qemu)


@pytest.mark.integration
def test_prism_target_boots_the_devices_the_gate_types_into():
    """AGAST #5650: `make prism` gave QEMU no keyboard device, while the
    gate's Prism boot types its login into `virtio-keyboard-pci`, so the
    window a person types into was not the machine the gate proved. The two
    device lists are one: the same devices, the keyboard included, apart
    from how the boot volume is attached (a virtio-blk disk here, the
    script's default drive there), the root pool, which the script attaches
    with tools/root_volume.sh's words, and `make prism`'s persistent /home disk
    (AGAST #6083), which the shared script machine this test compares
    against does not carry — that disk gets its own machine shape
    (`qemu_home`) and its own dedicated boot stage in test_prism_boot.sh.
    Likewise `make prism`'s panda ivshmem window, which only exists beside
    the host's vkrender daemon that target starts."""
    r = _make("prism")
    assert r.returncode == 0, r.stderr
    qemu = _qemu_devices(_qemu_line(r.stdout))
    make_devices = [
        d for d in qemu
        if not d.startswith("virtio-blk-pci,drive=boot")
        and not d.startswith("virtio-blk-pci,drive=root")
        and not d.startswith("virtio-blk-pci,drive=storage")
        and not d.startswith("ivshmem-plain,memdev=panda-mb")
    ]
    script_devices = _boot_script_devices()
    assert KEYBOARD_DEV in script_devices, script_devices
    assert sorted(make_devices) == sorted(script_devices), (make_devices, script_devices)


@pytest.mark.integration
def test_prism_target_machine_takes_gop_mode_and_gpu_parameters():
    """Make variables a person or a test sets reshape `make prism`'s machine.
    AGAST #5459: the boot asks for a 1600x900 frame, and GOP_WIDTH and
    GOP_HEIGHT raise it. AGAST #5961: the default machine's display is a 2D
    virtio-gpu at that mode, and GPU=vga is the std VGA, the GOP-only
    fallback. AGAST #6352: neither is Venus, so `vulkan-samples sweep` typed
    in its terminal gets the kernel's ENODEV. GPU=venus boots the gate's
    Venus device in their place and a GL window, which a virtio-gpu-gl
    device needs.
    QEMU_DISPLAY still overrides the window. Guest RAM is not fd-backed:
    with a memfd behind it, QEMU 10.2.1 crashes freeing a blob that was
    unmapped (cpr_delete_fd on the blob's nameless region), which the kernel
    does for every GPU process that exits."""
    r = _make("prism")
    assert r.returncode == 0, r.stderr
    plain = _qemu_line(r.stdout)
    assert f"xres={GOP_WIDTH}" in plain and f"yres={GOP_HEIGHT}" in plain, plain
    assert GOP_WIDTH >= GOP_MIN_WIDTH and GOP_HEIGHT >= GOP_MIN_HEIGHT
    assert f"-vga none -device {VGPU_DEV}" in plain and "venus" not in plain, plain
    assert "-display" not in plain, plain
    wide = _make("prism", extra=("GOP_WIDTH=1920", "GOP_HEIGHT=1080"))
    assert wide.returncode == 0, wide.stderr
    assert "xres=1920,yres=1080" in _qemu_line(wide.stdout)
    vga = _make("prism", extra=("GPU=vga",))
    assert vga.returncode == 0, vga.stderr
    vga_qemu = _qemu_line(vga.stdout)
    assert f"-device {VGA_DEV}" in vga_qemu, vga_qemu
    assert "virtio-gpu" not in vga_qemu and "-vga none" not in vga_qemu, vga_qemu
    assert "-display" not in vga_qemu, vga_qemu
    venus = _make("prism", extra=("GPU=venus",))
    assert venus.returncode == 0, venus.stderr
    qemu = _qemu_line(venus.stdout)
    assert f"-vga none -device {VENUS_DEV}" in qemu, qemu
    assert VGPU_DEV not in qemu and VGA_DEV not in qemu, qemu
    assert "memory-backend-memfd" not in qemu, qemu
    assert "memory-backend-memfd" not in BOOT_SCRIPT.read_text(), "the vulkan stage's machine"
    assert "-display gtk,gl=on" in qemu, qemu
    headless = _make("prism", extra=("GPU=venus", "QEMU_DISPLAY=-display egl-headless"))
    headless_qemu = _qemu_line(headless.stdout)
    assert "-display egl-headless" in headless_qemu, headless_qemu
    assert "gl=on" not in headless_qemu, headless_qemu
    bad = _make("prism", extra=("GPU=virgl",))
    assert bad.returncode != 0 and "GPU=virgl" in bad.stderr, bad.stderr


@pytest.mark.integration
def test_prism_target_has_no_serial_console():
    """AGAST #5115: the console goes to the screen, never to COM1/stdio."""
    r = _make("prism")
    assert r.returncode == 0, r.stderr
    qemu = _qemu_line(r.stdout)
    assert "-serial none" in qemu, qemu
    assert "mon:stdio" not in qemu, qemu
    assert "stdio" not in qemu, qemu
    assert "-display none" not in qemu, qemu


@pytest.mark.integration
def test_prism_log_routes_serial_to_a_file_and_never_stdio():
    """AGAST #5115: PRISM_LOG=1 keeps a COM1 transcript for debugging."""
    r = _make("prism", extra=("PRISM_LOG=1",))
    assert r.returncode == 0, r.stderr
    qemu = _qemu_line(r.stdout)
    assert "-serial file:build/prism-serial.log" in qemu, qemu
    assert "-serial none" not in qemu, qemu
    assert "stdio" not in qemu, qemu


@pytest.mark.integration
def test_prism_boots_the_one_image_in_prism_mode():
    """The prism boot volume links the one root pool, whose image installs no
    init of its own, and its command line chooses Prism mode."""
    r = _make("build/boot/prism", force=True)
    assert r.returncode == 0, r.stderr
    assert "ln -sfr build/system.goliath build/boot/prism.goliath" in r.stdout, r.stdout
    assert ("cmdline build/boot/prism.goliath 'quiet -- mode=prism' "
            "> build/boot/prism/harland/cmdline") in r.stdout, r.stdout
    assert "ln -sfr build/art/boot-splash/splash-*.xrgb build/boot/prism/harland/" in r.stdout, r.stdout
    assert "--init" not in r.stdout, r.stdout
    assert "prism-initramfs.tar" not in r.stdout, r.stdout


@pytest.mark.unit
def test_the_panda_boot_reads_its_assets_from_the_shipped_src_layer():
    """/bin/panda opens its assets under /src/rz. The boot packs the layer
    every image ships, so an asset src.exclude drops fails it; packing the
    assets from the checkout would hide that."""
    script = BOOT_SCRIPT.read_text()
    stage = script[script.index("stage_panda() {"):script.index("# steven from the terminal:")]
    assert 'src_layer.py" stage' in stage and '--layer "$WORK/panda-src/src.tar"' in stage, stage
    assert "panic-panda/assets" not in stage and "PANDA_ASSETS" not in script, stage
    assert 'image_volume "$PANDA_ESP" "$PRISM_CMDLINE" --layer' in stage, stage
    assert 'on_volume "$PANDA_ESP" "${qemu_machine[@]}"\nqemu_panda=("${ON_VOLUME[@]}")\n' in script


@pytest.mark.integration
def test_every_mode_boots_one_image_from_a_disk_image():
    """docs/DISTRIBUTION.md section 7.2: the modes differ in their command
    line, never in the image, which each boots as the one root pool. The new
    ESP image replaces the old by rename, so a guest booted from the old one
    keeps it."""
    for mode, line in (("shell", "-- mode=shell"), ("prism", "quiet -- mode=prism"),
                       ("unlock", "-- mode=unlock")):
        volume = f"build/boot/{mode}"
        r = _make(volume, force=True)
        assert r.returncode == 0, r.stderr
        out = r.stdout
        assert f"ln -sfr build/system.goliath {volume}.goliath" in out, out
        cmdline = f"cmdline {volume}.goliath '{line}' > {volume}/harland/cmdline"
        pack = (f"inventory/esp_image.py build {volume}.img.new --no-readme --label HARLAND "
                f"--dir {volume}")
        assert cmdline in out and pack in out, out
        assert out.index(cmdline) < out.index(pack), out
        assert f"mv -f {volume}.img.new {volume}.img" in out, out
    assert "fat:" not in (INDIUM / "Makefile").read_text()


# --------------------------------------------------------------------------
# Prism mode: the session, not a shell of its own; prism_demo stays in /bin
# --------------------------------------------------------------------------


def _init_fn(signature: str) -> str:
    """The init_modes.ritz function starting at `signature`, up to the next
    top-level item."""
    text = _init_text()
    start = text.index(signature)
    end = text.find("\n# ", start)
    return text[start:end if end != -1 else len(text)]


def _prism_mode() -> str:
    """init_modes.ritz's prism_mode: what `make prism` boots."""
    return _init_fn("pub fn prism_mode(")


def _prism_v2_mode() -> str:
    """init_modes.ritz's prism_v2_mode: the split session."""
    return _init_fn("pub fn prism_v2_mode(")


@pytest.mark.unit
def test_make_prism_boots_the_v1_desktop_until_the_split_session_has_a_wm():
    """AGAST #5722, #5723: the split session is one fullscreen prismterm with
    no window manager (M3 is pending), so `make prism` lost the wallpaper,
    the tiled terminal and every ALT chord. mode=prism runs the v1 desktop,
    and the split session is mode=prism-v2 until it reaches parity."""
    source = _prism_mode()
    assert "run_session(@&steps, svcd)" in source, source
    assert "run_split_session(" not in source, source
    assert "svcd.tend_forever()" in source, source
    makefile = MAKEFILE.read_text()
    assert "CMDLINE_prism ?= quiet -- mode=prism\n" in makefile, "make prism boots mode=prism"
    boot_mode = (INDIUM / "src" / "boot_mode.ritz").read_text()
    assert 'name.eq("prism") or name.eq("prism-session")' in boot_mode, boot_mode
    assert 'name.eq("prism-v2")' in boot_mode, boot_mode
    init = (INDIUM / "src" / "init.ritz").read_text()
    assert "Prism => DiskMode.Prism.boot(svcd)" in init, init
    assert "PrismV2 => DiskMode.PrismV2(logins, wants_a11y(cmdline)).boot(svcd)" in init, init
    unlock = (INDIUM / "src" / "init_unlock.ritz").read_text()
    assert "Prism => prism_mode(@&self.svcd)" in unlock, unlock
    assert "PrismV2(logins, a11y) => prism_v2_mode(@logins, a11y, @&self.svcd)" in unlock, unlock


@pytest.mark.unit
def test_init_prism_v2_starts_the_split_session_and_never_rzsh():
    source = _prism_v2_mode()
    module = _init_text()
    # mode=prism-v2 starts prismd as the broker's display server, then
    # prism-session, and falls back to the v1 session when either is not in
    # the image, fails, or exits.
    assert "run_split_session(" in source, source
    assert '"/bin/prismd", "--broker"' in module, module
    assert '"/bin/prism-session"' in module, module
    assert '"/bin/prismterm"' not in module, "prism-session, not init, starts the terminal"
    assert "run_session(@&steps, svcd)" in source, "the v1 session is the fallback"
    assert '"/bin/prism_session"' in module, module
    # The display server is the one process with the input device and the
    # frame: init seeds its bootstrap DISPLAY and INPUT handles into the
    # spawn, which inherits neither. prismd, the split
    # session's server, gets DISPLAY by an explicit grant instead.
    assert "seed_display" in module, module
    assert ".seed_cap(" in module, module
    assert "SYS_CAP_GRANT" not in module, module
    assert ".grant(" in module, module
    assert "INIT_INPUT_HANDLE" in module, module
    assert "INIT_DISPLAY_HANDLE" in module, module
    assert "start_display_server(" in module, module
    # A Harland process start goes through ritzlib.command's StrView API,
    # command(path, argv) + Child.wait(): no raw sys_spawn /
    # sys_wait at the call site, and no c"" (S-TEXT-1).
    assert "import ritzlib.command" in module, module
    assert "command(" in module and ".spawn()" in module, module
    assert ".wait()" in module, module
    assert "sys_spawn" not in module and "sys_wait" not in module, module
    assert 'c"' not in module, module
    assert "/bin/rzsh" not in source, source
    # It must not exit: init's exit powers the machine off.
    assert "svcd.tend_forever()" in source, source


def _split_session() -> str:
    """init_split.ritz's run_split_on, which starts the split session and
    stays with it, from its signature to the next top-level item."""
    text = _init_text()
    start = text.index("fn run_split_on(")
    end = text.find("\n# ", start)
    return text[start:end if end != -1 else len(text)]


@pytest.mark.unit
def test_init_prism_falls_back_when_the_split_session_fails():
    """AGAST #5651, #5717: a prism-session that exits inside its start-up
    window never gave the user a greeter, and either process exiting later
    ends the split session. Each stops the other, and prism_v2_mode runs the
    v1 session, instead of leaving a dead screen or the boot log."""
    source = _split_session()
    module = _init_text()
    assert "const BROKER_START_WAIT_MS" in module, module
    window = source.find("exit_within(@&broker.child, BROKER_START_WAIT_MS)")
    assert window != -1, "prism-session's start-up window is watched"
    early = source[window:source.find("the split session is up", window)]
    assert "server.child.stop()" in early and "return" in early, early
    assert "supervise(@&server.child, @&broker.child, svcd)" in source, source
    supervise = module[module.index("fn supervise("):]
    supervise = supervise[:supervise.index("\n# ")]
    assert "server.stop()" in supervise and "broker.stop()" in supervise, supervise
    mode = _prism_v2_mode()
    assert mode.index("run_split_session(") < mode.index("run_session(@&steps, svcd)"), mode


@pytest.mark.unit
def test_every_image_has_svcd_start_resolvd():
    """Without resolvd every lookup through the resolver capability fails.
    svcd starts it, beside each mode a user works in (test_boot_mode.ritz)."""
    manifest = tomllib.loads((INDIUM / "services" / "resolvd.toml").read_text())
    assert manifest["exec"] == "/bin/resolvd" and manifest["serves"] == ["resolver"], manifest
    assert manifest.get("enabled", True) and manifest.get("start", "boot") == "boot", manifest


PING_BOOT = INDIUM / "tools" / "test_prism_ping_boot.sh"


@pytest.mark.unit
def test_ping_boot_pings_from_the_desktop_make_prism_boots():
    """AGAST #5722, #5726: the ping boot boots `make prism`'s own command
    line, the v1 desktop, and drives it with the v1 reader; the split
    session's driver would wait for a prismd that mode=prism never starts."""
    text = PING_BOOT.read_text()
    assert "print-prism-cmdline" in text, text
    assert '"-- mode=prism"' not in text, "the line comes from make prism"
    assert '"$SCRIPT_DIR/prism_session.py" watch' in text, text
    assert '--ping "$NAME" "$ANSWER"' in text, text
    assert "prism_m1.py" not in text, text
    m1 = (INDIUM / "tools" / "prism_m1.py").read_text()
    assert 'add_parser("ping"' not in m1, "one ping driver, the desktop's"


@pytest.mark.unit
def test_boot_verdicts_pass_only_what_the_scenario_proves():
    """Each scenario's verdict from the decoded screen, as table rows.

    ping: passes only on a reply from the address the lease's DNS server
    gave; a resolver failure or another address fails. Its grab passes on
    any failure after the lookup (the LAN serves no HTTP) and fails when
    the name did not resolve.

    doom walk: passes only when DOOM's tics kept 35 a second of the time it
    was played, and the player moved what 35 walk tics a second cover in
    the time forward was held, each within 10%."""
    ps = _prism_session()

    reply = "64 bytes from 10.0.2.103: icmp_seq=1 time=0.412 ms"
    failure = "ping: host.test: Temporary failure in name resolution"
    other = "64 bytes from 10.0.2.2: icmp_seq=1 time=0.100 ms"
    ping = [
        (["~> ping -c 1 host.test", reply], (True, reply)),
        (["/> ping -c 1 host.test", failure], (False, failure)),
        ([other], (False, other)),
        (["~/src> ping -c 1 host.test"], None),
    ]
    for lines, want in ping:
        assert ps.ping_verdict(lines, "host.test", "10.0.2.103") == want, lines

    timed_out = "grab: timed out"
    unresolved = "grab: cannot resolve 'host.test': this process has no resolver capability"
    grab_cases = [
        (["~> grab --max-time 3 http://host.test/", timed_out], (True, timed_out)),
        (["/> grab --max-time 3 http://host.test/", unresolved], (False, unresolved)),
        (["~> grab --max-time 3 http://host.test/"], None),
    ]
    for lines, want in grab_cases:
        assert ps.grab_verdict(lines) == want, lines

    walk_s = 1.0
    # A walk tic settles at 25 * 2048 / (1 - 0xE800 / 65536) / 65536 map
    # units, 8.33: vanilla's thrust and friction.
    assert abs(ps.doom_walk_want(42) - 350.0) < 0.01

    def report(ms: int, tics: int, walk_tics: int, dx: int, dy: int, dropped: int = 0) -> list[str]:
        line = (f"doom: played {ms} ms, {tics} tics, dropped {dropped}, "
                f"walked {walk_tics} tics, moved {dx} {dy}")
        return ["~> doom", line, "~>"]

    walks = [
        (report(6000, 210, 42, 350, 0), True, ""),
        (report(6000, 210, 42, -240, -255), True, ""),       # the length, any direction
        (report(6000, 210, 60, 500, 0), True, ""),           # a slow frame held it longer
        (report(6000, 30, 42, 350, 0), False, "tics"),       # one tic a frame at 5 fps
        (report(2608, 70, 35, 292, 0, 21), True, "21 dropped"),   # a 1.6 s stall's tics past 1 s
        (report(2608, 70, 35, 292, 0), False, "tics"),       # 21 due, neither run nor dropped
        (report(2608, 70, 35, 292, 0, 50), False, "tics"),   # more dropped than were due
        (report(6000, 210, 10, 83, 0), False, "keys"),       # forward barely got through
        (report(2608, 70, 14, 117, 0, 21), False, "21 dropped"),  # the hold fell in a stall
        (report(6000, 210, 42, 30, 0), False, "moved"),      # no momentum: 0.78 a tic
        (report(6000, 210, 42, 400, 0), False, "moved"),
    ]
    for lines, ok, word in walks:
        got_ok, why = ps.doom_walk_verdict(lines, walk_s)
        assert got_ok == ok and word in why, (lines, why)
    assert ps.doom_walk_verdict(["/> doom", "/>"], walk_s) is None


@pytest.mark.unit
def test_dash_verdict_reads_each_command_at_the_command_column():
    """AGAST #6139: the dash stage passes only when every process row has
    one state word under STATE and its command readable from the heading's
    COMMAND column. A second state word, a shifted command or a blank one
    fails; a screen with no table yet is no verdict."""
    ps = _prism_session()
    head = "PID USER   STATE   COMMAND"
    good = [head, "  1 system BLOCKED init", "  4 system BLOCKED resolvd --control 3",
            " 10 2      RUNNING dash", "", "network"]
    cases = [
        (good, True, "3 processes"),
        ([head, "  1 system BLOCKED BLOCKED init"], False, "covers the command"),
        ([head, "  1 system BLOCKEDBLOCKED"], False, "not one state word"),
        ([head, "  1 system BLOCKED  init"], False, "no command"),
        ([head, "  1 system BLOCKED"], False, "no command"),
        ([head, "  1 system BLOCKBLOCKED init"], False, "not one state word"),
        ([head, "  1 root   BLOCKED init"], False, "not system or a job number"),
        ([head, "  1        BLOCKED init"], False, "not system or a job number"),
        ([head, "  1 systemxBLOCKED init"], False, "not system or a job number"),
    ]
    for lines, ok, word in cases:
        got = ps.dash_table_verdict(lines)
        assert got is not None and got[0] == ok and word in got[1], (lines, got)
    assert ps.dash_table_verdict(["~> dash"]) is None
    assert ps.dash_table_verdict([head]) is None


# dash's heading with all four measured columns: each is
# right-aligned in its width (CPU 4, MEM GB 6, I/O 9, NET 9) and one space.
DASH_HEAD4 = "PID USER   STATE    CPU MEM GB  I/O GB/s  NET GB/s COMMAND"


def _dash_row(pid: str, state: str, cells: list[str], command: str, user: str = "system") -> str:
    widths = (4, 6, 9, 9)
    shown = "".join(c.rjust(w) + " " for c, w in zip(cells, widths))
    return f"{pid:>3} {user:<6} {state:<7} {shown}{command}"


@pytest.mark.unit
def test_dash_verdict_reads_the_measured_columns():
    """AGAST #6261: the CPU, MEM, I/O and NET cells sit between STATE and
    COMMAND, each right-aligned under its heading. A narrow table drops them
    from the last, so any prefix of the four is a table; a cell of the wrong
    form, or one that pushes into its neighbour, fails and names the column."""
    ps = _prism_session()
    first = [DASH_HEAD4,
             _dash_row("1", "BLOCKED", ["-", "0.01", "-", "-"], "init"),
             _dash_row("12", "RUNNING", ["-", "0.12", "-", "-"], "dash")]
    got = ps.dash_table_verdict(first)
    assert got is not None and got[0], got
    later = [DASH_HEAD4,
             _dash_row("1", "BLOCKED", ["0%", "0.01", "0.00/0.00", "-"], "init"),
             _dash_row("7", "RUNNING", ["25%", "12.3", "1.50/-", "0.02/0.01"], "/test/spin", "3"),
             _dash_row("12", "RUNNING", ["100%", "123", "-/0.00", "9999/9999"], "dash --x")]
    got = ps.dash_table_verdict(later)
    assert got is not None and got[0] and "3 processes" in got[1], got
    assert "COMMAND" in DASH_HEAD4 and later[1].index("init") == DASH_HEAD4.index("COMMAND")
    # Fewer columns: CPU only, CPU+MEM, CPU+MEM+I/O.
    for n in (1, 2, 3):
        widths = (4, 6, 9, 9)[:n]
        names = ("CPU", "MEM GB", "I/O GB/s", "NET GB/s")[:n]
        head = "PID USER   STATE   " + "".join(h.rjust(w) + " " for h, w in zip(names, widths)) + "COMMAND"
        cells = ["3%", "0.12", "0.00/0.00"][:n]
        got = ps.dash_table_verdict([head, _dash_row("1", "BLOCKED", cells, "init")])
        assert got is not None and got[0], (n, head, got)
    bad = [
        (["101%", "0.01", "-", "-"], "CPU"),
        (["3", "0.01", "-", "-"], "CPU"),
        (["-", "x.1", "-", "-"], "MEM GB"),
        (["-", "0.01", "1.5", "-"], "I/O GB/s"),
        (["-", "0.01", "-", "1/2/3"], "NET GB/s"),
        (["-", "0.01", "-", "a/0.00"], "NET GB/s"),
    ]
    for cells, column in bad:
        row = _dash_row("1", "BLOCKED", cells, "init")
        got = ps.dash_table_verdict([DASH_HEAD4, row])
        assert got is not None and not got[0] and column in got[1], (row, got)
    # A cell wider than its column runs into the one before it.
    row = _dash_row("1", "BLOCKED", ["-", "0.01", "-", "-"], "init")
    io_end = DASH_HEAD4.index("I/O GB/s") + len("I/O GB/s")
    wide = row[:io_end - 10] + "12345/0.00" + row[io_end:]
    got = ps.dash_table_verdict([DASH_HEAD4, wide])
    assert got is not None and not got[0] and "I/O GB/s" in got[1], (wide, got)
    # A left-aligned cell is not under its heading's end.
    shifted = row[:io_end - 9] + "1.0/0.0  " + row[io_end:]
    got = ps.dash_table_verdict([DASH_HEAD4, shifted])
    assert got is not None and not got[0] and "I/O GB/s" in got[1], (shifted, got)
    # The old checks still hold with the columns drawn.
    cases = [
        (_dash_row("1", "BLOCKED", ["-", "0.01", "-", "-"], "BLOCKED init"), "covers the command"),
        (_dash_row("1", "BLOCKEDX", ["-", "0.01", "-", "-"], "init"), "not one state word"),
        (_dash_row("1", "BLOCKED", ["-", "0.01", "-", "-"], " init"), "no command"),
        (_dash_row("1", "BLOCKED", ["-", "0.01", "-", "-"], ""), "no command"),
    ]
    for row, word in cases:
        got = ps.dash_table_verdict([DASH_HEAD4, row])
        assert got is not None and not got[0] and word in got[1], (row, got)


def _dash_usage_row_finds_measured_use_by_command():
    """AGAST #6261: the boot's dash stage starts /test/spin (and, opt-in,
    rperf) in the background and waits for its row to show use: CPU above
    0% for spin, a non-zero NET side for rperf. `-`, 0% and 0.00/0.00 are
    no use yet; another command's use is not this one's."""
    ps = _prism_session()
    table = [DASH_HEAD4,
             _dash_row("1", "BLOCKED", ["9%", "0.01", "-", "-"], "init"),
             _dash_row("7", "RUNNING", ["0%", "0.01", "-", "0.00/0.00"], "/test/spin"),
             _dash_row("9", "BLOCKED", ["-", "0.01", "-", "-"], "rperf -c 10.0.2.2"),
             _dash_row("12", "RUNNING", ["2%", "0.12", "-", "-"], "dash")]
    assert ps.dash_usage_row(table, "spin", "CPU") is None
    assert ps.dash_usage_row(table, "rperf", "NET GB/s") is None
    table[2] = _dash_row("7", "RUNNING", ["25%", "0.01", "-", "-"], "/test/spin")
    table[3] = _dash_row("9", "BLOCKED", ["0%", "0.01", "-", "-/0.02"], "rperf -c 10.0.2.2")
    assert ps.dash_usage_row(table, "spin", "CPU") == table[2]
    assert ps.dash_usage_row(table, "rperf", "NET GB/s") == table[3]
    # Traffic under a hundredth of a GB/s still shows: `<.01`.
    table[3] = _dash_row("9", "BLOCKED", ["0%", "<.01", "-", "<.01/0.00"], "rperf -c 10.0.2.2")
    assert ps.dash_usage_row(table, "rperf", "NET GB/s") == table[3]
    # A table without the column (too narrow) never shows the use.
    head = "PID USER   STATE    CPU COMMAND"
    narrow = [head, "  7 3      RUNNING  25% /test/spin"]
    assert ps.dash_usage_row(narrow, "spin", "CPU") == narrow[1]
    assert ps.dash_usage_row(narrow, "spin", "NET GB/s") is None
    # A malformed table shows nothing.
    assert ps.dash_usage_row(["/> dash"], "spin", "CPU") is None


def _dash_background_jobs_are_read_wherever_the_shell_put_them():
    """A background job's output races the shell's next prompt: under load
    spin's first line lands after the prompt, and it has still started. dash
    is typed only once the prompt is back after the rperf job's line, so
    no key of it is typed while the shell is still starting the job."""
    ps = _prism_session()
    assert ps.busy_started(["~> /test/spin &", "[1] 7", "spin: running, Ctrl-C stops me"])
    assert ps.busy_started(["~> /test/spin &", "[1] 7", "~> spin: running, Ctrl-C stops me"])
    assert not ps.busy_started(["~> /test/spin &", "[1] 7", "~>"])
    sender = "rperf -c 10.0.2.2 -p 4000 -t 120 &"
    assert not ps.job_prompt_back(["/> spin: running", f"/> {sender}"], sender)
    assert not ps.job_prompt_back(["/> spin: running", "/>"], sender)
    assert ps.job_prompt_back([f"~/src> {sender}", "[2] 8", "~/src>"], sender)
    assert ps.job_prompt_back(["~> spin: running", f"~> {sender}", "[2] 8", "~>", ""], sender)


def _a_dash_stall_names_the_machine_and_what_q_showed():
    """A table still dash's first frame after the usage wait is a stall: the
    report names each vCPU and its RIP line (and the kernel's state, given
    its ELF, which the boot passes), and the failure says whether typing q
    brought the prompt back, which tells a dash that ran from a guest or
    terminal that stopped."""
    ps = _prism_session()
    # The module ps calls into: another test may have loaded a second copy.
    dump = ps.stall_report.__globals__
    assert ps.smp_cpus(["-machine", "q35", "-smp", "4", "-m", "2G"]) == 4
    assert ps.smp_cpus(["-smp", "cpus=2,sockets=1"]) == 2
    assert ps.smp_cpus(["-m", "2G"]) == 1
    registers = ("CPU#0\r\nRAX=0000000000000000 RBX=0\r\n"
                 "RIP=ffffffff80123456 RFL=00000246 [---Z-P-] CPL=0 II=0 A20=1 SMM=0 HLT=1\r\n"
                 "CPU#1\r\nRIP=0000000000401000 RFL=00000202 [-------] CPL=3 II=0 A20=1 SMM=0 HLT=0\r\n")
    assert dump["vcpu_lines"](registers) == [
        "CPU#0 RIP=ffffffff80123456 RFL=00000246 [---Z-P-] CPL=0 II=0 A20=1 SMM=0 HLT=1",
        "CPU#1 RIP=0000000000401000 RFL=00000202 [-------] CPL=3 II=0 A20=1 SMM=0 HLT=0",
    ]

    class Qmp:
        def hmp(self, command: str) -> str:
            assert command == "info registers -a"
            return registers

    assert ps.stall_report(Qmp(), None, 2) == dump["vcpu_lines"](registers)
    nm_text = dump["nm_text"]
    dump["nm_text"] = lambda elf: ""
    try:
        dumped = ps.stall_report(Qmp(), "harland.elf", 2)
    finally:
        dump["nm_text"] = nm_text
    assert dumped[:2] == dump["vcpu_lines"](registers)
    assert dumped[2].startswith("stall dump: no symbol"), "a dump that cannot run says why"
    why = "dash's process table: no spin row showed CPU above 0% within 30 s"
    ran = ps.dash_stall_why(why, 1.25)
    assert ran.startswith(why + "; the table never changed after dash's first frame")
    assert "q brought the prompt back in 1.2 s: dash ran" in ran
    stopped = ps.dash_stall_why(why, None)
    assert "did not bring the prompt back within 10 s: the guest or its terminal stopped" in stopped
    boot = BOOT_SCRIPT.read_text()
    assert '[ "$scenario" = "dash" ] && vk=(--dash --kernel-elf "$KERNEL_ELF")' in boot


@pytest.mark.unit
def test_the_dash_stage_reads_its_jobs_and_stalls():
    """The boot driver's dash-stage readers, one row each (docs/TESTING.md's
    case-table pattern)."""
    assert_rows(lambda check: check(), [
        ("usage-row-by-command", (_dash_usage_row_finds_measured_use_by_command,)),
        ("background-jobs-anywhere", (_dash_background_jobs_are_read_wherever_the_shell_put_them,)),
        ("stall-names-the-machine", (_a_dash_stall_names_the_machine_and_what_q_showed,)),
    ])


@pytest.mark.unit
def test_init_prism_mode_starts_the_session_and_runs_no_tool():
    """init starts the session and nothing else: no boot-time run of a
    shipped tool, whose output would land on COM1 or delay the first frame."""
    module = _init_text()
    for tool in ("/bin/rz", "/bin/ssh", "/bin/scp", "/bin/ssh-keygen", "/bin/deckard", "/bin/grab"):
        assert f'"{tool}"' not in module, tool
    for gone in ("print_version", "probe(", '"--version"', '"--help"'):
        assert gone not in module, gone
    for source in (_prism_mode(), _prism_v2_mode()):
        assert "run_session(@&steps, svcd)" in source and "svcd.tend_forever()" in source, source


@pytest.mark.unit
def test_the_laptop_sticks_mode_word_still_boots_the_desktop():
    """M1.4: older laptop sticks boot `mode=prism-session`; it boots the same
    v1 desktop as mode=prism, and the split session's fallback runs that
    code too."""
    boot_mode = (INDIUM / "src" / "boot_mode.ritz").read_text()
    assert 'name.eq("prism-session")' in boot_mode, boot_mode
    assert "PrismSession" not in boot_mode, "one mode, two words"
    assert "prism_session_mode" not in _init_text()


def _image() -> dict:
    """The Indium plan's image: {path: Unit}."""
    return indium_build.make_plan(REPO).by_path()


@pytest.mark.unit
def test_init_is_the_one_init_and_prism_demo_is_a_bin_tool():
    bins = {b["name"] for b in tomllib.loads((INDIUM / "ritz.toml").read_text())["bin"]}
    assert bins == {"init", "indium-setup"}, sorted(bins)
    # prism_session is what init's Prism mode runs. prism_demo and hello_gfx
    # stay bins. The Tier-1 fixture hello_gfx ships in /test, not /bin.
    prism_bins = {b["name"] for b in
                  tomllib.loads((PROJECTS / "prism" / "ritz.toml").read_text())["bin"]}
    assert {"prism_demo", "hello_gfx", "prism_session"} <= prism_bins, prism_bins
    image = _image()
    assert image["/test/hello_gfx"].package == "prism", image.get("/test/hello_gfx")
    assert "/bin/hello_gfx" not in image
    assert image["/bin/prism_demo"].package == "prism"
    assert image["/bin/prism_session"].package == "prism"


@pytest.mark.unit
def test_prism_boot_script_reads_the_first_frame_headless():
    text = BOOT_SCRIPT.read_text()
    assert "-serial none" in text, "the gate boot must have no COM1"
    assert "-display none" in text, "the gate boot must be headless"
    # The session boots, the desktop and its chords, boot `make prism`'s own
    # command line, read from the Makefile, so the gate cannot pass on a mode
    # the target does not boot. The split session is the
    # M1.5 stage, which boots `-- mode=prism-v2` itself.
    assert 'PRISM_CMDLINE="${PRISM_CMDLINE:-$(make -s --no-print-directory -C "$INDIUM_DIR" print-prism-cmdline)}"' in text, text
    assert 'volume_words "$WORK/esp" "-- mode=prism-v2"' in text, text
    assert "--init" not in text, text
    assert "prism_session.py" in text, text
    # The measured machine is the target's: the NIC behind the IOMMU.
    assert NET_DEV in text, "the boot script's NIC drifted from NET_DEV"
    assert IOMMU in text, text
    assert "mkinitramfs.py" in text and "root_volume_drive" in text, text
    assert FRAME_TOOL.is_file()


@pytest.mark.integration
def test_print_prism_cmdline_is_the_line_make_prism_boots_an_agents_included():
    """AGAST #5722: the gate's session boots read `make prism`'s command line
    from this target, override included."""
    r = _make("print-prism-cmdline", dry_run=False)
    assert r.returncode == 0, r.stderr
    assert r.stdout == "quiet -- mode=prism\n", r.stdout
    r = _make("print-prism-cmdline", dry_run=False, extra=("CMDLINE_prism=-- mode=prism-v2",))
    assert r.stdout == "-- mode=prism-v2\n", r.stdout
    # `make prism AGENT=on` is a desktop `iris-mcp --prism` can work: its
    # socket, ssh and the accessibility endpoint. The release image never has
    # the program the endpoint needs.
    r = _make("print-prism-cmdline", dry_run=False, extra=("AGENT=on",))
    assert r.stdout == "quiet -- mode=prism-v2 a11y=on sshd=on\n", r.stdout
    recipe = _make("prism", extra=("AGENT=on", "AGENT_QMP=/x/agent.qmp", "AGENT_SSH_PORT=2345")).stdout
    qemu = _qemu_line(recipe)
    assert "-qmp unix:/x/agent.qmp,server=on,wait=off" in qemu, qemu
    assert "hostfwd=tcp:127.0.0.1:2345-:22" in qemu, "ssh, from this host alone"
    assert "iris-mcp --prism /x/agent.qmp" in recipe, recipe
    plain = _qemu_line(_make("prism").stdout)
    assert "agent.qmp" not in plain and "hostfwd" not in plain, plain
    assert _make("prism", extra=("AGENT=yes",)).returncode != 0
    asker = "prism-a11y.elf:/bin/prism-a11y"
    assert asker in _make("build/indium-initramfs.tar", force=True).stdout
    release = _make("build/release-initramfs.tar", force=True)
    assert "mkinitramfs.py" in release.stdout and "prism-a11y" not in release.stdout, release.stdout


@pytest.mark.unit
def test_the_first_terminal_is_a_tile_on_the_wallpaper_not_fullscreen():
    """AGAST #5722: after the login the reader checks the wallpaper around
    the terminal and the one tile's rim inside the margin; a fullscreen
    terminal fails both. The gate asserts the marker it prints."""
    reader = (INDIUM / "tools" / "prism_session.py").read_text()
    phase = reader[reader.index('if phase == "terminal":'):]
    phase = phase[:phase.index('phase = "tiling-open"')]
    assert "art.wallpaper_shown(width, height, rgb, clock_w)" in phase, phase
    assert 'tiles_problem(width, height, rgb, "columns", tiled_rects("columns", 1, width, height), 0)' in phase, phase
    assert 'print("TILE one terminal tile inside the margin")' in phase, phase
    # It judges a settled frame, the same as the screendump before it: a
    # screendump can catch a frame half painted or half flushed.
    assert "and settled:" in phase, phase
    assert "settled = rgb == last_rgb" in reader, reader
    text = BOOT_SCRIPT.read_text()
    assert '"TILE one terminal tile inside the margin"' in text, text


@pytest.mark.unit
def test_prism_boot_script_boots_the_split_session_to_prismterm_on_prismd():
    """AGAST #5652, #5717: the gate boots `-- mode=prism-v2` always (no
    SKIP), drives the greeter and prismterm on prismd
    through the phases, back to the greeter under the same prismd, and
    fails when init fell back to the v1 session."""
    text = BOOT_SCRIPT.read_text()
    stage = text[text.index("run_split_stage() {"):]
    stage = stage[:stage.index('return "$m1_rc"')]
    assert 'out_m1="$(boot_split)"' in stage, stage
    assert "SKIP:" not in text, "the split-session stage always runs"
    assert "split" in _all_stages(), "the full run and the gate run the stage"
    assert "stage_split() {\n    run_split_stage || return 1\n" in text, text
    for phase in ('"SPLASH "', '"GREETER "', '"DENIED greeter"', '"TERM "', '"TAB "',
                  '"ECHO "', '"CLEAR "', '"COLOUR "', '"SECOND "', '"LOGOUT "',
                  '"DENIED logout"', '"SAMEPID "', '"RELOGIN "'):
        assert phase in stage, phase
    assert '"running the v1 session" "$WORK/m1-serial.log"' in stage, stage
    assert "running the v1 session" in _init_text()


@pytest.mark.unit
def test_every_prism_boot_volume_is_a_disk_image():
    """The loader appends its log to the boot volume, and QEMU's writable
    `fat:` directory can abort QEMU as it commits such a write: each stage
    boots a FAT32 image, whose writes are discarded, and the root pool
    beside it."""
    script = BOOT_SCRIPT.read_text()
    assert "fat:rw:" not in script
    assert 'ESP_DRIVE="format=raw,file=$WORK/esp.img,snapshot=on"' in script
    tail = script[script.index("machine_tail=("):script.index("qemu_machine=(")]
    assert '-drive "$ESP_DRIVE"\n    "${ROOT_DRIVE[@]}"' in tail, tail
    # The command line is in the image: whatever sets it packs it again.
    assert 'root_volume_cmdline "$1" "$2" && root_volume_image "$1"' in script
    assert script.count("root_volume_cmdline") == 1


@pytest.mark.integration
def test_boot_driver_reports_a_qemu_that_never_started(tmp_path, monkeypatch, capsys):
    """QEMU refusing its command line fails the boot at once, in its words.

    The faces are stubs: load_faces builds angelo before the launch, which on
    a host with no built compiler takes minutes, and no frame is read here."""
    ps = _prism_session()
    monkeypatch.setattr(ps, "load_faces", lambda: (0, {"SMALL": (8, 16, {}), "LARGE": (16, 32, {})}))
    began = time.monotonic()
    rc = ps.main(
        ["watch", "--qmp", str(tmp_path / "qmp.sock"), "--shots", str(tmp_path / "shots"),
         "--timeout", "60", "--",
         sys.executable, "-c", "import sys; sys.exit('Directory does not fit in FAT16')"])
    out = capsys.readouterr().out
    assert rc == 1, out
    assert "QEMU exited (1): Directory does not fit in FAT16 (phase splash)" in out, out
    assert time.monotonic() - began < 30, "it waited for the deadline"


@pytest.mark.unit
def test_prism_boot_script_asks_for_the_large_gop_mode():
    """AGAST #5459: the script boots the same machine at an EDID mode of
    at least 1400x900, with the size overridable like the Makefile's, and
    requires the driver's resolution line in the result. AGAST #5961: the
    display is the Makefile's, at the script's mode, for each GPU."""
    text = BOOT_SCRIPT.read_text()
    assert 'GOP_WIDTH="${GOP_WIDTH:-1600}"' in text, text
    assert 'GOP_HEIGHT="${GOP_HEIGHT:-900}"' in text, text
    assert 'print-prism-video \\\n        GOP_WIDTH="$GOP_WIDTH" GOP_HEIGHT="$GOP_HEIGHT" "$@"' in text, text
    for video in ('VGPU_VIDEO <<< "$(prism_video)"', 'VGA_VIDEO <<< "$(prism_video GPU=vga)"',
                  'VENUS_VIDEO <<< "$(prism_video GPU=venus)"'):
        assert f"read -r -a {video}" in text, video
    assert "VGA,edid" not in text and "virtio-gpu-pci,edid" not in text, "a display not the Makefile's"
    assert "-vga std" not in text, text
    assert "RESOLUTION" in text, text


    # Every boot but the vga stage's is on `make prism`'s virtio-gpu, and the
    # serial boot proves the kernel scanned the session out on it at the GOP
    # mode. The vga stage boots the std VGA, the GOP-only fallback, where
    # the kernel must find no virtio-gpu.
    assert "vga" in _all_stages() and "virtio-gpu" not in _all_stages()
    serial = text[text.index("stage_serial() {"):text.index("\n}\n", text.index("stage_serial() {"))]
    assert 'vgpu_up "$log" "$out" || rc=1' in serial, serial
    vgpu_up = text[text.index("vgpu_up() {"):]
    vgpu_up = vgpu_up[:vgpu_up.index("\n}\n")]
    for check in ('"${GOP_WIDTH}x${GOP_HEIGHT}"', '"[OK] VirtIO GPU"',
                  '"Scanout 0: ${GOP_WIDTH}x${GOP_HEIGHT}"', '${VGPU_HOSTMEM_MIB} MiB'):
        assert check in vgpu_up, check
    vga = text[text.index("stage_vga() {"):]
    vga = vga[:vga.index("\n}\n")]
    assert 'boot vga "file:$log" vga' in vga, vga
    assert 'if grep -aqF "[OK] VirtIO GPU" "$log"; then' in vga, vga
    assert 'frame_large_enough "VGA" "$out"' in vga, vga
    assert '[ "$scenario" = "vga" ] && machine=("${qemu_vga[@]}")' in text


@pytest.mark.unit
def test_boot_driver_refuses_a_frame_under_1400x900():
    """AGAST #5459: the screendump's size is the GOP mode, so the boot
    driver is where a small mode is caught."""
    ps = _prism_session()
    assert ps.MIN_WIDTH == GOP_MIN_WIDTH, ps.MIN_WIDTH
    assert ps.MIN_HEIGHT == GOP_MIN_HEIGHT, ps.MIN_HEIGHT
    assert ps.screen_is_large_enough(1600, 900)
    assert ps.screen_is_large_enough(1400, 900)
    assert not ps.screen_is_large_enough(1399, 900)
    assert not ps.screen_is_large_enough(1600, 899)


# --------------------------------------------------------------------------
# The splash keys: typed from the serial transcript, judged by it
# --------------------------------------------------------------------------


def _splash_transcript(ps, late: dict[int, float]) -> list[tuple[float, str]]:
    """COM1 as SerialTail reads it: `art loaded`, the splash keys' press and
    release as the kernel logs them, and `login up` at host second 10.0. An
    event whose index is in `late` lands that many seconds after the login."""
    lines = [(9.0, "prism: art loaded in 355ms"), (9.1, "prism: boot step 7 of 7")]
    events = []
    for i, (name, down) in enumerate((k, d) for k in ps.SPLASH_KEYS.split() for d in (1, 0)):
        stamp = 10.0 + late[i] if i in late else 9.5 + i / 1000
        code = ps.SPLASH_KEY_CODES[name]
        events.append((stamp, f"[    8.4{i:02d}] [virtio-input] event type=1 code={code} value={down}"))
    lines += [e for e in events if e[0] < 10.0]
    lines.append((10.0, "prism: login up, pid 5"))
    lines += sorted(e for e in events if e[0] >= 10.0)
    return lines


@pytest.mark.unit
def test_splash_keys_go_out_as_one_burst_on_the_art_loaded_marker():
    """The trigger is the session's own line, not a screendump, so how fast
    the kernel boots does not move the keys past the login's drain; and they
    go out as one input-send-event, every key pressed and released in order,
    with no 0.1 s send-key gap for a fast boot to race."""
    ps = _prism_session()
    assert ps.SPLASH_MARKER == "prism: art loaded"
    assert ps.LOGIN_MARKER == "prism: login up"
    burst = ps.splash_burst(ps.SPLASH_KEYS)
    names = ps.SPLASH_KEYS.split()
    assert len(burst) == 2 * len(names), burst
    for i, name in enumerate(names):
        assert burst[2 * i] == {"type": "key", "data": {
            "down": True, "key": {"type": "qcode", "data": name}}}, burst
        assert burst[2 * i + 1]["data"]["down"] is False, burst
    assert set(names) <= set(ps.SPLASH_KEY_CODES), "every splash key is named in a verdict"


# (row, late events by index, drop the `l` (code=38) events, final, None or
#  the substrings the failure must carry).  A key past the drain fails at once,
#  naming the key and how late it was: the login phase neither retypes nor
#  tolerates it.  A check that saw fewer events than were typed proved nothing.
SPLASH_VERDICT_ROWS = [
    ("every-key-before-login", {}, False, True, None),
    ("l-late-names-key-and-ms", {8: 0.014, 9: 0.029}, False, False,
     ["`l`", "press", "14 ms after `prism: login up`", "2 of 10"]),
    ("l-missing-is-not-judged-early", {}, True, False, None),
    ("l-missing-fails-at-the-end", {}, True, True, ["8 of 10"]),
]


@pytest.mark.unit
def test_splash_verdict_judges_every_key_by_the_serial_transcript():
    ps = _prism_session()

    def check(late, drop_l, final, want):
        lines = [line for line in _splash_transcript(ps, late=late)
                 if not (drop_l and "code=38" in line[1])]
        why = ps.splash_key_verdict(lines, ps.SPLASH_KEYS, final=final)
        if want is None:
            assert why is None, why
        else:
            assert why is not None and all(w in why for w in want), why

    assert_rows(check, [(name, args) for name, *args in SPLASH_VERDICT_ROWS])
    # Before the login is up there is nothing to judge yet.
    lines = _splash_transcript(ps, late={})
    assert ps.splash_key_verdict(lines[:3], ps.SPLASH_KEYS, final=False) is None
    # A splash no screendump caught, the one on the marker included, fails
    # as soon as the login is up, naming how long the splash showed, instead
    # of waiting out the boot's timeout in the splash phase.
    missed = [(9.0, "prism: art loaded in 180ms"), (9.1, "prism: boot step 7 of 7"),
              (9.3, "prism: login up, pid 5")]
    why = ps.splash_missed(missed)
    assert why is not None and "300 ms" in why and "no screendump" in why, why
    assert ps.splash_missed(missed[:2]) is None, "the splash may still be up"


@pytest.mark.unit
def test_splash_marker_types_the_keys_then_dumps_the_splash(tmp_path):
    """The session keeps its splash up only SPLASH_FADE_MS past `art loaded`
    when the boot is already done, less than a loaded host's screendump loop
    can take: the reader that types the keys on the marker also dumps the
    screen, at once and after the keys, so the splash is judged on a frame
    taken while it was up and the keys still beat the login's drain."""
    ps = _prism_session()
    calls: list[tuple[str, dict]] = []

    class Qmp:
        def call(self, cmd: str, **args) -> dict:
            calls.append((cmd, args))
            return {"return": {}}

    shot = tmp_path / "splash-marker.ppm"
    ps.splash_marker_action(Qmp(), shot, None)()
    assert calls == [
        ("input-send-event", {"events": ps.splash_burst(ps.SPLASH_KEYS)}),
        ("screendump", {"filename": str(shot)}),
    ]

    # A GL display has no surface to dump (`no surface`); with no frame
    # named in the serial log to read out of guest memory instead, the dump
    # on the marker fails rather than pass with no picture.
    class GlQmp:
        def call(self, cmd: str, **args) -> dict:
            if cmd == "screendump":
                return {"error": {"desc": "no surface"}}
            return {"return": {}}

    serial = tmp_path / "serial.log"
    serial.write_text("no frame named here\n")
    with pytest.raises(ConnectionError, match="no surface"):
        ps.splash_marker_action(GlQmp(), tmp_path / "splash-marker.ppm", serial)()


@pytest.mark.unit
def test_serial_tail_stamps_lines_ignores_a_stale_log_and_fires_on_its_marker(tmp_path):
    """The tail starts on a log the previous boot left: the driver removes
    it first, so an old `art loaded` cannot fire the keys early.

    The splash keys go out from the reader the moment `art loaded` is
    read, not from the screendump loop: a slow screendump once let the line
    and `login up` 250 ms later both arrive between two looks, and the boot
    failed with the marker in its transcript. A burst holding both lines
    still fires first, once; a marker read before the action is set fires
    it at once."""
    ps = _prism_session()
    log = tmp_path / "serial.log"
    log.write_text("prism: art loaded in 1ms\nprism: login up, pid 5\n")
    tail = ps.SerialTail(log)
    try:
        assert not log.exists()
        assert not tail.wait_for(ps.SPLASH_MARKER, 0.05)
        with log.open("w") as f:
            f.write("[init] x\nprism: art lo")
            f.flush()
            assert not tail.wait_for(ps.SPLASH_MARKER, 0.05), "half a line is not a line"
            f.write("aded in 2ms\n")
        assert tail.wait_for(ps.SPLASH_MARKER, 2.0)
        lines = tail.lines()
        assert [text for _, text in lines] == ["[init] x", "prism: art loaded in 2ms"]
        assert lines[0][0] <= lines[1][0]
    finally:
        tail.close()

    seen: list[list[str]] = []
    tail = ps.SerialTail(log)
    try:
        tail.fire_on(
            ps.SPLASH_MARKER, lambda: seen.append([t for _, t in tail.lines()])
        )
        assert tail.fired() is None
        log.write_text(
            "[init] x\nprism: art loaded in 2ms\nprism: login up, pid 5\n"
            "prism: art loaded in 3ms\n"
        )
        assert tail.wait_for("prism: art loaded in 3ms", 2.0)
        assert seen == [["[init] x", "prism: art loaded in 2ms"]]
        assert tail.fired() is not None
    finally:
        tail.close()

    late = ps.SerialTail(log)
    try:
        log.write_text("prism: art loaded in 2ms\n")
        assert late.wait_for(ps.SPLASH_MARKER, 2.0)
        late.fire_on(ps.SPLASH_MARKER, lambda: seen.append(["late"]))
        assert seen[-1] == ["late"]

        def broken() -> None:
            raise ConnectionError("QMP closed")

        late.fire_on(ps.SPLASH_MARKER, broken)
        with pytest.raises(ConnectionError, match="QMP closed"):
            late.fired()
    finally:
        late.close()


@pytest.mark.unit
def test_prism_boot_script_proves_the_tools_ship_without_running_at_boot():
    """The image carries rz, ssh, scp, ssh-keygen, deckard and grab: the boot
    script finds each in the image's file list, the shell runs the help of
    deckard, grab and ssh-keygen, and the serial-file boot, which always
    runs, must carry no tool's output."""
    text = BOOT_SCRIPT.read_text()
    assert 'SHIPPED_TOOLS="rz ssh scp ssh-keygen deckard grab"' in text, text
    assert 'tar -tf "$WORK/image.tar"' in text, text
    assert 'grep -qxF "./bin/$tool"' in text, text
    for marker in ("TOOL /bin/deckard --help", "TOOL /bin/grab --help", "TOOL /bin/ssh-keygen -h"):
        assert f'"{marker}"' in text, marker
    assert "file:$WORK/serial.log" in text, text
    assert "init ran a program besides the session at boot" in text, text
    assert "PRISM_COMPARE_SERIAL" not in text, text


@pytest.mark.unit
def test_prism_session_types_each_run_in_the_shell():
    """The account's environment, ssh-keygen and each shipped tool's help run
    from the shell, and the phase passes only on the first line of a run's
    output with the prompt back below it."""
    ps = _prism_session()
    commands = [command for command, _ in ps.SHELL_RUNS]
    assert commands == ["echo $HOME $USER $LOGNAME $SHELL", "ssh-keygen -l",
                        "/bin/deckard --help | head -n 1", "/bin/grab --help | head -n 1",
                        "/bin/ssh-keygen -h | head -n 1"]
    assert ps.output_shown(["~> /bin/grab --help", "usage: grab [OPTIONS] URL", "", "~>"], "usage: grab")
    assert not ps.output_shown(["/> /bin/grab --help", "usage: grab [OPTIONS] URL"], "usage: grab")
    assert not ps.output_shown(["~/src> /bin/grab --help", "~/src>"], "usage: grab")


@pytest.mark.unit
def test_a_tools_help_is_read_by_its_first_line_alone():
    """A help text as long as the pane scrolls its first line off the screen,
    so each run that prints one keeps that line only, and waits for the line
    the tool's source prints first."""
    ps = _prism_session()
    first = {
        "/bin/deckard": (REPO / "projects/deckard/src/cli.ritz", 'USAGE_HEAD: StrView = "'),
        "/bin/grab": (REPO / "projects/grab/lib/cli.ritz", 'fn print_help()\n    prints("'),
        "/bin/ssh-keygen": (REPO / "projects/ritz/ritzlib/argspec.ritz",
                            'fn print_help(self: @ArgSpec)\n        print("'),
    }
    helps = {command.split()[0]: (command, head) for command, head in ps.SHELL_RUNS
             if command.split()[1] in ("-h", "--help")}
    assert helps.keys() == first.keys()
    for tool, (command, head) in helps.items():
        assert command.endswith(" | head -n 1"), command
        source, opening = first[tool]
        printed = source.read_text().split(opening, 1)[1].replace("{self.program}", Path(tool).name)
        assert printed.startswith(head), (tool, head)


@pytest.mark.integration
def test_readme_and_help_document_make_prism():
    readme = README.read_text()
    assert "make -C projects/indium prism" in readme, readme
    assert "no serial console" in readme and "serial" in readme, readme
    assert "prism_session" in readme, readme
    help_out = _make("help", dry_run=False)
    assert help_out.returncode == 0, help_out.stderr
    assert "prism" in help_out.stdout.lower(), help_out.stdout
    assert "no serial" in help_out.stdout.lower(), help_out.stdout


# --------------------------------------------------------------------------
# Gate wiring
# --------------------------------------------------------------------------


def _steps() -> list[dict]:
    return ci_local.workflow_job_steps("build-all")


def _indices(steps: list[dict], script: str) -> list[int]:
    return [i for i, s in enumerate(steps) if script in str(s.get("run", ""))]


def test_gate_boots_prism_after_the_os_build_before_the_upload():
    steps = _steps()
    prism = _indices(steps, BOOT_SCRIPT_PATH)
    os_build = _indices(steps, "projects/indium/tools/build_os.sh")
    assert prism and os_build and min(prism) > max(os_build), "the boots must consume the built image"
    uploads = [i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))]
    assert uploads and min(uploads) > max(prism), "the screenshots must be uploaded"


@pytest.mark.integration
def test_gate_prism_steps_are_real_gates_that_run_every_stage_once(tmp_path):
    """Each Prism step is a real gate with a timeout. Together the steps run
    every stage of test_prism_boot.sh exactly once (AGAST #6106), so no
    assertion is dropped and no boot doubled, and a misspelt stage fails
    before any image work rather than passing having run nothing. Under
    the steps' SKIP_BUILD=1 the home-rebuild stage keeps the gate's
    compiler."""
    steps = _steps()
    prism = [steps[i] for i in _indices(steps, BOOT_SCRIPT_PATH)]
    for step in prism:
        assert "continue-on-error" not in step
        assert "|| true" not in step["run"]
        assert step.get("timeout-minutes")
        assert "SKIP_BUILD=1" in step["run"], step["run"]
    parsed = [s for s in ci_local.load_steps() if BOOT_SCRIPT_PATH in s.run]
    assert len(parsed) == len(prism) and not any(s.is_setup for s in parsed)
    # The boot pool overlaps only `Boot ...` steps.
    assert all(ci_local.is_boot_step(s.name) for s in parsed), [s.name for s in parsed]

    ran = [stage for step in prism for stage in _step_stages(step["run"])]
    assert sorted(ran) == sorted(_all_stages()), ran
    text = BOOT_SCRIPT.read_text()
    for stage in _all_stages():
        assert f"stage_{stage.replace('-', '_')}() {{" in text, stage

    r = subprocess.run(["bash", str(BOOT_SCRIPT)], capture_output=True, text=True, check=False,
                       env={**os.environ, "PRISM_STAGES": "session sesion"}, timeout=60)
    assert r.returncode == 1, (r.returncode, r.stdout, r.stderr)
    assert "unknown stage 'sesion'" in r.stderr, r.stderr
    _home_rebuild_keeps_the_gate_compiler(tmp_path)
    _home_rebuild_fails_fast_on_a_cold_first_build(tmp_path / "cold")
    _home_rebuild_names_the_input_a_finished_rebuild_recorded(tmp_path / "finished")


def _all_stages() -> list[str]:
    """test_prism_boot.sh's stages, in the order a full run takes them."""
    m = re.search(r'^ALL_STAGES="([^"]+)"$', BOOT_SCRIPT.read_text(), re.MULTILINE)
    assert m, "test_prism_boot.sh names no ALL_STAGES"
    return m.group(1).split()


def _step_stages(run: str) -> list[str]:
    """The stages a step's `run:` line asks test_prism_boot.sh for: every
    stage when it names none."""
    m = re.search(r'PRISM_STAGES=(?:"([^"]+)"|(\S+))', run)
    return (m.group(1) or m.group(2)).split() if m else _all_stages()


@pytest.mark.unit
def test_prism_boot_script_reports_where_the_time_went(tmp_path, monkeypatch):
    """AGAST #6106: each session boot prints its TIMELINE, each serial boot
    its BOOT split from the kernel's timestamps, and the run a TIME line."""
    text = BOOT_SCRIPT.read_text()
    assert 'echo "TIME ' in text, text
    for boot in ("serial", "vga", "m1", "prismd"):
        assert f"    boot_times {boot} " in text, boot
    for tool in ("prism_session.py", "prism_m1.py"):
        source = (INDIUM / "tools" / tool).read_text()
        assert ".report(" in source and "Timeline(" in source, tool

    # TIMELINE names the slowest phases and what the screendumps cost;
    # timeline.txt keeps every phase in order.
    ps = _prism_session()
    now = [100.0]
    monkeypatch.setattr(ps.time, "monotonic", lambda: now[0])
    t = ps.Timeline(100.0)
    for phase, secs in (("splash", 17.0), ("login", 2.0), ("login", 1.0), ("chords", 30.0)):
        t.enter(phase)
        with t.dump():
            now[0] += 0.5
        now[0] += secs - 0.5
    t.enter("stop")
    line = t.report(tmp_path)
    assert line.startswith("TIMELINE 50.0s, slowest phases chords 30.0s, splash 17.0s, login 3.0s, stop 0.0s"), line
    assert line.endswith("; 4 screendumps took 2.0s"), line
    assert (tmp_path / "timeline.txt").read_text().split() == [
        "17.00", "splash", "3.00", "login", "30.00", "chords", "0.00", "stop"]

    # BOOT: the kernel's first timestamp is the firmware and the loader's
    # time; its `Kernel initialized` stamp ends the kernel's.
    log = ("harland loader: kernel.elf and initramfs read\n"
           "[    5.406104] [tsc] 2794.701 MHz\n"
           "[    7.130100]     Initializing Local APIC...\n"
           "[    8.656545] Kernel initialized successfully.\n"
           "prism: login up, pid 5\n")
    first, kernel = ps.boot_times(log)
    assert first == pytest.approx(5.406104) and kernel == pytest.approx(3.250441)
    assert ps.boot_times("harland loader: no kernel yet\n") is None


def _run_home_rebuild(tmp_path: Path, skip_build: str | None,
                      prism_image: str = "") -> tuple[subprocess.CompletedProcess, list[str]]:
    """test_prism_home_rebuild.sh in a scratch tree, under a `make` that only
    logs its arguments (and creates the qcow2 it is asked for) and a no-op
    `qemu-img`, so it touches no real source and builds nothing.
    `prism_image` is bash the fake `make` runs for each `prism-image`."""
    tools = tmp_path / "projects" / "indium" / "tools"
    tools.mkdir(parents=True)
    script = tools / "test_prism_home_rebuild.sh"
    script.write_text((INDIUM / "tools" / "test_prism_home_rebuild.sh").read_text())
    shutil.copy(INDIUM / "tools" / "rebuild_cause.py", tools / "rebuild_cause.py")
    (tmp_path / "projects" / "prism" / "src").mkdir(parents=True)
    (tmp_path / "projects" / "prism" / "src" / "boot.ritz").write_text("")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "make.calls"
    (bin_dir / "make").write_text(
        "#!/bin/bash\n"
        f'printf "%s\\n" "$*" >> "{calls}"\n'
        'case "${@: -1}" in *.qcow2) : > "${@: -1}" ;; esac\n'
        f'[ "${{@: -1}}" = prism-image ] && {{ {prism_image or ":"} ; }}\n'
        'exit 0\n')
    (bin_dir / "qemu-img").write_text("#!/bin/bash\n")
    for tool in ("make", "qemu-img"):
        (bin_dir / tool).chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "SKIP_BUILD"}
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["COMPILER"] = "ritz1"
    if skip_build is not None:
        env["SKIP_BUILD"] = skip_build
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True,
                       env=env, check=False, timeout=60)
    return r, calls.read_text().splitlines()


def _home_rebuild_keeps_the_gate_compiler(tmp_path: Path) -> None:
    """AGAST #6386: the gate's ritz1 is the toolchain job's, seeded and built
    in seed mode; `make prism-image`'s `compiler` step, run with no seed in
    reach, rebuilt it with ritz0, and the new binary missed every cached OS
    object, so the check recompiled the kernel and every package past the
    step's 8 minutes. Under SKIP_BUILD=1 (the OS layer and its compiler are
    built) every build keeps the compiler it finds; a developer's own run
    still brings ritz1 up to date. Each build's seconds are reported."""
    r, calls = _run_home_rebuild(tmp_path, "1")
    assert r.returncode == 0, (r.stdout, r.stderr)
    builds = [c for c in calls if c.endswith(" prism-image")]
    assert len(builds) == 2, calls
    assert all("RITZ1_MAKE=true" in c.split() and "COMPILER=ritz1" in c.split() for c in calls), calls
    assert re.search(r"^TIME first build \d+s, scratch disk \d+s, rebuild \d+s$", r.stdout, re.MULTILINE), r.stdout

    r, calls = _run_home_rebuild(tmp_path / "dev", None)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert len(calls) == 3 and not any("RITZ1_MAKE" in c for c in calls), calls


def _home_rebuild_fails_fast_on_a_cold_first_build(tmp_path: Path) -> None:
    """AGAST #6393: under SKIP_BUILD=1 the OS build left every object
    current, so the first `make prism-image` reuses them all. When an input
    of the cached build has moved, rz's first rebuild line (`🔨`) is the
    start of a cold rebuild of the kernel and every package, minutes past
    the step's cap. The check stops the build there, quotes the line, names
    the moved inputs and fails, instead of timing out with no cause; the
    build it started is not left running. A developer's own run (no
    SKIP_BUILD) may build cold and is not stopped."""
    pid_file = tmp_path / "compile.pid"
    # The pid is written before the 🔨 line: the check may stop the build the
    # moment it reads that line.
    cold = (f'sleep 120 & echo $! > "{pid_file}"; '
            'echo "  🔨 harland <- kernel/main.ritz (x86_64-unknown-none, 6 asm files)"; wait')
    began = time.monotonic()
    r, calls = _run_home_rebuild(tmp_path, "1", cold)
    assert time.monotonic() - began < 30, "the check waited for the cold build"
    assert r.returncode == 1, (r.returncode, r.stdout, r.stderr)
    assert "FAIL: the first prism-image build is rebuilding" in r.stderr, r.stderr
    assert "🔨 harland <- kernel/main.ritz" in r.stderr, r.stderr
    assert "moved: manifest" in r.stderr, r.stderr
    assert len([c for c in calls if c.endswith(" prism-image")]) == 1, calls
    compile_pid = int(pid_file.read_text())
    deadline = time.monotonic() + 5
    while _alive(compile_pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(compile_pid), "the stopped build's compile is still running"

    r, calls = _run_home_rebuild(tmp_path / "dev", None, 'echo "  🔨 harland <- kernel/main.ritz"')
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert len([c for c in calls if c.endswith(" prism-image")]) == 2, calls


def _home_rebuild_names_the_input_a_finished_rebuild_recorded(tmp_path: Path) -> None:
    """rz's `🔨` line can reach the log only after the kernel is rebuilt
    and its manifest rewritten to record the moved inputs; read then, the
    manifest names nothing ("none of its recorded inputs moved"). The check
    names the moved inputs against the manifests as the OS build left them,
    taken before the first build: here a ritz1 that `./rz` rebuilt."""
    sys.path.insert(0, str(INDIUM / "tools"))
    import rebuild_cause

    root = tmp_path / "projects" / "ritz"
    ritz1 = root / "ritz1" / "build" / "ritz1"
    ritz1.parent.mkdir(parents=True)
    (root / "build.py").write_text("driver")
    kernel = tmp_path / "projects" / "harland" / "build" / "debug" / "harland.elf"
    kernel.parent.mkdir(parents=True)

    def record(compiler: bytes, binary: bytes) -> str:
        ritz1.write_bytes(compiler)
        return json.dumps({"binary_sha256": hashlib.sha256(binary).hexdigest(),
                           "compiler": "ritz1",
                           "compiler_hash": rebuild_cause.ritz1_compiler_hash(root, ritz1)})

    rebuilt = tmp_path / "rebuilt.manifest.json"
    rebuilt.write_text(record(b"ritz1 rebuilt", b"kernel rebuilt"))
    Path(f"{kernel}.manifest.json").write_text(record(b"ritz1 handed over", b"kernel"))
    kernel.write_bytes(b"kernel")
    finish_then_report = (f"printf 'ritz1 rebuilt' > '{ritz1}'; "
                          f"printf 'kernel rebuilt' > '{kernel}'; "
                          f"cp '{rebuilt}' '{kernel}.manifest.json'; "
                          'echo "  🔨 harland <- kernel/main.ritz (x86_64-unknown-none, 6 asm files)"')
    r, _ = _run_home_rebuild(tmp_path, "1", finish_then_report)
    assert r.returncode == 1, (r.returncode, r.stdout, r.stderr)
    assert f"moved: compiler ritz1 {ritz1}" in r.stderr, r.stderr
    assert "none of its recorded inputs moved" not in r.stderr, r.stderr


def _alive(pid: int) -> bool:
    """True while `pid` runs (a zombie has stopped running)."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
    except OSError:
        return False


# --------------------------------------------------------------------------
# The scrollback check in the boot driver
# --------------------------------------------------------------------------


def _prism_session():
    sys.path.insert(0, str(INDIUM / "tools"))
    import prism_session

    return prism_session


@pytest.mark.unit
def test_clock_width_is_its_cells_of_the_given_face_and_its_pads():
    """clock.ritz clock_rect: CLOCK_CELLS cells of the face's width and
    CLOCK_PAD on each side. The width comes from the face, not a baked table,
    so the module imports with no font data to read."""
    ps = _prism_session()
    clock = """const CLOCK_PAD: i64 = 4\nconst CLOCK_CELLS: i64 = 5\n"""
    assert ps.clock_width(clock, 12) == 5 * 12 + 2 * 4
    assert ps.clock_width(clock, 11) == 5 * 11 + 2 * 4


@pytest.mark.unit
def test_clock_max_width_is_sized_by_the_large_face():
    """The widest clock panel is in the larger face's cell, the face the
    session paints above LARGE_AT, read from clock.ritz's own constants."""
    ps = _prism_session()
    faces = {"SMALL": (11, 23, {}), "LARGE": (12, 26, {})}
    assert ps.clock_max_w(faces) == ps.clock_width(ps.CLOCK_SRC.read_text(), 12)


def _waits_for_the_numbered_lines_then_reads_scrollback():
    """The last numbered line and the prompt end the output; an earlier line
    is read only once the screen has scrolled back."""
    ps = _prism_session()
    live = [f"line {n}" for n in range(178, 201)] + ["~>"]
    assert ps.numbered_done(live)
    assert not ps.numbered_done(live[:-1]), "output still streaming: no prompt yet"
    assert not ps.numbered_done(["line 1", "/>"])
    lowest = min(ps.numbered_lines(live))
    assert ps.scrolled_back(live, lowest) is None, "the live screen is not scrollback"
    page_up = [f"line {n}" for n in range(155, 179)]
    assert ps.scrolled_back(page_up, lowest) == 155
    assert ps.scrolled_back(page_up + ["line 200"], lowest) is None


def _reads_a_long_line_wrapped_at_the_bottom():
    """The command reaches just into its third row; typed at the bottom row
    it fills whole rows from the prompt down, and one with a letter lost at
    a wrap, or on fewer rows, is not shown."""
    ps = _prism_session()
    width = 160
    letters = ps.long_letters(width, len("~> "))
    typed = "~> echo " + letters
    assert len(typed) == 2 * width + ps.LONG_INTO_ROW
    rows = [typed[i:i + width] for i in range(0, len(typed), width)]
    above = [f"line {n}" for n in range(190, 201)]
    assert len(rows) == ps.LONG_ROWS
    assert ps.long_line_shown(above + rows, letters)
    lost = rows[:]
    lost[0] = lost[0][:-1]
    assert not ps.long_line_shown(above + lost, letters), "a letter lost at the wrap"
    assert not ps.long_line_shown(["~> echo abc"], "abc"), "one row"
    out = [letters[i:i + width] for i in range(0, len(letters), width)]
    assert ps.long_output_shown(above + rows + out + ["~>"], letters)
    assert not ps.long_output_shown(above + rows + out[:-1] + ["~>"], letters), "a row short"
    assert not ps.long_output_shown(above + rows + out, letters), "no prompt after it yet"
    keys = ps.long_keys("ab")
    assert keys == "e c h o spc a b", keys
    edited = ps.LONG_INSERT + letters
    typed_x = "~> echo " + edited
    rows_x = [typed_x[i:i + width] for i in range(0, len(typed_x), width)]
    assert len(rows_x) == ps.LONG_ROWS, "the X keeps it on three rows"
    assert ps.long_line_shown(above + rows_x, edited)
    assert not ps.long_line_shown(above + rows, edited), "no X yet"
    assert ps.LONG_EDIT == "home right right right right right shift-x"


def _tells_a_client_frame_from_the_session_terminal():
    """The nested demo owns the frame: its grey covers the session's first
    text row. The driver fails if the session painted over it (#5444)."""
    ps = _prism_session()
    w, h = 40, 20
    grey = bytes((0x80, 0x80, 0x80)) * (w * h)
    assert ps.top_is_the_client_background(w, h, grey)
    painted = bytearray(grey)
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            i = (y * w + x) * 3
            painted[i:i + 3] = b"\x10\x20\x40"
    assert not ps.top_is_the_client_background(w, h, bytes(painted))


def _frame_with_block(w: int, h: int, cell: tuple[int, int], row: int, col: int) -> bytes:
    """A frame of the tile background with the cursor's solid block, in the
    theme's TERM_CURSOR, painted at grid cell (row, col) of a face whose cell
    is `cell` (width, height), as session/desk.ritz draws it."""
    ps = _prism_session()
    font_w, font_h = cell
    ox, oy = ps.tile_origin(w, h)
    tile_bg = bytes((0x1E, 0x1F, 0x22))
    cursor = bytes(ps.CURSOR)
    pix = bytearray(tile_bg * (w * h))
    for gy in range(font_h):
        for gx in range(font_w):
            x = ox + col * font_w + gx
            y = oy + row * font_h + gy
            i = (y * w + x) * 3
            pix[i:i + 3] = cursor
    return bytes(pix)


@pytest.mark.unit
def test_boot_driver_finds_the_caret_block_at_the_prompt():
    """The terminal cursor is a solid TERM_CURSOR cell one column past the prompt;
    the screendump reader must find it, or the boot fails on text alone."""
    ps = _prism_session()
    w, h = 640, 400
    face = (10, 21, {})
    # `~> `: the caret is one column past the space after `>`.
    rgb = _frame_with_block(w, h, face[:2], 2, 3)
    assert ps.caret_cells(w, h, rgb, face) == [(2, 3)]
    lines = ["", "", "~>"]
    assert ps.caret_problem(lines, [(2, 3)]) is None
    assert ps.caret_problem(["", "", "~/src>"], [(2, 7)]) is None, "the caret follows the directory"
    assert ps.caret_problem(["", "", "hi"], [(2, 3)]) is not None, "a caret off any prompt fails"
    blank = bytes((0x1E, 0x1F, 0x22)) * (w * h)
    assert ps.caret_cells(w, h, blank, face) == [], "a blank screen has no caret"
    assert ps.caret_problem(lines, []) is not None, "no caret fails"
    assert ps.caret_problem(lines, [(2, 5)]) is not None, "a caret in the wrong cell fails"
    assert ps.caret_problem(lines, [(2, 6), (3, 6)]) is not None, "two blocks fail"


@pytest.mark.unit
def test_boot_driver_asserts_echo_before_enter_and_clear():
    """AGAST #5303: the shell on the pty echoes a key before Enter, and
    `clear` leaves the screen blank but for a fresh prompt."""
    ps = _prism_session()
    assert f"{ps.ECHO_PREFIX} {ps.ECHO_REST}" == "e c h o spc h i ret"
    assert ps.echo_started(["~> echo"])
    assert ps.echo_started(["/> echo"])
    assert not ps.echo_started(["~> "])
    assert ps.echo_done(["hi", "~/src>"])
    assert ps.cleared(["/>", "", ""])
    assert not ps.cleared(["~>", "hi"])


@pytest.mark.unit
def test_the_prompt_is_the_working_directory_then_a_chevron_at_line_start():
    """rzsh's prompt is its working directory and `> `: `~`, `~/sub`, an
    absolute path, or `?` when getcwd fails. The harness matches it at a
    line's start, so `>` in command output or before a word is no prompt."""
    ps = _prism_session()
    for line, typed in [("~>", ""), ("~> ", ""), ("/>", ""), ("/etc>", ""), ("?>", ""),
                        ("~/a/b>", ""), ("~> echo hi", "echo hi"), ("/> ls /", "ls /"),
                        ("~/src> echo a > b", "echo a > b"), ("?> pwd", "pwd")]:
        assert ps.prompt_command(line) == typed, line
        assert ps.starts_with_prompt(line), line
        assert ps.is_prompt(line) == (typed == ""), line
    for line in ["> foo", "a> b", "rzsh: x: not found", "a > b", "rzsh> echo hi", "",
                 "/etc>foo", "~foo> x", "hi ~> x", "?? > x"]:
        assert ps.prompt_command(line) is None, line
        assert not ps.starts_with_prompt(line) and not ps.is_prompt(line), line
    assert ps.prompt_width("~>") == 3 and ps.prompt_width("~/src> ls") == 7
    assert ps.prompt_width("/>") == 3 and ps.prompt_width("hi") is None
    assert ps.bare_prompt_count(["~> ls", "a > b", "~>", "/>", "~/src>"]) == 3
    assert ps.ends_at_bare_prompt(["~> cd src", "~/src>", ""])
    assert not ps.ends_at_bare_prompt(["~> echo a > b", "a > b"])
    assert ps.ends_at_command(["~> cd /", "/> sleep 100"], "sleep 100")
    assert ps.doom_leftovers(["~/src> doom", "doom: played", "x", "~/src>"]) == ["x"]


@pytest.mark.unit
def test_prism_session_runs_one_interactive_shell_on_a_pty():
    """AGAST #5303: the session starts `/bin/rzsh` with no `-c`, on a pty
    sized to the grid, with the console raw and the master read without
    blocking. It must not spawn a shell per line. PT6 keeps the spawn in
    term/terminal.ritz, one interactive shell per pane."""
    boot = (PROJECTS / "prism" / "src" / "boot.ritz").read_text()
    terminal = (PROJECTS / "prism" / "src" / "term" / "terminal.ritz").read_text()
    workspace = (PROJECTS / "prism" / "src" / "session" / "workspace.ritz").read_text()
    assert 'const RZSH: StrView = "/bin/rzsh"' in terminal, terminal
    assert "shell_start" in terminal and "pty_open()" in terminal, terminal
    assert "close_slave()" in terminal, terminal
    assert '"-c"' not in boot, "the session's shell is interactive, not rzsh -c"
    assert "term_enter_raw" in boot, "the console's stdin is raw"
    assert "wait_readable" in boot, "the pty master is polled, not blocked on"
    assert "fb_epoch" in boot, "a client that maps the frame owns it"
    assert "ChordAction.Quit =>" in workspace, "Alt+Shift+Q, not the last shell's exit, logs out"


@pytest.mark.unit
def test_logout_returns_to_the_login_in_the_same_process():
    """AGAST #5564, #6260: Alt+Shift+Q ends the desktop, and the session
    loops back to its login instead of restarting the shell or exiting, so
    the display stays with the one process that announces its pid."""
    boot = (PROJECTS / "prism" / "src" / "boot.ritz").read_text()
    assert "ws.logged_out()" in boot, boot
    assert "DesktopEnd.LoggedOut => true" in boot, boot
    assert 'print("prism: login up, pid {sys_getpid()}\\n")' in boot, boot
    assert 'print("prism: logged out\\n")' in boot, boot


@pytest.mark.unit
def test_boot_script_requires_logout_and_a_second_login():
    """The gate covers a failed and a successful login onto an empty desktop,
    the last terminal's exit keeping the session, Alt+Shift+Q back to the
    login, and the same session pid on both logins (AGAST #6260)."""
    text = BOOT_SCRIPT.read_text()
    for marker in ("DENIED", "DESKTOP empty with the clock, no terminal",
                   "SESSION exit closed the last terminal, the desktop stays",
                   "QUIT Alt+Shift+Q logged out", "LOGOUT the login came back",
                   "RELOGIN denied a wrong password", "RELOGIN terminal"):
        assert f'"{marker}"' in text, marker
    assert "same_session_pid" in text and "prism: logged out" in text, text
    ps = _prism_session()
    assert ps.LAST_EXIT == "e x i t ret", ps.LAST_EXIT
    assert ps.ALT_SHIFT_Q == "alt-shift-q", ps.ALT_SHIFT_Q


@pytest.mark.integration
def test_same_session_pid_needs_two_logins_by_one_process(tmp_path):
    """The gate's pid check, run on sample COM1 transcripts."""
    import subprocess

    text = BOOT_SCRIPT.read_text()
    start = text.index("login_pids() {")
    end = text.index("frame_time() {")
    helpers = text[start:end]
    cases = {
        "prism: login up, pid 7\nprism: logged out\nprism: login up, pid 7\n": 0,
        "prism: login up, pid 7\nprism: logged out\nprism: login up, pid 9\n": 1,
        "prism: login up, pid 7\n": 1,
        "": 1,
    }
    for log, want in cases.items():
        serial = tmp_path / "serial.log"
        serial.write_text(log)
        script = helpers + f'same_session_pid "$(login_pids {serial})"\n'
        got = subprocess.run(["bash", "-c", script]).returncode
        assert got == want, (log, got)


@pytest.mark.unit
def test_boot_script_requires_echo_before_enter_and_clear():
    text = BOOT_SCRIPT.read_text()
    assert "ECHO before Enter" in text, text
    assert "CLEAR" in text, text


@pytest.mark.unit
def test_prism_image_stages_the_numbered_fixture():
    """The boot driver runs /test/numbered to fill the scrollback."""
    assert _image()["/test/numbered"].bin == "numbered"
    tier1 = PROJECTS / "harland" / "tier1" / "ritz.toml"
    bins = {b["name"] for b in tomllib.loads(tier1.read_text())["bin"]}
    assert "numbered" in bins
    assert _prism_session().NUMBERED.startswith("slash t e s t slash n u m b e r e d spc")


@pytest.mark.unit
def test_boot_driver_drives_tab_completion_in_an_interactive_rzsh():
    """The shell on the pty is interactive from login; boot.ritz forwards
    the keys, so TAB reaches rzsh (AGAST #5470)."""
    ps = _prism_session()
    assert ps.TAB_COMMAND.endswith(" tab"), "the command completion ends in TAB"
    assert ps.TAB_PATH.endswith(" tab"), "the path completion ends in TAB"
    assert ps.TAB_COMMAND.startswith("e c "), "ec<TAB>"
    assert ps.TAB_PATH.startswith("c a t spc slash e t "), "cat /et<TAB>"
    assert ps.TAB_COMMAND_TEXT == "echo"
    assert ps.TAB_PATH_TEXT == "cat /etc/"
    assert ps.ends_at_command(["~> echo"], ps.TAB_COMMAND_TEXT)
    assert ps.ends_at_command(["/> cat /etc/"], ps.TAB_PATH_TEXT)
    source = (INDIUM / "tools" / "prism_session.py").read_text()
    assert 'phase = "tab-command"' in source
    assert 'phase = "tab-path"' in source


# --------------------------------------------------------------------------
# The vkcube guest surface in the boot driver
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_boot_driver_splits_the_canvas_like_the_layout():
    """The driver's pane geometry is session/tile.ritz's: two panes and
    the gap span the canvas, either way."""
    ps = _prism_session()
    w, h = 1600, 900
    left = ps.pane_rect("columns", 0, w, h)
    right = ps.pane_rect("columns", 1, w, h)
    assert left[0] + left[2] + ps.GAP == right[0]
    assert right[0] + right[2] == w - left[0]
    top = ps.pane_rect("rows", 0, w, h)
    bottom = ps.pane_rect("rows", 1, w, h)
    assert top[1] + top[3] + ps.GAP == bottom[1]
    assert bottom[1] + bottom[3] == h - top[1]
    # The content rect is the pane inset by the tile's padding.
    x, y, cw, ch = ps.content_rect(right)
    assert (x, y) == (right[0] + ps.PAD, right[1] + ps.PAD)
    assert (cw, ch) == (right[2] - 2 * ps.PAD, right[3] - 2 * ps.PAD)


@pytest.mark.unit
def test_boot_driver_reads_the_cube_by_its_face_colours():
    """A synthetic frame: the cube's flat face colours are found inside its
    pane, and a colour outside is not the cube."""
    ps = _prism_session()
    w, h = 20, 10
    pixels = bytearray((0x1E, 0x1F, 0x22)) * (w * h)
    for y in range(3, 7):
        for x in range(12, 17):
            i = (y * w + x) * 3
            pixels[i:i + 3] = b"\xFF\x00\x00"      # the red face
    rgb = bytes(pixels)
    pane = (10, 0, 10, h)
    bounds = ps.cube_bounds(rgb, w, pane)
    # CUBE_STEP is 2, so the box is the sampled face pixels.
    assert bounds == (12, 4, 17, 7, 6), bounds
    assert ps.cube_inside(bounds, pane)
    # A face colour outside the scanned pane is not seen.
    assert ps.cube_bounds(rgb, w, (0, 0, 10, h)) is None


@pytest.mark.unit
def test_vkcube_request_is_the_same_bytes_in_rzsh_and_the_session():
    """rzsh asks the session for the guest tile with a private OSC; both
    sides spell the same request, so the trigger cannot drift (AGAST #5465)."""
    rzsh = (PROJECTS / "rzsh" / "src" / "common.ritz").read_text()
    osc = (PROJECTS / "prism" / "src" / "session" / "guest_osc.ritz").read_text()
    assert r'"\e]5465;vkcube\x07"' in rzsh, "rzsh writes the request"
    assert r'OSC_PREFIX: StrView = "\e]5465;"' in osc, "the session keys on the prefix"
    assert 'VKCUBE: StrView = "vkcube"' in osc, "the session knows the name"


# --------------------------------------------------------------------------
# The Indium art: what the boot driver expects the session to draw
# --------------------------------------------------------------------------


def _prism_art():
    sys.path.insert(0, str(INDIUM / "tools"))
    import prism_art

    return prism_art


@pytest.mark.unit
def test_art_stage_at_the_boot_mode_matches_the_session():
    """The numbers prism/test/test_session.ritz pins for stage_layout at
    1600x900: the driver's copy of the arithmetic gives the same. The cell
    is angelo's LARGE_PX face, the one 1600 wide draws, as `mono-face` prints
    it: pinned beside the numbers it yields, as the Ritz test pins them."""
    pa = _prism_art()
    font_w, font_h = 11, 23
    stage = pa.stage_layout(pa.load_consts(), 1254, 1254, GOP_WIDTH, GOP_HEIGHT, font_w, font_h)
    assert stage.cover.off_y == 380
    assert stage.bar == (400, 795, 800, 6)
    assert stage.field == (658, 829, 284, 43)


@pytest.mark.unit
def test_art_cover_samples_as_the_session_scales():
    """The doubling case prism/test/test_picture.ritz pins: black then red,
    2x1 to 4x2, sampled at pixel centres."""
    pa = _prism_art()
    pic = pa.Picture(2, 1, bytes((0, 0, 0, 0xFF, 0, 0)))
    cover = pa.Cover.new(2, 1, 4, 2)
    assert [cover.sample(pic, x, 0)[0] for x in range(4)] == [0, 0x3F, 0xBF, 0xFF]
    assert cover.sample(pic, 3, 1) == (0xFF, 0, 0)
    square = pa.Cover.new(1254, 1254, 1600, 900)
    assert (square.scaled_w(), square.scaled_h(), square.off_y) == (1600, 1600, 350)


@pytest.mark.unit
def test_art_mix_matches_the_session():
    pa = _prism_art()
    assert pa.mix((0x10, 0x20, 0x30), (0xFF, 0xFF, 0xFF), 0) == (0x10, 0x20, 0x30)
    assert pa.mix((0x10, 0x20, 0x30), (0xFF, 0xFF, 0xFF), 255) == (0xFF, 0xFF, 0xFF)
    assert pa.mix((0, 0, 0), (0xFF, 0, 0), 51) == (0x33, 0, 0)


@pytest.mark.unit
def test_art_over_matches_iris():
    """The greeter's bar is Iris's premultiplied blend, which rounds each
    term (iris/lib/core/color.ritz): the bar's tint over the test art's red
    channel is 0x67, where the session's mix gives 0x66
    (prism/test/test_greeter.ritz pins the same pixel)."""
    pa = _prism_art()
    assert pa.over((0x10, 0x20, 0x30), (0xFF, 0xFF, 0xFF), 0) == (0x10, 0x20, 0x30)
    assert pa.over((0x10, 0x20, 0x30), (0xFF, 0xFF, 0xFF), 255) == (0xFF, 0xFF, 0xFF)
    assert pa.over((0x33, 0, 0), (0x7E, 0, 0), 176) == (0x67, 0, 0)
    assert pa.mix((0x33, 0, 0), (0x7E, 0, 0), 176) == (0x66, 0, 0)


@pytest.mark.unit
def test_art_png_decoder_reads_filtered_rows_and_writes_xrgb(tmp_path):
    """The harness's PNG decoder on a 2x2 RGB PNG whose rows use the Sub
    and Paeth filters, and on its RGBA form; and the same picture as the
    pre-decoded splash the image ships (prism session/art.ritz's `.xrgb`):
    XRGB, the edges as little-endian u32, then each pixel as a
    little-endian 0x00RRGGBB word."""
    import struct
    import zlib

    art_png = _prism_art()

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))

    def png(colour: int, rows: bytes) -> bytes:
        ihdr = struct.pack(">IIBBBBB", 2, 2, 8, colour, 0, 0, 0)
        return (art_png.PNG_MAGIC + chunk(b"IHDR", ihdr)
                + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))

    # Row 0, Sub: (10,20,30) then (+5,+5,+5). Row 1, Paeth: the pixel above
    # each, plus one.
    rgb_rows = bytes([1, 10, 20, 30, 5, 5, 5, 4, 1, 1, 1, 1, 1, 1])
    want = bytes([10, 20, 30, 15, 25, 35, 11, 21, 31, 16, 26, 36])
    assert art_png.decode_png(png(2, rgb_rows)) == (2, 2, want)
    rgba_rows = bytes([0, 10, 20, 30, 255, 15, 25, 35, 255,
                       0, 11, 21, 31, 0, 16, 26, 36, 0])
    assert art_png.decode_png(png(6, rgba_rows)) == (2, 2, want)
    with pytest.raises(ValueError):
        art_png.decode_png(b"GIF89a")
    src = tmp_path / "art.png"
    src.write_bytes(png(2, rgb_rows))
    out = tmp_path / "art.xrgb"
    assert art_png.main(["xrgb", str(src), str(out)]) == 0
    words = bytes([30, 20, 10, 0, 35, 25, 15, 0, 31, 21, 11, 0, 36, 26, 16, 0])
    assert out.read_bytes() == b"XRGB" + bytes([2, 0, 0, 0, 2, 0, 0, 0]) + words


@pytest.mark.unit
def test_wallpaper_check_skips_the_desktop_indicator():
    """The desktop indicator's dots sit in the top margin over the wallpaper
    (session/tile.ritz desktop_dot): the check passes with them painted, and
    still fails on any other margin pixel that is not the wallpaper."""
    ps = _prism_session()
    pa = _prism_art()
    width, height = 1920, 1080
    paper = (0x20, 0x40, 0x60)
    frame = bytearray(bytes(paper) * (width * height))

    def paint(x: int, y: int, rgb: tuple[int, int, int]) -> None:
        frame[(y * width + x) * 3:(y * width + x) * 3 + 3] = bytes(rgb)

    class Plain:
        wallpaper = pa.Picture(1, 1, bytes(paper))

    x0, y0, x1, y1 = ps.dot_row(width, height)
    for y in range(y0, y1):
        for x in range(x0, x1):
            paint(x, y, (0xA0, 0xA4, 0xAA))
    clock_w = ps.clock_width(ps.CLOCK_SRC.read_text(), 12)
    assert ps.Art.wallpaper_shown(Plain(), width, height, bytes(frame), clock_w)
    paint(0, 0, (0xFF, 0, 0))
    assert not ps.Art.wallpaper_shown(Plain(), width, height, bytes(frame), clock_w)


# --------------------------------------------------------------------------
# Key-to-frame at the v1 login, the one `make prism` boots
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_v1_login_times_each_key_of_both_wrong_passwords():
    """The session boots (`make prism`'s mode) type each wrong password one
    key at a time, timed send-key to frame, at the first login and at the
    login after the logout; the gate requires both KEYLAG lines, on KVM
    where the host has it (accel.sh). The budget is 250 ms under TCG,
    100 ms under KVM; prism_m1.py shares the helpers. Read from guest
    memory, KVM keys took 1-45 ms on a quiet host and up to 66 ms beside a
    gate's unit tests, so the KVM budget holds a loaded gate and is still
    well inside TCG's."""
    ps = _prism_session()
    for argv, kvm in ((["-cpu", "Haswell-v1"], False), (["-enable-kvm"], True),
                      (["-accel", "kvm"], True), (["-accel", "tcg"], False),
                      (["-machine", "q35,accel=kvm"], True),
                      (["-machine", "q35,kernel-irqchip=split"], False)):
        assert ps.uses_kvm(argv) == kvm, argv
    assert ps.key_budget_ms(["-enable-kvm"], None) == 100.0
    assert ps.key_budget_ms([], None) == 250.0
    assert ps.key_budget_ms([], 75.0) == 75.0
    assert ps.key_tokens("n o p e ret") == ["n", "o", "p", "e"]

    ok, line = ps.keylag_verdict("login", [12.0, 40.4, 9.0], 250.0)
    assert ok and line == ("KEYLAG login: key-to-frame 12 ms on all but the slowest key "
                           "(max 40 ms), budget 250 ms (keys: 12, 40, 9 ms)"), line
    # One host scheduling spike among the keys is not the guest's lag
    # (train 2's re-gate: 30, 373, 34, 30 ms under host load 9-11).
    ok, line = ps.keylag_verdict("login", [30.0, 373.0, 34.0, 30.0], 250.0)
    assert ok and line.startswith("KEYLAG login: key-to-frame 34 ms on all but the slowest key (max 373 ms)"), line
    # A second slow key is a lag, whichever keys they are.
    ok, line = ps.keylag_verdict("relogin", [12.0, 260.0, 9.0, 255.0], 250.0)
    assert not ok and line == ("relogin: key-to-frame 255 ms on 2 of 4 keys over the 250 ms "
                               "budget (keys: 12, 260, 9, 255 ms)"), line
    # A guest whose key path slows every key fails, the spike allowance aside.
    ok, line = ps.keylag_verdict("login", [400.0, 380.0, 390.0, 410.0], 250.0)
    assert not ok and "on 4 of 4 keys over the 250 ms budget" in line, line
    # Too few keys to spare one: each key is judged.
    ok, line = ps.keylag_verdict("relogin", [260.0], 250.0)
    assert not ok and line.startswith("relogin: key-to-frame 260 ms on 1 of 1 keys over"), line
    # The time the host held QEMU, or the harness, off the CPU while a key
    # was on its way is not the guest's (skronk under 24 CPU burners).
    lags, held = [438.0, 307.0, 1352.0, 395.0], [400.0, 290.0, 1300.0, 350.0]
    ok, line = ps.keylag_verdict("login", lags, 100.0, held)
    assert ok and line.startswith("KEYLAG login: key-to-frame 45 ms on all but the slowest key"), line
    assert "the host held QEMU 400, 290, 1300, 350 ms of them" in line, line
    # A hold that leaves the key over the budget is the guest's.
    ok, line = ps.keylag_verdict("login", lags, 100.0, [0.0, 0.0, 1300.0, 0.0])
    assert not ok and "on 3 of 4 keys over the 100 ms budget" in line, line

    # The field's pixels, row after row: a change outside it is not a key.
    w = 4
    rgb = bytes(range(w * 3 * 3))
    want = rgb[(1 * w + 1) * 3:(1 * w + 3) * 3] + rgb[(2 * w + 1) * 3:(2 * w + 3) * 3]
    assert ps.rect_rgb(w, rgb, (1, 1, 2, 2)) == want

    source = (INDIUM / "tools" / "prism_session.py").read_text()
    for tag in ("login", "relogin"):
        call = (f'type_timed(qmp, shots, art, face, WRONG, "{tag}", key_budget, deadline, '
                f'serial_log, qemu.pid)')
        assert source.count(call) == 1, tag
        # Each login's keys are timed after the same settle:
        # the relogin's first key right after the logout is not the login's.
        settle = source[:source.index(call)]
        settle = settle[settle.rindex('if phase == "logout"' if tag == "relogin" else 'if phase == "login":'):]
        assert "login_settle_at = time.monotonic() + LOGIN_SETTLE_S" in settle, tag
        assert "time.monotonic() >= login_settle_at" in settle, tag
    assert "fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(WRONG))" not in source
    text = BOOT_SCRIPT.read_text()
    assert '"KEYLAG login" "KEYLAG relogin"' in text, text
    assert '"${ACCEL_ARGS[@]}" -smp 4' in text, "the session machine boots on accel.sh's choice"
    m1 = (INDIUM / "tools" / "prism_m1.py").read_text()
    for name in ("def uses_kvm", "def key_budget_ms", "def key_tokens", "KEY_BUDGET_TCG_MS = "):
        assert name not in m1, f"prism_m1.py duplicates {name}"


# --------------------------------------------------------------------------
# The key timings' field probe
# --------------------------------------------------------------------------

# QEMU's std VGA as query-pci reports it, BAR 0 its linear framebuffer.
_LFB = 0x80000000


def _pci_device(vendor: int, device: int, cls: int, bar0: int, bridge=None) -> dict:
    dev = {"class_info": {"class": cls}, "id": {"vendor": vendor, "device": device},
           "regions": [{"bar": 0, "type": "memory", "address": bar0, "size": 16 << 20}]}
    if bridge is not None:
        dev["pci_bridge"] = {"devices": bridge}
    return dev


class _FakeVga:
    """A machine's screen as QMP sees it: `query-pci`, `pmemsave` of the
    32-bpp XRGB framebuffer at `lfb` (rows `stride` bytes apart), and
    `screendump` of the same pixels as a PPM. `pci` is query-pci's devices;
    `skew` makes the screendump show other pixels than the framebuffer, as
    a display that is not the VGA's would."""

    def __init__(self, width: int, height: int, pci: list[dict], stride: int | None = None,
                 skew: bool = False):
        self.width, self.height = width, height
        self.stride = stride or width * 4
        self.fb = bytearray(self.stride * height)
        for i in range(0, len(self.fb), 4):
            self.fb[i:i + 4] = bytes((i // 4 % 251, i // 4 % 241, i // 4 % 239, 0))
        self.pci, self.skew = pci, skew
        self.calls: list[str] = []

    def put(self, x: int, y: int, rgb: tuple[int, int, int]) -> None:
        r, g, b = rgb
        self.fb[y * self.stride + x * 4:y * self.stride + x * 4 + 4] = bytes((b, g, r, 0))

    def call(self, cmd: str, **args) -> dict:
        self.calls.append(cmd)
        if cmd == "query-pci":
            return {"return": [{"bus": 0, "devices": self.pci}]}
        if cmd == "query-memory-size-summary":
            return {"error": {"desc": "the framebuffer is all this fake models"}}
        if cmd == "pmemsave":
            off = args["val"] - _LFB
            if off < 0 or off + args["size"] > len(self.fb):
                return {"error": {"desc": "out of range"}}
            Path(args["filename"]).write_bytes(bytes(self.fb[off:off + args["size"]]))
            return {"return": {}}
        if cmd == "screendump":
            rgb = bytearray()
            for y in range(self.height):
                for x in range(self.width):
                    b, g, r, _ = self.fb[y * self.stride + x * 4:y * self.stride + x * 4 + 4]
                    rgb += bytes((r ^ 0xFF, g, b) if self.skew else (r, g, b))
            Path(args["filename"]).write_bytes(
                f"P6\n{self.width} {self.height}\n255\n".encode() + bytes(rgb))
            return {"return": {}}
        raise AssertionError(cmd)


_STD_VGA = _pci_device(0x1234, 0x1111, 0x0300, _LFB)


class _FakeRam(_FakeVga):
    """A virtio-gpu machine's RAM as QMP sees it: `query-memory-size-summary`
    and `pmemsave` anywhere in it, zeros but for the guest frame at `at`,
    whose X bytes are `pad`, and any decoy rows."""

    def __init__(self, width: int, height: int, pci: list[dict], at: int,
                 pad: int = 0, skew: bool = False):
        super().__init__(width, height, pci, skew=skew)
        for i in range(3, len(self.fb), 4):
            self.fb[i] = pad
        self.at, self.pad = at, pad
        self.size = at + len(self.fb) + 0x2000
        self.decoys: dict[int, bytes] = {}

    def put(self, x: int, y: int, rgb: tuple[int, int, int]) -> None:
        super().put(x, y, rgb)
        self.fb[y * self.stride + x * 4 + 3] = self.pad

    def busiest_row(self) -> int:
        """The row with the most distinct pixels, the one a search keys on."""
        rows = [self.fb[y * self.stride:(y + 1) * self.stride] for y in range(self.height)]
        return max(range(self.height), key=lambda y: len({bytes(rows[y][i:i + 3])
                                                          for i in range(0, self.stride, 4)}))

    def decoy(self, addr: int, row: int) -> None:
        """A copy of one row of the frame at `addr`, outside the frame."""
        self.decoys[addr] = bytes(self.fb[row * self.stride:(row + 1) * self.stride])

    def call(self, cmd: str, **args) -> dict:
        if cmd == "query-memory-size-summary":
            self.calls.append(cmd)
            return {"return": {"base-memory": self.size}}
        if cmd == "pmemsave":
            self.calls.append(cmd)
            start, size = args["val"], args["size"]
            if start < 0 or start + size > self.size:
                return {"error": {"desc": "out of range"}}
            ram = bytearray(self.size)
            for addr, data in self.decoys.items():
                ram[addr:addr + len(data)] = data
            ram[self.at:self.at + len(self.fb)] = self.fb
            Path(args["filename"]).write_bytes(bytes(ram[start:start + size]))
            return {"return": {}}
        return super().call(cmd, **args)


@pytest.mark.unit
def test_field_probe_reads_the_field_straight_from_the_vga_framebuffer(tmp_path):
    """Under KVM a key reaches the screen well inside 50 ms, but a 1600x900
    screendump costs 25-45 ms and a 1920x1080 one more, so a probe that
    screendumps measures itself. The key timings read the field's rows out
    of QEMU's std VGA framebuffer with pmemsave instead, once its bytes are
    proved to be the screendump's: the same pixels, a fraction of the cost.
    The VGA is found by query-pci, behind a bridge too."""
    ps = _prism_session()
    assert ps.vga_lfb_address(_FakeVga(8, 6, [_STD_VGA])) == _LFB
    behind = [_pci_device(0x8086, 0x29c0, 0x0604, 0, bridge=[_STD_VGA])]
    assert ps.vga_lfb_address(_FakeVga(8, 6, behind)) == _LFB
    vgpu = _pci_device(0x1af4, 0x1050, 0x0380, 0xc0000000)
    assert ps.vga_lfb_address(_FakeVga(8, 6, [vgpu])) is None

    vga = _FakeVga(16, 10, [_STD_VGA])
    rect = (3, 2, 5, 4)
    probe = ps.FieldProbe(vga, tmp_path / "key.ppm", rect)
    assert probe.how == "framebuffer", probe.how
    w, _h, rgb = ps.screendump(vga, tmp_path / "check.ppm")
    assert probe.read() == ps.rect_rgb(w, rgb, rect)
    vga.calls.clear()
    before = probe.read()
    assert vga.calls == ["pmemsave"], vga.calls
    vga.put(0, 0, (1, 2, 3))  # outside the field: not a key
    assert probe.read() == before
    vga.put(5, 4, (1, 2, 3))  # inside it
    after = probe.read()
    assert after != before
    w, _h, rgb = ps.screendump(vga, tmp_path / "check.ppm")
    assert after == ps.rect_rgb(w, rgb, rect)


@pytest.mark.unit
def test_field_probe_screendumps_what_it_cannot_prove_from_the_framebuffer(tmp_path):
    """A machine with no std VGA (the virtio-gpu boot), or one whose
    framebuffer bytes are not the screendump's (another stride, another
    display), is read from the screendump, as before: the probe never
    times a key on pixels it has not checked are the screen's."""
    ps = _prism_session()
    rect = (1, 1, 4, 3)
    vgpu = _pci_device(0x1af4, 0x1050, 0x0380, 0xc0000000)
    for vga in (_FakeVga(12, 8, [vgpu]), _FakeVga(12, 8, [_STD_VGA], stride=64),
                _FakeVga(12, 8, [_STD_VGA], skew=True)):
        probe = ps.FieldProbe(vga, tmp_path / "key.ppm", rect)
        assert probe.how == "screendump", probe.how
        w, _h, rgb = ps.screendump(vga, tmp_path / "check.ppm")
        assert probe.read() == ps.rect_rgb(w, rgb, rect)
        vga.calls.clear()
        probe.read()
        assert vga.calls == ["screendump"], vga.calls


@pytest.mark.unit
def test_field_probe_reads_a_virtio_gpu_field_from_the_guest_frame(tmp_path):
    """A virtio-gpu has no framebuffer BAR: the device presents a guest
    frame, which the kernel logs on COM1 (`Frame: 0x<phys>, <pitch> bytes a
    row`) beside its scanout. Given that, the probe reads the field out of
    the guest frame, proved against a screendump as on VGA; a pitch that
    is not the frame's falls back to the screendump."""
    ps = _prism_session()
    log = ("  [OK] VirtIO GPU\n      Scanout 0: 1920x1080, 1 scanouts, 0 capsets\n"
           "      Frame: 0x80000000, 64 bytes a row\n      Features: ...\n")
    assert ps.guest_frame(log) == (_LFB, 64)
    assert ps.guest_frame("  [OK] VirtIO GPU\n") is None
    serial = tmp_path / "serial.log"
    serial.write_text(log)
    argv = ["-vga", "none", "-serial", f"file:{serial}", "-display", "none"]
    assert ps.serial_file(argv) == serial
    assert ps.serial_file(["-serial", "none"]) is None

    vgpu = _pci_device(0x1af4, 0x1050, 0x0380, 0xc0000000)
    rect = (2, 1, 5, 3)
    machine = _FakeVga(16, 8, [vgpu], stride=64)
    probe = ps.FieldProbe(machine, tmp_path / "key.ppm", rect, frame=(_LFB, 64))
    assert probe.how == "guest frame", probe.how
    w, _h, rgb = ps.screendump(machine, tmp_path / "check.ppm")
    assert probe.read() == ps.rect_rgb(w, rgb, rect)
    machine.put(3, 2, (9, 9, 9))
    w, _h, rgb = ps.screendump(machine, tmp_path / "check.ppm")
    assert probe.read() == ps.rect_rgb(w, rgb, rect)
    probe = ps.FieldProbe(machine, tmp_path / "key.ppm", rect, frame=(_LFB, 48))
    assert probe.how == "screendump", probe.how

    # The line the probe reads is the kernel's, after the scanout line.
    gpu = (PROJECTS / "harland" / "kernel" / "src" / "drivers" / "virtio" / "gpu.ritz").read_text()
    boot = gpu[gpu.index("pub fn virtio_gpu_boot()"):]
    assert 'klog("      Frame: 0x")' in boot and 'klog(" bytes a row\\n")' in boot, boot[:1500]


    # No COM1 (`make prism`'s machine): the probe finds the frame in guest
    # RAM by the screen's pixels, at whatever X byte the session writes, and
    # takes it only where rows across the screen match, so a copy of one
    # row elsewhere (a client's buffer) is passed over.
    for pad in (0x00, 0xFF):
        ram = _FakeRam(16, 8, [vgpu], at=0x3000, pad=pad)
        ram.decoy(0x1000, row=ram.busiest_row())
        assert ps.locate_guest_frame(ram, tmp_path / "find.ppm", chunk=0x800) == (0x3000, 64)
        probe = ps.FieldProbe(ram, tmp_path / "key.ppm", rect)
        assert probe.how == "guest frame", probe.how
        ram.put(3, 2, (9, 9, 9))
        w, _h, rgb = ps.screendump(ram, tmp_path / "check.ppm")
        assert probe.read() == ps.rect_rgb(w, rgb, rect)
    blank = _FakeRam(16, 8, [vgpu], at=0x3000)
    blank.fb[:] = bytes(len(blank.fb))
    assert ps.locate_guest_frame(blank, tmp_path / "find.ppm", chunk=0x800) is None
    elsewhere = _FakeRam(16, 8, [vgpu], at=0x3000, skew=True)
    assert ps.locate_guest_frame(elsewhere, tmp_path / "find.ppm", chunk=0x800) is None
    assert ps.FieldProbe(elsewhere, tmp_path / "key.ppm", rect).how == "screendump"

@pytest.mark.unit
def test_a_gl_display_is_read_from_the_guest_frame(tmp_path):
    """AGAST #6352: a Venus machine's display is GL (egl-headless), and QEMU
    screendumps a GL scanout as `no surface`. The screen is then the guest
    frame the kernel names on COM1, read whole with pmemsave at the
    scanout's size, rows `pitch` bytes apart, as the screendump's PPM."""
    ps = _prism_session()
    log = ("      Scanout 0: 4x3, 1 scanouts, 3 capsets\n"
           "      Frame: 0x80000000, 32 bytes a row\n")
    assert ps.guest_screen(log) == (_LFB, 32, 4, 3)
    assert ps.guest_screen("      Frame: 0x80000000, 32 bytes a row\n") is None
    serial = tmp_path / "serial.log"
    serial.write_text(log)
    machine = _FakeVga(8, 3, [], stride=32)
    machine.put(1, 2, (10, 20, 30))
    shot = tmp_path / "shot.ppm"
    assert ps.guest_screendump(machine, serial, shot)
    width, height, rgb = ps.fbcon_screen.read_ppm(shot.read_bytes())
    assert (width, height) == (4, 3)
    assert rgb[(2 * 4 + 1) * 3:(2 * 4 + 1) * 3 + 3] == bytes((10, 20, 30))
    assert not ps.guest_screendump(machine, tmp_path / "none.log", shot)
    serial.write_text("      Scanout 0: 4x9, 1 scanouts, 3 capsets\n"
                      "      Frame: 0x80000000, 32 bytes a row\n")
    assert not ps.guest_screendump(machine, serial, shot), "past the frame"


@pytest.mark.unit
def test_the_vulkan_sweep_is_judged_on_every_line_it_showed():
    """AGAST #6352, #6356: `vulkan-samples sweep` in the Prism terminal
    passes once it has opened the Venus device, passed hello_triangle and
    printed a tally with no failed sample, judged on every line seen while
    the catalog scrolled past. A sample the host's device cannot run is a
    skip, not a failure; a refused open or a denied capability fails it at
    once."""
    ps = _prism_session()
    device = "device Virtio-GPU Venus (Intel(R) Graphics (RPL-S))"
    running = ["~> vulkan-samples sweep", device, "sample hello_triangle pass"]
    assert ps.sweep_verdict(running) is None
    skipped = running + ["sample hpp_mesh_shading skip mesh shaders are not on this device"]
    assert ps.sweep_verdict(skipped) is None
    passed = "80 samples passed, 34 skipped"
    assert ps.sweep_verdict(skipped + [passed]) == (True, f"{device}: {passed}")
    fatal = "sample hpp_ray_tracing fail device rejected the sample: venus ring is fatal"
    failed = "1 samples failed, 79 passed, 34 skipped"
    ok, why = ps.sweep_verdict(skipped + [fatal, failed])
    assert not ok and failed in why and fatal in why, why
    ok, why = ps.sweep_verdict(running + [failed])
    assert not ok and why == failed, "the failing line scrolled past unseen"
    ok, why = ps.sweep_verdict(skipped + [fatal, passed])
    assert not ok and fatal in why, "a failure on screen outweighs the tally"
    for refused in ("sample sweep fail this process has no GPU capability",
                    "sample sweep fail no virtio-gpu: boot with a Venus GPU (make prism GPU=venus)",
                    "sample sweep fail device rejected the sample: virtio submit: Operation not permitted (errno 1)"):
        assert ps.sweep_verdict(running[:1] + [refused, "1 samples failed, 0 passed, 0 skipped"]) == (False, refused)
    ok, why = ps.sweep_verdict(["/> vulkan-samples sweep", passed])
    assert not ok and "no `device Virtio-GPU Venus` line" in why, why
    ok, why = ps.sweep_verdict(running[:2] + ["sample hello_triangle skip ray tracing is not on this device", passed])
    assert not ok and "hello_triangle pass" in why, why
    assert ps.sweep_verdict(running + ["114 samples passed"]) is None, "the old tally is not this sweep's"


@pytest.mark.unit
def test_every_key_timing_reads_the_field_through_the_probe():
    """The v1 login (login, relogin) and the M1.5 greeter time their keys on
    FieldProbe reads, and say which read they timed on."""
    ps_src = (INDIUM / "tools" / "prism_session.py").read_text()
    m1_src = (INDIUM / "tools" / "prism_m1.py").read_text()
    for name, src, fn in (("prism_session.py", ps_src, "def type_timed("),
                          ("prism_m1.py", m1_src, "def key_to_frame(")):
        body = src[src.index(fn):]
        body = body[:body.index("\ndef ", 1) if "\ndef " in body[1:] else len(body)]
        assert "FieldProbe(" in body, name
        assert ".read()" in body, name
        assert "probe.how" in src, name


@pytest.mark.unit
def test_gate_overlaps_the_prism_stages_as_pooled_boot_steps():
    """The Prism stages run as several `Boot ...` steps, so the boot pool
    overlaps them beside the gate's other boots instead of ~10 minutes in
    one step. Each step names its stages, so a stage added to
    ALL_STAGES must be placed in a step, and no step runs more than a third
    of them. They share the pool's `prism` lane, which limits how many run
    at once (boot_pool.next_job): seven at the pool's full width overloaded a
    gate host (/home's 1 MiB save took 2.7 s, an MSI-X boot failed and an
    authd unit test timed out beside them)."""
    steps = _steps()
    prism = [steps[i] for i in _indices(steps, BOOT_SCRIPT_PATH)]
    assert len(prism) >= 4, [s["name"] for s in prism]
    assert len({s["name"] for s in prism}) == len(prism)
    for step in prism:
        assert step["name"].startswith("Boot "), step["name"]
        assert re.search(r"PRISM_STAGES=", step["run"]), step["run"]
        assert len(_step_stages(step["run"])) <= len(_all_stages()) // 3, step["name"]
        lane = ci_local.boot_lane(ci_local.Step("build-all", step["name"], step["run"], "."))
        assert lane == "prism", step["name"]
    other = ci_local.Step("build-all", "Boot into Prism on fakelan and ping a name",
                          "bash projects/indium/tools/test_prism_ping_boot.sh", ".")
    assert ci_local.boot_lane(other) is None, "a boot outside test_prism_boot.sh took the lane"
    text = BOOT_SCRIPT.read_text()
    assert "PRISM_ACCEL" not in text, "the accelerator is accel.sh's choice"


def _decode_by_pixel(width, height, rgb, face, origin, cols, rows):
    """The session decoder as it reads one pixel at a time: the reference
    the cached decoder must agree with."""
    ps = _prism_session()
    font_w, font_h, glyphs = face
    area = font_w * font_h
    ox, oy = origin
    lines = []
    for row in range(rows):
        chars = []
        for col in range(cols):
            x0, y0 = ox + col * font_w, oy + row * font_h
            samples = [ps.luma(rgb, width, x0 + gx, y0 + gy)
                       if 0 <= x0 + gx < width and 0 <= y0 + gy < height else 0
                       for gy in range(font_h) for gx in range(font_w)]
            lo, hi = min(samples), max(samples)
            mask = 0
            if hi - lo > 6:
                mid = (lo + hi) / 2
                lit = sum(1 for s in samples if s > mid)
                for p, s in enumerate(samples):
                    if s > mid:
                        mask |= 1 << p
                if lit * 2 > area:
                    mask ^= (1 << area) - 1
            chars.append(glyphs.get(mask, "?"))
        lines.append("".join(chars).rstrip())
    return lines


@pytest.mark.unit
def test_load_face_reads_mono_faces_packed_coverage():
    """`mono-face` packs 16 coverage levels two pixels a byte, high nibble
    first, glyph after glyph; each line starts at the byte its glyph's first
    pixel is in. A 1x3 cell puts the second glyph mid-byte. A pixel is ink
    past half its glyph's darkest level, so a faint glyph reads as itself,
    and the first of two glyphs with one mask names it."""
    ps = _prism_session()
    #           levels F 0 8 | 0 4 1 | F 0 F
    dump = "1 3\nf080\n8041\nf0f0\n"
    assert ps.load_face(dump, [ord("A"), ord("B"), ord("C")]) == (1, 3, {0b101: "A", 0b010: "B"})
    with pytest.raises(ValueError, match="3 glyphs, mono.ritz names 2"):
        ps.load_face(dump, [ord("A"), ord("B")])


def _glyph_face(font_w: int, font_h: int, count: int, rng) -> tuple[int, int, dict[int, str]]:
    """A face of `count` distinct glyphs, each inking under half its cell,
    the blank cell among them, in load_face's (width, height, mask -> char)
    shape."""
    cell = font_w * font_h
    glyphs = {0: " "}
    while len(glyphs) < count:
        mask = 0
        for p in rng.sample(range(cell), rng.randrange(cell // 8, cell // 3)):
            mask |= 1 << p
        glyphs.setdefault(mask, chr(ord("!") + len(glyphs)))
    return font_w, font_h, glyphs


def _decoder_cache_reads_what_the_pixels_say():
    """AGAST #6106: the decoder reads each distinct cell once, keyed on its
    pixels. A frame of glyphs, reverse video, noise and repeats, read twice
    (cold, then from the cache) and over the frame's edge, must read exactly
    as the pixel-by-pixel decoder does."""
    import random

    ps = _prism_session()
    rng = random.Random(6106)
    face = _glyph_face(10, 21, 40, rng)
    font_w, font_h, glyphs = face
    masks = sorted(glyphs)
    cols, rows = 9, 4
    width, height = cols * font_w + 5, rows * font_h + 3
    frame = bytearray(rng.randrange(256) for _ in range(width * height * 3))
    for row in range(rows):
        for col in range(cols):
            kind = (row * cols + col) % 4
            if kind == 3:
                continue  # noise
            mask = masks[(row * 7 + col) % len(masks)] if kind else masks[0]
            for p in range(font_w * font_h):
                ink = bool(mask >> p & 1) != (row == 2)  # row 2: reverse video
                i = ((row * font_h + p // font_w) * width + col * font_w + p % font_w) * 3
                frame[i:i + 3] = b"\xe0\xe0\xe0" if ink else b"\x10\x10\x10"
    rgb = bytes(frame)
    for origin in ((0, 0), (0, 0), (-3, -5), (width - 2 * font_w, height - font_h // 2)):
        want = _decode_by_pixel(width, height, rgb, face, origin, cols, rows)
        got = ps.decode(width, height, rgb, face, origin=origin, cols=cols, rows=rows)
        assert got == want, origin
    read = ps.decode(width, height, rgb, face, origin=(0, 0), cols=cols, rows=rows)
    assert sum(ch not in " ?" for line in read for ch in line) >= cols, read
    # Another face with the same metrics reads through its own glyphs.
    other = (font_w, font_h, {m: "#" for m in glyphs})
    assert ps.decode(width, height, rgb, other, origin=(0, 0), cols=cols, rows=rows) \
        == _decode_by_pixel(width, height, rgb, other, (0, 0), cols, rows)


@pytest.mark.unit
def test_boot_driver_reads_the_screen():
    """The boot driver's frame readers, one row each (docs/TESTING.md's
    case-table pattern): scrollback, a long line, the client frame and the cached
    decoder."""
    assert_rows(lambda check: check(), [
        ("numbered-lines-then-scrollback", (_waits_for_the_numbered_lines_then_reads_scrollback,)),
        ("long-line-wrapped-at-the-bottom", (_reads_a_long_line_wrapped_at_the_bottom,)),
        ("client-frame-vs-session-terminal", (_tells_a_client_frame_from_the_session_terminal,)),
        ("decoder-cache-matches-pixels", (_decoder_cache_reads_what_the_pixels_say,)),
    ])

