"""A boot that judges waits keeps the files written during it off the disk.

QEMU writes the serial file and its own stderr from a vCPU's thread, under
its global lock, so a write the disk holds up stops the whole guest: on a
host whose ext4 journal is busy, for hundreds of ms. The live-swap boot
judges echo waits of that size, so `projects/harland/tools/live_dir.sh`
gives it a directory in RAM for them.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[3] / "harland" / "tools"
SWAP_LIVE = TOOLS / "test_netd_swap_live_boot.sh"


def _live_dir(fallback: Path, ram: Path | None = None, stubs: Path | None = None) -> tuple[Path, str]:
    """live_dir's LIVE for `fallback`, and what it printed."""
    env = {"PATH": f"{stubs}:/usr/bin:/bin" if stubs else "/usr/bin:/bin"}
    if ram:
        env["LIVE_RAM"] = str(ram)
    r = subprocess.run(
        ["bash", "-uc", f'. "{TOOLS}/live_dir.sh"; live_dir "$1"; echo "LIVE=$LIVE"', "_", str(fallback)],
        env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    said, _, live = r.stdout.rpartition("LIVE=")
    return Path(live.strip()), said


def _fs(path: Path | str) -> str:
    return subprocess.run(["stat", "-f", "-c", "%T", str(path)],
                          capture_output=True, text=True).stdout.strip()


@pytest.mark.integration
def test_the_live_dir_is_in_ram_and_each_boots_own(tmp_path):
    if _fs("/dev/shm") != "tmpfs":
        pytest.skip("this host has no tmpfs at /dev/shm")
    made = [_live_dir(tmp_path) for _ in range(2)]
    try:
        assert [(_fs(live), said) for live, said in made] == [("tmpfs", "")] * 2
        assert made[0][0] != made[1][0]
    finally:
        for live, _ in made:
            live.rmdir()


@pytest.mark.integration
def test_without_a_ram_filesystem_it_is_the_fallback_and_says_so(tmp_path):
    # `stat` is a stub, since a test can't choose what its own temp dir is on:
    # a writable disk, then a tmpfs nothing can be made in.
    writable = tmp_path / "writable"
    writable.mkdir()
    for fs, ram in (("ext2/ext3", writable), ("tmpfs", tmp_path / "absent")):
        stub = tmp_path / "stat"
        stub.write_text(f"#!/bin/sh\necho {fs}\n")
        stub.chmod(0o755)
        live, said = _live_dir(tmp_path, ram, stubs=tmp_path)
        assert live == tmp_path, f"{fs} at {ram}"
        assert f"no tmpfs at {ram}" in said


@pytest.mark.unit
def test_the_swap_boot_writes_nothing_to_disk_while_the_guest_runs():
    code = "\n".join(line for line in SWAP_LIVE.read_text().splitlines()
                     if not line.lstrip().startswith("#"))
    assert re.search(r'^live_dir "\$WORK"$', code, re.M)
    assert re.search(r'^SERIAL="\$LIVE/serial\.log"$', code, re.M)
    assert '-serial "file:$SERIAL" >"$LIVE/qemu.log" 2>&1 &' in code
    # The host's ends log into the directory they are given.
    assert 'swap_live_host.py" "$LIVE" ' in code
    assert re.findall(r'\$WORK/[\w.]*\.log|\$WORK/stop', code) == []
    assert re.search(r'rm -rf "\$WORK" .*"\$LIVE"', code), "its cleanup must remove LIVE"
