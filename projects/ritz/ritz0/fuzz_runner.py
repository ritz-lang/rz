#!/usr/bin/env python3
"""Build and run a package's `[[fuzz]]` targets (AGAST #5230).

A fuzz binary has the test binary's shape (test_runner.py): the target file
compiled in fuzz mode (`ritz0 --fuzz-table`) emits the `[[fuzz]]` table and
`_start`, and ritzunit's driver (`src/fuzz_main.ritz`) is the `main` that
iterates it. Every execution runs in a forked child, so a crash, an overflow
stop, a timeout or the memory cap is a finding rather than a dead campaign.

`./rz fuzz <project> [target]` builds and runs one campaign. `./rz test`
builds each target and runs it with `--replay`, which feeds every corpus and
crash file through the target with no mutation: CI stays deterministic.
"""

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, List

import test_runner

RITZ0_DIR = Path(__file__).resolve().parent
RITZ0_PY = RITZ0_DIR / "ritz0.py"
FUZZ_MAIN = test_runner.RITZUNIT_ROOT / "src" / "fuzz_main.ritz"


# ---------------------------------------------------------------------------
# Discovery: `fuzz/<target>.ritz` is one target; `fuzz/<target>/` is its data.
# ---------------------------------------------------------------------------

def discover_targets(pkg_dir: Path) -> List[Path]:
    """The package's fuzz target files, sorted. No `fuzz/` means none."""
    fuzz_dir = Path(pkg_dir) / "fuzz"
    if not fuzz_dir.is_dir():
        return []
    return sorted(fuzz_dir.glob("*.ritz"))


def target_name(path: Path) -> str:
    """The name in `fuzz/<name>.ritz`, which also names its directories."""
    return Path(path).stem


def target_dir(pkg_dir: Path, name: str) -> Path:
    return Path(pkg_dir) / "fuzz" / name


# ---------------------------------------------------------------------------
# Build: the target in fuzz mode + ritzunit's fuzz driver
# ---------------------------------------------------------------------------

def _fuzz_sources() -> List[str]:
    """ritzunit's source closure, rooted at the fuzz driver (not bin_main)."""
    deps, roots = test_runner._ritzunit_import_context()
    return test_runner.collect_all_source_files(
        str(FUZZ_MAIN), project_root=str(test_runner.RITZUNIT_ROOT),
        dependencies=deps, source_roots=roots)


def _compile_target(source_path: str, harness_path: str, harness_ll: str,
                    project_root: Optional[Path],
                    dependencies,
                    compiler: str = "ritz0") -> Optional[str]:
    """Compile the target file in fuzz mode (`--fuzz-table`); an error or None."""
    if compiler != "ritz0":
        return test_runner._ritz1_compile(compiler, harness_path, harness_ll,
                                          project_root, dependencies, "--fuzz-table")
    cmd = [sys.executable, str(RITZ0_PY), harness_path, "-o", harness_ll, "--fuzz-table"]
    if dependencies:
        deps_json = {name: {"path": str(spec.path), "sources": spec.sources}
                     for name, spec in dependencies.items()}
        cmd.extend(["--deps", json.dumps(deps_json)])
    if project_root:
        cmd.extend(["--project-root", str(project_root)])
    roots = test_runner.harness_source_roots(source_path or harness_path, project_root)
    cmd.extend(["--sources", json.dumps(roots)])
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return f"ritz0 failed for the fuzz target: {result.stderr}"
    test_runner._build_module().relay_compiler_warnings(result.stderr)
    return None


def build_fuzz_binary(source_path: str, tmpdir: str,
                      compiler: str = "ritz0") -> tuple[Optional[str], Optional[str]]:
    """Compile and link one target's fuzz binary in `tmpdir`: (exe, error)."""
    project_root, dep_files, error, dependencies = test_runner.setup_test_environment(
        source_path, tmpdir)
    if error:
        return None, error
    dep_files = dep_files or []

    try:
        runner_sources = _fuzz_sources()
    except Exception as e:  # noqa: BLE001 -- reported as the target's failure
        return None, f"ritzunit import resolution failed: {e}"
    test_plan = test_runner._package_plan(dep_files, dependencies, project_root, compiler)
    runner_deps, _roots = test_runner._ritzunit_import_context()
    runner_plan = test_runner._package_plan(runner_sources, runner_deps,
                                            test_runner.RITZUNIT_ROOT, compiler,
                                            decided=test_plan.swaps)

    ll_cache = {}
    _compiled, error = test_runner.compile_dependencies(
        test_plan.compiled(dep_files), tmpdir, ll_cache,
        dependencies=dependencies, project_root=project_root, compiler=compiler,
        # The target's dependencies count edges too, so the campaign sees the
        # parser's branches, not just the fuzz function's.
        extra_flags=("--fuzz-counters",))
    if error:
        return None, error

    runner_objects, error = test_runner.build_runner_objects(
        tmpdir, ll_cache, dep_files, compiler, plan=runner_plan,
        sources=runner_sources, driver=FUZZ_MAIN)
    if error:
        return None, error
    error = test_runner._write_scratch_archives(test_plan.swaps, tmpdir, ll_cache)
    if error:
        return None, error
    dep_objects = [ll_cache[str(Path(f).resolve())] for f in test_plan.own]

    harness_ll = os.path.join(tmpdir, "fuzz_main.ll")
    harness_path = os.path.join(tmpdir, Path(source_path).name)
    Path(harness_path).write_text(
        test_runner.strip_main_from_source(Path(source_path).read_text()))
    error = _compile_target(source_path, harness_path, harness_ll, project_root,
                            dependencies, compiler)
    if error:
        return None, error.replace(harness_path, str(source_path))
    harness_obj = os.path.join(tmpdir, "fuzz_target.rzu.o")
    error = test_runner._build_module().compile_ll_to_obj(
        Path(harness_ll), Path(harness_obj), Path(source_path))
    if error:
        return None, error

    objects = list(dict.fromkeys(dep_objects + runner_objects))
    return test_runner._link(objects + [harness_obj],
                             os.path.join(tmpdir, "fuzz"),
                             [str(s.path()) for s in test_plan.swaps])


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def _run(exe: str, args: List[str]) -> int:
    # A killed process has a negative return code; it is a failed campaign,
    # not a status below EXIT_OK that `max` would hide.
    status = subprocess.run([exe, *args], check=False).returncode
    return 1 if status < 0 else status


