"""AGAST #1868: a test binary is the test file + ritzunit, and ritzunit is right.

`ritz0 --test` builds one binary per test file: the file compiled in test mode
(its `[[test]]` table, LANGUAGE_SPEC §17.1) linked with ritzunit's runner as
`main`, run once with `--json`. These tests drive that path end to end and pin
the ritzunit defects the ticket names:

  (c) discovery is the `[[test]]` attribute, not the `test_` name prefix;
  (d) the exit status is 0/1, not the failure count mod 256;
  (e) a test that prints cannot corrupt the --json report;
  and a test returning 256 fails, crashes and timeouts are attributed to
  their test, the runner's own symbols cannot clash with the program's.
"""

import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).parents[1].resolve()
RITZ_DIR = RITZ0_DIR.parent
sys.path.insert(0, str(RITZ0_DIR))

import test_runner  # noqa: E402


@pytest.mark.integration
def test_case_timeout_is_configurable_from_the_environment():
    """AGAST #5476: the 10 s per-test bound is sized for one CI runner; a
    shared gate host raises it, and unset keeps the default."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); "
            "import test_runner; print(test_runner.TEST_TIMEOUT_MS)")
    base = {k: v for k, v in os.environ.items()
            if k != "RITZ_TEST_CASE_TIMEOUT_MS"}

    def value(env):
        r = subprocess.run([sys.executable, "-c", code, str(RITZ0_DIR)],
                           capture_output=True, text=True, env=env)
        assert r.returncode == 0, r.stderr
        return int(r.stdout.strip())

    assert value(base) == 10000
    assert value({**base, "RITZ_TEST_CASE_TIMEOUT_MS": "30000"}) == 30000


@pytest.mark.integration
def test_the_binary_run_budget_is_configurable_and_reports_a_timeout(
        tmp_path, monkeypatch):
    """AGAST #5540: RITZ_TEST_TIMEOUT bounds the test binary's run, not its
    build, and a binary that hits it is marked timed out, not merely failed."""
    monkeypatch.delenv("RITZ_TEST_TIMEOUT", raising=False)
    assert test_runner.run_timeout() == 180
    monkeypatch.setenv("RITZ_TEST_TIMEOUT", "1")
    assert test_runner.run_timeout() == 1
    wedged = tmp_path / "wedged"
    wedged.write_text("#!/bin/sh\nexec sleep 30\n")
    wedged.chmod(0o755)
    result = test_runner.run_test_binary(str(wedged))
    assert result.timed_out_s == 1
    assert result[:2] == (0, 1)


@pytest.mark.unit
def test_on_built_is_called_between_the_build_and_the_run(tmp_path, monkeypatch):
    """The caller's switch from the build budget to the run budget."""
    t = tmp_path / "test_x.ritz"
    t.write_text("[[test]]\nfn test_a() -> i32\n    0\n")
    order = []
    monkeypatch.setattr(test_runner, "build_test_binary",
                        lambda *a: (order.append("build"), ("exe", None))[1])
    monkeypatch.setattr(test_runner, "run_test_binary",
                        lambda *a, **k: (order.append("run"),
                                         test_runner.FileResult(1, 0, []))[1])
    test_runner.run_test_file(str(t), on_built=lambda: order.append("built"))
    assert order == ["build", "built", "run"]


# Every test builds and runs a binary.

# Every test below runs both sequentially and under `-j 4`, so
# crash, timeout and output attribution are pinned for the pool too. This is
# the `-j` value `_run` and test_runner add to every run (None: no `-j`).
_jobs = None


@pytest.fixture(params=[None, 4], ids=["seq", "j4"], autouse=True)
def jobs(request, monkeypatch):
    global _jobs
    _jobs = request.param
    if request.param is not None:
        base = test_runner.runner_args
        monkeypatch.setattr(test_runner, "runner_args",
                            lambda *a, **k: base(*a, **k) + ["-j", str(request.param)])
    yield request.param
    _jobs = None


