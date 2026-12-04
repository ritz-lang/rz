"""Boot tests probe KVM usability instead of trusting /dev/kvm (#5529-adjacent).

A WSL2 host can expose `/dev/kvm` readable and writable with no kernel module
behind it.  A test that picks `-accel kvm` from that check gets a QEMU that
connects its serial port and exits at once with "Could not access KVM kernel
module: No such device"; reading only the guest console reports it as a dead
guest.  That is how `Boot harland and run /bin/dig against a hermetic DNS
fixture` failed on omegalisk while every other boot passed.

`projects/harland/tools/accel.sh` probes QEMU itself (the rule
`test_selfhost_boot.sh` already used).  These tests keep the permission-only
check from coming back.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "harland" / "tools"

WEAK = re.compile(r"\[\s*-r\s+/dev/kvm\s*\]")


def _scripts() -> list[Path]:
    return sorted(TOOLS.glob("*.sh"))


def test_no_script_chooses_an_accelerator_from_dev_kvm_permissions():
    offenders = [p.name for p in _scripts() if WEAK.search(p.read_text())]
    assert not offenders, (
        "these boot scripts pick -accel kvm from /dev/kvm permissions, which "
        f"lie on WSL2; use accel.sh's detect_accel instead: {offenders}"
    )


def test_accel_probes_qemu_and_falls_back_to_tcg():
    helper = (TOOLS / "accel.sh").read_text()
    assert "detect_accel()" in helper
    assert "-accel kvm" in helper, "the probe must start QEMU under KVM"
    assert "ACCEL=tcg" in helper, "a failed probe must fall back to TCG"


def test_every_accel_chooser_sources_the_probe():
    choosers = [
        p.name
        for p in _scripts()
        if "if [ -z \"${ACCEL:-}\" ]" in p.read_text()
    ]
    assert choosers, "expected the boot scripts to choose an accelerator"
    for name in choosers:
        text = (TOOLS / name).read_text()
        assert 'accel.sh' in text and 'detect_accel' in text, (
            f"{name} chooses ACCEL without accel.sh's probe"
        )


# A TCG boot runs several times slower than a KVM one: the dig boot took
# about 6 min per NIC at BOOT_TIMEOUT=300 on a TCG-only host, against 33.5 s
# under KVM.  A gate's per-boot cap is sized for KVM, so accel.sh scales it
# under TCG by test_selfhost_boot.sh's factor.

TCG_FACTOR = 4
CAP_USE = re.compile(r"\$\{BOOT_TIMEOUT\b")


def _accel_timeout(accel: str, seconds: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-c", '. "$1"; ACCEL="$2"; accel_timeout "$3"', "_",
         str(TOOLS / "accel.sh"), accel, seconds],
        capture_output=True, text=True, check=False,
    )


@pytest.mark.integration
@pytest.mark.parametrize("accel,expected", [
    ("tcg", str(180 * TCG_FACTOR)),
    ("kvm", "180"),
])
def test_accel_timeout_scales_only_under_tcg(accel, expected):
    r = _accel_timeout(accel, "180")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == expected


def _code_lines(path: Path) -> list[str]:
    return [line for line in path.read_text().splitlines()
            if not line.lstrip().startswith("#")]


def test_every_probing_script_scales_its_boot_cap():
    probing = [p for p in _scripts() if "detect_accel" in p.read_text()
               and p.name != "accel.sh"]
    assert probing, "expected the boot scripts to probe the accelerator"
    unscaled = [
        f"{p.name}: {line.strip()}"
        for p in probing
        for line in _code_lines(p)
        if CAP_USE.search(line) and "accel_timeout" not in line
    ]
    assert not unscaled, (
        "these boot caps read BOOT_TIMEOUT without accel_timeout, so a TCG "
        f"host gets a KVM-sized cap: {unscaled}"
    )
    # accel_timeout must be callable when the caller chose ACCEL itself.
    for p in probing:
        assert re.search(r'^\. "\$SCRIPT_DIR/accel\.sh"$', p.read_text(), re.M), (
            f"{p.name} sources accel.sh only when it probes, so an explicit "
            "ACCEL leaves accel_timeout undefined"
        )
