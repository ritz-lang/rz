#!/usr/bin/env python3
"""ci_local.py -- run exactly what .github/workflows/main.yml runs, locally.

AGAST #1363.

The problem this solves is not "typing six commands is tedious". It is that a
remembered list of gate commands drifts from CI, and every drift is a green
tick asserting less than you think:

  * `./regression.sh` instead of `scripts/regression.sh` exits 127 -- the shell
    saying the file does not exist -- which reads like a test suite complaining
    about something pre-existing. Caught only because 127 is a wrong-looking
    number for a test suite.
  * `make -C projects/ritz ...` from inside projects/ritz/ritz0 exits 2 for the
    same reason. Hit twice in one session.
  * Steps declare a `working-directory` AFTER their `run:` block, so reading
    the YAML with `grep -A 6` misses it and invites a confident wrong claim
    about what CI actually executes (see #1363's own retraction).

So this does NOT restate the commands. It PARSES main.yml and executes the
`run:` steps it finds, in declaration order, in each step's declared
`working-directory`. A step added to CI is picked up here with no edit; a
command edited in CI changes here too. There is no second list to rot.

Usage
-----

    python3 tools/ci_local.py --list              # what CI declares
    python3 tools/ci_local.py                     # run the bootstrap jobs
    python3 tools/ci_local.py --job build-all
    python3 tools/ci_local.py --job ritz0-os          # and the toolchain job
    python3 tools/ci_local.py --job build-all --job test-all \
        --job tools-tests --job toolchain ... \
        --parallel                                # the room gate, concurrently
                                                  # (one checkout per job)
    python3 tools/ci_local.py --jobs              # every job

The bootstrap jobs (BOOTSTRAP_JOBS) are the default because they are the
compiler gate -- doc examples, harness self-tests, ritz0 unit tests, the
bootstrap chain, the regression matrix and the differential corpus. They are
what a compiler change must not break. `tools-tests` is its own job because
the tools/ suite was the bootstrap chain's largest step and depends on none
of it (AGAST #5409).

`needs:` (AGAST #5901). The bootstrap chain is a `toolchain` job, which
builds ritz1_bootstrap + ritz1 and packs the build into a hand-off directory
(scripts/toolchain-handoff.sh), and jobs that `needs: toolchain` and seed
it. A selected job brings the jobs it needs, as on GitHub; the sequential
runner runs a job after them, and neither runner starts a job whose need did
not pass. The run makes one hand-off directory ($RZ_TOOLCHAIN_HANDOFF),
shared by every job's checkout, unless the caller names one.

Environment-setup steps are skipped by default: they are the runner's job, and
running them locally would rewrite the developer's machine or venv. Python,
the toolchain and the pip installs live in the .github/actions/setup action,
a `uses:` step, so they never run here; the `run:` steps named "Install test
tools ..." are skipped unless `--with-setup` is given. Skipped steps are PRINTED, not silently
dropped -- a runner that quietly omits work is the thing this file exists to
prevent.

Skipping setup must not skip its EFFECT on the environment (AGAST #1907).
Each step runs with the workflow/job/step `env:` CI gives it (RITZ_VERIFY_IR=1),
and, after the .github/actions/setup step, with /usr/lib/llvm-$CLANG_VERSION/bin
prepended to PATH as that action does -- without it `opt`/`llvm-as` are absent,
verifier tests skip, and the gate passes what CI fails. A missing bindir fails
the step rather than running on with whatever toolchain happens to be there.

Every step prints `[<step>] START <iso>` and `[<step>] END <iso> <secs>s rc=<n>`,
and the run ends with a timing table (AGAST #1802): before this, every gate
baseline had to be reconstructed from log timestamps.

`--fail-fast` stops at the first failing step and names the steps it did not
run. The gate runner (`run-gate.sh`) turns it on, so a broken ritz1 costs
minutes rather than the whole gate. Without it every step runs, matching CI's
per-step reporting.

`--parallel` runs each selected job in its own process group, concurrently,
instead of one after another (AGAST #5057). GitHub runs the jobs in parallel,
so the gate's wall time should be its slowest chain of jobs, not their sum.
A job starts once every job it needs has passed; the jobs that wait on one
job start together (AGAST #5901). Each job started gets a share of the gate's
-j (RZ_GATE_JOBS, else the CPUs, divided by the jobs then running) under
every knob a tool reads, and the host's boot pool is split between the jobs
that boot, so concurrent jobs do not each size themselves for the whole host.
The knobs are fixed when a job starts; its jobs file (JOBS_FILE_ENV) is
rewritten with its share as the other jobs start and exit, for a tool that
can widen as it runs (rz's package sweeps). `--fail-fast`
works across groups: a failing step in one job's group SIGTERMs the others.
Each job's output goes to its own log section (the `[<step>] END <iso> <secs>s`
lines stay), and the run ends with the concurrent wall time. The caller is
responsible for selecting independent jobs; the gate runner selects build-all,
test-all, tools-tests and bootstrap (the tools/ suite is its own job so its
~266 s is not a serial step of the bootstrap chain, AGAST #5409).

`--skip <step name>` (repeatable, exact name) leaves a step out; the gate
runner skips "Smoke" because it has just run `make smoke` itself (AGAST #1897).
A name that matches no step in the selected job(s) exits 2 before anything
runs, so a renamed step cannot quietly turn the skip into a no-op. Skipped
steps are listed in the summary.

`--tier {spec,train,release}` (AGAST #5061) chooses the gate tier. `train`, the
default, skips the release-only steps -- the ones whose `if:` condition runs
them only on a tag (or a release dispatch): the full ritz0 unit suite, the
ritz0/key seed cross-check (AGAST #5073) and the bootstrap from the tree's
release seed (AGAST #5074). The ritz0 unit suite's likely-first pre-pass still runs, so
a train gate still gets fast ritz0 feedback on the changed files. `release`
runs every step, the exhaustive suite a tag or release requires. `spec`, a
room's fast gate, also skips the regression-only steps, whose `if:` carries
SPEC_MARKER (the E2E and feature boots, the differentials, the parity
sweeps), and its package sweep runs each package's spec-listed tests
(`rz test --all --tier spec`); the regression tier still gates every train.
Every step sees its tier in RZ_GATE_TIER.

`--job` is repeatable; the selected jobs run in workflow order, each after the
jobs it needs. The gate runner runs build-all, test-all, tools-tests and the
bootstrap jobs. The bootstrap jobs alone are the
compiler gate, but a compiler change can break an ecosystem package -- #2124
broke angelo, gated green, and turned main's build-all red for nine runs
(AGAST #2141). test-all (`./rz test --all`, one `PKG <VERDICT> <id>` line per
package) followed for the same reason: a package test break showed up only in
CI after the push to main (AGAST #3969).

Likely failures first (AGAST #3456, LARB review/5 tooling F4). The ritz0
pytest step starts ~6 minutes into a gate, so the 10 of 18 red gates that
failed there reported 550-674 s in. When the selected jobs include that step,
ci_local first runs the step it needs ("Build ritz1_bootstrap + ritz1", or in a
job that needs the toolchain job, the step that seeds its build), then
the pytest step's own command on the files tools/likely_tests.py picks (the
test files the last commits changed), with --maxfail=1, as the step "ritz0
unit tests (likely failures first)". The full step then --ignore's those
files, so a green gate runs every test once. Both go through PYTEST_ADDOPTS,
so the command and its flags stay main.yml's. The pre-pass's cost report is
checked per file only (RITZ_TEST_BUDGET_PARTIAL) and folded into the full
step's (RITZ_COST_REPORT_INCLUDE), which is checked whole. `--no-likely-first`
runs the steps exactly as declared.

The pre-pass's start-up and tail (AGAST #3623). Its files go to pytest as
`--only-file=` (ritz0/only_files.py), not as file arguments: pytest re-walks
ritz0/ once per file argument, ~8 s of every worker's collection for 60 files.
And they are handed out costliest first: the full step's cost report is kept
at ~/.cache/ritz/pytest-file-cost.json ($RITZ_TEST_COST_HISTORY), and the next
gate on the host orders its pre-pass by it, so a file of 13 s tests is not the
tail seven idle workers wait on. No history (CI, a new host) keeps the
selection's order.

Diff-scoped steps (AGAST #4027, Aaron 2026-11-18; #4206, #5060). `--diff-base <rev>`
asks tools/ritz0_scope.py whether anything changed since <rev> can reach the
"ritz0 unit tests" step, the longest in every gate, and each of the two
regression steps ("Regression harness self-tests", "Differential corpus
regression ..."), whose inputs are a measured part of projects/ritz. It also
judges the harland boots as one group (~22 "Boot ..." steps in build-all and
bootstrap): a change that can reach the OS, ritzlib, a compiler or a boot
step's own driver script runs them, and anything else (docs, tools, a non-OS library) skips them. If nothing can
reach a step (docs, .claude, ...: an allowlist; unknown means run), the step
(and the ritz0 step's likely-first pre-pass) is skipped with `SKIPPED <step>:
no change under <inputs> (base <sha7>)` and listed in the summary; otherwise
the line says which path may reach it. The gate runner passes its base (a room's merge-base with origin/main,
a train's BASE). No --diff-base, as on CI, runs everything.

The compiler steps (AGAST #5903, #6104, COMPILER_STEPS: the ritz0 and ritz1
unit suites, the enum-layout and three-way differentials, `make matrix-full`,
rz's parity with rz0 under ritz0, and ritz0's OS image, its Tier-1 boot and
its packages' suites under ritz0)
prove the compilers, which a change that leaves ritz1's build closure
byte-identical cannot move.
`--compiler-gate auto`, the default, with a `--diff-base` asks
tools/compiler_closure.py and, when the closure key at HEAD equals the
base's, skips them, printing both keys and a `SKIPPED <step>` line each.
ritz1's build, the package sweep under ritz1, ritzlib's tests, the OS image
(one, built by ritz1, AGAST #6107) and its boots still run.  `run`
(RZ_GATE_COMPILER=1), or no base, keeps them.

The proven-closure ledger (AGAST #6776, tools/compiler_ledger.py).  A
train's base is main, so once a train holds a compiler car every gate of it
would re-prove the same closure.  With `--ledger` (run-gate.sh passes it)
a gate records each compiler step that passed at HEAD's closure key, and
`auto` skips a step whose key is already proven, printing `SKIPPED <step>:
compiler closure <K> proven at <sha7> (<date>)`.  A failed step is not
recorded; a step that passed beside it is.  When every compiler step keyed
by the closure is proven the gate records the key itself, which smoke-plan.sh
and train.sh read (`compiler_closure.py --proven`).  ritz0's OS image and
its boot are keyed by ritz0's own sources (compiler_closure.ritz0_key): a
ritz1 or ritzlib change does not run them.  `run` reads no ledger.

The package sweep and the test corpora (AGAST #7359, tools/gate_scope.py).
A train or spec gate with a `--diff-base` and `--compiler-gate auto`
sweeps only the packages its diff reaches and those that read them: the
"Test workspace" step gets them as RZ_GATE_PACKAGES (`rz test --all
--only`), and a diff that reaches none skips the step.  A change that may
reach every package (the compiler, ritzlib, the build system, rz, the
workflow, an unknown path) sweeps them all, as do a release gate, `run`
and no base.  On a changed closure whose every moved path is a compiler
test corpus (gate_scope.TEST_READERS), the compiler steps that read none
of them are skipped, each with a `SKIPPED <step>: only the compiler's test
corpora changed` line; the measured read sets above still keep a step
they say is reached.  When the boots' read set is reached, each boot runs
only for what its main.yml step declares it consumes (BOOT_PACKAGES over
the workflow's BOOT_BASE_PACKAGES, with their dependencies) or for one of
its own driver scripts; a path outside the packages (the compiler,
ritzlib, the workflow, the root) runs them all, as do a release gate and
`run`.

The boots also run as one pool (AGAST #5063): each writes its own KEEP_WORK
directory under the boot-logs root, and tools/boot_pool.py sizes the width
from /dev/kvm, the CPU count and the cgroup's memory headroom (width 1
without KVM, exactly the old serial run). A boot step's `timeout-minutes` is
enforced, so a stalled OVMF/QEMU guest ends as rc 124, not a hang. When
`--diff-base` says the boots' read set is reachable, they run right after the
steps that build their image, before the rest of their job (AGAST #5064):
a change that breaks a boot goes red early instead of after the suite.  A
step whose `env:` sets GATE_QUIET runs last, once every other job has exited;
one that names a package test in GATE_QUIET_TEST takes it out of the sweep.

`--shard-plan N` runs nothing: it prints the jobs this run would select as
at most N sets for N hosts, balanced by each job's recorded cost
(tools/job_costs.toml), as a JSON manifest whose format tools/shard_plan.py
documents (AGAST #5644).  Jobs are never split.

`--results PATH` writes each selected job's verdict as JSON when the run
ends (`RESULTS_FORMAT`): `{"format": 1, "rc": <exit>, "jobs": {<job>:
"pass"|"fail"|"setup"|"budget"|"not-run"}}`.  A sharded gate
(tools/shard_gate.py) runs each shard with it and aggregates the files; a
job missing from one, or a missing file, is a job with no verdict.

Exit code: 0 only if every step it ran exited 0. A step that exits 3
(EXIT_SETUP: `rz build --all` saying a toolchain binary is missing, e.g.
lld-link, or the harland boot missing QEMU/OVMF/GRUB-EFI, AGAST #1845)
is a SETUP ERROR -- unless the step runs pytest, whose 3 is INTERNALERROR
(a crashed session) and counts as a failure (AGAST #3624). A SETUP ERROR
does not trip --fail-fast, and if every failure was one the run exits 3 -- not 0 (nothing was verified) and not 1 (nothing
regressed). Any other failure exits 1.

A step that runs tools/check_test_budget.py and exits EXIT_BUDGET (6) is a
BUDGET result: its tests passed and only the CPU cap was exceeded (AGAST
#5391). Like a SETUP ERROR it does not trip --fail-fast -- a red budget must
not cancel the ritz1/bootstrap correctness steps -- and a run whose only
non-passing steps were budget results exits 6, so a caller can tell it from a
regression (1) and from "nothing was verified" (3).

QEMU starts.  A boot step's row in the timing table ends in `qemu: N starts,
S s`, and the table in `boot stage: N QEMU starts, S QEMU-seconds, W s wall`:
the guests every boot step started, their lifetimes summed, and the time from
a job's first guest to its last one's end (tools/qemu_log.py).

Wall budgets.  After its timing table the run prints `wall
budget: <n> breach(es)`, then one line per gate job (`--parallel`, each
job's `job wall:` line) and boot over its ceiling in tools/boot_costs.toml,
normalised by the run's CPU factor and RZ_TEST_BUDGET_SCALE
(tools/boot_costs.py).  Like the CPU budget it is never a correctness
failure: it stops nothing, and a run whose only verdict is a breach exits
EXIT_WALL_BUDGET (7).  `boot_costs.py check <gate log>` reads a recorded
gate the same way.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boot_costs
import boot_pool
import compiler_closure
import compiler_ledger
import gate_scope
import likely_tests
import qemu_log
import ritz0_scope
import shard_plan

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "main.yml"

# Steps that configure the runner rather than test the code. Matched on the
# step's `name`, case-insensitively, as a substring.
SETUP_STEP_MARKERS = ("install toolchain", "install ritz0 dependencies", "install test tools")

# the bootstrap chain, which was one serial `bootstrap` job.
# `toolchain` builds ritz1_bootstrap + ritz1 and hands the build on; the
# others `needs: toolchain` and run side by side.  The default selection;
# run-gate.sh drops all but `toolchain` when no change can reach the compiler
# (build-all and test-all need it too).
BOOTSTRAP_JOBS = ("toolchain", "compiler-suites", "selfhosted-build",
                  "ritz0-os")
DEFAULT_JOBS = BOOTSTRAP_JOBS
# rz's parity with rz0: its own job, beside test-all's package sweep rather
# than after it.
RZ_PARITY_JOB = "rz-parity"
# Every job a room or train gate runs (run-gate.sh's TOOLCHAIN_JOBS).
GATE_JOBS = ("build-all", "test-all", "tools-tests", RZ_PARITY_JOB, *BOOTSTRAP_JOBS)
# The gate jobs whose main.yml `if:` carries RELEASE_MARKER: GitHub runs them
# only in the release tier, and run-gate.sh adds them only to a release-tier
# gate.  ritz0-os builds the OS a second time, with ritz0.
RELEASE_JOBS = ("ritz0-os",)

# The directory the toolchain job packs its build into and the jobs that need
# it seed from (scripts/toolchain-handoff.sh).  CI's is under RUNNER_TEMP,
# carried between runners as an artifact; ci_local makes one for the run,
# shared by every job's checkout, unless the caller names one.
HANDOFF_ENV = "RZ_TOOLCHAIN_HANDOFF"
HANDOFF_SEED_STEP = "Seed the toolchain job's build"

# the job that builds ritz1_bootstrap, ritz1 and the native rz,
# the gate's one build of each, and the line each build prints (ritz1's
# Makefile, the `./rz` wrapper).  Any other job's log that prints one built
# what the hand-off should have given it.
TOOLCHAIN_JOB = "toolchain"
COMPILER_BUILD_MARKERS = (
    ("=== Linking ritz1_bootstrap ===", "ritz1_bootstrap"),
    ("=== Linking self-hosted ritz1 ===", "ritz1"),
    ("rz: building native rz ", "the native rz"),
)

# The line projects/indium/tools/build_os.sh prints before it builds an OS
# image, then the compiler, and the job that builds each compiler's image.
OS_BUILD_MARKER = "=== Building the OS layer with "
OS_BUILD_JOBS = {"ritz1": "build-all", "ritz0": "ritz0-os"}

# The names a gate's parallelism reaches each tool under (run-gate.sh).
# --parallel sets each to a running job's share.
SHARE_KNOBS = ("RZ_GATE_JOBS", "RITZ1_JOBS", "PYTEST_J", "RATCHETS_J",
               "REGRESSION_JOBS")

# Tiers.  The train gate runs the `train` tier: fast iteration
# that skips the release-only steps -- the full ritz0 unit suite (its
# likely-first pre-pass still runs), the seed cross-check and
# the release-seeded bootstrap.
# `--tier release` runs every step, the exhaustive suite a tag or release requires.
# `--tier spec`, a room's fast gate, is the train tier minus the
# regression-only steps: the specs' happy-day cases, and each package's
# spec-listed tests (`rz test --all --tier spec`).  Each tier runs every step
# of the one before it in this tuple.
TIERS = ("spec", "train", "release")
DEFAULT_TIER = "train"

# The tier a step runs in, in its environment: main.yml's Test workspace reads
# it to ask rz for the spec-listed tests.  CI sets it from the dispatch input;
# ci_local sets it from --tier on every step, over the workflow's expression.
TIER_ENV = "RZ_GATE_TIER"

# The packages a spec-tier gate runs in full, comma-separated, as `rz test
# --full` takes them: every package the diff since --diff-base touched
# (touched_packages).  Unset when there is no base, and then the sweep runs
# every package in full: a spec gate never vouches for code it did not test.
SPEC_FULL_ENV = "RZ_SPEC_FULL"

# The packages a train or spec gate's sweep runs, comma-separated, as `rz
# test --all --only` takes them (tools/gate_scope.py): what the diff since
# --diff-base touched and what reads it.  Unset, the sweep runs every
# package: no base, a release gate, `--compiler-gate run`, or a change that
# gates every package.  An empty scope skips the sweep step.
PACKAGES_ENV = "RZ_GATE_PACKAGES"
SWEEP_STEP = "Test workspace"

# A step whose `if:` contains this string is release-only: it runs on a tag
# (or a release dispatch), never on a main push or in the train gate.  The
# `if:` is main.yml's single declaration of the tier; ci_local reads it rather
# than restating the step names.
RELEASE_MARKER = "github.ref_type == 'tag'"

# A step whose `if:` contains this string is regression-only: the
# spec tier leaves it out.  It is a GitHub expression too, so a `tier: spec`
# dispatch of main.yml skips the same steps the spec gate does.
SPEC_MARKER = "github.event.inputs.tier != 'spec'"

# The compiler steps: what proves ritz0, ritz1_bootstrap
# and ritz1 themselves, and the parity runs under ritz0.  A gate that knows
# its base runs them only when a change moves ritz1's build closure
# (tools/compiler_closure.py); ritz1's build, the package sweep under ritz1,
# ritzlib's tests, the gate's OS image and its boots run every time.  The
# workflow's exact names: a test pins each to a gate step.
RZ_PARITY_STEP = "rz parity with rz0 (ritz0)"
# The ritz0 OS image, its boot and the suites of the packages it holds,
# under ritz0: the gate's one image is ritz1's, built in build-all; ritz0's
# is parity, built in ritz0-os.  Keyed by ritz0's own sources.
RITZ0_OS_STEPS = (
    "Build the OS image (ritz0)",
    "Boot harland built by ritz0 (native + GRUB-EFI, init Tier-1 suite)",
    "OS package suites (ritz0)",
)
COMPILER_STEPS = (
    "ritz0 unit tests",
    "ritz1 unit suites",
    "Enum layout differential (ritz0 vs ritz1)",
    "Bootstrap chain + regression matrix",
    "Differential corpus regression (ritz0 vs ritz1_bootstrap vs self-hosted)",
    RZ_PARITY_STEP,
    *RITZ0_OS_STEPS,
)

# A compiler step's own inputs outside the compiler closure: a change under
# one keeps the step on an unchanged closure.  rz's parity step compares rz
# (projects/rz) with rz0, its Python bootstrap, and the `./rz` dispatcher
# that routes between them.  A path ending "/" is a directory.
COMPILER_STEP_READS = {
    RZ_PARITY_STEP: ("projects/rz/", "rz", "rz0", "tools/rz-routes"),
}

# `--compiler-gate`: `auto` skips COMPILER_STEPS on an unchanged closure,
# `run` keeps them (run-gate.sh passes it for RZ_GATE_COMPILER=1, a train of
# compiler cars for KIND=compiler).  With no base, `auto` keeps them too.
COMPILER_GATE_MODES = ("auto", "run")
COMPILER_GATE_DEFAULT = "auto"

# The repo whose ledger `--ledger` reads and writes (tools/compiler_ledger.py);
# None is REPO_ROOT.  The tests point it at a scratch repo.
LEDGER_REPO: Path | None = None

# main.yml's toolchain job output that carries the same verdict on CI, which
# each compiler step's `if:` reads.
CI_COMPILER_GATE_OUTPUT = "compiler-gate"

# A step's exit code for "a toolchain binary is missing" -- rz's and
# build.py's EXIT_SETUP.
EXIT_SETUP = 3

# A step's exit code for "the tests passed, the CPU budget did not" --
# tools/check_test_budget.py's EXIT_BUDGET.  Distinct from a
# failed test so the gate can keep its correctness steps running and report
# the two separately.
EXIT_BUDGET = 6

# A run whose only verdict is a wall breach: every step passed,
# a gate job or a boot took longer than its ceiling.
EXIT_WALL_BUDGET = boot_costs.EXIT_WALL_BUDGET

# --results' JSON format (the module docstring), and the verdicts a job can
# have in it, worst first: a job's verdict is the worst its lines earn.
RESULTS_FORMAT = 1
JOB_VERDICTS = ("fail", "not-run", "setup", "budget", "pass")

# How long a --parallel --fail-fast run waits for the other jobs to die after
# SIGTERM before escalating to SIGKILL.  A job child can miss a
# SIGTERM that lands before it has reset its signal dispositions, when it
# inherited an ignored SIGTERM from its caller -- the group lives on and its
# step runs to completion.  SIGKILL cannot be caught, so escalating is what
# makes the cancellation deterministic.  This is a bound on the kill path,
# never on a step's own sleep.
KILL_GRACE_S = 5.0

# pytest exits 3 too, for INTERNALERROR (a conftest or plugin crash), and a
# step that runs it directly (`pytest ... | tee` under pipefail) passes that
# straight through. Such a step's 3 is a crash, never a missing tool.
# Matched on the command text, comments included: a false
# match only makes a setup error count as a failure, the safe direction.
# `make` steps need no rule: make turns a recipe's 3 into its own 2.
PYTEST_COMMAND = re.compile(r"\bpytest\b")

# The budget checker's command, for the same reason: only a step that runs it
# can produce its EXIT_BUDGET as a budget result rather than a stray code.
BUDGET_COMMAND = re.compile(r"\bcheck_test_budget\.py\b")

# The composite setup action, which pins clang (one action for
# every job). It is a `uses:` step, so it has no command to run --
# but its effect matters: it prepends the versioned LLVM bindir to PATH, which
# is what puts `opt`/`llvm-as` there. Steps after it in the same job get that
# PATH here too. Matched exactly: `actions/setup-python@v5`
# contains "actions/setup" too.
TOOLCHAIN_ACTION = "./.github/actions/setup"
LLVM_BINDIR = "/usr/lib/llvm-{version}/bin"

# the step whose likely-failing files run first, the step that
# builds what they need, and the name the pre-pass reports under.
PYTEST_STEP = "ritz0 unit tests"
PYTEST_PREREQ = "Build ritz1_bootstrap + ritz1"
PREPASS_SUFFIX = " (likely failures first)"
_COST_REPORT = re.compile(r"--cost-report=(\S+)")

_EXPR = re.compile(r"\$\{\{\s*env\.(\w+)\s*\}\}")


# The boot shards.  On GitHub the boots are not build-all's
# steps: build-all builds the workspace and the OS image once and hands them
# over, and the BOOT_SHARD_JOB matrix runs the boots side by side, a share
# each (boot_costs.py shard, longest first).  A runner cannot widen, a job
# matrix can.  Locally the host's one boot pool already runs them side by
# side, so load_steps folds the shard job back into BOOT_STAGE_JOB: its boots
# and setup steps follow build-all's own, in declared order, and the gate
# runs the steps it ran before the split, in the same order.
BOOT_SHARD_JOB = "boots"
BOOT_STAGE_JOB = "build-all"
# The step id of the shard's plan, whose `boots` output names its share.
BOOT_SHARD_PLAN_ID = "shard"
# A shard's boot runs when its share names its id (GitHub's step-id rule:
# a letter or `_`, then letters, digits, `-` and `_`): the `if:` starts with
# this clause, then `&& (<the boot's own condition>)` when it has one.
_SHARD_IF = re.compile(
    r"^contains\(steps\." + BOOT_SHARD_PLAN_ID + r"\.outputs\.boots, ' ([A-Za-z_][A-Za-z0-9_-]*) '\)"
    r"(?: && \((?P<own>.*)\))?$", re.S)
# The hand-off between build-all and the shards: GitHub's plumbing, which a
# local gate, booting in build-all's own tree, has no use for.
BOOT_SHARD_PLUMBING = (
    "Hand the build to the boot shards",
    "Upload the build for the boot shards",
    "Download build-all's build",
    "Unpack build-all's build",
    "Plan this shard's boots",
    "The OS image is build-all's (no boot rebuilt it)",
)


def is_boot_step(name: str) -> bool:
    """Whether a step boots the OS (AGAST #5060): every `Boot ...` step in
    main.yml's build-all and bootstrap jobs, ~22 of them, judged as one group
    by tools/ritz0_scope.py's BOOTS read set.  "Bootstrap chain + regression
    matrix" is the compiler bootstrap, not a boot: it starts "Bootstrap", no
    trailing space."""
    return name.startswith("Boot ")


# A step whose `env:` sets this is judged on time, so the rest of the gate
# beside it fails it: it runs last in its job, by itself, and under
# --parallel once every other job has exited.  GitHub gives a shard a runner
# of its own and ignores it.
QUIET_ENV = "GATE_QUIET"
# The file `_run_jobs_parallel` makes for a job once no other job is running.
QUIET_FILE_ENV = "RZ_GATE_QUIET_FILE"


# The test file a quiet step runs, `<package>/test/<file>.ritz`: a package test
# judged on time.  A run that runs the step tells the sweep to leave the file
# out, through EXCEPT_ENV (`rz test --all --except`).
QUIET_TEST_ENV = "GATE_QUIET_TEST"
EXCEPT_ENV = "RZ_GATE_EXCEPT"


def is_quiet(step: Step) -> bool:
    """Whether `step` must have the host to itself."""
    return step.env.get(QUIET_ENV) == "1"


def except_quiet_tests(steps: list[Step], selected: list[str], skip: list[str],
                       tier: str) -> None:
    """Tell the sweep to leave out the tests this run's own quiet steps run.
    One whose step is not selected, or is skipped, stays in the sweep, so no
    run drops it."""
    tests = [s.env[QUIET_TEST_ENV] for s in steps
             if is_quiet(s) and QUIET_TEST_ENV in s.env and s.job in selected
             and s.name not in skip and not tier_skips(s, tier)]
    for s in steps:
        if tests and s.name == SWEEP_STEP:
            s.env[EXCEPT_ENV] = ",".join(tests)


def wait_for_quiet(step: Step) -> None:
    """Wait until no other job of this gate runs beside `step`.  A job run on
    its own has no quiet file and nothing to wait for."""
    path = os.environ.get(QUIET_FILE_ENV)
    if not path:
        return
    t0 = time.monotonic()
    while not Path(path).exists():
        time.sleep(0.1)
    print(f"[ci-local] {step.name}: the host is quiet after "
          f"{time.monotonic() - t0:.0f}s", flush=True)


class Step:
    def __init__(self, job: str, name: str, run: str, workdir: str,
                 env: dict[str, str] | None = None,
                 llvm_bindir: str | None = None,
                 if_: str | None = None,
                 timeout_s: float | None = None,
                 shard_id: str | None = None):
        self.job = job
        self.name = name
        self.run = run
        self.workdir = workdir
        # workflow < job < step `env:`, merged as Actions merges them.
        self.env = dict(env or {})
        # The pinned toolchain's bindir, if the setup action ran
        # earlier in this job; prepended to PATH when the step runs.
        self.llvm_bindir = llvm_bindir
        # The step's `if:` condition, read to tell the tier apart.
        self.if_ = if_ or ""
        # The workflow's `timeout-minutes`, in seconds.  A boot
        # run through the pool enforces it, so a stalled QEMU/OVMF guest is a
        # timeout result, not a hang; other steps keep today's behaviour.
        self.timeout_s = timeout_s
        # A boot shard's step id (BOOT_SHARD_JOB), which its shard's plan
        # names when the boot is that shard's; None for every other step.
        self.shard_id = shard_id

    @property
    def is_setup(self) -> bool:
        low = self.name.lower()
        return any(m in low for m in SETUP_STEP_MARKERS)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Step({self.job}/{self.name!r} in {self.workdir})"


def is_release_only(step: Step) -> bool:
    """Whether `step` runs only in the `release` tier (AGAST #5061).

    main.yml declares it once, in the step's `if:` condition: a release-only
    step runs on a tag (or a release dispatch), never on a main push or in the
    train gate.  ci_local reads that condition rather than restating the names.
    """
    return RELEASE_MARKER in (step.if_ or "")


def is_regression_only(step: Step) -> bool:
    """Whether the spec tier leaves `step` out: main.yml marks
    it with SPEC_MARKER in its `if:`, as it marks a release-only step."""
    return SPEC_MARKER in (step.if_ or "")


def tier_skips(step: Step, tier: str) -> bool:
    """Whether a gate of `tier` leaves `step` out.  Release runs every step;
    train skips the release-only ones; spec skips those and the
    regression-only ones too."""
    if tier == "release":
        return False
    return is_release_only(step) or (tier == "spec" and is_regression_only(step))


def touched_packages(repo: Path, diff_base: str) -> list[str]:
    """The packages, as paths under projects/ (`rz test --all`'s names), that
    hold a file the work tree changed since `diff_base`: every directory
    above the changed path with a ritz.toml, a nested package and the ones
    around it, as smoke-plan.sh's pkg: targets name them.  A path in no
    package names none."""
    projects = repo / "projects"
    out: set[str] = set()
    for _, path in ritz0_scope.changes(repo, diff_base):
        d = (repo / path).parent
        while d != projects and projects in d.parents:
            if (d / "ritz.toml").is_file() or (not d.exists() and _was_package(repo, diff_base, d)):
                out.add(d.relative_to(projects).as_posix())
            d = d.parent
    return sorted(out)


def package_scope(diff_base: str | None, tier: str,
                  mode: str) -> gate_scope.Scope | None:
    """The package sweep's scope (tools/gate_scope.py), or None when this
    gate sweeps every package whatever its diff: no base, the release
    tier, or `--compiler-gate run` (RZ_GATE_COMPILER=1, the full gate by
    hand)."""
    if not diff_base or tier == "release" or mode != COMPILER_GATE_DEFAULT:
        return None
    return gate_scope.plan(REPO_ROOT, diff_base)


def apply_package_scope(steps: list[Step], scope: gate_scope.Scope) -> list[str]:
    """Hand `scope` to every step as PACKAGES_ENV; return the steps it
    leaves out (the sweep, when it names no package)."""
    if scope.packages is None:
        return []
    if not scope.packages:
        return [SWEEP_STEP]
    for s in steps:
        s.env[PACKAGES_ENV] = ",".join(scope.packages)
    return []


def scope_boots(names: list[str], reach: list[str], tier: str,
                mode: str, base: str | None = None) -> tuple[list[str], list[str]]:
    """(boot steps to leave out, lines to print) when `reach`, the paths
    that may reach the boots' read set, reaches some of them: each boot runs
    for the packages main.yml declares it consumes, or its own driver
    scripts (tools/gate_scope.py).  A release gate, `run` and a reach with
    no paths named boot them all."""
    if tier == "release" or mode != COMPILER_GATE_DEFAULT or not reach:
        return [], []
    needed = gate_scope.plan_boots(REPO_ROOT, reach, names, base)
    out = [n for n in names if not needed.get(n)]
    lines = [(f"boot scope: {len(names) - len(out)} of {len(names)} boots "
              "(tools/gate_scope.py, main.yml BOOT_PACKAGES)")]
    lines += [f"running {n}: {needed[n]}" for n in names if needed.get(n)]
    lines += [(f"SKIPPED {n}: no change reaches the packages it consumes or its "
               "drivers") for n in out]
    return out, lines


def _was_package(repo: Path, diff_base: str, d: Path) -> bool:
    """Whether `d`, gone from the work tree, held a ritz.toml at `diff_base`."""
    rel = (d / "ritz.toml").relative_to(repo).as_posix()
    return subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{diff_base}:{rel}"],
                          capture_output=True, check=False).returncode == 0


def skipped_tier_heading(tier: str) -> str:
    """The summary's heading over the steps this tier left out, naming the
    next tier up, the one that adds them back."""
    above = TIERS[TIERS.index(tier) + 1]
    return f"skipped ({tier} tier; --tier {above} to include):"


def load_steps(workflow: Path | None = None) -> list[Step]:
    """Every `run:` step in the workflow, in job then declaration order, a
    sharded boot suite as its shards (`shard_steps`).

    Steps that use an action (`uses:`) have no shell command and are skipped --
    checkout and setup-python are the runner's concern, not a gate.

    `workflow` defaults to None rather than to WORKFLOW: a default argument is
    bound at definition time, so `workflow=WORKFLOW` would freeze the module
    global and quietly ignore any later override. Resolving it here keeps the
    module honest and keeps the self-tests able to point it at a fixture.
    """
    workflow = workflow or WORKFLOW
    spec = yaml.safe_load(workflow.read_text())
    wf_env = _env_block(spec)
    by_job: dict[str, list[Step]] = {}
    for job, jobspec in spec.get("jobs", {}).items():
        job_env = {**wf_env, **_env_block(jobspec)}
        bindir = None
        for s in jobspec.get("steps", []) or []:
            if str(s.get("uses", "")).rstrip("/") == TOOLCHAIN_ACTION:
                version = _expand(str((s.get("with") or {}).get("clang-version", "")),
                                  job_env)
                bindir = LLVM_BINDIR.format(version=version)
                continue
            if "run" not in s or s.get("name") in BOOT_SHARD_PLUMBING:
                continue
            step = Step(
                job=job,
                name=s.get("name", "<unnamed>"),
                run=s["run"],
                # A step's working-directory can appear either before or after
                # its `run:` block. Parsing the YAML rather than grepping is
                # exactly why that does not matter.
                workdir=s.get("working-directory", "."),
                env={**job_env, **_env_block(s)},
                llvm_bindir=bindir,
                if_=str(s.get("if", "")),
                timeout_s=_timeout_seconds(s.get("timeout-minutes")),
            )
            if job == BOOT_SHARD_JOB:
                step = _fold_shard_step(step, s.get("id"))
            by_job.setdefault(step.job, []).extend(shard_steps(step))
    return [s for job_steps in by_job.values() for s in job_steps]


def _fold_shard_step(step: Step, step_id: str | None) -> Step:
    """`step` of BOOT_SHARD_JOB as BOOT_STAGE_JOB's: a setup step as it is,
    a boot without the shard's clause in its `if:`.  Anything else would
    leave the local gate, so it is an error, as is a boot whose `if:` does
    not name its own id (it would run on every shard, or on none)."""
    step.job = BOOT_STAGE_JOB
    if step.is_setup:
        return step
    if not is_boot_step(step.name):
        raise ValueError(f"{BOOT_SHARD_JOB}'s step {step.name!r} is not a boot: "
                         f"only boots, setup and the hand-off run on a shard")
    m = _SHARD_IF.match(step.if_)
    if m is None or step_id is None or m.group(1) != step_id:
        raise ValueError(
            f"{step.name!r} runs on every shard, or on none: give it an id and "
            f"an `if:` of contains(steps.{BOOT_SHARD_PLAN_ID}.outputs.boots, ' <id> ')")
    step.if_ = m.group("own") or ""
    step.shard_id = step_id
    return step


# A boot-suite step's `env:` asks for N boots: ci_local runs
# it as N steps of the boot pool, the k-th with BOOT_SUITE_SHARD=k/N, and
# boot_suite.sh deals the suites' tests across them by boot_costs.toml's
# [tests].  Without ci_local (GitHub) the step boots every test at once.
SHARDS_ENV = "BOOT_SUITE_SHARDS"
SHARD_ENV = "BOOT_SUITE_SHARD"


def shard_steps(step: Step) -> list[Step]:
    """`step`, or its SHARDS_ENV shards, each named `<step> [shard k/N]`."""
    raw = step.env.get(SHARDS_ENV, "1")
    if not raw.isdigit() or int(raw) < 1:
        raise SystemExit(f"{step.job}/{step.name}: {SHARDS_ENV} must be a "
                         f"whole number >= 1, not {raw!r}")
    n = int(raw)
    if n == 1:
        return [step]
    return [Step(job=step.job, name=f"{step.name} [shard {k}/{n}]", run=step.run,
                 workdir=step.workdir, env={**step.env, SHARD_ENV: f"{k}/{n}"},
                 llvm_bindir=step.llvm_bindir, if_=step.if_, timeout_s=step.timeout_s,
                 shard_id=step.shard_id)
            for k in range(1, n + 1)]


def _timeout_seconds(minutes) -> float | None:
    """`timeout-minutes` as seconds, or None (unset/not a number)."""
    try:
        value = float(minutes)
    except (TypeError, ValueError):
        return None
    return value * 60 if value > 0 else None


def _env_block(node: dict) -> dict[str, str]:
    return {str(k): str(v) for k, v in (node.get("env") or {}).items()}


def _expand(value: str, env: dict[str, str]) -> str:
    """Resolve `${{ env.X }}` -- the only expression the workflow feeds the action."""
    return _EXPR.sub(lambda m: env.get(m.group(1), ""), value)


def workflow_job_steps(job: str, workflow: Path | None = None) -> list[dict]:
    """`job`'s raw main.yml steps as the gate sees the job: BOOT_STAGE_JOB's
    are followed by the shard job's, without the hand-off and with each
    boot's `if:` its own condition, as load_steps folds them.  For a test
    that reads a step's YAML (`env:`, `uses:`, its place in the job)."""
    jobs = yaml.safe_load((workflow or WORKFLOW).read_text())["jobs"]
    steps = list(jobs[job].get("steps") or [])
    if job != BOOT_STAGE_JOB or BOOT_SHARD_JOB not in jobs:
        return steps
    steps = [s for s in steps if s.get("name") not in BOOT_SHARD_PLUMBING]
    for s in jobs[BOOT_SHARD_JOB].get("steps") or []:
        if s.get("name") in BOOT_SHARD_PLUMBING:
            continue
        m = _SHARD_IF.match(str(s.get("if", "")))
        if m:
            s = {k: v for k, v in s.items() if k != "if"}
            if m.group("own"):
                s["if"] = m.group("own")
        steps.append(s)
    return steps


def jobs_in(steps: list[Step]) -> list[str]:
    seen: list[str] = []
    for s in steps:
        if s.job not in seen:
            seen.append(s.job)
    return seen


def load_needs(workflow: Path | None = None) -> dict[str, list[str]]:
    """{job: the jobs it `needs:`}, for every job; a bare string is one job."""
    spec = yaml.safe_load((workflow or WORKFLOW).read_text())
    needs: dict[str, list[str]] = {}
    for job, jobspec in (spec.get("jobs") or {}).items():
        raw = (jobspec or {}).get("needs") or []
        needs[job] = [raw] if isinstance(raw, str) else [str(n) for n in raw]
    return needs


def with_needs(wanted: list[str], needs: dict[str, list[str]]) -> list[str]:
    """`wanted` plus every job it needs, transitively (GitHub never runs a job
    without them, and a job that seeds the toolchain build has nothing to seed
    from without the job that packs it)."""
    out = list(wanted)
    for job in out:  # grows while it is walked: a breadth-first closure
        out.extend(n for n in needs.get(job, []) if n not in out)
    return out


def needs_order(selected: list[str], needs: dict[str, list[str]]) -> list[str]:
    """`selected` in workflow order, except that a job comes after every job
    it needs (a stable topological sort; the sequential runner's order)."""
    out: list[str] = []
    pending = list(selected)
    while pending:
        ready = next((j for j in pending
                      if all(n in out or n not in selected for n in needs.get(j, []))),
                     pending[0])  # a cycle: GitHub refuses it, keep going
        out.append(ready)
        pending.remove(ready)
    return out


def gate_jobs_total() -> int:
    """The gate's whole -j budget: RZ_GATE_JOBS, else this process's CPUs."""
    raw = os.environ.get("RZ_GATE_JOBS", "")
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:  # pragma: no cover - non-Linux
        return os.cpu_count() or 1


def job_share(total: int, running: int) -> int:
    """A job's -j when `running` jobs share `total` (>= 1)."""
    return max(1, total // max(1, running))


# The file holding a running job's share, rewritten as the other jobs start
# and exit (`--parallel`).  main.yml's Build workspace and Test workspace, and
# `make build-all-ritz1`, hand it to `rz build --all` and `rz test --all` as
# --jobs-file: a sweep widens when it is left alone on the host.
JOBS_FILE_ENV = "RZ_GATE_JOBS_FILE"


def write_share(path: Path, share: int) -> None:
    """`share` into `path` as one line, by rename: a reader sees the old
    count or the new one, never a half-written file."""
    part = path.with_name(path.name + ".part")
    part.write_text(f"{share}\n")
    os.replace(part, path)


def share_env(share: int) -> dict[str, str]:
    """`share` under every parallelism knob a job's tools read."""
    return {k: str(share) for k in SHARE_KNOBS}


def boot_pool_shares(width: int, counts: dict[str, int]) -> dict[str, int]:
    """Split the host's boot pool (`width` guests) between the jobs that
    boot, by their number of boot steps, each at least one guest.

    Every boot-carrying job runs its own pool (`run_job`); without a split
    each would size it for the whole host.  `counts` is {job: boot steps};
    the shares sum to `width` unless there are more jobs than guests."""
    jobs = {j: c for j, c in counts.items() if c > 0}
    if not jobs:
        return {}
    shares = {j: 1 for j in jobs}
    spare = width - len(jobs)
    total = sum(jobs.values())
    if spare > 0:
        for j, c in jobs.items():
            shares[j] += spare * c // total
        # Integer division leaves a remainder: the jobs with the most boots
        # take it, one guest each.
        left = width - sum(shares.values())
        for j in sorted(jobs, key=lambda j: -jobs[j])[:left]:
            shares[j] += 1
    return shares


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def qemu_step(step: Step) -> str:
    """The name `step`'s guests carry in the QEMU log."""
    return f"[{step.job}] {step.name}"


def timed_step(step: Step, dry_run: bool = False,
               timeout_s: float | None = None) -> tuple[int, float]:
    """Run one step between START/END lines; return (rc, seconds).

    `timeout_s` bounds the step's own process group (a boot run through the
    pool passes the workflow's `timeout-minutes`); the exit is 124, a
    timeout, rather than a hang (AGAST #5063).
    """
    print(f"[{step.name}] START {_now()}", flush=True)
    t0 = time.monotonic()
    # Only a pooled boot passes a timeout, so a spy that replaces run_step
    # with a one-argument function keeps working (the older tests do).
    extra = {} if timeout_s is None else {"timeout_s": timeout_s}
    rc = run_step(step, dry_run=dry_run, **extra)
    secs = time.monotonic() - t0
    log = os.environ.get(qemu_log.LOG_ENV)
    if log and not dry_run and is_boot_step(step.name):
        qemu_log.step_done(Path(log), qemu_step(step))
    print(f"[{step.name}] END {_now()} {secs:.1f}s rc={rc}", flush=True)
    return rc, secs


def print_timings(timings: list[tuple[str, float, int]],
                  guests: list[qemu_log.Guest]) -> None:
    """The step table, each boot step with the QEMU guests it started, and
    the gate's `boot stage:` line when it started any."""
    if not timings:
        return
    width = max(len(n) for n, _, _ in timings)
    notes = qemu_log.step_notes(guests)
    print("step timings:")
    for name, secs, rc in timings:
        note = f"  {notes[name]}" if name in notes else ""
        print(f"  {name:<{width}}  {secs:8.1f}s  rc={rc}{note}")
    total = sum(secs for _, secs, _ in timings)
    print(f"  {'total':<{width}}  {total:8.1f}s")
    if guests:
        print(qemu_log.summary(guests))


def _cas_module():
    """projects/ritz/cas.py, loaded by path (it is not an installed package)."""
    spec = importlib.util.spec_from_file_location(
        "ritz_cas", Path(__file__).resolve().parents[1] / "cas.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def print_cas_summary(log: Path) -> None:
    """AGAST #1808: one line proving how often the gate compiled each module.

    Every build.py / test_runner process appends its artifact-store counters
    to RITZ_CAS_STATS_LOG; a module named under "compiled more than once" was
    compiled by two processes that missed on the same key at the same time.
    """
    if not log.is_file():
        print("[ritz-cas] gate: no artifact-store activity recorded")
        return
    cas = _cas_module()
    print("\n".join(cas.format_summary(cas.summarise(log))))


def _cas_stats_log_path() -> tuple[Path, bool]:
    """`(path, is_gate_artifact)` for this run's per-miss stats log (AGAST #5066).

    Under run-gate.sh the gate log is `$RZ_LOG` in the gate-logs dir, and the
    stats sit beside it as `<gate log minus .log>.cas.jsonl`, kept after the
    summary so every gate leaves its miss evidence (the old temp file was
    deleted with the summary). Elsewhere (CI, a hand-run) a temp file, deleted
    after the summary, as before.
    """
    log = os.environ.get("RZ_LOG")
    if log:
        p = Path(log)
        return p.with_name(p.stem + ".cas.jsonl"), True
    fd, name = tempfile.mkstemp(prefix="ritz-cas-stats-", suffix=".jsonl")
    os.close(fd)
    return Path(name), False


def trim_cas() -> None:
    """AGAST #1894: the periodic trim. Every gate ends by bounding the shared
    store to $RITZ_CACHE_MAX_BYTES (default cas.DEFAULT_GC_BYTES), least
    recently used first, so it cannot grow without limit on a machine that
    runs gates all day. Entries this gate used were just touched, so they
    are the last to go."""
    cas = _cas_module()
    store = cas.ArtifactStore()
    removed, freed = store.gc(cas.default_max_bytes())
    print(f"[ritz-cas] gc: removed {removed} files, freed {freed} bytes from {store.root}")


def cost_report_path(step: Step) -> str | None:
    """The `--cost-report=PATH` the step's pytest writes, relative to its cwd."""
    m = _COST_REPORT.search(step.run)
    return m.group(1) if m else None


def _with_addopts(step: Step, name: str, extra: list[str], env: dict[str, str]) -> Step:
    """`step` under another name, with `extra` appended to PYTEST_ADDOPTS."""
    opts = " ".join(x for x in (os.environ.get("PYTEST_ADDOPTS", ""),
                                step.env.get("PYTEST_ADDOPTS", ""), shlex.join(extra)) if x)
    return Step(job=step.job, name=name, run=step.run, workdir=step.workdir,
                env={**step.env, **env, "PYTEST_ADDOPTS": opts},
                llvm_bindir=step.llvm_bindir)


def cost_history_path() -> Path:
    """Where a gate keeps its full ritz0 step's cost report for the next gate
    on this host (AGAST #3623): beside the artifact store, outside any tree."""
    return Path(os.environ.get("RITZ_TEST_COST_HISTORY")
                or Path.home() / ".cache" / "ritz" / "pytest-file-cost.json")


def load_costs(report: Path) -> dict[str, float]:
    """{file: CPU-s} from a cost_meter report; {} if there is none to read."""
    try:
        files = json.loads(report.read_text())["files"]
        return {str(f): float(v["cpu_s"]) for f, v in files.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def keep_cost_history(report: Path) -> None:
    """Save `report` as the next gate's cost history, if it is one."""
    if not load_costs(report):
        return
    dst = cost_history_path()
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f"{dst.name}.{os.getpid()}.tmp")
    shutil.copyfile(report, tmp)
    os.replace(tmp, dst)


def pytest_prereqs(steps: list[Step]) -> list[Step]:
    """The steps the likely-first pre-pass needs run before it: the compiler
    build, or, in a job that `needs: toolchain` (AGAST #5901), the step that
    seeds that job's build.  Without either the pytest controller would
    bootstrap ritz1_bootstrap itself."""
    pytest_step = next((s for s in steps if s.name == PYTEST_STEP), None)
    if pytest_step is None:
        return []
    # The first: read-set-audit builds the compilers too, under the same name.
    build = next((s for s in steps if s.name == PYTEST_PREREQ), None)
    if build is not None:
        return [build]
    return [s for s in steps
            if s.name == HANDOFF_SEED_STEP and s.job == pytest_step.job]


def plan_likely_first(steps: list[Step], skip: list[str]) -> tuple[list[Step], Step | None]:
    """(steps to run before the first step, the full pytest step to rewrite).

    Empty when the pytest step is not selected or skipped, or nothing is
    likely: then every step runs as declared.
    """
    pytest_step = next((s for s in steps if s.name == PYTEST_STEP), None)
    if pytest_step is None or PYTEST_STEP in skip:
        return [], None
    files = likely_tests.select(REPO_ROOT)
    if not files:
        print("likely failures first: no recently changed ritz0 test files")
        return [], None
    history = cost_history_path()
    costs = load_costs(history)
    if costs:
        files = likely_tests.costliest_first(files, costs)
        order = (f"costliest first ({sum(f in costs for f in files)} of {len(files)} "
                 f"file(s) costed by {history})")
    else:
        order = f"in selection order (no cost history at {history})"
    print(f"likely failures first: {len(files)} file(s) from tools/likely_tests.py, "
          f"{order}, then the rest of {PYTEST_STEP!r} without them:")
    for f in files:
        print(f"  {f}")
    early = [s for s in pytest_prereqs(steps) if s.name not in skip]
    early.append(_with_addopts(pytest_step, PYTEST_STEP + PREPASS_SUFFIX,
                               # not as file arguments, which
                               # pytest collects at ~0.14 s per argument
                               # per worker (ritz0/only_files.py).
                               ["--maxfail=1", *(f"--only-file={f}" for f in files)],
                               {"RITZ_TEST_BUDGET_PARTIAL": "1"}))
    rest = _with_addopts(pytest_step, PYTEST_STEP,
                         [f"--ignore={f}" for f in files], {})
    return early, rest


# How long a step past its timeout has, after SIGTERM, before SIGKILL.
STOP_GRACE_S = 10.0


def run_step(step: Step, dry_run: bool = False,
             timeout_s: float | None = None) -> int:
    cwd = (REPO_ROOT / step.workdir).resolve()
    print(f"\n{'=' * 70}", flush=True)
    print(f"[{step.job}] {step.name}", flush=True)
    print(f"  cwd: {cwd}", flush=True)
    print(f"{'=' * 70}", flush=True)
    if step.llvm_bindir:
        print(f"  PATH: {step.llvm_bindir} prepended (.github/actions/setup)", flush=True)
    for k, v in step.env.items():
        print(f"  env: {k}={v}", flush=True)
    if dry_run:
        for line in step.run.rstrip().split("\n"):
            print(f"  $ {line}", flush=True)
        return 0
    if not cwd.is_dir():
        # The 127/2 class of failure, named rather than left to a shell.
        print(f"  ERROR: working-directory does not exist: {cwd}", file=sys.stderr)
        return 2
    # The Makefile's `export RITZ_PATH` reaches us through `make ci-local`;
    # CI's runner has none, so a step that needs ritzlib must say so itself.
    # Inheriting it let the gate pass a test CI failed.
    inherited = {k: v for k, v in os.environ.items() if k != "RITZ_PATH"}
    env = {**inherited, **step.env}
    # Only a boot step's guests are the boot stage's; a unit test's fake QEMU
    # is not one.
    if is_boot_step(step.name):
        env[qemu_log.STEP_ENV] = qemu_step(step)
    else:
        env.pop(qemu_log.LOG_ENV, None)
    if step.llvm_bindir:
        if not Path(step.llvm_bindir).is_dir():
            # CI's action fails here too. Running on without it would skip
            # every verifier-dependent test.
            print(f"  ERROR: pinned LLVM toolchain not installed: {step.llvm_bindir} "
                  f"(see projects/ritz/docs/TOOLCHAIN.md)", file=sys.stderr)
            return 2
        env["PATH"] = step.llvm_bindir + os.pathsep + env.get("PATH", "")
    cmd = ["bash", "-e", "-o", "pipefail", "-c", step.run]
    if timeout_s is None:
        return subprocess.run(cmd, cwd=cwd, env=env).returncode
    # A boot in the pool is bounded by the workflow's timeout-minutes.  Start
    # it in its own session so the kill reaches QEMU too, not just the bash
    # that spawned it: a stalled OVMF boot must end, not wait for the gate.
    # SIGTERM first: boot_suite.py prints the running test and the serial
    # log's last lines, which go with the gate's tree otherwise.
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, start_new_session=True)
    try:
        return proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        print(f"  TIMEOUT: {step.name} still running after {timeout_s:.0f}s; "
              f"stopping it", file=sys.stderr)
        # The group, not just the step's bash: bash dies at SIGTERM while a
        # child is still saying its last words, or ignoring it.
        for sig, grace in ((signal.SIGTERM, STOP_GRACE_S), (signal.SIGKILL, STOP_GRACE_S)):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:  # it exited between wait and kill
                break
            if _group_gone(proc, grace):
                break
        proc.wait()
        return 124


def _group_gone(proc: subprocess.Popen, grace: float) -> bool:
    """Whether `proc`'s process group (its pid) is gone within `grace`
    seconds, `proc` itself reaped."""
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        proc.poll()
        try:
            os.killpg(proc.pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def is_setup_exit(step: Step, rc: int) -> bool:
    """Whether `rc` is build.py's "a toolchain binary is missing" (EXIT_SETUP)
    rather than a failure. Not for a step that runs pytest, whose 3 is
    INTERNALERROR (see PYTEST_COMMAND)."""
    return rc == EXIT_SETUP and not PYTEST_COMMAND.search(step.run)


def is_budget_exit(step: Step, rc: int) -> bool:
    """Whether `rc` is tools/check_test_budget.py's "tests passed, a cap was
    exceeded" (EXIT_BUDGET, AGAST #5391) rather than a failure.  Only a step
    that runs the checker can report it; a stray 6 elsewhere is a failure."""
    return rc == EXIT_BUDGET and bool(BUDGET_COMMAND.search(step.run))


def classify(step: Step, rc: int) -> str:
    """A step's verdict from its exit code: `ok`, `setup`, `budget` or
    `failure`.  Only a failure trips --fail-fast; a setup error leaves the
    code unverified and a budget result passed every test."""
    if rc == 0:
        return "ok"
    if is_setup_exit(step, rc):
        return "setup"
    if is_budget_exit(step, rc):
        return "budget"
    return "failure"


# --------------------------------------------------------------------------
# The boot pool and the likely-first pre-pass.
# --------------------------------------------------------------------------

_KEEP_WORK = re.compile(r'KEEP_WORK="([^"]+)"')


def compiler_gate(diff_base: str | None, mode: str) -> compiler_closure.Decision:
    """Whether this gate runs COMPILER_STEPS, and the lines that say why.

    Only `auto` with a base asks tools/compiler_closure.py; `run` and a gate
    with no base to diff against (CI on main) keep every compiler step."""
    if mode != "auto":
        return compiler_closure.Decision(
            True, ["compiler gate: --compiler-gate run keeps every compiler step"])
    if not diff_base:
        return compiler_closure.Decision(
            True, ["compiler gate: no --diff-base, every compiler step runs"])
    return compiler_closure.decide(REPO_ROOT, diff_base)


def _own_inputs(name: str, diff_base: str) -> str | None:
    """Why `name` runs on an unchanged closure: a changed path under its
    COMPILER_STEP_READS, or a diff git cannot list.  None: no reason."""
    reads = COMPILER_STEP_READS.get(name)
    if not reads:
        return None
    try:
        changed = [p for _, p in ritz0_scope.changes(REPO_ROOT, diff_base)]
    except (subprocess.CalledProcessError, OSError):
        return f"git could not list the diff from {diff_base[:12]}"
    for p in changed:
        if any(p.startswith(r) if r.endswith("/") else p == r or p.startswith(f"{r}/")
               for r in reads):
            return f"{p} is one of its own inputs"
    return None


def proof_names(step: Step, tier: str) -> list[str]:
    """The ledger steps whose proof covers `step` in a gate of `tier`.  A
    tier that leaves out the full ritz0 suite runs only its likely-first
    pre-pass, so a passed pre-pass proves all that tier runs of it."""
    if step.name == PYTEST_STEP and tier_skips(step, tier):
        return [step.name, step.name + PREPASS_SUFFIX]
    return [step.name]


def _outside_input(n: str, diff_base: str | None,
                   reach: dict[str, list[str]]) -> str | None:
    """Why compiler step `n` runs whatever the closure says: a changed
    input outside it.  None: no reason."""
    outside = [p for p in reach.get(n, []) if not p.startswith(f"{compiler_closure.RITZ}/")]
    if outside:
        return (f"{outside[0]} is outside the compiler closure "
                "and may reach it (tools/ritz0_scope.py)")
    return _own_inputs(n, diff_base) if diff_base else None


def scope_compiler_steps(steps: list[Step], gate: compiler_closure.Decision | None,
                         diff_base: str | None, skip: list[str],
                         reach: dict[str, list[str]],
                         ledger: compiler_ledger.Ledger | None = None,
                         tier: str = DEFAULT_TIER) -> tuple[list[str], list[str]]:
    """(COMPILER_STEPS to leave out, lines to print) for this gate.

    A `gate` that does not run the compiler steps (an unchanged closure)
    leaves out every such step, each with a SKIPPED line under the verdict,
    which names both keys.  On a changed closure a step is left out when
    the `ledger` proves it at its key (the closure's, or ritz0's own for
    RITZ0_OS_STEPS), and the ritz0 OS steps are when ritz0's own key did
    not move.

    Two kinds of input outside the closure keep a step anyway: `reach`,
    tools/ritz0_scope.py's measure of the changed paths that may reach the
    steps it scopes (they read package trees such as harland and indium),
    and the step's own COMPILER_STEP_READS."""
    by_name = {s.name: s for s in steps
               if s.name in COMPILER_STEPS and s.name not in skip}
    if gate is None or not by_name:
        return [], []
    out, lines = [], list(gate.lines)
    # A closure that moved only in the compiler's test corpora needs only
    # the suites that read them (tools/gate_scope.py TEST_READERS); a
    # release gate runs every step.
    readers = gate_scope.compiler_steps_for(gate.moved) \
        if gate.changed and tier != "release" else None
    for n, step in by_name.items():
        if gate.changed:
            if n in RITZ0_OS_STEPS and not gate.ritz0_moved:
                out.append(n)
                lines.append(f"SKIPPED {n}: ritz0's own sources are unchanged "
                             f"(ritz0 key {gate.ritz0_key}, tools/compiler_closure.py)")
                continue
            key = gate.ritz0_key if n in RITZ0_OS_STEPS else gate.tip_key
            proof = (ledger.find(key, proof_names(step, tier), tier)
                     if ledger is not None and key else None)
            if proof is not None:
                skipped = proof.skip_line(n)
            elif readers is not None and n not in readers and not reach.get(n):
                corpora = sorted({gate_scope.test_corpus(p) for p in gate.moved})
                skipped = (f"SKIPPED {n}: only the compiler's test corpora changed "
                           f"({', '.join(c + '/' for c in corpora)}), which it does "
                           f"not read (tools/gate_scope.py)")
            else:
                continue
        else:
            skipped = f"SKIPPED {n}: the compiler closure is unchanged (tools/compiler_closure.py)"
        why = _outside_input(n, diff_base, reach)
        if why:
            lines.append(f"running {n}: {why}")
            continue
        out.append(n)
        lines.append(skipped)
    return out, lines


def closure_keys() -> compiler_closure.Keys | None:
    """HEAD's commit and keys, for the ledger; None when the work tree's
    projects/ritz is not HEAD's (a proof would name a commit it did not
    test) or git cannot key it."""
    try:
        dirty = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "status", "--porcelain",
             "--untracked-files=no", "--", compiler_closure.RITZ],
            capture_output=True, text=True, check=True).stdout.strip()
        return None if dirty else compiler_closure.keys(REPO_ROOT)
    except Exception:  # noqa: BLE001 -- no keys only costs a record
        return None


def record_proofs(steps: list[Step], timings: list[tuple[str, float, int]],
                  keys: compiler_closure.Keys | None, tier: str,
                  ledger: compiler_ledger.Ledger | None, why_not: str = "") -> None:
    """Record in the ledger each compiler step that passed (`timings`) at
    its key, and compiler_ledger.SUITES when every compiler step keyed by
    the closure in the workflow (`steps`) passed, was proven before, or
    is not one this tier runs."""
    if keys is None:
        print(f"compiler ledger: nothing recorded ({why_not or 'the work tree is not HEAD'})",
              flush=True)
        return
    rcs: dict[str, list[int]] = {}
    for name, _, rc in timings:
        rcs.setdefault(name, []).append(rc)
    passed = {n for n, codes in rcs.items() if codes and all(c == 0 for c in codes)}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    names = [*COMPILER_STEPS, PYTEST_STEP + PREPASS_SUFFIX]
    proofs = [compiler_ledger.Proof(keys.ritz0 if n in RITZ0_OS_STEPS else keys.closure,
                                    n, keys.sha, now, tier)
              for n in names if n in passed]
    if not proofs:
        print("compiler ledger: nothing recorded (no compiler step passed)", flush=True)
        return
    repo = LEDGER_REPO or REPO_ROOT
    lines = compiler_ledger.record(repo, proofs)
    # The suites are judged on the ledger as it stands now, not as this run
    # loaded it: a sharded gate's shards (tools/shard_gate.py) each record
    # only their own steps, so the shard that records last sees them all.
    if ledger is not None:
        ledger = compiler_ledger.load(repo)
    closure_steps = [s for s in steps
                     if s.name in COMPILER_STEPS and s.name not in RITZ0_OS_STEPS]

    def covered(s: Step) -> bool:
        return (s.name in passed or tier_skips(s, tier)
                or (ledger is not None
                    and ledger.find(keys.closure, proof_names(s, tier), tier) is not None))

    if closure_steps and all(covered(s) for s in closure_steps):
        lines += compiler_ledger.record(repo, [compiler_ledger.Proof(
            keys.closure, compiler_ledger.SUITES, keys.sha, now, tier)])
    print("\n".join(lines), flush=True)


def plan_boot_order(steps: list[Step], boot_names: set[str], *,
                    likely: bool) -> list[Step]:
    """Order `steps` so the boots run before the rest of their job (G8).

    A boot needs only the steps that build its image (the OS build and the
    compilers it links, whose names start "Build ", the step that seeds the
    toolchain job's compilers, and the setup steps that install QEMU/OVMF).  When `--diff-base` says a change can reach the boots
    (`likely`), those prerequisites run, then the boots, then everything
    else -- so a kernel change that breaks a boot goes red early instead of
    after the job's whole suite.  Without a likely verdict the declared order
    stands: a gate that cannot name the cause reorders nothing.  A quiet step
    (QUIET_ENV) runs after every other step either way.
    """
    quiet = [s for s in steps if is_quiet(s)]
    if quiet:
        boot_names = boot_names - {s.name for s in quiet}
        steps = [s for s in steps if s not in quiet]
        return plan_boot_order(steps, boot_names, likely=likely) + quiet
    if not likely or not boot_names:
        return list(steps)
    jobs = jobs_in(steps)
    by_job = {job: [s for s in steps if s.job == job] for job in jobs}
    out: list[Step] = []
    for job in jobs:
        js = by_job[job]
        boots = [s for s in js if s.name in boot_names]
        if not boots:
            out.extend(js)
            continue
        first = next(i for i, s in enumerate(js) if s.name in boot_names)
        prereqs = [s for s in js[:first]
                   if s.is_setup or s.name.startswith("Build ")
                   or s.name == HANDOFF_SEED_STEP]
        rest = [s for s in js if s not in boots and s not in prereqs]
        out.extend(prereqs + boots + rest)
    return out


def plan_boot_groups(order: list[Step], boot_by_name: dict[str, Step],
                     costs: dict[str, float]) -> list[list[Step]]:
    """The pool's groups: each run of consecutive pooled boots in `order`,
    longest first by `costs` (tools/boot_costs.py), so a long boot never
    starts last and adds its whole length to the pool's wall.  A quiet boot
    is a group of its own."""
    groups: list[list[Step]] = []
    current: list[Step] = []
    for s in order:
        if s.name in boot_by_name and is_quiet(s):
            groups.extend(g for g in (current, [boot_by_name[s.name]]) if g)
            current = []
        elif s.name in boot_by_name:
            current.append(boot_by_name[s.name])
        elif current:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return [boot_costs.longest_first(g, costs, lambda s: s.name) for g in groups]


def _slug(name: str, index: int) -> str:
    """A filesystem-safe, unique boot-log subdirectory name."""
    stem = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60]
    return f"{index:02d}-{stem or 'boot'}"


def private_keep_work(step: Step, index: int = 0) -> tuple[Step, Path | None]:
    """`step` with its KEEP_WORK moved to a directory of its own (G7).

    Every boot writes its serial logs into KEEP_WORK.  Boots that share a
    root (the five USB variants all write usb.log/usb-kbd-screens.txt) would
    clobber each other's evidence when they run at once, so the pool gives
    each its own subdirectory.  Returns the step to run and the log dir (None
    for a step that sets no KEEP_WORK).
    """
    m = _KEEP_WORK.search(step.run)
    if m is None:
        return step, None
    value = m.group(1)
    prefix = "$PWD/"
    rel = value[len(prefix):] if value.startswith(prefix) else value
    slug = _slug(step.name, index)
    log_dir = REPO_ROOT / rel.lstrip("/") / slug
    log_dir.mkdir(parents=True, exist_ok=True)
    # Rewrite every mention of the base, not just KEEP_WORK: a step that
    # `rm -rf`s the shared root before its boot (the tier1 step, the two
    # ritz1-built boots) would otherwise delete a sibling's private dir.
    # The bare path (after `rm -rf`/`mkdir -p`) and the `$PWD/`-prefixed one
    # are both covered; the lookbehind keeps the first pass from touching the
    # second form's suffix.
    new_run = step.run
    if not rel.startswith("/"):
        new_run = re.sub(r"(?<!\$PWD/)" + re.escape(rel),
                         f"{rel}/{slug}", new_run)
        new_run = new_run.replace(f"{prefix}{rel}", f"{prefix}{rel}/{slug}")
    else:
        new_run = new_run.replace(rel, f"{rel}/{slug}")
    clone = Step(job=step.job, name=step.name, run=new_run, workdir=step.workdir,
                 env=step.env, llvm_bindir=step.llvm_bindir, if_=step.if_,
                 timeout_s=step.timeout_s)
    return clone, log_dir


# Boot scripts whose steps share one lane of the pool, so the host carries
# one of their guests beside the other boots, and up to
# boot_pool.DRAINED_LANE_WIDTH once only theirs are left to start.  Prism's
# guests stay busy (the session, DOOM, steven's guest build), and seven of
# them at the pool's full width overloaded a gate host: /home's 1 MiB save
# took 2.7 s, an MSI-X boot failed and an authd unit test timed out beside
# them.
BOOT_LANES = {"projects/indium/tools/test_prism_boot.sh": "prism"}


def boot_lane(step: Step) -> str | None:
    """The pool lane `step` runs in (`BOOT_LANES`), or None for its own."""
    for script, lane in BOOT_LANES.items():
        if script in step.run:
            return lane
    return None


# What a boot-suite boot (projects/harland/tools/boot_suite.sh) leaves in
# its KEEP_WORK: one row a test, `suite/test<TAB>VERDICT<TAB>secs|-<TAB>ok|bad`
# (boot_suite.py's RESULTS_NAME and write_results).
SUITE_RESULTS = "suite-results.tsv"


def suite_results(step: Step, log_dir: str | None
                  ) -> tuple[list[tuple[str, float, int]], list[str]]:
    """The tests of the boot suite `step` ran, each reported as a step of
    its own: a timing row each (rc 1 for one that did not do what it
    should) and a failure entry naming each such test.  Nothing for a step
    that left no results."""
    if log_dir is None:
        return [], []
    path = Path(log_dir) / SUITE_RESULTS
    if not path.is_file():
        return [], []
    rows: list[tuple[str, float, int]] = []
    failed: list[str] = []
    for line in path.read_text(errors="replace").splitlines():
        parts = line.split("\t")
        if len(parts) != 4:
            continue
        key, verdict, secs, ok = parts
        name = f"{step.name} / {key}"
        rows.append((name, 0.0 if secs == "-" else float(secs), 0 if ok == "ok" else 1))
        if ok != "ok":
            failed.append(f"[{step.job}] {name} ({verdict})")
    return rows, failed


def pool_boot_jobs(group: list[Step], start: int = 0,
                   dry_run: bool = False) -> list[boot_pool.BootJob]:
    """One `BootJob` per boot step, each with its private log directory,
    cleared of the boot-suite results a previous run left."""
    jobs: list[boot_pool.BootJob] = []
    for i, step in enumerate(group):
        to_run, log_dir = private_keep_work(step, start + i)
        if log_dir is not None:
            (log_dir / SUITE_RESULTS).unlink(missing_ok=True)
        jobs.append(boot_pool.BootJob(
            name=step.name,
            run=lambda s=to_run: timed_step(
                s, dry_run=dry_run, timeout_s=None if dry_run else s.timeout_s)[0],
            log=str(log_dir) if log_dir is not None else None,
            lane=boot_lane(step),
        ))
    return jobs


def run_job(job: str, job_steps: list[Step], args, scoped_out: list[str],
            plan_skip: list[str], boots_likely: bool = False) -> dict:
    """Run one job's steps, in declaration order, with the same rules as the
    sequential runner: --skip, --diff-base scoping, the train-tier release
    skips, setup skipping, the likely-first ritz0 pre-pass (AGAST #3456), and
    the boot pool with boots-first ordering (AGAST #5063/#5064).

    This is the per-job half of `--parallel` (AGAST #5057): each child runs
    exactly one job, so the likely-first pre-pass starts when its own job
    starts instead of holding back the other jobs, and the job carries its own
    boot pool and boots-first order. For a single selected job it is the same
    work the sequential path does.
    """
    failures: list[str] = []
    setup_errors: list[str] = []
    budgets: list[str] = []
    skipped: list[str] = []
    not_run: list[str] = []
    skipped_by_request: list[str] = []
    skipped_by_scope: list[str] = []
    skipped_tier: list[str] = []
    timings: list[tuple[str, float, int]] = []

    def run(s: Step) -> None:
        if failures and args.fail_fast:
            not_run.append(f"[{s.job}] {s.name}")
            return
        rc, secs = timed_step(s, dry_run=args.dry_run)
        timings.append((s.name, secs, rc))
        verdict = classify(s, rc)
        if verdict == "setup":
            # The machine's fault: no verdict on the code, so no fail-fast.
            setup_errors.append(f"[{s.job}] {s.name} (exit {rc})")
        elif verdict == "budget":
            # Correctness passed, only the CPU cap was exceeded: no fail-fast.
            budgets.append(f"[{s.job}] {s.name} (exit {rc})")
        elif verdict == "failure":
            failures.append(f"[{s.job}] {s.name} (exit {rc})")

    early, rest = ([], None) if args.no_likely_first else \
        plan_likely_first(job_steps, plan_skip)
    ran_early = {s.name for s in early}
    include_dir = tempfile.mkdtemp(prefix="ritz-likely-first-") if early else None
    for s in early:
        report = cost_report_path(s)
        prepass = s.name.endswith(PREPASS_SUFFIX) and report and not args.dry_run
        src = (REPO_ROOT / s.workdir / report).resolve() if prepass else None
        if src is not None:
            # An earlier run's report must not pass for this one's.
            src.unlink(missing_ok=True)
        run(s)
        if src is not None and src.is_file():
            # Moved aside, so the full step's report folds it in rather than
            # overwriting it.
            dst = Path(include_dir) / "prepass-cost.json"
            shutil.move(src, dst)
            rest.env["RITZ_COST_REPORT_INCLUDE"] = str(dst)

    # The boots run as a pool, each with its own KEEP_WORK,
    # N-wide on what this host carries (tools/boot_pool.py).
    boot_by_name = {
        s.name: s for s in job_steps
        if is_boot_step(s.name) and s.name not in plan_skip
        and not tier_skips(s, args.tier)
        and not (s.is_setup and not args.with_setup)
    }
    # When the diff reaches the boots' read set, run them
    # right after the steps that build their image, before the rest.
    order = plan_boot_order(job_steps, set(boot_by_name), likely=boots_likely)
    if boots_likely and boot_by_name:
        print("likely boot failure first: the boots run after the steps that "
              "build their image, before the rest of the job "
              "(tools/ritz0_scope.py BOOTS, AGAST #5064)", flush=True)
    boot_groups = plan_boot_groups(order, boot_by_name, boot_costs.load())
    group_of = {s.name: g for g in boot_groups for s in g}
    pool_width = boot_pool.pool_width()
    ran_boots: set[str] = set()

    def run_boot_group(group: list[Step]) -> None:
        if is_quiet(group[0]):
            wait_for_quiet(group[0])
        print(f"\n{'=' * 70}", flush=True)
        print(f"[boot pool] {len(group)} boot step(s) from "
              f"{', '.join(dict.fromkeys(s.job for s in group))}", flush=True)
        jobs = pool_boot_jobs(group, dry_run=args.dry_run)
        results = boot_pool.run_pool(jobs, pool_width,
                                     stop_on_failure=args.fail_fast)
        for r in results:
            s = boot_by_name[r.job.name]
            if r.skipped:
                not_run.append(f"[{s.job}] {s.name} (not started: an earlier "
                               f"boot failed)")
                continue
            timings.append((s.name, r.secs, r.rc))
            tests, failed_tests = suite_results(s, r.job.log)
            timings.extend(tests)
            failures.extend(failed_tests)
            verdict = classify(s, r.rc)
            if verdict == "setup":
                setup_errors.append(f"[{s.job}] {s.name} (exit {r.rc})")
            elif verdict == "budget":
                budgets.append(f"[{s.job}] {s.name} (exit {r.rc})")
            elif verdict == "failure":
                failures.append(f"[{s.job}] {s.name} (exit {r.rc})")

    for s in order:
        if s.name in boot_by_name:
            if s.name in ran_boots:
                continue
            group = group_of[s.name]
            ran_boots.update(x.name for x in group)
            if failures and args.fail_fast:
                not_run.extend(f"[{x.job}] {x.name}" for x in group)
                continue
            run_boot_group(group)
            continue
        if s.name in scoped_out:
            skipped_by_scope.append(f"[{s.job}] {s.name}")
            continue
        if s.name in args.skip:
            skipped_by_request.append(f"[{s.job}] {s.name}")
            continue
        if tier_skips(s, args.tier):
            skipped_tier.append(f"[{s.job}] {s.name}")
            continue
        if s.is_setup and not args.with_setup:
            skipped.append(f"[{s.job}] {s.name}")
            continue
        if s.name in ran_early:
            continue
        if s.name != PYTEST_STEP:
            if is_quiet(s) and not args.dry_run:
                wait_for_quiet(s)
            run(s)
            continue
        # its cost report orders the next gate's pre-pass.
        report = cost_report_path(s)
        src = (REPO_ROOT / s.workdir / report).resolve() \
            if report and not args.dry_run else None
        if src is not None:
            src.unlink(missing_ok=True)  # an earlier run's is no measurement
        run(rest if rest is not None else s)
        if src is not None and src.is_file():
            keep_cost_history(src)
    if include_dir:
        shutil.rmtree(include_dir, ignore_errors=True)

    return {
        "failures": failures,
        "setup_errors": setup_errors,
        "budgets": budgets,
        "skipped": skipped,
        "skipped_by_request": skipped_by_request,
        "skipped_by_scope": skipped_by_scope,
        "skipped_tier": skipped_tier,
        "not_run": not_run,
        "timings": timings,
    }


def job_verdicts(selected: list[str], failures: list[str],
                 setup_errors: list[str], budgets: list[str],
                 not_run: list[str]) -> dict[str, str]:
    """Each selected job's verdict (JOB_VERDICTS) from the run's summary
    lines, every one of which starts `[<job>] `: the worst its lines earn,
    `pass` for a job none of them names."""
    rank = {v: i for i, v in enumerate(JOB_VERDICTS)}
    out = dict.fromkeys(selected, "pass")
    for verdict, lines in (("fail", failures), ("not-run", not_run),
                           ("setup", setup_errors), ("budget", budgets)):
        for line in lines:
            job = line[1:line.find("]")] if line.startswith("[") else ""
            if job in out and rank[verdict] < rank[out[job]]:
                out[job] = verdict
    return out


def write_results(where: str | None, rc: int, verdicts: dict[str, str]) -> None:
    """--results' file (RESULTS_FORMAT), written whole or not at all."""
    if where is None:
        return
    path = Path(where)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"format": RESULTS_FORMAT, "rc": rc,
                               "jobs": verdicts}, indent=1) + "\n")
    tmp.replace(path)


