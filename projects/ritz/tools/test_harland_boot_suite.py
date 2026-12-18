"""boot_suite.py splits one boot's serial log into a result per test.

init prints, for each suite a `mode=test suite=...` boot runs
(projects/indium/src/boot_suite.ritz):

    SUITE <suite> BOOT secs=<n>
    TEST <name> START
    ... the test's own output ...
    TEST <name> PASS|FAIL|TIMEOUT secs=<n>
    SUITE <suite> DONE
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "projects" / "harland" / "tools"))
import boot_suite  # noqa: E402
from case_table import assert_rows  # noqa: E402

SMOKE_LOG = """\
[OK] kernel noise\r
SUITE smoke BOOT secs=1.250\r
TEST pass START\r
Hello from /test/hello\r
TEST pass PASS secs=0.012\r
TEST fail START\r
[exitcode] exiting 42\r
TEST fail FAIL secs=0.020\r
SUITE smoke DONE\r
SUITE core BOOT secs=1.300\r
TEST hello START\r
hi\r
TEST hello PASS secs=0.010\r
TEST stuck START\r
TEST stuck TIMEOUT secs=10.001\r
SUITE core DONE\r
"""


@pytest.mark.unit
def test_split_gives_each_test_its_verdict_time_and_log():
    boot = boot_suite.split(SMOKE_LOG)
    assert [s.name for s in boot.suites] == ["smoke", "core"]
    smoke = boot.suites[0]
    assert smoke.boot_secs == 1.25
    assert smoke.done
    assert [(t.name, t.verdict, t.secs) for t in smoke.tests] == [
        ("pass", "PASS", 0.012), ("fail", "FAIL", 0.020)]
    assert smoke.tests[0].log == ["Hello from /test/hello"]
    assert smoke.tests[1].log == ["[exitcode] exiting 42"]
    core = boot.suites[1]
    assert [(t.name, t.verdict) for t in core.tests] == [("hello", "PASS"), ("stuck", "TIMEOUT")]
    assert boot.overhead_secs == 1.25


@pytest.mark.unit
def test_a_test_that_never_finished_is_incomplete_with_the_rest_of_the_log():
    log = "SUITE core BOOT secs=2.000\nTEST hello START\nhi\nKERNEL PANIC: oops\n"
    boot = boot_suite.split(log)
    (t,) = boot.suites[0].tests
    assert t.verdict == "INCOMPLETE"
    assert t.secs is None
    assert t.log == ["hi", "KERNEL PANIC: oops"]
    assert not boot.suites[0].done


@pytest.mark.unit
def test_a_suite_error_is_kept():
    boot = boot_suite.split("SUITE nope BOOT secs=unknown\n"
                            "SUITE nope ERROR no manifest at /etc/suites/nope.suite (errno 2)\n"
                            "SUITE nope DONE\n")
    (s,) = boot.suites
    assert s.boot_secs is None
    assert s.error == "no manifest at /etc/suites/nope.suite (errno 2)"
    assert s.done
    assert boot.overhead_secs is None


@pytest.mark.unit
def test_only_whole_lines_are_protocol():
    boot = boot_suite.split("SUITE core BOOT secs=1.000\n"
                            "TEST a START\n"
                            "echo TEST a PASS secs=0.1\n"
                            "TEST a FAIL secs=0.200\n"
                            "SUITE core DONE\n")
    (t,) = boot.suites[0].tests
    assert t.verdict == "FAIL"
    assert t.log == ["echo TEST a PASS secs=0.1"]


@pytest.mark.unit
def test_judge_passes_a_clean_boot_and_an_expected_failure():
    boot = boot_suite.split(SMOKE_LOG.replace("TIMEOUT secs=10.001", "PASS secs=0.100"))
    results = boot_suite.judge(boot, ["smoke", "core"], expect_fail={"smoke/fail"})
    assert [(r.key, r.verdict, r.ok) for r in results] == [
        ("smoke/pass", "PASS", True), ("smoke/fail", "FAIL", True),
        ("core/hello", "PASS", True), ("core/stuck", "PASS", True)]


@pytest.mark.unit
def test_judge_fails_a_failure_a_timeout_and_an_unexpected_pass():
    boot = boot_suite.split(SMOKE_LOG)
    results = boot_suite.judge(boot, ["smoke", "core"], expect_fail=set())
    assert {r.key: r.ok for r in results} == {
        "smoke/pass": True, "smoke/fail": False, "core/hello": True, "core/stuck": False}
    flipped = boot_suite.split(SMOKE_LOG.replace("TEST fail FAIL", "TEST fail PASS"))
    (r,) = [r for r in boot_suite.judge(flipped, ["smoke"], expect_fail={"smoke/fail"})
            if r.key == "smoke/fail"]
    assert not r.ok


@pytest.mark.unit
def test_judge_fails_a_suite_that_did_not_run_finish_or_load():
    boot = boot_suite.split("SUITE core BOOT secs=1.000\nTEST a START\n"
                            "SUITE bad BOOT secs=1.000\nSUITE bad ERROR no manifest\n"
                            "SUITE bad DONE\n")
    results = boot_suite.judge(boot, ["core", "bad", "smoke"], expect_fail=set())
    assert [(r.key, r.verdict, r.ok) for r in results] == [
        ("core/a", "INCOMPLETE", False),
        ("core", "NOT DONE", False),
        ("bad", "ERROR", False),
        ("smoke", "NOT RUN", False)]


@pytest.mark.unit
def test_judge_fails_an_expected_failure_that_never_ran():
    boot = boot_suite.split("SUITE smoke BOOT secs=1.000\nSUITE smoke DONE\n")
    results = boot_suite.judge(boot, ["smoke"], expect_fail={"smoke/fail"})
    assert [(r.key, r.verdict, r.ok) for r in results] == [("smoke/fail", "NOT RUN", False)]


@pytest.mark.unit
def test_main_writes_results_and_excerpts_and_exits_on_the_verdict(tmp_path, capsys):
    log = tmp_path / "serial.log"
    log.write_text(SMOKE_LOG)
    out = tmp_path / "out"
    rc = boot_suite.main(["split", str(log), "--suites", "smoke,core",
                          "--expect-fail", "smoke/fail", "--out", str(out)])
    assert rc == 1, "core/stuck timed out"
    rows = (out / boot_suite.RESULTS_NAME).read_text().splitlines()
    assert rows == ["smoke/pass\tPASS\t0.012\tok", "smoke/fail\tFAIL\t0.020\tok",
                    "core/hello\tPASS\t0.010\tok", "core/stuck\tTIMEOUT\t10.001\tbad"]
    assert (out / "core.stuck.log").read_text() == ""
    assert (out / "smoke.fail.log").read_text() == "[exitcode] exiting 42\n"
    printed = capsys.readouterr().out
    assert "BOOT OVERHEAD secs=1.250" in printed
    assert "core/stuck" in printed

    log.write_text(SMOKE_LOG.replace("TIMEOUT secs=10.001", "PASS secs=0.100"))
    assert boot_suite.main(["split", str(log), "--suites", "smoke,core",
                            "--expect-fail", "smoke/fail", "--out", str(out)]) == 0


@pytest.mark.unit
def test_read_results_reads_what_main_wrote(tmp_path):
    (tmp_path / boot_suite.RESULTS_NAME).write_text(
        "smoke/pass\tPASS\t0.012\tok\ncore/x\tINCOMPLETE\t-\tbad\n")
    assert boot_suite.read_results(tmp_path / boot_suite.RESULTS_NAME) == [
        boot_suite.Result("smoke/pass", "PASS", 0.012, True),
        boot_suite.Result("core/x", "INCOMPLETE", None, False)]


# Shards: a suite's tests dealt across N boots by their seconds.
CORE = """\
# name   secs  exit  program
a        10    0     /test/a
b        10    0     /test/b   # a trailing comment
c        10    0     /test/c

