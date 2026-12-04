"""`rz build` honors a [[lib]]'s `only_for`, as `rz pack` already does.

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


@pytest.mark.unit
def test_a_module_given_to_another_os_is_not_in_the_hosted_archive(buildpy, tmp_path):
    lib, host, _other = two_modules(buildpy, tmp_path, {"harland": ["src/other.ritz"]})
    kept = buildpy.modules_for_target(lib, tmp_path, buildpy.HOSTED)
    assert kept == [host], "the Harland module is left out"


@pytest.mark.unit
def test_the_named_os_keeps_its_module(buildpy, tmp_path):
    lib, host, other = two_modules(buildpy, tmp_path, {"harland": ["src/other.ritz"]})
    kept = buildpy.modules_for_target(lib, tmp_path, buildpy.Target(target_os="harland"))
    assert kept == [host, other], "a Harland build compiles both"


@pytest.mark.unit
def test_a_linux_only_module_is_left_out_of_a_harland_build(buildpy, tmp_path):
    lib, host, other = two_modules(buildpy, tmp_path, {"linux": ["src/other.ritz"]})
    kept = buildpy.modules_for_target(lib, tmp_path, buildpy.Target(target_os="harland"))
    assert kept == [host], "the Linux module is left out"
