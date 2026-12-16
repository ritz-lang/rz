#!/usr/bin/env python3
"""Self-tests for the machine budget shared by task rooms and gates (AGAST #1811).

The gate's wall time doubled in a week because task rooms built and tested
unthrottled next to it on the same 12-core / 15 GB WSL VM. Decision (option b):
rooms run deprioritised (CPUWeight=20) under a memory cap, the gate runs at
CPUWeight=100 in its own slice. These tests hold the two scripts to that:

  * .claude/host-budget.sh writes the slices and a per-room drop-in, is
    idempotent, reloads systemd only when something changed, and can verify
    and remove what it wrote
  * the memory figures it installs fit 2 rooms + 1 gate in the VM with headroom
  * .claude/skills/rz-iterate/run-gate.sh starts the gate in ritz-gate.slice
    at CPUWeight=100, not in app.slice next to the rooms' parent
  * per host (AGAST #2998): ~/.config/rz/host.env (.claude/host-env.sh) sets
    the rooms slice's MemoryHigh/MemoryMax and run-gate.sh's slot count; with
    no file both scripts behave byte for byte as before.  The slot tests run
    real gates (a systemd-run fake that executes the unit) against temp dirs

Nothing here touches the real systemd: `systemctl` and `systemd-run` are fakes
on PATH that record their arguments, and units are written to a temp dir.

Run with:
    python3 -m pytest projects/ritz/tools/test_host_budget.py -q
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
from case_table import assert_rows

pytestmark = pytest.mark.integration  # every test starts a process

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
BUDGET = REPO / ".claude" / "host-budget.sh"
RUN_GATE = REPO / ".claude" / "skills" / "rz-iterate" / "run-gate.sh"

ROOM = "ritz-task-4242"
GIB = 1024**3

# The VM (`free -b`: 16717213696 bytes RAM). The budget must leave this much
# for everything that is not a ritz room or the gate: the other ~10 Adele
# agents, the rz coordinator, the page cache and the WSL kernel.
VM_RAM = 16717213696
HEADROOM = 4 * GIB


def _fake_bin(tmp_path: Path) -> Path:
    """systemctl / systemd-run fakes that append their argv to calls.log, and
    a ps that reports no process."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    for name in ("systemctl", "systemd-run"):
        script = bin_dir / name
        # `systemctl --user is-active` must say "not running" for run-gate.sh.
        # Only systemctl's own verb: systemd-run's argv carries the gate's
        # script, which itself calls `systemctl is-active`.
        is_active = (
            'case "$*" in *is-active*) exit 3;; esac\n' if name == "systemctl" else ""
        )
        script.write_text(
            f'#!/bin/sh\necho "{name} $*" >> "{log}"\n' + is_active + "exit 0\n"
        )
        script.chmod(0o755)
    # A healthy process table: run-gate.sh's D-state check
    # reads ps, and a process stuck on the gate host must not fail these.
    ps = bin_dir / "ps"
    ps.write_text("#!/bin/sh\nexit 0\n")
    ps.chmod(0o755)
    return bin_dir