# A check the host was too slow to judge, neither met nor missed, so listed
# apart and never a failure: harland's tools/blackout_judge.py's line for a
# boot no live swap of which ran on CPUs fast enough to hold its blackout to
# the budget or (with --echo) none around a late echo ran at speed,
# tools/netd_edit_session.py's when the swap it repeated for an
# ssh gap ran slow, harland's tools/service_sched_rows.py's for a call to a
# marked service under load that an unmarked call over the same load kept
# pace with, harland's tools/scaling_ratchet.py's for scaling figures no
# boot on a quiet host with CPUs enough could give, harland's
# tools/stretch_budget.py's for kernel stretches over budget in a boot that
# lost CPU time to the host, indium's
# tools/prism_session.py's for a pointer flick under which the host held
# QEMU, and boot_suite.py's for a test whose check said so (a
# suite_checks.Inconclusive, printed under the test's key).
INCONCLUSIVE_LINE = re.compile(r"(?:blackout|ssh gap|echo|call under load|scaling|stretch|pointer flick) INCONCLUSIVE: [^\n]*"
                               r"|[\w.-]+/[\w.-]+: INCONCLUSIVE [^\n]*")
# netd_edit_session.py's line when an ssh gap over its limit passed only on
# a repeat swap: passed, and listed so an intermittent gap stays in sight.
REPEATED_LINE = re.compile(r"ssh gap REPEATED: [^\n]*")


