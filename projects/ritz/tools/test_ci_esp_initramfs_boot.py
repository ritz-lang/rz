#!/usr/bin/env python3
"""CI must boot harland with the initramfs in boot memory and no disk but the ESP.

Three modes (AGAST #4253, #4258, #5009); CI runs all three (no argument = all):

esp: projects/harland/tools/test_esp_initramfs_boot.sh boots the kernel under
OVMF with only an ESP, a FAT32 image on AHCI: EFI/BOOT/BOOTX64.EFI,
harland/kernel.elf and harland/initramfs.tar. There is no virtio-blk or NVMe
disk, as on a laptop. It passes only if BOOTX64.EFI logs that it read the TAR (its exact
size), the kernel loads the initramfs from boot memory (the BootInfo hand-off,
not a disk) and init's Tier-1 suite passes.

grub: OVMF boots a standalone GRUB-EFI that loads harland.elf over multiboot2
and the TAR with `module2 /boot/initramfs.tar`; again no disk but the ESP.
The kernel must find the module tag and load the initramfs from boot memory.

The esp boot must also log that BOOTX64.EFI reserved the kernel's physical
range before copying the kernel there (AGAST #5009).

reserve: the esp boot's ESP plus harland/fault-kernel-reserve, which makes the
loader take a page of the kernel's range first. It must stop with a FATAL
naming the range and the EFI status, and never load or jump to the kernel.

These tests pin, as test_ci_nvme_boot.py does for its boot:

  * the wiring: the step exists after the NVMe boots and before the log
    upload, gates for real and has a timeout;
  * the verdicts: a missing tool is a SETUP ERROR (exit 3), every failed
    check is exit 1, and QEMU gets no disk but the ESP. The script runs
    against a stub QEMU, so no QEMU, OVMF or kernel build is needed.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_esp_initramfs_boot.py -q
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402

REPO = ci_local.REPO_ROOT
ESP_SCRIPT = "projects/harland/tools/test_esp_initramfs_boot.sh"
NVME_SCRIPT = "projects/harland/tools/test_nvme_boot.sh"

# The size of the TAR the mkinitramfs stub writes: the loader line must
# carry it exactly.
TAR_SIZE = 3072

# The QEMU stub writes $FAKE_SERIAL to the `-serial file:PATH` it was given
# ($FAKE_SERIAL_RESERVE when its ESP carries harland/fault-kernel-reserve;
# $FAKE_SERIAL_GRUB, if set, when the ESP has no harland/ directory: the grub
# boot's), then idles until killed. Every argv goes to $STUB_LOG. The ESP is
# read from the directory its image was built from, beside it.
QEMU_STUB = r"""#!/usr/bin/env bash
echo "$@" >> "$STUB_LOG"
serial="$FAKE_SERIAL"
for a in "$@"; do
    case "$a" in
        file=*.img,*id=esp,*)
            esp="${a#file=}"; esp="${esp%%.img,*}"
            [ -e "$esp/harland/fault-kernel-reserve" ] && serial="${FAKE_SERIAL_RESERVE:-}"
            [ ! -d "$esp/harland" ] && [ -n "${FAKE_SERIAL_GRUB:-}" ] && serial="$FAKE_SERIAL_GRUB"
            ;;
    esac
done
prev=""
for a in "$@"; do
    if [ "$prev" = "-serial" ]; then printf '%b' "$serial" > "${a#file:}"; fi
    prev="$a"
done
sleep 30
"""
# grub-mkstandalone -O x86_64-efi -o OUT name=path...: log argv, write OUT.
GRUB_STUB = r"""#!/usr/bin/env bash
echo "$@" >> "$GRUB_LOG"
prev=""
for a in "$@"; do
    if [ "$prev" = "-o" ]; then echo efi > "$a"; fi
    if [ "${a#boot/grub/grub.cfg=}" != "$a" ]; then cp "${a#boot/grub/grub.cfg=}" "$GRUB_CFG_COPY"; fi
    prev="$a"
