"""`build.py build <pkg> --bin NAME` builds one [[bin]], not every one.

AGAST #5094. `producers._build` builds rllvm/razm/rld from a package, then
publishes the one binary it needs. Before this flag it ran the whole package:
when rllvm gained its `rllvm.harland` twin, every cold producer build
compiled a second freestanding rllvm it never used. The per-file budget for
`ritz0/tests/test_rllvm_takes_ritz0_ir.py` is where that showed up (~63
CPU-s against 36 for the same test before the twin), because that test is
the one that pays for a cold rllvm.

The rule: a producer build names its binary. The selector is the CLI's, so
the narrowing is tested here and not as a producer mock.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
BUILD_PY = PKG_DIR / "build.py"
sys.path.insert(0, str(PKG_DIR))

MANIFEST = """\
[package]
name = "pair"
version = "0.1.0"
sources = ["src"]

[[bin]]
name = "one"
entry = "one::main"

[[bin]]
name = "two"
entry = "two::main"
"""


@pytest.mark.unit
def test_unit_producer_build_names_its_binary():
    """The command producers.py runs asks for exactly the tool it publishes."""
    import producers

    cmd = producers.build_command("rllvm", Path("/somewhere/rllvm"), "ritz0")
    assert cmd[cmd.index("--bin") + 1] == "rllvm"
    assert cmd[cmd.index("--compiler") + 1] == "ritz0"
    assert cmd[2:4] == ["build", "/somewhere/rllvm"]


@pytest.fixture
def two_bins(tmp_path):
    pkg = tmp_path / "pair"
    (pkg / "src").mkdir(parents=True)
    (pkg / "src" / "one.ritz").write_text("fn main() -> i32\n    0\n")
    (pkg / "src" / "two.ritz").write_text("fn main() -> i32\n    0\n")
    (pkg / "ritz.toml").write_text(MANIFEST)
    return pkg


def _build(pkg: Path, *extra: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, RITZ_PATH=str(PKG_DIR))
    return subprocess.run(
        [sys.executable, str(BUILD_PY), "build", str(pkg), *extra],
        capture_output=True, text=True, cwd=PKG_DIR, env=env, check=False,
    )


@pytest.mark.integration
def test_e2e_bin_selector_builds_only_that_bin(two_bins):
    r = _build(two_bins, "--bin", "one")
    assert r.returncode == 0, r.stdout + r.stderr
    out = two_bins / "build" / "debug"
    assert (out / "one").is_file()
    assert not (out / "two").exists()
    assert "two" not in r.stdout


@pytest.mark.integration
def test_e2e_bin_selector_refuses_a_workspace(two_bins):
    r = _build(two_bins, "--all", "--bin", "one")
    assert r.returncode != 0
    assert "one package" in r.stdout + r.stderr
    assert not (two_bins / "build" / "debug" / "one").exists()


@pytest.mark.integration
def test_e2e_bin_selector_names_an_undeclared_bin(two_bins):
    r = _build(two_bins, "--bin", "three")
    assert r.returncode != 0
    assert "three" in r.stdout + r.stderr
    assert "two" not in r.stdout


@pytest.mark.integration
def test_e2e_target_os_builds_only_that_os_bins(two_bins):
    """`--target-os OS` keeps the [[bin]]s whose target_os is OS, as the
    native rz does (projects/rz/lib/manifest_plan.ritz keep_os): the Indium
    stager passes it to whichever rz builds the image."""
    manifest = two_bins / "ritz.toml"
    manifest.write_text(MANIFEST.replace('entry = "one::main"',
                                         'entry = "one::main"\ntarget_os = "linux"'))
    r = _build(two_bins, "--target-os", "linux")
    assert r.returncode == 0, r.stdout + r.stderr
    out = two_bins / "build" / "debug"
    assert (out / "one").is_file()
    assert not (out / "two").exists()
    r = _build(two_bins, "--target-os", "harland")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "two" not in r.stdout
