"""Running a package's tests: `build.py test` and `rz test`'s units.

Split out of build.py (AGAST #3632): test-file discovery, one file's run
(in-process or as a `ritz0 --test` child) and its verdict, the Σ line, and
the `--unit-plan` / `--unit-file` entry points `rz test --all -j N`
schedules. build.py re-exports all of it.
"""

import importlib.util
import os
import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import bounded_run
from build_pipeline import (RITZ0, build_package, relay_compiler_warnings,
                            test_env_for_files)
from manifest import (discover_test_files, plan_binaries, spec_test_files,
                      wants_convenience_link)


_HARNESS_SUMMARY = re.compile(r"(\d+) passed, (\d+) failed(?:, (\d+) errored)?(?:, (\d+) skipped)?")


def failure_lines(stdout: str) -> list[str]:
    """The "Failures:" block of a `ritz0 --test` report, one line each.

    test_runner.run_files ends its report with "Failures:" and one
    "  - <test fn>: exited with code N" (or "crashed with signal S",
    "timeout") per failed test, its output indented under it. build.py
    echoed only lines containing "FAIL" or "assertion", which none of those
    contain, so a gate log said "7 passed, 1 failed" and never which test
    or why (AGAST #4052). Lines lose the report's two-space indent.
    """
    lines: list[str] = []
    in_block = False
    for line in stdout.splitlines():
        if line == "Failures:":
            in_block, lines = True, []  # the last block wins
        elif in_block and line.startswith("  "):
            lines.append(line[2:])
        elif in_block:
            in_block = False
    return lines


def classify_test_file(returncode: int, stdout: str) -> tuple[str, int, int]:
    """Classify one `ritz0 --test <file>` run as (status, passed, failed).

    status is one of:
      pass   exited 0, printed a harness summary, at least one test ran (or
             skipped), none failed
      fail   the harness ran and at least one test failed
      error  non-zero exit, no harness summary, or "K errored": a file
             that did not compile or link (AGAST #3795), or a crash
      empty  exited 0 and ran ZERO tests: neither passed nor skipped

    `empty` is a failure, not a pass (AGAST #1345). `ritz0 --test` prints
    "0 passed, 0 failed" and exits 0 for a file with no [[test]] function,
    and this used to be reported as "✓ file — 0 passed". A test file that
    cannot fail cannot be told apart from one that does not exist.
    """
    passed = failed = errored = skipped = 0
    seen = False
    for line in stdout.splitlines():
        m = _HARNESS_SUMMARY.search(line)
        if m:  # last matching line wins
            passed, failed = int(m.group(1)), int(m.group(2))
            errored = int(m.group(3) or 0)
            skipped = int(m.group(4) or 0)
            seen = True
    # A file that did not build ran no test: not an assertion failure.
    if errored > 0:
        return "error", passed, failed
    # Checked BEFORE the exit code: `ritz0 --test` exits 1 when a test fails.
    # The old inline parser tested `returncode != 0` first, so every
    # assertion failure was reported as a compile failure and the Σ line's
    # "failed" count could only ever be 0.
    if failed > 0:
        return "fail", passed, failed
    if returncode != 0 or not seen:
        return "error", passed, failed
    # Zero passes is "empty" only when nothing else ran either: a file whose
    # only tests skipped is not a file with no tests.
    if passed == 0 and skipped == 0:
        return "empty", passed, failed
    return "pass", passed, failed


def format_duration_ms(ms: int) -> str:
    """A duration with a unit, so it cannot be read as a pass count.

    Always seconds, three decimals: `wall 0.004s` and `wall 12.345s` parse
    the same way, and a file under 15s is a number under 15.
    """
    return f"{ms / 1000:.3f}s"


# ritzunit's per-test duration at or above which the file line names it.
SLOW_TEST_MS = 1000
_BINARY_MS = re.compile(r"^binary_ms (\d+)$")
_SLOW_TEST = re.compile(r"^slow (\S+) (\d+)$")
_BINARY_TIMEOUT = re.compile(r"^binary_timeout (\d+)$")


def parse_report_timings(stdout: str) -> tuple[Optional[int], list[tuple[str, int]]]:
    """`(binary_ms, slow tests)` from the lines `run_files` prints.

    `binary_ms` is None when the binary did not report a duration (it did
    not build, or it produced no JSON). `slow` is `(name, duration_ms)` for
    each test at or over one second, in report order.
    """
    binary = None
    slow: list[tuple[str, int]] = []
    for line in (stdout or "").splitlines():
        line = line.strip()
        m = _BINARY_MS.match(line)
        if m:
            binary = int(m.group(1))
            continue
        m = _SLOW_TEST.match(line)
        if m:
            ms = int(m.group(2))
            if ms >= SLOW_TEST_MS:
                slow.append((m.group(1), ms))
    return binary, slow