def inconclusive_lines(output: str) -> list[str]:
    """The INCONCLUSIVE lines in the steps' text, each once."""
    return list(dict.fromkeys(INCONCLUSIVE_LINE.findall(output)))


def repeated_lines(output: str) -> list[str]:
    """The live-swap REPEATED lines in the steps' text, each once."""
    return list(dict.fromkeys(REPEATED_LINE.findall(output)))


def _report(failures: list[str], setup_errors: list[str], budgets: list[str],
            skipped: list[str],
            skipped_by_request: list[str], skipped_by_scope: list[str],
            skipped_tier: list[str], not_run: list[str],
            timings: list[tuple[str, float, int]],
            cas_log: Path | None, cas_log_is_artifact: bool,
            selected: list[str], tier: str,
            job_walls: dict[str, float] | None = None, output: str = "") -> int:
    """The run's tail: timing table, wall budget, CAS summary + trim, and the
    verdicts.  `job_walls` are the parallel runner's; `output` the steps'
    text, whose `test budget:` line gives the CPU factor and whose
    INCONCLUSIVE lines are listed."""
    print(f"\n{'=' * 70}")
    log = os.environ.get(qemu_log.LOG_ENV)
    print_timings(timings, qemu_log.read(Path(log)) if log else [])
    wall_lines, wall_rc = wall_budget(timings, job_walls or {}, output)
    print("\n".join(wall_lines))
    if cas_log is not None:
        print_cas_summary(cas_log)
        if cas_log_is_artifact:
            print(f"[ritz-cas] gate: per-miss stats kept at {cas_log}")
        else:
            cas_log.unlink(missing_ok=True)
        trim_cas()
    if not_run:
        # Named, never silent: a fail-fast run asserts less than a full one.
        print("not run (--fail-fast stopped after the first failure):")
        for s in not_run:
            print(f"  - {s}")
    if skipped_by_request:
        # A gate that skipped a step asserts less than CI; say which.
        print("skipped (--skip):")
        for s in skipped_by_request:
            print(f"  - {s}")
    if skipped_tier:
        # A train or spec gate asserts less than the tier above it; say which
        # steps that tier would add back.
        print(skipped_tier_heading(tier))
        for s in skipped_tier:
            print(f"  - {s}")
    if skipped_by_scope:
        # A gate that skipped a step asserts less than CI; say which, and why.
        print("skipped (no change since --diff-base can reach it; "
              "tools/ritz0_scope.py, AGAST #4027, #4206):")
        for s in skipped_by_scope:
            print(f"  - {s}")
    if skipped:
        # Printed, never silent: see the module docstring.
        print("skipped (environment setup; --with-setup to include):")
        for s in skipped:
            print(f"  - {s}")
    if setup_errors:
        print(f"⚠ SETUP ERROR in {len(setup_errors)} step(s) -- a missing tool, "
              f"not a regression; not verified on this machine:")
        for f in setup_errors:
            print(f"  - {f}")
    if budgets:
        # Named apart from a failure: every test passed and the CPU cap did
        # not.
        print(f"⚠ BUDGET: {len(budgets)} step(s) over the test budget "
              f"(correctness passed):")
        for f in budgets:
            print(f"  - {f}")
    inconclusive = inconclusive_lines(output)
    if inconclusive:
        print(f"⚠ INCONCLUSIVE: {len(inconclusive)} check(s) the host was too slow to judge "
              f"(their other checks passed):")
        for line in inconclusive:
            print(f"  - {line}")
    repeated = repeated_lines(output)
    if repeated:
        print(f"⚠ REPEATED: {len(repeated)} live-swap boot(s) whose ssh gap was over its limit "
              f"and passed on a repeat swap:")
        for line in repeated:
            print(f"  - {line}")
    if failures:
        print(f"✗ {len(failures)} step(s) failed:")
        for f in failures:
            print(f"  - {f}")
        return 1
    if setup_errors:
        return EXIT_SETUP
    if budgets:
        return EXIT_BUDGET
    unjudged = (f" ({len(inconclusive)} INCONCLUSIVE, listed above)"
                if inconclusive else "")
    if repeated:
        unjudged += f" ({len(repeated)} ssh gap REPEATED, listed above)"
    print(f"✓ all steps passed for: {', '.join(selected)}{unjudged}")
    return wall_rc


