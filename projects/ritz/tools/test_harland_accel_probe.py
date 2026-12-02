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
from pathlib import Path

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
