"""CI has no dead or duplicated parts (AGAST #1838, LARB tooling F9/F11/F14/F16).

What these tests pin, and why:

* Two workflows: main.yml (the compiler) and builder.yml (the builder
  image, AGAST #4824, which main.yml neither runs nor waits on).
* pr.yml is gone. Rooms land by `git merge --ff-only` on a local machine,
  so a `pull_request` workflow never triggers; its last run was 2026-09-04.
  Its affected-project logic (`cut -d/ -f2`) also ignored reverse
  dependencies. A workflow that never runs reads as a gate that does.
* No job or step is `continue-on-error`. lint-all was, and it also exited 0
  whenever the `claude` CLI was missing, which is always on a runner: a green
  tick that asserted nothing. ritz-lint is a local pre-commit hook now
  (projects/ritz/tools/ritz-lint/install-hook.sh).
* One composite setup action (.github/actions/setup: Python, the pinned
  LLVM toolchain, ritz0's pip requirements) is used by every job, so the
  ~16 setup lines are not copied into each job, and no job pins its own
  Python or toolchain.
* CLANG_VERSION is set in one workflow file.
* One ritz-lint copy (there were two, 92 diff lines apart).
* scripts/regression.sh is shellcheck-clean.
* The "Gate coverage" section main.yml cites exists: it states that
  test-all never runs before a merge.
* The bootstrap chain is a short `toolchain` job and jobs that `needs:` it
  (AGAST #5901): the toolchain is built once and handed on, never rebuilt.
"""

import os
import shutil
import subprocess
from pathlib import Path

import re

import pytest
import yaml

import shellcheck_tool

PKG_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_DIR.parents[1]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
ACTIONS = REPO_ROOT / ".github" / "actions"
SETUP_ACTION = "./.github/actions/setup"


def _workflow_files():
    return sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))


def _jobs():
    for wf in _workflow_files():
        spec = yaml.safe_load(wf.read_text())
        for name, job in (spec.get("jobs") or {}).items():
            yield wf.name, name, job


@pytest.mark.unit
def test_only_main_and_builder_workflows_exist():
    assert [p.name for p in _workflow_files()] == ["builder.yml", "main.yml"]


@pytest.mark.unit
def test_every_needs_names_a_job_of_its_workflow():
    """GitHub rejects a workflow with one `needs:` on a missing job and runs
    none of it: every job of main.yml stops, and nothing local says so."""
    jobs = {(wf, name) for wf, name, _ in _jobs()}
    missing = []
    for wf, name, job in _jobs():
        needs = job.get("needs") or []
        for need in [needs] if isinstance(needs, str) else needs:
            if (wf, need) not in jobs:
                missing.append(f"{wf}: {name} needs {need}, which is no job")
    assert not missing, missing


@pytest.mark.unit
def test_no_job_or_step_is_continue_on_error():
    offenders = []
    for wf, name, job in _jobs():
        if job.get("continue-on-error"):
            offenders.append(f"{wf}:{name}")
        for step in job.get("steps") or []:
            if step.get("continue-on-error"):
                offenders.append(f"{wf}:{name}:{step.get('name')}")
    assert not offenders, offenders


#: Jobs that need no host clang/LLVM toolchain, so they skip the setup
#: action entirely: builder.yml's builder job builds inside
#: Docker, whose image installs its own clang; main.yml's builder-packages
#: only reads rz.toml and known-failures/ with the Python the
#: runner ships; main.yml's builder-image is builder.yml's
#: image build for the commit under test, and builder-matrix
#: builds and tests inside that image's container, never the host's
#: compiler; builder-fleet only asks huburght's Woodpecker over
#: HTTP whether it can run the matrix instead, builder-watch only
#: asks it whether it started this commit, and gitea-push only runs
#: git push; release-seed only uploads a published tarball.
NO_SETUP_JOBS = {
    ("builder.yml", "builder"),
    ("main.yml", "gitea-push"),
    ("main.yml", "builder-fleet"),
    ("main.yml", "builder-watch"),
    ("main.yml", "builder-packages"),
    ("main.yml", "builder-image"),
    ("main.yml", "builder-matrix"),
    ("main.yml", "release-seed"),
    ("main.yml", "full-run-report"),
}


