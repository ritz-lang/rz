#!/usr/bin/env python3
"""CI must boot harland on q35 and check AHCI (AGAST #4882, #4884).

projects/harland/tools/test_ahci_boot.sh boots under OVMF with no virtio-blk
and no NVMe. Two ide-hd disks: the root qcow2 (qemu-img virtual-size, the
stub reports 2048 sectors) and a 64 MiB patterned data disk. The first qemu
must log IDENTIFY, the FNV-1a of LBAs 1-200, an initramfs load, Tier-1, and
/var/boots = 1. The second qemu of the same disks must log boot 2 and Tier-1.
The stub writes one 4 KiB block past the label gap, which a stand-in goliath2
reads as a pool holding /var/boots, so the pool checks can pass.
A second step attaches no ide-hd; the empty controller must log one summary
and no per-port line. A missing tool is a SETUP ERROR (exit 3). Every failed
check is exit 1.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_ahci_boot.py -q
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402
from case_table import assert_rows  # noqa: E402

REPO = ci_local.REPO_ROOT
AHCI_SCRIPT = "projects/harland/tools/test_ahci_boot.sh"
NVME_SCRIPT = "projects/harland/tools/test_nvme_boot.sh"

QEMU_STUB = r"""#!/usr/bin/env bash
echo "$@" >> "$STUB_LOG"
prev=""
serial_file=""
data_img=""
for a in "$@"; do
    if [ "$prev" = "-serial" ]; then serial_file="${a#file:}"; fi
    case "$a" in
        file=*data.img,format=raw*)
            data_img="${a#file=}"
            data_img="${data_img%%,format=*}"
            ;;
    esac
    prev="$a"
done
payload="${FAKE_SERIAL:-}"
if [ "${AHCI_WHICH:-1}" = "2" ]; then payload="${FAKE_SERIAL2:-$payload}"; fi
if [ -n "$serial_file" ]; then printf '%b' "$payload" > "$serial_file"; fi
if [ -n "${FAKE_QEMU_STDERR:-}" ]; then echo "$FAKE_QEMU_STDERR" >&2; exit 1; fi
if [ "${FAKE_PERSIST:-0}" = "1" ] && [ -n "$data_img" ]; then
    python3 - "$data_img" <<'PY'
import sys
with open(sys.argv[1], "r+b") as f:
    f.seek(65536)
    f.write(b"STUBPOOL\n/var/\n/var/boots\n".ljust(4096, b"\0"))
PY
fi
sleep 30
"""

QEMU_IMG_STUB = """#!/usr/bin/env bash
if [ "$1" = "info" ]; then
    echo '{"virtual-size":1048576}'
    exit 0
fi
exit 0
"""
MKINITRAMFS_STUB = """import sys
out = sys.argv[sys.argv.index("--output") + 1]
open(out, "wb").close()
"""

ROOT_LINE = (
    "[ahci] 00:1f.2 port 0: QEMU HARDDISK harland-root, 2048 sectors, "
    "512-byte sectors, write cache\n"
)
# The stub boots' data disk, 4 MiB (the real boots' is 64 MiB,
# test_ci_nvme_boot.py's test_the_real_boots_data_disk_is_64_mib).
DATA_SECTORS = 8192
DATA_LINE = (
    f"[ahci] 00:1f.2 port 1: QEMU HARDDISK harland-data, {DATA_SECTORS} sectors, "
    "512-byte sectors, write cache\n"
)
SUMMARY = "[ahci] 00:1f.2: 2 disks\n"
# kernel/src/fs/g2.ritz finish_mount: what opening the pool read.
MOUNT_READ = "[g2] Pool opened after reading 1284 KiB\n"

# A stand-in for goliath2 with the two commands the boot runs, on a "pool"
# that is the 4 KiB block at the end of the label gap, "STUBPOOL\n" and then
# one path per line: `check IMAGE` passes when the block is there and `ls
# IMAGE` lists its paths. The real tool is a package build; the boot reads
# the real disk with it.
STUB_GOLIATH2 = f"""#!{sys.executable}
import sys
with open(sys.argv[2], "rb") as f:
    f.seek(65536)
    block = f.read(4096)