def wall_budget(timings: list[tuple[str, float, int]], job_walls: dict[str, float],
                output: str) -> tuple[list[str], int]:
    """This run's `wall budget:` lines and exit code (tools/boot_costs.py):
    its jobs' walls and its passing boots, over the factor its budget line
    measured (else RZ_CPU_FACTOR) and RZ_TEST_BUDGET_SCALE."""
    boots: dict[str, float] = {}
    for name, secs, rc in timings:
        if rc == 0 and is_boot_step(name):
            boots[name] = max(secs, boots.get(name, 0.0))
    fixed = os.environ.get("RZ_CPU_FACTOR") or None
    factor, how = boot_costs.host_factor(output, float(fixed) if fixed else None)
    scale = float(os.environ.get("RZ_TEST_BUDGET_SCALE") or 1)
    found = boot_costs.wall_breaches(job_walls, boots, boot_costs.load_ceilings(),
                                     factor, scale)
    return boot_costs.wall_report(found, how, scale)


# How many of a job's lines that are not UTF-8 the report names.
NOT_UTF8_SHOWN = 5


def not_utf8_lines(job: str, log: bytes) -> list[str]:
    """A warning for each line of `job`'s log that is not UTF-8, with the
    text around its first bad byte so its writer can be found (AGAST #7433).
    Past NOT_UTF8_SHOWN lines, the rest are a count."""
    found = []
    for number, line in enumerate(log.split(b"\n"), 1):
        try:
            line.decode()
        except UnicodeDecodeError as bad:
            around = line[max(0, bad.start - 60):bad.start + 20]
            found.append(f"WARNING: [{job}] log line {number} is not UTF-8: {around!r}")
    more = len(found) - NOT_UTF8_SHOWN
    if more > 0:
        found[NOT_UTF8_SHOWN:] = [f"WARNING: [{job}] {more} more log line(s) not UTF-8"]
    return found