def binary_timeout_from_report(stdout: str) -> Optional[int]:
    """The run budget the test binary was killed at, from `run_files`'
    `binary_timeout N` line; None when it finished."""
    for line in (stdout or "").splitlines():
        m = _BINARY_TIMEOUT.match(line.strip())
        if m:
            return int(m.group(1))
    return None


def _timing_suffix(wall_ms: int, binary_ms: Optional[int]) -> str:
    """` — wall <file unit> — binary <test binary>` for one verdict line."""
    shown = 0 if binary_ms is None else binary_ms
    return (f" — wall {format_duration_ms(wall_ms)}"
            f" — binary {format_duration_ms(shown)}")


def _print_slow_tests(slow: list[tuple[str, int]]) -> None:
    for name, ms in slow:
        print(f"        {name} {format_duration_ms(ms)}")


def skipped_from_summary(stdout: str) -> int:
    """`N` from the harness's last "..., N skipped" summary, else 0.

    A skipped test could not run (a missing reference program) and is neither
    a pass nor a failure; `./rz test` still prints how many there were.
    """
    skipped = 0
    for line in stdout.splitlines():
        m = _HARNESS_SUMMARY.search(line)
        if m:
            skipped = int(m.group(4) or 0)
    return skipped


def _file_outcome(status: str, passed: int, failed: int, wall_ms: int,
                  binary_ms: Optional[int], slow: list[tuple[str, int]],
                  skipped: int = 0) -> dict:
    return {
        "status": status,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "wall_ms": wall_ms,
        "binary_ms": 0 if binary_ms is None else binary_ms,
        "slow": [{"name": name, "duration_ms": ms} for name, ms in slow],
    }


def format_test_summary(n_files: int, tests_passed: int, tests_failed: int,
                        n_fail: int, n_error: int, n_empty: int,
                        n_timeout: int, suite_ms: Optional[int] = None,
                        tests_skipped: int = 0) -> str:
    """The Σ line for a package's .ritz test files.

    The headline counts FILES that did not pass. It used to read

        Σ 255 passed, 0 failed, 3 compile-failed, 0 timed-out

    and "0 failed" beside three compile failures reads as green to anyone
    scanning a log (AGAST #1345). A file that failed to compile has not
    passed. Zero counts are left out, so nothing prints "0 failed".

    `suite_ms`, when given, appends the suite's wall-clock total (`— suite
    1.234s`). Callers that predate the field omit it and the line is unchanged.
    """
    not_passing = n_fail + n_error + n_empty + n_timeout
    skipped_note = f", {tests_skipped} skipped" if tests_skipped else ""
    if not_passing == 0:
        line = f"  Σ ✓ {n_files} of {n_files} files passed ({tests_passed} tests{skipped_note})"
    else:
        parts = []
        if n_fail:
            parts.append(f"{n_fail} with failing tests ({tests_failed} failed)")
        if n_error:
            parts.append(f"{n_error} compile-failed")
        if n_empty:
            parts.append(f"{n_empty} with no [[test]] functions")
        if n_timeout:
            parts.append(f"{n_timeout} timed-out")
        ok = n_files - not_passing
        line = (f"  Σ ✗ {not_passing} of {n_files} files FAILED: {', '.join(parts)}"
                f" | {ok} file(s) passed, {tests_passed} tests passed{skipped_note}")
    if suite_ms is not None:
        line += f" — suite {format_duration_ms(suite_ms)}"
    return line


def per_file_timeout() -> int:
    """Seconds a test file's binary may run (RITZ_TEST_TIMEOUT, default 180,
    test_runner.run_timeout's knob). 180 s covers the slow elliptic-curve
    bigint tests on a debug build. Building the binary is not charged to it:
    see per_file_build_timeout."""
    return int(os.environ.get("RITZ_TEST_TIMEOUT", "180"))


BUILD_TIMEOUT_ENV = "RITZ_TEST_BUILD_TIMEOUT"
# A cold build compiles the file's whole import closure, one ritz0 process
# per module: ritz1/test/test_array_src.ritz took 147 s cold at load 5-20 on
# 12 cores and over 180 s at load 14, against ~10 s warm.
BUILD_TIMEOUT_DEFAULT = 900

# Slack on top of the run budget for the bound around a whole file unit: the
# binary's own bound (test_runner.run_test_binary) fires first and is the
# verdict; this one catches a harness wedged after the binary exits.
RUN_GRACE_S = 30


