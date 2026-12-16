#!/usr/bin/env python3
"""Build and run a package's `[[bench]]` files (AGAST #5249).

A bench binary has the test binary's shape (test_runner.py): the bench file
compiled in bench mode (`ritz0 --bench-table`) emits the `[[bench]]` table and
`_start`, and ritzunit's driver (`src/bench_main.ritz`) is the `main` that
iterates it. Each bench gets a fresh Bencher, warms up, then samples until its
time budget; the driver reports median, p95, min, MAD and ops/s.

`./rz bench <project> [filter]` builds and runs them. `--save <name>` stores
the results as JSON under the package's `bench/`, and `--compare <name>
--threshold 10%` fails the command when a bench's median got slower by more
than the threshold. `./rz test` runs every bench once with `--smoke`, so a
bench that no longer builds or traps fails the package without being timed.

The bench file, its dependencies and ritzunit's driver are built by one
compiler, `--compiler` (default ritz1, as `rz test`). ritz0's `--bench-table`
and ritz1's emit the same table; a package that only ritz1 can compile
(buddhafinger) therefore benchmarks under the compiler it already needs.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import test_runner

RITZ0_DIR = Path(__file__).resolve().parent
RITZ0_PY = RITZ0_DIR / "ritz0.py"
BENCH_MAIN = test_runner.RITZUNIT_ROOT / "src" / "bench_main.ritz"

SAVE_VERSION = 1
DEFAULT_THRESHOLD = "10%"
# The compiler that builds a bench binary. ritz1 is the workspace default
# (`rz test`), and the only one that compiles every package; ritz0 remains
# selectable for a package it alone can build.
DEFAULT_COMPILER = "ritz1"


# ---------------------------------------------------------------------------
# Discovery: `bench/<name>.ritz` is one bench file.
# ---------------------------------------------------------------------------

def discover_files(pkg_dir: Path) -> List[Path]:
    """The package's bench files, sorted. No `bench/` means none."""
    bench_dir = Path(pkg_dir) / "bench"
    if not bench_dir.is_dir():
        return []
    return sorted(bench_dir.glob("*.ritz"))


def has_benches(pkg_dir: Path) -> bool:
    """True when the package has at least one bench file (a plain glob)."""
    return bool(discover_files(pkg_dir))


# ---------------------------------------------------------------------------
# Build: the file in bench mode + ritzunit's bench driver
# ---------------------------------------------------------------------------

def _bench_sources() -> List[str]:
    """ritzunit's source closure, rooted at the bench driver (not bin_main)."""
    deps, roots = test_runner._ritzunit_import_context()
    return test_runner.collect_all_source_files(
        str(BENCH_MAIN), project_root=str(test_runner.RITZUNIT_ROOT),
        dependencies=deps, source_roots=roots)


def _compile_bench(source_path: str, harness_path: str, harness_ll: str,
                   project_root: Optional[Path], dependencies,
                   compiler: str = DEFAULT_COMPILER) -> Optional[str]:
    """Compile the file in bench mode (`--bench-table`); an error or None."""
    if compiler != "ritz0":
        return test_runner._ritz1_compile(compiler, harness_path, harness_ll,
                                          project_root, dependencies,
                                          "--bench-table")
    cmd = [sys.executable, str(RITZ0_PY), harness_path, "-o", harness_ll,
           "--bench-table"]
    if dependencies:
        deps_json = {name: {"path": str(spec.path), "sources": spec.sources}
                     for name, spec in dependencies.items()}
        cmd.extend(["--deps", json.dumps(deps_json)])
    if project_root:
        cmd.extend(["--project-root", str(project_root)])
    roots = test_runner.harness_source_roots(source_path or harness_path,
                                             project_root)
    cmd.extend(["--sources", json.dumps(roots)])
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return f"ritz0 failed for the bench file: {result.stderr}"
    test_runner._build_module().relay_compiler_warnings(result.stderr)
    return None