@pytest.mark.unit
def test_every_job_checks_out_then_uses_the_setup_action():
    """NO_SETUP_JOBS are the exception: checkout first, no toolchain ever."""
    for wf, name, job in _jobs():
        uses = [str(s.get("uses", "")) for s in job.get("steps") or []]
        if (wf, name) in NO_SETUP_JOBS:
            assert (uses and uses[0] == "actions/checkout@v4"
                   and SETUP_ACTION not in uses), (wf, name, uses)
            continue
        assert uses[:2] == ["actions/checkout@v4", SETUP_ACTION], (wf, name, uses[:2])


@pytest.mark.unit
def test_no_job_repeats_setup_inline():
    """setup-python, the toolchain and pip live in the action, nowhere else."""
    for wf, name, job in _jobs():
        for step in job.get("steps") or []:
            uses = str(step.get("uses", ""))
            assert "setup-python" not in uses, (wf, name, step)
            assert "install-toolchain" not in uses, (wf, name, step)
            assert "requirements" not in str(step.get("run", "")), (wf, name, step)


@pytest.mark.unit
def test_setup_action_is_the_only_action_and_is_composite():
    assert sorted(p.name for p in ACTIONS.iterdir()) == ["setup"]
    spec = yaml.safe_load((ACTIONS / "setup" / "action.yml").read_text())
    assert spec["runs"]["using"] == "composite"
    assert spec["inputs"]["clang-version"]["required"] is True
    text = (ACTIONS / "setup" / "action.yml").read_text()
    for needle in ("actions/setup-python", "projects/ritz/requirements.txt",
                   "projects/ritz/requirements-dev.txt", "GITHUB_PATH"):
        assert needle in text, needle


@pytest.mark.integration
def test_setup_installs_and_checks_the_wx_toolchain_from_its_one_list():
    """The hosts install from the same script, so CI names no package itself."""
    script = "projects/wx/wine/toolchain.sh"
    spec = yaml.safe_load((ACTIONS / "setup" / "action.yml").read_text())
    runs = [s["run"] for s in spec["runs"]["steps"] if script in s.get("run", "")]
    assert len(runs) == 1, runs
    assert f"$({script} packages)" in runs[0] and f"{script} check" in runs[0]
    assert "mingw" not in runs[0]
    packages = subprocess.run([str(REPO_ROOT / script), "packages"], check=True,
                              capture_output=True, text=True).stdout.split()
    for arch in ("x86-64", "i686"):
        assert any(p.startswith(f"gcc-mingw-w64-{arch}") for p in packages), packages
    assert {"flex", "bison"} <= set(packages)


@pytest.mark.unit
def test_clang_version_is_pinned_in_one_workflow_file():
    pinned = [p.name for p in _workflow_files() if "CLANG_VERSION:" in p.read_text()]
    assert pinned == ["main.yml"]


@pytest.mark.unit
def test_one_ritz_lint():
    copies = sorted(p.relative_to(REPO_ROOT).as_posix()
                    for p in (REPO_ROOT / "projects").rglob("ritz_lint.py"))
    assert copies == ["projects/ritz/tools/ritz-lint/ritz_lint.py"]