def per_file_build_timeout() -> int:
    """Seconds building a test file's binary may take: BUILD_TIMEOUT_ENV."""
    return bounded_run.env_seconds(BUILD_TIMEOUT_ENV, BUILD_TIMEOUT_DEFAULT)


@dataclass
class _TestRun:
    """What one `ritz0 --test <file>` printed, and its exit code."""
    returncode: int
    stdout: str
    stderr: str


@dataclass
class _TimedOut:
    """A file unit stopped by its time budget; `why` names the budget."""
    why: str


def _ritz0_test_subprocess(tfile: Path, pkg_dir: Path, test_env: dict,
                           timeout: int, compiler: str,
                           update_snapshots: bool = False,
                           name_filter: Optional[str] = None) -> _TestRun | _TimedOut:
    """`ritz0 --test <tfile>` as a child process.

    The child bounds its binary's run with `timeout` itself; this bound
    covers the build and the run together, so a timeout here cannot say which.
    """
    bound = per_file_build_timeout() + timeout + RUN_GRACE_S
    cmd = [sys.executable, str(RITZ0), "--test", str(tfile)]
    if compiler != "ritz0":
        cmd += ["--compiler", compiler]
    if update_snapshots:
        cmd.append("--update-snapshots")
    if name_filter:
        cmd += ["--test-filter", name_filter]
    try:
        r = subprocess.run(cmd, cwd=pkg_dir, env=test_env, capture_output=True,
                           text=True, timeout=bound)
    except subprocess.TimeoutExpired:
        return _TimedOut(f"TIMEOUT after {bound}s building and running the test "
                         f"binary ({BUILD_TIMEOUT_ENV} + RITZ_TEST_TIMEOUT)")
    return _TestRun(r.returncode, r.stdout, r.stderr)


_TEST_RUNNER = None

# The build.py module object (set by build.py on import), which stands for
# the whole build system; given to test_runner, which loads build.py itself
# otherwise.
BUILD_MODULE = None


def _test_runner():
    """ritz0/test_runner.py, imported once (RITZ0_DIR is on sys.path)."""
    global _TEST_RUNNER
    if _TEST_RUNNER is None:
        import importlib
        tr = importlib.import_module("test_runner")
        # It loads build.py for the store key and object flags; in this
        # process that is already imported (build.py sets BUILD_MODULE).
        if tr._BUILD_MODULE is None and BUILD_MODULE is not None:
            tr._BUILD_MODULE = BUILD_MODULE
        _TEST_RUNNER = tr
    return _TEST_RUNNER


def _can_run_in_process() -> bool:
    """The in-process timeout is a SIGALRM, which only the main thread gets."""
    return threading.current_thread() is threading.main_thread()


class _TestFileTimeout(BaseException):
    """Raised by SIGALRM. A BaseException, so run_files' per-file `except
    Exception` cannot turn the timeout into an ordinary failure."""


def _ritz0_test_in_process(tfile: Path, pkg_dir: Path, test_env: dict,
                           timeout: int, compiler: str,
                           update_snapshots: bool = False,
                           name_filter: Optional[str] = None) -> _TestRun | _TimedOut:
    """What `ritz0 --test <tfile>` would print, without starting it.

    AGAST #1915: the subprocess cost a second interpreter, ritz0.py's imports
    and test_runner's on every file unit, ~0.7 s per file before any work.
    test_runner.run_files is the code `ritz0 --test` runs, so the report (and
    classify_test_file's verdict) is the same. The child ran in pkg_dir with
    test_env (integration tests `fork/exec ./binary`); so does this, and both
    are put back afterwards.

    Two budgets, one SIGALRM: per_file_build_timeout() while the binary is
    built, then `timeout` (plus RUN_GRACE_S) once test_runner says it is
    built. On expiry the alarm unwinds the run, subprocess.run kills whatever
    child was running, and the result is a _TimedOut naming the budget.
    """
    import contextlib
    import io

    tr = _test_runner()
    tfile = tfile.resolve()  # relative to our cwd, not pkg_dir
    out, err = io.StringIO(), io.StringIO()
    old_cwd, old_env = os.getcwd(), os.environ.copy()

    build_budget = per_file_build_timeout()
    phase = {"why": f"TIMEOUT after {build_budget}s building the test binary "
                    f"({BUILD_TIMEOUT_ENV})"}

    def on_alarm(_signum, _frame):
        raise _TestFileTimeout()

    def on_built():
        phase["why"] = f"TIMEOUT after {timeout}s running the test binary"
        signal.setitimer(signal.ITIMER_REAL, timeout + RUN_GRACE_S)

    old_handler = signal.signal(signal.SIGALRM, on_alarm)
    try:
        try:
            signal.setitimer(signal.ITIMER_REAL, build_budget)
            os.environ.clear()
            os.environ.update(test_env)
            os.chdir(pkg_dir)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = tr.run_files([str(tfile)], compiler=compiler,
                                  update_snapshots=update_snapshots,
                                  on_built=on_built, name_filter=name_filter)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
    except _TestFileTimeout:
        return _TimedOut(phase["why"])
    finally:
        signal.signal(signal.SIGALRM, old_handler)
        os.chdir(old_cwd)
        os.environ.clear()
        os.environ.update(old_env)
    return _TestRun(rc, out.getvalue(), err.getvalue())


