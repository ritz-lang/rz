"""`rz build` honors a [[lib]]'s `only_for`, as `rz lib pack` already does.

`only_for` names the modules that a target OS alone compiles. The library
build used to compile every module under the lib's sources whatever the
target, so a package could not keep a Harland-only module: `rz build --all`
hosted the archive and failed on the syscalls in it. A hosted build now
leaves out what `only_for` gives to another OS; a build for that OS keeps
it.
"""

import importlib.util
import sys
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
if str(PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PKG_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from case_table import assert_rows  # noqa: E402


@pytest.fixture
def buildpy():
    spec = importlib.util.spec_from_file_location(
        "ritz_buildpy_only_for", PKG_DIR / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def two_modules(buildpy, tmp_path, only_for):
    """A lib of one host module and one `other.ritz`, with `only_for`."""
    src = tmp_path / "src"
    src.mkdir()
    host = src / "host.ritz"
    host.write_text("")
    other = src / "other.ritz"
    other.write_text("")
    return buildpy.LibraryConfig("libx", [host, other], only_for), host, other


# (name, only_for's OS, target OS, kept modules): None is the hosted target.
ONLY_FOR = [
    ("a module given to another OS is not in the hosted archive",
     "harland", None, ["host"]),
    ("the named OS keeps its module", "harland", "harland", ["host", "other"]),
    ("a Linux-only module is left out of a Harland build",
     "linux", "harland", ["host"]),
]


@pytest.mark.unit
def test_only_for_decides_each_targets_modules(buildpy, tmp_path):
    def check(d, os_name, target_os, want):
        d.mkdir()
        lib, host, other = two_modules(buildpy, d, {os_name: ["src/other.ritz"]})
        target = buildpy.HOSTED if target_os is None else buildpy.Target(target_os=target_os)
        kept = buildpy.modules_for_target(lib, d, target)
        assert kept == [{"host": host, "other": other}[m] for m in want], kept

    assert_rows(check, [(name, (tmp_path / str(i), os_name, target_os, want))
                        for i, (name, os_name, target_os, want) in enumerate(ONLY_FOR)])
