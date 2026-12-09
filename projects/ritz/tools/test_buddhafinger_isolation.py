"""Buddhafinger builds and tests with ritz1 only (AGAST #4813,
epic #4782; the CI side is #4826, folded into #4825's builder-matrix job).

docs/BUDDHAFINGER_PROPOSAL.md, "Tests and build isolation": the editor is
kept out of the compiler regression suites and the generic multi-compiler
sweeps (`rz build --all` / `rz test --all` under ritz0, ritz1 and
ritz1) by a reasoned rz.toml [workspace.exclude] entry. Locally,
`make -C projects/buddhafinger test` passes ritz1 explicitly to
every build and test. In CI (AGAST #4826), rz.toml's exclusion reason opts
the package into main.yml's builder-matrix job (AGAST #4825): one container
run of the published builder image's ritz1, isolated from the
host toolchain, instead of a step running the Makefile target on the
runner. test_builder_matrix.py pins that opt-in and the matrix job itself;
this file pins the sweep exclusion, the local Makefile entry point, and that
the matrix entry really runs the suite.

These are static pins on purpose (AGAST #5098). The file used to run the
entry for real (`make ... suite`), but that is a package build, not a unit
test: on a cache miss it rebuilds the compiler and the package (~7 -> 137
CPU-s), which turned every ritz1 train's `[tools/ unit tests]` step
false-red against its CPU budget with 0 tests failed. The real run is the
builder-matrix job's, and tools/test_tools_no_package_builds.py holds the
next package build out of this suite. An exclusion whose stated gate ran
nothing would still hide the package from every gate, so the matrix pin
below checks its entry is a test run, not `build_only`.
"""

import importlib.machinery
import importlib.util
import re
import sys
from pathlib import Path

import pytest

WORKSPACE = Path(__file__).resolve().parents[3]
RZ_PATH = WORKSPACE / "rz0"
PKG_REL = "projects/buddhafinger"
PKG = WORKSPACE / PKG_REL
ENTRY = f"make -C {PKG_REL} test"
WORKFLOW = WORKSPACE / ".github" / "workflows" / "main.yml"

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import builder_matrix  # noqa: E402