# A test binary's snapshot notes: files --update-snapshots rewrote, and
# files on disk nothing used. They arrive on the run's stderr (stdout is the
# report); relay only these lines, as relay_compiler_warnings does warnings.
_SNAPSHOT_NOTE_PREFIXES = ("snapshot updated: ", "stale snapshot: ")


def relay_snapshot_lines(stderr: str) -> None:
    for line in (stderr or "").splitlines():
        if line.startswith(_SNAPSHOT_NOTE_PREFIXES):
            print(line)


def run_test_file(tfile: Path, pkg_dir: Path, test_env: dict,
                  timeout: int, compiler: str = "ritz0",
                  update_snapshots: bool = False,
                  name_filter: Optional[str] = None) -> dict:
    """Run one `ritz0 --test <tfile>` and print its verdict line(s).

    In-process on the main thread (AGAST #1915), as a `ritz0.py --test` child
    otherwise; both run test_runner.run_files and print the same report.

    `compiler` builds the test binary (`--compiler`, AGAST #1908): with a
    ritz1-family compiler, ritz0.py only drives the harness; every object in
    the binary, ritzunit's included, is compiled by `compiler`.

    Returns {"status", "passed", "failed"}, status being one of
    classify_test_file's statuses or "timeout". Shared by the serial loop
    in run_tests and by the `--unit-file` entry point, so a file's verdict
    and its printed lines are identical in both modes.

    Execution CWD matters for integration tests that `fork/exec ./binary`
    (see tier1/01_hello's test_hello_output). We run from pkg_dir so those
    relative paths work; imports still resolve via RITZ_PATH (env-based,
    not CWD-based — see ritz0/import_resolver.py).
    """
    t0 = time.perf_counter()
    run = _ritz0_test_in_process if _can_run_in_process() else _ritz0_test_subprocess
    result = run(Path(tfile), Path(pkg_dir), test_env, timeout, compiler,
                 update_snapshots, name_filter)
    wall_ms = int(round((time.perf_counter() - t0) * 1000))
    if isinstance(result, _TimedOut):
        print(f"    ⏱  {tfile.name} — {result.why}{_timing_suffix(wall_ms, None)}")
        return _file_outcome("timeout", 0, 0, wall_ms, None, [])
    binary_timeout = binary_timeout_from_report(result.stdout)
    if binary_timeout is not None:
        print(f"    ⏱  {tfile.name} — TIMEOUT after {binary_timeout}s running the "
              f"test binary{_timing_suffix(wall_ms, binary_timeout * 1000)}")
        return _file_outcome("timeout", 0, 0, wall_ms, binary_timeout * 1000, [])

    relay_compiler_warnings(result.stderr)
    relay_snapshot_lines(result.stderr)
    status, file_passed, file_failed = classify_test_file(
        result.returncode, result.stdout)
    binary_ms, slow = parse_report_timings(result.stdout)
    skipped = skipped_from_summary(result.stdout)
    suffix = _timing_suffix(wall_ms, binary_ms)
    outcome = _file_outcome(status, file_passed, file_failed, wall_ms, binary_ms,
                            slow, skipped)
    skip_note = f", {skipped} skipped" if skipped else ""

    if status == "empty":
        print(f"    ✗ {tfile.name} — ran 0 tests: no [[test]] functions "
              f"(a test file that cannot fail is not a test){suffix}")
    elif status == "error":
        # Compile / link / runtime failure before harness summary
        err_first = compile_failure_reason(result.stdout, result.stderr)
        print(f"    ✗ {tfile.name} — {err_first}{suffix}")
    elif status == "fail":
        # Compiled and ran but some tests failed: name each one and how it
        # failed, from the report's "Failures:" block.
        print(f"    ✗ {tfile.name} — {file_passed} passed, {file_failed} failed"
              f"{skip_note}{suffix}")
        _print_slow_tests(slow)
        for line in failure_lines(result.stdout):
            print(f"        {line}")
    else:
        print(f"    ✓ {tfile.name} — {file_passed} passed{skip_note}{suffix}")
        _print_slow_tests(slow)
    return outcome


