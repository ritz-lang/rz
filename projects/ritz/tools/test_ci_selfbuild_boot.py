#!/usr/bin/env python3
"""CI must build ritz1 on the Harland guest, byte-identical to the host (M1.6).

projects/harland/tools/test_selfbuild_boot.sh boots the dev-box image (the
OS build in out/, the toolchain's link inputs in /lib, the monorepo at
/src/rz with /share/ritzlib linked into it) with `-- run=/test/selfbuild_check`.
The guest's rz builds /src/rz/projects/ritz/ritz1 with ritz1_bootstrap ->
rllvm -> rld and prints the ELF's sha256 as `SELFBUILD_SHA256 <hex>`; the
host builds the same layer with the guest's plan (`rz build --image-root`)
and the Linux tools, and the two sha256s must match. With COPY_OUT=1 the
guest also writes the ELF to COM1 as base64 lines, which
tools/selfbuild_copyout.py rebuilds on the host, checked against the
guest's size and sha256.

These tests pin:

  * the wiring and the script's contract, in one table: the step runs after
    the self-host boot and before the log upload, gates for real, SKIPs
    without KVM and has a timeout; the script consumes out/ read-only,
    stages the dev-box inputs, boots the guest program and hands the log to
    the decoder;
  * the decoder's verdicts on a transcript, with no QEMU.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_selfbuild_boot.py -q
"""

from __future__ import annotations

import base64
import hashlib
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

# The guest's line payload: 3000 bytes, 4000 base64 characters.
LINE_BYTES = 3000


def transcript(elf: bytes, *, between: str = "", drop: int | None = None,
               sha: str | None = None, size: int | None = None) -> bytes:
    """A serial log as selfbuild_check writes it. `between` lands after the
    first b64 line (a kernel log line); `drop` loses that line."""
    chunks = [elf[i:i + LINE_BYTES] for i in range(0, len(elf), LINE_BYTES)]
    lines = [f"[selfbuild] b64 {base64.b64encode(c).decode()}" for c in chunks]
    sent = len(lines)
    if drop is not None:
        del lines[drop]
    if between:
        lines.insert(1, between)
    digest = sha or hashlib.sha256(elf).hexdigest()
    body = "\r\n".join([
        "[selfbuild] building /src/rz/projects/ritz/ritz1 on the guest",
        "Building ritz1",
        "[selfbuild] build ok in 123456 ms",
        f"[selfbuild] elf {size if size is not None else len(elf)} bytes sha256 {digest}",
        *lines,
        f"[selfbuild] end {sent} lines in 4321 ms",
        "[selfbuild] ALL PASSED",
        "[init] run /test/selfbuild_check exited 0",
    ])
    return (body + "\r\n").encode()


ELF_BYTES = b"\x7fELF" + bytes(range(256)) * 40   # 10,244 bytes: four lines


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
    kernel's free pages at boot less its low water) to a budget, and compares
    the guest's sha256 with the reference's, decoding the copy-out only when
    asked; the guest builds ritz1 with rz, prints its sha256 and, with
    --copy-out, sends lines that each fit COM1's 4096-byte ring."""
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
            "build --image-root", "SELFBUILD_SHA256", 'COPY_OUT" = "1"', "--copy-out",
            "guest sha256 $guest_sha, host sha256 $REF_SHA")],
        *[(f"guest {w}", (guest, w)) for w in (
            '"/bin/rz"', '"build"', '"/src/rz/projects/ritz/ritz1"',
            f"const LINE_BYTES: i64 = {LINE_BYTES}", '"SELFBUILD_SHA256 {sha',
            '"--copy-out"')],
    ])
    assert len(copyout.B64) + LINE_BYTES * 4 // 3 + 1 <= 4096


def _corrupt(log: bytes) -> bytes:
    at = log.index(b"[selfbuild] b64 ") + len(b"[selfbuild] b64 ") + 10
    return log[:at] + b"!" + log[at + 1:]


def test_decode_accepts_only_a_whole_verified_copy():
    """Kernel text between or in front of b64 lines is skipped; a lost line,
    a wrong size or sha256, a corrupt line or a failed build is refused."""
    whole = transcript(ELF_BYTES)
    got = copyout.decode(whole)
    assert got.sha256 == hashlib.sha256(ELF_BYTES).hexdigest()
    assert (got.build_ms, got.send_ms, got.lines) == (123456, 4321, 4)

    def accepts(log):
        assert copyout.decode(log).elf == ELF_BYTES

    def refuses(log, why):
        with pytest.raises(copyout.CopyOutError, match=why):
            copyout.decode(log)

    assert_rows(accepts, [
        ("whole", (whole,)),
        ("kernel line between", (transcript(
            ELF_BYTES, between="[+12.345] [klog] virtio-blk: request done"),)),
        ("open kernel line in front", (whole.replace(
            b"[selfbuild] b64 ", b"[+1.0] partial[selfbuild] b64 ", 1),)),
    ])
    assert_rows(refuses, [
        ("lost line", (transcript(ELF_BYTES, drop=2), "3 b64 lines arrived, the guest sent 4")),
        ("size", (transcript(ELF_BYTES, size=len(ELF_BYTES) + 1), "decoded 10244 bytes")),
        ("sha256", (transcript(ELF_BYTES, sha="0" * 64), "decoded sha256")),
        ("corrupt", (_corrupt(whole), "does not decode")),
        ("failed build", (b"[selfbuild] FAIL rz build exited 1\r\n[selfbuild] FAILED\r\n",
                          "`build ok`")),
    ])


@pytest.mark.integration
def test_cli_writes_the_elf(tmp_path):
    log = tmp_path / "selfbuild.log"
    log.write_bytes(transcript(ELF_BYTES))
    out = tmp_path / "ritz1.harland"
    r = subprocess.run([sys.executable, str(COPYOUT), str(log), str(out)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert out.read_bytes() == ELF_BYTES
    assert "guest build 123456 ms" in r.stdout and "10244 bytes" in r.stdout
