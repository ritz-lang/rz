"""lib/'s enums are what wx-syscalls makes of wine/syscalls.tsv."""

import subprocess
from pathlib import Path

import pytest

WX = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("module", ["nt_calls.ritz", "win32k_calls.ritz"])
def test_enum_module_is_current(tmp_path, module):
    subprocess.run([WX / "wx-syscalls", "ritz", WX / "wine/syscalls.tsv", tmp_path], check=True)
    assert (tmp_path / module).read_text() == (WX / "lib" / module).read_text(), (
        "stale: ./rz run projects/wx -- ritz projects/wx/wine/syscalls.tsv projects/wx/lib"
    )
