#!/usr/bin/env python3
"""Every third-party import under tools/ must be a declared dependency.

Written after breaking `main` with the exact mistake it prevents.

tools/ci_local.py imports PyYAML. PyYAML was in the developer venv, so
everything passed locally — including `make ci-local` itself, run end to end.
CI installs only `projects/ritz/requirements.txt`, PyYAML was not in it, and
`make tools-unit` died at collection on the first push (AGAST #1363).

That is the same class as test_ritz1_ptr_arith_chain.py asserting a runtime .o
existed rather than building it: code that works because of state the developer
happens to have and a fresh checkout does not. Twice in one session is a
pattern, not bad luck, so this is a floor rather than a fix.

Deliberately NOT a skip-if-unavailable check. `make tools-unit` is a CI gate,
and CI greps its own pytest output for skips caused by a missing artifact and
fails the build (AGAST #1327). A test that quietly excuses itself when a
dependency is absent reports success for a check it never performed, which is
the failure grammar this repo keeps paying for.

The declared set is the union of requirements.txt (the compiler's own deps) and
requirements-dev.txt (tooling). Add an import, add it to one of those, or this
goes red.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
RITZ_ROOT = TOOLS.parent
REQUIREMENTS = [
    RITZ_ROOT / "requirements.txt",
    RITZ_ROOT / "requirements-dev.txt",
]

# Modules importable without any declaration: the standard library, plus the
# repo's own modules, which are resolved by path rather than installed.
LOCAL_MODULES = {
    "api_importers",  # tools/api_importers.py, who imports a changed interface
    "ci_local",
    "boot_pool",  # tools/boot_pool.py, the N-wide boot pool
    "qemu_log",  # tools/qemu_log.py, the gate's QEMU guests
    "boot_costs",  # tools/boot_costs.py, the pool's longest-first costs
    "boot_census",  # tools/boot_census.py, the boot steps' flake census
    "shard_plan",  # tools/shard_plan.py, the gate's job shards
    "shard_gate",  # tools/shard_gate.py, the sharded gate
    "case_table",  # tools/case_table.py, a matrix's rows in one test
    "test_ritz1_kind_match",  # tools/, its kind-ladder scanner
    "lx_gate",  # projects/harland/tools/lx_gate.py, the lx suites' boot keys
    "fde_session",  # projects/indium/tools/fde_session.py, the encrypted boot's driver
    "imds_fixture",  # projects/indium/tools/imds_fixture.py, the EC2 metadata of the setup boots
    "setup_session",  # projects/indium/tools/, the first-boot setup driver
    "acceptance_session",  # projects/indium/tools/, the acceptance walk's driver
    "indium_run_session",  # projects/indium/tools/, the installed run's driver
    "console_password_session",  # projects/indium/tools/, the console password boot's driver
    "builder_session",  # projects/indium/tools/, the builder image's driver
    "disk_session",  # projects/rperf/tools/, the disk bench's driver
    "manifest",  # projects/ritz/manifest.py, the ritz.toml schema
    "packages",  # projects/ritz/packages.py, rz lib pack / install
    "package_link",  # projects/ritz/package_link.py, the link swap
    "cache",  # projects/ritz/cache.py, the closure store
    "build_pipeline",  # projects/ritz/build_pipeline.py
    "build_testrun",  # projects/ritz/build_testrun.py, the Σ line
    "build_cli",  # projects/ritz/build_cli.py, the argparse surface
    "producers",  # projects/ritz/producers.py, rllvm/razm routing
    "cas",  # projects/ritz/cas.py, the artifact store (cas._TARGET pins)
    "compiler_identity",  # projects/ritz/ritz0/, the compiler hash
    "module_interface",  # projects/ritz/ritz0/, what an importer sees of a module
    "parser",  # projects/ritz/ritz0/parser.py
    "emitter",  # projects/ritz/ritz0/emitter/, fn_cache's COMPILER_HASH
    "apply_string_migration",
    "check_liveness",
    "audit_string_literals",
    "check_doc_examples",
    "ritz1_ir_identity",
    "ritz1_text_ratchet",
    "ritz1_out_status",  # tools/ritz1_out_status.py, the status + out-param survey
    "check_no_s_strings",
    "check_unused_imports",
    "check_compiler_names",  # tools/check_compiler_names.py, the retired-name gate
    "check_test_tempdirs",
    "check_test_budget",
    "check_suite_count",
    "cpu_calibrate",
    "example_tests",
    "job_sizing",  # tools/job_sizing.py, the cgroup memory job cap
    "toolchain_tarball",  # tools/, the published toolchain artifact
    "toolchain_gate",  # tools/, the gate's consumer of it
    "compiler_closure",  # tools/compiler_closure.py, the compiler-closure key
    "compiler_ledger",  # tools/compiler_ledger.py, the proven-closure ledger
    "release_cut",  # tools/, the release-seed registry's writer
    "repro_check",  # tools/repro_check.py, the reproducible-build gate
    "known_failures",  # tools/known_failures.py, the known-failures schema
    "compiler_names",  # projects/ritz/compiler_names.py, the --compiler names
    "exec_tmpdir",
    "likely_tests",
    "program_fuzz",  # tools/program_fuzz.py, random programs through every compiler
    "python_deps",
    "ritz0_scope",  # tools/ritz0_scope.py, the gate's diff scope
    "compiler_scope",  # tools/compiler_scope.py, may a gate skip the bootstrap
    "gate_scope",  # tools/gate_scope.py, what a path gates
    "report_full_run",  # .github/scripts/report_full_run.py, a red scheduled run's task
    "ritz1_arch",
    "ritz1_ratchet",  # tools/ritz1_ratchet.py, the M1.3 thresholds
    "ritzlib_layers",
    "ritzlib_modules",
    "run_regression_matrix",
    "ritz1_unit",
    "smoke",
    "smoke_stack",
    "shellcheck_tool",  # ritz0/harness/, the pinned shellcheck
    "tracked",  # ritz0/harness/, tracked files for the ratchets
    "refusal_parity",  # tools/refusal_parity.py, the refusal replay
    "refusal_capture",  # ritz0/harness/, its capture hook
    "ritz0_inproc",  # ritz0/harness/, the forked ritz0 the replay compiles with
    "sweep_pytest_tmp",  # ages out /tmp/pytest-of-$USER
    "standard_report",  # docs/STANDARD.md's conformance report
    "toml_corpus",  # tools/toml_corpus.py, the tomllib corpus reference
    "undefined_names",  # tools/undefined_names.py, the F821 ratchet
    "ticket_refs",  # tools/ticket_refs.py, the census of tickets in comments
    "check_duplicates",  # tools/check_duplicates.py, the duplicate-fn census
    "duplicate_exemptions",  # tools/duplicate_exemptions.py, the matches that are not copies
    "raw_allowlist",  # tools/raw_allowlist.py, where raw syscalls and asm may stand
    # ritz0's compiler and ritz/resolve.py, on sys.path by the test that
    # imports them (test_nexus_r59_worlds.py)
    "ritz0",
    "move_walk",
    "ritz_ast",
    "import_resolver",
    "resolve",
    "builder_matrix",  # tools/builder_matrix.py, the builder-matrix package list
    "builder_src_key",  # tools/builder_src_key.py, the image's content key
    "stage_tree",  # projects/builder/stage_tree.py, on sys.path by builder_src_key.py
    "wifi_ap",  # projects/harland/tools/, the simulated radio's access point
    "fbcon_screen",  # projects/harland/tools/, the screendump decoder
    "stall_dump",  # projects/harland/tools/, the kernel state of a stopped guest
    "dns_sys_phase",  # projects/harland/tools/, the /sys/net/dns boot phase
    "shell_session",  # projects/harland/tools/, the rzsh console driver it builds on
    "netd_crash_session",  # projects/harland/tools/, the crash-netd boot session
    "login_session",  # projects/harland/tools/, the login boot's session, whose logout a test drives
    "deckard_session",  # projects/harland/tools/, the deckard boot session (its line batching)
    "boot_suite",  # projects/harland/tools/, the boot-suite log splitter
    "suite_checks",  # projects/harland/tools/, what a suite test's log must say
    "suite_drivers",  # projects/harland/tools/, the host's side of a suite test
    "vcpu_steal",  # projects/harland/tools/, the host's steal of a QEMU guest's vCPU threads
    "session_suite",  # projects/harland/tools/, the suites typed at rzsh
    "session_guest",  # projects/harland/tools/, the guest a session suite boots
    "esp_image",  # projects/harland/inventory/, the ESP image tool
    "prism_m1",  # projects/indium/tools/, the split session's boot driver
    "prism_session",  # projects/indium/tools/, the Prism boot driver
    "prism_art",  # projects/indium/tools/, what the Prism session draws from its art
    "splash_art",  # projects/indium/tools/, the loader's boot splash, scaled at build time
    "splash_screen",  # projects/harland/tools/, the boot splash's screendump check
    "indium_build",  # projects/indium/tools/, the image planner and stager
    "indium_version",  # projects/indium/tools/, the image's one version
    "indium_repo",  # projects/indium/tools/, the package repository's publisher
    "repo_store",  # projects/indium/tools/, where the publisher keeps a channel
    "rzpkg",  # projects/indium/tools/, the .rzpkg archive
    "package_pool",  # projects/indium/tools/, the image build's package pool
    "elf_strip",  # projects/indium/tools/, a /bin program without its symbol tables
    "mkec2disk",  # projects/indium/tools/, the EC2 and release disk packer
    "ec2_ami",  # projects/indium/tools/, the release's EC2 AMI
    "rebuild_cause",  # projects/indium/tools/, why rz rebuilt a binary it built before
    "pkgkeys",  # projects/harland/tools/, the package and release signing chain
    "mkinitramfs",  # projects/harland/tools/, the initramfs packer
    "check_call_paths",  # projects/harland/tools/, the kernel's banned call paths
}

# Packages under tools/ whose modules are scanned too. smoke_stack is a package
# of modules; it must not leave the check.
PACKAGES = ["smoke_stack"]

# Distribution name -> module name, where they differ.
DIST_TO_MODULE = {
    "pyyaml": "yaml",
    "pytest-xdist": "xdist",
}


def _declared_modules() -> set[str]:
    mods: set[str] = set()
    for req in REQUIREMENTS:
        if not req.is_file():
            continue
        for line in req.read_text().split("\n"):
            line = line.split("#")[0].strip()
            if not line:
                continue
            # strip version specifiers and environment markers
            dist = re.split(r"[<>=!;\[ ]", line, maxsplit=1)[0].strip().lower()
            if not dist:
                continue
            mods.add(DIST_TO_MODULE.get(dist, dist.replace("-", "_")))
    return mods


def _top_level_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                names.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import — local by definition
                continue
            if node.module:
                names.add(node.module.split(".")[0])
    return names


def test_requirements_files_exist():
    assert (RITZ_ROOT / "requirements.txt").is_file()
    assert (RITZ_ROOT / "requirements-dev.txt").is_file(), (
        "requirements-dev.txt is missing; tooling deps have nowhere to be declared"
    )


def test_every_third_party_import_under_tools_is_declared():
    stdlib = set(sys.stdlib_module_names)
    declared = _declared_modules()
    undeclared: dict[str, set[str]] = {}

    for path in sorted(TOOLS.glob("*.py")) + sorted(p for pkg in PACKAGES for p in (TOOLS / pkg).glob("*.py")):
        for mod in _top_level_imports(path):
            if mod in stdlib or mod in LOCAL_MODULES or mod in declared:
                continue
            undeclared.setdefault(str(path.relative_to(TOOLS)), set()).add(mod)

    assert not undeclared, (
        "third-party imports not declared in requirements.txt or "
        f"requirements-dev.txt: {undeclared}\n"
        "A developer venv that happens to have them is not a declaration — "
        "CI installs only what these files list."
    )


def test_the_check_can_actually_fail(tmp_path, monkeypatch):
    """A floor never observed failing is indistinguishable from no floor."""
    fake_tools = tmp_path / "tools"
    fake_tools.mkdir()
    (fake_tools / "thing.py").write_text("import definitely_not_declared\n")
    reqs = tmp_path / "requirements.txt"
    reqs.write_text("pytest>=8.0\n")

    monkeypatch.setattr(sys.modules[__name__], "TOOLS", fake_tools)
    monkeypatch.setattr(sys.modules[__name__], "REQUIREMENTS", [reqs])

    stdlib = set(sys.stdlib_module_names)
    declared = _declared_modules()
    found = {
        m
        for p in fake_tools.glob("*.py")
        for m in _top_level_imports(p)
        if m not in stdlib and m not in LOCAL_MODULES and m not in declared
    }
    assert found == {"definitely_not_declared"}


def test_pyyaml_specifically_is_declared():
    """The concrete regression. ci_local.py cannot run without it."""
    assert "yaml" in _declared_modules(), (
        "PyYAML is imported by tools/ci_local.py but not declared; "
        "this is the exact break that turned main red"
    )


def test_ci_installs_the_dev_requirements():
    """Declaring it is not enough — CI has to install the file.

    Every `pip install` step in CI must pull in requirements-dev.txt, not just
    the one job that happens to run tools-unit today. Jobs move, and so do
    steps: the install lives in the composite .github/actions/setup action
    every job uses (AGAST #1838), so read the workflows and the actions.
    """
    github = RITZ_ROOT.parents[1] / ".github"
    files = sorted(github.glob("workflows/*.yml")) + sorted(github.glob("actions/*/action.yml"))
    assert files, github
    install_lines = [
        ln for f in files for ln in f.read_text().split("\n")
        if "pip install" in ln and "requirements.txt" in ln
    ]
    assert install_lines, f"no pip install step found in {[str(f) for f in files]}"
    missing = [ln.strip() for ln in install_lines
               if "requirements-dev.txt" not in ln]
    assert not missing, (
        f"install steps that do not pull in requirements-dev.txt: {missing}"
    )
