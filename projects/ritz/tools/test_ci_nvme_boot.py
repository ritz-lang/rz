#!/usr/bin/env python3
"""CI must boot harland from NVMe disks (AGAST #1850).

projects/harland/tools/test_nvme_boot.sh boots the kernel under OVMF with two
QEMU NVMe controllers and no virtio-blk: harland-root holds the initramfs,
harland-data a 64 MiB disk with a known sector pattern. It passes only if the
kernel's NVMe driver logs the right size and FNV-1a of LBAs 1-200 for
harland-data, the initramfs loads, persistent storage leaves a Goliath 2 pool
on harland-data that goliath2 checks clean and lists /var/boots in, the label gap
still holds the pattern, and init's Tier-1 suite passes.

AGAST #4088: a second CI step runs the same boot with NVME_LBA_SIZE=4096
(QEMU `logical_block_size=4096` on both controllers), so the driver must
translate 512-byte sectors to 4 KiB LBAs and describe multi-page transfers with PRP2 / PRP lists. The driver
logs the LBA size it found, so the 4 KiB step cannot pass on 512-byte LBAs.

Each step boots that pool again with all four of its labels damaged: kfs must
refuse it, storage-format or not, and leave every byte as it was.

AGAST #5898: each step boots once more with \\harland\\fault-nvme, which
makes the driver give up on the first write just before its completion
arrives. The driver must drop that late completion, reset the queue, retry,
and still save the pool without clobbering the sectors beside it.

These tests pin, as test_ci_msix_boot.py does for its boot:

  * the wiring: the step exists after the MSI-X boot and before the log
    upload, gates for real and has a timeout;
  * the verdicts: a missing tool is a SETUP ERROR (exit 3), every failed
    check is exit 1. The script runs against a stub QEMU, so no QEMU, OVMF
    or kernel build is needed.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_nvme_boot.py -q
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

REPO = ci_local.REPO_ROOT
NVME_SCRIPT = "projects/harland/tools/test_nvme_boot.sh"
MSIX_SCRIPT = "projects/harland/tools/test_msix_boot.sh"

# The QEMU stub models the kernel's storage guard: an ESP
# without \harland\storage-format is the guard boot, which gets
# $FAKE_GUARD_SERIAL (default: kfs refusing harland-data) and writes nothing
# to the data drive unless FAKE_GUARD_WRITE=1. An ESP with
# \harland\fault-nvme is the fault boot, which gets
# $FAKE_FAULT_SERIAL and logs "FAULT BOOT" to $STUB_LOG. Otherwise it writes
# $FAKE_SERIAL to the `-serial file:PATH` it was given; with FAKE_PERSIST=1
# it also writes the stand-in goliath2's pool (one 4 KiB block where each of a
# pool's four labels starts) into the drive with id=data, as the kernel's NVMe
# writes would. A data drive whose first bytes are zero, not the pattern, is
# the damaged boot, which gets $FAKE_DAMAGED_SERIAL (default: kfs refusing the
# pool) and writes nothing unless FAKE_DAMAGED_WRITE=1.
# FAKE_CLOBBER=SECTOR zeroes that one 512-byte sector: in the label gap, or
# beside the pool block, a write that landed short of a whole 4 KiB block.
# Then it idles until killed. Every argv goes to $STUB_LOG.
QEMU_STUB = r"""#!/usr/bin/env bash
echo "$@" >> "$STUB_LOG"
serial="$FAKE_SERIAL" persist="${FAKE_PERSIST:-0}" prev=""
for a in "$@"; do
    case "$prev $a" in "-drive format=raw,file=fat:rw:"*)
        if [ ! -e "${a#format=raw,file=fat:rw:}/harland/storage-format" ]; then
            serial="${FAKE_GUARD_SERIAL-$GUARD_SERIAL}" persist="${FAKE_GUARD_WRITE:-0}"
        fi
        if [ -e "${a#format=raw,file=fat:rw:}/harland/fault-nvme" ]; then
            serial="$FAKE_FAULT_SERIAL"; echo "FAULT BOOT" >> "$STUB_LOG"
        fi ;;
    esac
    case "$prev $a" in "-drive file="*id=data*)
        f="${a#file=}"; f="${f%%,*}"
        if [ "$(head -c 3 "$f")" != LBA ]; then
            serial="${FAKE_DAMAGED_SERIAL-$DAMAGED_SERIAL}" persist="${FAKE_DAMAGED_WRITE:-0}"
        fi ;;
    esac
    prev="$a"