done
"""
MKINITRAMFS_STUB = f"""import sys
out = sys.argv[sys.argv.index("--output") + 1]
open(out, "wb").write(bytes({TAR_SIZE}))
"""

RESERVED = r"    Reserved kernel range 0x100000-0x818000 (1816 pages)\n"
READ_TAR = rf"    Read initramfs: {TAR_SIZE} bytes at 0x7E000000\n"
RELOCATED = (
    r"    Firmware keeps part of 0x100000-0xB42000 (3138 pages) (EFI status 0x800000000000000E): "
    r"loading the higher half elsewhere\n"
    r"    Higher half 0x10B000-0xB42000 (2615 pages) loaded at 0x7D6F7000\n"
)
LOADER = RESERVED + RELOCATED + READ_TAR
FROM_MEMORY = (
    rf"[initramfs] Loading from boot memory ({TAR_SIZE} bytes)...\n"
    r"[initramfs] Loaded 32 files from boot memory\n"
)
FROM_DISK = (
    r"[initramfs] Loading from VirtIO disk...\n[initramfs] Loaded 32 files from disk\n"
)
SUITE_PASSED = r"  Results: 10 passed, 0 failed\n  ALL TESTS PASSED\n"
PASSED = LOADER + FROM_MEMORY + SUITE_PASSED
MULTIBOOT2 = r"Boot protocol: Multiboot2 (BIOS/GRUB)\n"
GRUB_PASSED = MULTIBOOT2 + FROM_MEMORY + SUITE_PASSED


def free(pages: int) -> str:
    """The PMM's boot-log line for `pages` free pages."""
    return rf"      Free pages:  {pages} ({pages // 256} MB)\n"


FREE = free(495695)
TOOK = r"    Boot option \\harland\\fault-kernel-reserve: took 0x100000 first: 0x0\n"
REFUSED = (
    TOOK + r"FATAL: cannot reserve the kernel's physical range "
    r"0x100000-0x818000 (1816 pages): EFI status 0x800000000000000E\n"
)


# --------------------------------------------------------------------------
# Wiring: main.yml
# --------------------------------------------------------------------------


def _build_all() -> list[dict]:
    return ci_local.workflow_job_steps("build-all")


def _step_indices(steps: list[dict], script: str) -> list[int]:
    return [i for i, s in enumerate(steps) if script in str(s.get("run", ""))]


def test_esp_boot_runs_after_the_nvme_boots_and_before_the_log_upload():
    assert (REPO / ESP_SCRIPT).is_file()
    steps = _build_all()
    [esp] = _step_indices(steps, ESP_SCRIPT)
    nvme = _step_indices(steps, NVME_SCRIPT)
    assert nvme and esp > max(nvme)
    uploads = [
        i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))
    ]
    assert uploads and min(uploads) > esp, "esp-initramfs.log must be uploaded too"


def test_esp_step_is_a_real_gate_with_a_timeout():
    steps = _build_all()
    [i] = _step_indices(steps, ESP_SCRIPT)
    step = steps[i]
    assert "continue-on-error" not in step
    assert "|| true" not in step["run"]
    assert step.get("timeout-minutes")
    assert "boot-logs" in step["run"]
    parsed = [s for s in ci_local.load_steps() if ESP_SCRIPT in s.run]
    assert len(parsed) == 1 and not parsed[0].is_setup


# --------------------------------------------------------------------------
# Verdicts: the script against a stub QEMU
# --------------------------------------------------------------------------


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "repo"
    tools = root / "projects" / "harland" / "tools"
    tools.mkdir(parents=True)
    shutil.copy(REPO / ESP_SCRIPT, tools / "test_esp_initramfs_boot.sh")
    shutil.copy(REPO / "projects/harland/tools/pad_kernel_bss.py", tools / "pad_kernel_bss.py")
    (tools / "mkinitramfs.py").write_text(MKINITRAMFS_STUB)
    # ...and stages the image through indium's planner, which ships every
    # Harland [[bin]] of the workspace: here, indium's init.
    (root / "projects/indium/tools").mkdir(parents=True, exist_ok=True)
    for name in ("elf_strip.py", "indium_build.py", "indium_version.py", "package_pool.py", "src_layer.py",
                 "phase.py"):
        shutil.copy(REPO / "projects/indium/tools" / name, root / "projects/indium/tools" / name)
    (root / "projects/ritz/tools").mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "projects/ritz/tools/job_sizing.py", root / "projects/ritz/tools")
    (root / "rz.toml").write_text('[workspace]\nmembers = ["projects/*"]\n')
    (root / "projects/indium/ritz.toml").write_text(
        '[package]\nname = "indium"\n\n[[bin]]\nname = "init"\ntarget_os = "harland"\n')
    shutil.copy(REPO / "projects/harland/tools/os_out.sh", tools / "os_out.sh")
    shutil.copy(REPO / "projects/harland/tools/accel.sh", tools / "accel.sh")
    shutil.copy(REPO / "projects/harland/tools/esp_disk.sh", tools / "esp_disk.sh")
    (root / "projects/harland/inventory").mkdir()
    shutil.copy(REPO / "projects/harland/inventory/esp_image.py", root / "projects/harland/inventory")
    (root / "projects/indium/tools").mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "projects/indium/tools/os_build.py",
                root / "projects/indium/tools/os_build.py")
    shutil.copy(REPO / "projects/indium/tools/build_os.sh",
                root / "projects/indium/tools/build_os.sh")
    _plant_image(root)

    stubs = tmp_path / "stubs"
    stubs.mkdir()
    ovmf = tmp_path / "OVMF_CODE.fd"
    ovmf.write_bytes(b"")
    return {
        "root": root,
        "script": tools / "test_esp_initramfs_boot.sh",
        "stubs": stubs,
        "ovmf": ovmf,
        "tmp": tmp_path,
    }


