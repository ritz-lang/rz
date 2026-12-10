#!/usr/bin/env python3
"""CI must build ritz1 on the Harland guest, byte-identical to the host (M1.6).

projects/harland/tools/test_selfbuild_boot.sh boots the dev-box image (the
OS build in out/, the toolchain's link inputs in /lib, the monorepo at
/src/rz with /share/ritzlib linked into it) with `-- run=/test/selfbuild_check`.
The guest's rz builds /src/rz/projects/ritz/ritz1 with ritz1_bootstrap ->
rllvm -> rld, prints the ELF's sha256 as `SELFBUILD_SHA256 <hex>` and saves
the ELF to /var, which kfs writes to the boot's data disk. The host builds
the same layer with the guest's plan (`rz build --image-root`) and the Linux
tools, and the two sha256s must match. tools/selfbuild_copyout.py takes the
guest's ELF out of the disk's goliath image on the host, checked against the
guest's size and sha256.

These tests pin:

  * the wiring and the script's contract, in one table: the step runs after
    the self-host boot and before the log upload, gates for real, SKIPs
    without KVM and has a timeout; the script consumes out/ read-only,
    stages the dev-box inputs, boots the guest program with a data disk and
    hands the log and the disk to the copy-out;
  * the copy-out's verdicts on a log and a disk, with no QEMU and a
    stand-in goliath CLI.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_selfbuild_boot.py -q
"""

from __future__ import annotations

import hashlib
import struct
import importlib.util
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
SCRIPT = "projects/harland/tools/test_selfbuild_boot.sh"
SELFHOST = "projects/harland/tools/test_selfhost_boot.sh"
COPYOUT = REPO / "projects/harland/tools/selfbuild_copyout.py"
GUEST = REPO / "projects/harland/tier1/src/selfbuild_check.ritz"

_spec = importlib.util.spec_from_file_location("selfbuild_copyout", COPYOUT)
copyout = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = copyout
_spec.loader.exec_module(copyout)

ELF_BYTES = b"\x7fELF" + bytes(range(256)) * 40


def transcript(elf: bytes, *, sha: str | None = None, size: int | None = None,
               saved: bool = True) -> bytes:
    """A serial log as selfbuild_check writes it."""
    digest = sha or hashlib.sha256(elf).hexdigest()
    lines = [
        "[selfbuild] building /src/rz/projects/ritz/ritz1 on the guest",
        "Building ritz1",
        "[selfbuild] build ok in 123456 ms",
        f"[selfbuild] elf {size if size is not None else len(elf)} bytes sha256 {digest}",
    ]
    if saved:
        lines.append("[selfbuild] saved /var/ritz1.harland in 4321 ms")
    lines += ["[selfbuild] ALL PASSED", "[init] run /test/selfbuild_check exited 0"]
    return ("\r\n".join(lines) + "\r\n").encode()


def slot_header(gen: int, lba: int, length: int, *, version: int = 2) -> bytes:
    """One slot header as goliath's block_store writes it."""
    head = copyout.MAGIC + struct.pack("<IIQQQ", version, copyout.SECTOR, gen, lba, length)
    head = head.ljust(copyout.CHECKSUM_AT, b"\0")
    return head + struct.pack("<Q", copyout.fnv1a64(head))


