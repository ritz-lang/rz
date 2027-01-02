"""The comparison behind projects/harland/tools/test_package_bytes_boot.sh:
projects/indium/tools/package_bytes.py holds the packages Linux builds to the
ones Indium builds (projects/indium/docs/PACKAGES.md section 8).

    python3 -m pytest projects/indium/test/test_package_bytes.py -q
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects" / "indium" / "tools"))
import package_bytes  # noqa: E402
import rzpkg  # noqa: E402

pytestmark = pytest.mark.unit

UNIT = "a" * 64


def write(directory: Path, built_on: str, *, data: bytes = b"\x7fELF one", unit: str = UNIT,
          version: str = "0.1.0+gabc", name: str = "steven") -> None:
    path = f"/bin/{name}"
    index = (f'format = 1\nname = "{name}"\nversion = "{version}"\n'
             f'[build]\nbuilt_on = "{built_on}"\n'
             f'[[file]]\npath = "{path}"\nmode = "exec"\nunit = "{unit}"\n'
             f'sha256 = "{hashlib.sha256(data).hexdigest()}"\n')
    directory.mkdir(parents=True, exist_ok=True)
    package = rzpkg.Package(rzpkg.UNSIGNED_INDEX, index.encode(),
                            (rzpkg.File(path, "exec", data),))
    (directory / f"{name}-{version}.rzpkg").write_bytes(rzpkg.pack(package))


def differences(tmp_path: Path, **guest: object) -> list[str]:
    write(tmp_path / "linux", "linux")
    write(tmp_path / "home", "harland", **guest)
    return package_bytes.differences(["steven"], tmp_path / "linux", tmp_path / "home")


def test_the_same_bytes_differ_nowhere(tmp_path):
    assert differences(tmp_path) == []


@pytest.mark.parametrize("guest, said", [
    ({"data": b"\x7fELF two"}, "/bin/steven: byte 5 of 8"),
    ({"data": b"\x7fELF one more"}, "/bin/steven: 8 bytes on Linux, 13 on Indium"),
    ({"unit": "b" * 64}, "/bin/steven: unit"),
    ({"version": "0.1.0+gdef"}, "version"),
])
def test_a_difference_is_named(tmp_path, guest, said):
    found = differences(tmp_path, **guest)
    assert any(said in line for line in found), found
    assert all(line.startswith("steven: ") for line in found)


def test_two_builds_of_one_system_are_no_comparison(tmp_path):
    write(tmp_path / "linux", "linux")
    write(tmp_path / "home", "linux")
    found = package_bytes.differences(["steven"], tmp_path / "linux", tmp_path / "home")
    assert found == ["steven: built_on is 'linux', not 'harland'"]


def test_a_package_one_side_did_not_write_is_a_difference(tmp_path):
    write(tmp_path / "linux", "linux")
    (tmp_path / "home").mkdir()
    found = package_bytes.differences(["steven"], tmp_path / "linux", tmp_path / "home")
    assert found == ["steven: no package in home"]


def test_the_guest_packages_each_tree_from_an_empty_cache():
    """An object cached by the first tree's build would hide a path of the
    second tree in the bytes."""
    lines = package_bytes.guest_script({"rzsh": "projects/rzsh"}).splitlines()
    assert len(package_bytes.TREES) == 2
    for name, tree in package_bytes.TREES.items():
        at = next(i for i, l in enumerate(lines)
                  if l.startswith(f"/bin/rz package {tree}/projects/rzsh "))
        assert lines[at].endswith(f"-o {package_bytes.OUT}/{name}")
        before = [l for l in lines[:at] if l.startswith(("/bin/rz ", "rm -rf "))]
        assert before[-1] == f"rm -rf {package_bytes.CACHE}"


def test_the_publisher_signs_a_linux_build_of_what_this_test_holds():
    """One list: what the boot compares is what the publisher takes."""
    held = package_bytes.listed(REPO)
    assert {"rzsh", "coreutils", "grab", "steven"} <= set(held)
    assert all((REPO / where / "ritz.toml").is_file() for where in held.values())


def test_the_gate_boots_the_comparison_with_no_package_named():
    """A name on the step's command line would leave the list unchecked."""
    workflow = (REPO / ".github/workflows/main.yml").read_text()
    runs = [l.strip() for l in workflow.splitlines() if "test_package_bytes_boot.sh" in l]
    assert len(runs) == 1 and runs[0].endswith("test_package_bytes_boot.sh")