@pytest.fixture
def package(tmp_path, monkeypatch):
    """Write a package with `test/<name>.ritz` (and optional `src/` modules)."""
    monkeypatch.setenv("RITZ_PATH", str(RITZ_DIR))
    (tmp_path / "ritz.toml").write_text(textwrap.dedent(f"""\
        [package]
        name = "harness_case"
        version = "0.1.0"
        sources = ["src"]

        [dependencies]
        ritzlib = {{ path = "{RITZ_DIR / 'ritzlib'}", sources = ["."] }}
        """))
    (tmp_path / "test").mkdir()
    (tmp_path / "src").mkdir()

    def write(source: str, modules: dict = None) -> Path:
        for name, text in (modules or {}).items():
            (tmp_path / "src" / f"{name}.ritz").write_text(textwrap.dedent(text))
        test_file = tmp_path / "test" / "test_case.ritz"
        test_file.write_text(textwrap.dedent(source))
        return test_file

    return write


def _binary(test_file: Path, tmp_path: Path) -> str:
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    exe, error = test_runner.build_test_binary(str(test_file), str(scratch))
    assert error is None, error
    return exe


def _run(exe: str, *args: str) -> subprocess.CompletedProcess:
    extra = ["-j", str(_jobs)] if _jobs is not None else []
    return subprocess.run([exe, *args, *extra], capture_output=True, timeout=120)


@pytest.mark.integration
def test_attribute_not_name_prefix_decides_what_runs(package, tmp_path):
    """(c) `fn test_helper` is not a test; `[[test]] fn check_x` is."""
    exe = _binary(package("""\
        fn test_helper_returns_failure() -> i32
            1

        [[test]]
        fn check_x() -> i32
            test_helper_returns_failure() - 1
        """), tmp_path)
    proc = _run(exe, "--json")
    report = json.loads(proc.stdout)
    assert [t["name"] for t in report["tests"]] == ["check_x"]
    assert report["tests"][0]["status"] == "pass"
    assert proc.returncode == 0


@pytest.mark.integration
def test_three_hundred_failures_exit_nonzero(package, tmp_path):
    """(d) ritzunit exited with the failure count: 256 failures exited 0."""
    tests = "".join(f"[[test]]\nfn fails_{i}() -> i32\n    1\n\n" for i in range(300))
    test_file = package(tests)
    proc = _run(_binary(test_file, tmp_path), "--json")
    report = json.loads(proc.stdout)
    assert report["summary"]["failed"] == 300
    assert len(report["tests"]) == 300, "no silent cap on recorded results"
    assert proc.returncode == 1

    assert test_runner.run_test_file(str(test_file))[:2] == (0, 300)


@pytest.mark.integration
def test_printing_tests_leave_json_parseable(package, tmp_path):
    """(e) Child output used to go straight to the runner's stdout."""
    exe = _binary(package("""\
        import ritzlib.io
        import ritzlib.sys

        [[test]]
        fn prints_and_passes() -> i32
            prints("{ not json\\n")
            0

        [[test]]
        fn prints_and_fails() -> i32
            prints("quote \\" backslash \\\\ tab \\t bell ")
            var bell: [1]u8
            bell[0] = 7
            sys_write(1, @bell[0], 1)
            prints(" done\\n")
            eprints("on stderr\\n")
            3
        """), tmp_path)
    proc = _run(exe, "--json")
    report = json.loads(proc.stdout)  # the assertion: it parses
    by_name = {t["name"]: t for t in report["tests"]}
    assert "output" not in by_name["prints_and_passes"]
    failed = by_name["prints_and_fails"]
    assert failed["exit_code"] == 3
    assert failed["output"] == 'quote " backslash \\ tab \t bell \x07 done\non stderr\n'


@pytest.mark.integration
def test_human_output_shows_a_failing_tests_output(package, tmp_path):
    exe = _binary(package("""\
        import ritzlib.io

        [[test]]
        fn says_why() -> i32
            eprints("the reason\\n")
            1
        """), tmp_path)
    proc = _run(exe, "--no-color")
    assert proc.returncode == 1
    assert b"the reason" in proc.stdout


@pytest.mark.integration
def test_result_256_fails(package, tmp_path):
    """An exit status keeps 8 bits: a test returning 256 used to pass."""
    test_file = package("""\
        [[test]]
        fn returns_256() -> i32
            256

        [[test]]
        fn returns_256_wide() -> i64
            256
        """)
    passed, failed, failures = test_runner.run_test_file(str(test_file))
    assert (passed, failed) == (0, 2), failures