@pytest.mark.unit
def test_gate_coverage_is_documented_where_main_yml_points():
    """main.yml cites the "Gate coverage" section; the section exists, names
    every job, and every job runs before a merge (AGAST #3969: test-all
    too, run-gate.sh's --job list)."""
    main = (WORKFLOWS / "main.yml").read_text()
    assert '"Gate coverage" in .claude/skills/rz-iterate/gate-coverage.md' in main
    skill = (REPO_ROOT / ".claude" / "skills" / "rz-iterate" / "gate-coverage.md").read_text()
    head = "### Gate coverage"
    assert head in skill
    section = skill.split(head, 1)[1].split("\n### ", 1)[0]
    # One table row per main.yml job, each gated before the merge, as
    # run-gate.sh's `--job` list says.
    rows = {line.split("`")[1]: line for line in section.splitlines()
            if line.startswith("| `")}
    jobs = sorted(yaml.safe_load(main)["jobs"])
    assert sorted(rows) == jobs, sorted(rows)
    # read-set-audit is one job a merge does not wait on: ~15
    # min under strace, and it audits the gate's skip rule, not a change.
    # builder-packages / builder-image / builder-matrix
    # are the others: they build an image (apt and the network) and
    # run Docker, which a room gate's sandbox does not give them (no
    # network, no systemd-run), the same reason builder.yml's own image
    # build is out of band and outside this table entirely.
    # builder-fleet only probes huburght's Woodpecker over the
    # network for builder-matrix, builder-watch polls it for this
    # commit's pipeline, and gitea-push pushes main to
    # git.fucken.ninja, which only a push to main does. release-seed
    # uploads a release's tarball, which only a `ritz1-v*` tag does.
    # deckard-monorepo clones the whole monorepo twice, which runs beside
    # builder-matrix after a merge, not on every train;
    # deckard-monorepo-guest is the same clone on a Harland guest.
    # ritz0-os builds the OS a second time, with ritz0: release tier only,
    # so run-gate.sh adds it only to a release-tier gate.
    # indium-release makes the draft release of an `indium-v*` tag.
    # full-run-report files the scheduled run's red verdict, which no gate has.
    # indium-acceptance builds the release image, a second build of the OS;
    # the boots it chains run on every train, each on build-all's image.
    # indium-builder-release does the same for the builder image's tags.
    not_gated = {"ritz0-os", "release-seed", "indium-release", "indium-builder-release", "full-run-report", "read-set-audit", "gitea-push", "builder-fleet", "builder-watch",
                 "builder-packages", "builder-image", "builder-matrix",
                 "deckard-monorepo", "deckard-monorepo-guest", "indium-acceptance"}
    for job, row in rows.items():
        gated = row.split("|")[2].strip()
        assert gated.startswith("no" if job in not_gated else "yes"), row
    gate = (REPO_ROOT / ".claude/skills/rz-iterate/run-gate.sh").read_text()
    # The default command's ci-local args (single-host or sharded alike).
    cmd = next(line for line in gate.splitlines() if line.startswith("CI_ARGS="))
    assert "${TOOLCHAIN_JOBS}" in cmd, cmd
    # The default list (nothing published, so the bootstrap runs): every
    # gated job.  A published toolchain lets the bootstrap be skipped;
    # a userland-only diff skips it too, so the three jobs
    # that never need the rebuild live in COMPILER_JOBS.
    compiler_line = next(line for line in gate.splitlines()
                         if line.startswith("COMPILER_JOBS="))
    jobs_line = next(line for line in gate.splitlines()
                     if line.startswith("TOOLCHAIN_JOBS="))
    named = set(re.findall(r"--job ([\w-]+)", compiler_line + " " + jobs_line))
    # The boot shards are gated as build-all's boots: ci-local folds them in.
    import ci_local
    assert named == set(jobs) - not_gated - {ci_local.BOOT_SHARD_JOB}, (compiler_line, jobs_line)