done
prev=""
for a in "$@"; do
    if [ "$prev" = "-serial" ]; then printf '%b' "$serial" > "${a#file:}"; fi
    if [ "$prev" = "-drive" ] && [ "$persist" = 1 ]; then
        case "$a" in *id=data*)
            f="${a#file=}"; f="${f%%,*}"
            for label in 16 80 $((PATTERN_SECTORS / 8 - 128)) $((PATTERN_SECTORS / 8 - 64)); do
                { printf 'GOLIATH2\n/var/\n/var/boots\n'; head -c 4070 /dev/zero; } |
                    dd of="$f" bs=4096 seek="$label" count=1 iflag=fullblock conv=notrunc status=none
            done
            if [ -n "${FAKE_CLOBBER:-}" ]; then
                dd if=/dev/zero of="$f" bs=512 seek="$FAKE_CLOBBER" count=1 conv=notrunc status=none
            fi ;;
        esac
    fi
    prev="$a"
done
sleep 30
"""
QEMU_IMG_STUB = """#!/usr/bin/env bash
for a in "$@"; do last="$a"; done
: > "$last"
"""
MKINITRAMFS_STUB = """import sys
out = sys.argv[sys.argv.index("--output") + 1]
open(out, "wb").close()
"""


def _pattern_fnv(first: int = 1) -> int:
    """FNV-1a (32-bit) of 200 sectors of the data disk from `first`, from
    the pattern's definition: sector N is ("LBA" + u32le(N) + "!") * 64."""
    h = 0x811C9DC5
    for n in range(first, first + 200):
        for b in (b"LBA" + struct.pack("<I", n) + b"!") * 64:
            h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


# The stub boots' data disk, 4 MiB: room for the stand-in pool's labels at both
# ends.  The script writes, copies and hashes it several times a run, and the
# real boots' is 64 MiB (test_the_real_boots_data_disk_is_64_mib).
DATA_SECTORS = 8192


def nvme_line(sectors: int = DATA_SECTORS, fnv: int | None = None, lba: int = 512) -> str:
    fnv = _pattern_fnv() if fnv is None else fnv
    # ", flush ok": the namespace's boot-time NVMe Flush
    return (rf"[nvme] harland-data nsid 1: {sectors} sectors, LBA 1-200 fnv1a={fnv}"
            rf", {lba}-byte LBAs, flush ok\n")


INITRAMFS = r"[initramfs] Loaded 42 entries\n"
PERSIST = r"  [OK] Persistent storage (goliath image: boot 1, 3 blobs)\n"
# No \harland\net-selftest on this ESP, so the kernel leaves the NIC alone
# before init; test_nvme_boot.sh requires this line.
NET_SKIPPED = r"[net] Network self-tests skipped: boot option off\n"
SUITE_PASSED = r"  Results: 10 passed, 0 failed\n  ALL TESTS PASSED\n"
PASSED = NET_SKIPPED + nvme_line() + INITRAMFS + PERSIST + SUITE_PASSED
# The guard boot (no \harland\storage-format): kfs leaves harland-data alone.
# The fault boot's own lines: the driver gave up on cid 14,
# dropped its late completion, reset the queue and retried; the read of the
# disk's end afterwards hashes what the disk holds there: the pattern.
FAULT_GAVE_UP = r"[nvme] fault-nvme: gave up on cid 14 just before its completion\n"
FAULT_DROPPED = r"[nvme] harland-data queue 1: dropped the completion of cid 14, no longer outstanding\n"
FAULT_RESET = r"[nvme] harland-data I/O queue 1: reset after a timeout, retrying\n"


def tail_line(fnv: int | None = None) -> str:
    fnv = _pattern_fnv(DATA_SECTORS - 200) if fnv is None else fnv
    return (rf"[msix] nvme harland-data nsid 1: LBA {DATA_SECTORS - 200}-{DATA_SECTORS - 1}"
            rf" fnv1a={fnv}\n")


