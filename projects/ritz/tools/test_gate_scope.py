"""tools/gate_scope.py: which packages a train gate's sweep tests (AGAST #7359).

The rule is one table, `gate_scope.reach_of`: a changed path gates every
package (the compiler, ritzlib, the build tool, the gate's own machinery,
an unknown path), the packages that hold it, or nothing (docs).  The
packages a diff reaches, plus every package that reads one of them, are
the sweep.  A miss here is a package break that lands, so each row below
is a decision the gate makes.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ci_local
import gate_scope
import ritz0_scope
from case_table import assert_rows

pytestmark = pytest.mark.unit

MEMBERS = ["prism", "harland", "harland/netstack", "squeeze", "rz", "razm", "ritz",
           "larb/tools/ritz-stats", "../bench/regressions/d/s2"]

EVERY = None


# What plan() measures for the paths whose reach is their content.
FACTS = {
    "known-failures/7359.toml": frozenset({"prism"}),
    "known-failures/7000.toml": frozenset(),
    "projects/ritz/tools/sock_dir.sh": frozenset({"harland"}),
    "projects/ritz/tools/ci_local.py": frozenset(),
}


def test_what_each_path_gates():
    def check(path, want):
        got = gate_scope.reach_of(path, MEMBERS, FACTS)
        assert got.packages == (None if want is EVERY else frozenset(want)), got.why
        assert got.why, "every verdict says why"

    assert_rows(check, [
        ("ritz1 source", ("projects/ritz/ritz1/src/emitter.ritz", EVERY)),
        ("ritz0 source", ("projects/ritz/ritz0/parser.py", EVERY)),
        ("ritzlib", ("projects/ritz/ritzlib/io.ritz", EVERY)),
        ("build system", ("projects/ritz/build_pipeline.py", EVERY)),
        ("a corpus file", ("projects/ritz/test/test_x.ritz", EVERY)),
        ("the harness, in the closure",
         ("projects/ritz/tools/run_regression_matrix.py", EVERY)),
        ("a gate tool no package names", ("projects/ritz/tools/ci_local.py", set())),
        ("a gate tool a package names", ("projects/ritz/tools/sock_dir.sh", {"harland"})),
        ("a gate tool not measured", ("projects/ritz/tools/new.py", EVERY)),
        ("the compiler's docs", ("projects/ritz/docs/STANDARD.md", set())),
        ("a compiler note", ("projects/ritz/RERITZ.md", set())),
        ("the workflow", (".github/workflows/main.yml", EVERY)),
        ("a ritz0 test", ("projects/ritz/ritz0/tests/test_x.py", set())),
        ("an example", ("projects/ritz/examples/01_hello/src/main.ritz", set())),
        ("razm's corpus", ("projects/razm/tests/corpus/kernel/a.s", {"razm"})),
        ("razm itself", ("projects/razm/src/insn.ritz", EVERY)),
        ("the gate's notes", (".claude/skills/rz-iterate/run-gate.sh", set())),
        ("known failures excusing a package", ("known-failures/7359.toml", {"prism"})),
        ("known failures excusing no package", ("known-failures/7000.toml", set())),
        ("known failures not measured", ("known-failures/1.toml", EVERY)),
        ("known failures' README", ("known-failures/README.md", EVERY)),
        ("workspace manifest", ("rz.toml", EVERY)),
        ("a root file", ("README.md", EVERY)),
        ("an unknown top dir", ("newtop/thing.txt", EVERY)),
        ("rz, the build tool", ("projects/rz/src/build_all.ritz", EVERY)),
        ("rz0", ("rz0", EVERY)),
        ("rz's routes", ("tools/rz-routes", EVERY)),
        ("a builder producer", ("projects/rld/src/input.ritz", EVERY)),
        ("a package", ("projects/prism/src/main.ritz", {"prism"})),
        ("a package's manifest", ("projects/squeeze/ritz.toml", {"squeeze"})),
        ("a nested package and its parent",
         ("projects/harland/netstack/tcp.ritz", {"harland/netstack", "harland"})),
        ("under projects, in no package", ("projects/larb/docs/x.md", set())),
        ("a member deep in a non-package dir",
         ("projects/larb/tools/ritz-stats/src/main.ritz", {"larb/tools/ritz-stats"})),
        ("a bench member", ("bench/regressions/d/s2/src/m.ritz",
                            {"../bench/regressions/d/s2"})),
        ("bench, in no member", ("bench/README.md", set())),
        ("docs", ("docs/guide.md", set())),
        ("archive", ("archive/old.txt", set())),
    ])


def test_what_runs_the_compiler_jobs():
    gates = {"known-failures/1.toml": frozenset({"boot"}),
             "known-failures/2.toml": frozenset({"boot", "matrix"}),
             "known-failures/3.toml": frozenset({"parity"})}

    def check(path, runs):
        why = gate_scope.needs_compiler_jobs(path, gates)
        assert (why is not None) == runs, why

    assert_rows(check, [
        ("ritz1 source", ("projects/ritz/ritz1/src/emitter.ritz", True)),
        ("ritzlib", ("projects/ritz/ritzlib/io.ritz", True)),
        ("build system", ("projects/ritz/build_pipeline.py", True)),
        ("a gate tool", ("projects/ritz/tools/example_tests.py", True)),
        ("the tools suite's own test", ("projects/ritz/tools/test_ci_local.py", False)),
        ("its fixtures", ("projects/ritz/tools/fixtures/a.toml", False)),
        ("a nested tool's test", ("projects/ritz/tools/ritzgen/test_gen.py", True)),
        ("the doc examples", ("projects/ritz/docs/STANDARD.md", True)),
        ("a compiler note", ("projects/ritz/RERITZ.md", False)),
        ("rz: its parity and the full sweep instead", ("projects/rz/src/build_all.ritz", False)),
        ("the workflow", (".github/workflows/main.yml", True)),
        ("the gate's notes", (".claude/skills/ritz/syntax.md", False)),
        ("a userland package", ("projects/prism/src/main.ritz", False)),
        ("docs", ("docs/guide.md", False)),
        ("boot excuses", ("known-failures/1.toml", False)),
        ("a matrix excuse", ("known-failures/2.toml", True)),
        ("a parity excuse", ("known-failures/3.toml", False)),
        ("unread excuses", ("known-failures/4.toml", True)),
    ])
    run, lines = gate_scope.compiler_jobs([".claude/x.md", "projects/prism/a.ritz"], gates)
    assert not run and "left out" in lines[0]
    assert gate_scope.compiler_jobs([], gates)[0], "no change proves nothing"


def test_a_test_corpus_runs_the_suites_that_read_it():
    suites = frozenset({gate_scope.SUITES_JOB})
    every = frozenset(gate_scope.COMPILER_JOBS)

    def check(paths, steps, jobs):
        assert gate_scope.compiler_steps_for(paths) == steps
        assert gate_scope.compiler_jobs(paths)[0] == jobs

    assert_rows(check, [
        ("a ritz0 test", (["projects/ritz/ritz0/tests/test_x.py"], {"ritz0 unit tests"}, suites)),
        ("ritz1's tests", (["projects/ritz/ritz1/test/test_lexer.ritz"], {"ritz1 unit suites"}, suites)),
        ("ritz0's corpus", (["projects/ritz/ritz0/test/t.ritz"],
                            {"ritz0 unit tests", "Bootstrap chain + regression matrix"}, suites)),
        ("razm's corpus", (["projects/razm/tests/corpus/kernel/a.s"], set(), frozenset())),
        ("a test and the compiler", (["projects/ritz/ritz1/test/t.ritz",
                                      "projects/ritz/ritz1/src/emitter.ritz"], None, every)),
        ("the matrix's own corpus is not declared", (["projects/ritz/test/t.ritz"], None, every)),
        ("nothing known", ([], None, every)),
    ])


# Each compiler step's driver: the files that decide what it reads.
TOOLS_DIR = Path(__file__).resolve().parent
RITZ_DIR = TOOLS_DIR.parent
DRIVERS = {
    "ritz0 unit tests": [RITZ_DIR / "ritz0" / "conftest.py",
                         *sorted((RITZ_DIR / "ritz0" / "tests").glob("*.py"))],
    "ritz1 unit suites": [TOOLS_DIR / "ritz1_unit.py"],
    "Enum layout differential (ritz0 vs ritz1)": [TOOLS_DIR / "test_enum_layout_diff.py"],
    "Bootstrap chain + regression matrix": [TOOLS_DIR / "run_regression_matrix.py"],
    "Differential corpus regression (ritz0 vs ritz1_bootstrap vs self-hosted)":
        [RITZ_DIR / "scripts" / "regression.sh"],
    ci_local.RZ_PARITY_STEP: [RITZ_DIR.parent / "rz" / "test" / "parity.py"],
}
CORPUS_NAMES = {
    "projects/ritz/ritz0/tests": r"ritz0/tests\b",
    "projects/ritz/ritz0/test": r"ritz0/test(?!s)\b",
    "projects/ritz/ritz1/test": r"ritz1/test(?!s)\b",
    "projects/ritz/examples": r"\bexamples/|[\"']examples[\"']",
    "projects/razm/tests": r"razm/tests",
}


def test_only_the_declared_suites_read_each_test_corpus():
    import re
    assert set(CORPUS_NAMES) == set(gate_scope.TEST_READERS)
    compiler_steps = set(ci_local.COMPILER_STEPS) - set(ci_local.RITZ0_OS_STEPS)
    assert set(DRIVERS) == compiler_steps, "every train-tier compiler step has a driver here"
    jobs = {s.name: s.job for s in ci_local.load_steps()}
    for root, readers in gate_scope.TEST_READERS.items():
        for step in readers:
            assert jobs[step] == gate_scope.SUITES_JOB, (root, step)
        named = re.compile(CORPUS_NAMES[root])
        for step, files in DRIVERS.items():
            reads = [f.name for f in files
                     if not str(f).startswith(str(ci_local.REPO_ROOT / root))
                     and named.search(f.read_text(errors="replace"))]
            assert not reads or step in readers, \
                f"{step} reads {root} ({', '.join(reads[:3])}): declare it in TEST_READERS"


def test_a_gate_whose_closure_moved_only_in_a_corpus_runs_its_readers():
    import compiler_closure

    steps = ci_local.load_steps()
    gate = compiler_closure.Decision(True, ["compiler closure changed"], tip_sha="a" * 40,
                                     tip_key="k", ritz0_key="r", ritz0_moved=True,
                                     moved=["projects/ritz/ritz1/test/test_lexer.ritz"])
    train = set(ci_local.COMPILER_STEPS) - set(ci_local.RITZ0_OS_STEPS)
    out, lines = ci_local.scope_compiler_steps(steps, gate, None, [], {})
    assert train - set(out) == {"ritz1 unit suites"}, out
    assert any("only the compiler's test corpora changed" in line for line in lines)

    # A step the measured read sets say the diff reaches still runs.
    regression = "Differential corpus regression (ritz0 vs ritz1_bootstrap vs self-hosted)"
    out, _ = ci_local.scope_compiler_steps(steps, gate, None, [],
                                           {regression: ["projects/ritz/ritz0/tests/new.py"]})
    assert regression not in out
    # A release gate, and a move outside the corpora, run every step.
    out, _ = ci_local.scope_compiler_steps(steps, gate, None, [], {}, tier="release")
    assert not set(out) & train
    gate.moved = gate.moved + ["projects/ritz/ritz1/src/emitter.ritz"]
    out, _ = ci_local.scope_compiler_steps(steps, gate, None, [], {})
    assert not set(out) & train


def test_the_boots_read_no_compiler_test_corpus():
    import ritz0_scope

    boots = ritz0_scope.BOOTS
    for path in ("projects/ritz/ritz0/tests/test_x.py", "projects/ritz/ritz0/test/t.ritz",
                 "projects/ritz/ritz1/test/test_lexer.ritz"):
        assert gate_scope.test_corpus(path), path
        assert not boots.in_reads(path), path
    for path in ("projects/ritz/ritz0/parser.py", "projects/ritz/ritz1/src/emitter.ritz"):
        assert boots.in_reads(path), path


def _ws(reads: dict[str, set[str]]) -> gate_scope.Workspace:
    return gate_scope.Workspace(members=sorted(reads), reads=reads)


def test_the_sweep_is_the_touched_packages_and_everything_that_reads_them():
    ws = _ws({"squeeze": set(), "http": {"squeeze"}, "valet": {"http"},
              "prism": set(), "nexus": {"valet"}})
    scope = gate_scope.scope_of(["projects/squeeze/lib/gzip.ritz"], ws)
    assert scope.packages == ["http", "nexus", "squeeze", "valet"]
    assert any("squeeze" in line for line in scope.lines)

    # One path that gates everything makes the whole sweep run, and says which.
    scope = gate_scope.scope_of(["projects/squeeze/lib/gzip.ritz",
                                 "projects/ritz/ritzlib/io.ritz"], ws)
    assert scope.packages is None
    assert "projects/ritz/ritzlib/io.ritz" in scope.lines[0]

    # Docs alone test no package.
    scope = gate_scope.scope_of(["docs/guide.md"], ws)
    assert scope.packages == []
    # And no change at all proves nothing, so it runs everything.
    assert gate_scope.scope_of([], ws).packages is None


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def test_a_package_reads_its_dependencies_its_test_needs_and_what_it_imports(tmp_path):
    pkg = '[package]\nname = "{0}"\n'
    _write(tmp_path, {
        "rz.toml": '[workspace]\nmembers = ["projects/**"]\n',
        "projects/b/ritz.toml": pkg.format("b"),
        "projects/b/lib/x.ritz": "pub fn x() -> i32\n    0\n",
        "projects/a/ritz.toml": pkg.format("a") + '[dependencies]\nb = { path = "../b" }\n',
        "projects/c/ritz.toml": pkg.format("c"),
        "projects/c/src/main.ritz": "import ritzlib.io\nimport b.x\n",
        "projects/d/ritz.toml": pkg.format("d") + '[test]\nneeds = ["../b"]\n',
        "projects/e/ritz.toml": pkg.format("e"),
        "projects/e/src/main.ritz": "import e.util\n",
        "projects/e/build/gen/stale.ritz": "import b.x\n",
    })
    ws = gate_scope.load_workspace(tmp_path)
    assert ws.members == ["a", "b", "c", "d", "e"]
    assert {m for m in ws.members if "b" in ws.reads[m]} == {"a", "c", "d"}
    assert gate_scope.dependents(ws, {"b"}) == {"a", "b", "c", "d"}


def test_ci_local_hands_the_scope_to_the_sweep_and_skips_an_empty_one():
    steps = ci_local.load_steps()
    sweep = [s for s in steps if s.name == ci_local.SWEEP_STEP]
    assert len(sweep) == 1, "main.yml's package sweep is the step ci_local scopes"
    assert f'--only "${ci_local.PACKAGES_ENV}"' in sweep[0].run

    scoped = gate_scope.Scope(["prism", "squeeze"], ["gate scope: 2 packages"])
    assert ci_local.apply_package_scope(steps, scoped) == []
    assert {s.env.get(ci_local.PACKAGES_ENV) for s in steps} == {"prism,squeeze"}

    steps = ci_local.load_steps()
    assert ci_local.apply_package_scope(steps, gate_scope.Scope([], ["none"])) == \
        [ci_local.SWEEP_STEP]
    every = gate_scope.Scope(None, ["every package"])
    assert ci_local.apply_package_scope(steps, every) == []
    assert all(ci_local.PACKAGES_ENV not in s.env for s in steps)


def test_only_an_auto_train_or_spec_gate_with_a_base_is_scoped(monkeypatch):
    monkeypatch.setattr(gate_scope, "plan", lambda repo, base: gate_scope.Scope(["x"], []))
    assert ci_local.package_scope("abc", "train", "auto").packages == ["x"]
    assert ci_local.package_scope("abc", "spec", "auto").packages == ["x"]
    for base, tier, mode in ((None, "train", "auto"), ("abc", "release", "auto"),
                             ("abc", "train", "run")):
        assert ci_local.package_scope(base, tier, mode) is None, (base, tier, mode)


def test_main_runs_the_full_tier_on_a_schedule_and_files_a_red_one():
    wf = yaml.safe_load(ci_local.WORKFLOW.read_text())
    on = wf.get("on", wf.get(True))
    assert on.get("schedule"), "main.yml runs on a schedule"
    report = wf["jobs"][gate_scope.SCHEDULE_REPORT_JOB]
    assert "schedule" in report["if"] and "failure()" in report["if"]
    assert set(ci_local.GATE_JOBS) - set(ci_local.RELEASE_JOBS) <= set(report["needs"])
    assert any("report_full_run.py" in (s.get("run") or "") for s in report["steps"])


def test_a_red_full_run_is_one_task_per_way_it_went_red():
    sys.path.insert(0, str(ci_local.REPO_ROOT / ".github" / "scripts"))
    import report_full_run

    needs = {"test-all": {"result": "failure"}, "boots": {"result": "success"},
             "build-all": {"result": "cancelled"}, "toolchain": {"result": "success"}}
    task = report_full_run.report(needs, "abc123", "https://ci/run/1")
    assert task["dedup"] == "full-run:main:build-all,test-all"
    assert "build-all, test-all" in task["title"]
    assert "abc123" in task["body"] and "https://ci/run/1" in task["body"]


@pytest.mark.integration
def test_plan_measures_known_failures_and_tool_readers(tmp_path):
    import subprocess

    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)

    pkg = '[package]\nname = "{0}"\n'
    kf = '[[entry]]\ngate = "{0}"\ncompiler = "ritz1"\nunit = "{1}"\nreason = "r"\nagast = 1\n'
    _write(tmp_path, {
        "rz.toml": '[workspace]\nmembers = ["projects/**"]\n',
        "projects/prism/ritz.toml": pkg.format("prism"),
        "projects/harland/ritz.toml": pkg.format("harland"),
        "projects/ritz/ritz.toml": pkg.format("ritz"),
        "projects/harland/test.sh": "source ../ritz/tools/sock_dir.sh\n",
        "projects/ritz/tools/sock_dir.sh": "echo old\n",
        "projects/ritz/tools/lonely.py": "x = 1\n",
        "known-failures/1.toml": kf.format("parity", "prism"),
        "known-failures/2.toml": kf.format("boot", "projects/harland/t.sh check"),
    })
    git("init", "-q")
    git("-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
    _write(tmp_path, {
        "projects/ritz/tools/sock_dir.sh": "echo new\n",
        "projects/ritz/tools/lonely.py": "x = 2\n",
        "known-failures/1.toml": "# no entries left\n",
        "known-failures/2.toml": kf.format("boot", "projects/harland/t.sh other"),
    })
    ws = gate_scope.load_workspace(tmp_path)
    paths = sorted(gate_scope._diff(tmp_path, "HEAD"))
    facts, gates = gate_scope.facts_for(tmp_path, "HEAD", paths, ws)
    assert facts == {"known-failures/1.toml": {"prism"}, "known-failures/2.toml": set(),
                     "projects/ritz/tools/sock_dir.sh": {"harland"},
                     "projects/ritz/tools/lonely.py": set()}
    assert gates == {"known-failures/1.toml": {"parity"}, "known-failures/2.toml": {"boot"}}
    assert gate_scope.scope_of(paths, ws, facts).packages == ["harland", "prism"]
    assert not gate_scope.compiler_jobs(
        ["known-failures/2.toml", "projects/prism/x.ritz"], gates)[0]

    _write(tmp_path, {"known-failures/1.toml": "[[entry\n"})
    assert gate_scope.plan(tmp_path, "HEAD").packages is None, "an unreadable file sweeps all"


def test_every_boot_declares_the_packages_it_consumes():
    decl = gate_scope.load_boot_packages()
    boots = {gate_scope.boot_key(s.name) for s in ci_local.load_steps()
             if ci_local.is_boot_step(s.name)}
    assert boots - set(decl.boots) == set(), \
        f"a boot step with no {gate_scope.BOOT_ENV} in main.yml"
    assert decl.base, gate_scope.BOOT_BASE_ENV
    projects = ci_local.REPO_ROOT / "projects"
    for name in boots:
        for pkg in decl.consumes(name, ci_local.REPO_ROOT):
            assert (projects / pkg).is_dir(), (name, pkg)


def test_every_package_the_boots_read_is_consumed_by_a_boot():
    """A package in the boots' read set (ritz0_scope.BOOT_SEED's closure)
    that no boot declares would gate no boot; plan_boots then boots them
    all, so the declarations must cover it."""
    repo = ci_local.REPO_ROOT
    decl = gate_scope.load_boot_packages(repo)
    consumed = ritz0_scope.packages_closure(
        repo, tuple(set().union(*(decl.consumes(n, repo) for n in decl.boots))))
    missing = ritz0_scope.packages_closure(repo, ritz0_scope.BOOT_SEED) - consumed
    assert not missing, f"declare in a boot's {gate_scope.BOOT_ENV}: {sorted(missing)}"
    # Every boot boots the image, so each consumes all it ships.
    assert {"valet", "rythoz", "doom"} <= decl.consumes("Boot harland with no serial port", repo)


def test_a_boot_runs_for_its_packages_its_drivers_and_what_every_boot_reads():
    decl = gate_scope.BootPackages(base={"harland"},
                                   boots={"Boot into Prism": ["prism", "doom"], "Boot lx": ["lx"],
                                          "Boot netd": []})
    names = ["Boot into Prism", "Boot lx [shard 1/2]", "Boot netd"]
    closure = {"harland": {"harland", "squeeze"}, "prism": {"prism", "imaging"},
               "doom": {"doom"}, "lx": {"lx"}}
    drivers = {"Boot into Prism": {"projects/indium/tools/test_prism_boot.sh"},
               "Boot lx": {"projects/harland/tools/test_lx_linux_boot.sh"}, "Boot netd": set()}

    excused = {"known-failures/1.toml": {"projects/harland/tools/test_lx_linux_boot.sh"},
               "known-failures/2.toml": set()}

    def check(reach, want):
        got = gate_scope.boots_needed(reach, names, decl,
                                      lambda pkgs: set().union(*(closure[p] for p in pkgs)),
                                      drivers, excused)
        assert {n for n, why in got.items() if why} == set(want), got

    assert_rows(check, [
        ("an app", (["projects/doom/src/main.ritz"], ["Boot into Prism"])),
        ("an app's library", (["projects/imaging/lib/png.ritz"], ["Boot into Prism"])),
        ("the kernel", (["projects/harland/kernel/main.ritz"], names)),
        ("a library every boot reads", (["projects/squeeze/lib/gzip.ritz"], names)),
        ("a boot's own script", (["projects/harland/tools/test_lx_linux_boot.sh"],
                                 ["Boot lx [shard 1/2]"])),
        ("the compiler", (["projects/ritz/ritzlib/io.ritz"], names)),
        ("the workflow", ([".github/workflows/main.yml"], names)),
        ("nothing", ([], [])),
        ("a boot's known failure", (["known-failures/1.toml"], ["Boot lx [shard 1/2]"])),
        ("another gate's known failure", (["known-failures/2.toml"], [])),
        ("unread known failures", (["known-failures/3.toml"], names)),
        ("a package no boot declares", (["projects/valet/src/main.ritz"], names)),
    ])


def test_ci_local_leaves_out_the_boots_a_change_does_not_reach(monkeypatch):
    names = ["Boot into Prism", "Boot lx"]
    monkeypatch.setattr(gate_scope, "plan_boots",
                        lambda repo, reach, ns, base: {"Boot into Prism": "it consumes doom",
                                                 "Boot lx": None})
    out, lines = ci_local.scope_boots(names, ["projects/doom/a.ritz"], "train", "auto")
    assert out == ["Boot lx"]
    assert any(line.startswith("SKIPPED Boot lx: ") for line in lines)
    assert ci_local.scope_boots(names, ["projects/doom/a.ritz"], "release", "auto") == ([], [])
    assert ci_local.scope_boots(names, ["projects/doom/a.ritz"], "train", "run") == ([], [])
    assert ci_local.scope_boots(names, [], "train", "auto") == ([], []), "no paths: boot them all"
