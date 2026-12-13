#!/usr/bin/env python3
"""The zoneinfo Harland ships, and that every image carries it.

Harland has no /usr/share/zoneinfo, so ritzlib.tz could not load a zone
there.  projects/harland/zoneinfo/ holds the pinned IANA subset the image
installs at /usr/share/zoneinfo and /etc/localtime (docs/ZONEINFO.md), and
tools/mkinitramfs.py packs it into every image it builds.

These tests pin both halves from the outside: the files are real TZif data
whose offsets the standard library's reader agrees with, they are the same
release as the ritzlib tz fixtures, and the archive mkinitramfs writes has
them at the paths the loader reads.

Run with:
    python3 -m pytest projects/ritz/tools/test_harland_zoneinfo.py -q
"""

from __future__ import annotations

import tarfile
import zoneinfo
from pathlib import Path

import pytest
from case_table import assert_rows

REPO = Path(__file__).resolve().parents[3]
ZONES = REPO / "projects" / "harland" / "zoneinfo"
FIXTURES = REPO / "projects" / "ritz" / "ritzlib" / "tests" / "fixtures" / "tzif"
MKINITRAMFS = REPO / "projects" / "harland" / "tools" / "mkinitramfs.py"

# 2024-07-03T09:46:40Z and 2024-01-15T12:00:00Z.
SUMMER = 1720000000
WINTER = 1705320000

# (zone, instant, offset seconds, abbreviation, is DST), recorded from the
# IANA database (Python's zoneinfo reads the same files).
EXPECTED = [
    ("UTC", SUMMER, 0, "UTC", False),
    ("UTC", WINTER, 0, "UTC", False),
    ("America/New_York", SUMMER, -14400, "EDT", True),
    ("America/New_York", WINTER, -18000, "EST", False),
    ("Europe/London", SUMMER, 3600, "BST", True),
    ("Europe/London", WINTER, 0, "GMT", False),
    ("Asia/Kathmandu", SUMMER, 20700, "+0545", False),
    ("Asia/Kathmandu", WINTER, 20700, "+0545", False),
    ("Australia/Lord_Howe", SUMMER, 37800, "+1030", False),
    ("Australia/Lord_Howe", WINTER, 39600, "+11", True),
]

CATALOG = ["UTC", "America/New_York", "Europe/London", "Asia/Kathmandu",
           "Australia/Lord_Howe"]


def _check_offset(zone, at, want_offset, want_abbr, want_dst):
    path = ZONES / zone
    with path.open("rb") as f:
        assert f.read(4) == b"TZif", f"{zone} is not a TZif file"
        f.seek(0)
        info = zoneinfo.ZoneInfo.from_file(f, key=zone)
    import datetime
    local = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).astimezone(info)
    assert int(local.utcoffset().total_seconds()) == want_offset, zone
    assert local.tzname() == want_abbr, zone
    assert bool(local.dst()) is want_dst, zone


@pytest.mark.unit
def test_shipped_zone_has_the_recorded_offset():
    assert_rows(_check_offset, [(f"{row[0]}@{row[1]}", row) for row in EXPECTED])


@pytest.mark.unit
def test_shipped_zones_are_the_fixture_release():
    """The image's data and the ritzlib tz tests read one tzdata release:
    regenerate both trees or neither. (The fixtures have no UTC file; the
    image's UTC is Etc/UTC, which the offset test checks.)"""
    shared = [z for z in CATALOG if z != "UTC"]
    for zone in shared:
        shipped = (ZONES / zone).read_bytes()
        fixture = (FIXTURES / zone).read_bytes()
        assert shipped == fixture, f"{zone}: image data and test fixture differ"


@pytest.mark.integration
def test_mkinitramfs_packs_zoneinfo_and_localtime(tmp_path):
    import subprocess
    import sys

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "init.elf").write_bytes(b"INIT")
    out = tmp_path / "initramfs.tar"
    r = subprocess.run(
        [sys.executable, str(MKINITRAMFS), "--bin-dir", str(bin_dir),
         "--output", str(out)],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    with tarfile.open(out) as tar:
        for zone in CATALOG:
            data = tar.extractfile(f"./usr/share/zoneinfo/{zone}")
            assert data is not None, f"/usr/share/zoneinfo/{zone} missing"
            assert data.read(4) == b"TZif", zone
        localtime = tar.extractfile("./etc/localtime")
        assert localtime is not None, "/etc/localtime missing"
        assert localtime.read() == (ZONES / "UTC").read_bytes()


@pytest.mark.integration
def test_mkinitramfs_refuses_an_unknown_localtime(tmp_path):
    import subprocess
    import sys

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "init.elf").write_bytes(b"INIT")
    r = subprocess.run(
        [sys.executable, str(MKINITRAMFS), "--bin-dir", str(bin_dir),
         "--output", str(tmp_path / "i.tar"), "--localtime", "No/Such_Zone"],
        capture_output=True, text=True, timeout=60)
    assert r.returncode != 0
    assert "No/Such_Zone" in r.stderr