def _run_filtered(exe: str, monkeypatch, pattern: str, timeout_ms: int):
    """test_runner.run_test_binary on the tests `-f pattern` selects."""
    monkeypatch.setattr(test_runner, "TEST_TIMEOUT_MS", timeout_ms)
    base = test_runner.runner_args
    monkeypatch.setattr(test_runner, "runner_args",
                        lambda *a, **k: base(*a, **k) + ["-f", pattern])
    try:
        return test_runner.run_test_binary(exe)
    finally:
        monkeypatch.setattr(test_runner, "runner_args", base)


@pytest.mark.integration
def test_crash_assert_and_timeout_are_attributed(package, tmp_path, monkeypatch):
    """AGAST #2070: only `hangs` races a short deadline.

    With one 300 ms timeout for the whole binary, `crashes` read "timeout" on
    a loaded CI runner: a SIGSEGV whose core dump (a piped core handler) or
    scheduling outlasts the deadline is SIGKILLed mid-crash. The crash,
    the assert and the pass run under test_runner's default timeout; `hangs`
    runs alone, so its short deadline cannot catch anything else.
    """
    exe = _binary(package("""\
        [[test]]
        fn crashes() -> i32
            # A load from address 0 the optimiser cannot see. `*(0 as *i32)`
            # is UB: the -O2 harness folded it to `unreachable` (AGAST #1917).
            asm x86_64:
                movl 0, %eax
            0

        [[test]]
        fn asserts() -> i32
            assert 1 == 2
            0

        [[test]]
        fn hangs() -> i32
            loop
                let x: i32 = 0

        [[test]]
        fn passes() -> i32
            0
        """), tmp_path)
    passed, failed, failures = _run_filtered(exe, monkeypatch, "not hangs",
                                             test_runner.TEST_TIMEOUT_MS)
    assert (passed, failed) == (1, 2), failures
    by_name = {f.split(":", 1)[0]: f for f in failures}
    assert "crashed with signal 11" in by_name["crashes"]
    assert "assertion failed" in by_name["asserts"]

    passed, failed, failures = _run_filtered(exe, monkeypatch, "hangs", 300)
    assert (passed, failed) == (0, 1), failures
    assert failures[0].startswith("hangs:") and "timeout" in failures[0]


@pytest.mark.integration
def test_the_case_deadline_is_cpu_time_with_a_wall_guard(
        package, tmp_path, monkeypatch):
    """AGAST #5706: a loaded host stretches a test's wall time, not its CPU
    time, so the per-test deadline is the test's CPU time. A test that waits
    longer than the deadline without computing passes; one that computes
    past it times out; one that blocks forever is stopped by a wall-clock
    guard at ten times the deadline."""
    exe = _binary(package("""\
        import ritzlib.time { sleep_ms }

        [[test]]
        fn waits() -> i32
            sleep_ms(700)
            0

        [[test]]
        fn spins() -> i32
            loop
                let x: i32 = 0

        [[test]]
        fn blocks() -> i32
            sleep_ms(60000)
            0
        """), tmp_path)
    passed, failed, failures = _run_filtered(exe, monkeypatch, "waits", 200)
    assert (passed, failed) == (1, 0), failures

    # Its CPU budget stops it, not the 2 s wall guard.
    proc = _run(exe, "--json", "-t", "200", "-f", "spins")
    [spins] = json.loads(proc.stdout)["tests"]
    assert spins["status"] == "timeout", spins
    assert spins["duration_ms"] < 2000, spins

    started = time.monotonic()
    passed, failed, failures = _run_filtered(exe, monkeypatch, "blocks", 200)
    assert (passed, failed) == (0, 1), failures
    assert failures[0].startswith("blocks:") and "timeout" in failures[0]
    assert time.monotonic() - started < 30, "the wall guard stopped it"


