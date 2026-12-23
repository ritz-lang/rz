#!/usr/bin/env python3
"""The build timeline's stamp for make and the stager: projects/indium/tools/phase.py.

`rz build` stamps its lines `[+S.mmms] ` (projects/rz/src/clock.ritz);
phase.py gives indium's Makefile `===` phases and indium_build.py's the
same stamp against the same RZ_TIMING_ORIGIN, and sums the run. These tests
pin the format, the origin rules, the RZ_TIMING=0 switch and the summary,
and that every `===` line in the Makefile and the stager goes through it.

Run with:
    python3 -m pytest projects/ritz/tools/test_indium_phase.py -q
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
INDIUM = ROOT / "projects" / "indium"
PHASE = INDIUM / "tools" / "phase.py"

_spec = importlib.util.spec_from_file_location("phase", PHASE)
phase = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(phase)



def run(*args: str, **env: str) -> subprocess.CompletedProcess:
    full = {k: v for k, v in os.environ.items()
            if k not in ("RZ_TIMING", "RZ_TIMING_ORIGIN")}
    full.update(env)
    return subprocess.run([sys.executable, str(PHASE), *args], env=full,
                          capture_output=True, text=True, check=False)


@pytest.mark.unit
def test_seconds_have_three_decimals_and_truncate():
    assert phase.seconds(0) == "0.000"
    assert phase.seconds(7_000_000) == "0.007"
    assert phase.seconds(1_204_999_999) == "1.204"
    assert phase.seconds(75_000_000_000) == "75.000"


@pytest.mark.unit
def test_origin_is_an_earlier_reading_or_now():
    assert phase.origin({"RZ_TIMING_ORIGIN": "1200"}, 5000) == 1200
    assert phase.origin({"RZ_TIMING_ORIGIN": "9000"}, 5000) == 5000
    assert phase.origin({"RZ_TIMING_ORIGIN": "-3"}, 5000) == 5000
    assert phase.origin({"RZ_TIMING_ORIGIN": "soon"}, 5000) == 5000
    assert phase.origin({}, 5000) == 5000


@pytest.mark.unit
def test_stamp_off_only_for_zero():
    env = {"RZ_TIMING_ORIGIN": "0"}
    assert phase.stamp(env, 1_500_000_000) == "[+1.500s] "
    assert phase.stamp({**env, "RZ_TIMING": "1"}, 1_500_000_000) == "[+1.500s] "
    assert phase.stamp({**env, "RZ_TIMING": "0"}, 1_500_000_000) == ""


@pytest.mark.integration
def test_say_stamps_against_the_exported_origin():
    origin = time.monotonic_ns() - 2_000_000_000
    r = run("say", "=== Building x ===", RZ_TIMING_ORIGIN=str(origin))
    assert r.returncode == 0, r.stderr
    m = re.match(r"^\[\+(\d+)\.(\d{3})s\] === Building x ===\n$", r.stdout)
    assert m, r.stdout
    assert int(m.group(1)) >= 2


@pytest.mark.integration
def test_say_with_timing_off_is_the_plain_line():
    r = run("say", "=== Building x ===", RZ_TIMING="0")
    assert r.stdout == "=== Building x ===\n"


@pytest.mark.integration
def test_origin_command_passes_an_inherited_origin_through():
    assert run("origin", RZ_TIMING_ORIGIN="1200").stdout == "1200\n"
    assert int(run("origin").stdout) > 0


@pytest.mark.unit
def test_summary_counts_and_orders_the_slowest():
    times = ["rzsh 1.300\n", "indium 4.000\n"]
    log = [
        "[+0.000s] 📦 Building rzsh (debug)...\n",
        "[+1.300s] ⏱ rzsh: 1 target, 0 reused, 1 rebuilt in 1.102s\n",
        "[+1.300s] ⏱ slowest: rzsh 1.102s\n",
        "[+5.300s] ⏱ indium: 3 targets, 1 reused, 2 rebuilt in 3.900s\n",
        "[+5.300s] ⏱ slowest: cat 2.500s, ls 1.400s, sh 0.000s\n",
    ]
    assert phase.summary("initramfs", times, log) == [
        "⏱ initramfs: 2 packages, 4 targets, 1 reused, 3 rebuilt in 5.300s",
        "⏱ slowest targets: cat 2.500s, ls 1.400s, rzsh 1.102s, sh 0.000s",
        "⏱ slowest packages: indium 4.000s, rzsh 1.300s",
    ]


@pytest.mark.unit
def test_summary_keeps_ten_targets():
    log = ["⏱ slowest: " + ", ".join(f"t{i} {i}.000s" for i in range(12)) + "\n"]
    lines = phase.summary("p", [], log)
    assert lines[1] == "⏱ slowest targets: " + ", ".join(
        f"t{i} {i}.000s" for i in range(11, 1, -1))


@pytest.mark.unit
def test_every_makefile_phase_line_is_stamped():
    text = (INDIUM / "Makefile").read_text()
    assert not re.search(r'^\t@echo "===', text, re.M)
    assert len(re.findall(r'^\t@\$\(PHASE\) "===', text, re.M)) >= 8
    assert "export RZ_TIMING_ORIGIN" in text


@pytest.mark.unit
def test_every_stager_phase_line_is_stamped():
    text = (INDIUM / "tools" / "indium_build.py").read_text()
    assert not re.search(r'print\(f?"===', text)
    assert re.search(r'phase\.stamp\(.*\)\}"\n\s*f"=== Building \{pkg\.name\}', text)
    assert 'self.env["RZ_TIMING_ORIGIN"]' in text