_DID_NOT_BUILD = re.compile(r"^\s*- .*?: did not build: (.+)$")
_HARNESS_SUMMARY_LINE = re.compile(r"^\s*\d+ passed, \d+ failed")
# Long enough for an absolute path plus the message: the harness's reason
# names the file absolutely, and under a gate tree's pytest tmpdir the path
# alone passed the old 200-char cut, dropping the diagnostic.
_REASON_MAX = 1000


def _compile_failure_reason(stdout: str, stderr: str) -> str:
    """The most actionable line of a test file that did not build or run.

    In order: the first line on stderr naming an error, case-insensitively,
    so the compiler's "Error in <file>: ..." matches (AGAST #1324, #3795);
    the harness's own `- <file>: did not build: <diagnostic>` line, since
    stderr does not always carry the diagnostic (a ritz1 child writes to
    fd 2 directly, past an in-process redirect) (AGAST #2210); the first
    such line on stdout; the last line. The harness's "0 passed, 0 failed,
    1 errored" summary names no reason and is never taken.
    """
    stdout, stderr = stdout or "", stderr or ""

    def first_error_line(text: str) -> str:
        for line in text.splitlines():
            if _HARNESS_SUMMARY_LINE.match(line):
                continue
            low = line.lower()
            if any(tag in low for tag in (
                "cannot select", "fatal error", "error", "valueerror:",
                "unknown function", "illegal instruction", "segmentation fault",
            )):
                return line.strip()
        return ""

    reason = first_error_line(stderr)
    if reason:
        return reason
    for line in stdout.splitlines():
        m = _DID_NOT_BUILD.match(line)
        if m:
            return m.group(1).strip()
    reason = first_error_line(stdout)
    if reason:
        return reason
    blob = (stderr + stdout).strip()
    return blob.splitlines()[-1] if blob else "(no output)"


def compile_failure_reason(stdout: str, stderr: str) -> str:
    """_compile_failure_reason, cut to _REASON_MAX (one huge line, e.g. an
    IR dump, must not flood the test listing)."""
    return _compile_failure_reason(stdout, stderr)[:_REASON_MAX]


def summarize_file_outcomes(outcomes: list[dict],
                           suite_ms: Optional[int] = None) -> str:
    """The Σ line for a list of run_test_file outcomes.

    `suite_ms` is the suite wall clock. When the caller does not pass one
    and the outcomes carry `wall_ms` (a parallel unit listing), the total is
    their sum. Outcomes from before timings existed omit both, and the line
    stays the count-only form.
    """
    by = lambda s: sum(1 for o in outcomes if o["status"] == s)  # noqa: E731
    # Assertion counts only from files whose harness summary was trusted,
    # exactly as the serial loop always counted them.
    counted = [o for o in outcomes if o["status"] in ("pass", "fail")]
    if suite_ms is None and any("wall_ms" in o for o in outcomes):
        suite_ms = sum(int(o.get("wall_ms") or 0) for o in outcomes)
    return format_test_summary(
        n_files=len(outcomes),
        tests_passed=sum(o["passed"] for o in counted),
        tests_failed=sum(o["failed"] for o in counted),
        tests_skipped=sum(o.get("skipped", 0) for o in counted),
        n_fail=by("fail"),
        n_error=by("error"),
        n_empty=by("empty"),
        n_timeout=by("timeout"),
        suite_ms=suite_ms,
    )