def build_bench_binary(source_path: str, tmpdir: str,
                       compiler: str = DEFAULT_COMPILER
                       ) -> Tuple[Optional[str], Optional[str]]:
    """Compile and link one file's bench binary in `tmpdir`: (exe, error).

    Every module -- the bench file, its package's sources and ritzunit's
    driver -- is built by `compiler`, as `rz test` builds a test binary.
    """
    project_root, dep_files, error, dependencies = test_runner.setup_test_environment(
        source_path, tmpdir)
    if error:
        return None, error
    dep_files = dep_files or []

    try:
        runner_sources = _bench_sources()
    except Exception as e:  # noqa: BLE001 -- reported as the file's failure
        return None, f"ritzunit import resolution failed: {e}"
    test_plan = test_runner._package_plan(dep_files, dependencies, project_root,
                                          compiler)
    runner_deps, _roots = test_runner._ritzunit_import_context()
    runner_plan = test_runner._package_plan(runner_sources, runner_deps,
                                            test_runner.RITZUNIT_ROOT, compiler,
                                            decided=test_plan.swaps)

    ll_cache = {}
    _compiled, error = test_runner.compile_dependencies(
        test_plan.compiled(dep_files), tmpdir, ll_cache,
        dependencies=dependencies, project_root=project_root, compiler=compiler)
    if error:
        return None, error

    runner_objects, error = test_runner.build_runner_objects(
        tmpdir, ll_cache, dep_files, compiler, plan=runner_plan,
        sources=runner_sources, driver=BENCH_MAIN)
    if error:
        return None, error
    error = test_runner._write_scratch_archives(test_plan.swaps, tmpdir, ll_cache)
    if error:
        return None, error
    dep_objects = [ll_cache[str(Path(f).resolve())] for f in test_plan.own]

    harness_ll = os.path.join(tmpdir, "bench_main.ll")
    harness_path = os.path.join(tmpdir, Path(source_path).name)
    Path(harness_path).write_text(
        test_runner.strip_main_from_source(Path(source_path).read_text()))
    error = _compile_bench(source_path, harness_path, harness_ll, project_root,
                           dependencies, compiler)
    if error:
        return None, error.replace(harness_path, str(source_path))
    harness_obj = os.path.join(tmpdir, "bench_target.rzu.o")
    error = test_runner._build_module().compile_ll_to_obj(
        Path(harness_ll), Path(harness_obj), Path(source_path))
    if error:
        return None, error

    objects = list(dict.fromkeys(dep_objects + runner_objects))
    return test_runner._link(objects + [harness_obj],
                             os.path.join(tmpdir, "bench"),
                             [str(s.path()) for s in test_plan.swaps])


# ---------------------------------------------------------------------------
# Results: the driver's one-JSON-object-per-line report
# ---------------------------------------------------------------------------

def result_key(source: Path, name: str) -> str:
    """A bench's stable name across files: `<file stem>/<bench name>`."""
    return f"{Path(source).stem}/{name}"


def parse_report(stdout: str) -> List[dict]:
    """The driver's `--json` lines, in report order."""
    out = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        out.append(json.loads(line))
    return out


def run_file(source: Path, filter_expr: Optional[str], budget_ms: Optional[int],
             smoke: bool = False,
             compiler: str = DEFAULT_COMPILER,
             clock: Optional[str] = None
             ) -> Tuple[List[dict], Optional[str]]:
    """Build `source` and run its bench binary; (results, error).

    `clock` is the driver's `--clock`: None for its default (the monotonic
    clock), `cpu` to time the bench thread's CPU time. The binary runs in the
    package directory, as a test binary does: a bench opens the package's
    files (a font, a fixture) by paths relative to it.
    """
    with tempfile.TemporaryDirectory(prefix=f"rz-bench-{source.stem}-") as tmp:
        exe, error = build_bench_binary(str(source), tmp, compiler)
        if error:
            return [], error
        args: List[str] = []
        if smoke:
            args.append("--smoke")
        else:
            args.append("--json")
        if filter_expr:
            args += ["--filter", filter_expr]
        if budget_ms is not None:
            args += ["--time", str(budget_ms)]
        if clock is not None:
            args += ["--clock", clock]
        package = Path(source).resolve().parent.parent
        proc = subprocess.run([exe, *args], check=False, capture_output=True,
                              text=True, cwd=package)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip().splitlines()
            return [], (f"bench binary exited {proc.returncode}"
                        + (f" ({detail[-1]})" if detail else ""))
        if smoke:
            return [{"name": line.split(maxsplit=1)[1]} for line in
                    proc.stdout.splitlines() if line.startswith("ok ")], None
        return parse_report(proc.stdout), None


# ---------------------------------------------------------------------------
# Save and compare
# ---------------------------------------------------------------------------

def threshold_percent(text: str) -> Tuple[Optional[int], Optional[str]]:
    """`10%` or `10` as 10; (value, error)."""
    m = re.fullmatch(r"\s*(\d+)\s*%?\s*", str(text))
    if not m:
        return None, f"--threshold takes a percentage such as 10%: got {text!r}"
    return int(m.group(1)), None


def regressions(baseline: Dict[str, dict], current: Dict[str, dict],
                threshold_pct: int) -> List[Tuple[str, int, int, int]]:
    """(key, baseline median, current median, percent) for each regression.

    A regression is a current median more than `threshold_pct` above the
    baseline's. A bench with no baseline, or a baseline no current run
    reproduced, is reported separately by the caller and is not a regression.
    """
    out = []
    for key in sorted(current):
        if key not in baseline:
            continue
        base = int(baseline[key]["median_ns"])
        now = int(current[key]["median_ns"])
        if base <= 0:
            continue
        percent = (now * 100) // base - 100
        # Integer comparison: now > base * (1 + p/100), without a float.
        if now * 100 > base * (100 + threshold_pct):
            out.append((key, base, now, percent))
    return out