# Spawns shellcheck; the pinned one, which fails rather than
# skips when it is missing.
@pytest.mark.integration
def test_regression_sh_is_shellcheck_clean():
    r = subprocess.run([shellcheck_tool.shellcheck(), "-x", "scripts/regression.sh"],
                       cwd=PKG_DIR, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.unit
def test_every_step_trap_that_removes_a_dir_makes_it_removable_first():
    """AGAST #4274: tests leave dirs with no read/search bit (mode 000), and a
    bare `rm -rf` can't descend into one: pytest basetemps of 110-145k files
    each survived that way until bangerang's /tmp ran out of inodes.  So a
    step's `trap ... rm -rf "$X"` runs `chmod -R u+rwx "$X"` first."""
    traps = []
    for wf, job, spec in _jobs():
        for step in spec.get("steps") or []:
            for m in re.finditer(r"trap '([^']*)'", step.get("run") or ""):
                for target in re.findall(r'rm -rf ("\$\w+")', m.group(1)):
                    traps.append((wf, job, step.get("name"), m.group(1), target))
    assert traps, "no step trap removes a dir: the ritz0 step's BASETEMP trap moved?"
    bad = [t for t in traps if f"chmod -R u+rwx {t[4]}" not in t[3].split("rm -rf")[0]]
    assert not bad, bad


#: A command that builds a host compiler: ritz1_bootstrap, ritz1, or the
#: native rz (rz and rz.harland, which `./rz` builds with ritz0 on its
#: first native command).  `make smoke` builds ritz1_bootstrap.
COMPILER_BUILD = re.compile(
    r"\bmake smoke\b|toolchain-build\.sh|seed-cross-check\.sh|release-seed-check\.sh"
    r"|\bmake\b[^\n]*\britz1[-_]bootstrap\b|\./rz --version\b")

#: The toolchain job's steps that build one, pinned: each is the gate's one
#: build of what it builds, and a new one is a decision, not a drift.
TOOLCHAIN_BUILDS = [
    "Smoke",
    "Build ritz1_bootstrap + ritz1",
    "Cross-check the ritz0-seeded and key-seeded bootstraps",
    "Bootstrap from the tree's release seed (no ritz0)",
    "Build the native rz (rz, rz.harland)",
]

#: Gated jobs with the setup action that run no compiler: the tools/ suite
#: builds no package and no compiler (test_tools_no_package_builds.py), so it
#: starts at once rather than wait for the toolchain job.
NO_COMPILER_JOBS = {"tools-tests"}

#: The jobs that boot build-all's OS image, and what each needs: they unpack
#: its whole build and compile nothing.
IMAGE_JOBS = {
    "boots": ["build-all"],
    "deckard-monorepo-guest": ["build-all", "boots"],
}


@pytest.mark.unit
def test_only_the_toolchain_job_builds_a_compiler():
    """AGAST #6103: ritz1 was built by smoke, the toolchain job, test-all's own
    checkout, the FDE step and read-set-audit, and every job that ran `./rz`
    rebuilt rz and rz.harland.  The toolchain job builds each once and
    hands them on; every other job that compiles anything needs it and seeds
    the hand-off before its first step that could build one."""
    import ci_local

    jobs = yaml.safe_load((WORKFLOWS / "main.yml").read_text())["jobs"]
    builds = [(job, s.get("name")) for job, spec in jobs.items()
              for s in spec.get("steps") or []
              if COMPILER_BUILD.search(str(s.get("run", "")))]
    assert builds == [("toolchain", name) for name in TOOLCHAIN_BUILDS], builds
    toolchain = [s.get("name") for s in jobs["toolchain"]["steps"]]
    pack = next(i for i, s in enumerate(jobs["toolchain"]["steps"])
                if "toolchain-handoff.sh pack" in str(s.get("run", "")))
    assert toolchain.index("Build the native rz (rz, rz.harland)") < pack
    consumers = [job for job, spec in jobs.items()
                 if job != "toolchain" and job not in IMAGE_JOBS
                 and job not in NO_COMPILER_JOBS
                 and SETUP_ACTION in [s.get("uses") for s in spec.get("steps") or []]]
    assert {"build-all", "test-all", "read-set-audit"} <= set(consumers), consumers
    # The image's jobs take build-all's whole build, its seeded compilers
    # with it, and unpack it before their first step that could build.
    assert ci_local.BOOT_SHARD_JOB in IMAGE_JOBS
    for job, needs in IMAGE_JOBS.items():
        assert jobs[job]["needs"] == needs, job
        steps = jobs[job]["steps"]
        assert steps[2].get("uses") == "actions/download-artifact@v4", job
        assert steps[2]["with"]["name"] == "rz-boot-handoff", job
        assert steps[3].get("name") == "Unpack build-all's build", job
    for job in consumers:
        spec = jobs[job]
        # The release jobs wait for the whole release tier as well.
        if job in ("indium-release", "indium-builder-release"):
            assert "toolchain" in spec["needs"], job
        else:
            assert spec.get("needs") == ["toolchain"], job
        steps = spec["steps"]
        assert steps[2].get("uses") == "actions/download-artifact@v4", job
        assert steps[3].get("name") == ci_local.HANDOFF_SEED_STEP, job
    for job in NO_COMPILER_JOBS:
        assert "needs" not in jobs[job], job
        assert not [s for s in jobs[job]["steps"]
                    if re.search(r"\./rz\b|\bmake\b", str(s.get("run", "")))], job


@pytest.mark.unit
def test_the_acceptance_job_walks_the_release_and_hands_on_its_sums():
    """AGAST #6498: `indium-acceptance` builds the disk `make release` makes,
    walks that disk, and only then uploads its SHA256SUMS, which the release
    job (#6491), needing this one by name, holds its own build to."""
    import ci_local

    job = yaml.safe_load((WORKFLOWS / "main.yml").read_text())["jobs"]["indium-acceptance"]
    assert job["needs"] == ["toolchain"]
    # A push to main, every tag but a builder image's, the daily run and a
    # dispatch; not the spec tier.
    assert job["if"] == f"{ci_local.SPEC_MARKER} && !contains(github.ref, '-builder.')"
    steps = job["steps"]
    # The version is the tag's, or counted from the last one.
    assert steps[0]["with"]["fetch-depth"] == 0
    names = [s.get("name") for s in steps]
    build = steps[names.index("Build the release image")]
    walk = steps[names.index("Walk the daily-driver path on the release image")]
    sums = steps[names.index("Upload the walked release's SHA256SUMS")]
    assert build["run"] == "make -C projects/indium release"
    # Only an indium-v* tag is a release; anything else builds a dev version.
    assert build["env"]["RELEASE_DEV"] == "${{ startsWith(github.ref, 'refs/tags/indium-v') && '0' || '1' }}"
    assert "bash projects/indium/tools/test_acceptance_boot.sh" in walk["run"]
    # `tee` must not hide the walk's exit code.
    assert walk["run"].startswith("set -o pipefail\n")
    assert names.index("Build the release image") < names.index(walk["name"]) < names.index(sums["name"])
    assert "if" not in walk and "if" not in sums
    assert sums["with"] == {"name": "indium-acceptance-sums",
                            "path": "projects/indium/dist/indium-*/SHA256SUMS",
                            "if-no-files-found": "error"}


@pytest.mark.unit
def test_the_guest_clones_the_monorepo_after_a_merge_and_the_slice_on_every_train():
    """AGAST #6630's decision for Deckard on Harland: the monorepo-clone boot
    runs on a push to main and in no gated job; the slice boot stays in the
    gated boot shards."""
    jobs = yaml.safe_load((WORKFLOWS / "main.yml").read_text())["jobs"]

    def running(script: str) -> dict[str, dict]:
        return {job: s for job, spec in jobs.items() for s in spec.get("steps") or []
                if f"harland/tools/{script}" in str(s.get("run", ""))}

    # The slice is the net suite's `deckard` test (test_ci_local.py FOLDED_BOOTS).
    assert set(running("session_suite.sh")) == {"boots"}
    guest = running("test_deckard_monorepo_boot.sh")
    assert set(guest) == {"deckard-monorepo-guest"}
    job, step = jobs["deckard-monorepo-guest"], guest["deckard-monorepo-guest"]
    # After a merge only; it waits for the boot shards but runs whatever
    # they report, so long as build-all made the image: needing them alone
    # skipped it on every merge one shard was red.
    condition = job["if"]
    assert jobs["deckard-monorepo"]["if"] in condition
    assert "!cancelled()" in condition
    assert "needs.build-all.result == 'success'" in condition
    assert "needs.boots" not in condition
    # The mirror is of the commit's whole history.
    assert job["steps"][0]["with"]["fetch-depth"] == 0
    # The image is build-all's; without KVM the boot fails, and never skips.
    assert "SKIP_BUILD=1" in step["run"] and "REQUIRE_KVM" not in str(job)
    assert step["env"]["ACCEL"] == "kvm"
    # `tee` must not hide the boot's exit code.
    assert step["run"].startswith("set -o pipefail\n")


@pytest.mark.unit
def test_the_bootstrap_chain_is_a_toolchain_job_and_jobs_that_need_it():
    """AGAST #5901: the serial bootstrap job was the gate's critical path.
    `toolchain` builds the compilers and hands the build on as an artifact;
    at least three jobs `needs: toolchain`, each seeding that build before
    any other step and none building the compilers again."""
    import ci_local

    jobs = yaml.safe_load((WORKFLOWS / "main.yml").read_text())["jobs"]
    toolchain = jobs["toolchain"]
    assert "needs" not in toolchain
    runs = [str(s.get("run", "")) for s in toolchain["steps"]]
    names = [s.get("name") for s in toolchain["steps"]]
    assert names.index("Build ritz1_bootstrap + ritz1") < next(
        i for i, r in enumerate(runs) if "toolchain-handoff.sh pack" in r)
    # the build is checked for its fixed point before it is
    # handed on, and the checker's self-test runs first.
    fixed = names.index("Fixed point (ritz1 rebuilds itself byte for byte)")
    assert names.index("Build ritz1_bootstrap + ritz1") < fixed < next(
        i for i, r in enumerate(runs) if "toolchain-handoff.sh pack" in r)
    assert runs[fixed].split() == [
        "bash", "projects/builder/test_check_fixed_point.sh",
        "bash", "projects/builder/check_fixed_point.sh"]
    assert "if" not in toolchain["steps"][fixed]
    upload = next(s for s in toolchain["steps"]
                  if s.get("uses") == "actions/upload-artifact@v4"
                  and s["with"]["name"] == "rz-toolchain-handoff")
    assert "rz-toolchain-handoff/" in upload["with"]["path"]
    dependents = [j for j, v in jobs.items() if v.get("needs") == ["toolchain"]]
    assert set(ci_local.BOOTSTRAP_JOBS) - {"toolchain"} <= set(dependents), dependents
    for job in dependents:
        steps = jobs[job]["steps"]
        assert steps[2].get("uses") == "actions/download-artifact@v4", job
        assert steps[2]["with"]["name"] == "rz-toolchain-handoff", job
        assert steps[3]["name"] == ci_local.HANDOFF_SEED_STEP, job
        assert steps[3]["run"].strip() == (
            "bash projects/ritz/scripts/toolchain-handoff.sh seed"), job
        for s in steps:
            run = str(s.get("run", ""))
            assert "toolchain-build.sh" not in run, (job, s.get("name"))
            assert run.strip() != "make ritz1-bootstrap", (job, s.get("name"))
    # The step names ci_local, run-gate.sh and the tests key on are unique
    # across the chain, so a job split moves a step rather than copying it.
    chain = [s.get("name") for j in ci_local.BOOTSTRAP_JOBS for s in jobs[j]["steps"]
             if "run" in s and s.get("name") != ci_local.HANDOFF_SEED_STEP]
    assert len(chain) == len(set(chain)), chain
    # The likely-first pre-pass follows compiler-suites' seed (else pytest's
    # controller bootstraps ritz1 itself); with the toolchain job selected,
    # it follows the build.  Boots first keeps ritz0-os's seed before
    # its OS build.
    steps = ci_local.load_steps()
    suites = [s for s in steps if s.job == "compiler-suites"]
    assert [s.name for s in ci_local.pytest_prereqs(suites)] == [
        ci_local.HANDOFF_SEED_STEP]
    every = [s for s in steps if s.job in ci_local.BOOTSTRAP_JOBS]
    assert [s.name for s in ci_local.pytest_prereqs(every)] == [
        ci_local.PYTEST_PREREQ]
    os_steps = [s for s in steps if s.job == "ritz0-os"]
    boots = {s.name for s in os_steps if ci_local.is_boot_step(s.name)}
    order = [s.name for s in ci_local.plan_boot_order(os_steps, boots, likely=True)]
    assert order.index(ci_local.HANDOFF_SEED_STEP) < order.index(
        "Build the OS image (ritz0)")


@pytest.mark.unit
def test_indium_release_publishes_only_from_a_tag_the_release_tier_passed():
    """AGAST #6491: a push of an `indium-v*` tag, green in every release-tier
    job and in the acceptance walk, makes the draft release from a build held
    to the SHA256SUMS that walk accepted.  A dispatch with `indium_dry_run`
    builds and checks a -dev release, and never reaches `gh`."""
    import ci_local

    workflow = yaml.safe_load((WORKFLOWS / "main.yml").read_text())
    jobs, on = workflow["jobs"], workflow.get("on", workflow.get(True))
    assert on["push"]["tags"] == ["*"]
    assert on["workflow_dispatch"]["inputs"]["indium_dry_run"]["type"] == "boolean"
    assert on["workflow_dispatch"]["inputs"]["indium_dry_run"]["default"] is False
    job = jobs["indium-release"]
    assert set(job["needs"]) == {
        *ci_local.GATE_JOBS, ci_local.BOOT_SHARD_JOB, "indium-acceptance"}
    # A status function anywhere in an `if:` drops the implicit success(), so
    # the tag's branch must say it.
    tag, dry_run = " ".join(job["if"].split()).split(" || ")
    assert tag == ("(success() && github.event_name == 'push' && "
                   "startsWith(github.ref, 'refs/tags/indium-v') && "
                   "!contains(github.ref, '-builder.'))")
    assert dry_run == ("(!cancelled() && github.event_name == 'workflow_dispatch' && "
                       "github.event.inputs.indium_dry_run == 'true' && "
                       "needs.indium-acceptance.result == 'success')")
    assert job["permissions"] == {"contents": "write"}
    assert job["concurrency"]["cancel-in-progress"] is False
    assert job["steps"][0]["with"] == {"fetch-depth": 0, "persist-credentials": False}

    steps = {s.get("name"): s for s in job["steps"]}
    order = [s.get("name") for s in job["steps"]][4:]
    assert order == ["Download the accepted build's SHA256SUMS", "Build the Indium release",
                     "Upload the release's manifest and SHA256SUMS",
                     "Check the release against the accepted build", "Make the draft release"]
    assert steps[order[0]]["with"]["name"] == "indium-acceptance-sums"
    build = steps["Build the Indium release"]
    assert build["run"].startswith("make -C projects/indium release ")
    # The accepted build's setting: another would be another version.
    accepted = {s.get("name"): s for s in jobs["indium-acceptance"]["steps"]}
    assert build["env"] == accepted["Build the release image"]["env"]
    check, publish = steps[order[3]], steps[order[4]]
    script = "bash .github/scripts/publish_indium_release.sh "
    assert check["run"].startswith(script + "check ") and "if" not in check
    assert publish["run"].startswith(script + 'publish "$GITHUB_REF_NAME" ')
    for step in (check, publish):
        assert step["run"].endswith(
            ' "$RUNNER_TEMP"/indium-dist/indium-* "$RUNNER_TEMP"/indium-accepted/indium-*/SHA256SUMS')
    assert publish["if"] == "github.event_name == 'push'"
    # The token reaches the publishing step alone.
    assert [n for n, s in steps.items() if "github.token" in str(s)] == [order[4]]


@pytest.mark.unit
def test_a_builder_tag_publishes_the_builder_image_it_booted_and_nothing_else():
    """AGAST #7356: `indium-v<ver>-builder.<n>` is an `indium-v*` tag, so the
    full release's jobs exclude it by name (the tests above) and this one takes
    it: the release tier green, the image booted by the script a fleet host
    runs, and the draft held to the SHA256SUMS of the bytes that booted."""
    import ci_local

    job = yaml.safe_load((WORKFLOWS / "main.yml").read_text())["jobs"]["indium-builder-release"]
    assert set(job["needs"]) == {*ci_local.GATE_JOBS, ci_local.BOOT_SHARD_JOB}
    tag, dry_run = " ".join(job["if"].split()).split(" || ")
    assert tag == ("(success() && github.event_name == 'push' && "
                   "startsWith(github.ref, 'refs/tags/indium-v') && "
                   "contains(github.ref, '-builder.'))")
    assert dry_run == ("(!cancelled() && github.event_name == 'workflow_dispatch' && "
                       "github.event.inputs.indium_dry_run == 'true' && "
                       "needs.toolchain.result == 'success')")
    assert job["permissions"] == {"contents": "write"}
    assert job["concurrency"]["cancel-in-progress"] is False
    assert job["steps"][0]["with"] == {"fetch-depth": 0, "persist-credentials": False}
    steps = {s.get("name"): s for s in job["steps"]}
    order = [s.get("name") for s in job["steps"]][-5:]
    assert order == ["Build the builder image's release", "Fetch it and boot it as a fleet host does",
                     "Upload the boot's log, manifest and SHA256SUMS",
                     "Check the release against the booted build", "Make the draft release"]
    build, boot, _, check, publish = (steps[n] for n in order)
    assert build["run"].startswith("make -C projects/indium builder-release ")
    assert build["env"]["RELEASE_DEV"] == "${{ startsWith(github.ref, 'refs/tags/indium-v') && '0' || '1' }}"
    # The sums are kept only once the boot passed.
    lines = boot["run"].splitlines()
    assert "projects/indium/tools/test_gold_boot.sh" in lines[-2]
    assert lines[-1] == 'cp "$RUNNER_TEMP"/indium-dist/builder/indium-*/SHA256SUMS "$RUNNER_TEMP/booted-sums"'
    script = "bash .github/scripts/publish_indium_release.sh "
    tail = ' "$RUNNER_TEMP"/indium-dist/builder/indium-* "$RUNNER_TEMP/booted-sums"'
    assert check["run"] == script + "check" + tail and "if" not in check
    assert publish["run"] == script + 'publish "$GITHUB_REF_NAME"' + tail
    assert publish["if"] == "github.event_name == 'push'"
    assert [n for n, s in steps.items() if "github.token" in str(s)] == [order[4]]


# --- the boot shards' hand-off (scripts/boot-handoff.sh) --------------------

BOOT_HANDOFF = PKG_DIR / "scripts" / "boot-handoff.sh"


@pytest.mark.integration
def test_boot_handoff_is_shellcheck_clean():
    r = subprocess.run([shellcheck_tool.shellcheck(), "-x", str(BOOT_HANDOFF)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                        "PATH": "/usr/bin:/bin"})


def _handoff(repo: Path, cmd: str, out: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(BOOT_HANDOFF), cmd, str(out)], cwd=repo,
                          capture_output=True, text=True, timeout=60)