def _stub(stubs: Path, name: str, body: str) -> None:
    p = stubs / name
    p.write_text(body)
    p.chmod(0o755)


def _run(
    tree, serial: str = "", *, mode="esp", qemu=True, env_extra=None, reserve=REFUSED
) -> subprocess.CompletedProcess:
    stubs = tree["stubs"]
    grub_dir = tree["tmp"] / "grub-x86_64-efi"
    grub_dir.mkdir(exist_ok=True)
    if qemu:
        _stub(stubs, "qemu-system-x86_64", QEMU_STUB)
        _stub(stubs, "grub-mkstandalone", GRUB_STUB)
        path = f"{stubs}{os.pathsep}{os.environ['PATH']}"
    else:
        for tool in ("dirname", "python3"):
            os.symlink(shutil.which(tool), stubs / tool)
        path = str(stubs)
    env = {
        "PATH": path,
        "HOME": str(tree["tmp"]),
        "SKIP_BUILD": "1",
        "ACCEL": "kvm",
        "BOOT_TIMEOUT": "3",
        "OVMF_CODE": str(tree["ovmf"]),
        "STUB_LOG": str(tree["tmp"] / "stub.log"),
        "FAKE_SERIAL": serial,
        "FAKE_SERIAL_RESERVE": reserve,
        "GRUB_EFI_DIR": str(grub_dir),
        "GRUB_LOG": str(tree["tmp"] / "grub.log"),
        "GRUB_CFG_COPY": str(tree["tmp"] / "grub.cfg"),
        **(env_extra or {}),
    }
    return subprocess.run(
        ["/bin/bash", str(tree["script"]), *([mode] if mode else [])],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _assert_the_esp_is_the_only_disk(argv: str) -> None:
    """One boot whose drives are the ESP, on q35's AHCI, and the OVMF flash."""
    words = argv.split()
    drives = [b for a, b in zip(words, words[1:]) if a == "-drive" and "if=pflash" not in b]
    assert len(drives) == 1 and "id=esp" in drives[0], drives
    assert "ide-hd,bus=ide.0,drive=esp,bootindex=0" in words
    assert words[words.index("-machine") + 1] == "q35"
    for dev in ("virtio-blk", "nvme", "-hda", "-cdrom"):
        assert dev not in argv


@pytest.mark.integration
def test_missing_qemu_is_a_setup_error(tree):
    r = _run(tree, qemu=False)
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "qemu-system-x86_64" in r.stderr


@pytest.mark.integration
def test_passes_with_the_initramfs_from_boot_memory_and_only_the_esp(tree):
    keep = tree["tmp"] / "logs"
    keep.mkdir()
    r = _run(tree, PASSED, env_extra={"KEEP_WORK": str(keep)})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "from boot memory" in (keep / "esp-initramfs.log").read_text()
    argv = (tree["tmp"] / "stub.log").read_text()
    _assert_the_esp_is_the_only_disk(argv)


@pytest.mark.integration
def test_initramfs_from_a_disk_fails(tree):
    """The kernel ignored the BootInfo hand-off (the mutation that drops it)."""
    r = _run(tree, LOADER + FROM_DISK + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "did not load the initramfs from boot memory" in r.stdout


@pytest.mark.integration
@pytest.mark.parametrize(
    "loader",
    [
        pytest.param("", id="no-loader-line"),
        pytest.param(r"    Read initramfs: 512 bytes at 0x1000\n", id="wrong-size"),
    ],
)
def test_loader_must_read_the_whole_tar(tree, loader):
    r = _run(tree, loader + FROM_MEMORY + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"did not log 'Read initramfs: {TAR_SIZE} bytes'" in r.stdout


@pytest.mark.integration
def test_loader_must_reserve_the_kernel_range(tree):
    """The esp boot passes only if the loader logged the range it claimed."""
    r = _run(tree, READ_TAR + FROM_MEMORY + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "did not log 'Reserved kernel range ...'" in r.stdout


@pytest.mark.integration
def test_panic_fails(tree):
    r = _run(tree, LOADER + r"*** KERNEL PANIC: Failed to load initramfs ***\n")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "kernel panic or exception" in r.stdout


@pytest.mark.integration
def test_exception_fails_even_if_everything_else_passed(tree):
    r = _run(tree, r"EXCEPTION: #GP\nRIP=0x1\nCR2=0\n" + PASSED)
    assert r.returncode == 1, r.stdout + r.stderr


@pytest.mark.integration
def test_no_verdict_before_the_timeout_fails(tree):
    r = _run(tree, LOADER + FROM_MEMORY)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "did not report ALL TESTS PASSED" in r.stdout


# --------------------------------------------------------------------------
# grub mode: GRUB-EFI, multiboot2, the TAR as a module2
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_ci_runs_every_mode():
    """The CI step passes no mode, and no mode means esp, reserve and grub."""
    [step] = [s for s in ci_local.load_steps() if ESP_SCRIPT in s.run]
    assert step.run.strip().endswith(ESP_SCRIPT)
    assert 'MODE="${1:-all}"' in (REPO / ESP_SCRIPT).read_text()


@pytest.mark.integration
def test_grub_passes_with_the_initramfs_module_and_only_the_esp(tree):
    keep = tree["tmp"] / "logs"
    keep.mkdir()
    r = _run(tree, GRUB_PASSED, mode="grub", env_extra={"KEEP_WORK": str(keep)})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "from boot memory" in (keep / "grub-initramfs.log").read_text()
    cfg = (tree["tmp"] / "grub.cfg").read_text()
    assert "multiboot2 /boot/harland.elf; module2 /boot/initramfs.tar;" in cfg
    grub_argv = (tree["tmp"] / "grub.log").read_text()
    assert "boot/initramfs.tar=" in grub_argv and "boot/harland.elf=" in grub_argv
    argv = (tree["tmp"] / "stub.log").read_text()
    _assert_the_esp_is_the_only_disk(argv)


@pytest.mark.integration
def test_grub_initramfs_panic_fails(tree):
    """The kernel ignored the module tag (the mutation that drops the hand-off)."""
    r = _run(
        tree,
        MULTIBOOT2 + r"*** KERNEL PANIC: Failed to load initramfs ***\n",
        mode="grub",
    )
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (grub): kernel panic or exception" in r.stdout
    assert (
        "FAIL (grub): the kernel did not load the initramfs from boot memory"
        in r.stdout
    )


@pytest.mark.integration
def test_grub_initramfs_from_a_disk_fails(tree):
    r = _run(tree, MULTIBOOT2 + FROM_DISK + SUITE_PASSED, mode="grub")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "did not load the initramfs from boot memory" in r.stdout


@pytest.mark.integration
def test_grub_must_boot_over_multiboot2(tree):
    r = _run(tree, FROM_MEMORY + SUITE_PASSED, mode="grub")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "did not boot over multiboot2" in r.stdout


@pytest.mark.integration
def test_grub_mode_without_grub_efi_modules_is_a_setup_error(tree):
    missing = str(tree["tmp"] / "no-such-grub-dir")
    r = _run(tree, GRUB_PASSED, mode="grub", env_extra={"GRUB_EFI_DIR": missing})
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "x86_64-efi" in r.stderr


@pytest.mark.integration
def test_all_runs_every_boot(tree):
    """No argument boots all three; a stub serial that only satisfies the esp
    checks fails the grub one, and a reserve boot that loads the kernel
    fails the reserve one."""
    r = _run(tree, PASSED, mode="")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "PASS (esp): init Tier-1 suite" in r.stdout
    assert "PASS (reserve): BOOTX64.EFI stopped" in r.stdout
    assert "FAIL (grub): the kernel did not boot over multiboot2" in r.stdout
    r = _run(tree, LOADER + GRUB_PASSED, mode="", reserve=LOADER + GRUB_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (reserve)" in r.stdout
    r = _run(tree, LOADER + GRUB_PASSED + FREE, mode="")
    assert r.returncode == 0, r.stdout + r.stderr


# (esp boot's line, grub boot's line, the verdict line the script prints)
FREE_PAGE_CASES = [
    (free(495623), free(495695), "PASS (esp/grub): free pages: UEFI loader 495623, GRUB 495695"),
    (free(484014), free(495695), "FAIL (esp/grub): the UEFI loader left 484014 pages free, GRUB 495695: 45 MiB short"),
    ("", free(495695), "FAIL (esp/grub): no \"Free pages:\" line to compare (esp: none, grub: 495695)"),
]


@pytest.mark.integration
def test_all_compares_free_pages_with_grub(tree):
    """The UEFI loader must hand the kernel as much free RAM as GRUB does,
    within 4 MiB: boot-services pages and its scratch are free RAM. One test
    over a table, not a matrix (tools/tools_budget.toml caps the suite)."""
    for esp_free, grub_free, verdict in FREE_PAGE_CASES:
        r = _run(
            tree, LOADER + GRUB_PASSED + esp_free, mode="",
            env_extra={"FAKE_SERIAL_GRUB": GRUB_PASSED + grub_free},
        )
        assert verdict in r.stdout, r.stdout + r.stderr
        assert r.returncode == (0 if verdict.startswith("PASS") else 1), r.stdout


# --------------------------------------------------------------------------
# reserve mode: the loader can't claim the kernel's range
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_reserve_passes_when_the_loader_stops_on_the_fatal(tree):
    keep = tree["tmp"] / "logs"
    keep.mkdir()
    r = _run(tree, mode="reserve", env_extra={"KEEP_WORK": str(keep)})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS (reserve)" in r.stdout
    assert "FATAL: cannot reserve" in (keep / "reserve-initramfs.log").read_text()
    # Only the reserve boot: its ESP, with the marker beside the kernel.
    argv = (tree["tmp"] / "stub.log").read_text()
    assert argv.count("drive=esp") == 1 and "esp-reserve.img" in argv


@pytest.mark.integration
@pytest.mark.parametrize(
    "serial, why",
    [
        pytest.param(TOOK, "did not stop with", id="no-fatal"),
        pytest.param(
            TOOK + r"FATAL: Failed to parse/load kernel ELF\n",
            "did not stop with",
            id="other-fatal",
        ),
        pytest.param(
            REFUSED + r"    LOAD segment: vaddr=0xFFFFFFFF80100000\n",
            "went on to load the kernel",
            id="loads-anyway",
        ),
        pytest.param(
            LOADER + r"  Jumping to kernel at higher-half!\n",
            "did not stop with",
            id="no-reservation-claim",
        ),
    ],
)
def test_reserve_fails_unless_the_loader_refuses(tree, serial, why):
    r = _run(tree, mode="reserve", reserve=serial)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"FAIL (reserve): BOOTX64.EFI {why}" in r.stdout


@pytest.mark.integration
def test_bad_mode_is_a_usage_error(tree):
    r = _run(tree, PASSED, mode="bogus")
    assert r.returncode == 2, r.stdout + r.stderr


def _kernel_elf() -> bytes:
    """An ELF64 header and one PT_LOAD program header: all the pad reads."""
    import struct
    ehdr = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF" + bytes(12), 2, 62, 1, 0, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    return ehdr + struct.pack("<IIQQQQQQ", 1, 7, 0, 0x100000, 0x100000, 0, 0x1000, 4096)


_KERNEL_ELF = _kernel_elf()


def _plant_image(root: Path) -> None:
    """The OS image the boot consumes: out/ritz1/debug/ + MANIFEST (AGAST #5062)."""
    import hashlib
    import json as _json
    out = root / "out" / "ritz1" / "debug"
    (out / "initramfs").mkdir(parents=True, exist_ok=True)
    files = {}
    for rel in ("harland.elf", "BOOTX64.EFI", "HWINV.EFI",
                "initramfs/init.elf",
                "initramfs/rzsh.elf", "initramfs/ritz1_bootstrap.elf",
                "initramfs/ritz-lsp.elf", "initramfs/ritz_check.elf"):
        p = out / rel
        # The big boot pads the kernel's last PT_LOAD, so it needs a real one.
        body = _KERNEL_ELF if rel == "harland.elf" else b"\x7fELF"
        p.write_bytes(body)
        files[rel] = hashlib.sha256(body).hexdigest()
    (out / "MANIFEST").write_text(_json.dumps({
        "version": 1, "compiler": "ritz1", "profile": "debug",
        "source_tree": "", "files": files,
    }))