FAULT_LINES = FAULT_GAVE_UP + FAULT_DROPPED + FAULT_RESET + tail_line()
# What the unfixed driver logged in the gate: the late
# completion answers the next command, and every one after it.
DESYNC = (FAULT_GAVE_UP + r"[nvme] command 0x1 timed out\n"
          r"[nvme] completion for cid 14, expected 15\n")
# A stand-in for goliath2 with the two commands the boot runs, on a "pool"
# that is the 4 KiB block at the end of the label gap, "GOLIATH2\n" and then
# one path per line: `check IMAGE` passes when the block is there and `ls
# IMAGE` lists its paths. The real tool is a package build; the boot reads
# the real disk with it.
STUB_GOLIATH2 = f"""#!{sys.executable}
import sys
with open(sys.argv[2], "rb") as f:
    f.seek(65536)
    block = f.read(4096)
if not block.startswith(b"GOLIATH2\\n"):
    sys.exit("goliath2: no label of any device verifies")
if sys.argv[1] == "ls":
    for path in block[len(b"GOLIATH2\\n"):].rstrip(b"\\0").decode().split():
        print("  " + path)
"""


GUARD_SERIAL = (r"kfs: block device 1 holds data that is not a goliath image; not using it\n"
                r"  [!!] Persistent storage (disk holds other data; boot option storage-format formats it)\n")


DAMAGED_SERIAL = (r"kfs: block device 1 holds a goliath pool whose labels are all damaged; not using it\n"
                  r"  [!!] Persistent storage (the pool's labels are all damaged; not formatted)\n")


# --------------------------------------------------------------------------
# Wiring: main.yml
# --------------------------------------------------------------------------


def _build_all() -> list[dict]:
    return ci_local.workflow_job_steps("build-all")


def _step_indices(steps: list[dict], script: str) -> list[int]:
    return [i for i, s in enumerate(steps) if script in str(s.get("run", ""))]


def _step_index(steps: list[dict], script: str) -> int:
    hits = _step_indices(steps, script)
    assert len(hits) == 1, f"want exactly one build-all step running {script}, got {hits}"
    return hits[0]


def _lba_size(step: dict) -> str:
    return str((step.get("env") or {}).get("NVME_LBA_SIZE", "512"))


def test_nvme_boot_runs_after_the_msix_boot_and_before_the_log_upload():
    assert (REPO / NVME_SCRIPT).is_file()
    steps = _build_all()
    nvme = _step_indices(steps, NVME_SCRIPT)
    assert nvme and min(nvme) > _step_index(steps, MSIX_SCRIPT)
    uploads = [i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))]
    assert uploads and min(uploads) > max(nvme), "nvme logs must be uploaded too"


def test_nvme_boots_once_with_512_and_once_with_4096_byte_lbas():
    steps = _build_all()
    sizes = sorted(_lba_size(steps[i]) for i in _step_indices(steps, NVME_SCRIPT))
    assert sizes == ["4096", "512"]


@pytest.mark.parametrize("lba", ["512", "4096"])
def test_nvme_step_is_a_real_gate_with_a_timeout(lba):
    steps = _build_all()
    [step] = [steps[i] for i in _step_indices(steps, NVME_SCRIPT) if _lba_size(steps[i]) == lba]
    assert "continue-on-error" not in step
    assert "|| true" not in step["run"]
    assert step.get("timeout-minutes")
    assert "boot-logs" in step["run"]
    assert "SKIP_BUILD=1" in step["run"], "the step must consume the OS image, not build it"
    parsed = [s for s in ci_local.load_steps() if NVME_SCRIPT in s.run]
    assert len(parsed) == 2 and not any(s.is_setup for s in parsed)


# --------------------------------------------------------------------------
# Verdicts: the script against a stub QEMU
# --------------------------------------------------------------------------


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "repo"
    tools = root / "projects" / "harland" / "tools"
    tools.mkdir(parents=True)
    shutil.copy(REPO / NVME_SCRIPT, tools / "test_nvme_boot.sh")
    (tools / "mkinitramfs.py").write_text(MKINITRAMFS_STUB)
    shutil.copy(REPO / "projects/harland/tools/os_out.sh", tools / "os_out.sh")
    shutil.copy(REPO / "projects/harland/tools/accel.sh", tools / "accel.sh")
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
    return {"root": root, "script": tools / "test_nvme_boot.sh", "stubs": stubs,
            "ovmf": ovmf, "tmp": tmp_path}