def _replace_symlink(link: Path, target: str) -> None:
    """Point `link` at `target`, atomically (a parallel unit of the same
    run may be reading the dir)."""
    try:
        if os.readlink(link) == target:
            return
    except OSError:
        pass
    tmp = link.with_name(f".{link.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(target)
    os.replace(tmp, link)


def test_run_dir(pkg_dir: Path, config: dict, out_dir: Path) -> Path:
    """The cwd a package's test files and test.sh run in (AGAST #3831).

    Integration tests fork/exec `./<name>` from cwd, so a plain package runs
    in pkg_dir, where build_package linked `<pkg>/<name>` to its binary.

    A package reached through another tree's symlink builds into a per-root
    `out_dir` outside pkg_dir and gets no `<pkg>/<name>` link (#3818): the
    package dir is shared, and the link there would be whichever tree built
    last. Its tests run in `<out_dir>/../cwd-<profile>/` instead, a shadow
    of the package holding one symlink per package entry (not `build/`, nor
    a binary's `<name>`) plus `<name>` -> this root's binary. Nothing of
    this run is written into the shared dir; files a test writes in its cwd
    land in the shadow.
    """
    if out_dir.is_relative_to(pkg_dir):
        return pkg_dir
    run_dir = out_dir.parent / f"cwd-{out_dir.name}"
    run_dir.mkdir(parents=True, exist_ok=True)
    binaries = {b.name for b in plan_binaries(pkg_dir, config).buildable
                if wants_convenience_link(b)}
    wanted = {name: str(out_dir / name) for name in binaries}
    for entry in pkg_dir.iterdir():
        if entry.name != "build" and entry.name not in wanted:
            wanted[entry.name] = str(entry)
    for name, target in wanted.items():
        _replace_symlink(run_dir / name, target)
    for stale in run_dir.iterdir():   # entries the package does not have
        if stale.is_symlink() and stale.name not in wanted:
            stale.unlink(missing_ok=True)
    return run_dir


# The environment variable that names the run's compiler to test.sh, which
# has no --compiler of its own.
TEST_SH_COMPILER_ENV = "RZ_TEST_COMPILER"


def run_test_sh(pkg_dir: Path, compiler: str) -> bool:
    """Run pkg_dir/test.sh (caller checks it exists) with cwd pkg_dir, which
    is test_run_dir's dir, and RZ_TEST_COMPILER set to `compiler`; print its
    verdict."""
    print(f"  🧪 Running test.sh...")
    result = bounded_run.child(
        ["bash", str(pkg_dir / "test.sh")],
        cwd=pkg_dir,
        env={**os.environ, TEST_SH_COMPILER_ENV: compiler},
        capture_output=True, text=True
    )
    if result.returncode == 0:
        print(f"    ✓ test.sh passed")
        return True
    print(f"  ✗ test.sh failed:")
    if result.stdout:
        print(result.stdout)
    if result.stderr:
        print(result.stderr)
    return False


def run_spec_tests(pkg_dir: Path, config: dict, compiler: str,
                   run_dir: Path, use_cache: bool,
                   update_snapshots: bool) -> bool:
    """The spec tier, after the build: only the `[test] spec` files, and no
    fuzz replay, benches, test.sh or ticket pin. A package with no spec list
    passes on its build alone."""
    files = spec_test_files(pkg_dir, config)
    if files is None:
        print("  spec tier: no [test] spec list, build only")
        return True
    print(f"  🧪 Running {len(files)} .ritz test file(s)...")
    test_env = test_env_for_files(use_cache)
    timeout = per_file_timeout()
    t0 = time.perf_counter()
    outcomes = [run_test_file(t, run_dir, test_env, timeout, compiler,
                              update_snapshots)
                for t in files]
    suite_ms = round((time.perf_counter() - t0) * 1000)
    print(summarize_file_outcomes(outcomes, suite_ms=suite_ms))
    return all(o["status"] == "pass" for o in outcomes)


def run_tests(pkg_dir: Path, config: dict, compiler: str = "ritz0",
              run_dir: Optional[Path] = None, use_cache: bool = True,
              update_snapshots: bool = False, tier: str = "train") -> bool:
    """Run tests for a package with `compiler`, with cwd `run_dir`
    (test_run_dir; default pkg_dir). `tier="spec"` runs only the
    `[test] spec` files (run_spec_tests).

    Every test binary is built by `compiler`: the test file in test mode,
    its dependencies and ritzunit (AGAST #1908). Before that, ritz1 had no
    test mode and its files were reported as NOT run (#1500): a ritz1 run
    must never fall back to ritz0.
    """
    run_dir = run_dir or pkg_dir
    if tier == "spec":
        return run_spec_tests(pkg_dir, config, compiler, run_dir, use_cache,
                              update_snapshots)
    all_passed = True
    tests_found = False

    ritz_tests = discover_test_files(pkg_dir, config)

    if ritz_tests:
        tests_found = True
        print(f"  🧪 Running {len(ritz_tests)} .ritz test file(s)...")
        # ritz0 --test compiles a test-harness binary and then EXECUTES it.
        # We run files ONE AT A TIME rather than passing all files to a single
        # ritz0 invocation: a single shared 5-minute deadline could
        # kill the whole suite when any one file (e.g. ed25519, p256) was
        # slow to optimize, AND a single compile-time failure (e.g. an unknown
        # intrinsic) would terminate the batch before later files could run.
        # Per-file invocations cost a bit more on Python startup but give
        # accurate aggregate results and let one bad file fail in isolation.
        # (`rz test --all -j N` runs these same per-file units concurrently
        # across the workspace via --unit-file.)
        test_env = test_env_for_files(use_cache)
        timeout = per_file_timeout()
        t0 = time.perf_counter()
        outcomes = [run_test_file(t, run_dir, test_env, timeout, compiler,
                                  update_snapshots)
                    for t in ritz_tests]
        suite_ms = int(round((time.perf_counter() - t0) * 1000))
        if any(o["status"] != "pass" for o in outcomes):
            all_passed = False
        print(summarize_file_outcomes(outcomes, suite_ms=suite_ms))

    # Replay every fuzz target's corpus and crash files, with no mutation.
    # A misbehaving stored input fails the package just as a
    # failing test does; the campaign itself runs through `rz fuzz`.
    if has_fuzz_targets(pkg_dir):
        tests_found = True
        count = len(list((pkg_dir / "fuzz").glob("*.ritz")))
        print(f"  🧪 Replaying {count} fuzz target(s)...")
        if not replay_fuzz(pkg_dir, compiler):
            all_passed = False

    # Run every [[bench]] once, untimed. A bench that fails to
    # build, or traps, fails the package as a failing test does; the timing
    # itself is `rz bench`'s.
    if has_bench_files(pkg_dir):
        tests_found = True
        if not smoke_benches(pkg_dir, compiler):
            all_passed = False

    # Run test.sh if it exists
    if (pkg_dir / "test.sh").exists():
        tests_found = True
        if not run_test_sh(run_dir, compiler):
            all_passed = False

    if not tests_found:
        print(f"  ⚠ No tests found, skipping")

    if not ticket_refs_hold(pkg_dir):
        all_passed = False

    return all_passed


def ticket_refs_hold(pkg_dir: Path) -> bool:
    """The package's ticket references in comments are within its pin
    (tools/ticket_refs.py); it prints each breach."""
    spec = importlib.util.spec_from_file_location(
        "ticket_refs", Path(__file__).resolve().parent / "tools" / "ticket_refs.py")
    ticket_refs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ticket_refs)
    return ticket_refs.check(*ticket_refs.package_counts(pkg_dir))