if not block.startswith(b"STUBPOOL\\n"):
    sys.exit("goliath2: no label of any device verifies")
if sys.argv[1] == "ls":
    for path in block[len(b"STUBPOOL\\n"):].rstrip(b"\\0").decode().split():
        print("  " + path)
"""
EMPTY = "[ahci] 00:1f.2: 0 disks\n"


def _pattern_fnv() -> int:
    h = 0x811C9DC5
    for n in range(1, 201):
        for b in (b"LBA" + struct.pack("<I", n) + b"!") * 64:
            h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def _persist_serial(boot: int) -> str:
    fnv = _pattern_fnv()
    lines = ""
    if boot == 1:
        lines += ROOT_LINE + DATA_LINE + SUMMARY
        lines += f"[ahci] 00:1f.2 port 1: LBA 1-200 fnv1a={fnv}\n"
        lines += "[initramfs] Loaded 4 files\n"
    lines += MOUNT_READ
    lines += f"  [OK] Persistent storage (goliath image: boot {boot}, 1 blobs)\n"
    lines += _msi_lines(boot)
    lines += "ALL TESTS PASSED\n"
    return lines


def _msi_lines(boot: int, missed: int = 0) -> str:
    # boot 2 is the interrupt-remapping boot, so its MSI names an IRTE.
    irte = ", IRTE 192 -> APIC ID 0" if boot == 2 else ""
    return (f"[ahci] 00:1f.2: MSI on, vector 64{irte}\n"
            "[ahci] 00:1f.2 port 1: MSI read LBA 1-200 waited=2, interrupted=3, data: same\n"
            f"[ahci] msi interrupts: 6, commands waited: 4, completions without one: {missed}\n")


def _build_all() -> list[dict]:
    return ci_local.workflow_job_steps("build-all")


def _indices(steps: list[dict], script: str) -> list[int]:
    return [i for i, s in enumerate(steps) if script in str(s.get("run", ""))]


def test_ahci_boot_runs_after_nvme_and_before_the_log_upload():
    assert (REPO / AHCI_SCRIPT).is_file()
    steps = _build_all()
    ahci = _indices(steps, AHCI_SCRIPT)
    nvme = _indices(steps, NVME_SCRIPT)
    assert len(ahci) == 2
    assert nvme and min(ahci) > max(nvme)
    uploads = [i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))]
    assert uploads and min(uploads) > max(ahci)


def test_ahci_steps_are_real_gates_with_timeouts():
    steps = _build_all()
    runs = [steps[i] for i in _indices(steps, AHCI_SCRIPT)]
    assert len(runs) == 2
    assert any("AHCI_EMPTY=1" in s["run"] for s in runs)
    assert any("AHCI_EMPTY" not in s["run"] for s in runs)
    for step in runs:
        assert "continue-on-error" not in step
        assert "|| true" not in step["run"]
        assert step.get("timeout-minutes")
        assert "boot-logs" in step["run"]
    parsed = [s for s in ci_local.load_steps() if AHCI_SCRIPT in s.run]
    assert len(parsed) == 2 and not any(s.is_setup for s in parsed)


def test_the_boot_uses_ide_hd_on_q35_without_virtio_blk():
    text = (REPO / AHCI_SCRIPT).read_text()
    cmd = text.split("qemu-system-x86_64", 1)[1]
    assert '-machine "$machine"' in cmd and "local machine=q35 " in text
    assert "-nodefaults" in cmd
    assert "virtio-blk" not in cmd
    assert "ide-hd,drive=root,bus=ide.0,serial=harland-root" in text
    assert "ide-hd,drive=data,bus=ide.1,serial=harland-data" in text
    assert "usb-storage" in text


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "repo"
    tools = root / "projects" / "harland" / "tools"
    tools.mkdir(parents=True)
    shutil.copy(REPO / AHCI_SCRIPT, tools / "test_ahci_boot.sh")
    (tools / "mkinitramfs.py").write_text(MKINITRAMFS_STUB)
    shutil.copy(REPO / "projects/harland/tools/os_out.sh", tools / "os_out.sh")
    shutil.copy(REPO / "projects/harland/tools/accel.sh", tools / "accel.sh")
    shutil.copy(REPO / "projects/harland/tools/esp_disk.sh", tools / "esp_disk.sh")
    (root / "projects/harland/inventory").mkdir()
    shutil.copy(REPO / "projects/harland/inventory/esp_image.py", root / "projects/harland/inventory")
    shutil.copy(REPO / "projects/harland/tools/qemu_epoll.sh", tools / "qemu_epoll.sh")
    shutil.copy(REPO / "projects/harland/tools/pattern_disk.sh", tools / "pattern_disk.sh")
    goliath2 = root / "projects/goliath/build/debug/goliath2"
    goliath2.parent.mkdir(parents=True)
    goliath2.write_text(STUB_GOLIATH2)
    goliath2.chmod(0o755)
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
        "script": tools / "test_ahci_boot.sh",
        "stubs": stubs,
        "ovmf": ovmf,
        "tmp": tmp_path,
    }


def _stub(stubs: Path, name: str, body: str) -> None:
    p = stubs / name
    p.write_text(body)
    p.chmod(0o755)


def _run(tree, serial: str = "", *, qemu=True, env_extra=None) -> subprocess.CompletedProcess:
    stubs = tree["stubs"]
    if qemu:
        _stub(stubs, "qemu-system-x86_64", QEMU_STUB)
        _stub(stubs, "qemu-img", QEMU_IMG_STUB)
        path = f"{stubs}{os.pathsep}{os.environ['PATH']}"
    else:
        for tool in ("dirname", "python3"):
            os.symlink(shutil.which(tool), stubs / tool)
        path = str(stubs)
    env = {
        "PATH": path,
        "HOME": str(tree["tmp"]),
        "SKIP_BUILD": "1",
        "PATTERN_SECTORS": str(DATA_SECTORS),
        "ACCEL": "kvm",
        "BOOT_TIMEOUT": "3",
        "OVMF_CODE": str(tree["ovmf"]),
        "STUB_LOG": str(tree["tmp"] / "stub.log"),
        "FAKE_SERIAL": serial,
        **(env_extra or {}),
    }
    return subprocess.run(
        ["/bin/bash", str(tree["script"])],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.integration
def test_missing_qemu_is_a_setup_error(tree):
    r = _run(tree, qemu=False)
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "qemu-system-x86_64" in r.stderr


@pytest.mark.integration
def test_identify_lines_pass(tree):
    r = _run(tree, _persist_serial(1), env_extra={
        "FAKE_SERIAL2": _persist_serial(2),
        "FAKE_PERSIST": "1",
    })
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS: harland-data is a Goliath 2 pool that checks clean" in r.stdout
    assert "PASS: the pool on harland-data holds the /var boot counter" in r.stdout
    assert "PASS: the label gap kept the pattern; 1 whole 4 KiB blocks changed" in r.stdout
    argv = (tree["tmp"] / "stub.log").read_text()
    assert "q35" in argv
    assert "-nodefaults" in argv
    assert "virtio-blk" not in argv
    assert "serial=harland-root" in argv
    assert "serial=harland-data" in argv
    assert argv.index("harland-root") < argv.index("harland-data")
    # boot 1 is plain q35, boot 2 the interrupt-remapping machine.
    boot1, boot2 = argv.strip().splitlines()
    assert "-machine q35 " in boot1 and "intel-iommu" not in boot1
    assert "-machine q35,kernel-irqchip=split " in boot2
    assert "intel-iommu,intremap=on,eim=on" in boot2
    assert boot2.index("intel-iommu") < boot2.index("ide-hd")


@pytest.mark.integration
def test_missing_goliath2_is_a_setup_error(tree):
    (tree["root"] / "projects/goliath/build/debug/goliath2").unlink()
    r = _run(tree, _persist_serial(1))
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "goliath2 not built" in r.stderr


@pytest.mark.integration
def test_no_pool_on_the_data_disk_fails(tree):
    """Both boots report storage, but nothing reached harland-data."""
    r = _run(tree, _persist_serial(1), env_extra={"FAKE_SERIAL2": _persist_serial(2)})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: goliath2 check of harland-data failed" in r.stdout


@pytest.mark.integration
def test_msi_completion_without_interrupt_fails(tree):
    bad = _persist_serial(1).replace("completions without one: 0", "completions without one: 1")
    r = _run(tree, bad, env_extra={"FAKE_SERIAL2": _persist_serial(2), "FAKE_PERSIST": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: AHCI msi summary" in r.stdout


@pytest.mark.integration
def test_msi_read_that_did_not_wait_fails(tree):
    bad = _persist_serial(1).replace("waited=2", "waited=0")
    r = _run(tree, bad, env_extra={"FAKE_SERIAL2": _persist_serial(2), "FAKE_PERSIST": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: harland-data MSI read" in r.stdout


@pytest.mark.integration
def test_intremap_boot_without_an_irte_fails(tree):
    r = _run(tree, _persist_serial(1), env_extra={
        "FAKE_SERIAL2": _persist_serial(2).replace(", IRTE 192 -> APIC ID 0", ""),
        "FAKE_PERSIST": "1",
    })
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: no 'MSI on, vector V, IRTE h' line on the intremap boot" in r.stdout


@pytest.mark.integration
def test_second_boot_without_a_mount_read_count_fails(tree):
    def check(line):
        r = _run(tree, _persist_serial(1), env_extra={
            "FAKE_SERIAL2": _persist_serial(2).replace(MOUNT_READ, line),
            "FAKE_PERSIST": "1",
        })
        assert r.returncode == 1, r.stdout + r.stderr
        fails = [ln for ln in r.stdout.splitlines() if ln.startswith("FAIL")]
        assert fails == ["FAIL: missing Goliath mount read count on second boot"]

    assert_rows(check, [("absent", ("",)),
                        ("zero", (MOUNT_READ.replace("1284", "0"),))])


@pytest.mark.integration
def test_wrong_sector_count_fails(tree):
    bad = ROOT_LINE.replace("2048", "2047") + DATA_LINE + SUMMARY
    r = _run(tree, bad)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: port 0" in r.stdout


@pytest.mark.integration
def test_exception_fails(tree):
    r = _run(tree, "EXCEPTION: #GP\n" + ROOT_LINE + DATA_LINE + SUMMARY)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: kernel exception" in r.stdout


@pytest.mark.integration
def test_empty_controller_passes_with_no_port_line(tree):
    r = _run(tree, EMPTY, env_extra={"AHCI_EMPTY": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    argv = (tree["tmp"] / "stub.log").read_text()
    assert "ide-hd" not in argv


@pytest.mark.integration
def test_an_empty_controller_failure_says_why(tree):
    r = _run(tree, "[ahci] 00:1f.2 port 2: ATAPI, skipped\n" + EMPTY,
             env_extra={"AHCI_EMPTY": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: empty controller logged a port line" in r.stdout
    # A guest or qemu that stops before AHCI probes leaves no [ahci] line;
    # the failure must say where the serial ended and what qemu said.
    r = _run(tree, "harland loader: kernel.elf and initramfs read\n",
             env_extra={"AHCI_EMPTY": "1", "FAKE_QEMU_STDERR": "qemu: could not load firmware"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: empty controller did not log '0 disks'" in r.stdout
    assert "serial tail" in r.stdout
    assert "harland loader: kernel.elf and initramfs read" in r.stdout
    assert "qemu: could not load firmware" in r.stdout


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
        p.write_bytes(b"\x7fELF")
        files[rel] = hashlib.sha256(b"\x7fELF").hexdigest()
    (out / "MANIFEST").write_text(_json.dumps({
        "version": 1, "compiler": "ritz1", "profile": "debug",
        "source_tree": "", "files": files,
    }))