def _stub(stubs: Path, name: str, body: str) -> None:
    p = stubs / name
    p.write_text(body)
    p.chmod(0o755)


def _run(tree, serial: str = "", *, persist=True, qemu=True,
         fault: str | None = None, env_extra=None) -> subprocess.CompletedProcess:
    stubs = tree["stubs"]
    _stub(stubs, "qemu-img", QEMU_IMG_STUB)
    if qemu:
        _stub(stubs, "qemu-system-x86_64", QEMU_STUB)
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
        # The fault boot logs what the main boot does, plus its own lines
        "FAKE_FAULT_SERIAL": serial + FAULT_LINES if fault is None else fault,
        "FAKE_PERSIST": "1" if persist else "0",
        "GUARD_SERIAL": GUARD_SERIAL,
        "DAMAGED_SERIAL": DAMAGED_SERIAL,
        **(env_extra or {}),
    }
    return subprocess.run(["/bin/bash", str(tree["script"])], env=env,
                          capture_output=True, text=True, timeout=60)


@pytest.mark.integration
def test_missing_qemu_is_a_setup_error(tree):
    r = _run(tree, qemu=False)
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "qemu-system-x86_64" in r.stderr


@pytest.mark.integration
def test_all_checks_pass_on_two_nvme_disks_and_no_virtio_blk(tree):
    keep = tree["tmp"] / "logs"
    keep.mkdir()
    r = _run(tree, PASSED, env_extra={"KEEP_WORK": str(keep)})
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"read back the pattern (fnv1a={_pattern_fnv()}, 512-byte LBAs)" in r.stdout
    assert "PASS: harland-data is a Goliath 2 pool that checks clean" in r.stdout
    assert "PASS: the label gap kept the pattern; 4 whole 4 KiB blocks changed" in r.stdout
    assert ("PASS (fault): a read after the fault returned what the disk holds "
            f"(fnv1a={_pattern_fnv(DATA_SECTORS - 200)})") in r.stdout
    assert "harland-data" in (keep / "nvme.log").read_text()
    argv = (tree["tmp"] / "stub.log").read_text()
    assert "-device nvme,serial=harland-root,drive=root" in argv
    assert "-device nvme,serial=harland-data,drive=data" in argv
    # harland-root must come first: it is block device 0, the initramfs.
    assert argv.index("harland-root") < argv.index("harland-data")
    assert "virtio-blk" not in argv
    # Four boots: the guard boot, the one with storage-format, the damaged
    # boot, then the fault boot, which alone has fault-nvme.
    assert len(argv.splitlines()) == 5
    assert argv.splitlines()[4] == "FAULT BOOT"
    assert "PASS (fault): the late completion of cid 14 was dropped" in r.stdout
    assert "fault-nvme" in (keep / "nvme-fault.log").read_text()
    assert "PASS (guard): kfs refused harland-data" in r.stdout
    assert "PASS (guard): harland-data still holds the pattern" in r.stdout
    assert "not using it" in (keep / "nvme-guard.log").read_text()
    assert "PASS (damaged): kfs refused the pool" in r.stdout
    assert "PASS (damaged): harland-data is unchanged" in r.stdout
    assert "whose labels are all damaged" in (keep / "nvme-damaged.log").read_text()


# --------------------------------------------------------------------------
# without storage-format, kfs must not touch harland-data
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_guard_boot_without_the_refusal_line_fails(tree):
    """The mutation that drops the storage-claim guard: kfs treats the
    patterned disk as blank and says nothing."""
    r = _run(tree, PASSED, env_extra={"FAKE_GUARD_SERIAL": PERSIST})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (guard): kfs did not log" in r.stdout