@pytest.mark.integration
def test_boot_handoff_packs_the_build_and_catches_a_rebuilt_image(tmp_path):
    """`pack` takes every ignored file the build wrote but the compile caches
    and the boot logs; `check` fails once a file in out/ is newer than the
    unpack, which is what a boot that rebuilt the image leaves."""
    repo = tmp_path / "rz"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / ".gitignore").write_text("build/\nout/\n.ritz-cache*/\n__pycache__/\n")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-qm", "init")
    for rel in ("out/ritz1/debug/MANIFEST", "projects/fakelan/build/debug/fakelan",
                "projects/ritz/ritz1/build/ritz1", "projects/x/.ritz-cache/obj",
                "projects/x/__pycache__/m.pyc", "projects/harland/build/boot-logs/a.log",
                "projects/harland/build/debug/harland.elf"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(rel)
    out = tmp_path / "handoff"
    r = _handoff(repo, "pack", out)
    assert r.returncode == 0, r.stderr
    listed = subprocess.run(["tar", "-tf", str(out / "build.tar.zst"), "-I", "zstd"],
                            capture_output=True, text=True, check=True).stdout.split()
    files = sorted(f for f in listed if not f.endswith("/"))
    assert files == ["out/ritz1/debug/MANIFEST", "projects/fakelan/build/debug/fakelan",
                     "projects/harland/build/debug/harland.elf",
                     "projects/ritz/ritz1/build/ritz1"], files

    r = _handoff(repo, "check", out)
    assert r.returncode == 1 and "was the build unpacked?" in r.stderr
    (out / "unpacked.stamp").touch()
    old = (out / "unpacked.stamp").stat().st_mtime - 10
    for f in (repo / "out").rglob("*"):
        os.utime(f, (old, old))
    r = _handoff(repo, "check", out)
    assert r.returncode == 0, r.stderr
    (repo / "out/ritz1/debug/harland.elf").write_text("rebuilt")
    r = _handoff(repo, "check", out)
    assert r.returncode == 1 and "out/ritz1/debug/harland.elf" in r.stderr, r.stderr


@pytest.mark.integration
def test_boot_handoff_unpack_leaves_no_output_newer_than_another(tmp_path):
    """`unpack` gives every file it lays down one mtime, newer than the
    checkout's sources. Stamped as each lands, a stamp the archive holds
    after the files it stamps (ritz1/build/seed.stamp after lexer.ll) is
    newer than them, and the shard's first `./rz` rebuilds ritz1 from its
    build directory: when the handed-over ritz1 is a published one, the
    rebuild has other bytes, and every kernel and package object recorded
    against it is stale."""
    build = "projects/ritz/ritz1/build"
    repo = tmp_path / "rz"
    (repo / build).mkdir(parents=True)
    _git(repo, "init", "-q")
    (repo / ".gitignore").write_text("build/\nout/\n")
    (repo / "projects/ritz/ritz1/Makefile").write_text(
        "build/lexer.ll: lexer.ritz build/seed.stamp\n\tcp lexer.ritz $@\n")
    (repo / "projects/ritz/ritz1/lexer.ritz").write_text("fn lex()\n")
    os_out = repo / "projects/harland/tools/os_out.sh"
    os_out.parent.mkdir(parents=True)
    os_out.write_text("os_out_require() { :; }\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "init")
    (repo / "out/ritz1/debug").mkdir(parents=True)
    (repo / "out/ritz1/debug/MANIFEST").write_text("tree")
    (repo / build / "lexer.ll").write_text("fn lex()\n")
    # Between the two in archive order, long enough to unpack that the
    # clock moves on while it lands.
    (repo / build / "ritz1_bootstrap").write_bytes(os.urandom(1 << 24))
    (repo / build / "seed.stamp").write_text("ritz0\n")
    out = tmp_path / "handoff"
    assert _handoff(repo, "pack", out).returncode == 0
    for rel in (build, "out"):
        shutil.rmtree(repo / rel)

    r = _handoff(repo, "unpack", out)
    assert r.returncode == 0, r.stderr
    unpacked = {(repo / build / f).stat().st_mtime_ns
                for f in ("lexer.ll", "ritz1_bootstrap", "seed.stamp")}
    assert len(unpacked) == 1, unpacked
    assert unpacked.pop() > (repo / "projects/ritz/ritz1/lexer.ritz").stat().st_mtime_ns
    q = subprocess.run(["make", "-q", "-C", str(repo / "projects/ritz/ritz1"), "build/lexer.ll"],
                       capture_output=True, text=True, check=False)
    assert q.returncode == 0, "make would rebuild a handed-over output"
    r = _handoff(repo, "check", out)
    assert r.returncode == 0, r.stderr
