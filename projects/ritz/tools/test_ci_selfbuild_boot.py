#!/usr/bin/env python3
"""CI must build ritz1 on the Harland guest, byte-identical to the host (M1.6).

projects/harland/tools/test_selfbuild_boot.sh boots the dev-box image (the
OS build in out/, the toolchain's link inputs in /lib, the monorepo at
/src/rz with /share/ritzlib linked into it) with `-- run=/test/selfbuild_check`.
/src is read-only, so the guest's rz builds projects/ritz/ritz1 in the storage
disk's copy of the monorepo, at /home/harland/rz (tools/work_tree.sh), with
ritz1_bootstrap -> rllvm -> rld, prints the ELF's sha256 as `SELFBUILD_SHA256 <hex>` and saves
the ELF to /var, which kfs writes to the boot's data disk. The host builds
the same layer with the guest's plan (`rz build --image-root`) and the Linux
tools, and the two sha256s must match (tools/guest_reference.sh, which the
netd-restart boot holds its debug netd to as well). tools/selfbuild_copyout.py takes the
guest's ELF out of the disk's Goliath 2 pool on the host, checked against the
guest's size and sha256.

These tests pin:

  * the wiring and the script's contract, in one table: the step runs after
    the console suite and before the log upload, gates for real, SKIPs
    without KVM and has a timeout; the script consumes out/ read-only,
    stages the dev-box inputs, boots the guest program with a data disk and
    hands the log and the disk to the copy-out;
  * the hash verdict both boots share, on a log and a reference;
  * the copy-out's verdicts on a log and a disk, with no QEMU and a
    stand-in goliath2 tool.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_selfbuild_boot.py -q
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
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
SUITES = "projects/harland/tools/session_suite.sh console"
COPYOUT = REPO / "projects/harland/tools/selfbuild_copyout.py"
GUEST = REPO / "projects/harland/tier1/src/selfbuild_check.ritz"
TARGET = REPO / "projects/harland/tier1/src/build_target.ritz"
REFERENCE_SH = REPO / "projects/harland/tools/guest_reference.sh"
RESTART = "projects/harland/tools/test_netd_restart_boot.sh"
RESTART_GUEST = REPO / "projects/harland/svc/src/netd_restart_check.ritz"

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
        "[selfbuild] building ritz1.harland of /home/harland/rz/projects/ritz/ritz1 on the guest",
        "Building ritz1",
        "[selfbuild] build ok in 123456 ms",
        f"[selfbuild] elf {size if size is not None else len(elf)} bytes sha256 {digest}",
    ]
    if saved:
        lines.append("[selfbuild] saved /var/ritz1.harland in 4321 ms")
    lines += ["[selfbuild] ALL PASSED", "[init] run /test/selfbuild_check exited 0"]
    return ("\r\n".join(lines) + "\r\n").encode()


# --------------------------------------------------------------------------
# Wiring: main.yml
# --------------------------------------------------------------------------


def _build_all() -> list[dict]:
    return ci_local.workflow_job_steps("build-all")


def _indices(steps: list[dict], script: str) -> list[int]:
    return [i for i, s in enumerate(steps) if script in str(s.get("run", ""))]


def test_the_step_script_and_guest_keep_their_contract():
    """The step: after the console suite (its selfhost test), before the log upload; a real gate
    that SKIPs without KVM; the script's own cap ends a hung guest before the
    step's timeout kills it, so the serial tail is printed.

    The script consumes out/ read-only, stages the dev-box inputs, builds the
    host's reference from the same layer with the guest's plan while the
    guest boots, boots the
    guest program at the dev box's 2G, holds the boot's peak memory use (the
    kernel's free pages at boot less its low water) to a budget, gives it the
    monorepo's writable copy on virtio-blk device 1, boots the ESP from a disk image
    on virtio-blk device 0 (a vvfat directory on IDE spent 44 s of the
    boot reading the initramfs), prints where its wall time went, compares the guest's sha256 with
    the reference's and reads the ELF off that disk; the guest builds ritz1
    with rz, prints its sha256 and saves it to /var with a sync."""
    script = (REPO / SCRIPT).read_text()
    guest = GUEST.read_text() + TARGET.read_text()
    steps = _build_all()
    [boot, release] = _indices(steps, SCRIPT)
    [console] = _indices(steps, SUITES)
    step = steps[boot]
    uploads = [i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))]
    default = int(script.split("BOOT_TIMEOUT:-", 1)[1].split("}", 1)[0])
    parsed = [s for s in ci_local.load_steps() if SCRIPT in s.run]

    def check(ok, why):
        assert ok, why

    assert_rows(check, [
        ("order", (boot > console, "runs after the suite that checks /src/rz")),
        ("upload", (bool(uploads) and min(uploads) > release, "selfbuild.log is uploaded")),
        ("release", (release == boot + 1
                     and steps[release]["run"].rstrip().endswith("test_selfbuild_boot.sh netd-release")
                     and "boot-logs/selfbuild-netd-release" in steps[release]["run"],
                     "the release netd build boots next, into its own logs")),
        ("gates", ("continue-on-error" not in step and "|| true" not in step["run"],
                   "the step gates for real")),
        ("parsed", (len(parsed) == 2 and not any(p.is_setup for p in parsed), "ci_local runs both")),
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
            "run=/test/selfbuild_check $WORK_TREE/$PACKAGE $BIN", "selfbuild_copyout.py",
            "PACKAGE=projects/ritz/ritz1; BIN=ritz1.harland",
            "PACKAGE=projects/harland/system; BIN=netd", '--name "$BIN"',
            "netd-release)", "PROFILE=release",
            "$BIN$GUEST_PROFILE",
            'GUEST_MEM="${GUEST_MEM:-2G}"', '-m "$GUEST_MEM"', "Free pages:", "-vga none",
            "[exit] free pages low water", "PEAK_BUDGET_MIB",
            "tools/work_tree.sh", "work_tree_disk", "data.img", "drive=data",
            "[selfbuild] /src is read-only", '--goliath2 "$GOLIATH2"',
            "tools/guest_reference.sh", "guest_reference_wait",
            'guest_reference_verdict "harland/tools/test_selfbuild_boot.sh $SHA_CHECK"',
            "inventory/esp_image.py", "drive=esp,disable-legacy=on,bootindex=0",
            "selfbuild: phases")],
        *[(f"reference {w}", (REFERENCE_SH.read_text(), w)) for w in (
            "build --image-root", '--bin "$BIN"', "flags=(--release)", "build/$profile/$BIN")],
        *[(f"guest {w}", (guest, w)) for w in (
            '"/bin/rz"', '"build"', '"--bin"', '"--release"', '"build/release"', '"/var"', "sync()",
            '"SELFBUILD_SHA256 {sha')],
    ])
    assert "fat:rw:" not in script, "the ESP is a disk image, not a vvfat directory"


def test_the_netd_restart_boot_checks_the_debug_netd_it_builds():
    """One boot builds the debug netd: the restart boot, which starts the
    host's reference before QEMU and judges the guest's hash after it. The
    guest reports the hash before pkgsign or svc sees the build."""
    script = (REPO / RESTART).read_text()
    guest = RESTART_GUEST.read_text()

    def in_order(text, *wants):
        at = [text.find(w) for w in wants]
        assert -1 not in at and at == sorted(at), dict(zip(wants, at))

    assert_rows(in_order, [
        ("script", (script, "guest_reference_need\n", "guest_reference_start ", "\nqemu-system-x86_64 ",
                    "guest_reference_wait", 'guest_reference_verdict "harland/tools/test_netd_restart_boot.sh netd-sha256"')),
        ("guest", (guest, 'run_ok("rz build"', "report_hash()?", "start_svc(@restart)", 'run_ok("pkgsign"')),
        ("line", (guest, "fn report_hash", '"SELFBUILD_SHA256 {sha')),
    ])
    assert "netd)" not in (REPO / SCRIPT).read_text(), "test_selfbuild_boot.sh has no debug netd target"


@pytest.mark.integration
def test_the_hash_verdict_refuses_one_changed_byte(tmp_path):
    """guest_reference_verdict passes the guest's sha256 when it is the
    reference's, and fails when one byte of the reference differs or the
    guest reported no hash."""
    changed = bytearray(ELF_BYTES)
    changed[100] ^= 1
    line = f"SELFBUILD_SHA256 {hashlib.sha256(ELF_BYTES).hexdigest()}\r\n"

    def verdict(log, reference, code, want):
        (tmp_path / "log").write_text(log)
        (tmp_path / "netd.reference").write_bytes(reference)
        (tmp_path / "netd").write_bytes(ELF_BYTES)
        r = subprocess.run(
            ["bash", "-uc", '. "$1"; BIN=netd REFERENCE="$2/netd.reference"; '
             'guest_reference_verdict "harland/tools/test_x_boot.sh netd-sha256" "$2/log" "$2/netd"',
             "bash", str(REFERENCE_SH), str(tmp_path)],
            capture_output=True, text=True,
            env={**os.environ, "PROJECTS_DIR": str(REPO / "projects"), "OS_COMPILER": "ritz1"})
        assert r.returncode == code and want in r.stdout, r.stdout + r.stderr

    assert_rows(verdict, [
        ("same", (line, ELF_BYTES, 0, "byte-identical: guest sha256")),
        ("one byte", (line, bytes(changed), 1, "FAIL: the guest's netd is not the host's")),
        ("where", (line, bytes(changed), 1, "first difference (byte offset, guest, host):   101 ")),
        ("no line", ("[netd_restart] built\r\n", ELF_BYTES, 1, 'FAIL: no "SELFBUILD_SHA256 <hex>" line')),
    ])


def test_tier1_boot_reads_the_disk_through_goliath2():
    """The tier-1 boot's saved-subtree check lists the disk with goliath2, the
    one host-side reader of the pool, and carries no copy of the format."""
    script = (REPO / "projects/harland/tools/test_tier1_boot.sh").read_text()
    assert '"$GOLIATH2" ls' in script
    assert "GOLIATHB" not in script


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


# A stand-in for goliath2 with the one command the copy-out runs, on a "pool"
# that is "STUBPOOL\n<path>\n<bytes>": `cat IMAGE PATH` writes the bytes
# when the path is the one the image holds, and fails otherwise. Building the
# real tool is a package build (test_tools_no_package_builds.py); the boot
# step reads a real disk with it.
STUB_GOLIATH2 = f"""#!{sys.executable}
import sys
raw = open(sys.argv[2], "rb").read()
if not raw.startswith(b"STUBPOOL\\n"):
    sys.exit("goliath2: no label of any device verifies")
path, _, data = raw[len(b"STUBPOOL\\n"):].partition(b"\\n")
if sys.argv[1] != "cat" or sys.argv[3].encode() != path:
    sys.exit("goliath2: not found")
sys.stdout.buffer.write(data)
"""


@pytest.fixture(scope="module")
def goliath2(tmp_path_factory) -> str:
    stub = tmp_path_factory.mktemp("goliath2") / "goliath2"
    stub.write_text(STUB_GOLIATH2)
    stub.chmod(0o755)
    return str(stub)


def pool(path: str, data: bytes) -> bytes:
    """The stand-in's pool holding `path` = `data`."""
    return b"STUBPOOL\n" + path.encode() + b"\n" + data


@pytest.mark.integration
def test_copyout_accepts_only_the_guests_elf(goliath2):
    """The ELF from the disk when its size and sha256 are the guest's."""
    disk = pool("/var/ritz1.harland", ELF_BYTES)
    elf, summary = copyout.copyout(transcript(ELF_BYTES), disk, goliath2)
    assert elf == ELF_BYTES
    assert "saved to /var in 4321 ms" in summary

    def refuses(log, raw, why):
        with pytest.raises(copyout.CopyoutError, match=why):
            copyout.copyout(log, raw, goliath2)

    assert_rows(refuses, [
        ("size", (transcript(ELF_BYTES, size=len(ELF_BYTES) + 1), disk, "bytes, the guest's")),
        ("sha256", (transcript(ELF_BYTES, sha="0" * 64), disk, "sha256 .*, the guest's")),
        ("not a pool", (transcript(ELF_BYTES), b"not a pool" * 4, "not in the disk's pool")),
        ("other file", (transcript(ELF_BYTES), pool("/other", ELF_BYTES), "not in the disk's pool")),
        ("pool root", (transcript(ELF_BYTES), pool("/ritz1.harland", ELF_BYTES), "not in the disk's pool")),
    ])


@pytest.mark.integration
def test_cli_names_the_file_the_guest_saved(tmp_path, goliath2):
    """--name netd reads /var/netd off the disk and the guest's netd lines;
    a log that saved ritz1.harland instead is refused."""
    raw = tmp_path / "data.img"
    raw.write_bytes(pool("/var/netd", ELF_BYTES))
    netd_log = transcript(ELF_BYTES).replace(b"/var/ritz1.harland", b"/var/netd")
    out = tmp_path / "netd"

    def run(log: bytes):
        (tmp_path / "selfbuild.log").write_bytes(log)
        return subprocess.run([sys.executable, str(COPYOUT), str(tmp_path / "selfbuild.log"),
                               str(raw), str(out), "--goliath2", goliath2, "--name", "netd"],
                              capture_output=True, text=True)

    ok = run(netd_log)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert out.read_bytes() == ELF_BYTES and f"netd {len(ELF_BYTES)} bytes" in ok.stdout
    refused = run(transcript(ELF_BYTES))
    assert refused.returncode == 1 and "did not save" in refused.stdout


@pytest.mark.integration
def test_cli_writes_the_elf(tmp_path, goliath2):
    log = tmp_path / "selfbuild.log"
    log.write_bytes(transcript(ELF_BYTES))
    raw = tmp_path / "data.img"
    raw.write_bytes(pool("/var/ritz1.harland", ELF_BYTES))
    out = tmp_path / "ritz1.harland"
    r = subprocess.run([sys.executable, str(COPYOUT), str(log), str(raw), str(out),
                        "--goliath2", goliath2], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert out.read_bytes() == ELF_BYTES
    assert "guest build 123456 ms" in r.stdout and f"{len(ELF_BYTES)} bytes" in r.stdout
