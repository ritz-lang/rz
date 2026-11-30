"""AGAST #5230: `rz fuzz` finds a misbehaving input, minimises it, and
`./rz test`'s replay fails on a stored finding.

End to end through fuzz_runner.py: a tiny package whose fuzz target reports
every non-empty input. A campaign must write a minimised one-byte file under
`fuzz/boom/crashes/`; replay must then exit non-zero, and a corpus holding
only inputs the target accepts must replay clean.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).parents[1].resolve()
RITZ_DIR = RITZ0_DIR.parent
sys.path.insert(0, str(RITZ0_DIR))

import fuzz_runner  # noqa: E402

TARGET = """\
import ritzlib.span { Span }

[[fuzz]]
fn fuzz_nonempty(input: [u8]) -> i32
    if input.len > 0
        return 1
    0
"""

# A target that loads through a null pointer: a signal, not a return.
CRASH_TARGET = """\
[[fuzz]]
fn fuzz_crash(input: [u8]) -> i32
    asm x86_64:
        movl 0, %eax
    0
"""

# A target that never returns: the driver's deadline is the only way out.
HANG_TARGET = """\
[[fuzz]]
fn fuzz_hang(input: [u8]) -> i32
    var x: i64 = 0
    while x >= 0
        x = x +% (input.len as i64 + 1)
    0
"""


@pytest.fixture
def package(tmp_path, monkeypatch):
    """A package with one fuzz target and the given corpus files."""
    monkeypatch.setenv("RITZ_PATH", str(RITZ_DIR))
    (tmp_path / "ritz.toml").write_text(textwrap.dedent(f"""\
        [package]
        name = "fuzzcase"
        version = "0.1.0"
        sources = ["src"]

        [dependencies]
        ritzlib = {{ path = "{RITZ_DIR / 'ritzlib'}", sources = ["."] }}
        """))
    (tmp_path / "src").mkdir()
    fuzz = tmp_path / "fuzz"
    fuzz.mkdir()
    (fuzz / "boom.ritz").write_text(textwrap.dedent(TARGET))

    def write_corpus(*files):
        corpus = fuzz / "boom" / "corpus"
        corpus.mkdir(parents=True, exist_ok=True)
        for name, data in files:
            (corpus / name).write_bytes(data)
        return tmp_path

    def add_target(name, source):
        (fuzz / f"{name}.ritz").write_text(textwrap.dedent(source))
        return tmp_path

    write_corpus.add_target = add_target
    return write_corpus


@pytest.mark.integration
def test_campaign_writes_a_minimised_finding(package):
    pkg = package(("seed.bin", b"AB"))
    status = fuzz_runner.fuzz_project(pkg, "boom", runs=40, seed=7)
    assert status == 0, "a campaign exits 0; findings are the work, not a failure"
    crashes = sorted((pkg / "fuzz" / "boom" / "crashes").glob("*.bin"))
    assert crashes, "every finding is written to crashes/"
    sizes = [p.stat().st_size for p in crashes]
    assert min(sizes) == 1, f"the minimiser reduces each finding ({sizes})"


@pytest.mark.integration
def test_replay_fails_on_a_stored_finding(package):
    pkg = package()
    crashes = pkg / "fuzz" / "boom" / "crashes"
    crashes.mkdir(parents=True)
    (crashes / "boom.bin").write_bytes(b"X")
    result = fuzz_runner.replay_package(pkg)
    assert result.findings == 1
    assert result.failures, "the failure names the target"
    assert "boom" in result.failures[0]


@pytest.mark.integration
def test_replay_passes_on_inputs_the_target_accepts(package):
    pkg = package(("empty.bin", b""))
    result = fuzz_runner.replay_package(pkg)
    assert result.targets == 1
    assert result.ran == 1
    assert result.findings == 0
    assert result.failures == []


@pytest.mark.integration
def test_build_reports_a_target_that_does_not_take_bytes(tmp_path, monkeypatch):
    monkeypatch.setenv("RITZ_PATH", str(RITZ_DIR))
    (tmp_path / "ritz.toml").write_text(textwrap.dedent(f"""\
        [package]
        name = "fuzzcase"
        version = "0.1.0"
        sources = ["src"]
        """))
    (tmp_path / "src").mkdir()
    (tmp_path / "fuzz").mkdir()
    (tmp_path / "fuzz" / "bad.ritz").write_text("""\
[[fuzz]]
fn fuzz_oops() -> i32
    0
""")
    # No target builds: the compile failure is reported and the project fails.
    assert fuzz_runner.fuzz_project(tmp_path, "bad", runs=1) == 1


def test_target_inventory_and_directories(package):
    pkg = package()
    targets = fuzz_runner.discover_targets(pkg)
    assert [fuzz_runner.target_name(t) for t in targets] == ["boom"]
    assert fuzz_runner.target_dir(pkg, "boom") == pkg / "fuzz" / "boom"


@pytest.mark.integration
def test_replay_reports_a_crash_as_a_finding(package):
    pkg = package()
    package.add_target("boom", CRASH_TARGET)
    crashes = pkg / "fuzz" / "boom" / "crashes"
    crashes.mkdir(parents=True)
    (crashes / "crash.bin").write_bytes(b"x")
    result = fuzz_runner.replay_package(pkg)
    assert result.findings == 1
    assert any("crashed" in f for f in result.failures), result.failures


@pytest.mark.integration
def test_replay_reports_a_hang_as_a_timeout(package):
    pkg = package()
    package.add_target("boom", HANG_TARGET)
    crashes = pkg / "fuzz" / "boom" / "crashes"
    crashes.mkdir(parents=True)
    (crashes / "hang.bin").write_bytes(b"x")
    result = fuzz_runner.replay_package(pkg)
    assert result.findings == 1
    assert any("timed out" in f for f in result.failures), result.failures