def compiler_builds(job: str, log: str) -> list[str]:
    """The compiler builds in `job`'s log that the gate should not have made
    (AGAST #6103): any outside the toolchain job, and a second ritz1 link in
    it.  The toolchain job may link ritz1_bootstrap twice: smoke builds it
    with make's default seed, and a build seeded by a published toolchain's
    key rebuilds it.  A gate's smoke runs the job's own build
    (smoke.ritz1_build_command), which its build step then finds current."""
    found = []
    for marker, what in COMPILER_BUILD_MARKERS:
        n = sum(1 for line in log.splitlines() if line.startswith(marker))
        if job != TOOLCHAIN_JOB and n:
            found.append(f"[{job}] built {what} (the toolchain job hands it off)")
        elif job == TOOLCHAIN_JOB and what == "ritz1" and n > 1:
            found.append(f"[{job}] linked ritz1 {n} times (the gate builds it once)")
    return found


def os_builds(job: str, log: str) -> list[str]:
    """The OS image builds in `job`'s log that the gate should not have
    made: each compiler's image is built once, by its own job
    (OS_BUILD_JOBS), and every boot consumes it.  A boot that built it found
    out/ stale or missing: the hand-off to it stopped working."""
    found = []
    for compiler, owner in OS_BUILD_JOBS.items():
        n = log.count(f"{OS_BUILD_MARKER}{compiler} ===\n")
        if n and job != owner:
            found.append(f"[{job}] built the {compiler} OS image ({owner} builds it)")
        elif n > 1:
            found.append(f"[{job}] built the {compiler} OS image {n} times "
                         f"(the gate builds it once)")
    return found


