"""harland's guest_fit.sh: a guest its cgroup has no room for does not boot.

Past memory.high the host kernel stalls QEMU's vCPU threads on every page the
guest touches first, so a guest that fills its RAM runs out of time in
whatever test does that: it reads as a kernel failure.  Past memory.max QEMU
is killed.  The boot stops before QEMU starts, as a SETUP ERROR.

CGROUP_ROOT and CGROUP_SELF stand in for /sys/fs/cgroup and /proc/self/cgroup.
"""

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

TOOLS = Path(__file__).resolve().parents[2] / "harland" / "tools"
GIB = 1 << 30
EXIT_SETUP = 3

_spec = importlib.util.spec_from_file_location(
    "_tier1_sock_path", Path(__file__).with_name("test_tier1_boot_sock_path.py"))
_sock_path = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_sock_path)


def _cgroup(root, slice_limits, unit_limits):
    """A unit in a slice, each with its (memory.high, memory.max)."""
    unit = root / "fs" / "a.slice" / "room.service"
    unit.mkdir(parents=True)
    for at, limits in ((unit.parent, slice_limits), (unit, unit_limits)):
        for name, limit in zip(("memory.high", "memory.max"), limits):
            (at / name).write_text(f"{limit}\n")
    own = root / "self"
    own.write_text("0::/a.slice/room.service\n")
    return {"CGROUP_ROOT": str(root / "fs"), "CGROUP_SELF": str(own)}


def _fit(size, env):
    return subprocess.run(["bash", "-c", f'. "{TOOLS}/guest_fit.sh"; guest_fit {size}'],
                          capture_output=True, text=True, timeout=30, env=dict(os.environ, **env))


NONE = ("max", "max")


# (what it shows, guest size, the slice's limits, the unit's, whether it fits)
CASES = [
    ("memory.high", "8G", NONE, (8 * GIB, 10 * GIB), False),
    ("a guest under both", "6G", NONE, (8 * GIB, 10 * GIB), True),
    ("memory.max", "8G", NONE, ("max", 8 * GIB), False),
    ("a limit on the slice", "8G", (8 * GIB, "max"), NONE, False),
    ("a size in MiB", "8192", NONE, (8 * GIB, "max"), False),
    ("no limit", "8G", NONE, NONE, True),
]


def test_guest_fits_under_every_limit_above_it(tmp_path):
    wrong = []
    for i, (what, size, slice_limits, unit_limits, fits) in enumerate(CASES):
        r = _fit(size, _cgroup(tmp_path / str(i), slice_limits, unit_limits))
        if (r.returncode == 0) != fits or ("is 8192 MiB" in r.stdout) == fits:
            wrong.append((what, r.stdout + r.stderr))
    own = tmp_path / "self"
    own.write_text("4:memory:/a\n")
    r = _fit("8G", {"CGROUP_ROOT": str(tmp_path), "CGROUP_SELF": str(own)})
    if r.returncode != 0:
        wrong.append(("no cgroup v2", r.stdout + r.stderr))
    assert not wrong, wrong


def test_tier1_boot_that_does_not_fit_is_a_setup_error(tmp_path):
    script = _sock_path._tree(tmp_path / "repo")
    bins = tmp_path / "bin"
    bins.mkdir()
    for name in ("qemu-system-x86_64", "qemu-img"):
        (bins / name).write_text(f'#!/bin/sh\necho started >> "{tmp_path}/started"\n')
        (bins / name).chmod(0o755)
    ovmf = tmp_path / "OVMF_CODE.fd"
    ovmf.touch()
    env = dict(os.environ, PATH=f"{bins}:{os.environ['PATH']}", SKIP_BUILD="1", ACCEL="tcg",
               OVMF_CODE=str(ovmf), QEMU_MEM="8G", **_cgroup(tmp_path, NONE, (8 * GIB, "max")))
    r = subprocess.run(["bash", str(script), "native"], capture_output=True, text=True,
                       timeout=90, env=env)
    out = r.stdout + r.stderr
    assert r.returncode == EXIT_SETUP, out
    assert "SETUP ERROR: a guest of 8G does not fit" in r.stderr, out
    assert not (tmp_path / "started").exists(), out