_FUZZ_RUNNER = None


def has_fuzz_targets(pkg_dir: Path) -> bool:
    """True when `pkg_dir/fuzz` holds at least one target file.

    A plain glob, not an import of fuzz_runner (which loads the test runner):
    every package's unit-plan asks this, and almost none has a fuzz target.
    """
    fuzz_dir = pkg_dir / "fuzz"
    return fuzz_dir.is_dir() and any(fuzz_dir.glob("*.ritz"))


def _fuzz_runner():
    """ritz0/fuzz_runner.py, imported once. Its build path is test_runner's."""
    global _FUZZ_RUNNER
    if _FUZZ_RUNNER is None:
        ritz0_dir = Path(__file__).resolve().parent / "ritz0"
        if str(ritz0_dir) not in sys.path:
            sys.path.insert(0, str(ritz0_dir))
        import fuzz_runner
        _FUZZ_RUNNER = fuzz_runner
    return _FUZZ_RUNNER


_BENCH_RUNNER = None


def has_bench_files(pkg_dir: Path) -> bool:
    """True when `pkg_dir/bench` holds at least one bench file.

    A plain glob, not an import of bench_runner (which loads the test
    runner): almost none of the packages' unit-plans have benches.
    """
    bench_dir = pkg_dir / "bench"
    return bench_dir.is_dir() and any(bench_dir.glob("*.ritz"))


def _bench_runner():
    """ritz0/bench_runner.py, imported once. Its build path is test_runner's."""
    global _BENCH_RUNNER
    if _BENCH_RUNNER is None:
        ritz0_dir = Path(__file__).resolve().parent / "ritz0"
        if str(ritz0_dir) not in sys.path:
            sys.path.insert(0, str(ritz0_dir))
        import bench_runner
        _BENCH_RUNNER = bench_runner
    return _BENCH_RUNNER


def smoke_benches(pkg_dir: Path, compiler: str = "ritz1") -> bool:
    """Run every bench once; print the run's verdict; True when all ran.

    The one set of lines both the serial test run and the `--unit-bench`
    worker print, so `rz test --all` reads like `rz test <package>`.
    `compiler` builds each bench binary, as it builds the test binaries.
    """
    count, failures = _bench_runner().smoke_package(pkg_dir, compiler)
    for failure in failures:
        print(f"    ✗ bench: {failure}")
    mark = "✓" if not failures else "✗"
    print(f"    {mark} bench: ran {count} benchmark(s)")
    return not failures