def _job_checkouts(selected: list[str]) -> tuple[dict[str, Path], Path | None]:
    """Give each job its own detached checkout, as GitHub's runners do.

    AGAST #5057. One shared tree is not equivalent to three runners: the
    b80146cd gate had build-all rebuild projects/harland/build/debug/
    harland.elf (and its `.manifest.json`) with ritz0 while bootstrap's boot
    asserted the manifest named ritz1 -- "FAIL: harland.elf was built by
    ritz0, not ritz1", a red step neither job produces alone. A worktree per
    job keeps build/ and .ritz-cache local to it; the artifact store is still
    shared, so a module two jobs compile is paid for once.

    Returns ({job: checkout}, scratch dir). A tree that is not a git checkout
    (a unit test's tmp dir, an unpacked tarball) cannot branch: it returns
    ({}, None), and `_run_jobs_parallel` says the jobs share the tree.
    """
    head = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "--verify", "--quiet", "HEAD"],
        capture_output=True, text=True)
    if head.returncode != 0:
        print("[ci-local] --parallel: not a git checkout; jobs share the tree "
              "(their builds can race)", flush=True)
        return {}, None
    scratch = None
    for parent in (REPO_ROOT.parent, Path(tempfile.gettempdir())):
        try:
            scratch = Path(tempfile.mkdtemp(prefix=".ritz-ci-jobs-", dir=parent))
            break
        except OSError:
            continue
    if scratch is None:
        print("[ci-local] --parallel: no scratch directory for per-job "
              "checkouts; jobs share the tree", flush=True)
        return {}, None
    trees: dict[str, Path] = {}
    for job in selected:
        tree = scratch / re.sub(r"[^A-Za-z0-9_.-]", "_", job)
        add = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "worktree", "add", "-q", "--detach",
             str(tree), "HEAD"], capture_output=True, text=True)
        if add.returncode != 0:
            print(f"[ci-local] --parallel: cannot give {job!r} its own checkout "
                  f"({add.stderr.strip() or f'exit {add.returncode}'}); jobs "
                  f"share the tree", flush=True)
            _remove_checkouts(trees, scratch)
            return {}, None
        trees[job] = tree
    print(f"[ci-local] --parallel: one checkout per job in {scratch}", flush=True)
    return trees, scratch


def _remove_checkouts(trees: dict[str, Path], scratch: Path | None) -> None:
    """Drop the per-job worktrees and their scratch dir (AGAST #5057), and
    the compile caches the compilers keyed by their paths (AGAST #6087)."""
    if scratch is not None:
        removed, freed = _cas_module().forget_tree(scratch)
        print(f"[ritz-cas] forget-tree {scratch}: removed {removed} files, "
              f"freed {freed} bytes", flush=True)
    for tree in trees.values():
        subprocess.run(["git", "-C", str(REPO_ROOT), "worktree", "remove",
                        "--force", str(tree)], capture_output=True)
    if scratch is not None:
        shutil.rmtree(scratch, ignore_errors=True)
    subprocess.run(["git", "-C", str(REPO_ROOT), "worktree", "prune"],
                   capture_output=True)


def _reap_jobs(procs: dict[str, tuple[subprocess.Popen, Path, Path]], args,
               outcomes: dict[str, int], killed: set[str],
               grace: float, on_exit=None) -> dict[str, str]:
    """Wait for every job child, cancelling the others on the first failure.

    AGAST #5632.  --fail-fast cancels the remaining process groups with
    SIGTERM, but the wait is bounded: a child can miss a SIGTERM that lands
    before it has reset its signal dispositions (see KILL_GRACE_S), so
    escalate to SIGKILL and, if even that does not land, return those jobs by
    name rather than hang the gate.  `outcomes` and `killed` are filled in
    for the caller.

    AGAST #5901: `on_exit(job, rc)` is called as each job exits, unless a
    cancel is under way; the jobs it starts (`{job: Popen}`, also added to
    `procs` by the caller) are waited on too.  That is how a job that
    `needs:` another starts once its needs have passed.
    """
    remaining = {job: proc for job, (proc, _, _) in procs.items()}
    cancel_phase = None  # None -> "term" -> "kill"
    cancel_at = None
    gave_up: dict[str, str] = {}

    def signal_remaining(sig: int) -> None:
        for proc in remaining.values():
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                pass

    while remaining:
        for job, proc in list(remaining.items()):
            rc = proc.poll()
            if rc is None:
                continue
            del remaining[job]
            outcomes[job] = rc
            if rc < 0:
                killed.add(job)
            if args.fail_fast and rc not in (0, EXIT_SETUP, EXIT_BUDGET) \
                    and remaining and cancel_phase is None:
                signal_remaining(signal.SIGTERM)
                cancel_phase = "term"
                cancel_at = time.monotonic() + grace
            if on_exit is not None and cancel_phase is None:
                remaining.update(on_exit(job, rc))
        if not remaining:
            break
        now = time.monotonic()
        if cancel_phase == "term" and now >= cancel_at:
            print(f"[ci-local] fail-fast: job(s) "
                  f"{', '.join(remaining)} did not exit after "
                  f"{grace:g}s; sending SIGKILL", file=sys.stderr, flush=True)
            signal_remaining(signal.SIGKILL)
            cancel_phase = "kill"
            cancel_at = now + grace
        elif cancel_phase == "kill" and now >= cancel_at:
            # Unkillable (e.g. uninterruptible sleep): say so and return,
            # rather than hang the gate forever.
            for job, proc in remaining.items():
                gave_up[job] = f"pid {proc.pid} survived SIGKILL"
            break
        time.sleep(0.01)
    return gave_up