def save_path(pkg_dir: Path, name: str) -> Path:
    """Where `--save NAME` writes: `<package>/bench/<NAME>.json`.

    NAME is a plain file name: a path separator is a usage error, not a way
    to write outside the package.
    """
    return Path(pkg_dir) / "bench" / f"{name}.json"


def load_results(path: Path) -> Tuple[Optional[Dict[str, dict]], Optional[str]]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        return None, f"cannot read {path}: {e}"
    if not isinstance(data, dict) or data.get("version") != SAVE_VERSION:
        return None, f"{path} is not a version-{SAVE_VERSION} bench result file"
    benches = data.get("benches")
    if not isinstance(benches, dict):
        return None, f"{path} has no benches table"
    return benches, None


def write_results(path: Path, benches: Dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": SAVE_VERSION, "benches": benches},
                               sort_keys=True, indent=2) + "\n")


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def collect(pkg_dir: Path, filter_expr: Optional[str] = None,
            budget_ms: Optional[int] = None,
            compiler: str = DEFAULT_COMPILER,
            clock: Optional[str] = None
            ) -> Tuple[Dict[str, dict], List[str]]:
    """Run every bench file in `pkg_dir`; (keyed results, failures)."""
    results: Dict[str, dict] = {}
    failures: List[str] = []
    for source in discover_files(pkg_dir):
        report, error = run_file(source, filter_expr, budget_ms,
                                 compiler=compiler, clock=clock)
        if error:
            failures.append(f"{source.stem}: {error}")
            continue
        for row in report:
            key = result_key(source, row["name"])
            results[key] = row
    return results, failures


def print_result(key: str, row: dict) -> None:
    print(f"bench {key}: {row['median_ns']} ns/op "
          f"(p95 {row['p95_ns']}, min {row['min_ns']}, mad {row['mad_ns']}), "
          f"{row['ops_per_sec']} ops/s")
    sys.stdout.flush()


def bench_project(pkg_dir: Path, filter_expr: Optional[str] = None, *,
                  save: Optional[str] = None, compare: Optional[str] = None,
                  threshold: str = DEFAULT_THRESHOLD,
                  budget_ms: Optional[int] = None,
                  compiler: str = DEFAULT_COMPILER,
                  clock: Optional[str] = None) -> int:
    """Build and run `pkg_dir`'s benches; save and/or compare as asked."""
    pkg_dir = Path(pkg_dir)
    if not has_benches(pkg_dir):
        print(f"rz bench: no bench files under {pkg_dir / 'bench'}",
              file=sys.stderr)
        return 1
    threshold_pct, error = threshold_percent(threshold)
    if error:
        print(f"rz bench: {error}", file=sys.stderr)
        return 1

    results, failures = collect(pkg_dir, filter_expr, budget_ms, compiler,
                                clock=clock)
    for key in sorted(results):
        print_result(key, results[key])
    if failures:
        for failure in failures:
            print(f"rz bench: {failure}", file=sys.stderr)
        return 1
    if not results:
        print("rz bench: no benchmark matched the filter", file=sys.stderr)
        return 1

    if save is not None:
        if "/" in save or os.sep in save:
            print(f"rz bench: --save takes a plain name, not {save!r}",
                  file=sys.stderr)
            return 1
        path = save_path(pkg_dir, save)
        write_results(path, results)
        print(f"saved {len(results)} result(s) to {path}")

    status = 0
    if compare is not None:
        if "/" in compare or os.sep in compare:
            print(f"rz bench: --compare takes a plain name, not {compare!r}",
                  file=sys.stderr)
            return 1
        baseline, error = load_results(save_path(pkg_dir, compare))
        if error:
            print(f"rz bench: {error}", file=sys.stderr)
            return 1
        for key in sorted(results):
            if key not in baseline:
                print(f"new {key}")
        for key in sorted(baseline):
            if key not in results:
                print(f"missing {key}")
        found = regressions(baseline, results, threshold_pct)
        for key, base, now, percent in found:
            print(f"regression {key}: {base} -> {now} ns/op "
                  f"(+{percent}%, threshold {threshold_pct}%)")
        if found:
            status = 1
        else:
            print(f"no regression over {threshold_pct}%")
    return status


def smoke_package(pkg_dir: Path,
                  compiler: str = DEFAULT_COMPILER) -> Tuple[int, List[str]]:
    """Run every bench once, untimed: (count, failures).

    `./rz test` calls this with the compiler that test run uses, so a bench
    that no longer builds or traps fails the package.
    """
    count = 0
    failures: List[str] = []
    for source in discover_files(pkg_dir):
        report, error = run_file(source, None, None, smoke=True,
                                 compiler=compiler)
        if error:
            failures.append(f"{source.stem}: {error}")
            continue
        count += len(report)
    return count, failures