def disk(images: list[tuple[int, bytes]], sectors: int = 64) -> bytes:
    """A data disk holding each (generation, image), one per slot header."""
    out = bytearray(sectors * copyout.SECTOR)
    lba = copyout.HEADERS
    for slot, (gen, image) in enumerate(images):
        out[slot * copyout.SECTOR:(slot + 1) * copyout.SECTOR] = slot_header(gen, lba, len(image))
        out[lba * copyout.SECTOR:lba * copyout.SECTOR + len(image)] = image
        lba += -(-len(image) // copyout.SECTOR)
    return bytes(out)


# --------------------------------------------------------------------------
# Wiring: main.yml
# --------------------------------------------------------------------------


def _build_all() -> list[dict]:
    return yaml.safe_load(ci_local.WORKFLOW.read_text())["jobs"]["build-all"]["steps"]


def _indices(steps: list[dict], script: str) -> list[int]:
    return [i for i, s in enumerate(steps) if script in str(s.get("run", ""))]


def test_the_step_script_and_guest_keep_their_contract():
    """The step: after the self-host boot, before the log upload; a real gate
    that SKIPs without KVM; the script's own cap ends a hung guest before the
    step's timeout kills it, so the serial tail is printed.

    The script consumes out/ read-only, stages the dev-box inputs, builds the
    host's reference from the same layer with the guest's plan, boots the
    guest program at the dev box's 2G, holds the boot's peak memory use (the
    kernel's free pages at boot less its low water) to a budget, gives it a
    blank data disk as virtio-blk device 1, compares the guest's sha256 with
    the reference's and reads the ELF off that disk; the guest builds ritz1
    with rz, prints its sha256 and saves it to /var with a sync."""
    script = (REPO / SCRIPT).read_text()
    guest = GUEST.read_text()
    steps = _build_all()
    [boot] = _indices(steps, SCRIPT)
    [selfhost] = _indices(steps, SELFHOST)
    step = steps[boot]
    uploads = [i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))]
    default = int(script.split("BOOT_TIMEOUT:-", 1)[1].split("}", 1)[0])
    parsed = [s for s in ci_local.load_steps() if SCRIPT in s.run]

    def check(ok, why):
        assert ok, why

    assert_rows(check, [
        ("order", (boot > selfhost, "runs after the self-host boot")),
        ("upload", (bool(uploads) and min(uploads) > boot, "selfbuild.log is uploaded")),
        ("gates", ("continue-on-error" not in step and "|| true" not in step["run"],
                   "the step gates for real")),
        ("parsed", (len(parsed) == 1 and not parsed[0].is_setup, "ci_local runs it")),
        ("cap", (default < step["timeout-minutes"] * 60, "BOOT_TIMEOUT under the step timeout")),
        *[(word, (word in step["run"], f"the step sets {word}"))
          for word in ("REQUIRE_KVM=1", "SKIP_BUILD=1", "KEEP_WORK=", "boot-logs/selfbuild")],
    ])

    def has(text, want):
        assert want in text, f"missing {want}"

    assert_rows(has, [
        *[(f"script {w}", (script, w)) for w in (
            "os_out.sh", "accel_setup", "src_layer.py", "--layer",
            ":/lib/ritz_start.o", ":/lib/linker_pie.ld",
            "run=/test/selfbuild_check", "selfbuild_copyout.py", "ritz1.harland",
            "GUEST_MEM=2G", '-m "$GUEST_MEM"', "Free pages:", "-vga none",
            "[exit] free pages low water", "PEAK_BUDGET_MIB",
            "data.img", "drive=data", '--goliath "$GOLIATH"',
            "build --image-root", "SELFBUILD_SHA256",
            "guest sha256 $guest_sha, host sha256 $REF_SHA")],
        *[(f"guest {w}", (guest, w)) for w in (
            '"/bin/rz"', '"build"', '"/src/rz/projects/ritz/ritz1"',
            '"/var/ritz1.harland"', "sync()", '"SELFBUILD_SHA256 {sha')],
    ])


def test_disk_image_is_the_newest_valid_slot():
    """The image the newest valid header names; a header with a bad magic,
    checksum, version, generation or an image past the disk's end is
    skipped, and a disk with none is refused."""
    old, new = b"old image", b"new image"

    def names(raw, want):
        assert copyout.disk_image(raw) == want

    def damaged(raw):
        with pytest.raises(copyout.CopyoutError, match="no valid goliath slot header"):
            copyout.disk_image(raw)

    newest = disk([(1, old), (2, new)])
    bad_sum = bytearray(newest)
    bad_sum[copyout.SECTOR + 16] ^= 1           # slot 1's generation, after the checksum
    assert_rows(names, [
        ("newest", (newest, new)),
        ("newest in slot 0", (disk([(3, new), (2, old)]), new)),
        ("bad checksum skipped", (bytes(bad_sum), old)),
    ])
    one = slot_header(1, 2, 5).ljust(copyout.SECTOR, b"\0")
    assert_rows(damaged, [
        ("blank", (bytes(64 * copyout.SECTOR),)),
        ("bad magic", (b"X" + newest[1:copyout.SECTOR] + bytes(63 * copyout.SECTOR),)),
        ("version", (slot_header(1, 2, 5, version=1).ljust(4 * copyout.SECTOR, b"\0"),)),
        ("version 4", (slot_header(1, 2, 5, version=4).ljust(4 * copyout.SECTOR, b"\0"),)),
        ("generation 0", (slot_header(0, 2, 5).ljust(4 * copyout.SECTOR, b"\0"),)),
        ("past the end", (one + bytes(copyout.SECTOR),)),
    ])


def goliath_image(root: bytes, blobs: list[tuple[bytes, bytes]]) -> bytes:
    """A goliath image: `root` and (id, data) blobs, as goliath.image writes it."""
    out = [copyout.IMAGE_HEADER.pack(copyout.IMAGE_MAGIC, copyout.IMAGE_VERSION, len(blobs), root)]
    for blob_id, data in blobs:
        out += [copyout.BLOB_HEADER.pack(blob_id, len(data)), data]
    return b"".join(out)


def test_chain_image_merges_a_chain_under_its_last_root():
    """A whole image then one of changes, the second on the sector after the
    first's end: one image with every blob, under the second's root. One
    image is itself; a chain cut short or padded past its end is refused."""
    a, b, c = (bytes([n]) * 32 for n in (1, 2, 3))
    first = goliath_image(a, [(a, b"root one"), (b, b"file")])
    second = goliath_image(c, [(c, b"root two")])
    pad = -len(first) % copyout.SECTOR
    chain = first + bytes(pad) + second
    assert copyout.chain_image(chain) == goliath_image(
        c, [(a, b"root one"), (b, b"file"), (c, b"root two")])
    assert copyout.chain_image(first) == first
    for bad in (first[:-1], first + bytes(pad + 1), chain[:-1]):
        with pytest.raises(copyout.CopyoutError):
            copyout.chain_image(bad)