def _job_child(spec_path: Path) -> int:
    """Run the one job `spec_path` describes; the `--job-child` entry point.

    `_run_jobs_parallel` starts each job as a fresh interpreter running this,
    not as a fork of itself: the gate's caller is threaded (an xdist worker,
    the tools tests), and fork() there can deadlock the child.  The spec
    carries everything the parent decided (the job's steps, its options, the
    scoping, its checkout, its share of the host), so the child plans
    nothing.  Exits 1 on a failed step, else EXIT_SETUP or EXIT_BUDGET for
    those results, else 0.
    """
    global REPO_ROOT
    # Default dispositions, unblocked: an ignored or blocked
    # SIGTERM inherited across exec would swallow the fail-fast kill.
    fatal = {signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT}
    for sig in fatal:
        signal.signal(sig, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, fatal)
    t0 = time.monotonic()
    spec = json.loads(spec_path.read_text())
    REPO_ROOT = Path(spec["repo_root"])
    # The job's -j and boot-pool shares, for every step.
    os.environ.update(spec.get("env") or {})
    steps = []
    for fields in spec["steps"]:
        step = Step.__new__(Step)
        step.__dict__.update(fields)
        steps.append(step)
    result = run_job(spec["job"], steps, argparse.Namespace(**spec["args"]),
                     spec["scoped_out"], spec["plan_skip"], spec["boots_likely"])
    result["wall"] = time.monotonic() - t0
    sys.stdout.flush()
    sys.stderr.flush()
    Path(spec["result"]).write_text(json.dumps(result))
    if result["failures"]:
        return 1
    if result["setup_errors"]:
        return EXIT_SETUP
    return EXIT_BUDGET if result["budgets"] else 0


def _passed(rc: int) -> bool:
    """Whether a job child's exit lets the jobs that need it start: every
    test passed (a budget result included).  A setup error verified
    nothing, so, as on GitHub, its dependents do not run."""
    return rc in (0, EXIT_BUDGET)


def _boot_counts(selected: list[str], chosen: list[Step], args,
                 plan_skip: list[str]) -> dict[str, int]:
    """{job: boot steps it will run}, for splitting the boot pool."""
    counts = {job: 0 for job in selected}
    for s in chosen:
        if (is_boot_step(s.name) and s.name not in plan_skip
                and not tier_skips(s, args.tier)
                and not (s.is_setup and not args.with_setup)):
            counts[s.job] += 1
    return counts


def _run_jobs_parallel(selected: list[str], chosen: list[Step], args,
                       scoped_out: list[str], plan_skip: list[str],
                       boots_likely: bool, cas_log: Path | None,
                       cas_log_is_artifact: bool,
                       needs: dict[str, list[str]] | None = None,
                       finish=None) -> int:
    """Run each selected job concurrently, in its own process group and tree.

    AGAST #5057. Each child runs `run_job` for one job with its stdout/stderr
    in a per-job log section; the parent reaps them, SIGTERMs the other groups
    on the first failing step (--fail-fast across groups), then prints each
    job's section in workflow order and reports the concurrent wall time.
    Each job gets a checkout of its own (`_job_checkouts`), so their builds
    cannot race, and the wall time is the slowest job, not their sum.

    AGAST #5901: a job starts once every selected job it `needs:` has passed,
    so the toolchain job runs first and the jobs that need it then run side
    by side; a job whose need did not pass never starts.  Each job started
    gets `job_share` of the gate's -j for the jobs running at that moment,
    and the host's boot pool is split between the jobs that boot.  Each
    running job's jobs file follows its share as jobs exit (`reshare`).
    """
    needs = needs or {}
    by_job = {job: [s for s in chosen if s.job == job] for job in selected}
    quiet_jobs = [job for job in selected if any(map(is_quiet, by_job[job]))]
    if len(quiet_jobs) > 1:
        raise SystemExit(f"{QUIET_ENV} steps in more than one job would wait "
                         f"for each other: {', '.join(quiet_jobs)}")
    total_jobs = gate_jobs_total()
    boot_shares = boot_pool_shares(boot_pool.pool_width(),
                                   _boot_counts(selected, chosen, args, plan_skip))
    trees, scratch = _job_checkouts(selected)
    tmp = Path(tempfile.mkdtemp(prefix="ritz-ci-local-jobs-"))
    procs: dict[str, tuple[subprocess.Popen, Path, Path]] = {}
    t0 = time.monotonic()
    outcomes: dict[str, int] = {}
    killed: set[str] = set()
    blocked: dict[str, str] = {}  # job -> the needs that did not pass
    waiting = list(selected)

    def ready(job: str) -> bool:
        return all(n in outcomes and _passed(outcomes[n])
                   for n in needs.get(job, []) if n in selected)

    def start(job: str, share: int) -> subprocess.Popen:
        result_path = tmp / f"{job}.result.json"
        log_path = tmp / f"{job}.log"
        tree = trees.get(job)
        spec_path = tmp / f"{job}.spec.json"
        env = share_env(share)
        jobs_file = tmp / f"{job}.jobs"
        write_share(jobs_file, share)
        env[JOBS_FILE_ENV] = str(jobs_file)
        env[QUIET_FILE_ENV] = str(tmp / f"{job}.quiet")
        if job in boot_shares:
            env["RZ_BOOT_POOL"] = str(boot_shares[job])
        spec_path.write_text(json.dumps({
            "job": job,
            "steps": [vars(st) for st in by_job[job]],
            "args": vars(args),
            "scoped_out": scoped_out,
            "plan_skip": plan_skip,
            "boots_likely": boots_likely,
            "repo_root": str(tree if tree is not None else REPO_ROOT),
            "result": str(result_path),
            "env": env,
        }))
        # Its own process group, so a cancel kills the job's whole tree,
        # not just the Python wrapper; its own log; its own checkout.
        with open(log_path, "wb") as log:
            proc = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()),
                 "--job-child", str(spec_path)],
                stdin=subprocess.DEVNULL, stdout=log,
                stderr=subprocess.STDOUT, cwd=tree, process_group=0)
        procs[job] = (proc, result_path, log_path)
        return proc

    def start_ready(running: int) -> dict[str, subprocess.Popen]:
        """Start every waiting job whose needs have passed; mark the ones
        whose needs failed as blocked."""
        for job in list(waiting):
            bad = [n for n in needs.get(job, [])
                   if n in selected and (n in blocked or
                                         (n in outcomes and not _passed(outcomes[n])))]
            if bad:
                blocked[job] = ", ".join(bad)
                waiting.remove(job)
        batch = [job for job in waiting if ready(job)]
        for job in batch:
            waiting.remove(job)
        share = job_share(total_jobs, running + len(batch))
        return {job: start(job, share) for job in batch}

    def reshare() -> None:
        """Every running job's jobs file to its share of the jobs running
        now: a job left alone on the host may take all of it, and its quiet
        file says so.  Any job still waiting then needs that one, so nothing
        starts beside it; a job whose exit `on_exit` has yet to handle may
        still start others, so it counts as running."""
        alive = [job for job, (p, _, _) in procs.items() if p.poll() is None]
        share = job_share(total_jobs, len(alive))
        for job in alive:
            write_share(tmp / f"{job}.jobs", share)
        unfinished = [job for job in procs if job not in outcomes]
        if len(unfinished) == 1:
            (tmp / f"{unfinished[0]}.quiet").touch()

    def on_exit(job: str, rc: int) -> dict[str, subprocess.Popen]:
        running = sum(1 for p, _, _ in procs.values() if p.poll() is None)
        started = start_ready(running)
        if started:
            print(f"[ci-local] {job} passed: starting {', '.join(started)}",
                  flush=True)
        reshare()
        return started

    try:
        start_ready(0)
        reshare()
        grace = float(os.environ.get("RZ_CI_LOCAL_KILL_GRACE_S", KILL_GRACE_S))
        gave_up = _reap_jobs(procs, args, outcomes, killed, grace, on_exit)
        wall = time.monotonic() - t0
    finally:
        _remove_checkouts(trees, scratch)

    failures: list[str] = []
    setup_errors: list[str] = []
    budgets: list[str] = []
    skipped: list[str] = []
    skipped_by_request: list[str] = []
    skipped_by_scope: list[str] = []
    skipped_tier: list[str] = []
    not_run: list[str] = []
    timings: list[tuple[str, float, int]] = []
    walls: dict[str, float] = {}
    logs: list[str] = []
    not_utf8: list[str] = []
    for job in selected:
        if job not in procs:
            if job in blocked:
                not_run.append(f"[{job}] (not started: needs {blocked[job]}, "
                               f"which did not pass)")
            else:
                not_run.append(f"[{job}] (not started: fail-fast after another "
                               f"job failed)")
            continue
        _, result_path, log_path = procs[job]
        result = None
        if result_path.is_file():
            try:
                result = json.loads(result_path.read_text())
            except (ValueError, OSError):
                result = None
        print(f"\n{'=' * 70}", flush=True)
        print(f"[ci-local] job section: {job}", flush=True)
        print(f"{'=' * 70}", flush=True)
        if log_path.is_file():
            log_text = log_path.read_text(errors="replace")
            not_utf8.extend(not_utf8_lines(job, log_path.read_bytes()))
            logs.append(log_text)
            sys.stdout.write(log_text)
            sys.stdout.flush()
            failures.extend(compiler_builds(job, log_text))
            failures.extend(os_builds(job, log_text))
        if result is not None:
            failures.extend(result["failures"])
            setup_errors.extend(result["setup_errors"])
            budgets.extend(result["budgets"])
            skipped.extend(result["skipped"])
            skipped_by_request.extend(result["skipped_by_request"])
            skipped_by_scope.extend(result["skipped_by_scope"])
            skipped_tier.extend(result["skipped_tier"])
            not_run.extend(result["not_run"])
            timings.extend((n, s, r) for n, s, r in result["timings"])
            walls[job] = result["wall"]
        elif job in killed:
            not_run.append(f"[{job}] (cancelled: fail-fast after another job failed)")
        elif job in gave_up:
            failures.append(f"[{job}] (cancelled: fail-fast, but {gave_up[job]})")
        else:
            failures.append(f"[{job}] (no verdict; exited {outcomes[job]})")

    print()
    for line in not_utf8:
        print(line)
    for job, secs in walls.items():
        print(f"job wall: {job} {secs:.1f}s")
    print(f"concurrent jobs wall time: {wall:.1f}s ({', '.join(selected)})",
          flush=True)
    shutil.rmtree(tmp, ignore_errors=True)
    if finish is not None:
        finish(timings)  # the ledger's proofs (record_proofs)
    rc = _report(failures, setup_errors, budgets, skipped, skipped_by_request,
                 skipped_by_scope, skipped_tier, not_run, timings,
                 cas_log, cas_log_is_artifact, selected, args.tier,
                 job_walls=walls, output="\n".join(logs))
    write_results(args.results, rc, job_verdicts(selected, failures, setup_errors,
                                                 budgets, not_run))
    return rc


def select_jobs(args, available: list[str], needs: dict[str, list[str]],
                log=None) -> list[str] | None:
    """The jobs a run selects, in run order (a job after the jobs it needs);
    None, said on stderr, when a --job names no job.  `log` takes the note
    for each job pulled in by a `needs:` (default: stdout)."""
    log = log or sys.stdout
    if args.jobs:
        selected = available
    else:
        wanted = args.job or list(DEFAULT_JOBS)
        bad = [j for j in wanted if j not in available]
        if bad:
            print(f"unknown job {', '.join(repr(j) for j in bad)}; "
                  f"available: {', '.join(available)}", file=sys.stderr)
            return None
        # a job runs with the jobs it needs, as on GitHub.
        for job in wanted:
            extra = [n for n in with_needs([job], needs)[1:] if n not in wanted]
            if extra:
                print(f"[ci-local] --job {job} needs {', '.join(extra)}: "
                      f"running it too", file=log, flush=True)
                wanted = wanted + extra
        # Workflow order, not argv order: the same run whichever way it's typed.
        selected = [j for j in available if j in wanted]
    # After the jobs it needs: the toolchain job before the jobs it feeds.
    return needs_order(selected, needs)


def skips_name_steps(skip: list[str], steps: list[Step], selected: list[str]) -> bool:
    """Whether every --skip names a step of the selected jobs; says which
    do not on stderr.  A --skip that matches nothing would be a silent
    no-op the day the step is renamed, and the gate would quietly pay for
    it again."""
    known = [s.name for s in steps if s.job in selected]
    unknown = [n for n in skip if n not in known]
    if unknown:
        print(f"--skip names no step in {', '.join(selected)}: "
              f"{', '.join(repr(n) for n in unknown)}; steps: "
              f"{', '.join(repr(n) for n in known)}", file=sys.stderr)
    return not unknown


def head_sha() -> str:
    """The commit under test: REPO_ROOT's HEAD."""
    return subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()


def print_shard_plan(args, selected: list[str], needs: dict[str, list[str]]) -> None:
    """The shard manifest for `selected` on stdout (tools/shard_plan.py has
    its format), and one line per shard on stderr."""
    costs = shard_plan.load()
    plan = shard_plan.manifest(selected, needs, costs, args.shard_plan,
                               sha=head_sha(), diff_base=args.diff_base,
                               tier=args.tier)
    total = sum(s["seconds"] for s in plan["shards"])
    for k, s in enumerate(plan["shards"]):
        print(f"[ci-local] shard {k}: ~{s['seconds']}s of ~{total}s: "
              f"{' '.join(s['jobs'])}", file=sys.stderr)
    print(json.dumps(plan, indent=2))