def replay_fuzz(pkg_dir: Path, compiler: str = "ritz0") -> bool:
    """Run every fuzz target's corpus and crash files; print the verdict.

    True when every stored input still behaves; False when one crashes,
    times out, returns non-zero or the target no longer builds.
    """
    result = _fuzz_runner().replay_package(pkg_dir, compiler)
    for failure in result.failures:
        print(f"    ✗ {failure}")
    ok = not result.failures
    mark = "✓" if ok else "✗"
    print(f"    {mark} fuzz: replayed {result.ran} input(s) "
          f"across {result.targets} target(s)")
    return ok


# --- `rz test --all -j N` units ------------------------------
#
# The workspace `rz` schedules a package's test run as independent units on
# one bounded worker pool, so files from different packages (and different
# files of one package) run concurrently:
#
#   --unit-plan PATH     build the package (exactly what `test` builds) and
#                        write the plan: which test files to run, whether
#                        test.sh exists. Exit 0 iff the build succeeded and
#                        the files can be run with this compiler.
#   --unit-file F        run ONE test file (no build); write its outcome to
#                        --unit-result. Exit 0 iff it passed.
#   --unit-test-sh       run test.sh only (no build).
#
# Each unit prints exactly the lines the serial `test` prints for that step
# (same helpers), and `rz` prints the buffered units back in serial order with
# the same Σ line (summarize_file_outcomes), so the verdict and the log read
# the same in both modes. Discovery stays here (discover_test_files); `rz`
# never globs test files itself.


def unit_plan(pkg_dir: Path, config: dict, plan_path: Path, *,
              keep_artifacts: bool, use_cache: bool,
              profile_name: Optional[str], compiler: str,
              invoked_as: Optional[Path] = None) -> int:
    """Build step of a package's test run; writes the plan JSON.

    `invoked_as` is build_package's: through a foreign symlink the build goes
    to a per-root dir, and the units run in test_run_dir (AGAST #3831).

    Mirrors cmd_test's per-package build branch and run_tests' preamble:
    a failed build runs nothing (built=false), and test.sh still runs.
    """
    import json
    pkg_name = config["package"]["name"]
    built = True
    if config.get("build", {}).get("test_only", False):
        print(f"📦 {pkg_name} (test-only)")
    else:
        result = build_package(pkg_dir, config, keep_artifacts=keep_artifacts,
                               use_cache=use_cache, profile_name=profile_name,
                               compiler=compiler, invoked_as=invoked_as)
        if not result.ok:
            print(f"  ✗ Failed to build {pkg_name}: {result.summary()}",
                  file=sys.stderr)
            built = False

    files: list[Path] = []
    if built:
        files = discover_test_files(pkg_dir, config)
    plan = {
        "built": built,
        "files": [str(f) for f in files],
        "test_sh": built and (pkg_dir / "test.sh").exists(),
        "fuzz": built and has_fuzz_targets(pkg_dir),
        "bench": built and has_bench_files(pkg_dir),
    }
    plan_path.write_text(json.dumps(plan))
    return 0 if built else 1


def unit_file(run_dir: Path, tfile: Path, result_path: Path,
              compiler: str = "ritz0", use_cache: bool = True,
              update_snapshots: bool = False,
              name_filter: Optional[str] = None) -> int:
    """Run one test file with cwd `run_dir` (test_run_dir); write its
    run_test_file outcome as JSON. `name_filter` (`--unit-filter`) runs only
    the tests ritzunit's `-f` selects."""
    import json
    outcome = run_test_file(tfile, run_dir, test_env_for_files(use_cache),
                            per_file_timeout(), compiler, update_snapshots,
                            name_filter)
    result_path.write_text(json.dumps(outcome))
    return 0 if outcome["status"] == "pass" else 1


def unit_fuzz(pkg_dir: Path, compiler: str = "ritz0") -> int:
    """Replay one package's fuzz corpus and crashes (the --unit-fuzz unit).

    Prints the same lines the serial `run_tests` prints, so the parallel
    sweep's log reads like the serial one (AGAST #1809, #5230)."""
    return 0 if replay_fuzz(pkg_dir, compiler) else 1


def unit_bench(pkg_dir: Path, compiler: str = "ritz1") -> int:
    """Run every bench once, untimed (the --unit-bench unit).

    Prints the same lines the serial `run_tests` prints (AGAST #5249)."""
    return 0 if smoke_benches(pkg_dir, compiler) else 1
