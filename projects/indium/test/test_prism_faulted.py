#!/usr/bin/env python3
"""tools/prism_m1.py ends a wait on the screen when a fault kills a program,
and not for a command that only names one."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from prism_m1 import faulted

LXK = "lxk: apk[3] killed by signal 11 code 1 at 8000668000 ip 465afb sp 807ffc20 error 7"


@pytest.mark.unit
@pytest.mark.parametrize("row", [LXK, "Segmentation fault"])
def test_a_killed_program_shows(row):
    assert faulted(["", row, "alpine:~#"])


@pytest.mark.unit
def test_other_rows_do_not():
    assert not faulted(["", "alpine:~# echo Segmentation fault", "(1/1) Installing tree (2.3.2-r0)", "lxk: out of memory"])