def _positive(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {n}")
    return n


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--job", action="append", default=[],
                   help="run this job, and the jobs it needs (repeatable; "
                        f"default: {', '.join(DEFAULT_JOBS)})")
    p.add_argument("--jobs", action="store_true", help="run every job")
    p.add_argument("--tier", choices=TIERS, default=DEFAULT_TIER,
                   help="which gate tier to run: 'train' (the default) skips "
                        "the release-only steps; 'release' runs everything "
                        "(AGAST #5061); 'spec' also skips the regression-only "
                        "steps, a room's fast gate")
    p.add_argument("--list", action="store_true",
                   help="print the steps CI declares and exit")
    p.add_argument("--dry-run", action="store_true",
                   help="print each command instead of running it")
    p.add_argument("--with-setup", action="store_true",
                   help="also run toolchain/dependency install steps")
    p.add_argument("--fail-fast", action="store_true",
                   help="stop at the first failing step (the gate's default)")
    p.add_argument("--parallel", action="store_true",
                   help="run each selected job concurrently in its own process "
                        "group and its own checkout (AGAST #5057); ignored with "
                        "a single job or --dry-run")
    p.add_argument("--no-likely-first", action="store_true",
                   help="do not run the likely-failing ritz0 test files first "
                        "(AGAST #3456); run every step as declared")
    p.add_argument("--diff-base", metavar="REV",
                   help="skip each of " + ", ".join(repr(s.name) for s in ritz0_scope.STEPS)
                        + " that no change since REV can reach, and every "
                        "harland boot step when no change can reach the OS, "
                        "ritzlib or a compiler "
                        "(tools/ritz0_scope.py; AGAST #4027, #4206, #5060)")
    p.add_argument("--compiler-gate", choices=COMPILER_GATE_MODES,
                   default=COMPILER_GATE_DEFAULT,
                   help="'auto': with --diff-base, skip the compiler steps when "
                        "ritz1's build closure is unchanged "
                        "(tools/compiler_closure.py, AGAST #5903); 'run': always "
                        f"run them (default: {COMPILER_GATE_DEFAULT})")
    p.add_argument("--ledger", action="store_true",
                   help="read and write the proven-closure ledger "
                        "(tools/compiler_ledger.py, AGAST #6776): record each "
                        "compiler step that passes, and under 'auto' skip one "
                        "already proven at its key (run-gate.sh passes it)")
    p.add_argument("--skip", action="append", default=[], metavar="STEP",
                   help="do not run the step with this exact name (repeatable); "
                        "an unknown name is an error")
    p.add_argument("--shard-plan", metavar="N", type=_positive,
                   help="print the selected jobs as at most N shards balanced "
                        "by tools/job_costs.toml (a JSON manifest, its format "
                        "in tools/shard_plan.py; AGAST #6735) and exit")
    # A str, not a Path: --parallel hands args to each job child as JSON.
    p.add_argument("--results", metavar="PATH",
                   help="write each selected job's verdict here as JSON when "
                        "the run ends (format in the module docstring; "
                        "tools/shard_gate.py reads it)")
    p.add_argument("--job-child", metavar="SPEC", type=Path,
                   help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    if args.job_child is not None:
        return _job_child(args.job_child)

    if not WORKFLOW.is_file():
        print(f"workflow not found: {WORKFLOW}", file=sys.stderr)
        return 2

    steps = load_steps()
    for s in steps:
        s.env[TIER_ENV] = args.tier
    available = jobs_in(steps)
    needs = load_needs()

    if args.list:
        costs = boot_costs.load()
        for job in available:
            print(f"--- {job} ---")
            job_steps = [x for x in steps if x.job == job]
            boots = {x.name: x for x in job_steps if is_boot_step(x.name)}
            # Each run of boots in the order the pool starts it.
            pooled = iter([b for g in plan_boot_groups(job_steps, boots, costs) for b in g])
            for s in (next(pooled) if x.name in boots else x for x in job_steps):
                tags = [f"~{boot_costs.cost_of(s.name, costs):.0f}s"] \
                    if s.name in boots else []
                if s.is_setup:
                    tags.append("setup")
                if is_release_only(s):
                    tags.append("release")
                if is_regression_only(s):
                    tags.append("regression")
                tag = "  (" + ", ".join(tags) + ")" if tags else ""
                print(f"   [{s.workdir}] {s.name}{tag}")
        return 0

    selected = select_jobs(args, available, needs,
                           log=sys.stderr if args.shard_plan else sys.stdout)
    if selected is None or not skips_name_steps(args.skip, steps, selected):
        return 2
    if args.shard_plan:
        print_shard_plan(args, selected, needs)
        return 0

    # A spec gate runs the packages its diff touched in full (SPEC_FULL_ENV).
    if args.tier == "spec":
        if args.diff_base:
            full = touched_packages(REPO_ROOT, args.diff_base)
            print(f"SPEC FULL: {' '.join(full)}", flush=True)
            for s in steps:
                s.env[SPEC_FULL_ENV] = ",".join(full)
        else:
            print("SPEC FULL: (no --diff-base: every package in full)", flush=True)

    # The sweep runs the packages the diff reaches (tools/gate_scope.py).
    args.package_scoped_out = []
    sweeps = any(s.name == SWEEP_STEP and s.job in selected for s in steps)
    scope = package_scope(args.diff_base, args.tier, args.compiler_gate) if sweeps else None
    if scope is not None:
        print("\n".join(scope.lines), flush=True)
        args.package_scoped_out = apply_package_scope(steps, scope)
        for name in args.package_scoped_out:
            print(f"SKIPPED {name}: the diff reaches no package (tools/gate_scope.py)",
                  flush=True)

    except_quiet_tests(steps, selected, args.skip, args.tier)

    # one hand-off directory for the run, outside every job's
    # checkout, where the toolchain job packs its build and the jobs that
    # need it seed from (scripts/toolchain-handoff.sh).
    handoff = None
    if not args.dry_run and not os.environ.get(HANDOFF_ENV):
        handoff = Path(tempfile.mkdtemp(prefix="ritz-toolchain-handoff-"))
        os.environ[HANDOFF_ENV] = str(handoff)
    # This run's own QEMU log, whatever the caller's: a gate run inside
    # another's step reports its guests itself.
    outer_log = os.environ.pop(qemu_log.LOG_ENV, None)
    guests_dir = None
    if not args.dry_run:
        guests_dir = Path(tempfile.mkdtemp(prefix="ritz-qemu-log-"))
        os.environ[qemu_log.LOG_ENV] = str(guests_dir / "qemu.tsv")
    try:
        return _run_selected(args, steps, selected, needs)
    finally:
        os.environ.pop(qemu_log.LOG_ENV, None)
        if outer_log is not None:
            os.environ[qemu_log.LOG_ENV] = outer_log
        if guests_dir is not None:
            shutil.rmtree(guests_dir, ignore_errors=True)
        if handoff is not None:
            os.environ.pop(HANDOFF_ENV, None)
            shutil.rmtree(handoff, ignore_errors=True)


def _run_selected(args, steps: list[Step], selected: list[str],
                  needs: dict[str, list[str]]) -> int:
    """Run the selected jobs' steps: concurrently under --parallel, else in
    order, a job after the jobs it needs."""
    cas_log = None
    cas_log_is_artifact = False
    if not args.dry_run and not os.environ.get("RITZ_CAS_STATS_LOG"):
        cas_log, cas_log_is_artifact = _cas_stats_log_path()
        os.environ["RITZ_CAS_STATS_LOG"] = str(cas_log)  # inherited by every step

    failures: list[str] = []
    setup_errors: list[str] = []
    budgets: list[str] = []
    skipped: list[str] = []
    not_run: list[str] = []
    skipped_by_request: list[str] = []
    skipped_tier: list[str] = []
    timings: list[tuple[str, float, int]] = []
    # jobs with a failed or setup-error step, and the jobs that
    # need one of them, which do not start.
    unpassed: set[str] = set()
    blocked: set[str] = set()

    def run(s: Step) -> None:
        if failures and args.fail_fast:
            not_run.append(f"[{s.job}] {s.name}")
            return
        rc, secs = timed_step(s, dry_run=args.dry_run)
        timings.append((s.name, secs, rc))
        verdict = classify(s, rc)
        if verdict == "setup":
            # The machine's fault: no verdict on the code, so no fail-fast.
            setup_errors.append(f"[{s.job}] {s.name} (exit {rc})")
            unpassed.add(s.job)
        elif verdict == "budget":
            # Correctness passed, only the CPU cap was exceeded: no fail-fast.
            budgets.append(f"[{s.job}] {s.name} (exit {rc})")
        elif verdict == "failure":
            failures.append(f"[{s.job}] {s.name} (exit {rc})")
            unpassed.add(s.job)

    def needs_failed(job: str) -> bool:
        """Whether a job this one needs did not pass; says so once."""
        bad = [n for n in needs.get(job, [])
               if n in selected and (n in unpassed or n in blocked)]
        if bad and job not in blocked:
            blocked.add(job)
            not_run.append(f"[{job}] (not started: needs {', '.join(bad)}, "
                           f"which did not pass)")
        return bool(bad)

    # Job order, then each job's declaration order (a job after
    # the jobs it needs).
    chosen = [s for job in selected for s in steps if s.job == job]
    # a gate that knows its base may leave out a step no
    # change can reach (ritz0 unit tests, the regression harness self-tests,
    # the differential corpus regression; each by its own measured inputs).
    # Only asked when the step would otherwise run; any doubt means run.
    scoped_out: list[str] = list(getattr(args, "package_scoped_out", []))
    boots_likely = False  # G8: --diff-base says a boot could break
    reach: dict[str, list[str]] = {}
    if args.diff_base:
        names = {s.name for s in chosen if s.name not in args.skip}
        for step in ritz0_scope.STEPS:
            if step.name not in names:
                continue
            decision = ritz0_scope.decide(REPO_ROOT, args.diff_base, step)
            print("\n".join(decision.lines), flush=True)
            if decision.skip:
                scoped_out.append(step.name)
            reach[step.name] = decision.reach
        # the harland boots are one group, judged by one read
        # set (the OS, ritzlib, a compiler).  Skip all of them together only
        # when nothing since the base can reach it.
        boot_names = [s.name for s in chosen
                      if s.name not in args.skip and is_boot_step(s.name)]
        if boot_names:
            decision = ritz0_scope.decide(REPO_ROOT, args.diff_base,
                                          ritz0_scope.BOOTS)
            print("\n".join(decision.lines), flush=True)
            if decision.skip:
                scoped_out.extend(boot_names)
            else:
                left_out, lines = scope_boots(boot_names, decision.reach,
                                              args.tier, args.compiler_gate,
                                              args.diff_base)
                if lines:
                    print("\n".join(lines), flush=True)
                scoped_out.extend(left_out)
                # The read set is reachable: a boot may be the thing this
                # change breaks, so run the boots first.
                boots_likely = len(left_out) < len(boot_names)
    # one verdict for the compiler steps, the ritz0 OS image
    # among them, asked only when one of them is in this gate.
    asks = [s for s in chosen
            if s.name in COMPILER_STEPS and s.name not in args.skip + scoped_out]
    gate = compiler_gate(args.diff_base, args.compiler_gate) if asks else None
    # The proven-closure ledger, read and written only by a gate with a
    # compiler step in it; `run` never skips by it.
    ledger = compiler_ledger.load(LEDGER_REPO or REPO_ROOT) \
        if args.ledger and asks else None
    if ledger is not None and ledger.lines:
        print("\n".join(ledger.lines), flush=True)
    keys = closure_keys() if ledger is not None and not args.dry_run else None

    def finish(timings: list[tuple[str, float, int]]) -> None:
        if ledger is not None:
            record_proofs(steps, timings, keys, args.tier, ledger,
                          "a dry run" if args.dry_run else "")

    closure_out, lines = scope_compiler_steps(
        chosen, gate, args.diff_base, args.skip + scoped_out, reach,
        ledger=ledger if args.compiler_gate == "auto" else None, tier=args.tier)
    if lines:
        print("\n".join(lines), flush=True)
    scoped_out.extend(closure_out)
    plan_skip = args.skip + scoped_out
    if args.parallel and len(selected) > 1 and not args.dry_run:
        return _run_jobs_parallel(selected, chosen, args, scoped_out, plan_skip,
                                  boots_likely, cas_log, cas_log_is_artifact,
                                  needs, finish)
    early, rest = ([], None) if args.no_likely_first else \
        plan_likely_first(chosen, plan_skip)
    ran_early = {s.name for s in early}
    include_dir = tempfile.mkdtemp(prefix="ritz-likely-first-") if early else None
    for s in early:
        report = cost_report_path(s)
        prepass = s.name.endswith(PREPASS_SUFFIX) and report and not args.dry_run
        src = (REPO_ROOT / s.workdir / report).resolve() if prepass else None
        if src is not None:
            # An earlier run's report must not pass for this one's.
            src.unlink(missing_ok=True)
        run(s)
        if src is not None and src.is_file():
            # Moved aside, so the full step's report folds it in rather than
            # overwriting it.
            dst = Path(include_dir) / "prepass-cost.json"
            shutil.move(src, dst)
            rest.env["RITZ_COST_REPORT_INCLUDE"] = str(dst)

    skipped_by_scope: list[str] = []
    # The boots run as a pool, each with its own KEEP_WORK,
    # N-wide on what this host carries (tools/boot_pool.py).
    boot_by_name = {
        s.name: s for s in chosen
        if is_boot_step(s.name) and s.name not in plan_skip
        and not tier_skips(s, args.tier)
        and not (s.is_setup and not args.with_setup)
    }
    # When the diff reaches the boots' read set, run them
    # right after the steps that build their image, before the rest.
    order = plan_boot_order(chosen, set(boot_by_name), likely=boots_likely)
    if boots_likely and boot_by_name:
        print("likely boot failure first: the boots run after the steps that "
              "build their image, before the rest of the job "
              "(tools/ritz0_scope.py BOOTS, AGAST #5064)", flush=True)
    boot_groups = plan_boot_groups(order, boot_by_name, boot_costs.load())
    group_of = {s.name: g for g in boot_groups for s in g}
    pool_width = boot_pool.pool_width()
    ran_boots: set[str] = set()

    def run_boot_group(group: list[Step]) -> None:
        print(f"\n{'=' * 70}", flush=True)
        print(f"[boot pool] {len(group)} boot step(s) from "
              f"{', '.join(dict.fromkeys(s.job for s in group))}", flush=True)
        jobs = pool_boot_jobs(group, dry_run=args.dry_run)
        results = boot_pool.run_pool(jobs, pool_width,
                                     stop_on_failure=args.fail_fast)
        for r in results:
            s = boot_by_name[r.job.name]
            if r.skipped:
                not_run.append(f"[{s.job}] {s.name} (not started: an earlier "
                               f"boot failed)")
                continue
            timings.append((s.name, r.secs, r.rc))
            tests, failed_tests = suite_results(s, r.job.log)
            timings.extend(tests)
            failures.extend(failed_tests)
            verdict = classify(s, r.rc)
            if verdict == "setup":
                setup_errors.append(f"[{s.job}] {s.name} (exit {r.rc})")
                unpassed.add(s.job)
            elif verdict == "budget":
                budgets.append(f"[{s.job}] {s.name} (exit {r.rc})")
            elif verdict == "failure":
                failures.append(f"[{s.job}] {s.name} (exit {r.rc})")
                unpassed.add(s.job)

    for s in order:
        if needs_failed(s.job):
            continue
        if s.name in boot_by_name:
            if s.name in ran_boots:
                continue
            group = group_of[s.name]
            ran_boots.update(x.name for x in group)
            if failures and args.fail_fast:
                not_run.extend(f"[{x.job}] {x.name}" for x in group)
                continue
            run_boot_group(group)
            continue
        if s.name in scoped_out:
            skipped_by_scope.append(f"[{s.job}] {s.name}")
            continue
        if s.name in args.skip:
            skipped_by_request.append(f"[{s.job}] {s.name}")
            continue
        if tier_skips(s, args.tier):
            skipped_tier.append(f"[{s.job}] {s.name}")
            continue
        if s.is_setup and not args.with_setup:
            skipped.append(f"[{s.job}] {s.name}")
            continue
        if s.name in ran_early:
            continue
        if s.name != PYTEST_STEP:
            run(s)
            continue
        # its cost report orders the next gate's pre-pass.
        report = cost_report_path(s)
        src = (REPO_ROOT / s.workdir / report).resolve() \
            if report and not args.dry_run else None
        if src is not None:
            src.unlink(missing_ok=True)  # an earlier run's is no measurement
        run(rest if rest is not None else s)
        if src is not None and src.is_file():
            keep_cost_history(src)
    if include_dir:
        shutil.rmtree(include_dir, ignore_errors=True)
    finish(timings)
    rc = _report(failures, setup_errors, budgets, skipped, skipped_by_request,
                 skipped_by_scope, skipped_tier, not_run, timings,
                 cas_log, cas_log_is_artifact, selected, args.tier)
    write_results(args.results, rc, job_verdicts(selected, failures, setup_errors,
                                                 budgets, not_run))
    return rc


if __name__ == "__main__":
    sys.exit(main())