d        10    0     /test/d
"""


@pytest.mark.unit
def test_partition_deals_longest_first_onto_the_least_loaded():
    """LPT: longest first onto the bin with the least cost so far; an
    unknown item costs the table's longest; equal costs still spread; each
    bin keeps the declared order."""
    def deal(items, n, costs, want):
        got = boot_suite.boot_costs.partition(items, n, costs, lambda x: x)
        assert got == want, got

    assert_rows(deal, [
        ("lpt", (["a", "b", "c", "d"], 2, {"a": 1, "b": 5, "c": 4, "d": 3},
                 [["a", "b"], ["c", "d"]])),
        ("unknown is the longest", (["a", "new", "b"], 2, {"a": 1, "b": 3},
                                    [["a", "new"], ["b"]])),
        ("no costs still spread", (["a", "b", "c"], 2, {}, [["a", "c"], ["b"]])),
        ("more bins than items", (["a"], 3, {"a": 1}, [["a"], [], []])),
        ("one bin is all", (["b", "a"], 1, {"a": 9}, [["b", "a"]])),
    ])


@pytest.mark.unit
def test_plan_shard_deals_each_test_and_a_suite_with_no_manifest_whole():
    costs = {"core/a": 4.0, "core/b": 3.0, "core/c": 2.0, "core/d": 1.0, "tier1": 6.0}
    shards = [boot_suite.plan_shard(["tier1", "core"], {"core": CORE}, k, 2, costs)
              for k in (1, 2)]
    assert [(s.suites, s.tests, s.secs) for s in shards] == [
        (["tier1", "core"], {"tier1": None, "core": ["c"]}, 8.0),
        (["core"], {"core": ["a", "b", "d"]}, 8.0)]
    assert set().union(*(s.keys() for s in shards)) == {f"core/{t}" for t in "abcd"}
    whole = boot_suite.plan_shard(["core"], {"core": CORE}, 1, 1, {})
    assert whole.tests == {"core": ["a", "b", "c", "d"]}


@pytest.mark.unit
def test_manifest_names_shards_and_cut_manifests():
    assert boot_suite.manifest_test_names(CORE) == ["a", "b", "c", "d"]
    cut = boot_suite.keep_tests(CORE, {"b", "d"})
    assert boot_suite.manifest_test_names(cut) == ["b", "d"]
    assert cut.startswith("# name   secs")

    def shard(text, want):
        if want is None:
            with pytest.raises(ValueError):
                boot_suite.parse_shard(text)
        else:
            assert boot_suite.parse_shard(text) == want

    assert_rows(shard, [("1/1", ("1/1", (1, 1))), ("2/3", ("2/3", (2, 3))),
                        ("zero", ("0/2", None)), ("past", ("3/2", None)),
                        ("no slash", ("2", None)), ("words", ("a/b", None))])


@pytest.mark.unit
def test_plan_writes_the_shards_manifests_and_its_expected_failures(tmp_path, capsys):
    """`plan` prints the suites shard K boots and the --expect-fail tests
    among them; every manifest goes out, the dealt ones cut; a shard dealt
    nothing prints an empty suite list."""
    src = tmp_path / "suites"
    src.mkdir()
    (src / "core.suite").write_text(CORE)
    (src / "smoke.suite").write_text("pass 10 0 /test/hello\nfail 10 0 /test/exitcode\n")
    (src / "other.suite").write_text("x 10 0 /test/x\n")
    costs = tmp_path / "costs.toml"
    costs.write_text('[boots]\n[tests]\n"core/a" = 10.0\n"smoke/fail" = 4.0\n'
                     '"smoke/pass" = 1.0\n"core/b" = 1.0\n"core/c" = 1.0\n"core/d" = 1.0\n')

    def plan(k, n):
        out = tmp_path / f"out-{k}-{n}"
        assert boot_suite.main(["plan", "--suites", "smoke,core", "--shard", f"{k}/{n}",
                                "--expect-fail", "smoke/fail", "--out", str(out),
                                "--manifests", str(src), "--costs", str(costs)]) == 0
        return capsys.readouterr().out.splitlines(), out

    lines, out = plan(1, 2)
    assert lines == ["core", ""]
    assert boot_suite.manifest_test_names((out / "core.suite").read_text()) == ["a"]
    assert (out / "smoke.suite").read_text() == (src / "smoke.suite").read_text()
    assert (out / "other.suite").read_text() == "x 10 0 /test/x\n"
    lines, out = plan(2, 2)
    assert lines == ["smoke,core", "smoke/fail"]
    assert boot_suite.manifest_test_names((out / "core.suite").read_text()) == ["b", "c", "d"]
    assert plan(1, 1)[0] == ["smoke,core", "smoke/fail"]
    assert plan(9, 9)[0] == ["", ""]