@pytest.mark.unit
def test_strip_main_keeps_line_numbers_and_what_follows_main():
    """AGAST #2181: `main`'s lines are blanked, not deleted, and it ends at
    the next top-level line of any kind; an attribute after it used to be
    swallowed with it (only `fn`/`struct`/`@`/`import` ended `main`)."""
    source = textwrap.dedent("""\
        fn main() -> i32
            # a comment inside main
            0

        [[test_helper]]
        fn helper()
            let x: i32 = 1
        const C: i32 = 2
        """)
    stripped = test_runner.strip_main_from_source(source)
    out, src = stripped.split("\n"), source.split("\n")
    assert len(out) == len(src)
    assert out[:3] == ["", "", ""]
    assert out[3:] == src[3:]

    published = textwrap.dedent("""\
        pub fn main() -> i32
            0

        [[test]]
        fn stays() -> i32
            0
        """)
    blanked = test_runner.strip_main_from_source(published).split("\n")
    original = published.split("\n")
    assert blanked[:2] == ["", ""]
    assert blanked[2:] == original[2:]


# `main` sits above the tests: a harness that deletes its lines would shift
# every location after it.
ASSERT_LOCATION_SOURCE = """\
fn main() -> i32
    let unused: i32 = 7
    unused

[[test_helper]]
fn expect_positive(x: i32)
    assert x > 0

[[test]]
fn direct() -> i32
    assert 1 == 2
    0

[[test]]
fn via_helper() -> i32
    expect_positive(0)
    0
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap"])
def test_assert_location_names_the_test_file(package, tmp_path, request, compiler):
    """AGAST #2181: a failing assert names the test's own file and line.

    ritz0 compiled a main-stripped copy written to `<tmpdir>/test_main.ritz`,
    so every assert read `test_main.ritz:N`, and N was shifted by the lines
    of the stripped `main`. A [[test_helper]]'s assert reports the calling
    test's line (#1869), in the same file.
    """
    if compiler == "ritz1_bootstrap":
        request.getfixturevalue("ritz1_bin")
    test_file = package(ASSERT_LOCATION_SOURCE)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    exe, error = test_runner.build_test_binary(str(test_file), str(scratch), compiler)
    assert error is None, error
    report = json.loads(_run(exe, "--json").stdout)
    output = {t["name"]: t.get("output", "") for t in report["tests"]}
    assert "test_case.ritz:11: assertion failed" in output["direct"], output
    assert "test_case.ritz:16: assertion failed" in output["via_helper"], output
    assert "test_main" not in "".join(output.values()), output


@pytest.mark.integration
def test_runner_symbols_cannot_clash_with_the_program(package, tmp_path):
    """The runner is linked with every symbol but `main` made local.

    Dependency modules are compiled with external linkage, and ritzunit
    defines names packages define too (spire has `run_tests`/`parse_args`,
    http a whole `json_record_*` stub). Unlocalized, this does not link.

    The same holds for the ritzlib modules only the runner imports: mausoleum
    defines `string_contains`, which ritzlib.string (pulled in by ritzunit,
    not by mausoleum's tests) defines too.
    """
    test_file = package("""\
        import harness_case.clash

        [[test]]
        fn uses_clashing_names() -> i32
            run_tests() + parse_args() + json_record_pass() + string_contains()
        """, modules={"clash": """\
        var g_verbose: i32 = 0

        pub fn run_tests() -> i32
            0

        pub fn parse_args() -> i32
            0

        pub fn json_record_pass() -> i32
            g_verbose = 0
            g_verbose

        pub fn string_contains() -> i32
            0
        """})
    assert test_runner.run_test_file(str(test_file))[:2] == (1, 0)


@pytest.mark.integration
def test_runner_arguments_reach_the_runner(package, tmp_path):
    """`main(argc, argv)` gets real arguments: --list and --filter work."""
    exe = _binary(package("""\
        [[test]]
        fn alpha() -> i32
            0

        [[test]]
        fn beta() -> i32
            1
        """), tmp_path)
    listed = _run(exe, "--list")
    assert b"alpha" in listed.stdout and b"beta" in listed.stdout
    filtered = _run(exe, "--json", "-f", "alpha")
    report = json.loads(filtered.stdout)
    assert [t["name"] for t in report["tests"]] == ["alpha"]
    assert filtered.returncode == 0


@pytest.mark.unit
def test_runner_args_hand_the_test_filter_to_ritzunit():
    """`rz test PKG -k NAME` reaches every test binary as `-f NAME`."""
    assert "-f" not in test_runner.runner_args()
    args = test_runner.runner_args(name_filter="handshake")
    assert args[args.index("-f") + 1] == "handshake"
    assert "-f" not in test_runner.runner_args(name_filter="")


# What a process left behind looks like: its cmdline starts with the test
# binary's path, which is unique to the test's tmp_path. Zombies are dead.
def _live_pids_running(exe: str) -> list:
    pids = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            argv0 = Path(f"/proc/{entry}/cmdline").read_bytes().split(b"\0", 1)[0]
            stat = Path(f"/proc/{entry}/stat").read_text()
        except OSError:
            continue
        state = stat.rsplit(")", 1)[1].split()[0]
        if argv0 == exe.encode() and state not in ("Z", "X"):
            pids.append(int(entry))
    return pids


def _wait_until_gone(pids_of, within_s: float) -> list:
    """Poll `pids_of()` until it is empty or `within_s` passes; what is left."""
    deadline = time.monotonic() + within_s
    left = pids_of()
    while left and time.monotonic() < deadline:
        time.sleep(0.02)
        left = pids_of()
    return left


def _kill_all(pids):
    for pid in pids:
        try:
            os.kill(pid, 9)
        except ProcessLookupError:
            pass


_SPINS = """\
    [[test]]
    fn spins() -> i32
        loop
            let x: i32 = 0
    """


@pytest.mark.integration
def test_a_killed_runner_takes_its_test_child_with_it(package, tmp_path):
    """AGAST #7467: the runner SIGKILLed while a test spins leaves no process
    of that test running a second later."""
    exe = _binary(package(_SPINS), tmp_path)
    extra = ["-j", str(_jobs)] if _jobs is not None else []
    runner = subprocess.Popen([exe, "--json", "-t", "60000", *extra],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 10
        while not [p for p in _live_pids_running(exe) if p != runner.pid]:
            assert time.monotonic() < deadline, "the runner never forked the test"
            time.sleep(0.02)
        runner.kill()
        runner.wait()
        left = _wait_until_gone(lambda: _live_pids_running(exe), 1.0)
        assert left == [], f"test child outlived its runner: {left}"
    finally:
        runner.kill()
        runner.wait()
        _kill_all(_live_pids_running(exe))


@pytest.mark.integration
def test_a_timed_out_binary_leaves_no_process(package, tmp_path, monkeypatch):
    """AGAST #7467: RITZ_TEST_TIMEOUT ends the runner and the test it was
    running, not just the runner."""
    if _jobs is not None:
        pytest.skip("one run is enough: -j does not change who is killed")
    exe = _binary(package(_SPINS), tmp_path)
    monkeypatch.setenv("RITZ_TEST_TIMEOUT", "1")
    monkeypatch.setattr(test_runner, "TEST_TIMEOUT_MS", 60000)
    try:
        result = test_runner.run_test_binary(exe)
        assert result.timed_out_s == 1
        left = _wait_until_gone(lambda: _live_pids_running(exe), 1.0)
        assert left == [], f"left running after the timeout: {left}"
    finally:
        _kill_all(_live_pids_running(exe))


@pytest.mark.integration
def test_a_timed_out_binary_takes_its_whole_process_group(tmp_path, monkeypatch):
    """AGAST #7467: a test binary that is not ritzunit, and whose child asked
    for no parent-death signal, is still ended with it on a timeout."""
    if _jobs is not None:
        pytest.skip("not a ritzunit binary: -j does not apply")
    pidfile = tmp_path / "grandchild.pid"
    wedged = tmp_path / "wedged"
    wedged.write_text(f"#!/bin/sh\nsleep 30 &\necho $! > {pidfile}\nexec sleep 30\n")
    wedged.chmod(0o755)
    monkeypatch.setenv("RITZ_TEST_TIMEOUT", "1")
    try:
        result = test_runner.run_test_binary(str(wedged))
        assert result.timed_out_s == 1
        grandchild = int(pidfile.read_text())

        def alive():
            try:
                stat = Path(f"/proc/{grandchild}/stat").read_text()
            except OSError:
                return []
            return [] if stat.rsplit(")", 1)[1].split()[0] in ("Z", "X") else [grandchild]

        assert _wait_until_gone(alive, 1.0) == [], "the background sleep outlived the timeout"
    finally:
        if pidfile.exists() and pidfile.read_text().strip():
            _kill_all([int(pidfile.read_text())])