def _env(tmp_path: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PATH"] = f"{_fake_bin(tmp_path)}:{env['PATH']}"
    env["RZ_SYSTEMD_USER_DIR"] = str(tmp_path / "units")
    # Runtime drop-ins (--room-memory): never the real
    # /run/user/$UID/systemd/user.control, where live rooms' overrides sit.
    env["RZ_SYSTEMD_CONTROL_DIR"] = str(tmp_path / "control")
    # Never read the real ~/.config/rz/host.env (a host may have one):
    # every test starts as a host with no config file.
    env["RZ_HOST_ENV"] = str(tmp_path / "host.env")
    env.pop("RZ_GATE_SLOTS", None)
    # Nor a gate's own -j knobs: these tests run inside gates
    # that set them, and the caller's RZ_GATE_JOBS overrides host.env.
    for k in ("RZ_GATE_JOBS", "RITZ1_JOBS", "PYTEST_J", "RATCHETS_J", "REGRESSION_JOBS"):
        env.pop(k, None)
    return env


def _budget(tmp_path: Path, env: dict[str, str], *args: str):
    return subprocess.run(
        ["bash", str(BUDGET), *args],
        env=env,
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )


def _calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


def _props(path: Path) -> dict[str, str]:
    """key=value pairs of a unit file (last wins, like systemd)."""
    out = {}
    for line in path.read_text().splitlines():
        m = re.match(r"^([A-Za-z]+)=(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def _bytes(value: str) -> int:
    m = re.fullmatch(r"(\d+)([KMG]?)", value)
    assert m, f"unexpected size {value!r}"
    return int(m.group(1)) * {"": 1, "K": 1024, "M": 1024**2, "G": GIB}[m.group(2)]


def _paths(tmp_path: Path, room: str = ROOM):
    units = tmp_path / "units"
    return (
        units / "ritz-rooms.slice",
        units / "ritz-gate.slice",
        units / f"adele-agent@{room}.service.d" / "50-ritz-host-budget.conf",
    )


# --------------------------------------------------------------------------
# host-budget.sh
# --------------------------------------------------------------------------


def test_install_writes_slices_and_room_dropin(tmp_path):
    env = _env(tmp_path)
    r = _budget(tmp_path, env, ROOM)
    assert r.returncode == 0, r.stderr
    rooms, gate, dropin = _paths(tmp_path)

    rp = _props(rooms)
    assert rp["CPUWeight"] == "20"
    assert "MemoryMax" in rp and "MemoryHigh" in rp

    assert _props(gate)["CPUWeight"] == "100"

    dp = _props(dropin)
    assert dp["Slice"] == "ritz-rooms.slice"
    assert "MemoryMax" in dp and "MemoryHigh" in dp
    # systemd's default OOMPolicy=stop would kill the whole room (agent and
    # all) when the kernel OOM-kills one runaway compiler inside the cap.
    assert dp["OOMPolicy"] == "continue"


def test_install_reloads_systemd(tmp_path):
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    assert "systemctl --user daemon-reload" in _calls(tmp_path)


def test_install_is_idempotent(tmp_path):
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    before = {p: p.read_text() for p in _paths(tmp_path)}
    (tmp_path / "calls.log").unlink()

    r = _budget(tmp_path, env, ROOM)
    assert r.returncode == 0, r.stderr
    assert {p: p.read_text() for p in _paths(tmp_path)} == before
    # Nothing changed, so nothing to reload.
    assert "systemctl --user daemon-reload" not in _calls(tmp_path)


def test_install_repairs_a_stale_dropin(tmp_path):
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    dropin = _paths(tmp_path)[2]
    good = dropin.read_text()
    dropin.write_text("[Service]\nCPUWeight=100\n")
    (tmp_path / "calls.log").unlink()

    assert _budget(tmp_path, env, ROOM).returncode == 0
    assert dropin.read_text() == good
    assert "systemctl --user daemon-reload" in _calls(tmp_path)


def test_verify(tmp_path):
    env = _env(tmp_path)
    assert _budget(tmp_path, env, "--verify", ROOM).returncode != 0
    assert _budget(tmp_path, env, ROOM).returncode == 0
    r = _budget(tmp_path, env, "--verify", ROOM)
    assert r.returncode == 0, r.stderr
    # --verify writes nothing and reloads nothing.
    assert _calls(tmp_path).count("systemctl --user daemon-reload") == 1


def test_verify_rejects_a_stale_dropin(tmp_path):
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    _paths(tmp_path)[2].write_text("[Service]\n")
    assert _budget(tmp_path, env, "--verify", ROOM).returncode != 0


def test_remove_drops_only_the_room(tmp_path):
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    assert _budget(tmp_path, env, "ritz-task-7").returncode == 0
    r = _budget(tmp_path, env, "--remove", ROOM)
    assert r.returncode == 0, r.stderr

    rooms, gate, dropin = _paths(tmp_path)
    assert not dropin.exists() and not dropin.parent.exists()
    assert rooms.exists() and gate.exists()
    assert _paths(tmp_path, "ritz-task-7")[2].exists()
    # Removing twice (reap retried) is fine.
    assert _budget(tmp_path, env, "--remove", ROOM).returncode == 0


UNSAFE_ROOM_NAMES = ["", "../etc", "a/b", "x@y", "-rf", "a b"]


def test_rejects_unsafe_room_names(tmp_path):
    def row(i, bad):
        root = tmp_path / f"row{i}"
        root.mkdir()
        _check_rejects_unsafe_room_names(root, bad)

    assert_rows(row, [(repr(r), (i, r)) for i, r in enumerate(UNSAFE_ROOM_NAMES)])


def _check_rejects_unsafe_room_names(root, bad):
    env = _env(root)
    r = _budget(root, env, bad)
    assert r.returncode != 0
    assert not (root / "units").exists() or not any(
        (root / "units").glob("adele-agent@*")
    )


def test_budget_fits_two_rooms_and_a_gate(tmp_path):
    """The installed caps, plus the gate's measured peak, leave headroom."""
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    rooms, _gate, dropin = _paths(tmp_path)
    rp, dp = _props(rooms), _props(dropin)

    room_high, room_max = _bytes(dp["MemoryHigh"]), _bytes(dp["MemoryMax"])
    slice_high, slice_max = _bytes(rp["MemoryHigh"]), _bytes(rp["MemoryMax"])
    assert room_high < room_max
    assert slice_high < slice_max
    # Two rooms at their soft limit fit under the slice's soft limit, so the
    # slice only throttles when both are also over their own.
    assert 2 * room_high <= slice_high
    # One room alone can use its full cap.
    assert room_max <= slice_max

    gate_peak = int(
        re.search(r"^GATE_PEAK_MB=(\d+)", BUDGET.read_text(), re.M).group(1)
    )
    assert gate_peak > 0
    assert slice_max + gate_peak * 1024**2 + HEADROOM <= VM_RAM


# --------------------------------------------------------------------------
# per-host config: ~/.config/rz/host.env
# --------------------------------------------------------------------------

# What host-budget.sh wrote without a host.env, byte for byte. omegalisk, toffee,
# starbux and chungus have no host.env and must keep getting exactly this.
GOLDEN_ROOMS_SLICE = """\
# Installed by .claude/host-budget.sh (AGAST #1811). Do not edit by hand.
[Unit]
Description=ritz task rooms: deprioritised, memory-capped

[Slice]
CPUWeight=20
MemoryHigh=7G
MemoryMax=8G
"""
GOLDEN_GATE_SLICE = """\
# Installed by .claude/host-budget.sh (AGAST #1811). Do not edit by hand.
[Unit]
Description=ritz verification gate (run-gate.sh): full CPU weight, no memory cap

[Slice]
CPUWeight=100
"""
GOLDEN_DROPIN = f"""\
# Installed by .claude/host-budget.sh (AGAST #1811). Do not edit by hand.
# Removed on reap with: .claude/host-budget.sh --remove {ROOM}
[Service]
Slice=ritz-rooms.slice
MemoryHigh=3500M
MemoryMax=5G
OOMPolicy=continue
"""

# huburght: 6 rooms on 47 GiB (rz-iterate SKILL.md "Hosts").
HUBURGHT_ENV = """\
# rz per-host budget (AGAST #2998)
RZ_ROOMS_MEMORY_HIGH=28G
RZ_ROOMS_MEMORY_MAX=32G

RZ_GATE_SLOTS=2
"""


def _host_env(tmp_path: Path, text: str) -> None:
    (tmp_path / "host.env").write_text(text)


def test_no_config_writes_todays_files_byte_for_byte(tmp_path):
    env = _env(tmp_path)
    assert not Path(env["RZ_HOST_ENV"]).exists()
    r = _budget(tmp_path, env, ROOM)
    assert r.returncode == 0, r.stderr
    rooms, gate, dropin = _paths(tmp_path)
    assert rooms.read_bytes() == GOLDEN_ROOMS_SLICE.encode()
    assert gate.read_bytes() == GOLDEN_GATE_SLICE.encode()
    assert dropin.read_bytes() == GOLDEN_DROPIN.encode()


def test_config_sets_the_rooms_slice_memory(tmp_path):
    env = _env(tmp_path)
    _host_env(tmp_path, HUBURGHT_ENV)
    r = _budget(tmp_path, env, ROOM)
    assert r.returncode == 0, r.stderr
    rooms, gate, dropin = _paths(tmp_path)
    assert rooms.read_text() == GOLDEN_ROOMS_SLICE.replace(
        "MemoryHigh=7G\nMemoryMax=8G", "MemoryHigh=28G\nMemoryMax=32G"
    )
    # Per-room caps and the gate slice are not per-host.
    assert gate.read_text() == GOLDEN_GATE_SLICE
    assert dropin.read_text() == GOLDEN_DROPIN


def test_config_with_one_key_keeps_the_other_default(tmp_path):
    env = _env(tmp_path)
    _host_env(tmp_path, "RZ_ROOMS_MEMORY_MAX=12G\n")
    assert _budget(tmp_path, env, ROOM).returncode == 0
    rp = _props(_paths(tmp_path)[0])
    assert (rp["MemoryHigh"], rp["MemoryMax"]) == ("7G", "12G")


def test_config_sets_per_room_memory(tmp_path):
    """RZ_ROOM_MEMORY_HIGH/MAX set the per-room drop-in (Aaron 2026-12-03:
    skronk runs 8 rooms at 8G soft / 10G hard each).  The rooms *slice* stays
    the machine's cap; the room's own drop-in takes the per-room numbers."""
    env = _env(tmp_path)
    _host_env(
        tmp_path,
        "RZ_ROOMS_MEMORY_HIGH=64G\nRZ_ROOMS_MEMORY_MAX=80G\n"
        "RZ_ROOM_MEMORY_HIGH=8G\nRZ_ROOM_MEMORY_MAX=10G\n",
    )
    r = _budget(tmp_path, env, ROOM)
    assert r.returncode == 0, r.stderr
    rooms, gate, dropin = _paths(tmp_path)
    rp = _props(rooms)
    assert (rp["MemoryHigh"], rp["MemoryMax"]) == ("64G", "80G")
    dp = _props(dropin)
    assert (dp["MemoryHigh"], dp["MemoryMax"]) == ("8G", "10G")
    assert gate.read_text() == GOLDEN_GATE_SLICE


def test_config_with_one_room_key_keeps_the_other_room_default(tmp_path):
    env = _env(tmp_path)
    _host_env(tmp_path, "RZ_ROOMS_MEMORY_MAX=20G\nRZ_ROOM_MEMORY_MAX=10G\n")
    assert _budget(tmp_path, env, ROOM).returncode == 0
    dp = _props(_paths(tmp_path)[2])
    assert (dp["MemoryHigh"], dp["MemoryMax"]) == ("3500M", "10G")


def test_room_default_above_a_smaller_slice_is_accepted(tmp_path):
    """A host may lower the slice cap below the 5G room default (test_borque
    hooks' 3G host, AGAST #2998): the slice binds, the room is clamped to it.
    Only an inconsistent per-room pair is an error."""
    env = _env(tmp_path)
    _host_env(tmp_path, "RZ_ROOMS_MEMORY_HIGH=2G\nRZ_ROOMS_MEMORY_MAX=3G\n")
    r = _budget(tmp_path, env, ROOM)
    assert r.returncode == 0, r.stderr
    rp = _props(_paths(tmp_path)[0])
    assert (rp["MemoryHigh"], rp["MemoryMax"]) == ("2G", "3G")
    dp = _props(_paths(tmp_path)[2])
    assert (dp["MemoryHigh"], dp["MemoryMax"]) == ("3500M", "5G")


def test_verify_reports_per_room_memory(tmp_path):
    env = _env(tmp_path)
    _host_env(
        tmp_path,
        "RZ_ROOMS_MEMORY_HIGH=64G\nRZ_ROOMS_MEMORY_MAX=80G\n"
        "RZ_ROOM_MEMORY_HIGH=8G\nRZ_ROOM_MEMORY_MAX=10G\n",
    )
    assert _budget(tmp_path, env, ROOM).returncode == 0
    r = _budget(tmp_path, env, "--verify", ROOM)
    assert r.returncode == 0, r.stderr
    assert "per room MemoryHigh=8G MemoryMax=10G" in r.stdout


def test_verify_reports_the_values_in_effect(tmp_path):
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    r = _budget(tmp_path, env, "--verify", ROOM)
    assert r.returncode == 0, r.stderr
    assert "MemoryHigh=7G MemoryMax=8G" in r.stdout
    assert "gate slots=1" in r.stdout
    assert "cpu factor=measured" in r.stdout  # no key, live calibration
    assert "gate jobs=defaults" in r.stdout  # no key, each knob's own
    assert "no host config" in r.stdout

    _host_env(tmp_path, HUBURGHT_ENV + "RZ_CPU_FACTOR=1.67\nRZ_GATE_JOBS=24\n")
    # The installed slice is now stale against the host's config.
    r = _budget(tmp_path, env, "--verify", ROOM)
    assert r.returncode != 0
    assert "ritz-rooms.slice" in r.stderr

    assert _budget(tmp_path, env, ROOM).returncode == 0
    r = _budget(tmp_path, env, "--verify", ROOM)
    assert r.returncode == 0, r.stderr
    assert "MemoryHigh=28G MemoryMax=32G" in r.stdout
    assert "gate slots=2" in r.stdout
    assert "cpu factor=1.67" in r.stdout
    assert "gate jobs=24" in r.stdout
    assert env["RZ_HOST_ENV"] in r.stdout


BAD_HOST_ENVS = [
    "RZ_ROOMS_MEMORY_MAX=lots\n",  # not a size
    "RZ_ROOMS_MEMORY_MAX=$(touch pwned)\n",  # parsed, never sourced
    "RZ_ROOM_MEMORY_MAX=lots\n",  # per-room key, not a size
    "RZ_ROOMS_MEMORY_HIGH=64G\nRZ_ROOMS_MEMORY_MAX=80G\n"
    "RZ_ROOM_MEMORY_HIGH=12G\nRZ_ROOM_MEMORY_MAX=10G\n",  # room high > max
    "RZ_ROOM_MEMORY_HIGH=9G\n",  # room high > its default max 5G
    "RZ_ROOMS_MEMORY_HIGH=40G\nRZ_ROOMS_MEMORY_MAX=32G\n",  # high > max
    "RZ_ROOMS_MEMORY_HIGH=9G\n",  # high > default max 8G
    "RZ_GATE_SLOTS=0\n",
    "RZ_TEST_BUDGET_SCALE=0\n",  # a scale must be > 0
    "RZ_TEST_BUDGET_SCALE=0.0\n",
    "RZ_TEST_BUDGET_SCALE=-1.5\n",
    "RZ_TEST_BUDGET_SCALE=1.5x\n",
    "RZ_TEST_BUDGET_SCALE=\n",
    "RZ_CPU_FACTOR=0\n",  # a factor must be > 0 (shared check)
    "RZ_CPU_FACTOR=fast\n",
    "RZ_GATE_JOBS=0\n",  # a whole number >= 1
    "RZ_GATE_JOBS=24x\n",
    "RZ_GATE_JOBS=\n",
]


def test_bad_config_is_refused_and_writes_nothing(tmp_path):
    def row(i, text):
        root = tmp_path / f"row{i}"
        root.mkdir()
        _check_bad_config_is_refused_and_writes_nothing(root, text)

    assert_rows(row, [(repr(r), (i, r)) for i, r in enumerate(BAD_HOST_ENVS)])


def _check_bad_config_is_refused_and_writes_nothing(root, text):
    env = _env(root)
    _host_env(root, text)
    r = _budget(root, env, ROOM)
    assert r.returncode != 0
    assert "host.env" in r.stderr
    assert not (root / "units").exists()
    assert not (root / "pwned").exists()
    assert _budget(root, env, "--verify", ROOM).returncode != 0


GOOD_TEST_BUDGET_SCALES = ["1.5", "2", "0.75", "10"]


def test_config_accepts_a_test_budget_scale(tmp_path):
    """AGAST #4138: RZ_TEST_BUDGET_SCALE is the gate's budget-check scale
    (run-gate.sh passes it on); the room budget ignores it."""
    def row(i, scale):
        root = tmp_path / f"row{i}"
        root.mkdir()
        _check_config_accepts_a_test_budget_scale(root, scale)

    assert_rows(row, [(r, (i, r)) for i, r in enumerate(GOOD_TEST_BUDGET_SCALES)])


def _check_config_accepts_a_test_budget_scale(root, scale):
    env = _env(root)
    _host_env(root, HUBURGHT_ENV + f"RZ_TEST_BUDGET_SCALE={scale}\n")
    r = _budget(root, env, ROOM)
    assert r.returncode == 0, r.stderr
    assert _props(_paths(root)[0])["MemoryMax"] == "32G"


def test_remove_works_despite_a_bad_config(tmp_path):
    """Reaping a room must not depend on the host's config parsing."""
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    _host_env(tmp_path, "RZ_GATE_SLOTS=many\n")
    r = _budget(tmp_path, env, "--remove", ROOM)
    assert r.returncode == 0, r.stderr
    assert not _paths(tmp_path)[2].exists()


# --------------------------------------------------------------------------
# per-room memory override: --room-memory
# --------------------------------------------------------------------------
#
# `systemctl --user set-property --runtime` writes 50-MemoryHigh.conf /
# 50-MemoryMax.conf, which sort BEFORE 50-ritz-host-budget.conf, so the next
# daemon-reload (every reap runs one) silently restored the 5G default.  The
# override is a 90- runtime drop-in that sorts after the budget file.

OVERRIDE = "90-rz-room-memory.conf"


def _override(tmp_path: Path, room: str = ROOM) -> Path:
    return tmp_path / "control" / f"adele-agent@{room}.service.d" / OVERRIDE


def _effective(tmp_path: Path, room: str = ROOM) -> dict[str, str]:
    """The unit's settings after a daemon-reload, merged the way systemd does.

    systemd reads every *.conf drop-in of every unit directory, ordered by FILE
    NAME across directories (a same-named file in a higher-priority directory
    replaces the lower one), and the last assignment wins.  user.control is
    the highest-priority directory.
    """
    by_name: dict[str, Path] = {}
    # Lowest priority first, so higher ones replace same-named files.
    for base in (tmp_path / "units", tmp_path / "control"):
        d = base / f"adele-agent@{room}.service.d"
        for f in d.glob("*.conf") if d.is_dir() else []:
            by_name[f.name] = f
    out: dict[str, str] = {}
    for name in sorted(by_name):
        out.update(_props(by_name[name]))
    return out


def test_runtime_set_property_is_what_used_to_lose(tmp_path):
    """The bug, as the merge model sees it: set-property's 50-Memory*.conf
    sorts before 50-ritz-host-budget.conf, so the budget's 5G wins."""
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    d = _override(tmp_path).parent
    d.mkdir(parents=True)
    (d / "50-MemoryMax.conf").write_text("[Service]\nMemoryMax=12G\n")
    assert _effective(tmp_path)["MemoryMax"] == "5G"


def test_room_memory_survives_daemon_reload_then_remove(tmp_path):
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    _host_env(tmp_path, HUBURGHT_ENV)  # slice MemoryMax 32G
    assert _budget(tmp_path, env, ROOM).returncode == 0
    (tmp_path / "calls.log").unlink()

    r = _budget(tmp_path, env, "--room-memory", ROOM, "10G", "12G")
    assert r.returncode == 0, r.stderr
    p = _override(tmp_path)
    assert _props(p) == {"MemoryHigh": "10G", "MemoryMax": "12G"}
    assert "systemctl --user daemon-reload" in _calls(tmp_path)
    eff = _effective(tmp_path)
    assert (eff["MemoryHigh"], eff["MemoryMax"]) == ("10G", "12G")
    # The budget's other settings still apply underneath.
    assert eff["Slice"] == "ritz-rooms.slice" and eff["OOMPolicy"] == "continue"

    # Re-running the install (and its daemon-reload) keeps the override.
    budget_before = _paths(tmp_path)[2].read_text()
    _paths(tmp_path)[2].write_text("[Service]\n")  # force a rewrite + reload
    (tmp_path / "calls.log").unlink()
    assert _budget(tmp_path, env, ROOM).returncode == 0
    assert "systemctl --user daemon-reload" in _calls(tmp_path)
    assert _paths(tmp_path)[2].read_text() == budget_before
    assert _effective(tmp_path)["MemoryMax"] == "12G"

    # Same values again: nothing to write, nothing to reload.
    (tmp_path / "calls.log").unlink()
    assert _budget(tmp_path, env, "--room-memory", ROOM, "10G", "12G").returncode == 0
    assert "systemctl --user daemon-reload" not in _calls(tmp_path)

    # Teardown removes it with the budget drop-in.
    r = _budget(tmp_path, env, "--remove", ROOM)
    assert r.returncode == 0, r.stderr
    assert not p.exists() and not p.parent.exists()
    assert not _paths(tmp_path)[2].exists()
    assert "systemctl --user daemon-reload" in _calls(tmp_path)


def test_remove_keeps_other_runtime_dropins(tmp_path):
    """--remove deletes its own file only, not e.g. a host's hand-made one."""
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    assert _budget(tmp_path, env, "--room-memory", ROOM, "4G", "6G").returncode == 0
    other = _override(tmp_path).parent / "90-rz-survey-memory.conf"
    other.write_text("[Service]\nMemoryMax=7G\n")
    assert _budget(tmp_path, env, "--remove", ROOM).returncode == 0
    assert not _override(tmp_path).exists()
    assert other.exists()


def test_clear_room_memory_keeps_the_budget(tmp_path):
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    assert _budget(tmp_path, env, "--room-memory", ROOM, "4G", "6G").returncode == 0
    (tmp_path / "calls.log").unlink()
    # A bad host.env must not stop anyone lowering a room back to default.
    _host_env(tmp_path, "RZ_GATE_SLOTS=many\n")
    r = _budget(tmp_path, env, "--clear-room-memory", ROOM)
    assert r.returncode == 0, r.stderr
    assert not _override(tmp_path).exists()
    assert not _override(tmp_path).parent.exists()
    assert _paths(tmp_path)[2].exists()
    assert "systemctl --user daemon-reload" in _calls(tmp_path)
    assert _effective(tmp_path)["MemoryMax"] == "5G"
    # Clearing twice is fine and reloads nothing.
    (tmp_path / "calls.log").unlink()
    assert _budget(tmp_path, env, "--clear-room-memory", ROOM).returncode == 0
    assert _calls(tmp_path) == []


BAD_ROOM_MEMORY_ARGS = [
    (["12G", "10G"], "MemoryHigh=12G is above MemoryMax=10G"),
    (["6G", "9G"], "above the ritz-rooms.slice MemoryMax=8G"),  # default slice
    (["lots", "6G"], "size"),
    (["4G", "$(touch pwned)"], "size"),
    (["0", "6G"], "size"),
    (["4G"], "usage"),
    (["4G", "6G", "7G"], "usage"),
]


def test_room_memory_refuses_bad_values_and_writes_nothing(tmp_path):
    def row(i, args, why):
        root = tmp_path / f"row{i}"
        root.mkdir()
        _check_room_memory_refuses_bad_values_and_writes_nothing(root, args, why)

    assert_rows(row, [(" ".join(r[0]), (i, *r)) for i, r in enumerate(BAD_ROOM_MEMORY_ARGS)])


def _check_room_memory_refuses_bad_values_and_writes_nothing(root, args, why):
    env = _env(root)
    assert _budget(root, env, ROOM).returncode == 0
    (root / "calls.log").unlink()
    r = _budget(root, env, "--room-memory", ROOM, *args)
    assert r.returncode != 0
    assert why in r.stderr
    assert not (root / "control").exists()
    assert not (root / "pwned").exists()
    assert _calls(root) == []


def test_room_memory_may_equal_the_slice_cap(tmp_path):
    env = _env(tmp_path)
    r = _budget(tmp_path, env, "--room-memory", ROOM, "8G", "8G")
    assert r.returncode == 0, r.stderr


def test_room_memory_rejects_unsafe_room_names(tmp_path):
    env = _env(tmp_path)
    r = _budget(tmp_path, env, "--room-memory", "../x", "4G", "6G")
    assert r.returncode != 0
    assert not (tmp_path / "control").exists()


def test_verify_reports_the_room_override(tmp_path):
    env = _env(tmp_path)
    assert _budget(tmp_path, env, ROOM).returncode == 0
    plain = _budget(tmp_path, env, "--verify", ROOM)
    assert plain.returncode == 0, plain.stderr
    assert "override" not in plain.stdout  # rooms without one: unchanged

    assert _budget(tmp_path, env, "--room-memory", ROOM, "6G", "7G").returncode == 0
    r = _budget(tmp_path, env, "--verify", ROOM)
    assert r.returncode == 0, r.stderr
    assert "room override MemoryHigh=6G MemoryMax=7G" in r.stdout
    assert str(_override(tmp_path)) in r.stdout

    # The slice shrank under it (host.env lowered, slice reinstalled): stale.
    _host_env(tmp_path, "RZ_ROOMS_MEMORY_HIGH=5G\nRZ_ROOMS_MEMORY_MAX=6G\n")
    assert _budget(tmp_path, env, ROOM).returncode == 0
    r = _budget(tmp_path, env, "--verify", ROOM)
    assert r.returncode != 0
    assert "--clear-room-memory" in r.stderr


@pytest.mark.integration
def test_room_memory_against_the_real_user_manager(tmp_path):
    """set -> daemon-reload -> the value holds -> clear, on real systemd.

    Uses a scratch instance, adele-agent@rz-budget-probe-<pid>, that is never
    started: `systemctl show` loads it with its drop-ins and nothing runs.  No
    live room's unit or drop-in is touched.  The budget drop-in is written to
    the runtime unit dir ($XDG_RUNTIME_DIR/systemd/user), not ~/.config.
    """
    import shutil

    if shutil.which("systemctl") is None:
        pytest.skip("no systemctl")
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    probe = subprocess.run(
        ["systemctl", "--user", "cat", "adele-agent@.service"],
        check=False,
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        pytest.skip("no user manager or no adele-agent@.service template here")

    room = f"rz-budget-probe-{os.getpid()}"
    unit = f"adele-agent@{room}.service"
    budget_dir = Path(run) / "systemd" / "user" / f"{unit}.d"
    env = dict(os.environ)
    env["RZ_HOST_ENV"] = str(tmp_path / "host.env")  # defaults: slice max 8G

    def show() -> dict[str, str]:
        out = subprocess.run(
            ["systemctl", "--user", "show", "-p", "MemoryHigh,MemoryMax", unit],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return dict(line.split("=", 1) for line in out.split())

    # Remove afterwards only the directories this test created.
    made = [d for d in (budget_dir.parent, budget_dir) if not d.exists()]
    try:
        budget_dir.mkdir(parents=True, exist_ok=True)
        (budget_dir / "50-ritz-host-budget.conf").write_text(
            "[Service]\nMemoryHigh=3500M\nMemoryMax=5G\n"
        )
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        if show()["MemoryMax"] != str(5 * GIB):
            pytest.skip("runtime unit dir not on this manager's search path")

        r = _budget(tmp_path, env, "--room-memory", room, "6G", "7G")
        assert r.returncode == 0, r.stderr
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        assert show() == {"MemoryHigh": str(6 * GIB), "MemoryMax": str(7 * GIB)}

        r = _budget(tmp_path, env, "--clear-room-memory", room)
        assert r.returncode == 0, r.stderr
        assert show()["MemoryMax"] == str(5 * GIB)
    finally:
        _budget(tmp_path, env, "--clear-room-memory", room)
        conf = budget_dir / "50-ritz-host-budget.conf"
        if conf.exists():
            conf.unlink()
        for d in reversed(made):
            if d.exists() and not any(d.iterdir()):
                d.rmdir()
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)


# --------------------------------------------------------------------------
# run-gate.sh
# --------------------------------------------------------------------------


def test_run_gate_starts_in_the_gate_slice(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    git = ["git", "-C", str(wt), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)

    env = _env(tmp_path)
    env["RZ_GATE_DIR"] = str(tmp_path / "gates")
    r = subprocess.run(
        ["bash", str(RUN_GATE), str(wt), "t1811"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr

    runs = [c for c in _calls(tmp_path) if c.startswith("systemd-run ")]
    assert len(runs) == 1, _calls(tmp_path)
    argv = runs[0].split()
    assert "--slice=ritz-gate.slice" in argv
    assert "--property=CPUWeight=100" in argv


def _git_worktree(tmp_path: Path) -> Path:
    wt = tmp_path / "wt"
    wt.mkdir()
    git = ["git", "-C", str(wt), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    return wt


# A systemd-run that really starts the unit's command (detached, in its own
# session), so the slot locks inside run-gate.sh are exercised for real.
_RUNNING_SYSTEMD_RUN = """\
#!/usr/bin/env python3
import os, subprocess, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write("systemd-run " + " ".join(args) + "\\n")
env, cwd, i = dict(os.environ), None, 0
while args[i].startswith("--"):
    a = args[i]
    if a.startswith("--setenv="):
        k, v = a[len("--setenv="):].split("=", 1)
        env[k] = v
    elif a.startswith("--working-directory="):
        cwd = a.split("=", 1)[1]
    i += 1
p = subprocess.Popen(args[i:], cwd=cwd, env=env, start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
with open(os.environ["FAKE_PIDS"], "a") as f:
    f.write(f"{p.pid}\\n")
"""


def _start_gates(tmp_path: Path, env: dict[str, str], n: int) -> list[Path]:
    """Start n gates whose command blocks until tmp_path/release exists."""
    wt = _git_worktree(tmp_path)
    fake = tmp_path / "bin" / "systemd-run"
    fake.write_text(_RUNNING_SYSTEMD_RUN)
    env["FAKE_LOG"] = str(tmp_path / "calls.log")
    env["FAKE_PIDS"] = str(tmp_path / "pids")
    env["RZ_GATE_DIR"] = str(tmp_path / "gates")
    release = tmp_path / "release"
    env["RZ_GATE_CMD"] = f'while [ ! -e "{release}" ]; do sleep 0.1; done'
    logs = []
    for k in range(n):
        r = subprocess.run(
            ["bash", str(RUN_GATE), str(wt), f"t2998-{k}"],
            env=env,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stderr
        logs.append(Path(r.stdout.strip()))
    return logs


def _running(logs: list[Path], want: int) -> int:
    """Gates holding a slot, once the count has settled (or reached want+1)."""
    import time

    # Generous for a loaded gate runner; a passing run returns in ~2 s.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        n = sum("SLOT=" in p.read_text() for p in logs)
        if n > want:
            return n
        if n == want:
            time.sleep(1.5)  # long enough for an extra gate to slip in
            return sum("SLOT=" in p.read_text() for p in logs)
        time.sleep(0.1)
    return sum("SLOT=" in p.read_text() for p in logs)


def _kill_gates(tmp_path: Path) -> None:
    import signal

    (tmp_path / "release").touch()
    pids = tmp_path / "pids"
    for pid in pids.read_text().split() if pids.exists() else []:
        try:
            os.killpg(int(pid), signal.SIGKILL)
        except ProcessLookupError:
            pass


@pytest.mark.parametrize(
    "host_env, env_slots, slots",
    [
        (None, None, 1),  # no config: one gate per host, as before
        (HUBURGHT_ENV, None, 2),  # host.env's RZ_GATE_SLOTS
        (HUBURGHT_ENV, "1", 1),  # an explicit RZ_GATE_SLOTS still wins
    ],
    ids=["default", "host-env", "env-wins"],
)
def test_run_gate_runs_the_configured_number_of_gates(
    tmp_path, host_env, env_slots, slots
):
    env = _env(tmp_path)
    if host_env is not None:
        _host_env(tmp_path, host_env)
    if env_slots is not None:
        env["RZ_GATE_SLOTS"] = env_slots
    try:
        logs = _start_gates(tmp_path, env, slots + 1)
        assert _running(logs, slots) == slots
        waiting = [p for p in logs if "SLOT=" not in p.read_text()]
        assert len(waiting) == 1 and "WAITING" in waiting[0].read_text()
    finally:
        _kill_gates(tmp_path)


@pytest.mark.parametrize(
    "text", ["RZ_GATE_SLOTS=0\n", "RZ_GATE_SLOTS=two\n", "RZ_GATE_JOBS=0\n"]
)
def test_run_gate_refuses_a_bad_config(tmp_path, text):
    wt = _git_worktree(tmp_path)
    env = _env(tmp_path)
    env["RZ_GATE_DIR"] = str(tmp_path / "gates")
    _host_env(tmp_path, text)
    r = subprocess.run(
        ["bash", str(RUN_GATE), str(wt), "t2998"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert r.returncode != 0
    assert "host.env" in r.stderr
    assert not any(c.startswith("systemd-run ") for c in _calls(tmp_path))


# the knobs RZ_GATE_JOBS drives, as run-gate.sh hands them to the unit.
JOB_KNOBS = ("RZ_GATE_JOBS", "RITZ1_JOBS", "PYTEST_J", "RATCHETS_J", "REGRESSION_JOBS")


def _gate_setenvs(tmp_path: Path, env: dict[str, str]) -> dict[str, str]:
    """Start one gate; return the unit's --setenv=K=V pairs."""
    wt = _git_worktree(tmp_path)
    env["RZ_GATE_DIR"] = str(tmp_path / "gates")
    r = subprocess.run(
        ["bash", str(RUN_GATE), str(wt), "t4971"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    runs = [c for c in _calls(tmp_path) if c.startswith("systemd-run ")]
    assert len(runs) == 1, _calls(tmp_path)
    pairs = [a.removeprefix("--setenv=") for a in runs[0].split() if a.startswith("--setenv=")]
    return dict(p.split("=", 1) for p in pairs)


def test_run_gate_without_gate_jobs_sets_no_jobs_knob(tmp_path):
    """Unset: none of the knobs is in the unit's environment, not even empty
    (the Makefile's `PYTEST_J ?= 8` would keep an empty value), so every -j
    is the tool's own default, as before."""
    setenv = _gate_setenvs(tmp_path, _env(tmp_path))
    assert not set(JOB_KNOBS) & set(setenv), setenv


def test_run_gate_tests_ignore_a_process_stuck_on_the_host(tmp_path):
    """A gate host with a process in D state for an hour (its `ps`, behind the
    fakes on PATH) still starts the fixture's gate: run-gate.sh's host-health
    check (AGAST #6088) reads the fixture's `ps`, never the host's."""
    env = _env(tmp_path)
    host_bin = tmp_path / "host-bin"
    host_bin.mkdir()
    sick_ps = host_bin / "ps"
    sick_ps.write_text("#!/bin/sh\necho '  4242 D     3600 /bin/sh -c stuck'\n")
    sick_ps.chmod(0o755)
    fakes, rest = env["PATH"].split(":", 1)
    env["PATH"] = f"{fakes}:{host_bin}:{rest}"
    _gate_setenvs(tmp_path, env)


def test_run_gate_exports_gate_jobs_into_the_gate(tmp_path):
    env = _env(tmp_path)
    _host_env(tmp_path, "RZ_GATE_JOBS=24\n")
    setenv = _gate_setenvs(tmp_path, env)
    assert {k: setenv.get(k) for k in JOB_KNOBS} == dict.fromkeys(JOB_KNOBS, "24")