@pytest.mark.integration
def test_guard_boot_that_writes_the_data_disk_fails(tree):
    """kfs logs the refusal but a save still reaches the disk."""
    r = _run(tree, PASSED, env_extra={"FAKE_GUARD_WRITE": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (guard): the boot without storage-format wrote" in r.stdout


@pytest.mark.integration
def test_damaged_boot_that_formats_the_pool_fails(tree):
    """kfs takes a pool whose four labels are damaged for a blank disk."""
    r = _run(tree, PASSED, env_extra={"FAKE_DAMAGED_SERIAL": PERSIST, "FAKE_DAMAGED_WRITE": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL (damaged): kfs did not log" in r.stdout
    assert "FAIL (damaged): the boot wrote" in r.stdout


@pytest.mark.integration
def test_the_real_boots_data_disk_is_64_mib():
    """Only these tests shrink the disk: a boot that sets nothing gets the
    size a pool needs for a chunk between its labels, and no CI step sets it."""
    r = subprocess.run(
        ["bash", "-c", '. "$1" && echo "$PATTERN_SECTORS"', "-",
         str(REPO / "projects/harland/tools/pattern_disk.sh")],
        env={"PATH": os.environ["PATH"], "PROJECTS_DIR": str(REPO / "projects")},
        capture_output=True, text=True, check=True)
    assert int(r.stdout) * 512 == 64 << 20
    assert "PATTERN_SECTORS" not in (REPO / ".github/workflows/main.yml").read_text()


@pytest.mark.integration
def test_bad_or_missing_pattern_read_fails(tree):
    rows = [("wrong-data", nvme_line(fnv=_pattern_fnv() ^ 1)),
            ("wrong-size", nvme_line(sectors=DATA_SECTORS - 1)),
            ("no-namespace", "")]
    for row, line in rows:
        r = _run(tree, line + INITRAMFS + PERSIST + SUITE_PASSED)
        assert r.returncode == 1, f"{row}: " + r.stdout + r.stderr
        assert "FAIL: harland-data" in r.stdout, f"{row}: " + r.stdout


@pytest.mark.integration
def test_initramfs_not_loaded_fails(tree):
    r = _run(tree, nvme_line() + PERSIST + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "initramfs did not load" in r.stdout


@pytest.mark.integration
def test_pool_missing_from_the_disk_fails(tree):
    """The kernel says persistent storage came up, but nothing reached the
    disk: the mutation that drops the NVMe write command's doorbell."""
    r = _run(tree, PASSED, persist=False)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: goliath2 check of harland-data failed" in r.stdout
    assert "FAIL: goliath2 ls of harland-data lists no /var/boots" in r.stdout


@pytest.mark.integration
def test_missing_goliath2_is_a_setup_error(tree):
    (tree["root"] / "projects/goliath/build/debug/goliath2").unlink()
    r = _run(tree, PASSED)
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "goliath2 not built" in r.stderr


@pytest.mark.integration
def test_exception_fails_even_if_everything_else_passed(tree):
    r = _run(tree, r"EXCEPTION: #GP\nRIP=0x1\nCR2=0\n" + PASSED)
    assert r.returncode == 1, r.stdout + r.stderr


@pytest.mark.integration
def test_no_verdict_before_the_timeout_fails(tree):
    r = _run(tree, nvme_line() + INITRAMFS + PERSIST)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "did not report ALL TESTS PASSED" in r.stdout


# --------------------------------------------------------------------------
# the 4 KiB-LBA variant (NVME_LBA_SIZE=4096)
# --------------------------------------------------------------------------


PASSED_4K = NET_SKIPPED + nvme_line(lba=4096) + INITRAMFS + PERSIST + SUITE_PASSED


@pytest.mark.integration
def test_network_initialized_without_the_boot_option_fails(tree):
    """The mutation that runs the boot-path NIC tests unconditionally
    (AGAST #4335): this ESP has no \\harland\\net-selftest, so the kernel must
    not even initialize the stack (which probes ENA)."""
    r = _run(tree, NET_SKIPPED + nvme_line() + INITRAMFS + PERSIST + SUITE_PASSED
             + r"[ena] Initializing ENA driver...\n")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "network without the boot option" in r.stdout


@pytest.mark.integration
def test_missing_network_skip_line_fails(tree):
    """The boot must say the NIC tests are off, so a serial log without the
    line can't pass as a gated boot."""
    r = _run(tree, nvme_line() + INITRAMFS + PERSIST + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "skip the network self-tests" in r.stdout


@pytest.mark.integration
def test_4k_variant_passes_on_4096_byte_lbas_and_tells_qemu_so(tree):
    keep = tree["tmp"] / "logs"
    keep.mkdir()
    r = _run(tree, PASSED_4K, env_extra={"NVME_LBA_SIZE": "4096", "KEEP_WORK": str(keep)})
    assert r.returncode == 0, r.stdout + r.stderr
    argv = (tree["tmp"] / "stub.log").read_text()
    for disk in ("root", "data"):
        assert (f"-device nvme,serial=harland-{disk},drive={disk},"
                "logical_block_size=4096,physical_block_size=4096") in argv
    # Its own log name, so the 512-byte step's nvme.log is not overwritten.
    assert "4096-byte LBAs" in (keep / "nvme-4k.log").read_text()


@pytest.mark.integration
def test_4k_variant_fails_if_the_driver_saw_512_byte_lbas(tree):
    """QEMU ignored the option, or the driver misreads LBADS: the pattern
    still hashes right, so only the logged LBA size catches it."""
    r = _run(tree, PASSED, env_extra={"NVME_LBA_SIZE": "4096"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: harland-data" in r.stdout


@pytest.mark.integration
def test_default_variant_keeps_512_byte_lbas(tree):
    r = _run(tree, PASSED_4K)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "logical_block_size" not in (tree["tmp"] / "stub.log").read_text()


@pytest.mark.integration
def test_unknown_lba_size_is_refused(tree):
    r = _run(tree, PASSED, env_extra={"NVME_LBA_SIZE": "1024"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "NVME_LBA_SIZE" in r.stdout


@pytest.mark.integration
def test_the_label_gap_must_keep_the_pattern(tree):
    """A pool never writes the first 64 KiB of its device: a sector there
    that lost the pattern is a write that landed at the wrong LBA."""
    r = _run(tree, PASSED_4K, env_extra={"NVME_LBA_SIZE": "4096", "FAKE_CLOBBER": "1"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "label gap sectors were clobbered: 1" in r.stdout


@pytest.mark.integration
def test_a_sector_changed_outside_a_whole_block_fails(tree):
    """The pool writes whole aligned 4 KiB blocks: one changed sector beside
    them is a write that DMA'd past its buffer or split a block."""
    r = _run(tree, PASSED, env_extra={"FAKE_CLOBBER": "200"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "sectors changed outside whole 4 KiB blocks: 200" in r.stdout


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



# --------------------------------------------------------------------------
# one command times out, and nothing after it may suffer
# --------------------------------------------------------------------------


def _fault_rows() -> list[tuple[str, str, str]]:
    """(row, the fault boot's serial, a line the verdict must print)."""
    passed = NET_SKIPPED + nvme_line() + INITRAMFS + PERSIST + SUITE_PASSED
    wrong_tail = FAULT_GAVE_UP + FAULT_DROPPED + FAULT_RESET + tail_line(_pattern_fnv(DATA_SECTORS - 200) ^ 1)
    return [
        # The unfixed driver: the timed-out write's completion is taken as
        # the next command's, and the save fails.
        ("desync", DESYNC + NET_SKIPPED + nvme_line() + INITRAMFS + SUITE_PASSED,
         "FAIL (fault): a late completion answered a later command"),
        ("fault-never-fired", passed + FAULT_LINES.replace(FAULT_GAVE_UP, ""),
         "FAIL (fault): no '[nvme] fault-nvme: gave up"),
        ("late-completion-kept", passed + FAULT_LINES.replace(FAULT_DROPPED, ""),
         "FAIL (fault): no '[nvme] harland-data queue Q: dropped"),
        ("queue-never-reset", passed + FAULT_LINES.replace(FAULT_RESET, ""),
         "FAIL (fault): no '[nvme] harland-data I/O queue Q: reset"),
        ("no-read-after-the-fault", passed + FAULT_LINES.replace(tail_line(), ""),
         "FAIL (fault): want"),
        ("wrong-read-after-the-fault", passed + wrong_tail, "FAIL (fault): want"),
        # The driver recovered in the log, but the save never reached the disk.
        ("save-failed", NET_SKIPPED + nvme_line() + INITRAMFS + SUITE_PASSED + FAULT_LINES,
         "FAIL: persistent storage did not come up on harland-data"),
    ]


@pytest.mark.integration
def test_fault_boot_that_does_not_recover_fails(tree):
    """AGAST #5898: one row per way the fault boot can go wrong, each run
    after a main boot that passes."""
    for row, fault, want in _fault_rows():
        r = _run(tree, PASSED, fault=fault)
        assert r.returncode == 1, f"{row}: " + r.stdout + r.stderr
        assert want in r.stdout, f"{row}: " + r.stdout
