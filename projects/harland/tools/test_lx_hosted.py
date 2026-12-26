import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import lx_gate
import lx_hosted
from lx_hosted import differences, discover, expected_report, report, transcript


class HostedTests(unittest.TestCase):
    def setUp(self):
        self.data = {"summary": {"total": 1}, "tests": [
            {"name": "first", "status": "pass", "duration_ms": 874}]}

    def test_serial_noise_outside_json(self):
        log = "begin sample\nenosys 334\n" + json.dumps(self.data) + "\nend sample 0\n"
        self.assertEqual(transcript(log, "sample"), {"first": "pass"})

    def test_partial_output_and_bad_exit_must_fail(self):
        for tail in ("", "end sample 1", "end other 0"):
            log = "begin sample\n" + json.dumps(self.data) + "\n" + tail
            with self.assertRaises(ValueError):
                transcript(log, "sample")

    def test_incomplete_or_duplicate_test_list(self):
        self.data["summary"]["total"] = 2
        with self.assertRaises(ValueError):
            report(self.data)
        self.data["tests"] *= 2
        with self.assertRaises(ValueError):
            report(self.data)

    def test_zero_exit_with_broken_ltp_child(self):
        from lx_hosted import ltp_passes
        summary = "Summary:\npassed   0\nfailed   0\nbroken   0\nskipped  0\nwarnings 0\n"
        with self.assertRaises(ValueError):
            ltp_passes("TBROK: missing pid_max\n" + summary)
        self.assertEqual(ltp_passes(summary.replace("passed   0", "passed   100")), 100)

    def test_failed_test_keeps_its_name_in_the_diff(self):
        self.data["tests"][0]["status"] = "fail"
        log = "begin sample\n" + json.dumps(self.data) + "\nend sample 1\n"
        self.assertEqual(transcript(log, "sample"), {"first": "fail"})

    def test_a_difference_needs_its_reason_and_its_case(self):
        rows = differences("p/t\tone\tskip\tno such device\n")
        self.assertEqual(expected_report("p/t", {"one": "pass", "two": "skip"}, rows),
                         {"one": "skip", "two": "skip"})
        for bad in ("p/t\tone\tpass\twhy\n", "p/t\tone\tfail\t\n", "p/t\tone\tfail\ta\np/t\tone\tskip\tb\n"):
            with self.assertRaises(ValueError):
                differences(bad)
        with self.assertRaises(ValueError):
            expected_report("p/t", {"two": "pass"}, rows)
        with self.assertRaises(ValueError):
            expected_report("p/t", {"one": "fail"}, rows)

    def test_the_table_and_the_gate_name_tests_that_exist(self):
        cases = lx_gate.hosted_cases()
        for binary, case in differences(lx_hosted.EXPECTED.read_text()):
            self.assertIn(f"{binary}::{case}", cases)
        self.assertLessEqual(set(lx_hosted.GATE), set(discover()))


class GateTests(unittest.TestCase):
    """gate_problems on a log of one binary, `p/t`, with two tests."""

    def problems(self, linux, lx, known=None, end="suite-complete\n"):
        log = "".join(
            f"begin {name}\n" + json.dumps({"summary": {"total": len(run)}, "tests": [
                {"name": n, "status": s} for n, s in run.items()]})
            + f"\nend {name} {int('fail' in run.values())}\n"
            for name, run in (("linux:p/t", linux), ("p/t", lx)))
        with mock.patch.object(lx_hosted, "GATE", ("p/t",)), \
             mock.patch.object(lx_gate.known_failures, "known", lambda gate, compiler: known or {}):
            return lx_hosted.gate_problems(log + end)

    def test_the_same_results_are_no_problem(self):
        both = {"one": "pass", "two": "skip"}
        self.assertEqual(self.problems(both, both), [])

    def test_each_way_to_differ_is_one(self):
        linux = {"one": "pass", "two": "skip"}
        self.assertEqual(self.problems(linux, {"one": "fail", "two": "skip"}), ["p/t::one: fail"])
        self.assertEqual(self.problems(linux, {"one": "pass", "two": "pass"}), ["p/t::two: unexpectedpass"])
        self.assertEqual(self.problems(linux, {"one": "pass"}), ["p/t: two ran on one side only"])
        self.assertEqual(self.problems(linux, linux, end=""), ["the hosted tests did not finish"])

    def test_a_known_failure_is_excused_until_it_passes(self):
        entry = lx_gate.key("hosted", "p/t::one") + "-fail"
        linux = {"one": "pass"}
        self.assertEqual(self.problems(linux, {"one": "fail"}, {entry: "#1"}), [])
        self.assertEqual(self.problems(linux, linux, {entry: "#1"}),
                         [f"known-failures/ excuses {entry}, which passed"])

    def test_the_gates_root_runs_linux_report_then_guest(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(lx_hosted, "build"):
            tree = Path(tmp)
            (tree / "suite").mkdir()
            busybox = tree / "in"
            busybox.write_bytes(b"x")
            lx_hosted.stage_gate(busybox, tree)
            run = (tree / "suite/run").read_text()
            for applet in lx_hosted.GATE_APPLETS:
                for where in ("bin", "usr/bin"):
                    link = tree / where / applet
                    self.assertFalse(link.readlink().is_absolute())
                    self.assertEqual(link.read_bytes(), b"x")
        name = lx_hosted.GATE[0]
        self.assertLess(run.index(f"begin linux:{name}"), run.index(f"begin {name}"))
        self.assertTrue(run.endswith("echo suite-complete\n"))