def test_guest_report_needs_the_build_and_the_save():
    """The guest's size and sha256 and its two times; no elf or saved line
    is refused."""
    assert copyout.guest_report(transcript(ELF_BYTES)) == (
        len(ELF_BYTES), hashlib.sha256(ELF_BYTES).hexdigest(), 123456, 4321)

    def refuses(log, why):
        with pytest.raises(copyout.CopyoutError, match=why):
            copyout.guest_report(log)

    assert_rows(refuses, [
        ("failed build", (b"[selfbuild] FAIL rz build exited 1\r\n", "did not build")),
        ("not saved", (transcript(ELF_BYTES, saved=False), "did not save")),
    ])


# A stand-in for the goliath CLI with the two commands the copy-out runs, on
# a store that is one goliath image whose root blob, in place of a
# directory, is "<path>\n<file blob id, hex>": `ls PATH` prints
# "<blob> <size> <path>" or fails, `get BLOB` writes the bytes. Building the
# real CLI is a package build (test_tools_no_package_builds.py); the boot
# step reads a real disk with it.
STUB_GOLIATH = f"""#!{sys.executable}
import os, struct, sys
raw = open(os.environ["GOLIATH_STORE"], "rb").read()
magic, version, count, root = struct.unpack_from("<8sII32s", raw, 0)
if magic != b"GOLIATHS":
    sys.exit("goliath: not a store")
blobs, off = {{}}, 48
for _ in range(count):
    blob_id, size = struct.unpack_from("<32sQ", raw, off)
    blobs[blob_id.hex()] = raw[off + 40:off + 40 + size]
    off += 40 + size
path, _, blob = blobs[root.hex()].decode().partition("\\n")
cmd, arg = sys.argv[1], sys.argv[2]
if cmd == "ls" and arg == path and blob in blobs:
    print(blob, len(blobs[blob]), arg)
elif cmd == "get" and arg in blobs:
    sys.stdout.buffer.write(blobs[arg])
else:
    sys.exit(f"goliath: {{cmd}} {{arg}}: not found")
"""


@pytest.fixture(scope="module")
def goliath(tmp_path_factory) -> str:
    stub = tmp_path_factory.mktemp("goliath") / "goliath"
    stub.write_text(STUB_GOLIATH)
    stub.chmod(0o755)
    return str(stub)


def stub_tree(root: bytes, file_id: bytes, data: bytes) -> list[tuple[bytes, bytes]]:
    """The stub CLI's tree: a root naming IMAGE_PATH = `data` at `file_id`."""
    return [(root, copyout.IMAGE_PATH.encode() + b"\n" + file_id.hex().encode()),
            (file_id, data)]


@pytest.fixture(scope="module")
def var_disk() -> bytes:
    """A data disk whose chain holds /ritz1.harland = ELF_BYTES: a whole
    image of an older file, then an image of the save that replaced it."""
    old = goliath_image(b"\1" * 32, stub_tree(b"\1" * 32, b"\2" * 32, b"old elf"))
    new = goliath_image(b"\3" * 32, stub_tree(b"\3" * 32, b"\4" * 32, ELF_BYTES))
    chain = old + bytes(-len(old) % copyout.SECTOR) + new
    return disk([(1, chain)], sectors=copyout.HEADERS + len(chain) // copyout.SECTOR + 1)


@pytest.mark.integration
def test_copyout_accepts_only_the_guests_elf(var_disk, goliath):
    """The ELF from the disk when its size and sha256 are the guest's."""
    elf, summary = copyout.copyout(transcript(ELF_BYTES), var_disk, goliath)
    assert elf == ELF_BYTES
    assert "saved to /var in 4321 ms" in summary

    def refuses(log, raw, why):
        with pytest.raises(copyout.CopyoutError, match=why):
            copyout.copyout(log, raw, goliath)

    assert_rows(refuses, [
        ("size", (transcript(ELF_BYTES, size=len(ELF_BYTES) + 1), var_disk, "bytes, the guest's")),
        ("sha256", (transcript(ELF_BYTES, sha="0" * 64), var_disk, "sha256 .*, the guest's")),
        ("not an image", (transcript(ELF_BYTES), disk([(1, b"not a goliath image" * 4)]),
                          "no goliath image")),
    ])


@pytest.mark.integration
def test_cli_writes_the_elf(tmp_path, var_disk, goliath):
    log = tmp_path / "selfbuild.log"
    log.write_bytes(transcript(ELF_BYTES))
    raw = tmp_path / "data.img"
    raw.write_bytes(var_disk)
    out = tmp_path / "ritz1.harland"
    r = subprocess.run([sys.executable, str(COPYOUT), str(log), str(raw), str(out),
                        "--goliath", goliath], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert out.read_bytes() == ELF_BYTES
    assert "guest build 123456 ms" in r.stdout and f"{len(ELF_BYTES)} bytes" in r.stdout