@pytest.fixture(scope="module")
def rz():
    spec = importlib.util.spec_from_loader(
        "rz_4813", importlib.machinery.SourceFileLoader("rz_4813", str(RZ_PATH)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _recipe_commands():
    """The Makefile's recipe lines with its `VAR := value` / `VAR ?= value`
    variables expanded: what `make test` runs, without spawning make (a
    unit test may not start processes, AGAST #1805)."""
    text = (PKG / "Makefile").read_text()
    var = dict(re.findall(r"^([A-Z0-9_]+)\s*[:?]?=\s*(.*?)\s*$", text, re.MULTILINE))
    def expand(line):
        for _ in range(5):
            line = re.sub(r"\$\(([A-Z0-9_]+)\)", lambda m: var.get(m[1], m[0]), line)
        return line
    return [expand(ln.strip()) for ln in text.splitlines() if ln.startswith("\t")]


@pytest.mark.unit
class TestSweepExcludesBuddhafinger:
    def test_package_exists(self):
        assert (PKG / "ritz.toml").is_file()

    def test_not_swept_by_all(self, rz):
        # Neither by its id nor under it (a nested package would be swept too).
        assert not [p for p in rz.discover_projects()
                    if p == "buddhafinger" or p.startswith("buddhafinger/")]

    def test_exclusion_names_the_entry_and_the_epic(self, rz):
        reason = rz.workspace_exclusions().get(PKG_REL)
        assert reason, f"rz.toml [workspace.exclude] has no {PKG_REL!r} entry"
        assert ENTRY in reason
        assert "#4782" in reason

    def test_still_reachable_by_name(self, rz):
        # Excluded from the sweep, not from rz: the entry addresses it by name.
        assert rz.resolve_project("buddhafinger") == "buddhafinger"

    def test_ci_opts_into_the_builder_matrix_not_a_host_step(self, rz):
        # AGAST #4826: no step in main.yml runs the Makefile target on the
        # runner's own toolchain any more -- that was the isolation gap.
        assert not re.search(rf"^\s*run:\s*{re.escape(ENTRY)}\s*$",
                             WORKFLOW.read_text(), re.MULTILINE)
        # Instead it is in the builder-matrix job's package list (AGAST
        # #4825), which runs it inside the published builder image.
        assert "buddhafinger" in builder_matrix.list_packages(rz=rz)

    def test_the_builder_matrix_entry_runs_the_suite(self):
        # AGAST #5098: the real build+test is the builder-matrix job's, not
        # this suite's. The entry must not be `build_only`: that would build
        # the package and never run its tests, leaving its stated gate empty.
        entry = next(e for e in builder_matrix.matrix_entries(workspace=WORKSPACE)
                     if e["package"] == "buddhafinger")
        assert entry["path"] == PKG_REL
        assert entry["build_only"] is False

    def test_harland_boot_is_a_build_all_step_after_qemu(self):
        # AGAST #4920: the Harland acceptance boot (#4833) is its own step in
        # the job that installs QEMU, which GitHub and ci-local (the train
        # gate) both run; not part of the suite the bootstrap job's tools/
        # pytest runs on a runner without QEMU.
        import yaml
        steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["build-all"]["steps"]
        runs = [s.get("run", "") for s in steps]
        # The script the Makefile's harland-test runs, called directly so its
        # exit 3 (a missing tool) reaches ci-local as SETUP ERROR.
        script = "tools/test_harland_console.sh"
        assert any(script in c for c in _recipe_commands())
        boot = [i for i, r in enumerate(runs) if f"bash {PKG_REL}/{script}" in r]
        qemu = [i for i, s in enumerate(steps) if "QEMU" in s.get("name", "")
                and s.get("name", "").startswith("Install test tools")]
        # ...and after ritz1_bootstrap, the editor's compiler in the image
        # (AGAST #5039), which the job seeds from the toolchain job (#6103).
        ritz1 = [i for i, r in enumerate(runs)
                 if r.strip() == "bash projects/ritz/scripts/toolchain-handoff.sh seed"]
        assert len(boot) == 1 and qemu and ritz1, (boot, qemu, ritz1)
        assert boot[0] > max(qemu[0], ritz1[0])


@pytest.mark.unit
class TestEntryPassesTheCompilerExplicitly:
    def test_every_build_and_test_names_ritz1(self):
        cmds = [c for c in _recipe_commands()
                if re.search(r"(^|[\s/])(rz|build\.py)\s+(build|test)\b", c)]
        assert any(re.search(r"\brz\s+test\b", c) for c in cmds), cmds
        assert any(re.search(r"\brz\s+build\b", c) for c in cmds), cmds
        # Never the default (ritz0): every invocation passes the compiler.
        bad = [c for c in cmds if "--compiler ritz1" not in c]
        assert bad == []

    def test_entry_builds_the_compiler_first(self):
        assert any("ritz1-bootstrap" in c for c in _recipe_commands())

    def test_test_is_the_suite_then_the_harland_boot(self):
        # AGAST #4920: `suite` is the QEMU-free half the integration case
        # below runs; `test` (the smoke plan's entry:) still boots Harland.
        text = (PKG / "Makefile").read_text()
        rule = lambda t: re.search(rf"^{t}:(.*)\n((?:\t.*\n)*)", text, re.MULTILINE)
        suite, test = rule("suite"), rule("test")
        assert suite and test
        assert "rz) test buddhafinger" in suite[2] or "RZ) test buddhafinger" in suite[2]
        assert "suite" in test[1] and "harland-test" in test[2]


@pytest.mark.unit
def test_core_does_not_import_platform_adapters():
    # Proposal, "Ritz and platform boundaries": buffer, modes, commands and
    # screen layout stay independent of terminal and OS I/O.
    core = sorted((PKG / "src" / "core").glob("*.ritz"))
    assert {p.stem for p in core} >= {"buffer", "screen", "modes", "commands"}
    leaks = [(p.name, ln) for p in core for ln in p.read_text().splitlines()
             if re.match(r"\s*import\s+(platform\b|ritzlib\.(fd|sys|term|process|fs)\b)", ln)]
    assert leaks == []
