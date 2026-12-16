"""AGAST #5230: `rz fuzz` finds a misbehaving input, minimises it, and
`./rz test`'s replay fails on a stored finding.

End to end through fuzz_runner.py: a tiny package whose fuzz target reports
every non-empty input. A campaign must write a minimised one-byte file under
`fuzz/boom/crashes/`; replay must then exit non-zero, and a corpus holding
only inputs the target accepts must replay clean.
"""

import os
import re
import shutil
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


# Coverage-guided: a target with several reachable branches, all
# accepting, so every execution is a clean pass and only coverage admits it.
BRANCH_TARGET = """\
[[fuzz]]
fn fuzz_branchy(input: [u8]) -> i32
    if input.len == 0
        return 0
    if input.len == 1
        return 0
    if input.len > 8
        return 0
    0
"""

EDGE_LINE = re.compile(r"(\d+) edge\(s\)")


def _edges(stdout: str) -> int:
    match = EDGE_LINE.search(stdout)
    assert match, stdout
    return int(match.group(1))


@pytest.mark.integration
def test_campaign_keeps_inputs_that_reach_a_new_edge(package, capfd):
    pkg = package()
    package.add_target("branchy", BRANCH_TARGET)
    status = fuzz_runner.fuzz_project(pkg, "branchy", runs=200, seed=5)
    out = capfd.readouterr().out
    assert status == 0
    assert _edges(out) > 0, out
    kept = sorted((pkg / "fuzz" / "branchy" / "corpus").glob("*.bin"))
    assert kept, "an input that reaches a new edge joins the corpus"


@pytest.mark.integration
def test_campaign_keeps_the_same_inputs_for_the_same_seed(package, capfd):
    pkg = package()
    package.add_target("branchy", BRANCH_TARGET)
    corpus = pkg / "fuzz" / "branchy" / "corpus"

    fuzz_runner.fuzz_project(pkg, "branchy", runs=150, seed=11)
    first_out = capfd.readouterr().out
    first = sorted(p.name for p in corpus.glob("*.bin"))
    for p in corpus.glob("*.bin"):
        p.unlink()

    fuzz_runner.fuzz_project(pkg, "branchy", runs=150, seed=11)
    second_out = capfd.readouterr().out
    second = sorted(p.name for p in corpus.glob("*.bin"))

    assert first, "the campaign admitted at least one new-edge input"
    assert first == second, "the same seed replays the same admissions"
    assert _edges(first_out) == _edges(second_out)


@pytest.mark.integration
def test_campaign_prints_the_seed_it_replays_from(package, capfd):
    pkg = package()
    package.add_target("branchy", BRANCH_TARGET)
    fuzz_runner.fuzz_project(pkg, "branchy", runs=10, seed=99)
    out = capfd.readouterr().out
    assert "seed 99" in out, out


@pytest.mark.integration
def test_ritz1_campaign_counts_edges_and_keeps_them(package, capfd, ritz1_bin):
    """The self-hosted compiler builds the same coverage-guided fuzz binary."""
    pkg = package()
    package.add_target("branchy", BRANCH_TARGET)
    status = fuzz_runner.fuzz_project(pkg, "branchy", compiler="ritz1_bootstrap",
                                      runs=100, seed=3)
    out = capfd.readouterr().out
    assert status == 0
    assert _edges(out) > 0, out
    assert sorted((pkg / "fuzz" / "branchy" / "corpus").glob("*.bin"))


@pytest.mark.integration
def test_campaign_counts_no_edges_from_an_execution_killed_at_its_deadline(
        package, capfd):
    """A killed child stops wherever the signal found it, so the edges it
    reached are not a result the same seed reproduces."""
    pkg = package()
    package.add_target("boom", HANG_TARGET)
    fuzz_runner.fuzz_project(pkg, "boom", runs=3, seed=7, timeout_ms=20)
    out = capfd.readouterr().out
    assert _edges(out) == 0, out
    assert not list((pkg / "fuzz" / "boom" / "corpus").glob("*.bin"))


# The proof target's shape: a real parser, so coverage spans an instrumented
# dependency, not just the fuzz function.
JSON_TARGET = """\
import ritzlib.json { json_parse }
import ritzlib.span { Span }
import ritzlib.strview { StrView }

[[fuzz]]
fn fuzz_json_parse(input: [u8]) -> i32
    let text: StrView = input.as_strview()
    match json_parse(text)
        Ok(_) => pass
        Err(_) => pass
    0
"""


@pytest.mark.integration
def test_json_campaign_replays_the_same_admissions(package, capfd):
    """The printed seed rebuilds the same edges and the same corpus.

    This is the regression test for a campaign whose coverage leaked the
    driver's own instrumented execution: the counts matched by luck while
    the admitted inputs did not.
    """
    pkg = package()
    package.add_target("json", JSON_TARGET)
    corpus = pkg / "fuzz" / "json" / "corpus"
    corpus.mkdir(parents=True)
    (corpus / "object.json").write_bytes(b'{"a": [1, 2], "b": true}')
    (corpus / "array.json").write_bytes(b'[1, "x", null]')

    def replay():
        fuzz_runner.fuzz_project(pkg, "json", runs=2000, seed=424242)
        out = capfd.readouterr().out
        names = sorted(p.name for p in corpus.glob("*.bin"))
        for path in corpus.glob("*.bin"):
            path.unlink()
        return _edges(out), names

    first_edges, first_names = replay()
    second_edges, second_names = replay()
    assert first_names, "the campaign reached new edges and kept the inputs"
    assert first_edges == second_edges
    assert first_names == second_names


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["ritz0", "ritz1"])
def test_rz_fuzz_resolves_a_real_package_without_ritz_path(tmp_path, compiler):
    """`./rz fuzz` builds a goliath target from a bare environment (AGAST #6546).

    `rz fuzz` runs its runner in rz0's own process, not under the RITZ_PATH
    `rz test` gives build.py: every goliath target failed to find ritzlib.
    The package is copied so the campaign's corpus lands in `tmp_path`.
    """
    workspace = RITZ_DIR.parents[1]
    goliath = workspace / "projects" / "goliath"
    pkg = tmp_path / "goliath"
    shutil.copytree(goliath / "src", pkg / "src")
    (pkg / "fuzz").mkdir()
    shutil.copy(goliath / "fuzz" / "chunk.ritz", pkg / "fuzz")
    manifest = (goliath / "ritz.toml").read_text()
    (pkg / "ritz.toml").write_text(manifest.replace(
        '"../cryptosec"', f'"{workspace / "projects" / "cryptosec"}"'))

    env = {k: v for k, v in os.environ.items() if k != "RITZ_PATH"}
    result = subprocess.run(
        [str(workspace / "rz"), "fuzz", str(pkg), "chunk", "--runs", "1",
         "--seed", "1", "--compiler", compiler],
        cwd=workspace, env=env, capture_output=True, text=True, timeout=600)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 execution(s)" in result.stdout, result.stdout + result.stderr