def campaign_args(runs: Optional[int], seed: Optional[int],
                  seconds: Optional[int], timeout_ms: Optional[int],
                  memory_mb: Optional[int], corpus: Path, crashes: Path,
                  dict_path: Optional[Path]) -> List[str]:
    args: List[str] = []
    if runs is not None:
        args += ["--runs", str(runs)]
    if seed is not None:
        args += ["--seed", str(seed)]
    if seconds is not None:
        args += ["--time", str(seconds)]
    if timeout_ms is not None:
        args += ["--timeout", str(timeout_ms)]
    if memory_mb is not None:
        args += ["--mem", str(memory_mb)]
    args += ["--corpus", str(corpus), "--crashes", str(crashes)]
    if dict_path is not None and dict_path.is_file():
        args += ["--dict", str(dict_path)]
    return args


def fuzz_project(pkg_dir: Path, target: Optional[str] = None, *,
                 compiler: str = "ritz0", runs: Optional[int] = None,
                 seed: Optional[int] = None, seconds: Optional[int] = None,
                 timeout_ms: Optional[int] = None,
                 memory_mb: Optional[int] = None) -> int:
    """Build and run `pkg_dir`'s targets (or the one called `target`)."""
    targets = discover_targets(pkg_dir)
    if target is not None:
        targets = [t for t in targets if target_name(t) == target]
    if not targets:
        where = "" if target is None else f" called '{target}'"
        print(f"rz fuzz: no fuzz target{where} under {pkg_dir / 'fuzz'}",
              file=sys.stderr)
        return 1

    status = 0
    for source in targets:
        name = target_name(source)
        data = target_dir(pkg_dir, name)
        corpus = data / "corpus"
        crashes = data / "crashes"
        crashes.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=f"rz-fuzz-{name}-") as tmp:
            exe, error = build_fuzz_binary(str(source), tmp, compiler)
            if error:
                print(f"rz fuzz: {name}: {error}", file=sys.stderr)
                return 1
            args = campaign_args(runs, seed, seconds, timeout_ms, memory_mb,
                                 corpus, crashes, data / "dict")
            status = max(status, _run(exe, args))
    return status


@dataclass
class ReplayResult:
    """What `--replay` found: an artefact that misbehaves fails the test run."""
    targets: int = 0
    ran: int = 0
    findings: int = 0
    failures: List[str] = field(default_factory=list)


def replay_package(pkg_dir: Path, compiler: str = "ritz0") -> ReplayResult:
    """Replay every corpus and crash file of every target in `pkg_dir`.

    The fuzz binary is built by the same compiler as the package's test
    binaries, so `rz test --compiler ritz1_bootstrap` replays what that
    compiler's campaign found.
    """
    result = ReplayResult()
    for source in discover_targets(pkg_dir):
        name = target_name(source)
        data = target_dir(pkg_dir, name)
        with tempfile.TemporaryDirectory(prefix=f"rz-fuzz-{name}-") as tmp:
            exe, error = build_fuzz_binary(str(source), tmp, compiler)
            result.targets += 1
            if error:
                result.failures.append(f"{name}: {error}")
                continue
            args = ["--replay", "--corpus", str(data / "corpus"),
                    "--crashes", str(data / "crashes")]
            proc = subprocess.run([exe, *args], check=False, capture_output=True,
                                  text=True)
            result.ran += _replayed_count(proc.stdout)
            if proc.returncode != 0:
                result.findings += 1
                detail = (proc.stderr or proc.stdout).strip().splitlines()
                result.failures.append(
                    f"{name}: replay found a misbehaving corpus or crash input"
                    + (f" ({detail[-1]})" if detail else ""))
    return result


def _replayed_count(stdout: str) -> int:
    """The driver's `N input(s)` from its replay summary line."""
    for line in stdout.splitlines():
        if "replayed" in line:
            parts = line.split()
            for i, part in enumerate(parts):
                if part.isdigit() and i + 1 < len(parts) and parts[i + 1].startswith("input"):
                    return int(part)
    return 0
